"""Sign-in and access rules (auth.py, guard.py), with AUTH_REQUIRED on as in production.

Seed: Murugan (1, Sample Marine, case shared with MWC), Karim (2) and Rahim (3) at Sample Builders.
Staff: manager / director (Sample Builders), twc2 / mwc caseworkers; password STAFF_DEMO_PASSWORD.
"""
import io
import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DEMO_MODE"] = "true"

import config  # noqa: E402
import db  # noqa: E402
import guard  # noqa: E402
import seed  # noqa: E402
from app import app  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
PASSWORD = "test-staff-pw"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(seed, "SAMPLE_DIR", tmp_path / "sample")
    monkeypatch.setattr(config, "AUTH_REQUIRED", True)
    monkeypatch.setattr(config, "SMS_DEMO_CODE", "123456")
    monkeypatch.setattr(config, "STAFF_DEMO_PASSWORD", PASSWORD)
    seed.main(full=False)
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def signup(client, phone, pin="4826"):
    """Sign up with a seeded phone: signs in as that worker. Returns the token."""
    client.post("/api/auth/sms/send", json={"phone": phone})
    vt = client.post("/api/auth/sms/verify", json={"phone": phone, "code": "123456"}).get_json()["verify_token"]
    r = client.post("/api/workers", json={"verify_token": vt, "name": "x", "phone": phone, "basic_monthly": 1000,
                                          "hours_per_day": 8, "pay_day": 7, "days_per_week": 6, "language": "bn",
                                          "pin": pin, "consent": True})
    assert r.status_code == 201, r.get_json()
    return r.get_json()["token"]


def staff(client, username, password=PASSWORD):
    r = client.post("/api/staff/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["token"]


def h(token):
    return {"Authorization": f"Bearer {token}"}


def status(client, method, path, token=None, **kw):
    fn = client.get if method == "GET" else client.post
    return fn(path, headers=h(token) if token else {}, **kw).status_code


@pytest.fixture()
def tokens(client):
    return {"rahim": signup(client, "80000003"), "karim": signup(client, "80000002", "1357"),
            "murugan": signup(client, "80000001", "2468"),
            "manager": staff(client, "manager"), "director": staff(client, "director"),
            "twc2": staff(client, "twc2"), "mwc": staff(client, "mwc")}


def rahim_shift(client, token, which=0):
    return client.get("/api/workers/3/shifts?month=2026-11", headers=h(token)).get_json()[which]


# --- every route has a rule -------------------------------------------------------------------

def test_every_route_is_public_or_has_a_rule():
    endpoints = set(app.view_functions)
    assert endpoints - guard.PUBLIC - set(guard.RULES) == set()
    assert set(guard.RULES) - endpoints == set()   # no stale rules


PROTECTED = [("GET", "/api/workers"), ("GET", "/api/workers/3"), ("GET", "/api/staff"),
             ("POST", "/api/shifts/checkin"), ("POST", "/api/shifts/1/checkout"), ("GET", "/api/workers/3/shifts"),
             ("GET", "/api/shifts/1"), ("GET", "/api/workers/3/verify"), ("GET", "/api/shifts"),
             ("POST", "/api/shifts/1/confirm"), ("POST", "/api/shifts/1/coworker"), ("GET", "/api/disputes"),
             ("GET", "/api/disputes/1"), ("POST", "/api/disputes/1/reply"), ("POST", "/api/disputes/1/decide"),
             ("POST", "/api/payslips"), ("POST", "/api/payslips/1/check"), ("GET", "/api/workers/3/payslips"),
             ("GET", "/api/payslips/1"), ("GET", "/api/workers/3/case-summary"), ("POST", "/api/cases"),
             ("GET", "/api/cases"), ("GET", "/api/cases/1"), ("POST", "/api/cases/1/status"),
             ("GET", "/api/cases/1/export"), ("GET", "/api/auth/me"), ("POST", "/api/auth/logout")]


@pytest.mark.parametrize("method,path", PROTECTED)
def test_no_token_is_401(client, method, path):
    assert status(client, method, path) == 401
    assert status(client, method, path, "not-a-real-token") == 401


def test_public_routes_need_no_token(client):
    assert client.get("/api/health").status_code == 200
    assert client.post("/api/auth/sms/send", json={"phone": "91234567"}).status_code == 200
    assert client.get("/").status_code == 200


# --- worker PIN login -------------------------------------------------------------------------

def test_pin_login_and_lockout(client):
    signup(client, "80000003", pin="4826")
    r = client.post("/api/auth/login", json={"phone": "8000 0003", "pin": "4826"})
    assert r.status_code == 200 and r.get_json()["worker"]["id"] == 3 and "pin_hash" not in r.get_json()["worker"]
    token = r.get_json()["token"]
    assert client.get("/api/auth/me", headers=h(token)).get_json()["worker"]["id"] == 3

    for left in (4, 3, 2, 1):
        e = client.post("/api/auth/login", json={"phone": "80000003", "pin": "0000"})
        assert e.status_code == 401 and e.get_json()["error"] == "wrong_pin" and e.get_json()["tries_left"] == left
    e = client.post("/api/auth/login", json={"phone": "80000003", "pin": "0000"})
    assert e.status_code == 429 and e.get_json()["error"] == "locked"
    # locked: even the right PIN is refused
    assert client.post("/api/auth/login", json={"phone": "80000003", "pin": "4826"}).status_code == 429
    # forgot PIN (SMS reset) clears the lock
    client.post("/api/auth/sms/send", json={"phone": "80000003"})
    vt = client.post("/api/auth/sms/verify", json={"phone": "80000003", "code": "123456"}).get_json()["verify_token"]
    assert client.post("/api/auth/pin-reset", json={"verify_token": vt, "pin": "9999"}).status_code == 200
    assert client.post("/api/auth/login", json={"phone": "80000003", "pin": "9999"}).status_code == 200


def test_lock_runs_out(client):
    signup(client, "80000003")
    for _ in range(5):
        client.post("/api/auth/login", json={"phone": "80000003", "pin": "0000"})
    conn = db.connect()
    conn.execute("UPDATE login_attempts SET locked_until=?", (db.iso(db.now() - timedelta(minutes=1)),))
    conn.close()
    assert client.post("/api/auth/login", json={"phone": "80000003", "pin": "4826"}).status_code == 200


def test_unknown_phone_or_no_pin_is_a_plain_wrong_pin(client):
    e = client.post("/api/auth/login", json={"phone": "91234567", "pin": "1234"})   # nobody
    assert e.status_code == 401 and e.get_json()["error"] == "wrong_pin"
    e = client.post("/api/auth/login", json={"phone": "80000003", "pin": "1234"})   # seeded, no PIN set yet
    assert e.status_code == 401 and e.get_json()["error"] == "wrong_pin"


def test_logout_ends_the_token(client):
    token = signup(client, "80000003")
    assert status(client, "GET", "/api/workers/3", token) == 200
    assert status(client, "POST", "/api/auth/logout", token) == 200
    assert status(client, "GET", "/api/workers/3", token) == 401


def test_manager_logout_ends_the_token(client):
    token = staff(client, "manager")
    assert status(client, "GET", "/api/team/summary?as=manager", token) == 200
    assert status(client, "POST", "/api/auth/logout", token) == 200
    assert status(client, "GET", "/api/team/summary?as=manager", token) == 401


# --- staff login ------------------------------------------------------------------------------

def test_staff_login(client):
    r = client.post("/api/staff/login", json={"username": "Manager", "password": PASSWORD})
    assert r.status_code == 200
    body = r.get_json()
    assert body["staff"]["role"] == "manager" and "password_hash" not in body["staff"] and body["expires_at"]
    me = client.get("/api/auth/me", headers=h(body["token"])).get_json()
    assert me["kind"] == "staff" and me["staff"]["username"] == "manager"
    staff_list = client.get("/api/staff", headers=h(body["token"])).get_json()
    # only the manager's own employer: 5 Site Supervisors (manager) and Lim (director), not the NGO caseworkers
    assert {x["role"] for x in staff_list} == {"manager", "director"} and len(staff_list) == 6
    assert all(x["org"] == body["staff"]["org"] and "password_hash" not in x for x in staff_list)

    e = client.post("/api/staff/login", json={"username": "manager", "password": "nope"})
    assert e.status_code == 401 and e.get_json()["error"] == "wrong_password" and e.get_json()["tries_left"] == 4
    assert client.post("/api/staff/login", json={"username": "nobody", "password": "x"}).status_code == 401
    assert client.post("/api/staff/login", json={}).status_code == 400
    for _ in range(4):
        client.post("/api/staff/login", json={"username": "manager", "password": "nope"})
    assert client.post("/api/staff/login", json={"username": "manager", "password": PASSWORD}).status_code == 429


def test_staff_token_expires(client):
    token = staff(client, "manager")
    conn = db.connect()
    conn.execute("UPDATE staff_tokens SET expires_at=?", (db.iso(db.now() - timedelta(minutes=1)),))
    conn.close()
    assert status(client, "GET", "/api/shifts", token) == 401


# --- what each person may see -----------------------------------------------------------------

def test_worker_sees_only_their_own_record(client, tokens):
    r = tokens["rahim"]
    assert status(client, "GET", "/api/workers/3", r) == 200
    assert status(client, "GET", "/api/workers/3/shifts", r) == 200
    assert status(client, "GET", "/api/workers/3/case-summary", r) == 200
    assert status(client, "GET", "/api/workers/2", r) == 403
    assert status(client, "GET", "/api/workers/2/shifts", r) == 403
    assert status(client, "GET", "/api/workers/1/payslips", r) == 403
    assert status(client, "GET", "/api/workers/1/case-summary", r) == 403
    for path in ("/api/workers", "/api/staff", "/api/shifts", "/api/disputes", "/api/cases"):
        assert status(client, "GET", path, r) == 403, path
    other = client.get("/api/workers/1/shifts", headers=h(tokens["murugan"])).get_json()[0]["id"]
    assert status(client, "GET", f"/api/shifts/{other}", r) == 403
    own = rahim_shift(client, r)["id"]
    assert status(client, "POST", f"/api/shifts/{own}/confirm", r, json={"decision": "confirm"}) == 403


def test_worker_actions_use_their_own_id(client, tokens):
    r = tokens["rahim"]
    # check in for someone else: refused; without worker_id: the token's worker
    assert status(client, "POST", "/api/shifts/checkin", r, data={"worker_id": "2"}) == 403
    s = client.post("/api/shifts/checkin", headers=h(r), data={"lat": "1.3197", "lng": "103.6487"})
    assert s.status_code == 201 and s.get_json()["worker_id"] == 3
    shift_id = s.get_json()["id"]
    assert status(client, "POST", f"/api/shifts/{shift_id}/checkout", tokens["karim"], json={}) == 403
    assert status(client, "POST", f"/api/shifts/{shift_id}/checkout", r, json={}) == 200

    p = client.post("/api/payslips", headers=h(r), data={"month": "2026-11", "photo": (io.BytesIO(PNG), "p.png")},
                    content_type="multipart/form-data")
    assert p.status_code == 201 and p.get_json()["worker_id"] == 3
    pid = p.get_json()["id"]
    assert status(client, "POST", "/api/payslips", r, data={"worker_id": "1", "month": "2026-11",
                                                             "payment_method": "cash"}) == 403
    assert status(client, "GET", f"/api/payslips/{pid}", tokens["karim"]) == 403
    assert status(client, "POST", f"/api/payslips/{pid}/check", tokens["karim"], json={"figures": {"ot_pay": 1}}) == 403
    assert status(client, "GET", f"/api/payslips/{pid}", tokens["manager"]) == 403   # employer never sees payslips

    c = client.post("/api/cases", headers=h(r), json={"ngo": "TWC2"})
    assert c.status_code == 201 and c.get_json()["worker_id"] == 3
    case_id = c.get_json()["id"]
    assert status(client, "POST", "/api/cases", r, json={"worker_id": 1, "ngo": "TWC2"}) == 403
    assert status(client, "GET", f"/api/cases/{case_id}", r) == 200
    assert status(client, "GET", f"/api/cases/{case_id}", tokens["karim"]) == 403
    assert status(client, "GET", f"/api/cases/{case_id}", tokens["manager"]) == 403   # employer never sees cases
    assert status(client, "POST", f"/api/cases/{case_id}/status", r, json={"status": "closed"}) == 403


def test_coworker_confirm_same_employer_not_own(client, tokens):
    shift_id = rahim_shift(client, tokens["rahim"])["id"]
    assert status(client, "POST", f"/api/shifts/{shift_id}/coworker", tokens["karim"], json={}) == 201
    assert status(client, "POST", f"/api/shifts/{shift_id}/coworker", tokens["rahim"], json={}) == 403
    assert status(client, "POST", f"/api/shifts/{shift_id}/coworker", tokens["murugan"], json={}) == 403
    assert status(client, "POST", f"/api/shifts/{shift_id}/coworker", tokens["manager"], json={}) == 403


def test_manager_sees_own_employer_only(client, tokens):
    m = tokens["manager"]
    workers = client.get("/api/workers", headers=h(m)).get_json()
    # Tan's own group (Group A): Karim, Rahim, Suresh, Hossain and 6 more; not the other 40 at the same employer
    assert sorted(w["id"] for w in workers) == list(range(2, 12))
    shifts = client.get("/api/shifts?date=2026-11-16", headers=h(m)).get_json()
    assert shifts and {s["worker_id"] for s in shifts} <= {2, 3}
    assert status(client, "GET", "/api/workers/3/shifts", m) == 200
    assert status(client, "GET", "/api/workers/1/shifts", m) == 403          # Murugan: another employer
    assert status(client, "GET", "/api/workers/3/payslips", m) == 403
    assert status(client, "GET", "/api/workers/3/case-summary", m) == 403
    assert status(client, "GET", "/api/cases", m) == 403
    murugan_shift = client.get("/api/workers/1/shifts", headers=h(tokens["murugan"])).get_json()[0]["id"]
    assert status(client, "POST", f"/api/shifts/{murugan_shift}/confirm", m, json={"decision": "confirm"}) == 403
    disputes = client.get("/api/disputes", headers=h(m)).get_json()
    assert disputes and all(d["worker"]["employer"] == "Sample Builders Pte Ltd" for d in disputes)
    sealed = next(s for s in client.get("/api/workers/3/shifts?month=2026-11", headers=h(m)).get_json()
                  if s["status"] in ("pending", "no_reply"))
    # their own worker's shift passes the access check; November is long past the 48 hours, so 409
    assert status(client, "POST", f"/api/shifts/{sealed['id']}/confirm", m, json={"decision": "confirm"}) == 409


def test_only_the_director_decides(client, tokens):
    d = client.get("/api/disputes", headers=h(tokens["manager"])).get_json()[0]
    assert status(client, "POST", f"/api/disputes/{d['id']}/reply", tokens["rahim"], json={"reply": "I stayed"}) == 200
    assert status(client, "POST", f"/api/disputes/{d['id']}/reply", tokens["karim"], json={"reply": "x"}) == 403
    assert status(client, "POST", f"/api/disputes/{d['id']}/decide", tokens["manager"], json={"decision": "worker"}) == 403
    assert status(client, "POST", f"/api/disputes/{d['id']}/decide", tokens["rahim"], json={"decision": "worker"}) == 403
    assert status(client, "POST", f"/api/disputes/{d['id']}/decide", tokens["director"], json={"decision": "worker"}) == 200


def test_caseworker_sees_only_cases_shared_with_their_ngo(client, tokens):
    mwc, twc2 = tokens["mwc"], tokens["twc2"]
    cases = client.get("/api/cases", headers=h(mwc)).get_json()
    assert [c["worker_id"] for c in cases] == [1]
    assert client.get("/api/cases?ngo=MWC", headers=h(twc2)).get_json() == []   # ?ngo= cannot widen it
    case_id = cases[0]["id"]
    assert status(client, "GET", f"/api/cases/{case_id}", mwc) == 200
    assert status(client, "GET", f"/api/cases/{case_id}", twc2) == 403
    assert status(client, "POST", f"/api/cases/{case_id}/status", twc2, json={"status": "filed"}) == 403
    assert status(client, "POST", f"/api/cases/{case_id}/status", mwc, json={"status": "filed"}) == 200
    assert status(client, "GET", "/api/workers/1/shifts", mwc) == 200
    assert status(client, "GET", "/api/workers/1/payslips", mwc) == 200
    assert status(client, "GET", "/api/workers/3/shifts", mwc) == 403        # Rahim shared nothing with MWC
    assert [w["id"] for w in client.get("/api/workers", headers=h(mwc)).get_json()] == [1]
    assert status(client, "GET", "/api/shifts", mwc) == 403
    # the claim summary page opens in a browser tab: ?token= works for that route only
    assert client.get(f"/api/cases/{case_id}/export?token={mwc}").status_code == 200
    assert client.get(f"/api/cases/{case_id}/export?token={twc2}").status_code == 403
    assert client.get(f"/api/cases/{case_id}?token={mwc}").status_code == 401


def test_auth_off_opens_everything(client, monkeypatch):
    monkeypatch.setattr(config, "AUTH_REQUIRED", False)
    assert client.get("/api/shifts").status_code == 200
    assert client.get("/api/auth/me").status_code == 401   # still nobody to describe
