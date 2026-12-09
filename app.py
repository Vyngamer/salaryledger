"""Saksi back end (Person B) and the worker app's server. Every API route is under /api.

Run:  python app.py            http://localhost:5000 (reads .env; see README.md)
      python app.py --https    https://<laptop IP>:5000 with a self-signed certificate
"""
import gzip
import hashlib
import hmac
import json
import math
import secrets
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, Response, g, jsonify, render_template, request, send_from_directory
from werkzeug.exceptions import HTTPException

import config  # first: loads .env into the environment that ai/ai.py reads
import case_builder
import claims
import contacts
import db
import deadline
import evidence_pack
import guard
import proof
import laws
import rights
import safety
import salary
import rules
import sites
import timesheet
from ai import ai  # Haaris's Saksi Reader module (ai/ai.py)
from auth import auth_bp, token_worker_id
from common import ERROR_CODES, ApiError, body, fail, get_db, truthy, word
from team import team_bp
import groups
from groups import groups_bp, worker_group
import cloud

ALLOWED_UPLOADS = {
    "selfies": {".jpg", ".jpeg", ".png", ".webp", ".heic"},
    "voice": {".webm", ".ogg", ".m4a", ".mp3", ".wav", ".aac", ".mp4"},
    "payslips": {".jpg", ".jpeg", ".png", ".webp", ".heic", ".pdf"},
}

# The worker app (Alif's PWA) lives in ./static and is served from the same origin as the API.
app = Flask(__name__, static_folder=str(config.BASE_DIR / "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024  # 25 MB per request
app.json.ensure_ascii = False  # Bengali/Tamil/Burmese text stays readable
app.register_blueprint(auth_bp)
app.register_blueprint(team_bp)
app.register_blueprint(groups_bp)
app.register_blueprint(proof.proof_bp)
app.register_blueprint(salary.salary_bp)
app.register_blueprint(rights.rights_bp)
app.register_blueprint(laws.laws_bp)
app.register_blueprint(safety.safety_bp)
app.register_blueprint(evidence_pack.pack_bp)
app.register_blueprint(claims.claims_bp)
app.register_blueprint(contacts.contacts_bp)
cloud.keep_awake()  # free cloud host only: see cloud.py
claims.start_ticker()  # pay claims time out (and the worker is told) even when nobody opens the app


# --- plumbing ----------------------------------------------------------------

@app.teardown_appcontext
def close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


@app.after_request
def cors(resp):
    origin = request.headers.get("Origin")
    allowed = [o.strip() for o in config.CORS_ORIGINS.split(",") if o.strip()]
    if origin and ("*" in allowed or origin in allowed):
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Vary"] = "Origin"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, OPTIONS"
    return resp


@app.before_request
def preflight():
    if request.method == "OPTIONS":
        return app.make_default_options_response()


@app.before_request
def sign_in_check():
    """401 without a valid token, 403 when this caller may not use this route (guard.py)."""
    guard.check(get_db())


GZIP_TYPES = {"application/javascript", "text/javascript", "text/css", "application/json", "text/html",
              "image/svg+xml", "application/manifest+json"}


@app.after_request
def gzip_text(resp):
    """Text files and API answers gzipped (about a third of the size): the first visit on a slow phone
    connection loads the app, five languages and their fonts."""
    if (resp.status_code != 200 or resp.mimetype not in GZIP_TYPES or "Content-Encoding" in resp.headers
            or "gzip" not in request.headers.get("Accept-Encoding", "").lower()):
        return resp
    resp.direct_passthrough = False
    data = resp.get_data()
    if len(data) < 1024:
        return resp
    resp.set_data(gzip.compress(data, compresslevel=6))
    resp.headers["Content-Encoding"] = "gzip"
    resp.headers["Content-Length"] = str(len(resp.get_data()))
    resp.vary.add("Accept-Encoding")
    return resp


@app.after_request
def company_view(resp):
    """The company side never gets voice notes, exact positions or pay (guard.company_view)."""
    return guard.company_view(resp)


def who():
    """The signed-in caller (guard.py), or None when AUTH_REQUIRED is off."""
    return g.get("who")


def staff_org(*roles):
    """The caller's organisation when they are staff with one of these roles, else None."""
    w = who()
    if w and w["kind"] == "staff" and (not roles or w["row"]["role"] in roles):
        return w["row"].get("org")
    return None


@app.errorhandler(ApiError)
def api_error(e):
    return jsonify(error=e.error, message=e.message, status=e.status, **e.extra), e.status


@app.errorhandler(HTTPException)
def http_error(e):
    return jsonify(error=ERROR_CODES.get(e.code, "error"), message=e.description, status=e.code), e.code


def num(value, name, required=False, cast=float):
    if value in (None, ""):
        if required:
            fail(400, f"{name} is required")
        return None
    try:
        out = cast(value)
    except (TypeError, ValueError, OverflowError):
        fail(400, f"{name} must be a number")
    if not math.isfinite(out):  # "nan" and "inf" parse as floats but are not numbers anyone measured
        fail(400, f"{name} must be a number")
    return out


def coord(value, name):
    """A GPS latitude or longitude, or None."""
    out = num(value, name)
    if out is not None and abs(out) > (90 if name == "lat" else 180):
        fail(400, f"{name} is out of range")
    return out


def time_value(value, name):
    if value in (None, ""):
        return None
    try:
        return db.iso(db.parse_time(value))
    except ValueError:
        fail(400, f"{name} must be an ISO time like 2026-12-07T21:40")


def save_upload(field, kind, required=False):
    f = request.files.get(field)
    if f is None or not f.filename:
        if required:
            fail(400, f"{field} file is required")
        return None
    ext = Path(f.filename).suffix.lower() or ".bin"
    if ext not in ALLOWED_UPLOADS[kind]:
        fail(400, f"{field}: file type {ext} not accepted")
    folder = config.UPLOAD_DIR / kind
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{ext}"
    f.save(folder / name)
    return f"{kind}/{name}"


def upload_abspath(rel):
    return str(config.UPLOAD_DIR / rel)


def upload_sha(rel):
    """SHA-256 of an uploaded file, sealed with the shift so a swapped photo is caught (db.verify_chain)."""
    return db.file_sha256(config.UPLOAD_DIR / rel) if rel else None


# Times sent by the phone. The server's clock is the record; a phone's clock may be a little off.
CLOCK_SKEW = timedelta(minutes=2)
OFFLINE_DAYS = 7                     # an offline check-in older than this is not accepted
LIVE_END_WINDOW = timedelta(minutes=15)  # "Check out now" -> selfie -> send takes a few minutes at most


def not_future(t, name):
    """t (ISO) as given, or now when it is within CLOCK_SKEW ahead; 400 when it is later than that."""
    now = db.now()
    when = db.parse_time(t)
    if when > now + CLOCK_SKEW:
        fail(400, f"{name} is in the future: check the phone's clock", "time_in_future")
    return db.iso(min(when, now))


def get_worker(conn, worker_id):
    w = db.row_dict(conn.execute("SELECT * FROM workers WHERE id=?", (worker_id,)).fetchone())
    if w is None:
        fail(404, "worker not found")
    return w


def get_shift_row(conn, shift_id):
    row = conn.execute("SELECT * FROM shifts WHERE id=?", (shift_id,)).fetchone()
    if row is None:
        fail(404, "shift not found")
    return row


def shift_json(conn, shift_id):
    db.apply_confirm_rule(conn)
    return db.shift_out(conn, get_shift_row(conn, shift_id))


distance_m = sites.distance_m


def transcribe(path, lang):
    """ai.transcribe() ({"text", "english", "facts"}); a voice note the AI could not handle at all is an error."""
    try:
        result = ai.transcribe(path, lang)
    except Exception:  # noqa: BLE001  an AI failure must not crash the route
        app.logger.exception("ai.transcribe failed")
        result = None
    if not isinstance(result, dict) or not (result.get("english") or "").strip():
        fail(502, "The voice note could not be understood. Please try again.", "voice_failed")
    return result


def with_location(shift, check):
    """Adds the location check, also as top-level on_site (true/false/null) and distance_m."""
    shift["location_check"] = check
    shift["on_site"] = {"on_site": True, "not_at_usual_site": False}.get(check["result"])
    shift["distance_m"] = check.get("distance_m")
    return shift


def location_check(worker, lat, lng, when=None):
    """Inside the worker's site (or a day-pass site for that date)? See sites.check()."""
    return sites.check(get_db(), worker, lat, lng, (when or db.iso(db.now()))[:10])


# --- health and reference data ----------------------------------------------

@app.get("/api/health")
def health():
    return jsonify(ok=True, ai_backend=config.AI_BACKEND, demo_mode=config.DEMO_MODE,
                   saksi_model=config.SAKSI_MODEL, time=db.iso(db.now()),
                   seed_id=db.get_meta(get_db(), "seed_id"))


@app.get("/api/workers")
def list_workers():
    """Staff: a manager or director sees their employer's workers, a caseworker the workers who
    shared a case with their NGO."""
    conn = get_db()
    w = who()
    if w and w["kind"] == "staff" and w["row"]["role"] == "caseworker":
        rows = conn.execute("SELECT * FROM workers WHERE id IN (SELECT worker_id FROM cases WHERE ngo=?) "
                            "ORDER BY id", (w["row"].get("org"),))
    elif w and w["kind"] == "staff" and w["row"]["role"] == "manager":  # Site Supervisor: own group only
        rows = conn.execute("SELECT * FROM workers WHERE employer=? AND id IN (SELECT w.id FROM workers w "
                            "JOIN work_groups gr ON gr.id=w.group_id WHERE gr.supervisor_id=?) ORDER BY id",
                            (w["row"].get("org"), w["id"]))
    elif w and w["kind"] == "staff":
        rows = conn.execute("SELECT * FROM workers WHERE employer=? ORDER BY id", (w["row"].get("org"),))
    else:
        rows = conn.execute("SELECT * FROM workers ORDER BY id")
    return jsonify([db.public_worker(r) for r in rows])


@app.get("/api/workers/<int:worker_id>")
def worker_detail(worker_id):
    conn = get_db()
    w = get_worker(conn, worker_id)
    open_shift = conn.execute("SELECT id FROM shifts WHERE worker_id=? AND end IS NULL "
                              "ORDER BY start DESC LIMIT 1", (worker_id,)).fetchone()
    w["open_shift_id"] = open_shift["id"] if open_shift else None
    w["site_radius_m"] = config.SITE_RADIUS_M
    # The work site with its boundary (the app only lets the worker check in inside it), and today's day pass.
    w["site_info"] = sites.worker_site(conn, w)
    w["day_pass"] = sites.day_pass_site(conn, worker_id, db.now().date().isoformat())
    w["group"] = worker_group(conn, w)  # {name, supervisor, site}: who the worker's Site Supervisor is
    w["schedule"] = groups.schedule_out(conn, w, db.now().date())  # today's work hours and the 15-minute buffer
    return jsonify(db.public_worker(w))


@app.get("/api/staff")
def list_staff():
    conn = get_db()
    w = who()
    if w and w["kind"] == "staff":  # only the caller's own employer or NGO
        rows = conn.execute("SELECT * FROM staff WHERE org=? ORDER BY id", (w["row"].get("org"),))
    else:
        rows = conn.execute("SELECT * FROM staff ORDER BY id")
    return jsonify([db.public_staff(r) for r in rows])


# --- worker: check in / out / voice -------------------------------------------

@app.post("/api/shifts/checkin")
def checkin():
    conn = get_db()
    b = body()
    worker_id = num(b.get("worker_id"), "worker_id", cast=int) or token_worker_id(conn)
    if worker_id is None:
        fail(400, "worker_id is required")
    worker = get_worker(conn, worker_id)
    lat, lng = coord(b.get("lat"), "lat"), coord(b.get("lng"), "lng")
    # Offline check-ins keep the time they were taken on the phone ("taken_at" is the app's name for it).
    # That time may not be in the future, nor more than OFFLINE_DAYS old, nor inside the worker's last shift;
    # a time more than a few minutes old is marked start_source='offline' (sealed) so the manager can tell.
    given = time_value(b.get("start") or b.get("taken_at"), "taken_at")
    start, start_source = db.iso(db.now()), None
    if given:
        start = not_future(given, "the check-in time")
        if db.parse_time(start) < db.now() - timedelta(days=OFFLINE_DAYS):
            fail(400, f"this check-in is more than {OFFLINE_DAYS} days old; add the shift with your manager",
                 "checkin_too_old")
        if db.parse_time(start) < db.now() - CLOCK_SKEW:
            start_source = "offline"

    # Check and insert in one write transaction, so two requests at once cannot open two shifts.
    conn.execute("BEGIN IMMEDIATE")
    try:
        open_shift = conn.execute("SELECT id FROM shifts WHERE worker_id=? AND end IS NULL",
                                  (worker["id"],)).fetchone()
        if open_shift:
            conn.execute("ROLLBACK")
            fail(409, "worker already has an open shift; check out first",
                 "already_checked_in", open_shift_id=open_shift["id"])
        last_end = conn.execute("SELECT MAX(end) FROM shifts WHERE worker_id=?", (worker["id"],)).fetchone()[0]
        if last_end and db.parse_time(start) < db.parse_time(last_end):
            conn.execute("ROLLBACK")
            fail(400, "this check-in time is before the end of your last shift", "checkin_overlaps")
        selfie = save_upload("selfie", "selfies")
        audio = save_upload("audio", "voice")  # a voice note instead of the selfie (camera not working)
        # The work hours that applied at check-in are saved (and sealed) on the shift, so a later change to the
        # group's hours cannot move this shift's end time and erase overtime. None on Sundays and public holidays.
        sch = groups.schedule_for(conn, worker, db.parse_time(start).date()) or {}
        cur = conn.execute(
            "INSERT INTO shifts (worker_id, start, break_min, lat, lng, selfie_path, selfie_sha256, start_source, "
            "start_voice_path, start_voice_sha256, sched_start, sched_end, status) "
            "VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')",
            (worker["id"], start, lat, lng, selfie, upload_sha(selfie), start_source, audio, upload_sha(audio),
             sch.get("start"), sch.get("end")))
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    out = shift_json(conn, cur.lastrowid)
    with_location(out, location_check(worker, lat, lng, start))
    return jsonify(out), 201


END_REASONS = ("battery", "no_signal", "forgot", "company_transport", "sent_home", "emergency", "other")


def end_reason(value):
    if value in (None, ""):
        return None
    if value not in END_REASONS:
        fail(400, "reason must be one of " + ", ".join(END_REASONS))
    return value


def short_text(value, name, limit=500):
    text = str(value or "").strip()
    if len(text) > limit:
        fail(400, f"{name} is too long (at most {limit} characters)")
    return text or None


@app.post("/api/shifts/<int:shift_id>/checkout")
def checkout(shift_id):
    """JSON {end, set_by_worker, reason?, note?, lat?, lng?}, or multipart with the same fields plus a
    check-out `selfie`, or an `audio` voice note as proof instead of the selfie. reason / note say why the worker added the finish time by hand."""
    conn = get_db()
    b = body()
    row = get_shift_row(conn, shift_id)
    if row["hash"]:
        fail(409, "shift is already sealed")
    given = time_value(b.get("end"), "end")
    end = not_future(given, "the finish time") if given else db.iso(db.now())
    # Forgotten check-out: the worker sets his real end time next morning -> "set_by_worker".
    # The app sends {"set_by_worker": true}; {"end_source": "set_by_worker"} works too.
    end_source = b.get("end_source") or ("set_by_worker" if truthy(b.get("set_by_worker")) else "live")
    if end_source not in ("live", "set_by_worker"):
        fail(400, "end_source must be live or set_by_worker")
    if end_source == "live" and db.parse_time(end) < db.now() - LIVE_END_WINDOW:
        # A "live" check-out is the time it reaches the server; an older time is one the worker set.
        end = db.iso(db.now())
    reason, note = end_reason(b.get("reason")), short_text(b.get("note"), "note")
    selfie = save_upload("selfie", "selfies")
    audio = save_upload("audio", "voice")
    try:
        db.seal_shift(conn, shift_id, end=end, end_source=end_source,
                      end_lat=coord(b.get("lat"), "lat"), end_lng=coord(b.get("lng"), "lng"),
                      break_min=num(b.get("break_min"), "break_min", cast=int),
                      end_selfie_path=selfie, end_reason=reason, end_note=note,
                      end_selfie_sha256=upload_sha(selfie),
                      end_voice_path=audio, end_voice_sha256=upload_sha(audio))
    except ValueError as e:
        fail(409 if "sealed" in str(e) else 400, str(e))
    out = shift_json(conn, shift_id)
    worker = get_worker(conn, row["worker_id"])
    with_location(out, location_check(worker, out["end_lat"], out["end_lng"], end))
    return jsonify(out)


@app.post("/api/shifts/<int:shift_id>/manager-checkout")
def manager_checkout(shift_id):
    """Manager or director ends a shift the worker could not: {end, reason, note, spoke_to_worker}.
    The shift stays pending; the worker sees "finish time added by your manager"."""
    conn = get_db()
    b = body()
    row = get_shift_row(conn, shift_id)
    if row["hash"]:
        fail(409, "shift is already sealed")
    end = time_value(b.get("end"), "end") or num(None, "end", required=True)
    if db.parse_time(end) > db.now():
        fail(400, "end must not be in the future")
    reason = end_reason(b.get("reason")) or fail(400, "reason is required")
    note = short_text(b.get("note"), "note")
    if truthy(b.get("spoke_to_worker")):
        note = "\n".join(x for x in (note, "Manager spoke to the worker.") if x)
    try:
        db.seal_shift(conn, shift_id, end=end, end_source="manager", end_reason=reason, end_note=note)
    except ValueError as e:
        fail(409 if "sealed" in str(e) else 400, str(e))
    return jsonify(shift_json(conn, shift_id))


@app.post("/api/shifts/<int:shift_id>/voice")
def voice(shift_id):
    conn = get_db()
    row = get_shift_row(conn, shift_id)
    if row["hash"]:
        fail(409, "shift is sealed; its note can no longer change. Reply to a dispute instead.")
    audio = save_upload("audio", "voice", required=True)
    worker = get_worker(conn, row["worker_id"])
    lang = request.form.get("lang") or request.form.get("language") or worker["language"]

    result = transcribe(upload_abspath(audio), lang)
    english = (result.get("english") or "").strip()
    facts = result.get("facts") or {}

    # Several voice notes on one shift: keep every sentence, newest facts win.
    note_text = "\n".join(t for t in (row["note_text"], english) if t) or None
    old_facts = json.loads(row["note_facts"]) if row["note_facts"] else {}
    merged = {**old_facts, **{k: v for k, v in facts.items() if v is not None}}
    conn.execute("UPDATE shifts SET note_text=?, note_facts=? WHERE id=?",
                 (note_text, json.dumps(merged, ensure_ascii=False) if merged else None, shift_id))

    return jsonify(shift=shift_json(conn, shift_id), text=result.get("text"), transcript=result.get("text"),
                   english=english, facts=facts, audio_path=audio)


@app.get("/api/workers/<int:worker_id>/shifts")
def worker_shifts(worker_id):
    conn = get_db()
    get_worker(conn, worker_id)
    month = request.args.get("month")
    shifts = db.worker_shifts(conn, worker_id, month)
    # Each shift's overtime as the pay check counts it (past 8 h a day or 44 h a week), so the app's
    # hours and the pay check always agree.
    before = db.week_before(conn, worker_id, month) if month and timesheet.valid_month(month) else ()
    log = rules.logged(shifts, before=before)
    ot = log["ot_by_shift"]
    grace = {g["shift_id"]: g["minutes"] for g in log["grace"]}  # short overtime within the grace: shown, not counted
    for s in shifts:
        s["ot_hours"] = ot.get(s["id"]) if s.get("end") else None
        s["ot_grace_min"] = grace.get(s["id"], 0)
    return jsonify(shifts)


@app.get("/api/shifts/<int:shift_id>")
def shift_detail(shift_id):
    return jsonify(shift_json(get_db(), shift_id))


@app.get("/api/workers/<int:worker_id>/verify")
def verify(worker_id):
    conn = get_db()
    get_worker(conn, worker_id)
    return jsonify(db.verify_chain(conn, worker_id))


# --- manager / co-worker ------------------------------------------------------

@app.get("/api/shifts")
def manager_shifts():
    """Manager dashboard: ?date=YYYY-MM-DD (default today), ?status=, ?site=, ?open=1"""
    conn = get_db()
    db.apply_confirm_rule(conn)
    date = request.args.get("date") or db.now().date().isoformat()
    sql = ("SELECT s.* FROM shifts s JOIN workers w ON w.id=s.worker_id "
           "WHERE substr(s.start,1,10)=?")
    args = [date]
    if staff_org():  # a Site Manager sees their own employer's workers, a Site Supervisor their own group's
        sql += " AND w.employer=?"
        args.append(staff_org())
    if staff_org("manager"):
        sql += " AND w.id IN (SELECT w2.id FROM workers w2 JOIN work_groups gr ON gr.id=w2.group_id WHERE gr.supervisor_id=?)"
        args.append(who()["id"])
    if request.args.get("status"):
        sql += " AND s.status=?"
        args.append(request.args["status"])
    if request.args.get("site"):
        sql += " AND w.site=?"
        args.append(request.args["site"])
    if request.args.get("open") in ("1", "true"):
        sql += " AND s.end IS NULL"
    sql += " ORDER BY s.start"
    out = []
    for r in conn.execute(sql, args):
        s = db.shift_out(conn, r)
        s["worker_name"] = conn.execute("SELECT name FROM workers WHERE id=?", (s["worker_id"],)).fetchone()[0]
        out.append(s)
    return jsonify(out)


@app.post("/api/shifts/<int:shift_id>/confirm")
def manager_confirm(shift_id):
    """{"decision": "confirm"} (or an empty body) or {"decision": "report", "report": "...", "end": "...optional"}.

    A report on a shift that is still open ends it (sealed with end_source='manager').
    """
    conn = get_db()
    b = body()
    row = get_shift_row(conn, shift_id)
    decision = word(b.get("decision"), "confirm")
    if row["status"] in ("disputed", "decided"):
        fail(409, f"shift is {row['status']}; it can no longer be confirmed")
    now = db.iso(db.now())

    if decision == "confirm":
        if not row["hash"]:
            fail(409, "shift is still open; it can be confirmed after check-out")
        window_closed(conn, row)
        conn.execute("INSERT INTO confirmations (shift_id, kind, decision, note, created_at) "
                     "VALUES (?, 'manager', 'confirmed', ?, ?)", (shift_id, b.get("note"), now))
        conn.execute("UPDATE shifts SET status='confirmed' WHERE id=?", (shift_id,))
        return jsonify(shift_json(conn, shift_id))

    if decision == "report":
        return file_report(conn, row, b.get("report"), time_value(b.get("end"), "end"))

    fail(400, "decision must be confirm or report")


def window_closed(conn, row):
    """A manager confirms or reports a shift within CONFIRM_HOURS (48 h) of its end. After that the
    worker's record stands as it is (status no_reply), and the manager can no longer change that."""
    if db.confirm_window_open(row):
        return
    db.apply_confirm_rule(conn, row["worker_id"])
    hours = f"{config.CONFIRM_HOURS:g}"
    fail(409, f"the {hours} hours to confirm or report this shift have passed; the worker's record stands",
         "confirm_window_closed", confirm_by=db.iso(db.confirm_by(row)))


def file_report(conn, row, report, manager_end):
    """The manager does not agree with the worker's time: opens a dispute the worker can reply to."""
    shift_id = row["id"]
    report = (report or "").strip()
    if not report:
        fail(400, "a report is required when a manager does not confirm or ends a shift")
    if row["status"] in ("disputed", "decided"):
        fail(409, f"shift is {row['status']}; it can no longer be reported")
    if row["hash"]:
        window_closed(conn, row)
    now = db.iso(db.now())
    if manager_end and db.parse_time(manager_end) < db.parse_time(row["start"]):
        fail(400, "the manager's end time must not be before the start")
    if manager_end and db.parse_time(manager_end) > db.now() + CLOCK_SKEW:
        fail(400, "the manager's end time is in the future", "time_in_future")
    if not row["hash"]:
        try:
            db.seal_shift(conn, shift_id, end=manager_end or now, end_source="manager")
        except ValueError as e:
            fail(400, str(e))
    me = who()
    reported_by = me["id"] if me and me["kind"] == "staff" else None
    conn.execute("INSERT INTO confirmations (shift_id, kind, decision, note, created_at) "
                 "VALUES (?, 'manager', 'report', ?, ?)", (shift_id, report, now))
    cur = conn.execute("INSERT INTO disputes (shift_id, report, manager_end, status, created_at, reported_by) "
                       "VALUES (?, ?, ?, 'open', ?, ?)", (shift_id, report, manager_end, now, reported_by))
    conn.execute("UPDATE shifts SET status='disputed' WHERE id=?", (shift_id,))
    return jsonify(shift=shift_json(conn, shift_id), dispute_id=cur.lastrowid), 201


@app.post("/api/shifts/<int:shift_id>/report")
def manager_report(shift_id):
    """The team screens' report: {manager_end, report}."""
    conn = get_db()
    b = body()
    return file_report(conn, get_shift_row(conn, shift_id), b.get("report"),
                       time_value(b.get("manager_end") or b.get("end"), "manager_end"))


def voter_key(conn, shift_id):
    """HMAC(server secret, co-worker id + shift id), or None when nobody is signed in (local testing)."""
    me = who()
    if not me or me["kind"] != "worker":
        return None
    secret = db.get_meta(conn, "voter_secret")
    if not secret:
        secret = secrets.token_hex(32)
        db.set_meta(conn, "voter_secret", secret)
    return hmac.new(bytes.fromhex(secret), f"{me['id']}:{shift_id}".encode(), hashlib.sha256).hexdigest()


@app.post("/api/shifts/<int:shift_id>/coworker")
def coworker_confirm(shift_id):
    """Anonymous: no name, phone or id of the co-worker is accepted or stored.

    {"decision": "confirm" | "deny", "end": "optional, the end time being confirmed"}
    """
    conn = get_db()
    b = body()
    row = get_shift_row(conn, shift_id)
    decision = word(b.get("decision"), "confirm")
    if decision not in ("confirm", "deny"):
        fail(400, "decision must be confirm or deny")
    stored = "denied" if decision == "deny" else ("confirmed_end" if b.get("end") else "confirmed")
    note = time_value(b.get("end"), "end") if b.get("end") else None
    # One answer per co-worker per shift, so one friend cannot confirm a shift ten times. Only a keyed hash
    # is stored: nobody (the employer included) can work out which co-worker it was.
    voter = voter_key(conn, shift_id)
    if voter and conn.execute("SELECT 1 FROM confirmations WHERE shift_id=? AND kind='coworker' AND voter=?",
                              (shift_id, voter)).fetchone():
        fail(409, "You have already answered for this shift.", "already_answered")
    conn.execute("INSERT INTO confirmations (shift_id, kind, decision, note, created_at, voter) "
                 "VALUES (?, 'coworker', ?, ?, ?, ?)", (shift_id, stored, note, db.iso(db.now()), voter))
    s = shift_json(conn, row["id"])
    return jsonify({"shift_id": s["id"], "coworker_confirms": s["coworker_confirms"], "status": s["status"]}), 201


# --- disputes -----------------------------------------------------------------

def dispute_out(conn, row):
    """A dispute with its shift and worker, plus what the director's review screen shows: who reported it,
    how far from the site the worker checked out, and how many co-workers answered."""
    d = db.row_dict(row)
    d["shift"] = shift_json(conn, d["shift_id"])
    worker = get_worker(conn, d["shift"]["worker_id"])
    d["worker"] = db.public_worker(dict(worker))
    mgr = None
    if d.get("reported_by"):
        mgr = conn.execute("SELECT name FROM staff WHERE id=?", (d["reported_by"],)).fetchone()
    if mgr is None and worker.get("group_id"):  # reports from before reported_by existed: the group's Site Supervisor
        mgr = conn.execute("SELECT s.name FROM staff s JOIN work_groups gr ON gr.supervisor_id=s.id WHERE gr.id=?",
                           (worker["group_id"],)).fetchone()
    if mgr is None:
        mgr = conn.execute("SELECT name FROM staff WHERE role='manager' AND org=? ORDER BY id LIMIT 1",
                           (worker.get("employer"),)).fetchone()
    d["manager_name"] = mgr["name"] if mgr else None
    sh = d["shift"]
    home = sites.worker_site(conn, worker)
    d["checkout_m"] = (round(distance_m(sh["end_lat"], sh["end_lng"], home["lat"], home["lng"]))
                       if home and sh["end_lat"] is not None and sh["end_lng"] is not None else None)
    # Inside the site boundary (or a day-pass site) at check-out: the screen shows a far check-out in red.
    d["checkout_on_site"] = (sites.check(conn, worker, sh["end_lat"], sh["end_lng"], (sh["end"] or "")[:10] or None)["result"]
                             == "on_site") if sh["end_lat"] is not None and sh["end_lng"] is not None else None
    answers = conn.execute("SELECT decision FROM confirmations WHERE shift_id=? AND kind='coworker'",
                           (d["shift_id"],)).fetchall()
    d["end_proof"] = sh.get("proof_out")  # "selfie", "voice" (camera not working) or None
    d["coworkers_yes"] = sum(1 for a in answers if a["decision"] in ("confirmed", "confirmed_end"))
    d["coworkers_of"] = len(answers)
    end = db.parse_time(d["decided_at"]) if d.get("decided_at") else db.now()
    d["open_days"] = max(0, (end.date() - db.parse_time(d["created_at"]).date()).days)
    return d


def get_dispute_row(conn, dispute_id):
    row = conn.execute("SELECT * FROM disputes WHERE id=?", (dispute_id,)).fetchone()
    if row is None:
        fail(404, "dispute not found")
    return row


@app.get("/api/disputes")
def list_disputes():
    conn = get_db()
    status = request.args.get("status")
    sql, args, where = "SELECT d.* FROM disputes d JOIN shifts s ON s.id=d.shift_id JOIN workers w ON w.id=s.worker_id", [], []
    if status:
        where.append("d.status=?")
        args.append(status)
    if staff_org():  # a Site Manager sees their own employer's disputes, a Site Supervisor their own group's
        where.append("w.employer=?")
        args.append(staff_org())
    if staff_org("manager"):
        where.append("w.id IN (SELECT w2.id FROM workers w2 JOIN work_groups gr ON gr.id=w2.group_id WHERE gr.supervisor_id=?)")
        args.append(who()["id"])
    rows = conn.execute(sql + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY d.id DESC", args)
    return jsonify([dispute_out(conn, r) for r in rows])


@app.get("/api/disputes/<int:dispute_id>")
def dispute_detail(dispute_id):
    conn = get_db()
    return jsonify(dispute_out(conn, get_dispute_row(conn, dispute_id)))


@app.post("/api/disputes/<int:dispute_id>/reply")
def dispute_reply(dispute_id):
    """Worker's reply: {"reply": "..."} or multipart with an `audio` voice reply."""
    conn = get_db()
    d = get_dispute_row(conn, dispute_id)
    if d["status"] != "open":
        fail(409, "dispute is decided and locked")
    reply = (body().get("reply") or "").strip()
    if "audio" in request.files:
        audio = save_upload("audio", "voice", required=True)
        shift = get_shift_row(conn, d["shift_id"])
        worker = get_worker(conn, shift["worker_id"])
        lang = request.form.get("lang") or request.form.get("language") or worker["language"]
        result = transcribe(upload_abspath(audio), lang)
        reply = "\n".join(t for t in (reply, (result.get("english") or "").strip()) if t)
    if not reply:
        fail(400, "reply text or audio is required")
    if d["worker_reply"]:
        reply = d["worker_reply"] + "\n" + reply
    conn.execute("UPDATE disputes SET worker_reply=? WHERE id=?", (reply, dispute_id))
    return jsonify(dispute_out(conn, get_dispute_row(conn, dispute_id)))


@app.post("/api/disputes/<int:dispute_id>/decide")
def dispute_decide(dispute_id):
    """Director: {"decision": "worker" | "manager", "note": "..."}. Locks the dispute."""
    return decide(dispute_id, word(body().get("decision")))


@app.post("/api/disputes/<int:dispute_id>/decision")
def dispute_decision(dispute_id):
    """The team screens' name for /decide: {"side": "worker" | "manager", "note": "..."}."""
    return decide(dispute_id, word(body().get("side")))


def decide(dispute_id, decision):
    conn = get_db()
    b = body()
    if decision not in ("worker", "manager"):
        fail(400, "the decision must be worker or manager")
    conn.execute("BEGIN IMMEDIATE")
    d = conn.execute("SELECT * FROM disputes WHERE id=?", (dispute_id,)).fetchone()
    if d is None or d["status"] != "open":
        conn.execute("ROLLBACK")
        fail(404 if d is None else 409, "dispute not found" if d is None else "dispute is already decided and locked")
    conn.execute("UPDATE disputes SET decision=?, decision_note=?, status='decided', decided_at=? WHERE id=?",
                 (decision, b.get("note"), db.iso(db.now()), dispute_id))
    conn.execute("UPDATE shifts SET status='decided' WHERE id=?", (d["shift_id"],))
    conn.execute("COMMIT")
    return jsonify(dispute_out(conn, get_dispute_row(conn, dispute_id)))


# --- payslips -------------------------------------------------------------------

# The numbers ai.extract_payslip() reads, in the order the app lists them:
# (ai.py key, the worker app's key, label, unit). basic and net have the app's names (basic_pay,
# total_paid: what was paid). rest_days_worked is stored but not listed: the pay check does not use it
# (rest days come from the worker's own shifts), so the worker is not asked to fill it in.
PAYSLIP_FIELDS = (
    ("basic", "basic_pay", "Basic pay", "$"),
    ("ot_hours", "ot_hours", "Overtime hours", "h"),
    ("ot_pay", "ot_pay", "Overtime pay", "$"),
    ("rest_day_pay", "rest_day_pay", "Rest day pay", "$"),
    ("deductions", "deductions", "Deductions", "$"),
    ("net", "total_paid", "Total paid", "$"),
)
PAYSLIP_FIGURES = tuple(f[0] for f in PAYSLIP_FIELDS) + ("rest_days_worked",)
APP_TO_AI_KEY = {app_key: ai_key for ai_key, app_key, _, _ in PAYSLIP_FIELDS}
APP_TO_AI_KEY.update(net_pay="net", rest_days_worked="rest_days_worked")  # older names still accepted


# A pay line that is not on the payslip (or could not be read) counts as $0 paid: most payslips leave out
# lines that were not paid, such as rest-day pay. The worker sees $0.00 on "Is this right?" and can still
# say it is wrong and retake the photo. Basic pay and the total are never set to $0: a missing basic would
# claim the whole salary, so it stays "not shown" and the check says so.
# Overtime hours missing while overtime pay was read: the hours are worked out from the pay (rules.py), so
# they are not set to 0 (that would claim overtime the payslip shows as paid).
ZERO_IF_MISSING = ("ot_pay", "rest_day_pay", "deductions")


def zero_missing_lines(figures):
    zeroed = [k for k in ZERO_IF_MISSING if figures.get(k) is None]
    if figures.get("ot_hours") is None and figures.get("ot_pay") is None:
        zeroed.append("ot_hours")
    for k in zeroed:
        figures[k] = 0
    if zeroed:
        figures["zeroed"] = sorted(set(figures.get("zeroed") or []) | set(zeroed))
    figures["missing"] = [k for k in (figures.get("missing") or []) if figures.get(k) is None]
    return figures


def payslip_json(row, conn=None):
    """A payslip as the worker app reads it: `figures` is the labelled list
    [{key, label, value, confidence, unit}], `missing` lists the app keys that could not be read.
    What ai.extract_payslip() returned is stored unchanged and returned as `figures_raw`.
    `employer` is the name read off the payslip, else the worker's employer."""
    p = db.payslip_out(row)
    employer = (p["figures"] or {}).get("employer") if isinstance(p["figures"], dict) else None
    if not employer and conn is not None:
        w = conn.execute("SELECT employer FROM workers WHERE id=?", (p["worker_id"],)).fetchone()
        employer = w["employer"] if w else None
    p["employer"] = employer
    raw = p["figures"] if isinstance(p["figures"], dict) else {}
    conf = raw.get("confidence")
    conf = conf if isinstance(conf, (int, float)) and not isinstance(conf, bool) else None
    unread = set(raw.get("missing") or [])
    figures = []
    for ai_key, key, label, unit in PAYSLIP_FIELDS:
        if ai_key not in raw and ai_key not in unread:
            continue  # not on this payslip at all (e.g. paid in cash, no payslip)
        value = raw.get(ai_key)
        figures.append({"key": key, "label": label, "value": value, "unit": unit,
                        "confidence": 0.0 if value is None else conf})
    p.update(payslip_id=p["id"], figures=figures, figures_raw=raw, confidence=conf,
             missing=[f["key"] for f in figures if f["value"] is None])
    return p


def read_payslip(path):
    """ai.extract_payslip(), or None if it fails in a way ai.py does not catch.
    503 ai_busy when the AI service needed to read it did not answer: the photo may be fine, try again."""
    try:
        return ai.extract_payslip(path)
    except ai.AIBusy:
        app.logger.warning("payslip reading: AI service busy or offline")
        fail(503, "The payslip reader is busy. Your photo was not lost. Please try again.", "ai_busy")
    except Exception:  # noqa: BLE001  an AI failure must not crash the route
        app.logger.exception("ai.extract_payslip failed")
        return None


@app.post("/api/payslips")
def payslip_check():
    """Multipart: worker_id (or the sign-in token), photo, optional month (YYYY-MM).

    No payslip at all (cash, bank transfer without payslip): send worker_id, month
    and payment_method=cash|bank_no_payslip, optional amount_paid, no photo.
    The figures are stored exactly as ai.extract_payslip() returns them.
    """
    conn = get_db()
    b = body()
    worker_id = num(b.get("worker_id"), "worker_id", cast=int) or token_worker_id(conn)
    if worker_id is None:
        fail(400, "worker_id is required")
    worker = get_worker(conn, worker_id)
    if b.get("month") and not (isinstance(b["month"], str) and timesheet.valid_month(b["month"])):
        fail(400, "month must be YYYY-MM")
    photo = save_upload("photo", "payslips")

    if photo:
        figures = read_payslip(upload_abspath(photo))
        if not isinstance(figures, dict) or all(figures.get(k) is None for k in PAYSLIP_FIGURES):
            fail(422, "The payslip could not be read. Take the photo again in good light.", "photo_unreadable")
        zero_missing_lines(figures)
    else:
        if not b.get("month"):
            fail(400, "send a payslip photo, or month and payment_method when there is no payslip")
        figures = {"no_payslip": True, "payment_method": b.get("payment_method") or "cash",
                   "amount_paid": num(b.get("amount_paid"), "amount_paid"), "pay_date": b.get("pay_date")}
    # The month printed on the payslip wins over the month the worker picked in the app: a worker who
    # uploads October's payslip while checking November gets October's check, not a false shortfall.
    month = (figures.get("month") if photo else None) or b.get("month") or db.now().strftime("%Y-%m")
    figures.setdefault("month", month)

    shifts = db.worker_shifts(conn, worker["id"], month)
    check = rules.check_pay(shifts, figures, worker["basic_salary"], db.week_before(conn, worker["id"], month))
    cur = conn.execute(
        "INSERT INTO payslips (worker_id, month, photo_path, figures_json, check_json, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (worker["id"], month, photo, json.dumps(figures, ensure_ascii=False),
         json.dumps(check, ensure_ascii=False), db.iso(db.now())))
    return jsonify(payslip_json(conn.execute("SELECT * FROM payslips WHERE id=?", (cur.lastrowid,)).fetchone(), conn)), 201


@app.post("/api/payslips/<int:payslip_id>/check")
def payslip_recheck(payslip_id):
    """The worker marks lines the reader got wrong as "not shown": the app's list
    {"figures": [{"key": "ot_pay", "value": null}, ...]} or ai.py's keys {"figures": {"ot_pay": null}}.

    Every number must come from the payslip photo, so the employer can never say the worker made one up:
    a value may only be null (not shown, never counted as $0) or the value that was read. Typing in a new
    number is refused (400 figures_from_photo); retake the photo instead. Updates the stored figures (keys
    listed in edited_by_worker) and re-runs the pay check.
    """
    conn = get_db()
    row = conn.execute("SELECT * FROM payslips WHERE id=?", (payslip_id,)).fetchone()
    if row is None:
        fail(404, "payslip not found")
    edits = body().get("figures")
    if isinstance(edits, list):
        try:
            edits = {APP_TO_AI_KEY.get(f["key"], f["key"]): f.get("value") for f in edits}
        except (TypeError, KeyError, AttributeError):
            fail(400, "figures must be a list of {key, value}")
    if not isinstance(edits, dict) or not edits:
        fail(400, "figures must be a list of {key, value} or an object of field: number")
    for k, v in edits.items():
        if k not in PAYSLIP_FIGURES:
            fail(400, f"figures.{k} is not a payslip figure")
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
            fail(400, f"figures.{k} must be a number or null")
    figures = json.loads(row["figures_json"]) if row["figures_json"] else {}
    for k, v in edits.items():
        read = figures.get(k)
        if v is not None and (not isinstance(read, (int, float)) or isinstance(read, bool)
                              or abs(float(read) - float(v)) > 0.005):
            fail(400, "Payslip figures come only from the photo. Take the photo again to read a line.",
                 "figures_from_photo")
    changed = sorted(k for k, v in edits.items() if figures.get(k) != v)
    figures.update(edits)
    figures["edited_by_worker"] = sorted(set(figures.get("edited_by_worker") or []) | set(changed))
    # A line the worker marked "not shown" is missing now; pay lines then count as $0 (basic and total stay missing).
    figures["missing"] = sorted({k for k in (figures.get("missing") or []) if figures.get(k) is None}
                                | {k for k, v in edits.items() if v is None})
    zero_missing_lines(figures)

    worker = get_worker(conn, row["worker_id"])
    shifts = db.worker_shifts(conn, worker["id"], row["month"])
    check = rules.check_pay(shifts, figures, worker["basic_salary"], db.week_before(conn, worker["id"], row["month"]))
    conn.execute("UPDATE payslips SET figures_json=?, check_json=? WHERE id=?",
                 (json.dumps(figures, ensure_ascii=False), json.dumps(check, ensure_ascii=False), payslip_id))
    return jsonify(payslip_json(conn.execute("SELECT * FROM payslips WHERE id=?", (payslip_id,)).fetchone(), conn))


@app.get("/api/workers/<int:worker_id>/timesheet")
def worker_timesheet(worker_id):
    """The worker's timesheet for one month (?month=YYYY-MM, default this month): a printable page,
    or a spreadsheet file with ?format=csv. See timesheet.py."""
    conn = get_db()
    worker = get_worker(conn, worker_id)
    month = request.args.get("month") or db.now().strftime("%Y-%m")
    if not timesheet.valid_month(month):
        fail(400, "month must be YYYY-MM")
    data = timesheet.build(conn, worker, month)
    name = f"saksi-timesheet-{month}"
    if request.args.get("format") == "csv":
        return Response(timesheet.to_csv(data), mimetype="text/csv",
                         headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
    resp = Response(render_template("timesheet.html", t=data), mimetype="text/html")
    resp.headers["Content-Disposition"] = f'inline; filename="{name}.html"'
    return resp


@app.get("/api/workers/<int:worker_id>/payslips")
def worker_payslips(worker_id):
    conn = get_db()
    get_worker(conn, worker_id)
    rows = conn.execute("SELECT * FROM payslips WHERE worker_id=? ORDER BY month, id", (worker_id,)).fetchall()
    out = []
    for r in rows:
        p = payslip_json(r, conn)
        # The newest raise / pay claim sent from this check, so a new phone can still open it (Past checks).
        x = conn.execute("SELECT * FROM raises WHERE payslip_id=? ORDER BY id DESC LIMIT 1", (r["id"],)).fetchone()
        p["raise"] = {k: x[k] for k in ("id", "to_whom", "ngo", "stage", "owed", "sent_at", "reply_due",
                                         "supervisor_due", "manager_due")} if x else None
        out.append(p)
    return jsonify(out)


@app.get("/api/payslips/<int:payslip_id>")
def payslip_detail(payslip_id):
    conn = get_db()
    row = conn.execute("SELECT * FROM payslips WHERE id=?", (payslip_id,)).fetchone()
    if row is None:
        fail(404, "payslip not found")
    return jsonify(payslip_json(row, conn))


RAISE_REPLY_DAYS = 7


@app.post("/api/payslips/<int:payslip_id>/raise")
def payslip_raise(payslip_id):
    """"Raise this": {to: "supervisor" (default) | "director" | "caseworker", ngo (TWC2 / MWC for a caseworker),
    message, attachments, lang, share_photo}, or multipart with the same fields plus a `voice` note.

    To the Site Supervisor: a pay claim (claims.py) with 48 hours to answer, then the Site Manager with 120 hours;
    "director" (older phones) starts at the Site Manager. 400 not_underpaid, 409 claim_open.
    To a caseworker: a case is shared with that NGO for this month (the case builder's statement only, so
    the reply is quick; the worker can still share a full case from the Share screen)."""
    conn = get_db()
    b = body()
    row = conn.execute("SELECT * FROM payslips WHERE id=?", (payslip_id,)).fetchone()
    if row is None:
        fail(404, "payslip not found")
    to = word(b.get("to")) or "supervisor"
    if to not in ("supervisor", "director", "caseworker"):
        fail(400, "to must be supervisor, director or caseworker")
    ngo = (b.get("ngo") or "").strip() or None if isinstance(b.get("ngo"), str) else None
    if to == "caseworker" and ngo not in ("TWC2", "MWC"):
        fail(400, "ngo must be TWC2 or MWC")
    message = short_text(b.get("message"), "message", 2000) or fail(400, "message is required")
    attachments = b.get("attachments") or []
    if isinstance(attachments, str):
        attachments = [a.strip() for a in attachments.split(",") if a.strip()]
    month = row["month"]
    check = json.loads(row["check_json"]) if row["check_json"] else {}
    owed = check.get("owed", check.get("owed_total"))
    worker = get_worker(conn, row["worker_id"])
    if to in ("supervisor", "director"):
        # A pay claim to the company (claims.py): Site Supervisor 48 h, then Site Manager 120 h.
        claims.advance(conn)
        if check.get("status") != "underpaid" or not (owed or 0) > 0:
            fail(400, "Only a payslip check that found money owed can be sent as a pay claim.", "not_underpaid")
        if claims.open_claim_for(conn, payslip_id):
            fail(409, "A pay claim for this payslip is already waiting for an answer.", "claim_open")
        voice = save_upload("voice", "voice")
        rid = claims.start(conn, payslip_id=payslip_id, worker=worker, to=to, month=month, owed=owed, message=message,
                           attachments=attachments, voice=voice, lang=b.get("lang") if isinstance(b.get("lang"), str) else None,
                           share_photo=truthy(b.get("share_photo")))
        r = claims.get_raise(conn, rid)
        return jsonify(status="waiting", raise_id=rid, stage=r["stage"], sent_at=r["sent_at"], reply_due=r["reply_due"],
                       supervisor_due=r["supervisor_due"], manager_due=r["manager_due"], case_id=None), 201
    voice = save_upload("voice", "voice")
    case_id = make_case(conn, worker, ngo, [month], list(SHAREABLE), use_ai=False)
    sent = db.now()
    due = (sent + timedelta(days=RAISE_REPLY_DAYS)).date().isoformat()
    cur = conn.execute("INSERT INTO raises (payslip_id, worker_id, to_whom, ngo, month, owed, message, attachments, "
                       "voice_path, lang, case_id, status, sent_at, reply_due) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'waiting', ?, ?)",
                       (payslip_id, worker["id"], to, ngo, month, owed, message, json.dumps(attachments), voice,
                        b.get("lang"), case_id, db.iso(sent), due))
    return jsonify(status="waiting", raise_id=cur.lastrowid, sent_at=db.iso(sent), reply_due=due, case_id=case_id), 201


# --- cases (caseworker) --------------------------------------------------------

def latest_checks(conn, worker_id, months=None):
    """The newest pay check for each month."""
    rows = conn.execute("SELECT month, check_json FROM payslips WHERE worker_id=? ORDER BY id",
                        (worker_id,)).fetchall()
    by_month = {}
    for r in rows:
        if months and r["month"] not in months:
            continue
        by_month[r["month"]] = json.loads(r["check_json"]) if r["check_json"] else {}
    return [dict(c, month=c.get("month") or m) for m, c in sorted(by_month.items())]


SHAREABLE = ("shifts", "voice_notes", "payslips", "pay_check")
OT_KINDS = ("unpaid_overtime", "ot_underpaid")
REST_KINDS = ("unpaid_rest_day", "rest_day_unpaid")
PH_KINDS = ("unpaid_public_holiday", "ph_unpaid")


def month_span(months):
    """["2026-07", ..., "2026-11"] -> "Jul to Nov 2026"."""
    if not months:
        return ""
    def fmt(m, year=True):
        y, mo = m.split("-")
        name = ("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())[int(mo) - 1]
        return f"{name} {y}" if year else name
    first, last = months[0], months[-1]
    if first == last:
        return fmt(first)
    return f"{fmt(first, year=first[:4] != last[:4])} to {fmt(last)}"


# Pay check names -> the names Saksi Reader was trained on (ai/make_dataset.py make_case()).
SUMMARY_ITEM = {"unpaid_overtime": "ot_underpaid", "unpaid_rest_day": "rest_day_unpaid",
                "unpaid_public_holiday": "ph_unpaid"}
SUMMARY_FLAG = {"ot_over_monthly_cap": "ot_cap_exceeded", "day_over_limit": "day_over_12h"}


def summary_input(worker, case):
    """The case in the exact shape ai.summarise_case() was trained on."""
    totals = {}
    flags = []
    for m in case.get("months", []):
        for i in m.get("items", []):
            t = SUMMARY_ITEM.get(i.get("kind"), i.get("kind") or i.get("type"))
            totals[t] = round(totals.get(t, 0) + (i.get("amount") or 0), 2)
        for f in m.get("flags", []):
            name = SUMMARY_FLAG.get(f.get("kind")) if isinstance(f, dict) else f
            if name and name not in flags:
                flags.append(name)
    counts = (case.get("evidence_index") or {}).get("status_counts") or {}
    months = [m["month"] for m in case.get("months", []) if m.get("month")]
    return {
        "worker": {"name": worker["name"], "trade": worker.get("trade") or "worker",
                   "basic_salary": worker["basic_salary"], "employer": worker.get("employer"),
                   "site": worker.get("site")},
        "period": {"from": months[0] if months else None, "to": months[-1] if months else None},
        "shifts": {"total": (case.get("evidence_index") or {}).get("shifts_logged", 0),
                   "confirmed": counts.get("confirmed", 0), "no_reply": counts.get("no_reply", 0),
                   "disputed": counts.get("disputed", 0)},
        "checks": {"owed": case.get("total_owed", 0),
                   "items": [{"type": t, "amount": a} for t, a in totals.items()], "flags": flags},
    }


@app.get("/api/workers/<int:worker_id>/case-summary")
def case_summary(worker_id):
    """Totals shown on the worker's Share case screen, before anything is shared."""
    conn = get_db()
    worker = get_worker(conn, worker_id)
    shifts = db.worker_shifts(conn, worker_id)
    checks = latest_checks(conn, worker_id)
    case = case_builder.build(worker, shifts, checks)
    items = [i for m in case.get("months", []) for i in m.get("items", [])]
    ot = [i for i in items if i.get("kind") in OT_KINDS]
    rest = [i for i in items if i.get("kind") in REST_KINDS]
    ph = [i for i in items if i.get("kind") in PH_KINDS]
    months = sorted(c["month"] for c in checks if c.get("month"))
    return jsonify(
        months=month_span(months),
        month_list=months,
        ot_unpaid_hours=round(sum(i.get("hours", 0) for i in ot), 2),
        ot_unpaid_amount=round(sum(i.get("amount", 0) for i in ot), 2),
        rest_days_unpaid=sum(i.get("days", 0) for i in rest),
        rest_days_amount=round(sum(i.get("amount", 0) for i in rest), 2),
        ph_days_unpaid=sum(i.get("days", 0) for i in ph),
        ph_amount=round(sum(i.get("amount", 0) for i in ph), 2),
        total_owed=case.get("total_owed", 0),
        shifts_logged=sum(1 for s in shifts if s["end"]),
        payslips=len(checks),
        voice_notes=sum(1 for s in shifts if s["note_text"]),
        deadline=worker_deadline(conn, worker),
    )


def owed_months(conn, worker_id):
    return [c["month"] for c in latest_checks(conn, worker_id)
            if c.get("month") and (c.get("owed_total", c.get("owed")) or 0) > 0]


def worker_deadline(conn, worker):
    """deadline.claim_deadline for this worker today (SGT), or None when nothing is owed."""
    return deadline.claim_deadline(owed_months(conn, worker["id"]), db.now().date(), worker.get("left_on"))


@app.get("/api/workers/<int:worker_id>/claim-deadline")
def claim_deadline(worker_id):
    """Time left to file a salary claim at TADM for the oldest money owed (deadline.py)."""
    conn = get_db()
    worker = get_worker(conn, worker_id)
    d = worker_deadline(conn, worker)
    return jsonify(d or {"deadline": None, "left_on": worker.get("left_on"), "source_checked": deadline.SOURCE_CHECKED})


@app.post("/api/workers/<int:worker_id>/left-job")
def left_job(worker_id):
    """{left_on: "YYYY-MM-DD" | null}: the worker's last day at this employer (their own statement), or null
    to say they still work there. Not in the future, not before their first shift."""
    conn = get_db()
    worker = get_worker(conn, worker_id)
    raw = body().get("left_on")
    left_on = None
    if raw not in (None, ""):
        try:
            left_on = datetime.strptime(str(raw), "%Y-%m-%d").date() if isinstance(raw, str) else None
        except ValueError:
            left_on = None
        if left_on is None:
            fail(400, "left_on must be YYYY-MM-DD")
        if left_on > db.now().date():
            fail(400, "your last day cannot be in the future", "left_on_in_future")
        first = conn.execute("SELECT MIN(start) FROM shifts WHERE worker_id=?", (worker_id,)).fetchone()[0]
        if first and left_on.isoformat() < first[:10]:
            fail(400, "your last day cannot be before your first shift", "left_on_too_early")
    conn.execute("UPDATE workers SET left_on=? WHERE id=?", (left_on.isoformat() if left_on else None, worker_id))
    worker["left_on"] = left_on.isoformat() if left_on else None
    return jsonify(left_on=worker["left_on"], deadline=worker_deadline(conn, worker))


@app.post("/api/cases")
def create_case():
    """{"worker_id": 1, "ngo": "TWC2" | "MWC",
        "months": ["2026-11", ...] (optional, default all),
        "shared": ["shifts", "voice_notes", "payslips", "pay_check"] (optional, default all)}

    Only what the worker ticked goes into the case.
    """
    conn = get_db()
    b = body()
    worker = get_worker(conn, num(b.get("worker_id"), "worker_id", cast=int) or token_worker_id(conn)
                        or num(None, "worker_id", True, int))
    ngo = (b.get("ngo") or "").strip()
    if ngo not in ("TWC2", "MWC"):
        fail(400, "ngo must be TWC2 or MWC")
    months = b.get("months") or None
    if isinstance(months, str):
        months = [m.strip() for m in months.split(",") if m.strip()]
    shared = b.get("shared")
    if shared is None:
        shared = list(SHAREABLE)
    elif isinstance(shared, str):
        shared = [x.strip() for x in shared.split(",") if x.strip()]
    if not isinstance(shared, list) or not shared or any(x not in SHAREABLE for x in shared):
        fail(400, "shared must list one or more of: " + ", ".join(SHAREABLE))

    case_id = make_case(conn, worker, ngo, months, shared)
    return jsonify(get_case(conn, case_id)), 201


def make_case(conn, worker, ngo, months, shared, use_ai=True, extra=None, status="shared"):
    """Builds the case from only what the worker ticked and stores it; returns the case id.
    extra: more sections stored (and so sealed) with the case, e.g. the evidence pack's (evidence_pack.py)."""
    shifts = db.worker_shifts(conn, worker["id"])
    if months:
        shifts = [s for s in shifts if s["start"][:7] in months]
    if "shifts" not in shared:
        shifts = []
    if "voice_notes" not in shared:
        shifts = [dict(s, note_text=None, note_facts=None) for s in shifts]
    checks = latest_checks(conn, worker["id"], months) if "pay_check" in shared else []
    pay_events = salary.events(conn, worker["id"], months) if "pay_check" in shared else []
    case = case_builder.build(worker, shifts, checks, pay_events)
    case["shared"] = [x for x in SHAREABLE if x in shared]
    # Saksi Reader drafts the caseworker statement; it may only repeat amounts that are in the case.
    statement = None
    if use_ai:
        try:
            statement = ai.summarise_case(summary_input(worker, case))
        except Exception:  # noqa: BLE001  not yet hardened in ai.py; keep the case builder's statement
            app.logger.exception("ai.summarise_case failed")
    if isinstance(statement, str) and statement.strip():
        case["statement"] = statement.strip()
    if extra:
        case.update(extra)
    cur = conn.execute("INSERT INTO cases (worker_id, ngo, status, summary, created_at) VALUES (?, ?, ?, ?, ?)",
                       (worker["id"], ngo, status, json.dumps(case, ensure_ascii=False), db.iso(db.now())))
    proof.seal_case(conn, cur.lastrowid)  # verify code + fingerprint printed on the claim summary
    return cur.lastrowid


@app.get("/api/cases")
def list_cases():
    conn = get_db()
    sql, args = ("SELECT c.*, w.name AS worker_name, w.language AS worker_language FROM cases c "
                 "JOIN workers w ON w.id=c.worker_id"), []
    ngo = staff_org("caseworker") or request.args.get("ngo")  # a caseworker sees their NGO's cases only
    sql += " WHERE c.status<>'pack'"   # evidence packs are the worker's own, never in an NGO inbox
    if ngo:
        sql += " AND c.ngo=? AND c.status<>'withdrawn'"   # the worker stopped sharing it
        args.append(ngo)
    sql += " ORDER BY c.created_at DESC, c.id DESC"
    return jsonify([db.case_out(r, full=False) for r in conn.execute(sql, args)])


def get_case(conn, case_id):
    row = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
    if row is None:
        fail(404, "case not found")
    c = db.case_out(row)
    seal = proof.seal_of(conn, case_id)
    c["verify"] = {"code": seal["code"], "fingerprint": proof.group(seal["case_sha256"]),
                   "anchor": seal["anchor"]} if seal else None
    return c


@app.get("/api/cases/<int:case_id>")
def case_detail(case_id):
    conn = get_db()
    c = get_case(conn, case_id)
    proof.log_access(conn, case_id, who(), "opened")
    if who() is None or who().get("kind") == "worker":
        c["access_log"] = proof.access_log(conn, case_id)  # who opened the case, for the worker
    return jsonify(c)


@app.get("/api/cases/<int:case_id>/access")
def case_access(case_id):
    """Who opened or verified this case, and when (newest first). The worker's own views are not listed."""
    conn = get_db()
    get_case(conn, case_id)
    return jsonify(proof.access_log(conn, case_id))


@app.post("/api/cases/<int:case_id>/status")
def case_status(case_id):
    """Caseworker moves a case along: shared -> reviewing -> filed -> closed."""
    conn = get_db()
    get_case(conn, case_id)
    status = word(body().get("status"))
    if status not in ("shared", "reviewing", "filed", "closed"):
        fail(400, "status must be shared, reviewing, filed or closed")
    conn.execute("UPDATE cases SET status=? WHERE id=?", (status, case_id))
    return jsonify(get_case(conn, case_id))


@app.post("/api/cases/<int:case_id>/withdraw")
def case_withdraw(case_id):
    """The worker stops sharing a case: from now on the NGO can no longer open it, its export, or the
    worker's shifts and payslips through it. (A copy the caseworker already printed or saved stays theirs.)"""
    conn = get_db()
    get_case(conn, case_id)
    conn.execute("UPDATE cases SET status='withdrawn' WHERE id=?", (case_id,))
    return jsonify(get_case(conn, case_id))


@app.get("/api/cases/<int:case_id>/export")
def case_export(case_id):
    conn = get_db()
    c = get_case(conn, case_id)
    proof.log_access(conn, case_id, who(), "downloaded the summary")
    verify_url = None
    if c.get("verify"):
        verify_url = request.host_url.rstrip("/") + "/verify/" + c["verify"]["code"]
    return render_template("claim_summary.html", c=c, case=c["case"] or {}, generated=db.iso(db.now()),
                           verify_url=verify_url,
                           demo=db.get_meta(conn, "seed_id") is not None)


# --- files and the worker app ---------------------------------------------------

@app.get("/uploads/<path:rel>")
def uploads(rel):
    return send_from_directory(config.UPLOAD_DIR, rel)


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/sw.js")
def service_worker():
    # Served from the root so its scope covers the whole app.
    resp = send_from_directory(app.static_folder, "sw.js", mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/manifest.webmanifest")
def manifest():
    return send_from_directory(app.static_folder, "manifest.webmanifest", mimetype="application/manifest+json")


# evidence_pack.py builds on the case code above (it cannot import app: app imports it).
evidence_pack.HOOKS.update(make_case=make_case, shareable=SHAREABLE, deadline=worker_deadline,
                           get_worker=get_worker, month_span=month_span)


def ensure_db():
    conn = db.connect()
    db.init_db(conn)
    conn.close()


if __name__ == "__main__":
    import sys
    ensure_db()
    ai.prepare()  # on a Mac: compile the local payslip reader in the background (first run only)
    if "--https" in sys.argv:
        # Self-signed HTTPS for a phone on the same Wi-Fi (needs: pip install cryptography).
        # The phone warns about the certificate once. A cloudflared/ngrok tunnel is better for the demo.
        app.run(host=config.HOST, port=config.PORT, threaded=True, ssl_context="adhoc")
    else:
        app.run(host=config.HOST, port=config.PORT, threaded=True)
