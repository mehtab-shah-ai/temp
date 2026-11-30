"""Loopback-only, disposable demonstration. Run python demo.py."""
import os
import secrets
import json
from datetime import timedelta
from tempfile import TemporaryDirectory

def launch():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=8042)
    args=parser.parse_args()
    with TemporaryDirectory(prefix="zv-workspace-") as tmp:
        token=secrets.token_urlsafe(32)
        os.environ.update(FMS_DB=os.path.join(tmp,"demo.db"),DELIVERY_MODE="preview",AI_ENABLED="false",
            SOURCE_MODE="manual",COLUMN_MAP="{}",SOURCE_DATE_FORMAT="%Y-%m-%d",FOLLOWUP_DAYS="3",
            MAIL_FROM="accounts@example.invalid",FMS_USERS=json.dumps({"Demo reviewer":{"roles":["import","review","resolve"],"token":token}}))
        from api import app
        from starlette.middleware.trustedhost import TrustedHostMiddleware
        from fastapi.responses import JSONResponse
        from engine import initialize,receive,transaction,record_call,decision,stamp
        from feeds import mapped
        from settings import today
        import uvicorn
        app.state.demo=True
        app.add_middleware(TrustedHostMiddleware,allowed_hosts=["localhost","127.0.0.1"])
        @app.get("/demo-session",include_in_schema=False)
        def demo_session():
            return JSONResponse({"token":token},headers={"Cache-Control":"no-store"})
        initialize()
        day=today()
        names=["Aarav Engineering","Bharat Metal Works","Crescent Fabricators","Deccan Steelworks",
               "Evergreen Components","Frontier Alloys","Indus Precision","Meridian Industries",
               "Northline Metals","Prism Engineering","Summit Structures","Western Tube Works"]
        rows=[]
        for i,name in enumerate(names):
            for j in range(1+i%3):
                due=day+timedelta(days=3 if i==10 else -(i+j)*2)
                balance=48250+(i*5703+j*6350)
                rows.append(mapped(dict(company="ZV Steels Pvt. Ltd.",client_id=f"ZV-{1042+i}",
                    name=name,email=f"accounts-{i}@example.invalid",invoice=f"ST/{day.year}/{628+i*3+j:06}",
                    product=["HRC","CRCA","HRPO"][(i+j)%3],currency="INR",balance=str(balance),
                    amount=str(balance+11500*i),issued=str(due-timedelta(days=45)),due=str(due),as_of=str(day),
                    last_followup=str(day-timedelta(days=6)) if i%3==1 else ""),{}))
        with transaction() as db:
            q=receive(db,rows,day,"demo source",version=stamp())
            for item in q["review"]:
                if item["name"] in (names[8],names[9]):
                    record_call(db,item["id"],item["digest"],"Demo reviewer","Payment update requested by phone")
                elif item["name"]==names[11]:
                    decision(db,item["id"],item["digest"],"approve","Demo reviewer","Reviewed in preview mode")
        uvicorn.run(app,host="127.0.0.1",port=args.port,access_log=False)

if __name__=="__main__":
    launch()

