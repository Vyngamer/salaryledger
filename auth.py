"""Sign-up, SMS code and PIN routes for the worker app (docs/worker-app-api.md, "Sign-up and PIN").

No SMS provider is connected. Every code is printed in the server console, and when
SMS_DEMO_CODE is set (e.g. 123456 for the hackathon demo) that code is used for every phone.

Flow:  POST /api/auth/sms/send  -> POST /api/auth/sms/verify -> {verify_token}
       POST /api/workers {verify_token, ..., pin} -> {worker, token}
       POST /api/auth/pin-reset {verify_token, pin}   (forgot PIN)

Staff-list sign-up (the company uploads its staff list; see the companies and staff_list tables):
       POST /api/auth/staff-lookup {company_code, employee_no} -> {found, role, name_masked, company, site, phone_last4}
       POST /api/auth/sms/send and /sms/verify take {company_code, employee_no} instead of {phone}: the code
            goes to the phone number on the list. verify also returns `me` (who is on the list), and for a
            manager or project director ("boss") a staff `token`: they have no PIN.

Signing up with a phone that already belongs to a worker (e.g. Rahim's seeded +65 8000 0003)
signs in to that worker on the new phone: their record is kept, only the PIN and language change.

Signing in again:
       POST /api/auth/login {phone, pin} -> {worker, token}            (worker, 4-digit PIN)
       POST /api/auth/login {verify_token, pin} -> {worker, token}     (same, after an SMS code on a new phone)
       POST /api/staff/login {username, password} -> {staff, token, expires_at}   (manager,
            director, caseworker; the token lasts STAFF_TOKEN_HOURS)
       GET  /api/auth/me -> {kind: "worker"|"staff", worker|staff}
       POST /api/auth/logout -> {ok}                                    (ends this token)
After LOGIN_TRIES wrong PINs or passwords in a row, that phone or username is locked for
LOGIN_LOCK_MINUTES (error "locked", with retry_in seconds). Every other /api route needs
'Authorization: Bearer <token>' (see guard.py for who may call what).
"""
import hashlib
import hmac
import re
import secrets
from datetime import timedelta

from flask import Blueprint, g, jsonify, request

import config
import db
from common import body, fail, get_db, truthy

auth_bp = Blueprint("auth", __name__)

CODE_TTL = timedelta(minutes=10)
RESEND_AFTER = 60          # seconds before a new code can be sent
CODE_TRIES = 3
VERIFY_TTL = timedelta(minutes=30)
LANGUAGES = ("bn", "ta", "my", "zh", "en")
LOGIN_TRIES = 5            # wrong PINs / passwords in a row before a lock-out (the app's PIN_TRIES)
LOGIN_LOCK = timedelta(minutes=15)
STAFF_TOKEN_TTL = timedelta(hours=12)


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
    """Salted PBKDF2 hash of a PIN or a staff password."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 200_000).hex()
    return f"pbkdf2_sha256$200000${salt}${digest}"


# Compared against when the phone or username does not exist, so both cases take the same time.
_DUMMY_HASH = hash_pin("0000")


def check_pin(pin, stored):
    """True if `pin` (or password) matches a hash_pin() value."""
    try:
        algo, rounds, salt, digest = (stored or _DUMMY_HASH).split("$")
        test = hashlib.pbkdf2_hmac("sha256", str(pin).encode(), bytes.fromhex(salt), int(rounds)).hex()
    except (ValueError, TypeError):
        return False
    return bool(stored) and algo == "pbkdf2_sha256" and hmac.compare_digest(test, digest)


def valid_pin(value):
    pin = str(value or "")
    if not re.fullmatch(r"\d{4}", pin):
        fail(400, "pin must be 4 digits", "bad_pin")
    return pin


def bearer_token():
    """The request's 'Authorization: Bearer <token>', or None."""
    header = request.headers.get("Authorization", "")
    if header.startswith("Bearer ") and header[7:].strip():
        return header[7:].strip()
    return None


def principal(conn, token=None):
    """Who is calling: {"kind": "worker", "id", "row"} or {"kind": "staff", ...}, or None."""
    token = token or bearer_token()
    if not token:
        return None
    h = sha(token)
    row = conn.execute("SELECT w.* FROM auth_tokens t JOIN workers w ON w.id=t.worker_id "
                       "WHERE t.token_hash=?", (h,)).fetchone()
    if row:
        return {"kind": "worker", "id": row["id"], "row": dict(row)}
    row = conn.execute("SELECT s.* FROM staff_tokens t JOIN staff s ON s.id=t.staff_id "
                       "WHERE t.token_hash=? AND t.expires_at > ?", (h, db.iso(db.now()))).fetchone()
    if row:
        return {"kind": "staff", "id": row["id"], "row": dict(row)}
    return None


def token_worker_id(conn):
    """Worker id for the request's 'Authorization: Bearer <token>', or None."""
    who = g.get("who") or principal(conn)
    return who["id"] if who and who["kind"] == "worker" else None


def _locked(conn, key):
    row = conn.execute("SELECT * FROM login_attempts WHERE key=?", (key,)).fetchone()
    if row and row["locked_until"] and row["locked_until"] > db.iso(db.now()):
        wait = (db.parse_time(row["locked_until"]) - db.now()).total_seconds()
        fail(429, "Too many wrong tries. Try again later or reset with an SMS code.", "locked",
             retry_in=max(1, int(wait)))
    return row


def _wrong(conn, key, row, message, error):
    failures = (row["failures"] if row else 0) + 1
    if row and row["locked_until"]:  # an old lock-out has run out: count afresh
        failures = 1
    locked_until = db.iso(db.now() + LOGIN_LOCK) if failures >= LOGIN_TRIES else None
    conn.execute("INSERT INTO login_attempts (key, failures, locked_until) VALUES (?, ?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET failures=excluded.failures, locked_until=excluded.locked_until",
                 (key, failures, locked_until))
    conn.execute("COMMIT")
    if locked_until:
        fail(429, "Too many wrong tries. Try again later or reset with an SMS code.", "locked",
             retry_in=int(LOGIN_LOCK.total_seconds()))
    fail(401, message, error, tries_left=LOGIN_TRIES - failures)


MANAGER_ROLES = {"manager": "manager", "boss": "director"}   # staff-list role -> staff.role


def mask_name(name):
    """'Rahim Uddin' -> 'R•••• U••••': enough for the person to recognise, not to read off."""
    return " ".join(w[0] + "\u2022" * max(2, len(w) - 1) for w in str(name).split() if w)


def staff_entry(conn, company_code, employee_no):
    """The staff-list row for this company code and employee number. 404 company_not_found / not_found."""
    code = str(company_code or "").strip().upper()
    eno = str(employee_no or "").strip().upper()
    if not code or not eno:
        fail(400, "company_code and employee_no are required", "bad_request")
    company = conn.execute("SELECT * FROM companies WHERE code=?", (code,)).fetchone()
    if company is None:
        fail(404, "No company with this code.", "company_not_found")
    row = conn.execute("SELECT * FROM staff_list WHERE company_code=? AND employee_no=?", (code, eno)).fetchone()
    if row is None:
        fail(404, "This employee number is not on the company's staff list.", "not_found")
    return dict(row, company=company["name"], company_short=company["short"] or company["name"])


def phone_of(conn, b):
    """{phone} or {company_code, employee_no} -> (+65 phone, staff-list row or None)."""
    if b.get("company_code") or b.get("employee_no"):
        entry = staff_entry(conn, b.get("company_code"), b.get("employee_no"))
        return entry["phone"], entry
    return norm_phone(b.get("phone")), None


def me_from(conn, entry):
    """Who signed in off the staff list, for the app (no phone number, no hashes)."""
    me = {"role": entry["role"], "name": entry["name"], "employee_no": entry["employee_no"],
          "company": entry["company"], "company_short": entry["company_short"], "site": entry["site"],
          "worker_id": None, "staff_id": None}
    if entry["role"] == "worker":
        w = conn.execute("SELECT * FROM workers WHERE id=? OR phone=? ORDER BY id=? DESC LIMIT 1",
                         (entry["worker_id"], entry["phone"], entry["worker_id"])).fetchone()
        if w is not None:
            me.update(worker_id=w["id"], basic_monthly=w["basic_salary"], hours_per_day=w["hours_per_day"],
                      pay_day=w["pay_day"], days_per_week=w["days_per_week"])
    else:
        me["staff_id"] = entry["staff_id"]
    me["id"] = me["worker_id"] if entry["role"] == "worker" else me["staff_id"]
    return me


def new_staff_token(conn, staff_id):
    token = secrets.token_urlsafe(32)
    expires = db.now() + STAFF_TOKEN_TTL
    conn.execute("INSERT INTO staff_tokens (token_hash, staff_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                 (sha(token), staff_id, db.iso(db.now()), db.iso(expires)))
    return token, expires


def new_code(phone):
    code = config.SMS_DEMO_CODE or f"{secrets.randbelow(10**6):06d}"
    # No SMS provider is connected: the code goes to the server console.
    print(f"[saksi] SMS code for {phone}: {code}", flush=True)
    return code


def peek_verify_token(conn, token):
    """Phone number for a valid, unused verify token (the token stays usable)."""
    if not token:
        fail(400, "verify_token is required", "bad_token")
    row = conn.execute("SELECT * FROM verify_tokens WHERE token_hash=?", (sha(str(token)),)).fetchone()
    if row is None or row["used"] or row["expires_at"] < db.iso(db.now()):
        fail(401, "This code check has expired. Ask for a new code.", "bad_token")
    return row["phone"]


def use_verify_token(conn, token):
    """Phone number for a valid, unused verify token; the token is used up."""
    phone = peek_verify_token(conn, token)
    conn.execute("UPDATE verify_tokens SET used=1 WHERE token_hash=?", (sha(str(token)),))
    return phone


# --- staff list -------------------------------------------------------------------

@auth_bp.post("/api/auth/staff-lookup")
def staff_lookup():
    """{company_code, employee_no} -> {found, role, name_masked, company, company_short, site, phone_last4}.
    Errors 404 company_not_found / not_found. Shows a masked name only: the full name comes after the SMS code."""
    b = body()
    e = staff_entry(get_db(), b.get("company_code"), b.get("employee_no"))
    return jsonify(found=True, role=e["role"], name_masked=mask_name(e["name"]), company=e["company"],
                   company_short=e["company_short"], site=e["site"], phone_last4=e["phone"][-4:])


# --- SMS code -------------------------------------------------------------------

@auth_bp.post("/api/auth/sms/send")
def sms_send():
    """{phone} or {company_code, employee_no} -> {resend_in, tries, phone_last4}.
    Within RESEND_AFTER seconds the same code stays valid."""
    conn = get_db()
    phone, _ = phone_of(conn, body())
    now = db.now()
    row = conn.execute("SELECT * FROM sms_codes WHERE phone=?", (phone,)).fetchone()
    if row and row["expires_at"] > db.iso(now):
        waited = (now - db.parse_time(row["sent_at"])).total_seconds()
        if waited < RESEND_AFTER:
            return jsonify(resend_in=int(RESEND_AFTER - waited), tries=row["tries_left"], phone_last4=phone[-4:])
    code = new_code(phone)
    conn.execute("INSERT INTO sms_codes (phone, code_hash, tries_left, sent_at, expires_at) VALUES (?, ?, ?, ?, ?) "
                 "ON CONFLICT(phone) DO UPDATE SET code_hash=excluded.code_hash, tries_left=excluded.tries_left, "
                 "sent_at=excluded.sent_at, expires_at=excluded.expires_at",
                 (phone, sha(phone + code), CODE_TRIES, db.iso(now), db.iso(now + CODE_TTL)))
    return jsonify(resend_in=RESEND_AFTER, tries=CODE_TRIES, phone_last4=phone[-4:])


@auth_bp.post("/api/auth/sms/call")
def sms_call():
    """{phone} or {company_code, employee_no} -> {ok}. A voice call would read the current code out;
    here it goes to the console."""
    conn = get_db()
    phone, _ = phone_of(conn, body())
    row = conn.execute("SELECT * FROM sms_codes WHERE phone=?", (phone,)).fetchone()
    if row is None or row["expires_at"] <= db.iso(db.now()):
        fail(400, "Ask for a code first.", "no_code")
    print(f"[saksi] Voice call requested for {phone} (no call provider connected; the code was printed above)",
          flush=True)
    return jsonify(ok=True)


@auth_bp.post("/api/auth/sms/verify")
def sms_verify():
    """{phone, code} -> {verify_token}. Errors: wrong_code {tries_left}, too_many_tries, code_expired.

    {company_code, employee_no, code} -> {verify_token, me}; a manager or project director also gets
    {token, expires_at} (a staff sign-in, like POST /api/staff/login)."""
    conn = get_db()
    b = body()
    phone, entry = phone_of(conn, b)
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
        out = {"verify_token": token}
        if entry is not None:
            out["me"] = me_from(conn, entry)
            if entry["role"] in MANAGER_ROLES:
                if not entry["staff_id"]:
                    fail(409, "This manager has no staff account yet. Ask the company to add one.", "no_staff_account")
                staff_token, expires = new_staff_token(conn, entry["staff_id"])
                out.update(token=staff_token, expires_at=db.iso(expires))
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    return jsonify(out)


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
        pin, company_code, consent} -> {worker, token}

    Off the staff list: {company_code, employee_no} instead of name and phone; the name, phone, employer
    and site come from the list, and the worker is marked verified. "Register anyway" (not on the list)
    is the phone sign-up, with verified false."""
    conn = get_db()
    b = body()
    entry = None
    if b.get("employee_no"):
        entry = staff_entry(conn, b.get("company_code"), b.get("employee_no"))
        if entry["role"] != "worker":
            fail(400, "This employee number belongs to a manager. Managers sign in with the SMS code only.",
                 "not_a_worker")
        name, phone = entry["name"], entry["phone"]
    else:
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
    company_code = entry["company_code"] if entry else (str(b.get("company_code") or "").strip().upper() or None)
    employee_no = entry["employee_no"] if entry else None
    verified = 1 if entry else 0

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
            if entry:  # now matched to the company's staff list
                conn.execute("UPDATE workers SET company_code=?, employee_no=?, verified=1 WHERE id=?",
                             (company_code, employee_no, worker_id))
        else:
            worker_id = conn.execute(
                "INSERT INTO workers (name, language, basic_salary, phone, hours_per_day, pay_day, days_per_week, "
                "company_code, consent_at, pin_hash, employee_no, verified, employer, site) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (name, language, basic, phone, hours, pay_day, days, company_code, now, hash_pin(pin),
                 employee_no, verified, entry["company"] if entry else None,
                 entry["site"] if entry else None)).lastrowid
            if entry:  # the employer's work site of that name, if the manager has set it up
                site = conn.execute("SELECT * FROM sites WHERE org=? AND name=?",
                                    (entry["company"], entry["site"])).fetchone()
                if site:
                    conn.execute("UPDATE workers SET site_lat=?, site_lng=? WHERE id=?",
                                 (site["lat"], site["lng"], worker_id))
                    conn.execute("INSERT OR REPLACE INTO site_workers (site_id, worker_id) VALUES (?, ?)",
                                 (site["id"], worker_id))
        if entry:
            conn.execute("UPDATE staff_list SET worker_id=? WHERE company_code=? AND employee_no=?",
                         (worker_id, company_code, employee_no))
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
        conn.execute("DELETE FROM login_attempts WHERE key=?", ("worker:" + phone,))
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    return jsonify(ok=True)


# --- signing in again ---------------------------------------------------------------

@auth_bp.post("/api/auth/login")
def worker_login():
    """{phone, pin} or {verify_token, pin} (after an SMS code on a new phone) -> {worker, token}.
    Errors: wrong_pin {tries_left}, locked {retry_in}, bad_token. A wrong PIN keeps the verify token usable."""
    conn = get_db()
    b = body()
    vt = b.get("verify_token")
    phone = peek_verify_token(conn, vt) if vt else norm_phone(b.get("phone"))
    pin = str(b.get("pin") or "")
    key = "worker:" + phone
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = _locked(conn, key)
        w = conn.execute("SELECT * FROM workers WHERE phone=?", (phone,)).fetchone()
        if not check_pin(pin, w["pin_hash"] if w else None):
            _wrong(conn, key, row, "Wrong phone number or PIN.", "wrong_pin")
        conn.execute("DELETE FROM login_attempts WHERE key=?", (key,))
        if vt:
            use_verify_token(conn, vt)
        token = secrets.token_urlsafe(32)
        conn.execute("INSERT INTO auth_tokens (token_hash, worker_id, created_at) VALUES (?, ?, ?)",
                     (sha(token), w["id"], db.iso(db.now())))
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    return jsonify(worker=db.public_worker(w), token=token)


@auth_bp.post("/api/staff/login")
def staff_login():
    """{username, password} -> {staff, token, expires_at}. Errors: wrong_password {tries_left}, locked."""
    conn = get_db()
    b = body()
    username = str(b.get("username") or "").strip().lower()
    password = str(b.get("password") or "")
    if not username or not password:
        fail(400, "username and password are required", "bad_login")
    key = "staff:" + username
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = _locked(conn, key)
        s = conn.execute("SELECT * FROM staff WHERE username=?", (username,)).fetchone()
        if not check_pin(password, s["password_hash"] if s else None):
            _wrong(conn, key, row, "Wrong username or password.", "wrong_password")
        conn.execute("DELETE FROM login_attempts WHERE key=?", (key,))
        token, expires = new_staff_token(conn, s["id"])
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    return jsonify(staff=db.public_staff(s), token=token, expires_at=db.iso(expires))


@auth_bp.get("/api/auth/me")
def me():
    who = g.get("who") or principal(get_db())
    if who is None:
        fail(401, "Please sign in again.", "unauthorized")
    if who["kind"] == "worker":
        return jsonify(kind="worker", worker=db.public_worker(who["row"]))
    return jsonify(kind="staff", staff=db.public_staff(who["row"]))


@auth_bp.post("/api/auth/logout")
def logout():
    conn = get_db()
    h = sha(bearer_token() or "")
    conn.execute("DELETE FROM auth_tokens WHERE token_hash=?", (h,))
    conn.execute("DELETE FROM staff_tokens WHERE token_hash=?", (h,))
    return jsonify(ok=True)
