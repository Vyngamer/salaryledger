"""Salary not paid / salary received: the worker's own log of what arrived and when.

MOM (mom.gov.sg/employment-practices/salary/paying-salary, checked 9 Dec 2026): salary must be paid "within
7 days after the end of the salary period", overtime within 14 days, and "Non-payment of salary is an
offence". A salary period is at most a month here (calendar month), so a month's salary is due by the
7th of the next month and its overtime by the 14th.

    POST /api/workers/<id>/salary   {month: "2026-11", kind: "not_paid" | "received",
                                      amount (received only), date (received only, YYYY-MM-DD),
                                      photo (optional: bank message or cash envelope)}
    GET  /api/workers/<id>/salary   -> [{..., due_by, ot_due_by, late_days}]

These are the worker's statements, logged when they made them (logged_at, server time); the case file
says so. A received amount is a statement too, never read into a payslip check.
"""
import calendar
import uuid
from datetime import date, datetime, timedelta

from pathlib import Path

from flask import Blueprint, jsonify, request

import config
import db
from common import body, fail, get_db

salary_bp = Blueprint("salary", __name__)
KINDS = ("not_paid", "received")
SALARY_DAYS, OT_DAYS = 7, 14
PHOTO_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".pdf"}


def save_photo():
    """Optional photo of the bank message or cash envelope, kept with the payslip photos."""
    f = request.files.get("photo")
    if f is None or not f.filename:
        return None
    ext = Path(f.filename).suffix.lower()
    if ext not in PHOTO_TYPES:
        fail(400, f"photo: file type {ext or '(none)'} not accepted")
    folder = config.UPLOAD_DIR / "payslips"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{ext}"
    f.save(folder / name)
    return f"payslips/{name}"


def due_dates(month):
    y, m = int(month[:4]), int(month[5:7])
    end = date(y, m, calendar.monthrange(y, m)[1])
    return end + timedelta(days=SALARY_DAYS), end + timedelta(days=OT_DAYS)


def _month(value):
    try:
        datetime.strptime(str(value), "%Y-%m")
    except ValueError:
        fail(400, "month must be YYYY-MM")
    return str(value)


def event_out(r):
    e = db.row_dict(r)
    due, ot_due = due_dates(e["month"])
    e["due_by"], e["ot_due_by"] = due.isoformat(), ot_due.isoformat()
    when = date.fromisoformat(e["received_on"]) if e.get("received_on") else db.now().date()
    e["late_days"] = max(0, (when - due).days)
    e["source"] = "worker_statement"
    return e


def events(conn, worker_id, months=None):
    rows = conn.execute("SELECT * FROM salary_events WHERE worker_id=? ORDER BY month, id", (worker_id,))
    out = [event_out(r) for r in rows]
    return [e for e in out if not months or e["month"] in months]


@salary_bp.post("/api/workers/<int:worker_id>/salary")
def log_salary(worker_id):
    conn = get_db()
    if conn.execute("SELECT 1 FROM workers WHERE id=?", (worker_id,)).fetchone() is None:
        fail(404, "worker not found")
    b = body()
    month = _month(b.get("month"))
    kind = b.get("kind")
    if kind not in KINDS:
        fail(400, "kind must be not_paid or received")
    due, _ = due_dates(month)
    today = db.now().date()
    if month > today.strftime("%Y-%m"):
        fail(400, "that month has not started yet")
    amount = received_on = None
    if kind == "not_paid":
        if conn.execute("SELECT 1 FROM salary_events WHERE worker_id=? AND month=? AND kind='received'",
                        (worker_id, month)).fetchone():
            fail(409, f"you already logged the salary for {month} as received", "already_received")
        if today <= due:
            fail(400, f"the salary for {month} is due by {due.isoformat()}; log it after that day",
                 "not_due_yet", due_by=due.isoformat())
    else:
        try:
            amount = round(float(b.get("amount")), 2)
        except (TypeError, ValueError, OverflowError):
            fail(400, "amount is required")
        if not 0 < amount < 100000:
            fail(400, "amount must be above 0")
        try:
            received_on = date.fromisoformat(str(b.get("date") or today.isoformat()))
        except ValueError:
            fail(400, "date must be YYYY-MM-DD")
        if received_on > today:
            fail(400, "the date cannot be in the future", "time_in_future")
        received_on = received_on.isoformat()
    photo = save_photo()
    cur = conn.execute(
        "INSERT INTO salary_events (worker_id, month, kind, amount, received_on, photo_path, photo_sha256, logged_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (worker_id, month, kind, amount, received_on, photo,
         db.file_sha256(config.UPLOAD_DIR / photo) if photo else None, db.iso(db.now())))
    if kind == "not_paid":  # an approved pay claim for this month whose pay-by date has passed is now unsuccessful
        import claims
        claims.advance(conn)
    conn.commit()
    return jsonify(event_out(conn.execute("SELECT * FROM salary_events WHERE id=?", (cur.lastrowid,)).fetchone())), 201


@salary_bp.get("/api/workers/<int:worker_id>/salary")
def list_salary(worker_id):
    conn = get_db()
    return jsonify(events(conn, worker_id))
