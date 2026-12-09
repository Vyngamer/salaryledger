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


def site_id(client, b, name):
    return [s["id"] for s in client.get("/api/team/sites", headers=h(b)).get_json()["sites"] if s["name"] == name][0]


def test_deploy_supervisor_moves_whole_group(client, t):
    """The Site Manager deploys only the Site Supervisor; their group of 10 goes to the same site."""
    b = t["boss"]
    punggol = site_id(client, b, "Punggol grass cutting")
    r = client.post("/api/team/supervisors/12/deploy", json={"site_id": punggol}, headers=h(b))
    assert r.status_code == 404  # 12 is not a supervisor's staff id
    tan = [s for s in client.get("/api/team/groups", headers=h(b)).get_json()["supervisors"] if s["name"] == "Tan Wei Ming"][0]
    assert tan["site"]["name"] == "Tuas Block C"
    r = client.post(f"/api/team/supervisors/{tan['id']}/deploy", json={"site_id": punggol}, headers=h(b))
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    assert out["workers_moved"] == 10 and out["site"]["name"] == "Punggol grass cutting"
    conn = db.connect()
    ids = [i for (i,) in conn.execute("SELECT w.id FROM workers w JOIN work_groups g ON g.id=w.group_id "
                                      "WHERE g.supervisor_id=?", (tan["id"],))]
    assert sorted(ids) == [2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
    for wid in ids:
        assert conn.execute("SELECT site FROM workers WHERE id=?", (wid,)).fetchone()[0] == "Punggol grass cutting"
        assert [s for (s,) in conn.execute("SELECT site_id FROM site_workers WHERE worker_id=?", (wid,))] == [punggol]
        assert conn.execute("SELECT site FROM staff_list WHERE worker_id=?", (wid,)).fetchone()[0] in (None, "Punggol grass cutting")
    assert conn.execute("SELECT site FROM staff_list WHERE staff_id=?", (tan["id"],)).fetchone()[0] == "Punggol grass cutting"
    # what everyone sees afterwards
    assert client.get("/api/workers/3", headers=h(t["rahim"])).get_json()["group"]["site"] == "Punggol grass cutting"
    assert client.get("/api/team/live", headers=h(t["manager"])).get_json()["site"]["name"] == "Punggol grass cutting"
    G = client.get("/api/team/groups", headers=h(b)).get_json()
    assert G["groups"][0]["site"]["name"] == "Punggol grass cutting" and G["groups"][1]["site"]["name"] == "Tuas Block C"
    S = client.get("/api/team/sites", headers=h(b)).get_json()
    pg = [s for s in S["sites"] if s["id"] == punggol][0]
    assert "Tan Wei Ming" in [x["name"] for x in pg["supervisors"]]
    assert set(ids) <= set(pg["workers"])
    tuas = [s for s in S["sites"] if s["name"] == "Tuas Block C"][0]
    assert not set(ids) & set(tuas["workers"]) and "Tan Wei Ming" not in [x["name"] for x in tuas["supervisors"]]
    # Group B (Muthu) did not move
    assert client.get("/api/team/live", headers=h(sup2(client))).get_json()["site"]["name"] == "Tuas Block C"


def test_deploy_is_site_manager_only_and_checked(client, t):
    b = t["boss"]
    punggol = site_id(client, b, "Punggol grass cutting")
    tan = [s for s in client.get("/api/team/groups", headers=h(b)).get_json()["supervisors"] if s["name"] == "Tan Wei Ming"][0]
    url = f"/api/team/supervisors/{tan['id']}/deploy"
    for tok in (t["manager"], sup2(client), t["rahim"], t["twc2"]):
        assert client.post(url, json={"site_id": punggol}, headers=h(tok)).status_code == 403
    assert client.post(url, json={"site_id": punggol}).status_code == 401
    assert client.post(url, json={}, headers=h(b)).status_code == 400
    assert client.post(url, json={"site_id": 9999}, headers=h(b)).status_code == 400
    assert client.post("/api/team/supervisors/9999/deploy", json={"site_id": punggol}, headers=h(b)).status_code == 404
    # a supervisor with no group yet cannot be deployed
    new = client.post("/api/team/supervisors", json={"name": "Ng Boon Huat", "phone": "81234567"}, headers=h(b)).get_json()
    r = client.post(f"/api/team/supervisors/{new['id']}/deploy", json={"site_id": punggol}, headers=h(b))
    assert r.status_code == 409
    # nothing moved after all the refusals
    assert client.get("/api/workers/3", headers=h(t["rahim"])).get_json()["site"] == "Tuas Block C"
    # only the Site Manager adds or edits sites
    site = {"name": "Jurong pier", "address": "Jurong Pier Rd", "lat": 1.3, "lng": 103.7, "radius_m": 150}
    for tok in (t["manager"], t["rahim"], t["twc2"]):
        assert client.post("/api/team/sites", json=site, headers=h(tok)).status_code == 403
        assert client.put(f"/api/team/sites/{punggol}", json={"name": "X"}, headers=h(tok)).status_code == 403
        assert client.post(f"/api/team/sites/{punggol}/day-pass", json={"worker_id": 3}, headers=h(tok)).status_code == 403
    assert client.post("/api/team/sites", json=site, headers=h(b)).status_code in (200, 201)


def test_new_group_follows_its_supervisor(client, t):
    """A group given to a supervisor goes where that supervisor is deployed."""
    b = t["boss"]
    sups = client.get("/api/team/groups", headers=h(b)).get_json()["supervisors"]
    tan = [s for s in sups if s["name"] == "Tan Wei Ming"][0]
    g = client.post("/api/team/groups", json={"name": "Group F", "supervisor_id": tan["id"]}, headers=h(b)).get_json()
    assert g["site"]["name"] == "Tuas Block C"
    changi = site_id(client, b, "Changi depot")
    assert client.post(f"/api/team/supervisors/{tan['id']}/deploy", json={"site_id": changi}, headers=h(b)).get_json()["workers_moved"] == 10
    G = client.get("/api/team/groups", headers=h(b)).get_json()
    assert {x["site"]["name"] for x in G["groups"] if x["supervisor"] and x["supervisor"]["id"] == tan["id"]} == {"Changi depot"}
