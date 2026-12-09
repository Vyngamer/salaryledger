"""TADM claim deadline (deadline.py) and its routes. Clock fixed at Wed 9 Dec 2026 (test_team.py)."""
from datetime import date

import db
import deadline
from test_team import client, h, t  # noqa: F401  (fixtures)

TODAY = date(2026, 12, 9)
RAHIM = ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]


def test_rahim_has_7_months_left_on_9_dec_2026():
    d = deadline.claim_deadline(RAHIM, TODAY)
    assert d["deadline"] == "2027-08-07" and d["rule"] == "employed_1y" and d["month"] == "2026-07"
    assert d["months_left"] == 7 and d["unit"] == "months" and d["passed"] is False and d["warn"] is False


def test_under_two_months_shows_days():
    d = deadline.claim_deadline(["2025-12"], TODAY)          # due 7 Jan 2026 -> last day 7 Jan 2027
    assert d["deadline"] == "2027-01-07" and d["unit"] == "days" and d["days_left"] == 29 and d["warn"] is True


def test_left_job_six_months_wins_when_earlier():
    d = deadline.claim_deadline(RAHIM, TODAY, left_on=date(2026, 12, 1))
    assert d["deadline"] == "2027-06-01" and d["rule"] == "left_6m" and d["months_left"] == 5
    d = deadline.claim_deadline(["2026-01"], TODAY, left_on=date(2026, 12, 1))   # the 1-year limit is earlier
    assert d["deadline"] == "2027-02-07" and d["rule"] == "employed_1y"


def test_month_past_one_year_is_passed_and_next_counts():
    d = deadline.claim_deadline(["2025-10", "2026-03"], TODAY)   # Oct 2025 due 7 Nov 2025 -> passed 7 Nov 2026
    assert d["passed_month"] == "2025-10" and d["month"] == "2026-03" and d["passed"] is False
    assert d["deadline"] == "2027-04-07"
    d = deadline.claim_deadline(["2025-10"], TODAY)
    assert d["passed"] is True and d["month"] == "2025-10" and d["oldest_claimable"] is None


def test_no_owed_months_no_deadline(client, t):
    assert deadline.claim_deadline([], TODAY) is None
    conn = db.connect()
    conn.execute("DELETE FROM payslips WHERE worker_id=3")
    r = client.get("/api/workers/3/claim-deadline", headers=h(t["rahim"]))
    assert r.status_code == 200 and r.get_json()["deadline"] is None


def test_route_matches_the_rule(client, t):
    d = client.get("/api/workers/3/claim-deadline", headers=h(t["rahim"])).get_json()
    assert d["deadline"] == "2027-08-07" and d["months_left"] == 7 and d["source_checked"] == "2026-12-09"


def test_left_on_in_future_is_400(client, t):
    post = lambda v: client.post("/api/workers/3/left-job", json={"left_on": v}, headers=h(t["rahim"]))  # noqa: E731
    assert post("2026-12-10").status_code == 400
    assert post("2020-01-01").status_code == 400          # before the first shift
    assert post("12/01/2026").status_code == 400
    r = post("2026-12-01")
    assert r.status_code == 200 and r.get_json()["deadline"]["rule"] == "left_6m"
    assert client.get("/api/workers/3/claim-deadline", headers=h(t["rahim"])).get_json()["deadline"] == "2027-06-01"
    r = post(None)
    assert r.status_code == 200 and r.get_json()["deadline"]["rule"] == "employed_1y"


def test_only_the_worker_can_read_or_set_it(client, t):
    for who in ("manager", "boss", "twc2", "suresh"):
        assert client.get("/api/workers/3/claim-deadline", headers=h(t[who])).status_code == 403, who
        assert client.post("/api/workers/3/left-job", json={"left_on": None}, headers=h(t[who])).status_code == 403, who


def test_case_summary_includes_deadline(client, t):
    s = client.get("/api/workers/3/case-summary", headers=h(t["rahim"])).get_json()
    assert s["deadline"]["deadline"] == "2027-08-07" and s["deadline"]["months_left"] == 7   # Jul to Oct seeded (Nov with --full)
