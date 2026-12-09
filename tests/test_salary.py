"""Salary not paid / salary received (salary.py). Clock: Wed 9 Dec 2026, 21:05."""
import io

from test_team import client, h, t  # noqa: F401  (fixtures)


def test_salary_not_paid_only_after_it_was_due(client, t):
    r = client.post("/api/workers/3/salary", json={"month": "2026-12", "kind": "not_paid"}, headers=h(t["rahim"]))
    assert r.status_code == 400 and r.get_json()["error"] == "not_due_yet"
    r = client.post("/api/workers/3/salary", json={"month": "2026-11", "kind": "not_paid"}, headers=h(t["rahim"]))
    e = r.get_json()
    assert r.status_code == 201 and e["due_by"] == "2026-12-07" and e["ot_due_by"] == "2026-12-14"
    assert e["late_days"] == 2 and e["source"] == "worker_statement"


def test_salary_received_with_photo(client, t):
    r = client.post("/api/workers/3/salary", data={"month": "2026-10", "kind": "received", "amount": "1100",
                                                     "date": "2026-11-10", "photo": (io.BytesIO(b"\xff\xd8x"), "bank.jpg")},
                    content_type="multipart/form-data", headers=h(t["rahim"]))
    e = r.get_json()
    assert r.status_code == 201 and e["amount"] == 1100 and e["late_days"] == 3 and len(e["photo_sha256"]) == 64
    for bad in ({"amount": "0"}, {"amount": "x"}, {"amount": "5", "date": "2026-12-25"}, {"amount": "5", "date": "bad"}):
        r = client.post("/api/workers/3/salary", json={"month": "2026-10", "kind": "received", **bad}, headers=h(t["rahim"]))
        assert r.status_code == 400, bad
    assert client.post("/api/workers/3/salary", json={"month": "2027-01", "kind": "received", "amount": 5},
                       headers=h(t["rahim"])).status_code == 400


def test_salary_log_is_private_and_goes_into_the_case(client, t):
    client.post("/api/workers/3/salary", json={"month": "2026-11", "kind": "not_paid"}, headers=h(t["rahim"]))
    assert client.post("/api/workers/3/salary", json={"month": "2026-11", "kind": "not_paid"},
                       headers=h(t["suresh"])).status_code == 403
    assert client.get("/api/workers/3/salary", headers=h(t["manager"])).status_code == 403   # employer never sees it
    assert len(client.get("/api/workers/3/salary", headers=h(t["rahim"])).get_json()) == 1
    c = client.post("/api/cases", json={"worker_id": 3, "ngo": "TWC2"}, headers=h(t["rahim"])).get_json()
    assert c["case"]["pay_events"][0]["kind"] == "not_paid"
    assert client.get("/api/workers/3/salary", headers=h(t["twc2"])).status_code == 200      # now shared
    page = client.get(f"/api/cases/{c['id']}/export?token={t['twc2']}").get_data(as_text=True)
    assert "Salary paid late or not paid" in page and "Not paid" in page


def test_not_paid_refused_after_received(client, t):
    client.post("/api/workers/3/salary", json={"month": "2026-11", "kind": "received", "amount": 900, "date": "2026-12-08"},
                headers=h(t["rahim"]))
    r = client.post("/api/workers/3/salary", json={"month": "2026-11", "kind": "not_paid"}, headers=h(t["rahim"]))
    assert r.status_code == 409 and r.get_json()["error"] == "already_received"
