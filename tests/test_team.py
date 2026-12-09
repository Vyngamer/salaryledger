"""Staff-list sign-up (auth.py), the team screens (team.py) and the worker app's new routes
(check-out selfie, manager check-out, report, decision, raise), with sign-in on as in production.

The clock is fixed at Wed 9 Dec 2026, 21:05 (the design's "now"), so seed.py's "today" is the same
every run: Suresh (4) checked in at 08:05, 1.2 km from Tuas Block C; Karim (2), Rahim (3) and
Hossain (5) have not checked in today.
"""
import io
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DEMO_MODE"] = "true"

import config  # noqa: E402
import db  # noqa: E402
import seed  # noqa: E402
from app import app  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
NOW = datetime(2026, 12, 9, 21, 5)
TUAS = (1.3196, 103.6486)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(seed, "SAMPLE_DIR", tmp_path / "sample")
    monkeypatch.setattr(config, "AUTH_REQUIRED", True)
    monkeypatch.setattr(config, "SMS_DEMO_CODE", "123456")
    monkeypatch.setattr(config, "STAFF_DEMO_PASSWORD", "test-staff-pw")
    monkeypatch.setattr(db, "now", lambda: NOW)
    seed.main(full=False)
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def h(token):
    return {"Authorization": f"Bearer {token}"}


def verify(client, company="SBPL", eno="E10427"):
    who = {"company_code": company, "employee_no": eno}
    assert client.post("/api/auth/sms/send", json=who).status_code == 200
    r = client.post("/api/auth/sms/verify", json={**who, "code": "123456"})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def worker_signup(client, eno="E10427", pin="4826"):
    v = verify(client, eno=eno)
    r = client.post("/api/workers", json={"verify_token": v["verify_token"], "company_code": "SBPL", "employee_no": eno,
                                          "name": None, "phone": None, "basic_monthly": 1000, "hours_per_day": 8,
                                          "pay_day": 7, "days_per_week": 6, "language": "bn", "pin": pin,
                                          "consent": True, "verified": True})
    assert r.status_code == 201, r.get_json()
    return r.get_json()


@pytest.fixture()
def t(client):
    """Tokens: manager and director by the staff list (SMS code), Rahim and Suresh as workers."""
    return {"manager": verify(client, eno="M00012")["token"], "boss": verify(client, eno="D00001")["token"],
            "rahim": worker_signup(client, "E10427")["token"], "suresh": worker_signup(client, "E10433", "1357")["token"],
            "twc2": client.post("/api/staff/login", json={"username": "twc2", "password": "test-staff-pw"}).get_json()["token"]}


def suresh_shift(client):
    return db.connect().execute("SELECT id FROM shifts WHERE worker_id=4 AND end IS NULL").fetchone()[0]


# --- staff list ---------------------------------------------------------------------------------

def test_staff_lookup(client):
    r = client.post("/api/auth/staff-lookup", json={"company_code": "sbpl", "employee_no": "e10427"})
    assert r.status_code == 200
    assert r.get_json() == {"found": True, "role": "worker", "name_masked": "R•••• U••••",
                            "company": "Sample Builders Pte Ltd", "company_short": "Sample Builders",
                            "site": "Tuas Block C", "phone_last4": "0003"}
    assert client.post("/api/auth/staff-lookup", json={"company_code": "SBPL", "employee_no": "M00012"}).get_json()["role"] == "manager"
    assert client.post("/api/auth/staff-lookup", json={"company_code": "SBPL", "employee_no": "D00001"}).get_json()["role"] == "boss"
    nf = client.post("/api/auth/staff-lookup", json={"company_code": "SBPL", "employee_no": "E99999"})
    assert nf.status_code == 404 and nf.get_json()["error"] == "not_found"
    nc = client.post("/api/auth/staff-lookup", json={"company_code": "ZZZZ", "employee_no": "E10427"})
    assert nc.status_code == 404 and nc.get_json()["error"] == "company_not_found"


def test_worker_signs_up_off_the_staff_list(client):
    v = verify(client)
    assert "token" not in v  # a worker gets a PIN, not a token, at this step
    assert v["me"]["role"] == "worker" and v["me"]["worker_id"] == 3 and v["me"]["name"] == "Rahim Uddin"
    assert v["me"]["company"] == "Sample Builders Pte Ltd" and v["me"]["basic_monthly"] == 1000.0
    r = client.post("/api/workers", json={"verify_token": v["verify_token"], "company_code": "SBPL", "employee_no": "E10427",
                                          "basic_monthly": 1000, "hours_per_day": 8, "pay_day": 7, "days_per_week": 6,
                                          "language": "bn", "pin": "4826", "consent": True})
    body = r.get_json()
    assert r.status_code == 201 and body["existing"] is True and body["worker"]["id"] == 3
    assert body["worker"]["verified"] == 1 and body["worker"]["employee_no"] == "E10427"
    assert client.get("/api/workers/3/shifts?month=2026-11", headers=h(body["token"])).status_code == 200
    # a manager's number cannot be used to make a worker record
    vm = verify(client, eno="M00012")
    r = client.post("/api/workers", json={"verify_token": vm["verify_token"], "company_code": "SBPL", "employee_no": "M00012",
                                          "basic_monthly": 1000, "hours_per_day": 8, "pay_day": 7, "days_per_week": 6,
                                          "language": "en", "pin": "1111", "consent": True})
    assert r.status_code == 400 and r.get_json()["error"] == "not_a_worker"


def test_login_on_a_new_phone_with_verify_token(client):
    worker_signup(client)
    v = verify(client)
    bad = client.post("/api/auth/login", json={"verify_token": v["verify_token"], "pin": "0000"})
    assert bad.status_code == 401 and bad.get_json()["error"] == "wrong_pin"
    ok = client.post("/api/auth/login", json={"verify_token": v["verify_token"], "pin": "4826"})  # still usable
    assert ok.status_code == 200 and ok.get_json()["worker"]["id"] == 3 and ok.get_json()["token"]
    again = client.post("/api/auth/login", json={"verify_token": v["verify_token"], "pin": "4826"})
    assert again.status_code == 401 and again.get_json()["error"] == "bad_token"  # used up


def test_manager_and_boss_get_a_staff_token(client):
    m = verify(client, eno="M00012")
    assert m["me"]["role"] == "manager" and m["me"]["name"] == "Tan Wei Ming" and m["token"]
    me = client.get("/api/auth/me", headers=h(m["token"])).get_json()
    assert me["kind"] == "staff" and me["staff"]["role"] == "manager"
    b = verify(client, eno="D00001")
    assert b["me"]["role"] == "boss" and client.get("/api/auth/me", headers=h(b["token"])).get_json()["staff"]["role"] == "director"


# --- team screens ------------------------------------------------------------------------------

def test_live(client, t):
    L = client.get("/api/team/live", headers=h(t["manager"])).get_json()
    assert L["now"] == "2026-12-09T21:05" and L["site"]["name"] == "Tuas Block C" and L["site"]["radius_m"] == 300
    by = {w["id"]: w for w in L["workers"]}
    assert set(by) == set(range(2, 12))  # Tan's group only: not the other groups, not Murugan (another employer)
    assert {by[i]["state"] for i in range(6, 12)} == {"on_site"}  # the rest of Group A checked in this morning
    assert by[4]["state"] == "away" and by[4]["distance_km"] == 1.2
    assert by[4]["voice"] is None  # the app promises workers their manager never sees their voice notes
    assert by[4]["normal_end"] == "2026-12-09T17:05" and by[4]["shift_id"]
    assert {by[i]["state"] for i in (2, 3, 5)} == {"not_in"}
    assert "basic_salary" not in str(L) and "owed" not in str(L)  # no pay on the team screens
    # the Live map: the site's position and shape; an away worker only by rough direction and distance
    s = L["site"]
    assert (s["lat"], s["lng"], s["shape"], s["boundary"]) == (1.3196, 103.6486, "circle", None)
    assert s["address"] == "Tuas Avenue 11" and s["area"] == "Tuas" and s["lot"] is None
    assert by[4]["direction"] == 0  # Suresh checked in 1.2 km north of the site
    assert all(by[i]["direction"] is None for i in (2, 3, 5))
    # the manager never gets a worker's exact position (the app promises: only times and selfies)
    assert all("lat" not in w and "lng" not in w for w in L["workers"])


def test_live_after_checkout(client, t):
    sid = suresh_shift(client)
    client.post(f"/api/shifts/{sid}/checkout", json={"end": "2026-12-09T20:00", "lat": 1.3197, "lng": 103.6487},
                headers=h(t["suresh"]))
    w = {x["id"]: x for x in client.get("/api/team/live", headers=h(t["manager"])).get_json()["workers"]}[4]
    assert w["state"] == "out" and w["direction"] is None and "lat" not in w


def test_alerts_manager_and_boss(client, t):
    A = client.get("/api/team/alerts?as=manager", headers=h(t["manager"])).get_json()
    kinds = [(a["kind"], a["worker_id"]) for a in A]
    assert ("away", 4) in kinds and ("over12", 4) in kinds
    assert {w for k, w in kinds if k == "notin"} == {2, 3, 5}
    assert [a["level"] for a in A] == sorted([a["level"] for a in A], key={"red": 0, "amber": 1, "grey": 2}.get)
    away = next(a for a in A if a["kind"] == "away")
    assert away["p"] == {"km": 1.2, "site": "Tuas Block C", "date": "2026-12-09", "time": "08:05"}
    assert not any(a["kind"] in ("dispute", "pay") for a in A)
    # ?as=boss from a manager is still the manager's list
    assert client.get("/api/team/alerts?as=boss", headers=h(t["manager"])).get_json() == A
    B = client.get("/api/team/alerts?as=boss", headers=h(t["boss"])).get_json()
    assert B[0]["kind"] == "dispute" and B[0]["action"] == "review" and B[0]["p"]["n"] == 2
    s = client.get("/api/team/summary?as=boss", headers=h(t["boss"])).get_json()
    assert s["me"]["name"] == "Lim Hui Ling" and s["alert_count"] == len(B)


def test_dismiss(client, t):
    A = client.get("/api/team/alerts", headers=h(t["manager"])).get_json()
    notin = next(a for a in A if a["kind"] == "notin")
    assert client.post(f"/api/team/alerts/{notin['id']}/dismiss", headers=h(t["manager"])).get_json() == {"ok": True}
    assert notin["id"] not in [a["id"] for a in client.get("/api/team/alerts", headers=h(t["manager"])).get_json()]
    # only for the person who dismissed it
    assert notin["id"] in [a["id"] for a in client.get("/api/team/alerts", headers=h(t["boss"])).get_json()]
    dispute = client.get("/api/team/alerts?as=boss", headers=h(t["boss"])).get_json()[0]
    assert client.post(f"/api/team/alerts/{dispute['id']}/dismiss", headers=h(t["boss"])).status_code == 409


def test_help_out_then_confirm(client, t):
    sid = suresh_shift(client)
    body = {"end": "2026-12-09T18:00", "reason": "sent_home", "note": "Bus at 6", "spoke_to_worker": True}
    assert client.post(f"/api/shifts/{sid}/manager-checkout", json=body, headers=h(t["suresh"])).status_code == 403
    assert client.post(f"/api/shifts/{sid}/manager-checkout", json=dict(body, end="2026-12-10T09:00"),
                       headers=h(t["manager"])).status_code == 400  # in the future
    assert client.post(f"/api/shifts/{sid}/manager-checkout", json=dict(body, reason=None),
                       headers=h(t["manager"])).status_code == 400  # a reason is required
    r = client.post(f"/api/shifts/{sid}/manager-checkout", json=body, headers=h(t["manager"]))
    s = r.get_json()
    assert r.status_code == 200 and s["end_set_by"] == "manager" and s["status"] == "pending" and s["reason"] == "sent_home"
    assert "Manager spoke to the worker." in s["end_note"] and s["sealed"]
    C = client.get("/api/team/to-confirm", headers=h(t["manager"])).get_json()
    item = next(c for c in C if c["shift_id"] == sid)
    assert item["tag"] == "tm_tag_mgr_ended" and item["reason"] == "sent_home" and item["hours_left"] == 44  # 48 h from 18:00, now 21:05
    assert client.get("/api/team/workers/4", headers=h(t["manager"])).get_json()["to_confirm"] == 1
    assert client.post(f"/api/shifts/{sid}/confirm", json={}, headers=h(t["manager"])).get_json()["status"] == "confirmed"
    assert client.get("/api/workers/4/verify", headers=h(t["suresh"])).get_json()["ok"] is True


def test_report_then_boss_decides(client, t):
    sid = suresh_shift(client)
    client.post(f"/api/shifts/{sid}/manager-checkout", json={"end": "2026-12-09T20:30", "reason": "forgot"},
                headers=h(t["manager"]))
    r = client.post(f"/api/shifts/{sid}/report", json={"manager_end": "2026-12-09T18:00", "report": "Left at 6"},
                    headers=h(t["manager"]))
    assert r.status_code == 201
    did = r.get_json()["dispute_id"]
    d = client.get(f"/api/disputes/{did}", headers=h(t["boss"])).get_json()
    assert d["manager_name"] == "Tan Wei Ming" and d["manager_end"] == "2026-12-09T18:00" and d["open_days"] == 0
    assert d["coworkers_yes"] == 0 and d["coworkers_of"] == 0
    assert client.post(f"/api/disputes/{did}/decision", json={"side": "worker"}, headers=h(t["manager"])).status_code == 403
    done = client.post(f"/api/disputes/{did}/decision", json={"side": "worker", "note": "Bus records"}, headers=h(t["boss"]))
    assert done.status_code == 200 and done.get_json()["decision"] == "worker" and done.get_json()["status"] == "decided"
    assert client.post(f"/api/disputes/{did}/decision", json={"side": "manager"}, headers=h(t["boss"])).status_code == 409
    # the seeded November dispute: two co-workers backed Rahim, and his checkout was at the site
    seeded = [x for x in client.get("/api/disputes", headers=h(t["boss"])).get_json() if x["id"] != did][0]
    assert seeded["coworkers_yes"] == 2 and seeded["checkout_m"] is not None and seeded["checkout_m"] < 300


def test_overview_is_for_the_director(client, t):
    assert client.get("/api/team/overview", headers=h(t["manager"])).status_code == 403
    O = client.get("/api/team/overview", headers=h(t["boss"])).get_json()
    # 50 workers; not in today: Karim, Rahim, Hossain + 4 crew; Suresh is away
    assert O["workers_total"] == 50 and O["on_site"] == 42 and O["disputes"] == 1 and O["ngo_cases"] is None
    assert O["supervisors_total"] == 5 and O["ungrouped"] == 0
    assert [g["workers"] for g in O["groups"]] == [10] * 5 and O["groups"][0]["name"] == "Group A"
    assert O["groups"][0]["supervisor"]["name"] == "Tan Wei Ming" and O["groups"][0]["disputes"] == 1
    assert O["groups"][0]["hours_month"] > 0 and O["hours_month"] >= sum(g["hours_month"] for g in O["groups"]) - 0.5
    assert O["managers"][0]["name"] == "Tan Wei Ming" and O["open_dispute"]["worker_name"] == "Rahim Uddin"
    assert "basic_salary" not in str(O) and "owed" not in str(O)  # monthly totals are hours, never pay


def test_team_routes_refuse_workers_and_caseworkers(client, t):
    for path in ("/api/team/summary", "/api/team/live", "/api/team/alerts", "/api/team/to-confirm",
                 "/api/team/sites", "/api/team/workers/3", "/api/team/overview"):
        assert client.get(path, headers=h(t["rahim"])).status_code == 403, path
        assert client.get(path, headers=h(t["twc2"])).status_code == 403, path
        assert client.get(path).status_code == 401, path
    assert client.get("/api/team/workers/1", headers=h(t["manager"])).status_code == 404  # another employer


# --- work sites and day passes -------------------------------------------------------------------

def test_sites_and_day_pass(client, t):
    W = client.get("/api/team/sites", headers=h(t["manager"])).get_json()
    assert W["today"] == "2026-12-09" and [s["name"] for s in W["sites"]] == [
        "Tuas Block C", "Punggol grass cutting", "Tengah Block 5", "Changi depot"]
    assert W["sites"][0]["workers"] == list(range(2, 12)) + list(range(12, 22))  # Groups A and B
    assert {w["id"] for w in W["workers"]} == set(range(2, 12))  # a Site Supervisor's list: their own group
    punggol = W["sites"][1]["id"]
    # Only the Site Manager adds or edits sites and gives day passes
    ok = {"name": "Y", "lat": 1.35, "lng": 103.8, "shape": "circle", "radius_m": 150}
    assert client.post("/api/team/sites", json=ok, headers=h(t["manager"])).status_code == 403
    assert client.put(f"/api/team/sites/{punggol}", json=ok, headers=h(t["manager"])).status_code == 403
    assert client.post(f"/api/team/sites/{punggol}/day-pass", json={"worker_id": 4, "date": "2026-12-09"},
                       headers=h(t["manager"])).status_code == 403
    t = dict(t, manager=t["boss"])  # the rest of this test is the Site Manager
    bad = {"name": "X", "lat": 51.5, "lng": -0.1, "shape": "circle", "radius_m": 150, "workers": []}
    assert client.post("/api/team/sites", json=bad, headers=h(t["manager"])).status_code == 400  # not Singapore
    assert client.post("/api/team/sites", json=dict(bad, lat=1.35, lng=103.8, workers=[1]),
                       headers=h(t["manager"])).status_code == 400  # Murugan is not theirs
    poly = {"name": "Changi annex", "lat": 1.36, "lng": 103.99, "shape": "polygon", "radius_m": 150, "workers": [],
            "boundary": [[1.359, 103.989], [1.359, 103.991], [1.361, 103.991], [1.361, 103.989]]}
    new = client.post("/api/team/sites", json=dict(poly, lot="MK31-01234A", area="Changi"), headers=h(t["manager"])).get_json()
    assert new["shape"] == "polygon" and len(new["boundary"]) == 4
    assert new["lot"] == "MK31-01234A" and new["area"] == "Changi" and new["address"] == "1.3600, 103.9900"
    # Suresh may check in at Punggol today only; there he is on site
    assert client.post(f"/api/team/sites/{punggol}/day-pass", json={"worker_id": 4, "date": "2026-12-20"},
                       headers=h(t["manager"])).status_code == 400  # more than 7 days ahead
    assert client.post(f"/api/team/sites/{punggol}/day-pass", json={"worker_id": 4, "date": "2026-12-09"},
                       headers=h(t["manager"])).status_code == 201
    w = client.get("/api/workers/4", headers=h(t["suresh"])).get_json()
    assert w["day_pass"]["name"] == "Punggol grass cutting" and w["site_info"]["name"] == "Tuas Block C"
    assert w["day_pass"]["lat"] == 1.4103 and w["day_pass"]["radius_m"] == 150  # the phone checks this site too
    # a day pass to a boundary site comes with its corners as a list, like the permanent site
    client.post(f"/api/team/sites/{new['id']}/day-pass", json={"worker_id": 5, "date": "2026-12-09"}, headers=h(t["manager"]))
    assert client.get("/api/workers/5", headers=h(t["manager"])).get_json()["day_pass"]["boundary"] == poly["boundary"]
    L = {x["id"]: x for x in client.get("/api/team/live", headers=h(t["manager"])).get_json()["workers"]}
    assert L[4]["state"] == "away"  # this morning's check-in was 1.2 km from Tuas, not at Punggol
    sid = suresh_shift(client)
    out = client.post(f"/api/shifts/{sid}/checkout", json={"end": "2026-12-09T21:00", "lat": 1.4104, "lng": 103.9027},
                      headers=h(t["suresh"])).get_json()
    assert out["on_site"] is True and out["location_check"]["day_pass"] == "Punggol grass cutting"
    # moving Rahim to the new site also moves his site columns
    client.put(f"/api/team/sites/{new['id']}", json=dict(poly, workers=[3]), headers=h(t["manager"]))
    r = client.get("/api/workers/3", headers=h(t["rahim"])).get_json()
    assert r["site"] == "Changi annex" and r["site_info"]["shape"] == "polygon"
    assert r["site_info"]["lot"] is None and r["site_info"]["area"] is None  # the PUT left them out, so they are cleared
    r = client.get("/api/workers/2", headers=h(t["manager"])).get_json()
    assert r["site_info"]["address"] == "Tuas Avenue 11" and r["site_info"]["area"] == "Tuas"


# --- worker app: check-out selfie, raise ---------------------------------------------------------

def test_checkout_with_selfie_and_reason(client, t, monkeypatch):
    r = client.post("/api/shifts/checkin", data={"lat": str(TUAS[0]), "lng": str(TUAS[1]),
                                                 "taken_at": "2026-12-09T08:00", "selfie": (io.BytesIO(PNG), "s.jpg")},
                    content_type="multipart/form-data", headers=h(t["rahim"]))
    assert r.status_code == 201 and r.get_json()["on_site"] is True
    sid = r.get_json()["id"]
    bad = client.post(f"/api/shifts/{sid}/checkout", json={"end": "2026-12-09T19:00", "reason": "aliens"},
                      headers=h(t["rahim"]))
    assert bad.status_code == 400
    monkeypatch.setattr(db, "now", lambda: datetime(2026, 12, 9, 19, 1))  # checking out live at the site
    out = client.post(f"/api/shifts/{sid}/checkout", data={"end": "2026-12-09T19:00", "set_by_worker": "false",
                                                           "lat": str(TUAS[0]), "lng": str(TUAS[1]),
                                                           "selfie": (io.BytesIO(PNG), "o.jpg")},
                      content_type="multipart/form-data", headers=h(t["rahim"])).get_json()
    assert out["end_selfie_path"].startswith("selfies/") and out["end_set_by"] == "device" and out["on_site"] is True
    assert out["end"] == "2026-12-09T19:00"
    monkeypatch.setattr(db, "now", lambda: NOW)
    added = client.post("/api/shifts/checkin", data={"lat": str(TUAS[0]), "lng": str(TUAS[1]), "taken_at": "2026-12-09T19:30"},
                        content_type="multipart/form-data", headers=h(t["rahim"])).get_json()["id"]
    late = client.post(f"/api/shifts/{added}/checkout", json={"end": "2026-12-09T21:04", "set_by_worker": True,
                                                              "reason": "battery", "note": "Phone died"},
                       headers=h(t["rahim"])).get_json()
    assert late["end_set_by"] == "worker" and late["reason"] == "battery" and late["end_note"] == "Phone died"
    assert client.get("/api/workers/3/verify", headers=h(t["rahim"])).get_json()["ok"] is True
    A = client.get("/api/team/alerts", headers=h(t["manager"])).get_json()
    assert any(a["kind"] == "added" and a["shift_id"] == added and a["p"]["reason"] == "battery" for a in A)


def test_raise_to_director_and_to_ngo(client, t):
    p = client.post("/api/payslips", data={"month": "2026-11", "photo": (io.BytesIO(PNG), "p.png")},
                    content_type="multipart/form-data", headers=h(t["rahim"])).get_json()
    msg = {"to": "director", "month": "2026-11", "owed": 1, "message": "November pay is short\nOT missing",
           "attachments": ["payslip", "shifts", "breakdown"], "lang": "bn"}
    assert client.post(f"/api/payslips/{p['id']}/raise", json=msg, headers=h(t["suresh"])).status_code == 403
    assert client.post(f"/api/payslips/{p['id']}/raise", json=msg, headers=h(t["manager"])).status_code == 403
    r = client.post(f"/api/payslips/{p['id']}/raise", json=msg, headers=h(t["rahim"]))
    assert r.status_code == 201 and r.get_json()["status"] == "waiting" and r.get_json()["reply_due"] == "2026-12-14"   # an older phone's "director": the Site Manager's 120 h
    B = client.get("/api/team/alerts?as=boss", headers=h(t["boss"])).get_json()
    pay = next(a for a in B if a["kind"] == "pay")
    assert pay["p"]["amount"] == 360.14  # the server's amount, not the one the app sent
    assert not any(a["kind"] == "pay" for a in client.get("/api/team/alerts", headers=h(t["manager"])).get_json())
    ngo = client.post(f"/api/payslips/{p['id']}/raise", json=dict(msg, to="caseworker", ngo="TWC2"), headers=h(t["rahim"]))
    assert ngo.status_code == 201 and ngo.get_json()["case_id"]
    cases = client.get("/api/cases", headers=h(t["twc2"])).get_json()
    assert [c["id"] for c in cases] == [ngo.get_json()["case_id"]] and cases[0]["total_owed"] == 360.14
    assert client.post(f"/api/payslips/{p['id']}/raise", json=dict(msg, to="caseworker"),
                       headers=h(t["rahim"])).status_code == 400  # which NGO?


def test_payslip_history_for_past_checks(client, t):
    rows = client.get("/api/workers/3/payslips", headers=h(t["rahim"])).get_json()
    assert [r["month"] for r in rows] == ["2026-07", "2026-08", "2026-09", "2026-10"]
    assert all(r["check"]["status"] == "underpaid" for r in rows)


def test_older_database_gets_site_lot_and_area():
    """A saksi.db made before lot and area existed gets both columns on first use."""
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(db.SCHEMA.replace("    lot       TEXT,                   -- land lot number, shown under the address (optional)\n", "")
                       .replace("    area      TEXT,                   -- planning area, e.g. Tuas, Punggol (optional)\n", ""))
    assert {"lot", "area"} & {r["name"] for r in conn.execute("PRAGMA table_info(sites)")} == set()
    db.migrate(conn)
    assert {"lot", "area"} <= {r["name"] for r in conn.execute("PRAGMA table_info(sites)")}
