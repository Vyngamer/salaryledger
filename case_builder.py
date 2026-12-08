"""PLACEHOLDER for Fahim (Person E). Replace with the real case builder.

Interface the back end relies on:
    build(worker, shifts, checks) -> case dict (stored as JSON in cases.summary)

The real version puts Haaris's AI-drafted statement inside the dict; this
stand-in writes a plain template statement and only quotes amounts it computed.
"""
from collections import Counter


def build(worker, shifts, checks):
    months = sorted({c.get("month") for c in checks if c.get("month")})
    by_month = [{"month": c.get("month"), "owed": c.get("owed_total", 0),
                 "items": c.get("items", []), "flags": c.get("flags", [])}
                for c in sorted(checks, key=lambda c: c.get("month") or "")]
    total = round(sum(m["owed"] for m in by_month), 2)
    ot_hours = round(sum(i.get("hours", 0) for c in checks for i in c.get("items", [])
                         if i["kind"] == "unpaid_overtime"), 2)
    rest_days = sum(i.get("days", 0) for c in checks for i in c.get("items", [])
                    if i["kind"] == "unpaid_rest_day")

    sealed = [s for s in shifts if s.get("end")]
    status_counts = Counter(s["status"] for s in sealed)
    backed = sum(1 for s in sealed
                 if s["status"] in ("confirmed", "decided") or s.get("coworker_confirms", 0) > 0)
    strength = round(100 * backed / len(sealed)) if sealed else 0

    timeline = [{"shift_id": s["id"], "date": s["start"][:10], "start": s["start"], "end": s["end"],
                 "hours": s.get("hours"), "status": s["status"],
                 "coworker_confirms": s.get("coworker_confirms", 0),
                 "note": s.get("note_text"), "hash": s.get("hash")} for s in sealed]

    period = f"{months[0]} to {months[-1]}" if months else None
    statement = (
        f"{worker['name']} worked as a {worker.get('trade', 'worker')} at {worker.get('site')} for "
        f"{worker.get('employer')} on a basic salary of ${worker['basic_salary']:,.2f}. "
        f"Between {period}, his own record shows {ot_hours:g} hours of overtime and {rest_days} rest "
        f"days worked that his payslips do not cover, a total of ${total:,.2f}."
    ) if months else ""

    return {
        "worker": {k: worker.get(k) for k in ("id", "name", "language", "basic_salary", "employer", "site")},
        "period": period,
        "months": by_month,
        "total_owed": total,
        "unpaid_ot_hours": ot_hours,
        "unpaid_rest_days": rest_days,
        "evidence_strength": strength,
        "evidence_index": {"shifts_logged": len(sealed), "status_counts": dict(status_counts),
                           "payslips_checked": len(checks),
                           "coworker_confirmations": sum(s.get("coworker_confirms", 0) for s in sealed)},
        "timeline": timeline,
        "statement": statement,
        "disclaimer": "Claim preparation summary. Not an official TADM form.",
        "builder": "placeholder",
    }
