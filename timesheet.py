"""The worker's timesheet for one month, to back them up when their pay is wrong.

GET /api/workers/{id}/timesheet?month=YYYY-MM            printable page (Print -> Save as PDF)
GET /api/workers/{id}/timesheet?month=YYYY-MM&format=csv spreadsheet file

Everything comes from the worker's own sealed record: each shift with its times, hours, overtime,
whether the check-in was at the site, who set the finish time, and what the manager did with it
(confirmed, no reply within 48 hours, disputed, decided). Each row carries the start of its seal
(the hash), and the page says whether the whole chain still verifies, so anyone can tell the record
was not changed after it was saved. When the month's payslip was checked, the pay check is added.
Only the worker can export it (guard.py): it contains their pay.
"""
import csv
import io
import json
import re
from datetime import datetime

import db
import rules
import sites

STATUS_TEXT = {
    "pending": "Waiting for the Site Supervisor",
    "confirmed": "Confirmed by the Site Supervisor",
    "no_reply": "No Site Supervisor reply within 48 hours: the worker's record stands",
    "disputed": "Site Supervisor disputed it: waiting for the Site Manager",
    "decided": "Decided by the Site Manager",
}
LOCATION_TEXT = {
    "on_site": "At the site",
    "not_at_usual_site": "Not at the usual site",
    "unknown_site": "Location saved (no site set)",
    "no_location": "No location",
}
SET_BY_TEXT = {"device": "Check-out on the phone", "worker": "Added by the worker",
               "manager": "Added by the Site Supervisor"}
# New columns go at the end, so spreadsheets made from older exports keep their column positions.
CSV_COLUMNS = ["date", "day", "start", "end", "break_min", "hours", "ot_hours", "rest_day", "location",
               "finish_time_set_by", "manager", "coworker_confirms", "seal", "ot_within_grace_min", "scheduled",
               "late_min", "early_min"]


def valid_month(month):
    return bool(month) and re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month) is not None


def hm(iso):
    return iso[11:16] if iso else ""


def build(conn, worker, month):
    """Everything the page and the spreadsheet show, as plain data."""
    cfg = rules.settings()
    normal = cfg["normal_day_hours"]
    shifts = db.worker_shifts(conn, worker["id"], month)  # also applies the 48-hour rule
    rows = []
    for s in shifts:
        hours = s["hours"]
        status = STATUS_TEXT.get(s["status"], s["status"])
        if s["status"] == "pending" and s.get("confirm_by"):
            status += f" (until {s['confirm_by'][8:10]}/{s['confirm_by'][5:7]} {hm(s['confirm_by'])})"
        if s["status"] == "decided" and (s.get("dispute") or {}).get("decision"):
            status += f": {s['dispute']['decision']}'s time"
        loc = sites.check(conn, worker, s["lat"], s["lng"], s["start"][:10])
        rows.append({
            "date": s["start"][:10],
            "day": datetime.fromisoformat(s["start"]).strftime("%a"),
            "start": hm(s["start"]),
            "end": hm(s["end"]) if s["end"] else "not checked out",
            "break_min": s["break_min"] or 0,
            "hours": hours,
            "ot_hours": None,  # filled in below from the rules engine (daily and 44-hour-week overtime)
            "rest_day": bool(s.get("rest_day")),
            "holiday": rules.public_holiday(s),
            "location": LOCATION_TEXT.get(loc["result"], loc["result"]),
            "set_by": SET_BY_TEXT.get(s.get("end_set_by"), "") if s["end"] else "",
            "reason": s.get("reason"),
            "manager": status,
            "coworkers": s.get("coworker_confirms") or 0,
            "manager_end": s.get("manager_end"),
            "seal": (s.get("hash") or "")[:12],
            "long_day": hours is not None and hours > cfg["max_day_hours"],
            # Work hours sealed at check-in (groups.schedule_for) and the labels against them (db.schedule_marks).
            "scheduled": f"{s['sched_start']}\u2013{s['sched_end']}" if s.get("sched_start") and s.get("sched_end") else "",
            "late_min": s.get("late_min") or 0,
            "early_min": s.get("early_min") or 0,
        })
    done = [r for r in rows if r["hours"] is not None]
    logged = rules.logged(shifts, cfg, db.week_before(conn, worker["id"], month))
    grace = {g["shift_id"]: g["minutes"] for g in logged["grace"]}
    for s, row in zip(shifts, rows):
        row["grace_min"] = grace.get(s.get("id"), 0)  # overtime within the grace: shown, not counted (rules.py)
        if row["hours"] is not None:
            row["ot_hours"] = logged["ot_by_shift"].get(s.get("id"), 0.0)
    counts = {}
    for s in shifts:
        counts[s["status"]] = counts.get(s["status"], 0) + 1
    chain = db.verify_chain(conn, worker["id"])
    return {
        "worker": {"name": worker["name"], "employee_no": worker.get("employee_no"),
                   "employer": worker.get("employer"), "site": worker.get("site"), "trade": worker.get("trade")},
        "month": month,
        "month_label": datetime.strptime(month, "%Y-%m").strftime("%B %Y"),
        "generated": db.iso(db.now()),
        "normal_day_hours": normal,
        "weekly_hours": cfg["weekly_hours"],
        "rows": rows,
        "totals": {"days": len({r["date"] for r in done}), "hours": round(sum(r["hours"] for r in done), 2),
                   "ot_hours": round(logged["ot_hours"], 2), "rest_days": len(logged["rest_days"]),
                   "long_days": len(logged["long_days"]), "ot_cap": cfg["ot_monthly_cap"]},
        "status_counts": counts,
        "confirmed": counts.get("confirmed", 0) + counts.get("decided", 0),
        "chain": {"ok": chain["ok"], "checked": chain["checked"], "broken": len(chain["broken"]),
                  "head": (chain["head"] or "")[:16]},
        "pay": pay_check(conn, worker["id"], month),
    }


def pay_check(conn, worker_id, month):
    """The month's latest checked payslip: what the record says was due, what was paid, what is owed."""
    row = conn.execute("SELECT id, figures_json, check_json, created_at FROM payslips "
                       "WHERE worker_id=? AND month=? AND check_json IS NOT NULL ORDER BY id DESC LIMIT 1",
                       (worker_id, month)).fetchone()
    if row is None:
        return None
    try:
        figures = json.loads(row["figures_json"] or "{}")
        check = json.loads(row["check_json"] or "{}")
    except ValueError:
        return None
    paid = figures.get("amount_paid") if figures.get("no_payslip") else figures.get("net")
    return {"payslip_id": row["id"], "checked_at": row["created_at"], "status": check.get("status"),
            "due": (check.get("record") or {}).get("total"), "paid": paid,
            "owed": check.get("owed_total", check.get("owed")) or 0,
            "items": check.get("items") or [], "no_payslip": bool(figures.get("no_payslip"))}


def to_csv(data):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([f"Saksi timesheet: {data['worker']['name']}", data["worker"].get("employee_no") or "",
                data["worker"].get("employer") or "", data["month"], f"generated {data['generated']}"])
    w.writerow(CSV_COLUMNS)
    for r in data["rows"]:
        w.writerow([r["date"], r["day"], r["start"], r["end"], r["break_min"],
                    "" if r["hours"] is None else r["hours"], "" if r["ot_hours"] is None else r["ot_hours"],
                    "yes" if r["rest_day"] else "", r["location"], r["set_by"], r["manager"], r["coworkers"],
                    r["seal"], r["grace_min"] or "", r["scheduled"], r["late_min"] or "", r["early_min"] or ""])
    t = data["totals"]
    w.writerow([])
    w.writerow(["total", f"{t['days']} days", "", "", "", t["hours"], t["ot_hours"], t["rest_days"]])
    if data["pay"]:
        p = data["pay"]
        w.writerow(["pay check", f"due {p['due']}", f"paid {p['paid']}", f"owed {p['owed']}"])
    w.writerow(["record check", "unchanged since saved" if data["chain"]["ok"] else "CHANGED AFTER SAVING",
                f"{data['chain']['checked']} sealed shifts checked"])
    return "﻿" + out.getvalue()  # the byte-order mark makes Excel read the file as UTF-8
