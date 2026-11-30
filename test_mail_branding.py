import base64
import os
import re
import unittest
from datetime import date
from unittest.mock import patch

from delivery import transmit
from statement import LOGO_PATH, render


class MailBranding(unittest.TestCase):
    def test_approved_logo_survives_mime_conversion(self):
        sample = dict(invoice="T/1", product="HRC", issued="2026-11-01",
                      due="2026-11-26", amount=4100, balance=3700,
                      company="ZV Steels", name="Buyer & Sons", email="buyer@example.invalid")
        with patch.dict(os.environ, MAIL_FROM="accounts@example.invalid", SMTP_HOST="smtp.example.invalid"):
            draft = render([sample], date(2026,11,26), "Please review your balance.", 1)
            self.assertIn("Buyer &amp; Sons", draft["html"])
            self.assertIn("Due today", draft["html"])
            self.assertIn("1 open invoice", draft["html"])
            with patch("delivery.smtplib.SMTP") as smtp:
                transmit(draft, "test-id")
            email = smtp.return_value.send_message.call_args.args[0]

        html = email.get_body(preferencelist=("html",)).get_content()
        image, = [part for part in email.walk() if part.get_content_type()=="image/png"]
        self.assertEqual(image.get_content_disposition(), "inline")
        self.assertIn("cid:" + image["Content-ID"].strip("<>"), html)
        self.assertNotIn("data:image", html)
        self.assertIn("₹37.00", email.get_body(preferencelist=("plain",)).get_content())
        encoded = re.search(r"data:image/png;base64,([^\"]+)", draft["html"]).group(1)
        self.assertEqual(image.get_payload(decode=True), base64.b64decode(encoded))
        self.assertEqual(image.get_payload(decode=True), LOGO_PATH.read_bytes())
