"""Pay claims: from a checked payslip that is short, the worker sends a claim to their Site Supervisor, who has
CLAIM_SUPERVISOR_HOURS (48) to approve it; if not, it goes to the Site Manager, who has CLAIM_MANAGER_HOURS (120)
more. If the Site Manager does not approve it either, it is unsuccessful: the worker is notified (notify.py) and
the app opens "What to do next" (file at TADM, bring the evidence pack, free help).

Stages (raises.stage): supervisor -> manager -> approved | unsuccessful; withdrawn by the worker. Old raises have
stage NULL and work as before. "Doesn't approve" = no answer in time, or Not approved (a Site Supervisor's moves
it up at once, a Site Manager's makes it unsuccessful at once; both need a short reason the worker sees).
Approve needs a pay-by date at most 14 days ahead (MOM: overtime must be paid within 14 days). If the worker
later logs "not paid" for that month after the pay-by date, the claim becomes unsuccessful (not_paid).

advance() moves claims on when time runs out. It is idempotent, runs at the start of every claim and alert
route, and every 5 minutes in a background thread (start_ticker) so a push goes out when nobody opens the app.

Privacy: a claim shows the company that one month's pay check and the worker's message, only because the worker
sent it; staff read it only here (never through the payslip routes), without basic salary, rates, other months,
voice notes or locations (claim_out).

    GET  /api/claims                       Site Supervisor: their own claims at their stage; Site Manager: the
                                           company's claims at the manager stage, and every closed one
    GET  /api/claims/<id>                  the worker; the Site Supervisor named on it; the Site Manager
    POST /api/claims/<id>/answer           {decision: approve | not_approved, pay_by?, note}  whoever holds it now
    POST /api/claims/<id>/withdraw         the worker
    GET  /api/workers/<id>/notifications   the worker (unread first)
    POST /api/notifications/<id>/read      the worker
    GET  /api/push/key (public), POST /api/push/subscribe, POST /api/push/unsubscribe   the worker
"""
import json
import logging
import threading
import time
from datetime import date, datetime, timedelta

from flask import Blueprint, g, jsonify

import config
import db
import notify
from common import body, fail, get_db

claims_bp = Blueprint("claims", __name__)
log = logging.getLogger("saksi.claims")
OPEN = ("supervisor", "manager")
CLOSED = ("approved", "unsuccessful", "withdrawn")
PAY_BY_MAX_DAYS = 14
STAFF_HIDDEN = ("basic_pay", "hourly", "ot_rate", "rates", "rate", "detail")


def _iso(dt):
    return db.iso(dt) if dt else None


def _hours(h):
    return timedelta(hours=float(h))


# --- the state machine ------------------------------------------------------------------------------

def start(conn, *, payslip_id, worker, to, month, owed, message, attachments, voice, lang, share_photo):
    """A new claim to the Site Supervisor (or straight to the Site Manager when there is none, or when an
    older phone sends to='director'). Returns the raise id."""
    now = db.now()
    sup = None
    if to == "supervisor" and worker.get("group_id"):
        r = conn.execute("SELECT supervisor_id FROM work_groups WHERE id=?", (worker["group_id"],)).fetchone()
        sup = r["supervisor_id"] if r else None
    if sup:
        stage, sup_due, esc, mgr_due = "supervisor", now + _hours(config.CLAIM_SUPERVISOR_HOURS), None, None
    else:
        stage, sup_due, esc, mgr_due = "manager", None, now, now + _hours(config.CLAIM_MANAGER_HOURS)
    reply_due = (mgr_due or (sup_due + _hours(config.CLAIM_MANAGER_HOURS))).date().isoformat()
    cur = conn.execute(
        "INSERT INTO raises (payslip_id, worker_id, to_whom, month, owed, message, attachments, voice_path, lang, "
        "status, sent_at, reply_due, stage, supervisor_id, supervisor_due, escalated_at, manager_due, share_photo) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'waiting', ?, ?, ?, ?, ?, ?, ?, ?)",
        (payslip_id, worker["id"], "supervisor" if sup else "director", month, owed, message, json.dumps(attachments),
         voice, lang, _iso(now), reply_due, stage, sup, _iso(sup_due), _iso(esc), _iso(mgr_due), 1 if share_photo else 0))
    return cur.lastrowid


def _escalate(conn, r, now):
    n = conn.execute("UPDATE raises SET stage='manager', escalated_at=?, manager_due=? WHERE id=? AND stage='supervisor'",
                     (_iso(now), _iso(now + _hours(config.CLAIM_MANAGER_HOURS)), r["id"])).rowcount
    return bool(n)


def _close(conn, r, stage, now, *, by=None, note=None, reason=None, pay_by=None):
    n = conn.execute("UPDATE raises SET stage=?, status=?, decided_at=?, decided_by=?, decision_note=?, reason=?, pay_by=? "
                     "WHERE id=? AND stage=?", (stage, stage, _iso(now), by, note, reason, pay_by, r["id"], r["stage"])).rowcount
    if n and stage in ("approved", "unsuccessful"):
        notify.send(conn, r["worker_id"], "claim_" + stage, r["id"])
    return bool(n)


def advance(conn, now=None):
    """Move every claim whose time ran out. Safe to call any time; returns the ids that changed."""
    now = now or db.now()
    changed = []
    for r in conn.execute("SELECT * FROM raises WHERE stage='supervisor' AND supervisor_due<=?", (_iso(now),)).fetchall():
        if _escalate(conn, dict(r), db.parse_time(r["supervisor_due"])):
            changed.append(r["id"])
    for r in conn.execute("SELECT * FROM raises WHERE stage='manager' AND manager_due<=?", (_iso(now),)).fetchall():
        if _close(conn, dict(r), "unsuccessful", now, note="timeout", reason="timeout"):
            changed.append(r["id"])
    for r in conn.execute("SELECT * FROM raises WHERE stage='approved' AND pay_by<?", (now.date().isoformat(),)).fetchall():
        if not_paid_after(conn, r["worker_id"], r["month"], r["pay_by"]):
            if _close(conn, dict(r), "unsuccessful", now, note="not_paid", reason="not_paid", pay_by=r["pay_by"]):
                changed.append(r["id"])
    return changed


def not_paid_after(conn, worker_id, month, pay_by):
    return conn.execute("SELECT 1 FROM salary_events WHERE worker_id=? AND month=? AND kind='not_paid' AND substr(logged_at,1,10)>?",
                        (worker_id, month, pay_by)).fetchone() is not None


_ticker = {"started": False}


def start_ticker(interval=300):
    """Every 5 minutes, advance() on its own connection, so a push goes out even when nobody opens the app.
    Once per process (Render runs one gunicorn worker). Not under pytest."""
    import sys
    if _ticker["started"] or "pytest" in sys.modules or getattr(config, "CLAIM_TICKER", True) is False:
        return
    _ticker["started"] = True

    def run():
        while True:
            time.sleep(interval)
            try:
                conn = db.connect()
                try:
                    advance(conn)
                finally:
                    conn.close()
            except Exception:  # noqa: BLE001  keep ticking
                log.exception("claims.advance failed")
    threading.Thread(target=run, name="saksi-claims", daemon=True).start()


# --- what each side sees ----------------------------------------------------------------------------

def get_raise(conn, raise_id):
    r = conn.execute("SELECT * FROM raises WHERE id=?", (raise_id,)).fetchone()
    if r is None or r["stage"] is None:
        fail(404, "pay claim not found")
    return dict(r)


def due_of(r):
    return r.get("supervisor_due") if r["stage"] == "supervisor" else r.get("manager_due") if r["stage"] == "manager" else None


def hours_left(r, now):
    due = due_of(r)
    return None if not due else max(0, int((db.parse_time(due) - now).total_seconds() // 3600))


def _staff_name(conn, sid):
    r = conn.execute("SELECT name FROM staff WHERE id=?", (sid,)).fetchone() if sid else None
    return r["name"] if r else None


def _strip(x):
    """The pay check without what the company must not get from a claim: basic salary, rates, explanations."""
    if isinstance(x, dict):
        return {k: _strip(v) for k, v in x.items() if k not in STAFF_HIDDEN}
    if isinstance(x, list):
        return [_strip(v) for v in x]
    return x


def claim_out(conn, r, who, now):
    worker = conn.execute("SELECT id, name, employee_no FROM workers WHERE id=?", (r["worker_id"],)).fetchone()
    p = conn.execute("SELECT check_json, photo_path FROM payslips WHERE id=?", (r["payslip_id"],)).fetchone()
    check = json.loads(p["check_json"]) if p and p["check_json"] else {}
    is_worker = who is None or who.get("kind") == "worker"
    table = {"record": check.get("record"), "paid": check.get("paid"),
             "items": [{k: i.get(k) for k in ("kind", "amount", "hours", "days", "rule", "detail")} for i in check.get("items", [])]}
    out = {
        "id": r["id"], "worker_id": r["worker_id"], "worker_name": worker["name"] if worker else None,
        "employee_no": worker["employee_no"] if worker else None, "month": r["month"], "owed": r["owed"],
        "stage": r["stage"], "message": r["message"], "sent_at": r["sent_at"],
        "supervisor": {"id": r["supervisor_id"], "name": _staff_name(conn, r["supervisor_id"])} if r["supervisor_id"] else None,
        "supervisor_due": r["supervisor_due"], "escalated_at": r["escalated_at"], "manager_due": r["manager_due"],
        "due": due_of(r), "hours_left": hours_left(r, now),
        "decided_at": r["decided_at"], "decided_by": _staff_name(conn, r["decided_by"]), "decision_note": r["decision_note"],
        "reason": r["reason"], "pay_by": r["pay_by"], "share_photo": bool(r["share_photo"]),
        "photo": (f"/uploads/{p['photo_path']}" if p and p["photo_path"] and (is_worker or r["share_photo"]) else None),
        "check": table if is_worker else _strip(table),
    }
    if is_worker:
        out["voice"] = f"/uploads/{r['voice_path']}" if r.get("voice_path") else None
        out["lang"] = r.get("lang")
    return out


def caller():
    return g.get("who")


def _staff_role(who):
    return who and who.get("kind") == "staff" and who["row"].get("role")


@claims_bp.get("/api/claims")
def list_claims():
    conn = get_db()
    advance(conn)
    now, who = db.now(), caller()
    role = _staff_role(who)
    if role == "manager":
        rows = conn.execute("SELECT * FROM raises WHERE supervisor_id=? AND stage='supervisor' ORDER BY supervisor_due",
                            (who["id"],)).fetchall()
    else:
        org = who["row"].get("org") if who else None
        rows = conn.execute("SELECT r.* FROM raises r JOIN workers w ON w.id=r.worker_id WHERE w.employer=? AND "
                            "(r.stage='manager' OR (r.stage IN ('approved','unsuccessful','withdrawn') AND r.escalated_at IS NOT NULL)) "
                            "ORDER BY CASE r.stage WHEN 'manager' THEN 0 ELSE 1 END, COALESCE(r.manager_due, r.decided_at)",
                            (org,)).fetchall() if org else []
    out = []
    for r in rows:
        r = dict(r)
        w = conn.execute("SELECT name FROM workers WHERE id=?", (r["worker_id"],)).fetchone()
        out.append({"id": r["id"], "worker_id": r["worker_id"], "worker_name": w["name"] if w else None, "month": r["month"],
                    "owed": r["owed"], "stage": r["stage"], "due": due_of(r), "hours_left": hours_left(r, now),
                    "sent_at": r["sent_at"], "decided_at": r["decided_at"], "pay_by": r["pay_by"]})
    return jsonify(out)


@claims_bp.get("/api/claims/<int:raise_id>")
def claim_detail(raise_id):
    conn = get_db()
    advance(conn)
    return jsonify(claim_out(conn, get_raise(conn, raise_id), caller(), db.now()))


@claims_bp.post("/api/claims/<int:raise_id>/answer")
def answer(raise_id):
    conn = get_db()
    advance(conn)
    r = get_raise(conn, raise_id)
    who, now = caller(), db.now()
    role = _staff_role(who)
    holder = (r["stage"] == "supervisor" and role == "manager" and who["id"] == r["supervisor_id"]) or \
             (r["stage"] == "manager" and role == "director")
    if r["stage"] in CLOSED or (role == "manager" and r["stage"] != "supervisor"):
        fail(409, "This pay claim has moved on: it is no longer yours to answer.", "claim_closed", stage=r["stage"])
    if not holder:
        fail(409, "The Site Supervisor answers this pay claim first.", "claim_with_supervisor", stage=r["stage"])
    b = body()
    decision = b.get("decision") if isinstance(b.get("decision"), str) else None
    note = b.get("note") if isinstance(b.get("note"), str) else None
    note = (note or "").strip()[:500] or None
    if decision == "approve":
        try:
            pay_by = date.fromisoformat(str(b.get("pay_by")))
        except ValueError:
            fail(400, "pay_by is required (YYYY-MM-DD)", "pay_by_required")
        if not now.date() <= pay_by <= now.date() + timedelta(days=PAY_BY_MAX_DAYS):
            fail(400, f"pay_by must be from today to {PAY_BY_MAX_DAYS} days ahead", "pay_by_range")
        _close(conn, r, "approved", now, by=who["id"], note=note, pay_by=pay_by.isoformat())
    elif decision == "not_approved":
        if not note:
            fail(400, "Give a short reason: the worker will see it.", "reason_required")
        if r["stage"] == "supervisor":
            conn.execute("UPDATE raises SET decision_note=? WHERE id=?", (note, r["id"]))
            _escalate(conn, r, now)
        else:
            _close(conn, r, "unsuccessful", now, by=who["id"], note=note, reason="rejected")
    else:
        fail(400, "decision must be approve or not_approved")
    return jsonify(claim_out(conn, get_raise(conn, raise_id), who, now))


@claims_bp.post("/api/claims/<int:raise_id>/withdraw")
def withdraw(raise_id):
    conn = get_db()
    advance(conn)
    r = get_raise(conn, raise_id)
    if r["stage"] not in OPEN:
        fail(409, "This pay claim is already closed.", "claim_closed", stage=r["stage"])
    _close(conn, r, "withdrawn", db.now())
    return jsonify(claim_out(conn, get_raise(conn, raise_id), caller(), db.now()))


def open_claim_for(conn, payslip_id):
    return conn.execute("SELECT id FROM raises WHERE payslip_id=? AND stage IN ('supervisor','manager')",
                        (payslip_id,)).fetchone()


# --- notifications and web push ------------------------------------------------------------------

@claims_bp.get("/api/workers/<int:worker_id>/notifications")
def notifications(worker_id):
    conn = get_db()
    advance(conn)
    out = []
    for n in conn.execute("SELECT n.*, r.month, r.owed, r.stage, r.decision_note, r.pay_by, r.reason FROM notifications n "
                          "LEFT JOIN raises r ON r.id=n.raise_id WHERE n.worker_id=? "
                          "ORDER BY n.read_at IS NOT NULL, n.id DESC LIMIT 50", (worker_id,)).fetchall():
        out.append(dict(n))
    return jsonify(out)


@claims_bp.post("/api/notifications/<int:notification_id>/read")
def read_notification(notification_id):
    conn = get_db()
    n = conn.execute("SELECT * FROM notifications WHERE id=?", (notification_id,)).fetchone()
    if n is None:
        fail(404, "notification not found")
    if not n["read_at"]:
        conn.execute("UPDATE notifications SET read_at=? WHERE id=?", (db.iso(db.now()), notification_id))
    return jsonify(ok=True)


@claims_bp.get("/api/push/key")
def push_key():
    return jsonify(key=config.VAPID_PUBLIC_KEY or None, enabled=notify.push_on())


@claims_bp.post("/api/push/subscribe")
def push_subscribe():
    conn = get_db()
    who = caller()
    b = body()
    endpoint = b.get("endpoint")
    keys = b.get("keys") if isinstance(b.get("keys"), dict) else {}
    if not isinstance(endpoint, str) or not endpoint.startswith("https://") or len(endpoint) > 1000:
        fail(400, "endpoint must be an https URL")
    wid = who["id"] if who else b.get("worker_id")
    conn.execute("INSERT INTO push_subscriptions (worker_id, endpoint, p256dh, auth, created_at) VALUES (?, ?, ?, ?, ?) "
                 "ON CONFLICT(endpoint) DO UPDATE SET worker_id=excluded.worker_id, p256dh=excluded.p256dh, auth=excluded.auth",
                 (wid, endpoint, str(keys.get("p256dh") or "")[:200], str(keys.get("auth") or "")[:100], db.iso(db.now())))
    return jsonify(ok=True, push=notify.push_on())


@claims_bp.post("/api/push/unsubscribe")
def push_unsubscribe():
    conn = get_db()
    who = caller()
    endpoint = body().get("endpoint")
    conn.execute("DELETE FROM push_subscriptions WHERE endpoint=? AND (? IS NULL OR worker_id=?)",
                 (endpoint, who["id"] if who else None, who["id"] if who else None))
    return jsonify(ok=True)
