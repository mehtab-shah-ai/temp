import json
from fastapi import Depends
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from engine import queue, transaction
from settings import ROOT, setting, today

def install(app, access):
    web = ROOT / "web"
    app.mount("/assets", StaticFiles(directory=web/"assets"), name="assets")
    app.mount("/ui", StaticFiles(directory=web), name="ui")

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(web/"index.html",headers={"Cache-Control":"no-cache"})

    @app.get("/workspace/session")
    def session(user=Depends(access(None))):
        profile=json.loads(setting("FMS_USERS","{}"))[user]
        return {"user":user,"roles":profile["roles"],"demo":getattr(app.state,"demo",False),
                "delivery":setting("DELIVERY_MODE","preview"),"business_date":str(today())}

    @app.get("/workspace/start")
    def start():
        return {"demo":getattr(app.state,"demo",False)}

    @app.get("/workspace/overview")
    def overview(user=Depends(access("review"))):
        day=today()
        with transaction() as db:
            result=queue(db,day)
            open_bills=[]
            parties={}
            for record in db.execute("SELECT party,data FROM bills"):
                bill=json.loads(record["data"])
                if bill["balance"]:
                    open_bills.append(bill)
                    parties.setdefault(record["party"],[]).append(bill)
            for section in ("completed_today","delivery_holds"):
                for row in result[section]:
                    doc=json.loads(db.execute("SELECT message FROM history WHERE id=?",(row["id"],)).fetchone()[0])
                    bill=doc["rows"][0]
                    row.update(name=bill["name"],company=bill["company"],client_id=bill["client_id"],
                               total_paise=doc["total_paise"],followup=doc["followup"],invoices=len(doc["rows"]))
            for row in result["upcoming"]:
                bills=parties[json.dumps([row["company"],row["client_id"]],ensure_ascii=False)]
                row.update(invoices=len(bills),total_paise=sum(r["balance"] for r in bills))
            result["portfolio"]={"total":sum(r["balance"] for r in open_bills),
                "overdue":sum(r["balance"] for r in open_bills if r["due"]<str(day)),
                "customers":len(parties),"open_invoices":len(open_bills),
                "overdue_invoices":sum(r["due"]<str(day) for r in open_bills)}
            return result

