"""How long a worker has left to file a salary claim at TADM. Pure functions, no Flask (routes in app.py).

The rules (checked on mom.gov.sg/employment-practices/managing-employment-disputes and
tal.sg/tadm/eServices/Employees-file-employment-claim on 9 Dec 2026):
  still working for the employer: file within 1 year after the dispute arose (CLAIM_EMPLOYED_MONTHS = 12);
  left the employer: within 6 months of the last day of work (CLAIM_LEFT_MONTHS = 6), and only for salary
  from the last 12 months before filing.
One older TADM guide counts the year from "the first date of owed salary", so Saksi takes the earlier reading
and never tells a worker they have more time than they do: a month's year starts on the day its salary was due
(salary.due_dates: 7 days after the month ends; overtime's 14 days is later, so the 7th is used for the month).
"""
import calendar
from datetime import date, datetime

import config
import salary

SOURCE_CHECKED = "2026-12-09"


def add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def months_between(today, deadline):
    """Whole calendar months from today until the deadline (floor)."""
    n = 0
    while add_months(today, n + 1) <= deadline:
        n += 1
    return n


def _date(v):
    if v is None or isinstance(v, date):
        return v
    return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()


def claim_deadline(owed_months, today, left_on=None):
    """owed_months: months with money owed (YYYY-MM). today, left_on: dates (left_on = the worker's last day).
    -> None when nothing is owed, else {deadline, months_left, days_left, unit, month, rule, passed,
       passed_month, oldest_claimable, warn, left_on}."""
    today, left_on = _date(today), _date(left_on)
    months = sorted(set(m for m in owed_months if m))
    if not months:
        return None
    employed = int(getattr(config, "CLAIM_EMPLOYED_MONTHS", 12))
    left_n = int(getattr(config, "CLAIM_LEFT_MONTHS", 6))
    per_month = {m: add_months(salary.due_dates(m)[0], employed) for m in months}
    claimable = [m for m in months if per_month[m] >= today]
    passed_months = [m for m in months if per_month[m] < today]
    out = {"passed_month": passed_months[-1] if passed_months else None, "left_on": left_on.isoformat() if left_on else None,
           "source_checked": SOURCE_CHECKED}
    if not claimable:
        last = passed_months[-1]
        return {**out, "deadline": per_month[last].isoformat(), "months_left": 0, "days_left": 0, "unit": "days",
                "month": last, "rule": "employed_1y", "passed": True, "oldest_claimable": None, "warn": True}
    oldest = claimable[0]
    deadline, rule = per_month[oldest], "employed_1y"
    if left_on:
        left_deadline = add_months(left_on, left_n)
        if left_deadline < deadline:
            deadline, rule = left_deadline, "left_6m"
    passed = deadline < today
    days = max(0, (deadline - today).days)
    months_left = 0 if passed else months_between(today, deadline)
    return {**out, "deadline": deadline.isoformat(), "months_left": months_left, "days_left": days,
            "unit": "days" if months_left < 2 else "months", "month": oldest, "rule": rule, "passed": passed,
            "oldest_claimable": oldest, "warn": passed or days < int(getattr(config, "CLAIM_WARN_DAYS", 60))}
