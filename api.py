import hmac
import json
from contextlib import asynccontextmanager
from typing import Literal
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from engine import (decision, fresh, initialize, log, queue, receive, record_call, refresh, set_source,
                    transaction)
from feeds import Invalid, mapped
from settings import mapping, setting, today

@asynccontextmanager
async def lifespan(app):
    initialize()
    yield

app = FastAPI(title="ZV Steels Credit Control", lifespan=lifespan)
bearer = HTTPBearer()

def access(role):
    def verify(credentials: HTTPAuthorizationCredentials = Depends(bearer)):
        # Map named credentials to roles. Identity is never accepted from the body.
        for user,profile in json.loads(setting("FMS_USERS","{}")).items():
            if profile.get("token") and hmac.compare_digest(profile["token"].encode(),credentials.credentials.encode()):
                if role and role not in profile["roles"]:
                    raise HTTPException(403,"Role required")
                return user
        raise HTTPException(401,"Invalid credential")
    return verify

@app.get("/health")
def health():
    return {"status":"ok","delivery_mode":setting("DELIVERY_MODE","preview")}

class Snapshot(BaseModel):
    captured_at: str
    rows: list[dict[str,str]]
    complete: Literal[True]
    confirm_empty: bool = False

@app.post("/snapshots")
def snapshot(body:Snapshot,user=Depends(access("import"))):
    if setting("SOURCE_MODE","manual")!="manual":
        raise HTTPException(409,"Configured connector owns the source")
    day = today()
    with transaction() as db:
        try:
            receive(db,[mapped(r,mapping()) for r in body.rows],day,user,body.confirm_empty,body.captured_at)
        except Invalid as e:
            set_source(db,day,0,str(e))
            log(db,user,"snapshot_rejected",detail=str(e))
            error = str(e)
        else:
            return {"rows":len(body.rows),"business_date":str(day)}
    raise HTTPException(422,error)

@app.get("/queue")
def work(user=Depends(access("review"))):
    with transaction() as db:
        return queue(db,today())

@app.get("/drafts/{ident}")
def preview(ident:str,user=Depends(access("review"))):
    with transaction() as db:
        row = db.execute("SELECT * FROM history WHERE id=?",(ident,)).fetchone()
        if not row:
            raise HTTPException(404,"Unknown draft")
        return dict(id=ident,digest=row["digest"],state=row["state"],day=row["day"],message=json.loads(row["message"]))

class Vote(BaseModel):
    id: str
    digest: str
    action: Literal["approve","deny","reopen"]
    note: str = Field("",max_length=1000)

@app.post("/decisions")
def decisions(votes:list[Vote],user=Depends(access("review"))):
    if not votes or len({v.id for v in votes})!=len(votes):
        raise HTTPException(422,"Provide one decision per selected draft")
    try:
        with transaction() as db:
            if fresh(db,today()):
                refresh(db,today())
            for vote in votes:
                decision(db,vote.id,vote.digest,vote.action,user,vote.note)
    except Invalid as e:
        raise HTTPException(409,str(e)) from e
    return {"recorded":len(votes)}

class Resolution(BaseModel):
    accepted: bool
    evidence: str = Field(min_length=5,max_length=1000)
    handoff_date: str

class Call(BaseModel):
    digest: str
    note: str = Field(min_length=1,max_length=1000)

@app.post("/drafts/{ident}/call")
def complete_call(ident:str,body:Call,user=Depends(access("review"))):
    try:
        with transaction() as db:
            record_call(db,ident,body.digest,user,body.note)
    except Invalid as e:
        raise HTTPException(409,str(e)) from e
    return {"state":"called"}

@app.post("/delivery/{ident}/resolve")
def resolve(ident:str,body:Resolution,user=Depends(access("resolve"))):
    from datetime import date
    with transaction() as db:
        row = db.execute("SELECT * FROM history WHERE id=?",(ident,)).fetchone()
        if not row or row["state"] not in ("sending","uncertain"):
            raise HTTPException(409,"Only an unresolved handoff can be reconciled")
        try:
            when = date.fromisoformat(body.handoff_date)
        except ValueError:
            raise HTTPException(422,"Use an ISO date")
        if not row["day"]<=when.isoformat()<=str(today()):
            raise HTTPException(422,"Date outside handoff window")
        state = "sent" if body.accepted else "failed"
        db.execute("UPDATE history SET state=?,completed=?,note=? WHERE id=?",
                   (state,when.isoformat() if body.accepted else None,body.evidence,ident))
        log(db,user,"reconciled_"+state,ident,body.evidence)
    return {"state":state}

@app.get("/audit")
def audit(after:int=0,user=Depends(access("review"))):
    with transaction() as db:
        return [dict(r) for r in db.execute("SELECT * FROM audit WHERE seq>? ORDER BY seq LIMIT 250",(after,))]

from workspace import install
from ui_routes import make_router

install(app,access)
app.include_router(make_router(access))

