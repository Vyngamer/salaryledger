"""Saksi case builder: puts the worker, their shifts (with status) and pay checks into one case.

    build(worker, shifts, checks) -> case dict (stored as JSON in cases.summary)

Every dollar figure here comes from rules.check_pay(); nothing is recomputed. The case
carries every amount a summary may mention (total_owed, each month's owed, each item's
amount, totals by type) and the shift counts by status, because ai.summarise_case() may
only repeat numbers that are in the case. app.create_case() asks the AI for the statement
(app.summary_input() turns this case into the shape the model was trained on); the
statement below is the plain fallback.

Keep the keys stable: the trained summary model learned this shape.
"""
from collections import Counter

DISCLAIMER = "Claim preparation summary. Not an official TADM form."
# Shown next to every amount: the figures are an estimate from the worker's own record, not a ruling.
ESTIMATE_NOTE = ("Estimate from the worker's own sealed record and payslips, worked out with the Employment Act "
                 "rules published by MOM. Not legal advice: a caseworker, MOM or TADM decides the claim.")
BUILDER = "case-v1"

OT_KINDS = ("unpaid_overtime", "ot_underpaid")
REST_KINDS = ("unpaid_rest_day", "rest_day_unpaid")
PH_KINDS = ("unpaid_public_holiday", "ph_unpaid")
TYPE_OF = {"unpaid_overtime": "ot_underpaid", "unpaid_rest_day": "rest_day_unpaid",
           "unpaid_public_holiday": "ph_unpaid"}
BACKED = ("confirmed", "decided")


def _type(item):
    return item.get("type") or TYPE_OF.get(item.get("kind"), item.get("kind"))


def _flag_name(f):
    return f if isinstance(f, str) else (f or {}).get("kind")


def _money(x):
    return f"${x:,.2f}"


def _month_name(m):
    y, mo = m.split("-")
    return "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[int(mo) - 1] + " " + y


PART4_WORKMAN, PART4_NON_WORKMAN = 4500, 2600


def _coverage(worker):
    basic = worker.get("basic_salary") or 0
    covered = basic <= PART4_WORKMAN
    note = (f"Treated as a workman ({worker.get('trade') or 'manual work'}) on a basic salary of {_money(basic)}: "
            + (f"covered by Part 4 (hours, overtime, rest days) up to {_money(PART4_WORKMAN)}."
               if covered else f"above the Part 4 limit of {_money(PART4_WORKMAN)}, so no overtime or rest-day claim is worked out.")
            + f" A worker who is not a workman is covered only up to {_money(PART4_NON_WORKMAN)} (overtime rate capped at $13.60/h);"
              " managers, executives and domestic workers are outside these rules. The caseworker should confirm.")
    return {"part4": covered, "workman_limit": PART4_WORKMAN, "non_workman_limit": PART4_NON_WORKMAN, "note": note}


def build(worker, shifts, checks, pay_events=None):
    checks = sorted((c for c in checks if c), key=lambda c: c.get("month") or "")
    by_month = []
    for c in checks:
        items = c.get("items", [])
        owed = c.get("owed_total", c.get("owed"))
        if owed is None:
            owed = sum(i.get("amount", 0) for i in items)
        by_month.append({"month": c.get("month"), "owed": round(owed, 2), "items": items,
                         "flags": c.get("flags", [])})
    months = [m["month"] for m in by_month if m["month"]]
    total = round(sum(m["owed"] for m in by_month), 2)

    all_items = [i for m in by_month for i in m["items"]]
    totals = {}
    for i in all_items:
        t = _type(i)
        totals[t] = round(totals.get(t, 0) + (i.get("amount") or 0), 2)
    ot_hours = round(sum(i.get("hours", 0) for i in all_items if i.get("kind") in OT_KINDS), 2)
    rest_days = sum(i.get("days", 0) for i in all_items if i.get("kind") in REST_KINDS)
    rest_days = int(rest_days) if rest_days == int(rest_days) else round(rest_days, 2)
    ph_days = sum(i.get("days", 0) for i in all_items if i.get("kind") in PH_KINDS)
    ph_days = int(ph_days) if ph_days == int(ph_days) else round(ph_days, 2)

    flags = []
    for m in by_month:
        for f in m["flags"]:
            name = _flag_name(f)
            if name and name not in flags:
                flags.append(name)
    needs_figures = [{"month": m["month"], **f} for m in by_month for f in m["flags"]
                     if isinstance(f, dict) and str(f.get("kind", "")).endswith("_unread")]

    sealed = [s for s in shifts if s.get("end")]
    status_counts = Counter(s.get("status") for s in sealed)
    backed = sum(1 for s in sealed if s.get("status") in BACKED or (s.get("coworker_confirms") or 0) > 0)
    strength = round(100 * backed / len(sealed)) if sealed else 0

    # How the evidence strength is worked out, in words a caseworker can check (each shift counted once).
    basis = {"shifts": len(sealed), "backed": backed,
             "manager_confirmed": sum(1 for s in sealed if s.get("status") == "confirmed"),
             "director_decided": sum(1 for s in sealed if s.get("status") == "decided"),
             "coworker_only": sum(1 for s in sealed if s.get("status") not in BACKED
                                  and (s.get("coworker_confirms") or 0) > 0),
             "not_backed": {k: sum(1 for s in sealed if s.get("status") == k and not (s.get("coworker_confirms") or 0))
                            for k in ("pending", "no_reply", "disputed")},
             "formula": "shifts confirmed by the Site Supervisor, decided by the Site Manager, or confirmed by at least one "
                        "co-worker, divided by all sealed shifts"}

    timeline = [{"shift_id": s.get("id"), "date": str(s["start"])[:10], "start": s["start"], "end": s["end"],
                 "hours": s.get("hours"), "status": s.get("status"),
                 "start_set_by": s.get("start_set_by"), "end_set_by": s.get("end_set_by"),
                 "coworker_confirms": s.get("coworker_confirms", 0) or 0,
                 "note": s.get("note_text"), "hash": s.get("hash")} for s in sealed]

    period = f"{months[0]} to {months[-1]}" if months else None
    statement = ""
    if months:
        span = _month_name(months[0]) if months[0] == months[-1] else \
            f"{_month_name(months[0])} to {_month_name(months[-1])}"
        parts = []
        if ot_hours:
            parts.append(f"{ot_hours:g} hours of overtime ({_money(totals.get('ot_underpaid', 0))})")
        if rest_days:
            parts.append(f"{rest_days:g} rest day{'s' if rest_days != 1 else ''} worked "
                         f"({_money(totals.get('rest_day_unpaid', 0))})")
        if ph_days:
            parts.append(f"{ph_days:g} public holiday{'s' if ph_days != 1 else ''} worked "
                         f"({_money(totals.get('ph_unpaid', 0))})")
        if totals.get("basic_underpaid"):
            parts.append(f"basic salary short by {_money(totals['basic_underpaid'])}")
        found = (" that the pay records do not cover: " + "; ".join(parts)) if parts else \
            " and the pay records checked so far cover it"
        statement = (
            f"{worker['name']} worked as a {worker.get('trade') or 'worker'} at {worker.get('site')} for "
            f"{worker.get('employer')} on a basic salary of {_money(worker['basic_salary'])}. "
            f"From {span}, the worker's own record of {len(sealed)} shifts shows work{found}. "
            f"Total owed: {_money(total)}."
        )
        if needs_figures:
            statement += " Some payslip figures could not be read and are left out (never counted as $0) until a clearer photo of the payslip is read."

    return {
        "worker": {k: worker.get(k) for k in ("id", "name", "language", "trade", "basic_salary", "employer", "site")},
        "period": period,
        "months": by_month,
        "total_owed": total,
        "owed": total,
        "totals_by_type": totals,
        "unpaid_ot_hours": ot_hours,
        "unpaid_rest_days": rest_days,
        "unpaid_public_holidays": ph_days,
        "flags": flags,
        "needs_figures": needs_figures,
        "evidence_strength": strength,
        # Who Part 4 of the Employment Act covers (MOM "Who is covered", checked 9 Dec 2026).
        "coverage": _coverage(worker),
        "evidence_basis": basis,
        "evidence_index": {"shifts_logged": len(sealed), "status_counts": dict(status_counts),
                           "payslips_checked": len(checks),
                           "coworker_confirmations": sum(s.get("coworker_confirms", 0) or 0 for s in sealed)},
        "timeline": timeline,
        # Salary not paid / received, as the worker logged it (their statement, with the day they logged it).
        "pay_events": [{k: e.get(k) for k in ("month", "kind", "amount", "received_on", "logged_at", "due_by",
                                               "late_days", "photo_sha256")} for e in (pay_events or [])],
        "statement": statement,
        "disclaimer": DISCLAIMER,
        "estimate_note": ESTIMATE_NOTE,
        "builder": BUILDER,
    }
