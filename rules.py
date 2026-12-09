"""Saksi rules engine: works out what a worker is owed. No AI anywhere in here.

    check_pay(shifts, figures, basic, before=()) -> pay check dict (stored as-is in payslips.check_json)
    before: the worker's shifts earlier in the week the month starts in (db.week_before), so the
    44-hour week is counted across the month boundary.

Formulas (Employment Act Part 4, checked on mom.gov.sg, Dec 2026):
    hourly  = 12 x basic / (52 x WEEKLY_HOURS)          WEEKLY_HOURS = 44
    OT rate = OT_MULTIPLIER x hourly                     OT_MULTIPLIER = 1.5
    daily   = 12 x basic / (52 x DAYS_PER_WEEK)          DAYS_PER_WEEK = 6
    $1,000 basic -> hourly $5.2448, OT rate $7.8671, daily $38.46

Hours per shift = end - start - break. Overtime is every hour past the normal hours of work,
which are at most NORMAL_DAY_HOURS (8) a day AND WEEKLY_HOURS (44) a week:
    daily:  hours past 8 on any day (working day, rest day or public holiday);
    weekly: on working days, the normal hours (up to 8 a day) are added up through each Monday-to-Sunday
            week in time order, and normal hours past the 44th are overtime too. An hour is either a
            day's hour past 8 or a normal hour past the 44th, never both, so nothing is counted twice.
            Rest-day and public-holiday hours are paid on their own (below), so they are not added in.
    A 6-day week of 8-hour days is 48 normal hours: the last 4 are overtime (MOM: 8 h a day or 44 h a week).
A rest day (Sunday, or a shift marked rest_day) worked at the employer's request pays 1 day's pay for
up to half the normal day, 2 days' pay for more than half.
A public holiday (PUBLIC_HOLIDAYS: the gazetted days, with a holiday that falls on a Sunday moved to
the Monday, as MOM lists them) worked on a working day pays an extra day's salary at the basic rate
(daily rate below), on top of the month's salary. Payslips often print one "rest day / PH pay" line,
so the rest-day pay line is counted against rest days first and what is left against public holidays,
unless the payslip has its own ph_pay figure.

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

Above Part 4 the employer may give time off in lieu of public-holiday pay, so it is not counted either.

Not covered yet (tell the caseworker, not the worker): rest days worked at the employee's own request
(half the pay), a public holiday that falls on a worker's non-working day (an extra day's pay or a day
off, which the record cannot show), workers on a 5-day week (normal day 9 h), and the $13.60/h OT cap
for non-workmen earning $2,601-$4,500 (the app is for workmen).

Overtime grace (rules-v3, OT_GRACE_MIN, default 15 minutes; 0 = off). A company anti-abuse POLICY, not the law:
a day's overtime (hours past 8) counts only when the check-out is more than OT_GRACE_MIN minutes after the
designated end (the schedule end sealed on the shift, else check-in + 8 h + break). Past it, the whole day's
overtime counts from the end time (40 minutes late = 40 minutes). Weekly (44-hour) overtime is not touched.
The Employment Act requires ALL overtime to be paid at 1.5x, so the minutes left out are never hidden: they
are returned in logged()["grace"], flagged as ot_within_grace with their dollar value (not added to owed),
and shown to the worker and in the evidence pack, so a caseworker can claim them.
"""
from datetime import datetime, timedelta

import config

ENGINE = "rules-v3"   # v2: 44-hour week and public holidays; v3: overtime grace (OT_GRACE_MIN)

# Gazetted public holidays (MOM press releases of 16 Jun 2025 and 18 Jun 2026). A holiday that falls on a
# Sunday is listed on the Monday after it, the day the law makes the holiday. Hari Raya Puasa and
# Hari Raya Haji 2026 were "subject to confirmation" when gazetted. Add each new year when MOM gazettes it.
PUBLIC_HOLIDAYS = {
    "2026-01-01": "New Year's Day", "2026-02-17": "Chinese New Year", "2026-02-18": "Chinese New Year",
    "2026-03-21": "Hari Raya Puasa", "2026-04-03": "Good Friday", "2026-05-01": "Labour Day",
    "2026-05-27": "Hari Raya Haji", "2026-06-01": "Vesak Day (Monday after)",
    "2026-08-10": "National Day (Monday after)", "2026-11-09": "Deepavali (Monday after)",
    "2026-12-25": "Christmas Day",
    "2027-01-01": "New Year's Day", "2027-02-06": "Chinese New Year",
    "2027-02-08": "Chinese New Year (Monday after)", "2027-03-10": "Hari Raya Puasa",
    "2027-03-26": "Good Friday", "2027-05-01": "Labour Day", "2027-05-17": "Hari Raya Haji",
    "2027-05-20": "Vesak Day", "2027-08-09": "National Day", "2027-10-28": "Deepavali",
    "2027-12-25": "Christmas Day",
}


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
        "ot_grace_min": _setting("OT_GRACE_MIN", 15),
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


def public_holiday(s):
    """The holiday's name if the shift starts on a public holiday, else None."""
    return getattr(config, "PUBLIC_HOLIDAYS", PUBLIC_HOLIDAYS).get(str(s["start"])[:10])


def designated_end(s, cfg=None):
    """When the shift was meant to end: the schedule end sealed on the shift at check-in (sched_end, HH:MM on
    the start's date, the next day if it is before the start), else check-in + the normal day + the break."""
    cfg = cfg or settings()
    start = _parse(s["start"])
    sched = s.get("sched_end")
    if isinstance(sched, str) and len(sched) == 5:
        try:
            end = datetime.fromisoformat(f"{start.date().isoformat()}T{sched}")
        except ValueError:
            end = None
        if end is not None:
            return end + timedelta(days=1) if end <= start else end
    return start + timedelta(hours=cfg["normal_day_hours"], minutes=s.get("break_min") or 0)


def logged(shifts, cfg=None, before=()):
    """What the worker's own record shows for the month. before: shifts earlier in the month's first
    week (they count toward its 44 hours; their own overtime belongs to the month before)."""
    cfg = cfg or settings()
    normal, weekly = cfg["normal_day_hours"], cfg["weekly_hours"]
    ot_hours, weekly_ot, rest_days, holidays, long_days, by_shift = 0.0, 0.0, [], [], [], {}
    grace, grace_min = [], cfg.get("ot_grace_min", 0) or 0
    week_normal = {}  # (ISO year, week) -> normal working-day hours so far
    tagged = [(s, False) for s in before or ()] + [(s, True) for s in shifts]
    tagged = [t for t in tagged if t[0].get("end") and t[0].get("start")]
    for s, mine in sorted(tagged, key=lambda t: _parse(t[0]["start"])):
        h = net_hours(s)
        day_ot = max(0.0, h - normal)  # on a rest day or holiday too: hours past the normal day are OT
        week_ot = 0.0
        rest = is_rest_day(s)
        holiday = None if rest else public_holiday(s)
        if not rest and not holiday:
            wk = _parse(s["start"]).isocalendar()[:2]
            done = week_normal.get(wk, 0.0)
            week_normal[wk] = done + min(h, normal)
            week_ot = max(0.0, week_normal[wk] - weekly) - max(0.0, done - weekly)
        if not mine:
            continue
        # Overtime grace (company policy, not the law): a check-out no more than ot_grace_min minutes after
        # the designated end does not count that day's overtime. It is kept in `grace` and shown, never hidden.
        if day_ot > 0 and grace_min > 0:
            late_out_min = (_parse(s["end"]) - designated_end(s, cfg)).total_seconds() / 60
            if late_out_min <= grace_min + 1e-9:
                grace.append({"shift_id": s.get("id"), "date": str(s["start"])[:10], "minutes": round(day_ot * 60)})
                day_ot = 0.0
        ot_hours += day_ot + week_ot
        weekly_ot += week_ot
        by_shift[s.get("id")] = round(day_ot + week_ot, 2)
        date = str(s["start"])[:10]
        if rest:
            rest_days.append({"shift_id": s.get("id"), "date": date, "hours": h,
                              "days_pay": 1 if h <= normal / 2 else 2})
        elif holiday:
            holidays.append({"shift_id": s.get("id"), "date": date, "hours": h, "name": holiday})
        if h > cfg["max_day_hours"]:
            long_days.append({"shift_id": s.get("id"), "date": date, "hours": round(h, 2)})
    return {"ot_hours": ot_hours, "weekly_ot_hours": weekly_ot, "rest_days": rest_days,
            "public_holidays": holidays, "long_days": long_days, "ot_by_shift": by_shift,
            "grace": grace, "grace_minutes": sum(g["minutes"] for g in grace)}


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


def check_pay(shifts, figures, basic, before=()):
    figures = figures or {}
    basic = float(basic or 0)
    cfg = settings()
    tol = cfg["tolerance"]
    no_payslip = bool(figures.get("no_payslip"))
    printed_basic = None if no_payslip else _num(figures, "basic")
    rate_basic = max(basic, printed_basic or 0.0)   # overtime is paid on the actual basic rate
    above_part4 = rate_basic > cfg["part4_limit"]
    r = exact_rates(rate_basic, cfg)
    log = logged(shifts, cfg, before)
    ot_logged = log["ot_hours"]
    rest = log["rest_days"]
    hols = log["public_holidays"]
    # each rest day or holiday worked is its own payment, so it is rounded to cents day by day
    rest_expected = sum(cents(d["days_pay"] * r["day_rate"]) for d in rest)
    ph_expected = len(hols) * cents(r["day_rate"])
    if above_part4:  # Part 4 does not cover this salary: no overtime or rest-day pay is set by law
        ot_logged, rest, rest_expected, hols, ph_expected = 0.0, [], 0.0, [], 0.0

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
    week_note = (f" ({_whole(log['weekly_ot_hours'])} of them past the {_whole(cfg['weekly_hours'])}-hour week)"
                 if log["weekly_ot_hours"] and not above_part4 else "")
    if ot_amount > 0:
        hours = _whole(ot_amount / r["ot_hourly"])
        items.append({"kind": "unpaid_overtime", "type": "ot_underpaid", "hours": hours,
                      "rate": round(r["ot_hourly"], 4), "amount": ot_amount,
                      "rule": f"OT at {cfg['ot_multiplier']:g}x hourly rate",
                      "detail": f"{_whole(ot_logged)} overtime hours logged"
                                f"{week_note}; the payslip covers "
                                f"{'none' if not ot_hours_paid else _whole(ot_hours_paid)} at "
                                f"${r['ot_hourly']:.4f}/h"})
    if ot_unknown and ot_logged > 0:
        flags.append({"kind": "ot_pay_unread", "hours": _whole(ot_logged)})

    # --- rest days ------------------------------------------------------------------------
    rest_pay = _num(figures, "rest_day_pay")
    ph_pay = _num(figures, "ph_pay")
    rest_unknown = ph_unknown = False
    if no_payslip:
        covered = min(extra_cash, rest_expected)
        extra_cash -= covered
        rest_owed = rest_expected - covered
        covered = min(extra_cash, ph_expected)
        extra_cash -= covered
        ph_owed = ph_expected - covered
    else:
        if rest_pay is not None:
            rest_owed = rest_expected - rest_pay
            rest_owed = rest_owed if rest_owed >= tol else 0.0
        else:
            rest_owed, rest_unknown = 0.0, True
        # A payslip's own public-holiday line, else what the "rest day / PH" line pays above the rest days
        ph_paid = ph_pay if ph_pay is not None else (
            max(0.0, rest_pay - rest_expected) if rest_pay is not None else None)
        if ph_paid is not None:
            ph_owed = ph_expected - ph_paid
            ph_owed = ph_owed if ph_owed >= tol else 0.0
        else:
            ph_owed, ph_unknown = 0.0, True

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

    # --- public holidays ------------------------------------------------------------------
    ph_amount = cents(max(0.0, ph_owed))
    if ph_amount > 0 and hols:
        share = ph_amount / cents(ph_expected) if ph_expected else 0
        items.append({"kind": "unpaid_public_holiday", "type": "ph_unpaid",
                      "days": _whole(len(hols) * min(1.0, share)), "rate": cents(r["day_rate"]),
                      "amount": ph_amount,
                      "rule": "Public holiday worked = an extra day's pay at the basic rate, on top of the month's salary",
                      "detail": f"{len(hols)} public holiday{'s' if len(hols) != 1 else ''} worked ("
                                + ", ".join(f"{d['name']} {d['date']}" for d in hols)
                                + f"), daily rate ${r['day_rate']:.2f}"})
    if ph_unknown and hols:
        flags.append({"kind": "ph_pay_unread", "days": len(hols)})

    # --- limits ---------------------------------------------------------------------------
    if ot_logged > cfg["ot_monthly_cap"]:
        flags.append({"kind": "ot_over_monthly_cap", "hours": _whole(ot_logged), "cap": _whole(cfg["ot_monthly_cap"])})
    for d in log["long_days"]:
        flags.append({"kind": "day_over_limit", **d, "limit": _whole(cfg["max_day_hours"])})
    if log["grace"] and not above_part4:
        # Shown, never added to owed: the law says all overtime must be paid, so a caseworker may still claim it.
        m = log["grace_minutes"]
        flags.append({"kind": "ot_within_grace", "days": len(log["grace"]), "minutes": m,
                      "amount": cents(m / 60 * r["ot_hourly"]), "grace": _whole(cfg["ot_grace_min"])})
    if figures.get("payment_method") == "cash":
        flags.append({"kind": "paid_in_cash"})
    if no_payslip:
        flags.append({"kind": "no_payslip"})
    if above_part4:
        flags.append({"kind": "above_part4", "limit": _whole(cfg["part4_limit"])})

    # No finished shift in Saksi for this month (a month before the worker started using the app, or
    # someone else's payslip): there is no record to compare with, so nothing is claimed and the
    # contract basic is not held against the payslip.
    no_record = not any(x.get("end") and x.get("start") for x in shifts)
    if no_record:
        items = []
        flags.insert(0, {"kind": "no_shifts_recorded"})

    owed = cents(sum(i["amount"] for i in items))
    # What the payslip should show by the worker's record (the app's "Your record" column).
    ot_pay_due = cents(ot_logged * r["ot_hourly"])
    deductions = _num(figures, "deductions") or 0.0
    allowances = _num(figures, "allowances") or 0.0
    record = {"basic_pay": cents(rate_basic), "ot_hours": _whole(ot_logged), "ot_pay": ot_pay_due,
              "rest_day_pay": cents(rest_expected), "ph_pay": cents(ph_expected),
              "allowances": cents(allowances), "deductions": cents(deductions),
              "total": cents(rate_basic + ot_pay_due + rest_expected + ph_expected + allowances - deductions),
              "shifts": sum(1 for x in shifts if x.get("end") and x.get("start")),
              "hourly": round(r["hourly"], 2), "ot_rate": round(r["ot_hourly"], 2)}
    return {
        "month": figures.get("month"),
        "status": "no_record" if no_record else "underpaid" if owed > 0 else ("unknown" if (ot_unknown and ot_logged > 0) or (rest_unknown and rest)
                                                 or (ph_unknown and hols) or above_part4
                                                 else "paid_correctly"),
        "owed": owed,
        "owed_total": owed,
        "items": items,
        "flags": flags,
        "logged": {"ot_hours": _whole(ot_logged), "rest_days": len(rest), "public_holidays": len(hols),
                   "weekly_ot_hours": 0 if above_part4 else _whole(log["weekly_ot_hours"]),
                   "grace_minutes": 0 if above_part4 else log["grace_minutes"]},
        "paid": {"ot_hours": None if ot_unknown else _whole(ot_hours_paid or 0),
                 "ot_pay": ot_pay, "rest_day_pay": rest_pay, "ph_pay": ph_pay},
        "rates": rates(rate_basic),
        "record": record,
        "engine": ENGINE,
    }
