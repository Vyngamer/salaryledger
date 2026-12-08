"""Sign-up, SMS code and PIN routes for the worker app (docs/worker-app-api.md, "Sign-up and PIN").

No SMS provider is connected. Every code is printed in the server console, and when
SMS_DEMO_CODE is set (e.g. 123456 for the hackathon demo) that code is used for every phone.

Flow:  POST /api/auth/sms/send  -> POST /api/auth/sms/verify -> {verify_token}
       POST /api/workers {verify_token, ..., pin} -> {worker, token}
       POST /api/auth/pin-reset {verify_token, pin}   (forgot PIN)

Signing up with a phone that already belongs to a worker (e.g. Rahim's seeded +65 8000 0003)
signs in to that worker on the new phone: their record is kept, only the PIN and language change.
"""
import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from flask import Blueprint, jsonify, request

import config
import db
from common import body, fail, get_db, truthy

auth_bp = Blueprint("auth", __name__)

CODE_TTL = timedelta(minutes=10)
RESEND_AFTER = 60          # seconds before a new code can be sent
CODE_TRIES = 3
VERIFY_TTL = timedelta(minutes=30)
LANGUAGES = ("bn", "ta", "my", "zh", "en")


# --- helpers -------------------------------------------------------------------

def norm_phone(value):
    """'8123 4567', '+65 8123 4567' or '6581234567' -> '+6581234567'. Singapore mobile numbers only."""
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) == 10 and digits.startswith("65"):
        digits = digits[2:]
    if not re.fullmatch(r"[3689]\d{7}", digits):
        fail(400, "phone must be an 8-digit Singapore number", "bad_phone")
    return "+65" + digits


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hash_pin(pin):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200_000).hex()
    return f"pbkdf2_sha256$200000${salt}${digest}"


def valid_pin(value):
    pin = str(value or "")
    if not re.fullmatch(r"\d{4}", pin):
        fail(400, "pin must be 4 digits", "bad_pin")
    return pin


def token_worker_id(conn):
    """Worker id for the request's 'Authorization: Bearer <token>', or None."""
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    row = conn.execute("SELECT worker_id FROM auth_tokens WHERE token_hash=?",
                       (sha(header[7:].strip()),)).fetchone()
    return row["worker_id"] if row else None


def new_code(phone):
    code = config.SMS_DEMO_CODE or f"{secrets.randbelow(10**6):06d}"
    # No SMS provider is connected: the code goes to the server console.
    print(f"[saksi] SMS code for {phone}: {code}", flush=True)
    return code


def use_verify_token(conn, token):
    """Phone number for a valid, unused verify token; the token is used up."""
    if not token:
        fail(400, "verify_token is required", "bad_token")
    row = conn.execute("SELECT * FROM verify_tokens WHERE token_hash=?", (sha(str(token)),)).fetchone()
    if row is None or row["used"] or row["expires_at"] < db.iso(db.now()):
        fail(401, "This code check has expired. Ask for a new code.", "bad_token")
    conn.execute("UPDATE verify_tokens SET used=1 WHERE token_hash=?", (row["token_hash"],))
    return row["phone"]


# --- SMS code -------------------------------------------------------------------

@auth_bp.post("/api/auth/sms/send")
def sms_send():
    """{phone} -> {resend_in, tries}. Within RESEND_AFTER seconds the same code stays valid."""
    conn = get_db()
    phone = norm_phone(body().get("phone"))
    now = db.now()
    row = conn.execute("SELECT * FROM sms_codes WHERE phone=?", (phone,)).fetchone()
    if row and row["expires_at"] > db.iso(now):
        waited = (now - db.parse_time(row["sent_at"])).total_seconds()
        if waited < RESEND_AFTER:
            return jsonify(resend_in=int(RESEND_AFTER - waited), tries=row["tries_left"])
    code = new_code(phone)
    conn.execute("INSERT INTO sms_codes (phone, code_hash, tries_left, sent_at, expires_at) VALUES (?, ?, ?, ?, ?) "
                 "ON CONFLICT(phone) DO UPDATE SET code_hash=excluded.code_hash, tries_left=excluded.tries_left, "
                 "sent_at=excluded.sent_at, expires_at=excluded.expires_at",
                 (phone, sha(phone + code), CODE_TRIES, db.iso(now), db.iso(now + CODE_TTL)))
    return jsonify(resend_in=RESEND_AFTER, tries=CODE_TRIES)


@auth_bp.post("/api/auth/sms/call")
def sms_call():
    """{phone} -> {ok}. A voice call would read the current code out; here it goes to the console."""
    conn = get_db()
    phone = norm_phone(body().get("phone"))
    row = conn.execute("SELECT * FROM sms_codes WHERE phone=?", (phone,)).fetchone()
    if row is None or row["expires_at"] <= db.iso(db.now()):
        fail(400, "Ask for a code first.", "no_code")
    print(f"[saksi] Voice call requested for {phone} (no call provider connected; the code was printed above)",
          flush=True)
    return jsonify(ok=True)


@auth_bp.post("/api/auth/sms/verify")
def sms_verify():
    """{phone, code} -> {verify_token}. Errors: wrong_code {tries_left}, too_many_tries, code_expired."""
    conn = get_db()
    b = body()
    phone = norm_phone(b.get("phone"))
    code = re.sub(r"\D", "", str(b.get("code") or ""))
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT * FROM sms_codes WHERE phone=?", (phone,)).fetchone()
        if row is None or row["expires_at"] <= db.iso(db.now()):
            fail(400, "This code has expired. Ask for a new one.", "code_expired")
        if row["tries_left"] <= 0:
            fail(429, "Too many wrong codes. Ask for a new one.", "too_many_tries", tries_left=0)
        if not hmac.compare_digest(sha(phone + code), row["code_hash"]):
            left = row["tries_left"] - 1
            conn.execute("UPDATE sms_codes SET tries_left=? WHERE phone=?", (left, phone))
            conn.execute("COMMIT")
            if left <= 0:
                fail(429, "Too many wrong codes. Ask for a new one.", "too_many_tries", tries_left=0)
            fail(400, "Wrong code.", "wrong_code", tries_left=left)
        token = secrets.token_urlsafe(24)
        conn.execute("DELETE FROM sms_codes WHERE phone=?", (phone,))
        conn.execute("INSERT INTO verify_tokens (token_hash, phone, expires_at) VALUES (?, ?, ?)",
                     (sha(token), phone, db.iso(db.now() + VERIFY_TTL)))
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    return jsonify(verify_token=token)


# --- sign-up and PIN --------------------------------------------------------------

def _number(b, key, lo, hi, cast=float):
    try:
        v = cast(b.get(key))
    except (TypeError, ValueError):
        fail(400, f"{key} must be a number", "bad_" + key)
    if not lo <= v <= hi:
        fail(400, f"{key} must be between {lo} and {hi}", "bad_" + key)
    return v


@auth_bp.post("/api/workers")
def register():
    """{verify_token, name, phone, basic_monthly, hours_per_day, pay_day, days_per_week, language,
        pin, company_code, consent} -> {worker, token}"""
    conn = get_db()
    b = body()
    name = str(b.get("name") or "").strip()
    if not 1 <= len(name) <= 80:
        fail(400, "name is required", "bad_name")
    phone = norm_phone(b.get("phone"))
    basic = _number(b, "basic_monthly", 1, 50000)
    hours = _number(b, "hours_per_day", 1, 16)
    pay_day = _number(b, "pay_day", 1, 31, int)
    days = _number(b, "days_per_week", 1, 7)
    if days not in (5, 5.5, 6):
        fail(400, "days_per_week must be 5, 5.5 or 6", "bad_days_per_week")
    language = b.get("language") or "en"
    if language not in LANGUAGES:
        fail(400, "language must be one of " + ", ".join(LANGUAGES), "bad_language")
    pin = valid_pin(b.get("pin"))
    if not truthy(b.get("consent")):
        fail(400, "consent is required", "no_consent")
    company_code = (str(b.get("company_code") or "").strip().upper() or None)

    conn.execute("BEGIN IMMEDIATE")
    try:
        if use_verify_token(conn, b.get("verify_token")) != phone:
            fail(400, "phone does not match the number that was checked", "bad_phone")
        now = db.iso(db.now())
        existing = conn.execute("SELECT id FROM workers WHERE phone=?", (phone,)).fetchone()
        if existing:  # same person on a new phone: keep the record, set the new PIN and language
            worker_id = existing["id"]
            conn.execute("UPDATE workers SET pin_hash=?, language=?, consent_at=? WHERE id=?",
                         (hash_pin(pin), language, now, worker_id))
        else:
            worker_id = conn.execute(
                "INSERT INTO workers (name, language, basic_salary, phone, hours_per_day, pay_day, days_per_week, "
                "company_code, consent_at, pin_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (name, language, basic, phone, hours, pay_day, days, company_code, now, hash_pin(pin))).lastrowid
        token = secrets.token_urlsafe(32)
        conn.execute("INSERT INTO auth_tokens (token_hash, worker_id, created_at) VALUES (?, ?, ?)",
                     (sha(token), worker_id, now))
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    worker = db.public_worker(conn.execute("SELECT * FROM workers WHERE id=?", (worker_id,)).fetchone())
    return jsonify(worker=worker, token=token, existing=bool(existing)), 201


@auth_bp.post("/api/auth/pin-reset")
def pin_reset():
    """{verify_token, pin} -> {ok}: new PIN after a "forgot PIN" SMS check."""
    conn = get_db()
    b = body()
    pin = valid_pin(b.get("pin"))
    conn.execute("BEGIN IMMEDIATE")
    try:
        phone = use_verify_token(conn, b.get("verify_token"))
        row = conn.execute("SELECT id FROM workers WHERE phone=?", (phone,)).fetchone()
        if row is None:
            fail(404, "No worker has this phone number. Sign up first.", "no_worker")
        conn.execute("UPDATE workers SET pin_hash=? WHERE id=?", (hash_pin(pin), row["id"]))
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    return jsonify(ok=True)
