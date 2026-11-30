from base64 import b64encode
from datetime import date
from html import escape
from pathlib import Path
from string import Template
from settings import ROOT, setting

LOGO_PATH = ROOT / "web" / "assets" / "logo.png"


def brand_logo():
    encoded = b64encode(LOGO_PATH.read_bytes()).decode("ascii")
    return (f'<img src="data:image/png;base64,{encoded}" data-fms-logo="true" '
            'width="112" alt="ZV STEELS PVT. LTD." '
            'style="display:block;width:112px;max-width:100%;height:auto;border:0">')


def display_date(iso_date):
    return date.fromisoformat(iso_date).strftime("%d %b %Y")


def invoice_line(row, day):
    days = (day - date.fromisoformat(row["due"])).days
    age = "Due today" if days == 0 else f"{days} day{'s' if days != 1 else ''} overdue"
    cell = "padding:13px 8px;vertical-align:top;border-bottom:1px solid #dce5ee;"
    detail = "display:block;margin-top:4px;color:#566a7d;font-size:12px;font-weight:normal"
    return f"""<tr>
      <td style="{cell}overflow-wrap:anywhere"><strong>{escape(row['invoice'])}</strong>
        <span style="{detail}">{escape(row['product'])} · {display_date(row['issued'])}</span></td>
      <td style="{cell}">{display_date(row['due'])}<span style="{detail}">{age}</span></td>
      <td align="right" style="{cell}"><strong>{money(row['balance'])}</strong>
        <span style="{detail}">of {money(row['amount'])}</span></td>
    </tr>"""

def money(paise):
    whole, fraction = divmod(paise, 100)
    digits = str(whole)
    blocks = [digits[-3:]]
    left = digits[:-3]
    while left:
        blocks.insert(0, left[-2:])
        left = left[:-2]
    return "₹" + ",".join(blocks) + f".{fraction:02}"

def render(rows, day, intro, stage):
    row = rows[0]
    brand = setting("BRAND", "ZV Steels")
    sender = setting("MAIL_FROM")
    sign = setting("SIGNATURE", "Accounts Receivable")
    head = ["Invoice / product", "Invoice date", "Due date", "Days late", "Invoice value", "Outstanding"]
    values = [[r["invoice"] + " · " + r["product"], r["issued"], r["due"],
               str((day - date.fromisoformat(r["due"])).days), money(r["amount"]), money(r["balance"])] for r in rows]
    total = sum(r["balance"] for r in rows)
    billed = sum(r["amount"] for r in rows)
    greeting = "Dear " + row["name"] + ","
    closing = setting("CLOSING", "If payment has already been made, please reply with the payment reference so we can reconcile your account.")
    subject = Template(setting("SUBJECT_TEMPLATE","$brand | Outstanding statement | $customer | $day")).substitute(
        brand=brand,customer=row["name"],day=day.isoformat(),company=row["company"],stage=stage)
    text = "\n".join([brand, row["company"], greeting, intro, " | ".join(head),
                      *[" | ".join(v) for v in values], "Total invoiced " + money(billed),
                      "Total outstanding " + money(total), closing, sign, brand])
    def cells(items, tag, style):
        return "".join(f'<{tag} style="padding:9px;text-align:left;{style}">{escape(x)}</{tag}>' for x in items)
    body = "".join('<tr>' + cells(v, "td", "border-bottom:1px solid #dce4eb") + '</tr>' for v in values)
    layout = Path(setting("EMAIL_TEMPLATE",str(ROOT/"email-template.html"))).read_text(encoding="utf-8")
    logo = brand_logo()
    # Existing customized templates also receive the official letterhead.
    template = Template(layout)
    if "logo" not in template.get_identifiers():
        template = Template("$logo" + layout)
    html = template.substitute(logo=logo,invoice_rows="".join(invoice_line(r,day) for r in rows),
        invoice_count=f"{len(rows)} open invoice{'s' if len(rows)!=1 else ''}",
        billed=money(billed),statement_day=display_date(day.isoformat()),customer=escape(row["name"]),
        brand=escape(brand),company=escape(row["company"]),
        day=day.isoformat(),greeting=escape(greeting),intro=escape(intro),closing=escape(closing),
        signature=escape(sign),headers=cells(head,"th","color:#163f47"),rows=body,
        totals=cells([money(billed),money(total)],"td","font-weight:bold"),total=money(total))
    return dict(recipient=row["email"], sender=sender, subject=subject, html=html, text=text,
                rows=rows, total_paise=total, invoiced_paise=billed, followup=stage)

