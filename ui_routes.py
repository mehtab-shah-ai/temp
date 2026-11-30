"""Read models and a dry-run import reader for the credit-control workspace."""
import csv
import io
import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from engine import fresh, transaction
from feeds import FIELDS, Invalid, mapped, normalize
from settings import mapping, setting, today


class ImportFile(BaseModel):
    format: Literal["csv", "json"]
    content: str = Field(max_length=5_000_000)
    columns: dict[str, str] = Field(default_factory=dict)
    inspect_only: bool = False


def read_file(file):
    content = file.content.lstrip("\ufeff")
    if file.format == "json":
        document = json.loads(content)
        envelope = document if isinstance(document, dict) else {}
        records = envelope.get("rows") if isinstance(document, dict) else document
        if not isinstance(records, list) or any(not isinstance(r, dict) for r in records):
            raise Invalid("Expected an array of rows or a complete snapshot object with rows")
        headers = list(dict.fromkeys(key for row in records for key in row))
        if any(not isinstance(v, (str, int, float)) or isinstance(v, bool) for r in records for v in r.values()):
            raise Invalid("Each row must contain only text or numeric values")
        if envelope and envelope.get("complete", True) is not True:
            raise Invalid("This file is marked as a partial snapshot")
        return headers, records, envelope.get("captured_at")
    reader = csv.reader(io.StringIO(content, newline=""), strict=True)
    headers = [cell.strip() for cell in next(reader, [])]
    if not headers or not all(headers) or len(headers) != len(set(headers)):
        raise Invalid("CSV needs a header with a unique name for each column")
    records = []
    for row in reader:
        if not any(cell.strip() for cell in row):
            continue
        if len(row) > len(headers):
            raise Invalid(f"Row {reader.line_num} contains extra cells")
        records.append(dict(zip(headers, row)))
    return headers, records, None


def make_router(access):
    router = APIRouter(prefix="/workspace")

    @router.get("/source")
    def source(user=Depends(access(None))):
        profile = json.loads(setting("FMS_USERS", "{}")).get(user, {})
        roles = profile.get("roles", [])
        if not ("review" in roles or "import" in roles):
            raise HTTPException(403, "Source access required")
        with transaction() as db:
            src = db.execute("SELECT day,detail FROM source WHERE id=1").fetchone()
            rev = db.execute("SELECT version FROM revisions WHERE id=1").fetchone()
            count = db.execute("SELECT count(*) FROM bills").fetchone()[0]
            return dict(mode=setting("SOURCE_MODE", "manual"), fresh=fresh(db,today()),
                        date_format=setting("SOURCE_DATE_FORMAT", "%Y-%m-%d"), rows=count,
                        day=src["day"] if src else None, detail=src["detail"] if src else None,
                        captured_at=rev["version"] if rev else None, roles=roles,
                        business_timezone=setting("BUSINESS_TZ","Asia/Kolkata"))

    @router.post("/parse")
    def parse(file: ImportFile, user=Depends(access("import"))):
        try:
            headers, records, version = read_file(file)
            names = {**mapping(), **file.columns}
            required = "company client_id name invoice product issued due amount balance currency as_of".split()
            missing = [k for k in required if names.get(k,k) not in headers]
            if any(k not in FIELDS or (v and v not in headers) for k,v in file.columns.items()):
                raise Invalid("Column mapping contains an unknown field")
            mapped_headers = [names.get(k,k) for k in FIELDS if names.get(k,k) in headers]
            if len(mapped_headers) != len(set(mapped_headers)):
                raise Invalid("Each source header must map to a single field")
            result = dict(headers=headers, fields=FIELDS, required=required, missing=missing,
                          mapping=names, row_count=len(records), captured_at=version)
            if file.inspect_only or (missing and records):
                return result
            canonical = [mapped(r,names) for r in records]
            if version is None and canonical:
                versions = {r.get("captured_at") for r in canonical}
                if len(versions)==1 and "" not in versions:
                    version = versions.pop()
                elif any(versions):
                    raise Invalid("Use one captured_at timestamp for the complete export")
            normalized = normalize(canonical,today())
            server_names = mapping()
            return dict(result, captured_at=version,
                        sample=[{k:r[k] for k in ("invoice","name","balance")} for r in normalized[:4]],
                        rows=[{server_names.get(k,k):v for k,v in r.items()} for r in canonical])
        except (Invalid, ValueError, csv.Error) as e:
            raise HTTPException(422, str(e)) from e

    @router.get("/activity")
    def activity(before: int | None = Query(None, gt=0), user=Depends(access("review"))):
        with transaction() as db:
            records = db.execute(
                """SELECT a.*, h.message->>'$.rows[0].name' AS customer
                   FROM audit a LEFT JOIN history h ON h.id=a.ref
                   WHERE (? IS NULL OR a.seq < ?) ORDER BY a.seq DESC LIMIT 51""",
                (before, before)).fetchall()
            return dict(events=[dict(r) for r in records[:50]],
                        next_cursor=records[49]["seq"] if len(records)>50 else None)
    return router
