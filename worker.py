import argparse
import logging
import time
from delivery import drain_one
from engine import initialize, log, receive, set_source, transaction
from feeds import Invalid, collect
from settings import setting, today

def cycle():
    if setting("SOURCE_MODE","manual")!="manual":
        with transaction() as db:
            day = today()
            try:
                rows = collect()
                versions = {r.pop("captured_at") for r in rows}
                if len(versions)!=1 or "" in versions:
                    raise Invalid("Connector needs one shared captured_at timestamp for the full export")
                receive(db,rows,day,"connector",version=versions.pop())
            except Exception as e:
                # Connection exceptions may contain private URLs. Persist only safe errors.
                why = str(e) if isinstance(e,Invalid) else type(e).__name__
                set_source(db,day,0,why)
                log(db,"connector","sync_failed",detail=why)
                logging.error("Source sync blocked: %s",why)
                return
    while drain_one():
        pass

if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once",action="store_true")
    args = parser.parse_args()
    initialize()
    while True:
        try:
            cycle()
        except Exception as e:
            logging.error("Worker cycle failed: %s",type(e).__name__)
            if args.once:
                raise
        if args.once:
            break
        time.sleep(max(1,int(setting("POLL_SECONDS","300"))))

