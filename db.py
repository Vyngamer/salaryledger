"""SQLite tables, sealing (hash chain), the 48-hour rule and shared queries.

Sealing
-------
At check-out a shift is sealed: hash = sha256(prev_hash + shift as sorted JSON).
prev_hash is the hash of the same worker's previously sealed shift (GENESIS for
the first), so each worker has one chain. The JSON covers every recorded fact
of the shift (SEALED_FIELDS), including note_facts. It does NOT cover `status`,
which is meant to change afterwards (pending -> confirmed / no_reply /
disputed / decided); those changes are recorded in the append-only
confirmations and disputes tables instead.

After sealing, the facts of a shift never change. Any direct edit to a sealed
row is caught by verify_chain().
"""
import hashlib
import json
import math
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import config

GENESIS = "0" * 64
MAX_SHIFT_HOURS = 24  # a longer "shift" is a wrong finish time, not work
STATUSES = ("pending", "confirmed", "no_reply", "disputed", "decided")
ISSUES = ("none", "stayed_late", "unpaid_ot", "rest_day_work", "no_break", "injury")

# Everything that describes what happened on the shift. Order does not matter:
# the JSON is serialised with sorted keys.
SEALED_FIELDS = (
    "id", "worker_id", "start", "end", "end_source", "break_min",
    "lat", "lng", "end_lat", "end_lng", "selfie_path",
    "note_text", "note_facts", "seal_seq", "sealed_at",
)
# Check-out facts added later (check-out selfie, why the finish time was added by hand), whether the start
# time came from an offline check-in, and the SHA-256 of each selfie photo (so a swapped or edited photo
# breaks the chain too). Sealed, but only when set, so shifts sealed before these existed keep the same hash.
SEALED_IF_SET = ("end_selfie_path", "end_reason", "end_note", "start_source", "selfie_sha256",
                 "end_selfie_sha256",
                 # A voice note recorded instead of a selfie (camera broken): its file and SHA-256, sealed too.
                 "start_voice_path", "start_voice_sha256", "end_voice_path", "end_voice_sha256",
                 # The work hours that applied at check-in (groups.schedule_for): sealed so they cannot be
                 # moved later to erase overtime. Shifts from before work hours existed keep their hash.
                 "sched_start", "sched_end")

SCHEMA = """
CREATE TABLE IF NOT EXISTS workers (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL,
    language      TEXT NOT NULL DEFAULT 'en',
    basic_salary  REAL NOT NULL,
    employer      TEXT,
    site          TEXT,
    site_lat      REAL,
    site_lng      REAL
    -- sign-up columns (trade, phone, ...) are added by migrate() so older databases get them too
);

CREATE TABLE IF NOT EXISTS staff (
    id    INTEGER PRIMARY KEY,
    name  TEXT NOT NULL,
    role  TEXT NOT NULL CHECK (role IN ('manager','director','caseworker')),
    org   TEXT
);

CREATE TABLE IF NOT EXISTS shifts (
    id           INTEGER PRIMARY KEY,
    worker_id    INTEGER NOT NULL REFERENCES workers(id),
    start        TEXT NOT NULL,
    end          TEXT,
    end_source   TEXT,            -- 'live' | 'set_by_worker' | 'manager'
    break_min    INTEGER NOT NULL DEFAULT 0,
    lat          REAL,
    lng          REAL,
    end_lat      REAL,
    end_lng      REAL,
    selfie_path  TEXT,
    note_text    TEXT,
    note_facts   TEXT,            -- JSON text from ai.transcribe()['facts']
    status       TEXT NOT NULL DEFAULT 'pending',
    seal_seq     INTEGER,         -- position in the worker's chain
    sealed_at    TEXT,
    hash         TEXT,
    prev_hash    TEXT
);
CREATE INDEX IF NOT EXISTS ix_shifts_worker ON shifts(worker_id, start);

-- Append-only. Co-worker rows deliberately store NO identity of the confirmer.
CREATE TABLE IF NOT EXISTS confirmations (
    id          INTEGER PRIMARY KEY,
    shift_id    INTEGER NOT NULL REFERENCES shifts(id),
    kind        TEXT NOT NULL CHECK (kind IN ('manager','coworker')),
    decision    TEXT NOT NULL,     -- confirmed | report | confirmed_end | denied
    note        TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS disputes (
    id             INTEGER PRIMARY KEY,
    shift_id       INTEGER NOT NULL REFERENCES shifts(id),
    report         TEXT NOT NULL,
    manager_end    TEXT,           -- end time the manager says is right
    worker_reply   TEXT,
    decision       TEXT,           -- worker | manager
    decision_note  TEXT,
    status         TEXT NOT NULL DEFAULT 'open',   -- open | decided
    created_at     TEXT NOT NULL,
    decided_at     TEXT
);

CREATE TABLE IF NOT EXISTS payslips (
    id            INTEGER PRIMARY KEY,
    worker_id     INTEGER NOT NULL REFERENCES workers(id),
    month         TEXT NOT NULL,   -- YYYY-MM
    photo_path    TEXT,
    figures_json  TEXT,
    check_json    TEXT,
    created_at    TEXT
);

-- Sign-up. No SMS provider is connected: codes are printed in the server console (see SMS_DEMO_CODE).
CREATE TABLE IF NOT EXISTS sms_codes (
    phone       TEXT PRIMARY KEY,   -- +65XXXXXXXX
    code_hash   TEXT NOT NULL,
    tries_left  INTEGER NOT NULL,
    sent_at     TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS verify_tokens (
    token_hash  TEXT PRIMARY KEY,
    phone       TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    used        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS auth_tokens (
    token_hash  TEXT PRIMARY KEY,
    worker_id   INTEGER NOT NULL REFERENCES workers(id),
    created_at  TEXT NOT NULL
);

-- Staff sign-in (manager, director, caseworkers): tokens expire; only hashes are stored.
CREATE TABLE IF NOT EXISTS staff_tokens (
    token_hash  TEXT PRIMARY KEY,
    staff_id    INTEGER NOT NULL REFERENCES staff(id),
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL
);

-- Wrong PIN / password counter per phone or staff username, for the lock-out.
CREATE TABLE IF NOT EXISTS login_attempts (
    key           TEXT PRIMARY KEY,
    failures      INTEGER NOT NULL DEFAULT 0,
    locked_until  TEXT
);

-- Small key/value store. seed.py writes seed_id so phones can tell the demo was reset.
CREATE TABLE IF NOT EXISTS meta (
    key    TEXT PRIMARY KEY,
    value  TEXT
);

-- Companies and their staff list: a worker, manager or project director ("boss") signs up with the
-- company code and their employee number; the SMS code goes to the phone number on the list.
CREATE TABLE IF NOT EXISTS companies (
    code   TEXT PRIMARY KEY,          -- 4 letters, e.g. SBPL
    name   TEXT NOT NULL UNIQUE,      -- the same text as workers.employer and staff.org
    short  TEXT
);

CREATE TABLE IF NOT EXISTS staff_list (
    company_code  TEXT NOT NULL REFERENCES companies(code),
    employee_no   TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('worker','manager','boss')),
    name          TEXT NOT NULL,
    phone         TEXT NOT NULL,      -- +65XXXXXXXX
    site          TEXT,
    worker_id     INTEGER REFERENCES workers(id),   -- set for role worker once they have a record
    staff_id      INTEGER REFERENCES staff(id),     -- set for manager / boss
    PRIMARY KEY (company_code, employee_no)
);

-- Work sites (manager's "Work sites" screen). A worker's permanent site is in site_workers;
-- a day pass lets a worker check in at another site on one date only.
CREATE TABLE IF NOT EXISTS sites (
    id        INTEGER PRIMARY KEY,
    org       TEXT NOT NULL,          -- employer
    name      TEXT NOT NULL,
    address   TEXT,
    lot       TEXT,                   -- land lot number, shown under the address (optional)
    area      TEXT,                   -- planning area, e.g. Tuas, Punggol (optional)
    lat       REAL NOT NULL,
    lng       REAL NOT NULL,
    shape     TEXT NOT NULL DEFAULT 'circle' CHECK (shape IN ('circle','polygon')),
    radius_m  REAL NOT NULL DEFAULT 300,
    boundary  TEXT                    -- JSON [[lat, lng], ...] when shape = polygon
);

CREATE TABLE IF NOT EXISTS site_workers (
    site_id    INTEGER NOT NULL REFERENCES sites(id),
    worker_id  INTEGER NOT NULL REFERENCES workers(id) UNIQUE,   -- one permanent site per worker
    PRIMARY KEY (site_id, worker_id)
);

-- Work groups: the Site Manager (staff role 'director') puts every worker into a group of about 10, and gives
-- each group one Site Supervisor (staff role 'manager') and one work site. A Site Supervisor sees only the
-- workers of their own group(s). workers.group_id says which group a worker is in.
CREATE TABLE IF NOT EXISTS work_groups (
    id             INTEGER PRIMARY KEY,
    org            TEXT NOT NULL,         -- employer
    name           TEXT NOT NULL,
    supervisor_id  INTEGER REFERENCES staff(id),
    site_id        INTEGER REFERENCES sites(id)
);

CREATE TABLE IF NOT EXISTS day_passes (
    site_id    INTEGER NOT NULL REFERENCES sites(id),
    worker_id  INTEGER NOT NULL REFERENCES workers(id),
    date       TEXT NOT NULL,         -- YYYY-MM-DD
    PRIMARY KEY (worker_id, date)
);

-- Alerts a manager or director cleared from their list (alerts themselves are worked out on each read).
CREATE TABLE IF NOT EXISTS alert_dismissals (
    staff_id    INTEGER NOT NULL,     -- 0 when sign-in is switched off
    alert_id    TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (staff_id, alert_id)
);

-- "Raise this": the worker sends a short payslip to the project director or an NGO caseworker.
CREATE TABLE IF NOT EXISTS raises (
    id           INTEGER PRIMARY KEY,
    payslip_id   INTEGER NOT NULL REFERENCES payslips(id),
    worker_id    INTEGER NOT NULL REFERENCES workers(id),
    to_whom      TEXT NOT NULL CHECK (to_whom IN ('director','caseworker','supervisor')),
    ngo          TEXT,
    month        TEXT,
    owed         REAL,
    message      TEXT,
    attachments  TEXT,                -- JSON list
    voice_path   TEXT,
    lang         TEXT,
    case_id      INTEGER REFERENCES cases(id),   -- the case made for the NGO
    status       TEXT NOT NULL DEFAULT 'waiting',
    sent_at      TEXT NOT NULL,
    reply_due    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cases (
    id          INTEGER PRIMARY KEY,
    worker_id   INTEGER NOT NULL REFERENCES workers(id),
    ngo         TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'shared',
    summary     TEXT,              -- JSON of case_builder.build()
    created_at  TEXT NOT NULL
);

-- salary.py: the worker's own log of salary not paid / received (statements, with server time logged).
CREATE TABLE IF NOT EXISTS salary_events (
    id            INTEGER PRIMARY KEY,
    worker_id     INTEGER NOT NULL REFERENCES workers(id),
    month         TEXT NOT NULL,     -- the salary month, YYYY-MM
    kind          TEXT NOT NULL CHECK (kind IN ('not_paid','received')),
    amount        REAL,
    received_on   TEXT,
    photo_path    TEXT,
    photo_sha256  TEXT,
    logged_at     TEXT NOT NULL
);

-- safety.py: in-app safety lessons a worker passed (all quiz answers right). One row per worker and lesson,
-- kept from the first pass. Not an official course or certificate.
CREATE TABLE IF NOT EXISTS safety_passes (
    id         INTEGER PRIMARY KEY,
    worker_id  INTEGER NOT NULL REFERENCES workers(id),
    lesson     TEXT NOT NULL,
    score      INTEGER NOT NULL,
    total      INTEGER NOT NULL,
    passed_at  TEXT NOT NULL,
    UNIQUE (worker_id, lesson)
);

-- claims.py / notify.py: what the worker is told about a pay claim (in the app, and by web push where allowed).
CREATE TABLE IF NOT EXISTS notifications (
    id          INTEGER PRIMARY KEY,
    worker_id   INTEGER NOT NULL REFERENCES workers(id),
    kind        TEXT NOT NULL,          -- claim_unsuccessful | claim_approved
    raise_id    INTEGER,
    created_at  TEXT NOT NULL,
    read_at     TEXT,
    pushed_at   TEXT,
    UNIQUE (raise_id, kind)
);
CREATE TABLE IF NOT EXISTS push_subscriptions (
    id          INTEGER PRIMARY KEY,
    worker_id   INTEGER NOT NULL REFERENCES workers(id),
    endpoint    TEXT NOT NULL UNIQUE,
    p256dh      TEXT,
    auth        TEXT,
    created_at  TEXT NOT NULL
);

-- proof.py: case seals (verify page), daily anchors of every chain head, case access log.
CREATE TABLE IF NOT EXISTS case_seals (
    case_id      INTEGER PRIMARY KEY REFERENCES cases(id),
    code         TEXT NOT NULL UNIQUE,
    case_sha256  TEXT NOT NULL,
    head_seq     INTEGER,
    head_hash    TEXT,
    anchor_id    INTEGER,
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS anchors (
    id          INTEGER PRIMARY KEY,
    day         TEXT NOT NULL,
    root        TEXT NOT NULL,
    heads_json  TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    tsa         TEXT,
    tsa_token   TEXT,
    tsa_time    TEXT
);
-- Who opened a shared case, and when (the worker sees this list).
CREATE TABLE IF NOT EXISTS case_access (
    id        INTEGER PRIMARY KEY,
    case_id   INTEGER NOT NULL REFERENCES cases(id),
    staff_id  INTEGER,
    who       TEXT NOT NULL,
    action    TEXT NOT NULL,
    at        TEXT NOT NULL
);
"""


# --- basics ------------------------------------------------------------------

def _tz():
    # Windows Python has no time zone database unless the tzdata package is installed
    # (it is in requirements.txt); Singapore has no daylight saving, so UTC+8 is exact there.
    try:
        return ZoneInfo(config.TIMEZONE)
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=8))


def now() -> datetime:
    """Local time (Singapore by default), naive, to the second."""
    return datetime.now(_tz()).replace(tzinfo=None, microsecond=0)


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="minutes") if dt.second == 0 else dt.isoformat(timespec="seconds")


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def connect(path=None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path or config.DATABASE_PATH), timeout=30,
                           isolation_level=None)  # autocommit; explicit BEGIN where needed
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


# Columns added after the first version of the workers table (sign-up, case summaries).
WORKER_COLUMNS = {
    "trade": "TEXT",
    "phone": "TEXT",            # +65XXXXXXXX, unique when set
    "hours_per_day": "REAL",
    "pay_day": "INTEGER",
    "days_per_week": "REAL",
    "company_code": "TEXT",
    "consent_at": "TEXT",
    "pin_hash": "TEXT",          # never returned by the API
    "employee_no": "TEXT",       # from the company's staff list
    "verified": "INTEGER",       # 1 = on the staff list; 0 = "Register anyway"
    "group_id": "INTEGER",       # work_groups.id: the worker's group (and so their Site Supervisor)
    "left_on": "TEXT",           # YYYY-MM-DD: the worker's own statement of their last day (deadline.py)
}

# Check-out and dispute columns added with the team screens.
SHIFT_COLUMNS = {
    "end_selfie_path": "TEXT",   # selfie taken at check-out
    "end_reason": "TEXT",        # why the finish time was added by hand (battery, forgot, sent_home, ...)
    "end_note": "TEXT",
    "start_source": "TEXT",      # 'offline' when the check-in was made without internet and sent later
    "selfie_sha256": "TEXT",     # SHA-256 of the check-in selfie file, sealed with the shift
    "end_selfie_sha256": "TEXT", # SHA-256 of the check-out selfie file
    "start_voice_path": "TEXT",  # voice note recorded at check-in as proof instead of a selfie
    "start_voice_sha256": "TEXT",
    "end_voice_path": "TEXT",    # voice note recorded at check-out as proof instead of a selfie
    "end_voice_sha256": "TEXT",
    "sched_start": "TEXT",       # HH:MM work start that applied at check-in (sealed when set)
    "sched_end": "TEXT",         # HH:MM work end that applied at check-in (sealed when set)
}
# Pay claims (claims.py): a payslip "raise" goes to the Site Supervisor (48 h), then the Site Manager (120 h).
RAISE_COLUMNS = {
    "stage": "TEXT",             # supervisor -> manager -> approved | unsuccessful (or withdrawn); NULL = old raise
    "supervisor_id": "INTEGER",  # the worker's Site Supervisor when sent (NULL: starts with the Site Manager)
    "supervisor_due": "TEXT",
    "escalated_at": "TEXT",
    "manager_due": "TEXT",
    "decided_at": "TEXT",
    "decided_by": "INTEGER",     # staff id who approved / did not approve; NULL when the time ran out
    "decision_note": "TEXT",     # the reason given (shown to the worker)
    "reason": "TEXT",            # unsuccessful because: timeout | rejected | not_paid
    "pay_by": "TEXT",            # date the company promised to pay by (approved)
    "share_photo": "INTEGER",    # 1 = the worker included the payslip photo
}
# Work hours per group (the Site Manager sets them; empty = the company default in config.py).
GROUP_COLUMNS = {
    "work_start": "TEXT",        # HH:MM, 24 h
    "work_end": "TEXT",
    "work_end_sat": "TEXT",      # Saturday end, when different
}
CONFIRMATION_COLUMNS = {
    "voter": "TEXT",             # keyed hash of (co-worker, shift): one answer each, but no identity stored
}
DISPUTE_COLUMNS = {
    "reported_by": "INTEGER",    # staff id of the manager who filed the report
}
SITE_COLUMNS = {
    "lot": "TEXT",               # land lot number (optional)
    "area": "TEXT",              # planning area (optional)
}


# Staff sign-in columns, added by migrate() so older databases get them too.
STAFF_COLUMNS = {
    "username": "TEXT",          # unique when set
    "password_hash": "TEXT",     # never returned by the API
}


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    migrate(conn)


def _rebuild_raises(conn):
    """Older databases: raises.to_whom only allowed director / caseworker. SQLite cannot change a CHECK, so copy
    the rows into a table made from SCHEMA (which allows supervisor too)."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='raises'").fetchone()
    if row is None or "'supervisor'" in (row[0] or ""):
        return
    create = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS raises ("):]
    create = create[:create.index(");") + 2].replace("IF NOT EXISTS raises (", "raises_new (")
    old_cols = [r["name"] for r in conn.execute("PRAGMA table_info(raises)")]
    conn.execute("DROP TABLE IF EXISTS raises_new")
    conn.execute(create)
    new_cols = {r["name"] for r in conn.execute("PRAGMA table_info(raises_new)")}
    cols = ", ".join(c for c in old_cols if c in new_cols)
    conn.execute(f"INSERT INTO raises_new ({cols}) SELECT {cols} FROM raises")
    conn.execute("DROP TABLE raises")
    conn.execute("ALTER TABLE raises_new RENAME TO raises")


def migrate(conn: sqlite3.Connection) -> None:
    _rebuild_raises(conn)
    have = {r["name"] for r in conn.execute("PRAGMA table_info(workers)")}
    for col, kind in WORKER_COLUMNS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE workers ADD COLUMN {col} {kind}")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_workers_phone ON workers(phone)")
    have = {r["name"] for r in conn.execute("PRAGMA table_info(staff)")}
    for col, kind in STAFF_COLUMNS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE staff ADD COLUMN {col} {kind}")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_staff_username ON staff(username)")
    for table, cols in (("shifts", SHIFT_COLUMNS), ("disputes", DISPUTE_COLUMNS), ("sites", SITE_COLUMNS),
                        ("confirmations", CONFIRMATION_COLUMNS), ("work_groups", GROUP_COLUMNS),
                        ("raises", RAISE_COLUMNS)):
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        for col, kind in cols.items():
            if col not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")


def drop_all(conn: sqlite3.Connection) -> None:
    for t in ("push_subscriptions", "notifications", "safety_passes", "salary_events", "case_access", "case_seals", "anchors", "raises", "alert_dismissals", "day_passes", "work_groups", "site_workers", "sites", "staff_list", "companies",
              "login_attempts", "staff_tokens", "auth_tokens", "verify_tokens", "sms_codes", "meta", "cases", "payslips", "disputes", "confirmations", "shifts", "staff", "workers"):
        conn.execute(f"DROP TABLE IF EXISTS {t}")


def row_dict(row):
    return dict(row) if row is not None else None


def _loads(text):
    if text in (None, ""):
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return text


def get_meta(conn, key, default=None):
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(conn, key, value):
    conn.execute("INSERT INTO meta (key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


# --- sealing -----------------------------------------------------------------

def sealed_json(shift: dict) -> str:
    payload = {k: shift.get(k) for k in SEALED_FIELDS}
    payload.update({k: shift[k] for k in SEALED_IF_SET if shift.get(k) is not None})
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_hash(prev_hash: str, shift: dict) -> str:
    return hashlib.sha256((prev_hash + sealed_json(shift)).encode("utf-8")).hexdigest()


DEFAULT_BREAK_MIN = 60    # the app tells the worker "Lunch break: 1h, unpaid"
BREAK_AFTER_HOURS = 6     # a shorter shift has no lunch break taken off


def default_break(shift, end):
    """The unpaid break for a shift sealed without one: what the worker said in a voice note ("no lunch
    break today" -> 0), else the 1-hour lunch the app shows, for a shift of 6 hours or more."""
    try:
        said = json.loads(shift.get("note_facts") or "{}").get("break_min")
    except (TypeError, ValueError, AttributeError):
        said = None
    if isinstance(said, (int, float)) and not isinstance(said, bool) and 0 <= said <= 180:
        return int(said)
    span = (parse_time(end) - parse_time(shift["start"])).total_seconds() / 3600
    return DEFAULT_BREAK_MIN if span >= BREAK_AFTER_HOURS else 0


def seal_shift(conn, shift_id: int, *, end: str, end_source: str = "live",
               end_lat=None, end_lng=None, break_min=None, sealed_at=None,
               end_selfie_path=None, end_reason=None, end_note=None, end_selfie_sha256=None,
               end_voice_path=None, end_voice_sha256=None) -> dict:
    """Set the end time and seal the shift into the worker's chain, atomically."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        shift = row_dict(conn.execute("SELECT * FROM shifts WHERE id=?", (shift_id,)).fetchone())
        if shift is None:
            raise LookupError("shift not found")
        if shift["hash"]:
            raise ValueError("shift is already sealed")
        if parse_time(end) < parse_time(shift["start"]):
            raise ValueError("end must not be before start")
        if parse_time(end) - parse_time(shift["start"]) > timedelta(hours=MAX_SHIFT_HOURS):
            raise ValueError(f"a shift can't be longer than {MAX_SHIFT_HOURS} hours: check the finish time")

        last = conn.execute(
            "SELECT hash, seal_seq FROM shifts WHERE worker_id=? AND hash IS NOT NULL "
            "ORDER BY seal_seq DESC LIMIT 1", (shift["worker_id"],)).fetchone()
        prev_hash = last["hash"] if last else GENESIS
        seq = (last["seal_seq"] + 1) if last else 1

        shift.update(end=end, end_source=end_source, end_lat=end_lat, end_lng=end_lng,
                     end_selfie_path=end_selfie_path, end_reason=end_reason, end_note=end_note,
                     end_selfie_sha256=end_selfie_sha256, end_voice_path=end_voice_path,
                     end_voice_sha256=end_voice_sha256, seal_seq=seq, sealed_at=sealed_at or iso(now()))
        if break_min is None and not shift.get("break_min"):
            break_min = default_break(shift, end)
        if break_min is not None:
            shift["break_min"] = int(break_min)
        h = compute_hash(prev_hash, shift)

        conn.execute(
            "UPDATE shifts SET end=?, end_source=?, end_lat=?, end_lng=?, break_min=?, "
            "end_selfie_path=?, end_reason=?, end_note=?, end_selfie_sha256=?, end_voice_path=?, end_voice_sha256=?, "
            "seal_seq=?, sealed_at=?, prev_hash=?, hash=? WHERE id=?",
            (shift["end"], end_source, end_lat, end_lng, shift["break_min"],
             end_selfie_path, end_reason, end_note, end_selfie_sha256, end_voice_path, end_voice_sha256,
             seq, shift["sealed_at"], prev_hash, h, shift_id))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    shift.update(prev_hash=prev_hash, hash=h)
    return shift


def file_sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


def _photo_problems(row) -> list:
    """A sealed selfie or proof voice note whose file is gone or no longer has the sealed SHA-256."""
    out = []
    for path_key, sha_key, label in (("selfie_path", "selfie_sha256", "check-in selfie photo"),
                                     ("end_selfie_path", "end_selfie_sha256", "check-out selfie photo"),
                                     ("start_voice_path", "start_voice_sha256", "check-in voice note"),
                                     ("end_voice_path", "end_voice_sha256", "check-out voice note")):
        if not row.get(sha_key) or not row.get(path_key):
            continue
        path = config.UPLOAD_DIR / row[path_key]
        if not path.exists():
            out.append(f"{label} is missing")
        elif file_sha256(path) != row[sha_key]:
            out.append(f"{label} was changed after sealing")
    return out


def verify_chain(conn, worker_id: int) -> dict:
    """Re-compute the worker's chain (and the sealed selfie photos) and report every broken row."""
    rows = [row_dict(r) for r in conn.execute(
        "SELECT * FROM shifts WHERE worker_id=? AND (hash IS NOT NULL OR seal_seq IS NOT NULL) "
        "ORDER BY seal_seq, id", (worker_id,))]
    broken = []
    expected_prev = GENESIS
    for i, row in enumerate(rows, start=1):
        problems = []
        if row["seal_seq"] != i:
            problems.append(f"chain position is {row['seal_seq']}, expected {i} (row removed or reordered)")
        if row["prev_hash"] != expected_prev:
            problems.append("prev_hash does not match the previous sealed shift (row removed, inserted or reordered)")
        if not row["hash"] or compute_hash(row["prev_hash"] or "", row) != row["hash"]:
            problems.append("contents do not match the hash (row edited after sealing)")
        problems += _photo_problems(row)
        if problems:
            broken.append({"shift_id": row["id"], "seal_seq": row["seal_seq"],
                           "start": row["start"], "problems": problems})
        expected_prev = row["hash"] or ""
    return {"worker_id": worker_id, "checked": len(rows), "ok": not broken,
            "broken": broken, "head": rows[-1]["hash"] if rows else None,
            "checked_at": iso(now())}


# --- 48-hour rule ------------------------------------------------------------

def confirm_by(row):
    """When the manager's 48 hours run out: CONFIRM_HOURS after the shift ended (None while it is open)."""
    end = row["end"]
    return parse_time(end) + timedelta(hours=config.CONFIRM_HOURS) if end else None


def confirm_window_open(row) -> bool:
    """True while a manager may still confirm or report this shift."""
    deadline = confirm_by(row)
    return deadline is None or now() <= deadline


def apply_confirm_rule(conn, worker_id=None) -> int:
    """Pending, sealed shifts older than CONFIRM_HOURS since check-out -> no_reply."""
    cutoff = iso(now() - timedelta(hours=config.CONFIRM_HOURS))
    sql = ("UPDATE shifts SET status='no_reply' WHERE status='pending' "
           "AND hash IS NOT NULL AND end IS NOT NULL AND end < ?")
    args = [cutoff]
    if worker_id is not None:
        sql += " AND worker_id=?"
        args.append(worker_id)
    return conn.execute(sql, args).rowcount


# --- shaping rows for the API ------------------------------------------------

def public_worker(w) -> dict:
    """A worker row as the API returns it: never the PIN hash."""
    w = row_dict(w)
    if w is not None:
        w.pop("pin_hash", None)
    return w


def public_staff(s) -> dict:
    """A staff row as the API returns it: never the password hash."""
    s = row_dict(s)
    if s is not None:
        s.pop("password_hash", None)
    return s


def _hhmm_on(day, hhmm):
    try:
        return datetime.fromisoformat(f"{day.isoformat()}T{hhmm}")
    except (TypeError, ValueError):
        return None


def schedule_marks(s) -> dict:
    """late_min / early_min of a shift against the work hours sealed on it, with CHECK_BUFFER_MIN of leeway:
    a check-in up to sched_start + buffer is on time (8:30 start: until 8:45); later counts from the start
    time (8:47 = 17 min late). A check-out from sched_end - buffer is not early; earlier counts to the end
    time. Labels only: pay is never docked, and hours always count from the real check-in."""
    buf = float(getattr(config, "CHECK_BUFFER_MIN", 15)) * 60
    late = early = 0
    start = parse_time(s["start"])
    ss = _hhmm_on(start.date(), s.get("sched_start")) if s.get("sched_start") else None
    if ss is not None:
        diff = (start - ss).total_seconds()
        if diff > buf:
            late = math.ceil(diff / 60)
    se = _hhmm_on(start.date(), s.get("sched_end")) if s.get("sched_end") and s.get("end") else None
    if se is not None:
        if se <= (ss or start):
            se += timedelta(days=1)  # a night shift ends the next day
        diff = (se - parse_time(s["end"])).total_seconds()
        if diff > buf:
            early = math.ceil(diff / 60)
    return {"late_min": late, "early_min": early}


def shift_out(conn, row) -> dict:
    s = row_dict(row)
    w = conn.execute("SELECT site FROM workers WHERE id=?", (s["worker_id"],)).fetchone()
    co = conn.execute(
        "SELECT COUNT(*) FROM confirmations WHERE shift_id=? AND kind='coworker' "
        "AND decision IN ('confirmed','confirmed_end')", (s["id"],)).fetchone()[0]
    mgr = conn.execute(
        "SELECT decision, created_at FROM confirmations WHERE shift_id=? AND kind='manager' "
        "ORDER BY id DESC LIMIT 1", (s["id"],)).fetchone()
    dispute = conn.execute(
        "SELECT id, status, report, manager_end, worker_reply, decision, decision_note "
        "FROM disputes WHERE shift_id=? ORDER BY id DESC LIMIT 1",
        (s["id"],)).fetchone()
    hours = None
    if s["end"]:
        mins = (parse_time(s["end"]) - parse_time(s["start"])).total_seconds() / 60 - (s["break_min"] or 0)
        hours = round(mins / 60, 2)
    return {
        "id": s["id"], "worker_id": s["worker_id"], "site": w["site"] if w else None,
        "start": s["start"], "end": s["end"], "end_source": s["end_source"],
        "break_min": s["break_min"], "hours": hours,
        "lat": s["lat"], "lng": s["lng"], "end_lat": s["end_lat"], "end_lng": s["end_lng"],
        "selfie_path": s["selfie_path"], "end_selfie_path": s.get("end_selfie_path"),
        "start_voice_path": s.get("start_voice_path"), "end_voice_path": s.get("end_voice_path"),
        # What proves the worker was there: a selfie, or a voice note recorded instead (camera not working).
        "proof_in": proof_kind(s.get("selfie_path"), s.get("start_voice_path")),
        "proof_out": proof_kind(s.get("end_selfie_path"), s.get("end_voice_path")),
        "reason": s.get("end_reason"), "end_note": s.get("end_note"),
        "status": s["status"], "sealed": bool(s["hash"]),
        "confirm_by": iso(confirm_by(s)) if s["end"] else None,
        "end_set_by": {"set_by_worker": "worker", "manager": "manager"}.get(s["end_source"], "device"),
        "start_set_by": "offline" if s.get("start_source") == "offline" else "device",
        "selfie_reused": selfie_reused(conn, s),
        "location_reused": location_reused(conn, s),
        "rest_day": parse_time(s["start"]).weekday() == 6,  # Sunday
        # Work hours sealed at check-in, and how late / early the worker was (worked out here, never stored).
        "sched_start": s.get("sched_start"), "sched_end": s.get("sched_end"), **schedule_marks(s),
        "manager_end": dispute["manager_end"] if dispute else None,
        "manager_report": dispute["report"] if dispute else None,
        "coworker_confirms": co,
        "manager": row_dict(mgr),
        "dispute": row_dict(dispute),
        "note_text": s["note_text"], "note_facts": _loads(s["note_facts"]),
        "hash": s["hash"], "prev_hash": s["prev_hash"],
    }


def proof_kind(selfie, voice):
    return "selfie" if selfie else "voice" if voice else None


def selfie_reused(conn, s) -> bool:
    """True when this shift's selfie is the very same photo file as one sent for an earlier shift."""
    shas = [x for x in (s.get("selfie_sha256"), s.get("end_selfie_sha256")) if x]
    if not shas:
        return False
    if len(shas) == 2 and shas[0] == shas[1]:  # the check-in photo sent again at check-out
        return True
    marks = ",".join("?" * len(shas))
    return conn.execute(
        f"SELECT 1 FROM shifts WHERE worker_id=? AND id<>? AND (selfie_sha256 IN ({marks}) "
        f"OR end_selfie_sha256 IN ({marks})) AND start<=? LIMIT 1",
        (s["worker_id"], s["id"], *shas, *shas, s["start"])).fetchone() is not None


def location_reused(conn, s) -> bool:
    """True when this check-in's position is exactly (every decimal) the position of an earlier check-in.
    A real GPS fix moves a few metres every day; a fake-location app sends the same point again and again."""
    if s.get("lat") is None or s.get("lng") is None:
        return False
    return conn.execute("SELECT 1 FROM shifts WHERE worker_id=? AND id<>? AND lat=? AND lng=? AND start<=? LIMIT 1",
                        (s["worker_id"], s["id"], s["lat"], s["lng"], s["start"])).fetchone() is not None


def worker_shifts(conn, worker_id: int, month: str = None) -> list:
    apply_confirm_rule(conn, worker_id)
    sql, args = "SELECT * FROM shifts WHERE worker_id=?", [worker_id]
    if month:
        sql += " AND substr(start,1,7)=?"
        args.append(month)
    sql += " ORDER BY start"
    return [shift_out(conn, r) for r in conn.execute(sql, args)]


def week_before(conn, worker_id: int, month: str) -> list:
    """The worker's shifts from the Monday of the week the month starts in up to the 1st: they count
    toward that week's 44 normal hours (rules.logged(before=...)) but are paid in the month before."""
    first = datetime.strptime(month + "-01", "%Y-%m-%d")
    monday = first - timedelta(days=first.weekday())
    if monday == first:
        return []
    rows = conn.execute("SELECT * FROM shifts WHERE worker_id=? AND substr(start,1,10)>=? AND substr(start,1,10)<? "
                        "ORDER BY start", (worker_id, monday.strftime("%Y-%m-%d"), first.strftime("%Y-%m-%d")))
    return [shift_out(conn, r) for r in rows]


def payslip_out(row) -> dict:
    p = row_dict(row)
    p["figures"] = _loads(p.pop("figures_json"))
    p["check"] = _loads(p.pop("check_json"))
    return p


def case_out(row, full=True) -> dict:
    c = row_dict(row)
    summary = _loads(c.pop("summary"))
    if full:
        c["case"] = summary
    else:
        s = summary or {}
        c["total_owed"] = s.get("total_owed")
        c["evidence_strength"] = s.get("evidence_strength")
        c["months"] = s.get("period")
    return c
