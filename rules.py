"""Saksi rules engine: works out what a worker is owed. No AI anywhere in here.

    check_pay(shifts, figures, basic) -> pay check dict (stored as-is in payslips.check_json)

Formulas (Employment Act Part 4, checked on mom.gov.sg, Dec 2026):
    hourly  = 12 x basic / (52 x WEEKLY_HOURS)          WEEKLY_HOURS = 44
    OT rate = OT_MULTIPLIER x hourly                     OT_MULTIPLIER = 1.5
    daily   = 12 x basic / (52 x DAYS_PER_WEEK)          DAYS_PER_WEEK = 6
    $1,000 basic -> hourly $5.2448, OT rate $7.8671, daily $38.46

Hours per shift = end - start - break. Overtime = hours past NORMAL_DAY_HOURS (8) on a
working day. A rest day (Sunday, or a shift marked rest_day) worked at the employer's
request pays 1 day's pay for up to half the normal day, 2 days' pay for more than half,
and hours past the normal day are overtime.

Money: every rate is kept at full precision; each item is rounded to cents once (each rest
day's pay is its own payment, so it is rounded day by day), and the total is the sum of the
rounded items, so the total always equals what the items show.

Payslip comparison, per field:
    a figure that is null (unreadable) is unknown, never 0: that comparison is skipped and
        flagged (ot_pay_unread, rest_day_pay_unread, basic_pay_unread) for the worker to type in.
    overtime: unpaid hours (logged - ot_hours on the payslip) at the OT rate, plus any
        shortfall in what was paid for the hours the payslip does list (ot_pay below
        ot_hours x OT rate). With only ot_pay readable: logged hours x OT rate - ot_pay.
    differences under PAY_TOLERANCE ($0.01) are payslip rounding, not underpayment.
    no payslip at all (cash, bank transfer without payslip): only what was paid counts;
        amount_paid above the basic salary is set against overtime, then rest-day pay.

Rates use the higher of the contract basic and the basic printed on the payslip: overtime is paid on
the actual basic rate, so an employer who prints a higher basic owes overtime at that rate.

Part 4 (hours, overtime, rest days) covers workmen with a basic salary up to PART4_BASIC_LIMIT ($4,500).
Above that, no overtime or rest-day pay is worked out (the law does not set it); the check is
"unknown" with the flag above_part4, and only the basic salary is compared.

Not covered yet (tell the caseworker, not the worker): the 44-hour weekly limit for 6-day
workers, rest days worked at the employee's own request (half the pay), public holidays,
and the $13.60/h OT cap for non-workmen earning $2,601-$4,500 (the app is for workmen).
"""
from datetime import datetime

import config

ENGINE = "rules-v1"


def _setting(name, default):
    return float(getattr(config, name, default))


def settings():
    return {
        "normal_day_hours": _setting("NORMAL_DAY_HOURS", 8),
        "days_per_week": _setting("DAYS_PER_WEEK", 6),
        "weekly_hours": _setting("WEEKLY_HOURS", 44),
        "ot_multiplier": _setting("OT_MULTIPLIER", 1.5),
        "ot_monthly_cap": _setting("OT_MONTHLY_CAP", 72),
        "max_day_hours": _setting("MAX_DAY_HOURS", 12),
        "tolerance": _setting("PAY_TOLERANCE", 0.01),
        "part4_limit": _setting("PART4_BASIC_LIMIT", 4500),
    }


def exact_rates(basic, cfg=None):
    """Full-precision rates, used for every sum."""
    cfg = cfg or settings()
    hourly = 12 * basic / (52 * cfg["weekly_hours"])
    return {"hourly": hourly, "ot_hourly": cfg["ot_multiplier"] * hourly,
            "day_rate": 12 * basic / (52 * cfg["days_per_week"])}


def rates(basic):
    """Rates for display ($1,000 -> 5.2448, 7.8671, 38.46)."""
    r = exact_rates(basic)
    return {"hourly": round(r["hourly"], 4), "ot_hourly": round(r["ot_hourly"], 4),
            "day_rate": round(r["day_rate"], 2)}


def cents(x):
    return round(x + 0.0, 2)


def _parse(t):
    return datetime.fromisoformat(t) if isinstance(t, str) else t


def net_hours(s):
    """end - start - break, in hours; 0 for an open shift."""
    if not s.get("end") or not s.get("start"):
        return 0.0
    mins = (_parse(s["end"]) - _parse(s["start"])).total_seconds() / 60
    return max(0.0, (mins - (s.get("break_min") or 0)) / 60)


def is_rest_day(s):
    if s.get("rest_day") is not None:
        return bool(s["rest_day"])
    return _parse(s["start"]).weekday() == 6  # Sunday


def logged(shifts, cfg=None):
    """What the worker's own record shows for the month."""
    cfg = cfg or settings()
    normal = cfg["normal_day_hours"]
    ot_hours, rest_days, long_days = 0.0, [], []
    for s in shifts:
        if not s.get("end") or not s.get("start"):
            continue
        h = net_hours(s)
        ot_hours += max(0.0, h - normal)  # on a rest day too: hours past the normal day are OT
        if is_rest_day(s):
            rest_days.append({"shift_id": s.get("id"), "date": str(s["start"])[:10], "hours": h,
                              "days_pay": 1 if h <= normal / 2 else 2})
        if h > cfg["max_day_hours"]:
            long_days.append({"shift_id": s.get("id"), "date": str(s["start"])[:10], "hours": round(h, 2)})
    return {"ot_hours": ot_hours, "rest_days": rest_days, "long_days": long_days}


def _num(figures, key):
    v = figures.get(key)
    if v is None or isinstance(v, bool):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _whole(x):
    x = round(x, 2)
    return int(x) if x == int(x) else x


def check_pay(shifts, figures, basic):
    figures = figures or {}
    basic = float(basic or 0)
    cfg = settings()
    tol = cfg["tolerance"]
    no_payslip = bool(figures.get("no_payslip"))
    printed_basic = None if no_payslip else _num(figures, "basic")
    rate_basic = max(basic, printed_basic or 0.0)   # overtime is paid on the actual basic rate
    above_part4 = rate_basic > cfg["part4_limit"]
    r = exact_rates(rate_basic, cfg)
    log = logged(shifts, cfg)
    ot_logged = log["ot_hours"]
    rest = log["rest_days"]
    # each rest day worked is its own payment, so it is rounded to cents day by day
    rest_expected = sum(cents(d["days_pay"] * r["day_rate"]) for d in rest)
    if above_part4:  # Part 4 does not cover this salary: no overtime or rest-day pay is set by law
        ot_logged, rest, rest_expected = 0.0, [], 0.0

    items, flags = [], []

    # --- basic salary ---------------------------------------------------------------------
    paid_basic = _num(figures, "basic")
    extra_cash = 0.0  # cash paid above the basic, set against OT and rest-day pay
    if no_payslip:
        amount_paid = _num(figures, "amount_paid")
        if amount_paid is not None:
            paid_basic = min(amount_paid, basic)
            extra_cash = max(0.0, amount_paid - basic)
    elif paid_basic is None and "basic" in figures:
        flags.append({"kind": "basic_pay_unread"})
    if paid_basic is not None and basic - paid_basic >= tol:
        amt = cents(basic - paid_basic)
        items.append({"kind": "basic_underpaid", "type": "basic_underpaid", "amount": amt,
                      "rule": "Basic salary as agreed in the contract",
                      "detail": f"${paid_basic:,.2f} paid against a basic salary of ${basic:,.2f}"})

    # --- overtime -------------------------------------------------------------------------
    ot_hours_paid = _num(figures, "ot_hours")
    ot_pay = _num(figures, "ot_pay")
    ot_unknown = False
    if no_payslip:
        expected = ot_logged * r["ot_hourly"]
        covered = min(extra_cash, expected)
        extra_cash -= covered
        ot_owed = expected - covered
        ot_hours_paid = covered / r["ot_hourly"] if r["ot_hourly"] else 0.0
    elif ot_hours_paid is not None:
        unpaid_hours = max(0.0, ot_logged - ot_hours_paid)
        rate_short = 0.0
        if ot_pay is not None:
            rate_short = ot_hours_paid * r["ot_hourly"] - ot_pay
            rate_short = rate_short if rate_short >= tol else 0.0
        ot_owed = unpaid_hours * r["ot_hourly"] + rate_short
    elif ot_pay is not None:
        ot_owed = ot_logged * r["ot_hourly"] - ot_pay
        ot_owed = ot_owed if ot_owed >= tol else 0.0
        ot_hours_paid = ot_pay / r["ot_hourly"] if r["ot_hourly"] else 0.0
    else:
        ot_owed, ot_unknown = 0.0, True
    if above_part4:
        ot_owed, ot_unknown = 0.0, False

    ot_amount = cents(max(0.0, ot_owed))
    if ot_amount > 0:
        hours = _whole(ot_amount / r["ot_hourly"])
        items.append({"kind": "unpaid_overtime", "type": "ot_underpaid", "hours": hours,
                      "rate": round(r["ot_hourly"], 4), "amount": ot_amount,
                      "rule": f"OT at {cfg['ot_multiplier']:g}x hourly rate",
                      "detail": f"{_whole(ot_logged)} overtime hours logged; the payslip covers "
                                f"{'none' if not ot_hours_paid else _whole(ot_hours_paid)} at "
                                f"${r['ot_hourly']:.4f}/h"})
    if ot_unknown and ot_logged > 0:
        flags.append({"kind": "ot_pay_unread", "hours": _whole(ot_logged)})

    # --- rest days ------------------------------------------------------------------------
    rest_pay = _num(figures, "rest_day_pay")
    rest_unknown = False
    if no_payslip:
        covered = min(extra_cash, rest_expected)
        extra_cash -= covered
        rest_owed = rest_expected - covered
    elif rest_pay is not None:
        rest_owed = rest_expected - rest_pay
        rest_owed = rest_owed if rest_owed >= tol else 0.0
    else:
        rest_owed, rest_unknown = 0.0, True

    rest_amount = cents(max(0.0, rest_owed))
    if rest_amount > 0 and rest:
        share = rest_amount / cents(rest_expected) if rest_expected else 0
        days = _whole(len(rest) * min(1.0, share))
        two = sum(1 for d in rest if d["days_pay"] == 2)
        items.append({"kind": "unpaid_rest_day", "type": "rest_day_unpaid", "days": days,
                      "rate": cents(2 * r["day_rate"]) if two == len(rest) else cents(r["day_rate"]),
                      "amount": rest_amount,
                      "rule": "Rest day worked at employer's request = 2 days' pay (1 day's pay for up to half a normal day)",
                      "detail": f"{len(rest)} rest day{'s' if len(rest) != 1 else ''} worked "
                                f"({', '.join(d['date'] for d in rest)}), daily rate ${r['day_rate']:.2f}"})
    if rest_unknown and rest:
        flags.append({"kind": "rest_day_pay_unread", "days": len(rest)})

    # --- limits ---------------------------------------------------------------------------
    if ot_logged > cfg["ot_monthly_cap"]:
        flags.append({"kind": "ot_over_monthly_cap", "hours": _whole(ot_logged), "cap": _whole(cfg["ot_monthly_cap"])})
    for d in log["long_days"]:
        flags.append({"kind": "day_over_limit", **d, "limit": _whole(cfg["max_day_hours"])})
    if figures.get("payment_method") == "cash":
        flags.append({"kind": "paid_in_cash"})
    if no_payslip:
        flags.append({"kind": "no_payslip"})
    if above_part4:
        flags.append({"kind": "above_part4", "limit": _whole(cfg["part4_limit"])})

    owed = cents(sum(i["amount"] for i in items))
    # What the payslip should show by the worker's record (the app's "Your record" column).
    ot_pay_due = cents(ot_logged * r["ot_hourly"])
    deductions = _num(figures, "deductions") or 0.0
    allowances = _num(figures, "allowances") or 0.0
    record = {"basic_pay": cents(rate_basic), "ot_hours": _whole(ot_logged), "ot_pay": ot_pay_due,
              "rest_day_pay": cents(rest_expected), "allowances": cents(allowances), "deductions": cents(deductions),
              "total": cents(rate_basic + ot_pay_due + rest_expected + allowances - deductions),
              "shifts": sum(1 for x in shifts if x.get("end") and x.get("start")),
              "hourly": round(r["hourly"], 2), "ot_rate": round(r["ot_hourly"], 2)}
    return {
        "month": figures.get("month"),
        "status": "underpaid" if owed > 0 else ("unknown" if (ot_unknown and ot_logged > 0) or (rest_unknown and rest)
                                                 or above_part4
                                                 else "paid_correctly"),
        "owed": owed,
        "owed_total": owed,
        "items": items,
        "flags": flags,
        "logged": {"ot_hours": _whole(ot_logged), "rest_days": len(rest)},
        "paid": {"ot_hours": None if ot_unknown else _whole(ot_hours_paid or 0),
                 "ot_pay": ot_pay, "rest_day_pay": rest_pay},
        "rates": rates(rate_basic),
        "record": record,
        "engine": ENGINE,
    }
