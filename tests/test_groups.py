"""Groups of 10 (groups.py): the Site Manager (staff role 'director') sets up groups, Site Supervisors and
sites; a Site Supervisor (staff role 'manager') sees and acts on their own group only.

Seed: Sample Builders has 50 workers in Groups A-E of 10. Group A (Tan Wei Ming, M00012, Tuas Block C) is
Karim 2, Rahim 3, Suresh 4, Hossain 5 and workers 6-11; Group B (Muthu Rajan, M00013, also Tuas Block C) is 12-21.
"""
from test_team import NOW, client, h, t, verify, worker_signup  # noqa: F401  (pytest fixtures)

import db


def rahim_shift(client):
    return db.connect().execute("SELECT id FROM shifts WHERE worker_id=3 AND status='pending' ORDER BY start DESC LIMIT 1").fetchone()[0]


def hossain_shift(client):
    return db.connect().execute("SELECT id FROM shifts WHERE worker_id=5 AND end IS NOT NULL ORDER BY start DESC LIMIT 1").fetchone()[0]


def sup2(client):
    return verify(client, eno="M00013")["token"]


def test_supervisor_sees_only_own_group(client, t):
    m2 = sup2(client)
    L = client.get("/api/team/live", headers=h(m2)).get_json()
    assert {w["id"] for w in L["workers"]} == set(range(12, 22)) and L["site"]["name"] == "Tuas Block C"
    assert sorted(w["id"] for w in client.get("/api/workers", headers=h(m2)).get_json()) == list(range(12, 22))
    alerts = client.get("/api/team/alerts", headers=h(m2)).get_json()
    assert alerts and all(12 <= a["worker_id"] <= 21 for a in alerts)
    assert all(12 <= c["worker_id"] <= 21 for c in client.get("/api/team/to-confirm", headers=h(m2)).get_json())
    shifts = client.get("/api/shifts?date=2026-12-09", headers=h(m2)).get_json()
    assert shifts and {s["worker_id"] for s in shifts} <= set(range(12, 22))
    # Rahim is in Tan's group, not Muthu's: same employer, same site, still no access
    assert client.get("/api/team/workers/3", headers=h(m2)).status_code == 404
    assert client.get("/api/workers/3/shifts", headers=h(m2)).status_code == 403
    assert client.get("/api/workers/3", headers=h(m2)).status_code == 403
    assert client.post(f"/api/shifts/{hossain_shift(client)}/confirm", json={}, headers=h(m2)).status_code == 403
    assert client.post(f"/api/shifts/{hossain_shift(client)}/report", json={"manager_end": "2026-12-08T18:00",
                       "report": "x"}, headers=h(m2)).status_code == 403
    open_suresh = db.connect().execute("SELECT id FROM shifts WHERE worker_id=4 AND end IS NULL").fetchone()[0]
    assert client.post(f"/api/shifts/{open_suresh}/manager-checkout", json={"end": "2026-12-09T20:00", "reason": "forgot"},
                       headers=h(m2)).status_code == 403
    # Rahim's dispute is not Muthu's to see; Tan sees it; the Site Manager sees every one
    assert client.get("/api/disputes", headers=h(m2)).get_json() == []
    d = client.get("/api/disputes", headers=h(t["manager"])).get_json()
    assert len(d) == 1 and d[0]["manager_name"] == "Tan Wei Ming"
    assert client.get(f"/api/disputes/{d[0]['id']}", headers=h(m2)).status_code == 403
    assert len(client.get("/api/disputes", headers=h(t["boss"])).get_json()) == 1


def test_supervisor_acts_on_own_group(client, t):
    sid = hossain_shift(client)
    assert client.post(f"/api/shifts/{sid}/confirm", json={}, headers=h(t["manager"])).status_code == 200
    me = client.get("/api/team/summary?as=manager", headers=h(t["manager"])).get_json()["me"]
    assert me["name"] == "Tan Wei Ming" and me["groups"] == ["Group A"]
    G = client.get("/api/team/groups", headers=h(t["manager"])).get_json()
    assert [g["name"] for g in G["groups"]] == ["Group A"] and G["groups"][0]["size"] == 10
    assert G["unassigned"] == [] and G["supervisors"] == []  # nothing of the other groups


def test_only_site_manager_runs_groups(client, t):
    m = t["manager"]
    assert client.post("/api/team/groups", json={"name": "Z"}, headers=h(m)).status_code == 403
    assert client.put("/api/team/groups/1", json={"name": "Z"}, headers=h(m)).status_code == 403
    assert client.post("/api/team/groups/1/workers", json={"worker_id": 12}, headers=h(m)).status_code == 403
    assert client.post("/api/team/supervisors", json={"name": "Ng", "phone": "81234567"}, headers=h(m)).status_code == 403
    assert client.get("/api/team/overview", headers=h(m)).status_code == 403
    for path in ("/api/team/groups",):
        assert client.get(path, headers=h(t["rahim"])).status_code == 403
        assert client.get(path, headers=h(t["twc2"])).status_code == 403
        assert client.get(path).status_code == 401
    assert client.post("/api/team/supervisors", json={"name": "Ng", "phone": "81234567"},
                       headers=h(t["rahim"])).status_code == 403


def test_site_manager_sets_up_groups(client, t):
    b = t["boss"]
    G = client.get("/api/team/groups", headers=h(b)).get_json()
    assert [g["name"] for g in G["groups"]] == ["Group A", "Group B", "Group C", "Group D", "Group E"]
    assert [g["size"] for g in G["groups"]] == [10] * 5 and G["unassigned"] == [] and G["group_size"] == 10
    assert [s["name"] for s in G["supervisors"]] == ["Tan Wei Ming", "Muthu Rajan", "Aung Kyaw Min", "Chen Jian Hua", "Siti Rahmah"]
    assert G["groups"][0]["supervisor"]["employee_no"] == "M00012" and G["groups"][2]["site"]["name"] == "Punggol grass cutting"
    changi = [s["id"] for s in G["sites"] if s["name"] == "Changi depot"][0]

    # a new Site Supervisor: signs in with SBPL + the new employee number, or the username
    r = client.post("/api/team/supervisors", json={"name": "Ng Boon Huat", "phone": "8123 4567"}, headers=h(b))
    assert r.status_code == 201
    new = r.get_json()
    assert new["employee_no"] == "M00017" and new["username"] == "m00017" and new["company_code"] == "SBPL"
    assert client.post("/api/team/supervisors", json={"name": "Again", "phone": "81234567"}, headers=h(b)).status_code == 409
    assert client.post("/api/team/supervisors", json={"name": "X Y", "phone": "123"}, headers=h(b)).status_code == 400
    ng = verify(client, eno="M00017")
    assert ng["me"]["role"] == "manager" and ng["token"]
    assert client.post("/api/staff/login", json={"username": "m00017", "password": "test-staff-pw"}).status_code == 200
    assert client.get("/api/team/live", headers=h(ng["token"])).get_json()["workers"] == []  # no group yet

    # a new group for Ng at Changi; moving Rahim there moves his site and his supervisor
    assert client.post("/api/team/groups", json={"name": "Group F", "supervisor_id": 1, "site_id": 9999},
                       headers=h(b)).status_code == 400
    assert client.post("/api/team/groups", json={"name": "Group F", "supervisor_id": 9999, "site_id": changi},
                       headers=h(b)).status_code == 400
    gf = client.post("/api/team/groups", json={"name": "Group F", "supervisor_id": new["id"], "site_id": changi},
                     headers=h(b)).get_json()
    assert gf["supervisor"]["name"] == "Ng Boon Huat" and gf["site"]["name"] == "Changi depot" and gf["size"] == 0
    r = client.post(f"/api/team/groups/{gf['id']}/workers", json={"worker_id": 3}, headers=h(b))
    assert r.status_code == 200 and r.get_json()["group"]["size"] == 1
    assert client.post(f"/api/team/groups/{gf['id']}/workers", json={"worker_id": 1}, headers=h(b)).status_code == 404  # Murugan
    w = client.get("/api/workers/3", headers=h(t["rahim"])).get_json()
    assert w["site"] == "Changi depot" and w["site_info"]["name"] == "Changi depot"
    assert w["group"] == {"id": gf["id"], "name": "Group F", "supervisor": "Ng Boon Huat", "site": "Changi depot"}
    assert {x["id"] for x in client.get("/api/team/live", headers=h(ng["token"])).get_json()["workers"]} == {3}
    assert 3 not in {x["id"] for x in client.get("/api/team/live", headers=h(t["manager"])).get_json()["workers"]}
    assert client.get("/api/workers/3/shifts", headers=h(t["manager"])).status_code == 403
    assert client.get("/api/workers/3/shifts", headers=h(ng["token"])).status_code == 200

    # the whole group moves when its site changes; the overview counts it
    tengah = [s["id"] for s in G["sites"] if s["name"] == "Tengah Block 5"][0]
    e = client.put(f"/api/team/groups/{gf['id']}", json={"site_id": tengah}, headers=h(b)).get_json()
    assert e["site"]["name"] == "Tengah Block 5" and e["supervisor"]["name"] == "Ng Boon Huat"
    assert client.get("/api/workers/3", headers=h(t["rahim"])).get_json()["site"] == "Tengah Block 5"
    O = client.get("/api/team/overview", headers=h(b)).get_json()
    assert [g["workers"] for g in O["groups"]] == [9, 10, 10, 10, 10, 1] and O["supervisors_total"] == 6
    # the Site Manager can look at one group's screens with ?group=
    assert {x["id"] for x in client.get(f"/api/team/live?group={gf['id']}", headers=h(b)).get_json()["workers"]} == {3}
    assert client.get("/api/team/live?group=9999", headers=h(b)).status_code == 404


def test_worker_sees_their_supervisor(client, t):
    w = client.get("/api/workers/3", headers=h(t["rahim"])).get_json()
    assert w["group"]["supervisor"] == "Tan Wei Ming" and w["group"]["name"] == "Group A"
    assert w["group"]["site"] == "Tuas Block C"


def test_disputes_go_to_site_manager(client, t):
    d = client.get("/api/disputes", headers=h(t["manager"])).get_json()[0]
    assert client.post(f"/api/disputes/{d['id']}/decision", json={"side": "worker"},
                       headers=h(t["manager"])).status_code == 403
    assert client.post(f"/api/disputes/{d['id']}/decision", json={"side": "worker"},
                       headers=h(t["boss"])).status_code == 200


def test_rahim_totals_unchanged(client, t):
    import rules
    conn = db.connect()
    shifts = db.worker_shifts(conn, 3)
    nov = [s for s in shifts if s["start"].startswith("2026-11")]
    import seed
    check = rules.check_pay(nov, seed.rahim_figures("2026-11"), 1000.0, db.week_before(conn, 3, "2026-11"))
    assert round(check["owed_total"], 2) == 360.14 and len(shifts) == 141
