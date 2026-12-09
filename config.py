"""Loads every setting from .env (no third-party package needed).

Values already set in the real environment win over .env, so you can do
`AI_BACKEND=gemini python app.py` for a one-off switch.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)


_load_env_file(BASE_DIR / ".env")


def _get(key, default=""):
    return os.environ.get(key, default)


def _bool(key, default="false"):
    return _get(key, default).strip().lower() in ("1", "true", "yes", "on")


def _path(key, default):
    p = Path(_get(key, default))
    return p if p.is_absolute() else BASE_DIR / p


# AI: Gemini (eyes and ears) -------------------------------------------------
GEMINI_API_KEY = _get("GEMINI_API_KEY")
GEMINI_MODEL = _get("GEMINI_MODEL", "gemini-3.5-flash-lite")  # new keys can no longer use gemini-2.5-flash

# AI: Saksi Reader (trained on Adaption, served by Ollama) -- new in v2 -----
AI_BACKEND = _get("AI_BACKEND", "saksi").strip().lower()  # saksi | gemini
SAKSI_URL = _get("SAKSI_URL", "http://localhost:11434/v1/chat/completions")
SAKSI_MODEL = _get("SAKSI_MODEL", "saksi-reader")

# Storage ---------------------------------------------------------------------
DATABASE_PATH = _path("DATABASE_PATH", "saksi.db")
UPLOAD_DIR = _path("UPLOAD_DIR", "uploads")

# Record rules ----------------------------------------------------------------
CONFIRM_HOURS = float(_get("CONFIRM_HOURS", "48"))
OT_MONTHLY_CAP = float(_get("OT_MONTHLY_CAP", "72"))
MAX_DAY_HOURS = float(_get("MAX_DAY_HOURS", "12"))
# Pay rules (rules.py). Employment Act Part 4, checked on mom.gov.sg in Dec 2026:
# hourly = 12 x basic / (52 x WEEKLY_HOURS); OT = OT_MULTIPLIER x hourly;
# daily = 12 x basic / (52 x DAYS_PER_WEEK); hours past NORMAL_DAY_HOURS are overtime.
NORMAL_DAY_HOURS = float(_get("NORMAL_DAY_HOURS", "8"))
DAYS_PER_WEEK = float(_get("DAYS_PER_WEEK", "6"))
WEEKLY_HOURS = float(_get("WEEKLY_HOURS", "44"))
OT_MULTIPLIER = float(_get("OT_MULTIPLIER", "1.5"))
PAY_TOLERANCE = float(_get("PAY_TOLERANCE", "0.01"))  # smaller differences are payslip rounding
# Part 4 (overtime, rest days) covers workmen earning up to this basic salary; above it no OT claim is made.
PART4_BASIC_LIMIT = float(_get("PART4_BASIC_LIMIT", "4500"))
# Minutes around the start and end of the work day that count as on time (groups.schedule_for, team.py).
CHECK_BUFFER_MIN = float(_get("CHECK_BUFFER_MIN", "15"))
# Company default work hours (HH:MM, 24 h) for a group without its own (groups.schedule_for). 8 h + 1 h lunch.
WORK_START = _get("WORK_START", "08:00").strip() or "08:00"
WORK_END = _get("WORK_END", "17:00").strip() or "17:00"
WORK_END_SAT = _get("WORK_END_SAT", "").strip()  # empty = the same as weekdays
# TADM salary claim limits (deadline.py, MOM and TADM pages checked 9 Dec 2026): within 12 months of the salary
# being due while still employed; within 6 months of the last day after leaving. The Help card turns amber
# under CLAIM_WARN_DAYS.
CLAIM_EMPLOYED_MONTHS = int(_get("CLAIM_EMPLOYED_MONTHS", "12"))
CLAIM_LEFT_MONTHS = int(_get("CLAIM_LEFT_MONTHS", "6"))
CLAIM_WARN_DAYS = int(_get("CLAIM_WARN_DAYS", "60"))
# Pay claims (claims.py): hours the Site Supervisor, then the Site Manager, has to answer. Weekends included.
# For a stage demo set them to a few minutes (0.05 = 3 minutes).
CLAIM_SUPERVISOR_HOURS = float(_get("CLAIM_SUPERVISOR_HOURS", "48"))
CLAIM_MANAGER_HOURS = float(_get("CLAIM_MANAGER_HOURS", "120"))
# Web push (notify.py). Empty = in-app notifications only. Secrets: never commit them (make with `vapid --gen`).
VAPID_PUBLIC_KEY = _get("VAPID_PUBLIC_KEY").strip()
VAPID_PRIVATE_KEY = _get("VAPID_PRIVATE_KEY").strip()
VAPID_SUBJECT = _get("VAPID_SUBJECT", "mailto:team@saksi.example").strip()
# Overtime grace (rules.py): a day's overtime counts only when the check-out is MORE than this many minutes
# after the designated end. An anti-abuse company policy, NOT the law (the Employment Act pays all overtime):
# the minutes left out are still shown and sealed for a caseworker to claim. 0 = off. Default: CHECK_BUFFER_MIN.
OT_GRACE_MIN = float(_get("OT_GRACE_MIN", "") or CHECK_BUFFER_MIN)
# proof.py: an RFC 3161 timestamp authority for the daily anchor (only the root hash is sent). Empty = off.
ANCHOR_TSA_URL = _get("ANCHOR_TSA_URL", "").strip()
SITE_RADIUS_M = float(_get("SITE_RADIUS_M", "300"))
TIMEZONE = _get("TIMEZONE", "Asia/Singapore")

# Sign-up -----------------------------------------------------------------------
# No SMS provider is connected; codes are printed in the server console. A 6-digit
# SMS_DEMO_CODE is used for every phone instead (hackathon demo only).
SMS_DEMO_CODE = _get("SMS_DEMO_CODE").strip()
if SMS_DEMO_CODE and not (len(SMS_DEMO_CODE) == 6 and SMS_DEMO_CODE.isdigit()):
    SMS_DEMO_CODE = ""

# Demo / server ---------------------------------------------------------------
DEMO_MODE = _bool("DEMO_MODE")
# When an AI call fails: true = use the saved demo answer (stage), false = show the failure (testing).
DEMO_FALLBACK = _bool("DEMO_FALLBACK", "true")

# ai/ai.py reads the environment itself, only accepts exactly "true" and "saksi"/"gemini", and has
# its own older default model: pass it the values as read here, so both always agree.
os.environ["DEMO_MODE"] = "true" if DEMO_MODE else "false"
os.environ["DEMO_FALLBACK"] = "true" if DEMO_FALLBACK else "false"
os.environ["AI_BACKEND"] = AI_BACKEND
os.environ["GEMINI_MODEL"] = GEMINI_MODEL
HOST = _get("HOST", "0.0.0.0")
PORT = int(_get("PORT", "5000"))
CORS_ORIGINS = _get("CORS_ORIGINS", "*")
# Sign-in checks on every /api route (guard.py). false = everything open: local testing only.
AUTH_REQUIRED = _bool("AUTH_REQUIRED", "true")
# Password of the seeded staff accounts (manager, director, twc2, mwc). Demo data only.
STAFF_DEMO_PASSWORD = _get("STAFF_DEMO_PASSWORD", "saksi-demo").strip() or "saksi-demo"
