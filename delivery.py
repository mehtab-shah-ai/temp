import json
import re
from base64 import b64decode
import smtplib
import ssl
from contextlib import suppress
from datetime import datetime,timedelta,timezone
from email.message import EmailMessage
from email.utils import formataddr
from engine import fresh, log, refresh, transaction, valid_email
from feeds import Invalid
from settings import setting, today

def transmit(doc, ident):
    host, sender = setting("SMTP_HOST"),doc["sender"]
    if not host or not valid_email(sender):
        raise Invalid("Configure SMTP_HOST and MAIL_FROM")
    email = EmailMessage()
    email["From"] = formataddr((setting("BRAND","ZV Steels"),sender))
    email["To"] = doc["recipient"]
    email["Subject"] = doc["subject"]
    email["Message-ID"] = f'<{ident}@{sender.split("@")[1]}>'
    email.set_content(doc["text"])
    # Keep the exact image bytes the reviewer saw even if branding is later updated.
    image_src = re.search(r'src="data:image/png;base64,([A-Za-z0-9+/=]+)" data-fms-logo="true"',doc["html"])
    if image_src is None:
        raise Invalid("Rebuild the statement with the official logo before sending")
    logo_bytes = b64decode(image_src.group(1),validate=True)
    cid = f'logo.{ident}@{sender.split("@")[1]}'
    mail_html = doc["html"].replace(image_src.group(0),f'src="cid:{cid}"')
    email.add_alternative(mail_html,subtype="html")
    email.get_payload()[-1].add_related(logo_bytes,maintype="image",subtype="png",
        cid=f"<{cid}>",disposition="inline",filename="ZV-Steels.png")
    client = smtplib.SMTP(host,int(setting("SMTP_PORT","587")),timeout=15)
    try:
        client.starttls(context=ssl.create_default_context())
        if setting("SMTP_USER"):
            client.login(setting("SMTP_USER"),setting("SMTP_PASSWORD"))
        try:
            client.send_message(email)
        except (smtplib.SMTPResponseException,smtplib.SMTPRecipientsRefused):
            raise
        except (OSError,smtplib.SMTPServerDisconnected) as exc:
            raise Uncertain from exc
    finally:
        with suppress(OSError):
            client.close()

class Uncertain(Exception):
    pass

def drain_one():
    if setting("DELIVERY_MODE","preview")!="live":
        return False
    with transaction() as db:
        day = today()
        if not fresh(db,day):
            return False
        refresh(db,day)
        row = db.execute("""SELECT * FROM history WHERE state='approved' AND day=?
            AND (retry_after IS NULL OR retry_after<=?) ORDER BY rowid LIMIT 1""",
            (str(day),datetime.now(timezone.utc).isoformat())).fetchone()
        if not row:
            return False
        db.execute("UPDATE history SET state='sending',attempts=attempts+1 WHERE id=?",(row["id"],))
        log(db,"worker","claimed",row["id"])
    # The durable claim survives process death. Serialize final validation and SMTP handoff
    # with imports. Other workers cannot claim this client even after a restart.
    with transaction() as db:
        current = db.execute("SELECT state FROM history WHERE id=?",(row["id"],)).fetchone()
        if current["state"]!="sending":
            return True
        message = json.loads(row["message"])
        retry = None
        live_rows = [json.loads(r[0]) for r in db.execute("SELECT data FROM bills WHERE party=?",(row["party"],))]
        live_rows = sorted((r for r in live_rows if r["balance"] and r["due"]<=str(day)),key=lambda r:(r["due"],r["invoice_key"]))
        if day!=today() or not fresh(db,day) or live_rows!=message["rows"]:
            state,reason = "superseded","Source changed before handoff"
        else:
            try:
                transmit(message,row["id"])
                state,reason = "sent","SMTP accepted"
            except Uncertain:
                state,reason = "uncertain","Verify Message-ID with the mailbox before resolving"
            except (Invalid,ValueError,OSError,smtplib.SMTPException) as exc:
                state,reason = "failed",type(exc).__name__
                temporary = isinstance(exc,(TimeoutError,ConnectionError,smtplib.SMTPServerDisconnected))
                if isinstance(exc,smtplib.SMTPResponseException):
                    temporary = 400<=exc.smtp_code<500
                attempt = row["attempts"]+1
                if temporary and attempt<int(setting("MAX_SEND_ATTEMPTS","3")):
                    delay = min(3600,60 * 2**min(attempt-1,6))
                    retry = (datetime.now(timezone.utc)+timedelta(seconds=delay)).isoformat()
                    state,reason = "approved",f"Temporary failure; retry after {retry}"
        db.execute("UPDATE history SET state=?,note=?,completed=?,retry_after=? WHERE id=?",
                   (state,reason,str(day) if state=="sent" else None,retry,row["id"]))
        log(db,"worker",state,row["id"],reason)
    return True

