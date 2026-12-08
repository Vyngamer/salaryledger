"""PLACEHOLDER for Fahim (Person E). Replace with the real, tested rules engine.

Interface the back end relies on:
    check_pay(shifts, figures, basic) -> pay check dict (stored as-is in payslips.check_json)

This stand-in follows the handover formulas so the demo path is consistent:
    hourly    = 12 x basic / (52 x 44)
    overtime  = 1.5 x hourly                  ($1,000 -> $7.8671/h)
    day rate  = 12 x basic / (52 x 6)         ($1,000 -> $38.46)
    rest day worked at employer's request = 2 days' pay
Simplifications (Fahim's engine decides the real rules): overtime = net hours
over 8 on a working day; any Sunday shift is a rest day worked.
"""
from datetime import datetime

import config


def rates(basic):
    hourly = 12 * basic / (52 * 44)
    return {"hourly": round(hourly, 4), "ot_hourly": round(1.5 * hourly, 4),
            "day_rate": round(12 * basic / (52 * 6), 2)}


def _net_hours(s):
    if not s.get("end"):
        return 0.0
    mins = (datetime.fromisoformat(s["end"]) - datetime.fromisoformat(s["start"])).total_seconds() / 60
    return (mins - (s.get("break_min") or 0)) / 60


def logged(shifts):
    ot_hours, rest_days, long_days = 0.0, 0, []
    for s in shifts:
        if not s.get("end"):
            continue
        h = _net_hours(s)
        if datetime.fromisoformat(s["start"]).weekday() == 6:
            rest_days += 1
        else:
            ot_hours += max(0.0, h - 8)
        if h > config.MAX_DAY_HOURS:
            long_days.append({"shift_id": s.get("id"), "date": s["start"][:10], "hours": round(h, 2)})
    return round(ot_hours, 2), rest_days, long_days


def check_pay(shifts, figures, basic):
    figures = figures or {}
    r = rates(basic)
    ot_logged, rest_logged, long_days = logged(shifts)

    # A figure the AI could not read (None) is unknown, not zero: what it pays for is left out of
    # the amount owed and flagged, until the worker types it in. No payslip at all (cash) is
    # different: nothing on record was paid, so it counts as zero.
    no_payslip = bool(figures.get("no_payslip"))
    ot_unknown = rest_unknown = False
    if figures.get("ot_hours") is not None:
        ot_paid = float(figures["ot_hours"])
    elif figures.get("ot_pay") is not None:
        ot_paid = round(float(figures["ot_pay"]) / r["ot_hourly"], 2)
    elif no_payslip:
        ot_paid = 0.0
    else:
        ot_paid, ot_unknown = 0.0, True
    if figures.get("rest_day_pay") is not None:
        rest_paid = round(float(figures["rest_day_pay"]) / (2 * r["day_rate"]))
    else:
        rest_paid, rest_unknown = 0, not no_payslip

    ot_unpaid = 0.0 if ot_unknown else max(0.0, round(ot_logged - ot_paid, 2))
    rest_unpaid = 0 if rest_unknown else max(0, rest_logged - rest_paid)
    ot_owed = round(ot_unpaid * r["ot_hourly"], 2)
    rest_owed = round(rest_unpaid * 2 * r["day_rate"], 2)

    items, flags = [], []
    if ot_unpaid > 0:
        items.append({"kind": "unpaid_overtime", "hours": ot_unpaid, "rate": r["ot_hourly"], "amount": ot_owed})
    if rest_unpaid > 0:
        items.append({"kind": "unpaid_rest_day", "days": rest_unpaid, "rate": 2 * r["day_rate"], "amount": rest_owed})
    if ot_unknown and ot_logged > 0:
        flags.append({"kind": "ot_pay_unread", "hours": ot_logged})
    if rest_unknown and rest_logged > 0:
        flags.append({"kind": "rest_day_pay_unread", "days": rest_logged})
    if ot_logged > config.OT_MONTHLY_CAP:
        flags.append({"kind": "ot_over_monthly_cap", "hours": ot_logged, "cap": config.OT_MONTHLY_CAP})
    for d in long_days:
        flags.append({"kind": "day_over_limit", **d, "limit": config.MAX_DAY_HOURS})
    if figures.get("payment_method") == "cash":
        flags.append({"kind": "paid_in_cash"})
    if figures.get("no_payslip"):
        flags.append({"kind": "no_payslip"})

    owed = round(ot_owed + rest_owed, 2)
    return {
        "month": figures.get("month"),
        "status": "underpaid" if owed > 0 else "paid_correctly",
        "owed_total": owed,
        "items": items,
        "flags": flags,
        "logged": {"ot_hours": ot_logged, "rest_days": rest_logged},
        "paid": {"ot_hours": ot_paid, "rest_days": rest_paid},
        "rates": r,
        "engine": "placeholder",
    }
