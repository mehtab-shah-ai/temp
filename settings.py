import json
import os
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
def setting(name, default=""):
    return os.environ.get(name, default)

def today():
    return datetime.now(ZoneInfo(setting("BUSINESS_TZ", "Asia/Kolkata"))).date()

def interval():
    days = int(setting("FOLLOWUP_DAYS", "3"))
    if days < 1:
        raise ValueError("FOLLOWUP_DAYS must be positive")
    return days

def mapping():
    return json.loads(setting("COLUMN_MAP", "{}"))

