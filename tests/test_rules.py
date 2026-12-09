"""Rules engine and case builder tests (Fahim's brief, v2).

Worked example (basic $1,000, 6-day week): hourly $5.2448, OT rate $7.8671, daily $38.46.
72 overtime hours should pay $566.43; a payslip showing $420.00 means $146.43 owed.
"""
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import case_builder  # noqa: E402
import rules  # noqa: E402

BASIC = 1000.0


def shift(day, net_hours, break_min=60, start_hour=8, sid=None, status="confirmed", **extra):
    """A sealed shift on `day` (a date) with `net_hours` of work after the break."""
    start = datetime(day.year, day.month, day.day, start_hour, 0)
    end = start + timedelta(minutes=break_min + round(net_hours * 60))
    return {"id": sid, "start": start.isoformat(), "end": end.isoformat(), "break_min": break_min,
            "status": status, **extra}


def working_days(year, month):
    d = date(year, month, 1)
    while d.month == month:
        if d.weekday() != 6 and d.isoformat() not in rules.PUBLIC_HOLIDAYS:
            yield d
        d += timedelta(days=1)


def normal_hours(d, year=2026, month=11):
    """8 h on a weekday; on Saturday what is left of the 44-hour week after the weekdays worked."""
    if d.weekday() < 5:
        return 8
    worked = [x for x in working_days(year, month) if 0 <= (d - x).days <= 5 and x.weekday() < 5]
    return min(8, 44 - 8 * len(worked))


def month_with_ot(total_ot, year=2026, month=11):
    """A 44-hour week (8 h Mon-Fri, 4 h Sat; public holidays off) plus `total_ot` overtime hours
    spread up to 4 h a day. The first week of Nov 2026 starts on Monday 2 Nov (Sunday 1 Nov is off)."""
    out, left = [], total_ot
    for i, d in enumerate(working_days(year, month)):
        ot = min(4, left)
        left -= ot
        out.append(shift(d, normal_hours(d, year, month) + ot, sid=i + 1))
    assert left == 0
    return out


def payslip(**kw):
    base = {"month": "2026-11", "basic": 1000.0, "ot_hours": 72, "ot_pay": 420.00, "rest_days_worked": 0,
            "rest_day_pay": 0, "deductions": 150, "net": 1270.00, "confidence": 0.9, "missing": []}
    base.update(kw)
    return base


# --- rates ----------------------------------------------------------------------------------

def test_rates_match_brief():
    assert rules.rates(BASIC) == {"hourly": 5.2448, "ot_hourly": 7.8671, "day_rate": 38.46}


def test_round_to_cents_only_at_the_end():
    r = rules.exact_rates(BASIC)
    assert round(72 * r["ot_hourly"], 2) == 566.43
    # rounding the rate first would drift on bigger sums
    assert round(1000 * r["ot_hourly"], 2) == 7867.13 and round(1000 * 7.8671, 2) == 7867.10


# --- the worked example ---------------------------------------------------------------------

def test_worked_example_146_43():
    c = rules.check_pay(month_with_ot(72), payslip(), BASIC)
    assert c["logged"]["ot_hours"] == 72
    assert c["owed"] == c["owed_total"] == 146.43
    assert [(i["type"], i["amount"]) for i in c["items"]] == [("ot_underpaid", 146.43)]
    assert c["items"][0]["rule"] == "OT at 1.5x hourly rate"
    assert not [f for f in c["flags"] if f["kind"] == "ot_over_monthly_cap"]   # 72 is the cap, not over it


def test_paid_in_full_owes_nothing():
    c = rules.check_pay(month_with_ot(72), payslip(ot_pay=566.43), BASIC)
    assert c["owed"] == 0 and c["items"] == [] and c["status"] == "paid_correctly"


def test_payslip_rounding_is_not_underpayment():
    # 40 h x $7.86713... = $314.6853; a payslip showing $314.68 is rounding, not a claim
    c = rules.check_pay(month_with_ot(40), payslip(ot_hours=40, ot_pay=314.68), BASIC)
    assert c["owed"] == 0


def test_unpaid_hours_and_short_rate_add_up():
    # 76 h logged, payslip lists 40 h paid $314.68 -> 36 h unpaid
    c = rules.check_pay(month_with_ot(76), payslip(ot_hours=40, ot_pay=314.68), BASIC)
    assert c["owed"] == 283.22 and c["items"][0]["hours"] == 36
    # payslip lists 76 h but pays only $314.68 -> the rate is short by the same amount
    c = rules.check_pay(month_with_ot(76), payslip(ot_hours=76, ot_pay=314.68), BASIC)
    assert c["owed"] == 283.22


# --- rest days ------------------------------------------------------------------------------

def test_rest_day_more_than_half_day_is_two_days_pay():
    sunday = date(2026, 11, 15)
    c = rules.check_pay([shift(sunday, 8)], payslip(ot_hours=0, ot_pay=0, rest_day_pay=0), BASIC)
    assert c["owed"] == 76.92
    item = c["items"][0]
    assert item["type"] == "rest_day_unpaid" and item["days"] == 1 and item["amount"] == 76.92


def test_rest_day_up_to_half_day_is_one_days_pay():
    sunday = date(2026, 11, 15)
    c = rules.check_pay([shift(sunday, 4)], payslip(ot_hours=0, ot_pay=0, rest_day_pay=0), BASIC)
    assert c["owed"] == 38.46


def test_rest_day_hours_past_normal_day_are_overtime():
    sunday = date(2026, 11, 15)
    c = rules.check_pay([shift(sunday, 10)], payslip(ot_hours=0, ot_pay=0, rest_day_pay=0), BASIC)
    by_type = {i["type"]: i["amount"] for i in c["items"]}
    assert by_type == {"rest_day_unpaid": 76.92, "ot_underpaid": 15.73}   # 2 h x $7.8671
    assert c["owed"] == round(76.92 + 15.73, 2)


def test_rest_day_paid_in_full_owes_nothing():
    sunday = date(2026, 11, 15)
    c = rules.check_pay([shift(sunday, 8)], payslip(ot_hours=0, ot_pay=0, rest_day_pay=76.92), BASIC)
    assert c["owed"] == 0


def test_marked_rest_day_counts_even_on_a_weekday():
    monday = date(2026, 11, 16)
    c = rules.check_pay([shift(monday, 8, rest_day=True)], payslip(ot_hours=0, ot_pay=0, rest_day_pay=0), BASIC)
    assert c["owed"] == 76.92


# --- limits ---------------------------------------------------------------------------------

def test_day_over_12_hours_and_monthly_cap_flagged():
    shifts = month_with_ot(76) + [shift(date(2026, 11, 30), 13, sid=99, start_hour=6)]
    c = rules.check_pay(shifts, payslip(ot_hours=40, ot_pay=314.68), BASIC)
    kinds = [f["kind"] for f in c["flags"]]
    assert "ot_over_monthly_cap" in kinds
    over = [f for f in c["flags"] if f["kind"] == "day_over_limit"]
    assert over == [{"kind": "day_over_limit", "shift_id": 99, "date": "2026-11-30", "hours": 13.0, "limit": 12}]


def test_open_shift_is_ignored():
    open_shift = {"id": 1, "start": "2026-11-16T08:00:00", "end": None, "break_min": 60, "status": "pending"}
    c = rules.check_pay([open_shift], payslip(ot_hours=0, ot_pay=0), BASIC)
    assert c["logged"] == {"ot_hours": 0, "rest_days": 0, "public_holidays": 0, "weekly_ot_hours": 0} and c["owed"] == 0


# --- null fields: unknown, never zero -------------------------------------------------------

def test_null_ot_fields_are_skipped_and_flagged():
    c = rules.check_pay(month_with_ot(72), payslip(ot_hours=None, ot_pay=None, missing=["ot_hours", "ot_pay"]), BASIC)
    assert c["owed"] == 0 and c["items"] == [] and c["status"] == "unknown"
    assert {"kind": "ot_pay_unread", "hours": 72} in c["flags"]


def test_ot_pay_alone_is_enough():
    c = rules.check_pay(month_with_ot(72), payslip(ot_hours=None, missing=["ot_hours"]), BASIC)
    assert c["owed"] == 146.43


def test_null_rest_day_pay_is_skipped_and_flagged():
    sunday = date(2026, 11, 15)
    c = rules.check_pay([shift(sunday, 8)], payslip(ot_hours=0, ot_pay=0, rest_day_pay=None), BASIC)
    assert c["owed"] == 0 and {"kind": "rest_day_pay_unread", "days": 1} in c["flags"]


def test_null_basic_is_flagged_not_counted():
    c = rules.check_pay([shift(date(2026, 11, 2), 8)], payslip(basic=None, ot_hours=0, ot_pay=0), BASIC)
    assert c["owed"] == 0 and {"kind": "basic_pay_unread"} in c["flags"]


def test_basic_paid_short():
    c = rules.check_pay([shift(date(2026, 11, 2), 8)], payslip(basic=900.0, ot_hours=0, ot_pay=0), BASIC)
    assert [(i["type"], i["amount"]) for i in c["items"]] == [("basic_underpaid", 100.0)]


# --- no payslip (cash) ----------------------------------------------------------------------

def test_cash_without_payslip_counts_logged_work_as_unpaid():
    figures = {"month": "2026-11", "no_payslip": True, "payment_method": "cash", "amount_paid": 1000.0}
    c = rules.check_pay(month_with_ot(72), figures, BASIC)
    assert c["owed"] == 566.43
    assert {"kind": "paid_in_cash"} in c["flags"] and {"kind": "no_payslip"} in c["flags"]


def test_cash_above_basic_is_set_against_overtime():
    figures = {"month": "2026-11", "no_payslip": True, "payment_method": "cash", "amount_paid": 1420.0}
    assert rules.check_pay(month_with_ot(72), figures, BASIC)["owed"] == 146.43


def test_cash_below_basic_is_basic_underpaid():
    figures = {"month": "2026-11", "no_payslip": True, "payment_method": "cash", "amount_paid": 800.0}
    c = rules.check_pay([shift(date(2026, 11, 2), 8)], figures, BASIC)
    assert [(i["type"], i["amount"]) for i in c["items"]] == [("basic_underpaid", 200.0)]


def test_month_with_no_shifts_claims_nothing():
    # A January 2023 payslip with $552 basic, but the worker has no shifts in Saksi that month.
    c = rules.check_pay([], payslip(basic=552.0, ot_hours=10, ot_pay=50.0), BASIC)
    assert c["status"] == "no_record" and c["owed"] == 0 and c["items"] == []
    assert {"kind": "no_shifts_recorded"} in c["flags"]


# --- case builder ---------------------------------------------------------------------------

WORKER = {"id": 3, "name": "Rahim Uddin", "language": "bn", "trade": "rebar worker", "basic_salary": 1000.0,
          "employer": "Example Builders Pte Ltd", "site": "Tampines site"}


def test_case_carries_every_amount_and_count():
    shifts = month_with_ot(72)
    shifts[0]["status"], shifts[1]["status"] = "no_reply", "disputed"
    checks = [rules.check_pay(shifts, payslip(), BASIC)]
    case = case_builder.build(WORKER, shifts, checks)
    assert case["total_owed"] == case["owed"] == 146.43
    assert case["months"][0]["owed"] == 146.43 and case["months"][0]["items"][0]["amount"] == 146.43
    assert case["totals_by_type"] == {"ot_underpaid": 146.43}
    assert case["evidence_index"]["status_counts"] == {"confirmed": len(shifts) - 2, "no_reply": 1, "disputed": 1}
    assert case["disclaimer"] == "Claim preparation summary. Not an official TADM form."
    assert "$146.43" in case["statement"] and "Rahim Uddin" in case["statement"]


def test_case_statement_only_quotes_amounts_in_the_case():
    import re
    sunday = date(2026, 11, 15)
    shifts = month_with_ot(76) + [shift(sunday, 8, sid=50)]
    checks = [rules.check_pay(shifts, payslip(ot_hours=40, ot_pay=314.68), BASIC)]
    case = case_builder.build(WORKER, shifts, checks)
    allowed = {case["total_owed"], WORKER["basic_salary"], *case["totals_by_type"].values()}
    quoted = {float(x.replace(",", "")) for x in re.findall(r"\$([\d,]+\.\d\d)", case["statement"])}
    assert quoted and quoted <= allowed


def test_case_lists_figures_the_worker_must_type_in():
    sunday = date(2026, 11, 15)
    checks = [rules.check_pay([shift(sunday, 8)], payslip(ot_hours=0, ot_pay=0, rest_day_pay=None), BASIC)]
    case = case_builder.build(WORKER, [shift(sunday, 8)], checks)
    assert case["needs_figures"] == [{"month": "2026-11", "kind": "rest_day_pay_unread", "days": 1}]
    assert "rest_day_pay_unread" in case["flags"]


# --- the 44-hour week (rules-v2) --------------------------------------------------------------

def week(monday, hours, sid0=1):
    """Shifts from `monday` on, one a day, with the given net hours (Monday first)."""
    return [shift(monday + timedelta(days=i), h, sid=sid0 + i) for i, h in enumerate(hours)]


NOV16 = date(2026, 11, 16)   # a Monday with no public holiday in its week


def test_six_eight_hour_days_are_48_normal_hours_so_4_are_overtime():
    log = rules.logged(week(NOV16, [8] * 6))
    assert log["ot_hours"] == 4 and log["weekly_ot_hours"] == 4
    assert log["ot_by_shift"] == {1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 4}   # the hours past the 44th, on Saturday


def test_a_44_hour_week_has_no_overtime():
    assert rules.logged(week(NOV16, [8, 8, 8, 8, 8, 4]))["ot_hours"] == 0


def test_daily_and_weekly_overtime_never_count_an_hour_twice():
    # 10 h a day: 2 h past 8 each day (12), and 6 x 8 = 48 normal hours, 4 past the 44th: 16 in all
    log = rules.logged(week(NOV16, [10] * 6))
    assert log["ot_hours"] == 16 and log["weekly_ot_hours"] == 4
    # every hour of the week is either normal or overtime, never both
    assert 44 + log["ot_hours"] == 60


def test_rest_day_hours_are_not_added_to_the_week():
    shifts = week(NOV16, [8, 8, 8, 8, 8, 4, 8])   # Sunday 22 Nov worked too
    c = rules.check_pay(shifts, payslip(ot_hours=0, ot_pay=0, rest_day_pay=0), BASIC)
    assert c["logged"]["ot_hours"] == 0 and c["logged"]["rest_days"] == 1
    assert [(i["type"], i["amount"]) for i in c["items"]] == [("rest_day_unpaid", 76.92)]


def test_the_week_counts_across_the_month_boundary():
    nov30 = shift(date(2026, 11, 30), 8, sid=1)                 # Monday, paid in November
    dec = week(date(2026, 12, 1), [8, 8, 8, 8, 8], sid0=2)      # Tuesday to Saturday
    assert rules.logged(dec)["ot_hours"] == 0                   # December alone sees only 40 h
    log = rules.logged(dec, before=[nov30])
    assert log["ot_hours"] == 4 and log["ot_by_shift"][6] == 4  # the 4 h past the 44th are December's
    assert rules.logged([nov30], before=[])["ot_hours"] == 0    # and never counted in November


def test_weekly_overtime_is_named_in_the_item():
    c = rules.check_pay(week(NOV16, [8] * 6), payslip(ot_hours=0, ot_pay=0, rest_day_pay=0), BASIC)
    assert c["owed"] == round(4 * rules.exact_rates(BASIC)["ot_hourly"], 2) == 31.47
    assert "4 of them past the 44-hour week" in c["items"][0]["detail"]
    assert c["engine"] == "rules-v2"


# --- public holidays (rules-v2) ---------------------------------------------------------------

DEEPAVALI = date(2026, 11, 9)   # Deepavali fell on Sunday 8 Nov 2026, so Monday 9 Nov is the holiday


def test_public_holiday_list_moves_sunday_holidays_to_monday():
    assert rules.PUBLIC_HOLIDAYS["2026-11-09"].startswith("Deepavali")
    assert "2026-11-08" not in rules.PUBLIC_HOLIDAYS and "2026-08-09" not in rules.PUBLIC_HOLIDAYS
    assert rules.PUBLIC_HOLIDAYS["2026-08-10"].startswith("National Day")
    assert rules.PUBLIC_HOLIDAYS["2027-02-08"].startswith("Chinese New Year")
    assert sum(1 for d in rules.PUBLIC_HOLIDAYS if d.startswith("2026")) == 11


def test_work_on_a_public_holiday_earns_an_extra_days_pay():
    c = rules.check_pay([shift(DEEPAVALI, 8, sid=1)], payslip(ot_hours=0, ot_pay=0, rest_day_pay=0), BASIC)
    assert [(i["type"], i["amount"], i["days"]) for i in c["items"]] == [("ph_unpaid", 38.46, 1)]
    assert "Deepavali" in c["items"][0]["detail"] and c["record"]["ph_pay"] == 38.46
    assert c["logged"]["public_holidays"] == 1 and c["status"] == "underpaid"


def test_hours_past_the_normal_day_on_a_holiday_are_overtime_and_the_holiday_is_not_in_the_week():
    shifts = week(DEEPAVALI, [10, 8, 8, 8, 8, 8])   # holiday Monday + Tue-Sat 8 h = 40 normal hours
    log = rules.logged(shifts)
    assert log["ot_hours"] == 2 and log["weekly_ot_hours"] == 0 and len(log["public_holidays"]) == 1


def test_one_rest_day_and_holiday_line_pays_rest_days_first():
    shifts = [shift(DEEPAVALI, 8, sid=1), shift(date(2026, 11, 15), 8, sid=2)]   # holiday + Sunday
    paid_both = rules.check_pay(shifts, payslip(ot_hours=0, ot_pay=0, rest_day_pay=115.38), BASIC)
    assert paid_both["owed"] == 0 and paid_both["status"] == "paid_correctly"
    rest_only = rules.check_pay(shifts, payslip(ot_hours=0, ot_pay=0, rest_day_pay=76.92), BASIC)
    assert [(i["type"], i["amount"]) for i in rest_only["items"]] == [("ph_unpaid", 38.46)]


def test_a_separate_holiday_line_is_used_when_the_payslip_has_one():
    shifts = [shift(DEEPAVALI, 8, sid=1)]
    c = rules.check_pay(shifts, payslip(ot_hours=0, ot_pay=0, rest_day_pay=0, ph_pay=38.46), BASIC)
    assert c["owed"] == 0 and c["paid"]["ph_pay"] == 38.46


def test_unread_holiday_pay_is_unknown_never_zero():
    c = rules.check_pay([shift(DEEPAVALI, 8, sid=1)], payslip(ot_hours=0, ot_pay=0, rest_day_pay=None), BASIC)
    assert c["owed"] == 0 and c["status"] == "unknown"
    assert {"kind": "ph_pay_unread", "days": 1} in c["flags"]


def test_cash_pay_covers_holiday_pay_last():
    figures = {"month": "2026-11", "no_payslip": True, "payment_method": "cash", "amount_paid": 1000.0}
    c = rules.check_pay([shift(DEEPAVALI, 8, sid=1)], figures, BASIC)
    assert [(i["type"], i["amount"]) for i in c["items"]] == [("ph_unpaid", 38.46)]


def test_holiday_pay_not_worked_out_above_part4():
    c = rules.check_pay([shift(DEEPAVALI, 8, sid=1)], payslip(basic=5000, ot_hours=0, ot_pay=0, rest_day_pay=0), 5000)
    assert c["items"] == [] and c["record"]["ph_pay"] == 0 and c["status"] == "unknown"


def test_case_statement_names_public_holidays():
    shifts = [shift(DEEPAVALI, 8, sid=1)]
    case = case_builder.build(WORKER, shifts, [rules.check_pay(shifts, payslip(ot_hours=0, ot_pay=0, rest_day_pay=0), BASIC)])
    assert case["unpaid_public_holidays"] == 1 and case["totals_by_type"] == {"ph_unpaid": 38.46}
    assert "1 public holiday worked ($38.46)" in case["statement"]
