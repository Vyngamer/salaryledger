---
inclusion: fileMatch
fileMatchPattern: ["rules.py", "case_builder.py", "salary.py", "timesheet.py", "tests/test_rules.py"]
---

# Saksi pay rules (rules.py, engine "rules-v2")

The full rules are in the top docstring of `rules.py`; read it before changing pay maths. Summary:

- No AI in `rules.py`. Every dollar owed comes from `rules.check_pay(shifts, figures, basic, before)`.
  `case_builder.py` never recomputes money.
- Formulas (Employment Act Part 4):
  - hourly = 12 x basic / (52 x 44); OT rate = 1.5 x hourly; daily = 12 x basic / (52 x 6)
  - $1,000 basic -> hourly $5.2448, OT rate $7.8671, daily $38.46
- Hours per shift = end - start - break. Shifts of 6 h or more get a 1-hour unpaid lunch by default unless the voice
  note says otherwise.
- Overtime = hours past 8 a day, or normal hours past 44 in a Monday-to-Sunday week (counted across the month start
  with `db.week_before`). An hour is counted once, never twice. A 6-day week of 8-hour days has 4 h overtime.
- Rest day (Sunday, or a shift marked rest day) at the employer's request: 1 day's pay up to half a normal day,
  2 days' pay above that. Each rest day's pay is rounded on its own.
- Public holidays: gazetted 2026 and 2027 days in `PUBLIC_HOLIDAYS` (Sunday holidays moved to Monday). Work on one
  earns an extra day's basic pay; hours past 8 are overtime. A single "rest day / PH" payslip line pays rest days first.
- Rates use the higher of the contract basic and the payslip basic. Above `PART4_BASIC_LIMIT` ($4,500) only basic is
  compared (flag `above_part4`).
- Null figures (unreadable) are flagged, never treated as 0 inside the engine. Differences under $0.01 are rounding.
  A month with no finished shift returns `no_record`. No payslip (cash): amount paid above basic is set against
  overtime, then rest days.
- Outside the engine, `app.zero_missing_lines` sets a pay line missing from the payslip to $0 (never basic or total).
- Flags include the 72 h monthly OT limit and days over 12 h; owed overtime is still paid in full.
- Not covered: rest days at the worker's own request, a holiday on a non-working day, 5-day-week workers, the
  $13.60/h cap for non-workmen.
- Salary timing (`salary.py`): MOM due dates are 7 days after the month for salary, 14 days for overtime.

When changing a pay rule: add hand-worked tests to `tests/test_rules.py`, bump `ENGINE`, and confirm Rahim's demo
numbers ($360.14 for Nov 2026; $1,720.26 and 92% for Jul to Nov) still hold.
