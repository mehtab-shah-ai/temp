import os
import tempfile
import unittest
from datetime import date, timedelta
from unittest.mock import Mock, patch
from fastapi.testclient import TestClient
from api import app
from delivery import drain_one, Uncertain
from engine import initialize, queue, receive, stamp, transaction
from feeds import Invalid, amount, mapped
from settings import today
from copywriter import choose

def invoice(number="ST/2526/000818",total="514350.00",balance="32852.00",product="HRC"):
    d = today()
    return mapped(dict(company="Test entity",client_id="C1",name="Test buyer",email="buyer@example.invalid",
        invoice=number,product=product,issued=str(d-timedelta(days=70)),due=str(d-timedelta(days=10)),
        amount=total,balance=balance,currency="INR",as_of=str(d)),{})

class Workflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ,dict(FMS_DB=self.tmp.name+"/test.db",AI_ENABLED="false",
            SOURCE_MODE="manual",DELIVERY_MODE="preview",FOLLOWUP_DAYS="3",MAIL_FROM="accounts@example.invalid",
            FMS_USERS='{"crm":{"token":"review","roles":["review","resolve"]},"accounts":{"token":"import","roles":["import"]}}'))
        env.start()
        self.addCleanup(env.stop)
        initialize()
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.headers = {"Authorization":"Bearer review"}
    def ingest(self,rows):
        return self.client.post("/snapshots",headers={"Authorization":"Bearer import"},json={"complete":True,"captured_at":stamp(),"rows":rows})
    def work(self):
        return self.client.get("/queue",headers=self.headers).json()
    def vote(self,row,action="approve"):
        return self.client.post("/decisions",headers=self.headers,json=[dict(id=row["id"],digest=row["digest"],action=action)])
    def test_grouped_lifecycle(self):
        a,b = invoice(),invoice("ST/2627/000380","1434745","734745","HRPO")
        self.assertEqual(self.ingest([a,b]).status_code,200)
        item, = self.work()["review"]
        msg = self.client.get("/drafts/"+item["id"],headers=self.headers).json()["message"]
        self.assertEqual(msg["total_paise"],76759700)
        self.assertEqual(msg["invoiced_paise"],194909500)
        self.assertIn("₹7,67,597.00",msg["html"])
        self.assertIn("HRPO",msg["text"])
        self.assertEqual(self.vote(item).status_code,200)
        self.assertFalse(drain_one())
        with patch.dict(os.environ,DELIVERY_MODE="live"), patch("delivery.transmit") as mail:
            self.assertTrue(drain_one())
            self.assertFalse(drain_one())
            mail.assert_called_once()
        self.assertEqual(len(self.work()["completed_today"]),1)
        for delta,expected in [(2,0),(3,1),(6,1)]:
            d = today()+timedelta(days=delta)
            with transaction() as db:
                receive(db,[dict(a,as_of=str(d)),dict(b,as_of=str(d),balance="0")],d,"test")
                q = queue(db,d)
                self.assertEqual(len(q["review"]),expected)
                if expected:
                    self.assertEqual(q["review"][0]["invoices"],1)
                    self.assertEqual(q["review"][0]["followup"],2)
    def test_reapproval_and_settlement(self):
        row = invoice()
        self.ingest([row])
        old, = self.work()["review"]
        self.vote(old)
        self.ingest([dict(row,balance="120.42",email="new@example.invalid")])
        self.assertEqual(self.vote(old).status_code,409)
        new, = self.work()["review"]
        self.assertEqual(new["total_paise"],12042)
        self.vote(new,"deny")
        self.assertEqual(len(self.work()["denied"]),1)
        self.assertFalse(self.work()["review"])
        self.vote(new,"reopen")
        self.vote(new)
        self.ingest([dict(row,balance="0")])
        self.assertFalse(self.work()["approved"])
        self.assertFalse(self.work()["upcoming"])
    def test_invalid_snapshot_and_access(self):
        a=invoice()
        self.ingest([a])
        item, = self.work()["review"]
        self.vote(item)
        self.assertEqual(self.ingest([a,a]).status_code,422)
        self.assertFalse(self.work()["fresh"])
        with patch.dict(os.environ,DELIVERY_MODE="live"),patch("delivery.transmit") as send:
            self.assertFalse(drain_one())
            send.assert_not_called()
        self.assertEqual(self.client.get("/queue").status_code,403)
        self.assertEqual(self.client.post("/snapshots",headers=self.headers,json={"complete":True,"rows":[]}).status_code,403)
        for val in ("1.001","1,2,3","NaN","-1","1e5"):
            with self.assertRaises(Invalid):
                amount(val)
    def test_unknown_delivery_and_recovery(self):
        self.ingest([invoice()])
        item, = self.work()["review"]
        self.vote(item)
        with patch.dict(os.environ,DELIVERY_MODE="live"),patch("delivery.transmit",side_effect=Uncertain):
            self.assertTrue(drain_one())
            self.assertFalse(drain_one())
        self.assertEqual(self.work()["delivery_holds"][0]["state"],"uncertain")
        resp=self.client.post("/delivery/"+item["id"]+"/resolve",headers=self.headers,
            json={"accepted":True,"evidence":"Mailbox acceptance log","handoff_date":str(today())})
        self.assertEqual(resp.status_code,200)
        self.assertEqual(len(self.work()["completed_today"]),1)
    def test_future_missing_and_other_clients(self):
        a=invoice()
        b=dict(a,client_id="B",invoice="B1",email="")
        c=dict(a,invoice="C1",due=str(today()+timedelta(days=4)))
        self.ingest([a,b,c])
        q=self.work()
        self.assertEqual(q["review"][0]["invoices"],1)
        self.assertEqual(q["exceptions"][0]["client_id"],"B")
        self.ingest([b,c])
        self.assertFalse(self.work()["review"])
        self.assertEqual(len(self.work()["upcoming"]),1)
    def test_ai_secondary_and_offline(self):
        import requests
        ok=Mock(status_code=200)
        ok.json.return_value={"candidates":[{"content":{"parts":[{"text":"B"}]}}]}
        busy=Mock(status_code=429)
        with patch.dict(os.environ,AI_ENABLED="true",GROQ_API_KEY="dummy",GEMINI_API_KEY="dummy",GEMINI_API_KEY_SECONDARY="dummy2"),patch("copywriter.requests.post",side_effect=[busy,requests.Timeout(),ok]) as post:
            self.assertIn("following up",choose(False,"test-ai"))
            self.assertEqual(post.call_count,3)
        with patch.dict(os.environ,AI_ENABLED="true"),patch("copywriter.requests.post",side_effect=requests.Timeout()):
            self.assertIn("confirm",choose(False,"test-offline"))

    def test_two_workers_cannot_send_twice(self):
        from concurrent.futures import ThreadPoolExecutor
        self.ingest([invoice()])
        self.vote(self.work()["review"][0])
        with patch.dict(os.environ,DELIVERY_MODE="live"),patch("delivery.transmit") as mail:
            with ThreadPoolExecutor(2) as pool:
                outcomes=list(pool.map(lambda _:drain_one(),range(2)))
            self.assertEqual(sorted(outcomes),[False,True])
            mail.assert_called_once()

    def test_temporary_refusal_backs_off(self):
        self.ingest([invoice()])
        self.vote(self.work()["review"][0])
        with patch.dict(os.environ,DELIVERY_MODE="live"),patch("delivery.transmit",side_effect=ConnectionRefusedError):
            self.assertTrue(drain_one())
            self.assertFalse(drain_one())
        self.assertTrue(self.work()["approved"][0]["retry_after"])

    def test_rejected_batch_rolls_back_and_call_clears_queue(self):
        self.ingest([invoice(),dict(invoice(),client_id="C2",invoice="Second",name="Second buyer")])
        first,second=self.work()["review"]
        votes=[dict(id=r["id"],digest=r["digest"],action="approve") for r in (first,second)]
        votes[1]["digest"]="obsolete"
        self.assertEqual(self.client.post("/decisions",headers=self.headers,json=votes).status_code,409)
        self.assertEqual(len(self.work()["review"]),2)
        url="/drafts/"+first["id"]+"/call"
        for _ in range(2):
            self.assertEqual(self.client.post(url,headers=self.headers,json=dict(digest=first["digest"],note="Spoke with accounts")).status_code,200)
        self.assertEqual(len(self.work()["review"]),1)
        self.assertEqual(len(self.work()["completed_today"]),1)

    def test_replayed_snapshot_rejected(self):
        previous=stamp()
        self.ingest([dict(invoice(),balance="0")])
        response=self.client.post("/snapshots",headers={"Authorization":"Bearer import"},
            json=dict(complete=True,captured_at=previous,rows=[invoice()]))
        self.assertEqual(response.status_code,422)
        self.assertFalse(self.work()["fresh"])

    def test_tally_disagreement_blocks_import(self):
        from feeds import collect
        row=invoice()
        with patch.dict(os.environ,SOURCE_MODE="sheet_tally"),patch("feeds.sheets",return_value=[row]),patch("feeds.read_csv",return_value=[dict(row,balance="0")]):
            with self.assertRaisesRegex(Invalid,"disagree"):
                collect()

if __name__=="__main__":
    unittest.main()

