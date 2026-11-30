import hashlib
import json
import re
import sqlite3
import uuid
from collections import defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from settings import ROOT, interval, setting, today
from feeds import Invalid, normalize
from statement import render
from copywriter import choose

SCHEMA = """
CREATE TABLE IF NOT EXISTS source(id INTEGER PRIMARY KEY CHECK(id=1), day TEXT, valid INTEGER, detail TEXT);
CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY CHECK(id=1), version TEXT, digest TEXT);
CREATE TABLE IF NOT EXISTS bills(company TEXT, bill TEXT, party TEXT, data TEXT, PRIMARY KEY(company,bill));
CREATE TABLE IF NOT EXISTS history(id TEXT PRIMARY KEY, party TEXT, day TEXT, state TEXT, digest TEXT,
    message TEXT, note TEXT DEFAULT '', completed TEXT, actor TEXT DEFAULT '', attempts INTEGER DEFAULT 0, retry_after TEXT);
CREATE INDEX IF NOT EXISTS history_party ON history(party, day, state);
CREATE UNIQUE INDEX IF NOT EXISTS active_party ON history(party)
WHERE state IN ('review','approved','sending','uncertain','failed');
CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY, at TEXT, actor TEXT, event TEXT, ref TEXT, detail TEXT);
"""

def stamp():
    return datetime.now(timezone.utc).isoformat()

def connect():
    db = sqlite3.connect(setting("FMS_DB",str(ROOT/"credit.db")),timeout=60)
    db.row_factory = sqlite3.Row
    return db

def initialize():
    with transaction() as db:
        db.executescript(SCHEMA)

@contextmanager
def transaction():
    db = connect()
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()

def log(db,actor,event,ref="",detail=""):
    db.execute("INSERT INTO audit(at,actor,event,ref,detail) VALUES(?,?,?,?,?)",(stamp(),actor,event,ref,detail))

def set_source(db,day,valid,detail):
    db.execute("INSERT OR REPLACE INTO source VALUES(1,?,?,?)",(str(day),valid,detail))

def fresh(db,day):
    r = db.execute("SELECT * FROM source").fetchone()
    return bool(r and r["valid"] and r["day"]==str(day))

def receive(db,records,day,actor,allow_empty=False,version=None):
    rows = normalize(records,day)
    if not rows and not allow_empty:
        raise Invalid("Empty snapshot requires explicit confirmation")
    old = {(r["company"],r["bill"]):r["party"] for r in db.execute("SELECT * FROM bills")}
    entries = []
    for r in rows:
        party = json.dumps([r["company"],r["client_id"]],ensure_ascii=False)
        if old.get((r["company"],r["invoice_key"]),party)!=party:
            raise Invalid("Invoice reassigned to a different client")
        entries.append((r["company"],r["invoice_key"],party,json.dumps(r,ensure_ascii=False)))
    if version is not None:
        try:
            captured = datetime.fromisoformat(version)
            if captured.utcoffset() is None or captured > datetime.now(timezone.utc):
                raise ValueError
            if captured.astimezone(ZoneInfo(setting("BUSINESS_TZ","Asia/Kolkata"))).date()!=day:
                raise ValueError
        except (TypeError,ValueError) as e:
            raise Invalid("Expected today's snapshot timestamp with UTC offset, no later than now") from e
        version = captured.astimezone(timezone.utc).isoformat()
        checksum = hashlib.sha256(json.dumps(sorted(entries),ensure_ascii=False).encode()).hexdigest()
        previous = db.execute("SELECT * FROM revisions").fetchone()
        if previous and (version<previous["version"] or
                         (version==previous["version"] and checksum!=previous["digest"])):
            raise Invalid("Older or conflicting snapshot revision")
        db.execute("INSERT OR REPLACE INTO revisions VALUES(1,?,?)",(version,checksum))
    db.execute("DELETE FROM bills")
    db.executemany("INSERT INTO bills VALUES(?,?,?,?)",entries)
    set_source(db,day,1,f"{len(rows)} rows")
    log(db,actor,"snapshot",detail=str(len(rows)))
    return refresh(db,day)

def party_plan(db,day):
    groups = defaultdict(list)
    for rec in db.execute("SELECT * FROM bills ORDER BY company,bill"):
        row = json.loads(rec["data"])
        if row["balance"]:
            groups[rec["party"]].append(row)
    last = {r["party"]:r for r in db.execute(
        "SELECT party,max(completed) last,count(*) count FROM history WHERE state IN ('sent','called') GROUP BY party")}
    for party,rows in groups.items():
        due = [r for r in rows if r["due"]<=str(day)]
        prev = last.get(party)
        last_day = max([prev["last"] if prev else ""]+[r.get("last_followup","") for r in rows])
        next_day = min(r["due"] for r in rows)
        if last_day:
            next_day = max(next_day,str(date.fromisoformat(last_day)+timedelta(days=interval())))
        # After migration a later imported customer appointment takes precedence.
        appointments = [r["next_followup"] for r in rows if r.get("next_followup")]
        if appointments:
            next_day = max(next_day,min(appointments))
        yield party, sorted(due,key=lambda r:(r["due"],r["invoice_key"])), next_day, (prev["count"] if prev else int(bool(last_day)))+1, rows[0]

def valid_email(value):
    return bool(re.fullmatch(r"[A-Za-z0-9_%+'-]+(?:\.[A-Za-z0-9_%+'-]+)*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+",value))

def refresh(db,day):
    by_party = {r["party"]:r for r in db.execute("SELECT * FROM history WHERE state IN ('review','approved','failed','denied') AND day=? ORDER BY rowid",(str(day),))}
    active = set()
    buckets = defaultdict(list)
    blocked = {r["party"]:r for r in db.execute("SELECT * FROM history WHERE state IN ('uncertain','sending')")}
    for party,rows,nxt,stage,contact in party_plan(db,day):
        summary = {k:contact.get(k,"") for k in ("company","client_id","name","phone")}
        summary["next_followup"] = nxt
        if party in blocked:
            buckets["exceptions"].append(dict(summary,id=blocked[party]["id"],reason=blocked[party]["state"]))
            continue
        if nxt>str(day) or not rows:
            buckets["upcoming"].append(summary)
            continue
        prior = by_party.get(party)
        intro = choose(stage>1,str(day))
        msg = render(rows,day,intro,stage)
        packed = json.dumps(msg,sort_keys=True,ensure_ascii=False)
        digest = hashlib.sha256(packed.encode()).hexdigest()
        if prior and prior["digest"]==digest:
            id_, state = prior["id"],prior["state"]
        else:
            db.execute("UPDATE history SET state='superseded' WHERE party=? AND state IN ('review','approved','failed')",(party,))
            id_, state = str(uuid.uuid4()),"review"
            db.execute("INSERT INTO history(id,party,day,state,digest,message) VALUES(?,?,?,?,?,?)",
                       (id_,party,str(day),state,digest,packed))
            log(db,"system","draft",id_)
        active.add(id_)
        bucket = state
        if state=="review" and not valid_email(contact["email"]):
            bucket = "exceptions"
            summary["reason"] = "Missing or invalid recipient; record a call or correct the source"
        buckets[bucket].append(dict(summary,id=id_,digest=digest,total_paise=msg["total_paise"],invoices=len(rows),followup=stage,
                                   retry_after=prior["retry_after"] if prior and prior["id"]==id_ else None))
    for row in db.execute("SELECT id FROM history WHERE state IN ('review','approved','failed')").fetchall():
        if row["id"] not in active:
            db.execute("UPDATE history SET state='superseded' WHERE id=?",(row["id"],))
            log(db,"system","superseded",row["id"])
    return buckets

def queue(db,day):
    ready = fresh(db,day)
    data = refresh(db,day) if ready else {}
    result = {k:data.get(k,[]) for k in ("review","approved","upcoming","denied","failed","exceptions")}
    result["completed_today"] = [dict(r) for r in db.execute("SELECT id,party,actor,state FROM history WHERE state IN ('sent','called') AND completed=?",(str(day),))]
    result["delivery_holds"] = [dict(r) for r in db.execute("SELECT id,party,state,note FROM history WHERE state IN ('sending','uncertain')")]
    src = db.execute("SELECT day,valid,detail FROM source").fetchone()
    return dict(business_date=str(day),fresh=ready,source=dict(src) if src else None,**result)

def record_call(db,ident,digest,actor,note):
    day = today()
    if not fresh(db,day):
        raise Invalid("A current validated source is required")
    refresh(db,day)
    row = db.execute("SELECT * FROM history WHERE id=? AND digest=? AND day=?",
                     (ident,digest,str(day))).fetchone()
    if not row or row["state"] not in ("review","approved","called"):
        raise Invalid("Refresh the queue before recording this call")
    if row["state"]!="called":
        db.execute("UPDATE history SET state='called',completed=?,actor=?,note=? WHERE id=?",
                   (str(day),actor,note,ident))
        log(db,actor,"called",ident,note)

def decision(db,id_,digest,action,actor,note):
    day = today()
    if not fresh(db,day):
        raise Invalid("A current validated source is required")
    row = db.execute("SELECT * FROM history WHERE id=?",(id_,)).fetchone()
    if not row or row["day"]!=str(day) or row["digest"]!=digest:
        raise Invalid("Draft has changed; reload the queue")
    state = {"approve":"approved","deny":"denied","reopen":"review"}[action]
    allowed = {"approve":("review",),"deny":("review","approved"),"reopen":("denied","failed")}[action]
    if row["state"] == state:
        return
    if row["state"] not in allowed:
        raise Invalid("Decision incompatible with current state")
    if action=="approve" and not valid_email(json.loads(row["message"])["recipient"]):
        raise Invalid("Correct the recipient before approving email")
    db.execute("UPDATE history SET state=?,actor=?,note=?,retry_after=NULL WHERE id=?",(state,actor,note,id_))
    log(db,actor,action,id_,note)

