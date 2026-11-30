"""One record per invoice. Tally mode joins accounting balances with CRM metadata."""
import csv
import json
import re
from datetime import datetime
from decimal import Decimal
from urllib.parse import quote
from settings import mapping, setting

class Invalid(ValueError):
    pass

def parse_day(value):
    try:
        return datetime.strptime(str(value), setting("SOURCE_DATE_FORMAT", "%Y-%m-%d")).date()
    except ValueError as e:
        raise Invalid("Invalid source date or SOURCE_DATE_FORMAT") from e

def amount(value):
    s = str(value).strip().removeprefix("₹").strip()
    if not re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})(?:\.\d{1,2})?", s) or len(s)>20:
        raise Invalid("Invalid INR amount or precision")
    return int(Decimal(s.replace(",", "")) * 100)

def grid(values):
    if not values:
        raise Invalid("Missing header")
    keys = [str(k).strip() for k in values[0]]
    if not all(keys) or len(keys) != len(set(keys)):
        raise Invalid("Empty or duplicate column header")
    records = []
    for row in values[1:]:
        if not any(str(v).strip() for v in row):
            continue
        if len(row)>len(keys):
            raise Invalid("Extra cells beyond header")
        records.append(dict(zip(keys,row)))
    return records

def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as stream:
        return grid(list(csv.reader(stream)))

def sheets():
    import google.auth
    from google.auth.transport.requests import AuthorizedSession
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + quote(setting("SHEET_ID"),safe="") + "/values/"
    with AuthorizedSession(creds) as session:
        response = session.get(base + quote(setting("SHEET_RANGE"),safe=""), timeout=20)
        response.raise_for_status()
        return grid(response.json().get("values", []))

def mapped(row, names):
    return {k: str(row.get(names.get(k,k), "")).strip() for k in FIELDS}

FIELDS = "company client_id name email phone invoice invoice_key product issued due amount balance currency as_of next_followup last_followup captured_at".split()

def normalize(records, day):
    result, seen, parties = [], set(), {}
    for i,r in enumerate(records,2):
        try:
            for key in ("company","client_id","name","invoice","product","issued","due","amount","balance","currency","as_of"):
                if not r.get(key):
                    raise Invalid(f"Missing {key}")
            if any(any(ord(c)<32 for c in v) for v in r.values()):
                raise Invalid("Control character in input")
            if r["currency"] != "INR" or parse_day(r["as_of"]) != day:
                raise Invalid("Expected current business date and INR currency")
            identity = (r["company"],r.get("invoice_key") or r["invoice"])
            if identity in seen:
                raise Invalid("Duplicate bill identity; use one row per bill")
            seen.add(identity)
            r = dict(r, invoice_key=identity[1], amount=amount(r["amount"]), balance=amount(r["balance"]))
            if r["balance"]>r["amount"] or r["amount"]<=0:
                raise Invalid("Outstanding exceeds invoice value or invoice value is zero")
            for field in ("issued","due","last_followup","next_followup"):
                if r.get(field):
                    r[field] = parse_day(r[field]).isoformat()
            if r["issued"]>day.isoformat() or r["due"]<r["issued"] or r.get("last_followup","")>day.isoformat():
                raise Invalid("Inconsistent invoice or follow-up dates")
            key = (r["company"],r["client_id"])
            contact = (r["name"],r["email"].lower())
            if r["balance"] and parties.setdefault(key,contact)!=contact:
                raise Invalid("Conflicting contact details for one customer")
            r["email"] = contact[1]
            result.append(r)
        except Invalid as e:
            raise Invalid(f"Row {i}: {e}") from e
    return result

def collect():
    mode = setting("SOURCE_MODE","manual")
    if mode not in ("sheet","csv","sheet_tally"):
        raise Invalid("Configure SOURCE_MODE as sheet, sheet_tally or csv")
    source = read_csv(setting("SOURCE_CSV")) if mode=="csv" else sheets()
    rows = [mapped(r,mapping()) for r in source]
    if mode=="sheet_tally":
        names = json.loads(setting("TALLY_COLUMN_MAP","{}"))
        ledger = [mapped(r,names) for r in read_csv(setting("TALLY_CSV"))]
        def identity(r):
            return (r["company"],r["client_id"],r["invoice_key"] or r["invoice"])
        outstanding = {identity(r):r for r in ledger}
        if len(outstanding)!=len(ledger):
            raise Invalid("Duplicate bill in Tally export")
        for row in rows:
            bill = outstanding.pop(identity(row),None)
            if bill is None:
                if amount(row["balance"]) == 0:
                    continue
                raise Invalid("Sheet bill absent from Tally; reconcile before sending")
            if (amount(row["balance"])!=amount(bill["balance"]) or amount(row["amount"])!=amount(bill["amount"])
                or any(row[k]!=bill[k] for k in ("currency","due","issued","as_of"))):
                raise Invalid("Sheet and Tally disagree; reconcile before sending")
        if any(amount(r["balance"]) for r in outstanding.values()):
            raise Invalid("Unmatched Tally receivable")
    return rows

