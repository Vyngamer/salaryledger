"""Site Manager assigns workers and Site Supervisors (groups.py), safety lessons (safety.py) and the
Singapore laws page (laws.py). Sign-in on, as in production. Seed layout: Group A (Tan, M00012) has
workers 2-11 at Tuas Block C, Group B (Muthu, M00013) workers 12-21; worker 1 (Murugan) is another employer.
"""
import db
import safety
from test_team import client, h, t, verify, worker_signup  # noqa: F401


def groups(client, tok):
    return client.get("/api/team/groups", headers=h(tok)).get_json()


def group_id(client, tok, name):
    return next(g["id"] for g in groups(client, tok)["groups"] if g["name"] == name)


def sup_id(client, tok, eno):
    return next(s["id"] for s in groups(client, tok)["supervisors"] if s["employee_no"] == eno)


# --- assigning workers and Site Supervisors ---------------------------------------------------------

def test_assign_worker_to_group_supervisor_or_none(client, t):
    b = t["boss"]
    gb = group_id(client, b, "Group B")
    r = client.post("/api/team/workers/3/assign", json={"group_id": gb}, headers=h(b))
    assert r.status_code == 200, r.get_json()
    out = r.get_json()
    assert out["group"]["id"] == gb and out["supervisor"]["employee_no"] == "M00013"
    assert any(w["id"] == 3 for w in out["group"]["workers"])
    conn = db.connect()
    assert conn.execute("SELECT group_id FROM workers WHERE id=3").fetchone()[0] == gb
    # Group B's supervisor now sees Rahim; Group A's no longer does
    sup2 = verify(client, eno="M00013")["token"]
    assert client.get("/api/workers/3", headers=h(sup2)).status_code == 200
    assert client.get("/api/workers/3", headers=h(t["manager"])).status_code == 403

    # by Site Supervisor: back to Tan's group
    tan = sup_id(client, b, "M00012")
    r = client.post("/api/team/workers/3/assign", json={"supervisor_id": tan}, headers=h(b))
    assert r.status_code == 200 and r.get_json()["supervisor"]["id"] == tan
    assert client.get("/api/workers/3", headers=h(t["manager"])).status_code == 200

    # no group: out of every group, keeps the site, nobody supervises them
    r = client.post("/api/team/workers/3/assign", json={"group_id": None}, headers=h(b))
    assert r.status_code == 200 and r.get_json()["group"] is None
    assert conn.execute("SELECT group_id FROM workers WHERE id=3").fetchone()[0] is None
    assert conn.execute("SELECT COUNT(*) FROM site_workers WHERE worker_id=3").fetchone()[0] == 1
    assert any(w["id"] == 3 for w in groups(client, b)["unassigned"])
    assert client.get("/api/workers/3", headers=h(t["manager"])).status_code == 403


def test_assign_to_supervisor_with_several_groups_uses_the_smallest(client, t):
    b = t["boss"]
    tan = sup_id(client, b, "M00012")
    r = client.post("/api/team/groups", json={"name": "Group F", "supervisor_id": tan}, headers=h(b))
    assert r.status_code == 201
    gf = r.get_json()["id"]
    r = client.post("/api/team/workers/12/assign", json={"supervisor_id": tan}, headers=h(b))
    assert r.status_code == 200 and r.get_json()["group"]["id"] == gf   # Group F is empty, Group A has 10


def test_assign_checks_input_and_employer(client, t):
    b = t["boss"]
    post = lambda wid, data: client.post(f"/api/team/workers/{wid}/assign", json=data, headers=h(b))  # noqa: E731
    assert post(3, {}).status_code == 400
    assert post(3, {"group_id": "x"}).status_code == 400
    assert post(3, {"group_id": 9999}).status_code == 404
    assert post(3, {"supervisor_id": "x"}).status_code == 400
    assert post(3, {"supervisor_id": 9999}).status_code == 400
    assert post(1, {"group_id": None}).status_code == 404            # another company's worker
    assert post(9999, {"group_id": None}).status_code == 404
    # a Site Supervisor with no group yet
    r = client.post("/api/team/supervisors", json={"name": "New Sup", "phone": "+6581112222"}, headers=h(b))
    assert r.status_code == 201
    r = post(3, {"supervisor_id": r.get_json()["id"]})
    assert r.status_code == 409 and r.get_json()["error"] == "no_group"


def test_only_the_site_manager_assigns(client, t):
    for who in ("manager", "rahim", "twc2"):
        r = client.post("/api/team/workers/3/assign", json={"group_id": None}, headers=h(t[who]))
        assert r.status_code == 403, who
    assert client.post("/api/team/workers/3/assign", json={"group_id": None}).status_code == 401


def test_move_worker_updates_staff_list_site(client, t):
    b = t["boss"]
    conn = db.connect()
    gc = group_id(client, b, "Group C")
    site = conn.execute("SELECT s.name FROM work_groups gr JOIN sites s ON s.id=gr.site_id WHERE gr.id=?", (gc,)).fetchone()[0]
    assert client.post(f"/api/team/groups/{gc}/workers", json={"worker_id": 3}, headers=h(b)).status_code == 200
    assert conn.execute("SELECT site FROM staff_list WHERE worker_id=3").fetchone()[0] == site
    assert conn.execute("SELECT site FROM workers WHERE id=3").fetchone()[0] == site


def test_change_a_groups_supervisor(client, t):
    b = t["boss"]
    ga = group_id(client, b, "Group A")
    muthu = sup_id(client, b, "M00013")
    r = client.put(f"/api/team/groups/{ga}", json={"supervisor_id": muthu}, headers=h(b))
    assert r.status_code == 200 and r.get_json()["supervisor"]["id"] == muthu
    sup2 = verify(client, eno="M00013")["token"]
    assert client.get("/api/workers/3", headers=h(sup2)).status_code == 200        # Muthu runs Group A now
    assert client.get("/api/workers/3", headers=h(t["manager"])).status_code == 403  # Tan has no group left
    assert groups(client, t["manager"])["groups"] == []
    r = client.put(f"/api/team/groups/{ga}", json={"supervisor_id": None}, headers=h(b))
    assert r.status_code == 200 and r.get_json()["supervisor"] is None


# --- safety lessons -------------------------------------------------------------------------------

def test_lessons_in_every_language_without_answers(client, t):
    for lang in ("en", "bn", "ta", "my", "zh"):
        r = client.get(f"/api/safety?lang={lang}", headers=h(t["rahim"]))
        assert r.status_code == 200
        d = r.get_json()
        assert d["lang"] == lang and [x["id"] for x in d["lessons"]] == safety.LESSON_IDS
        assert len(d["courses"]) == 7
        for x in d["lessons"]:
            assert x["title"] and len(x["points"]) == 5 and len(x["quiz"]) == 3
            assert all(set(q) == {"q", "options"} for q in x["quiz"])   # the answers never leave the server
    assert client.get("/api/safety?lang=xx", headers=h(t["rahim"])).get_json()["lang"] == "en"
    rahim = client.get("/api/safety", headers=h(t["rahim"])).get_json()   # rebar worker
    assert {x["id"] for x in rahim["lessons"] if x["for_you"]} == {"crane", "height"}
    assert client.get("/api/safety").status_code == 401
    assert client.get("/api/safety", headers=h(t["manager"])).status_code == 200


def test_quiz_is_graded_on_the_server(client, t):
    r = h(t["rahim"])
    before = client.get("/api/workers/3/safety", headers=r).get_json()
    assert {d["lesson"] for d in before["done"]} == {"basics", "crane"}   # seeded
    wrong = client.post("/api/workers/3/safety", json={"lesson": "heat", "answers": [0, 0, 0]}, headers=r).get_json()
    assert wrong["passed"] is False and wrong["wrong"] == [0, 2] and wrong["passed_at"] is None
    ok = client.post("/api/workers/3/safety", json={"lesson": "heat", "answers": safety.ANSWERS["heat"]}, headers=r)
    assert ok.status_code == 200 and ok.get_json()["passed"] is True and ok.get_json()["correct"] == 3
    first = ok.get_json()["passed_at"]
    again = client.post("/api/workers/3/safety", json={"lesson": "heat", "answers": safety.ANSWERS["heat"]}, headers=r)
    assert again.get_json()["passed_at"] == first                      # the first pass is kept
    after = client.get("/api/workers/3/safety", headers=r).get_json()
    assert {d["lesson"] for d in after["done"]} == {"basics", "crane", "heat"} and after["total"] == 5


def test_quiz_input_is_checked(client, t):
    r = h(t["rahim"])
    for data in ({"lesson": "nope", "answers": [0, 0, 0]}, {"lesson": "heat"}, {"lesson": "heat", "answers": [0, 0]},
                 {"lesson": "heat", "answers": [0, 0, 3]}, {"lesson": "heat", "answers": [0, 0, "1"]},
                 {"lesson": "heat", "answers": [True, 0, 0]}, {"lesson": ["heat"], "answers": [0, 0, 0]}):
        assert client.post("/api/workers/3/safety", json=data, headers=r).status_code == 400, data


def test_who_may_see_and_answer_safety(client, t):
    ok = {"lesson": "heat", "answers": safety.ANSWERS["heat"]}
    assert client.post("/api/workers/3/safety", json=ok, headers=h(t["suresh"])).status_code == 403
    assert client.post("/api/workers/3/safety", json=ok, headers=h(t["manager"])).status_code == 403
    assert client.get("/api/workers/3/safety", headers=h(t["suresh"])).status_code == 403
    assert client.get("/api/workers/3/safety", headers=h(t["manager"])).status_code == 200   # Group A's supervisor
    assert client.get("/api/workers/3/safety", headers=h(t["boss"])).status_code == 200
    assert client.get("/api/workers/3/safety", headers=h(t["twc2"])).status_code == 403
    sup2 = verify(client, eno="M00013")["token"]
    assert client.get("/api/workers/3/safety", headers=h(sup2)).status_code == 403          # not their group
    assert client.get("/api/workers/1/safety", headers=h(t["boss"])).status_code == 403     # another employer


def test_team_safety_follows_the_group(client, t):
    tan = client.get("/api/team/safety", headers=h(t["manager"])).get_json()
    assert {w["id"] for w in tan["workers"]} == set(range(2, 12))
    karim = next(w for w in tan["workers"] if w["id"] == 2)
    assert karim["count"] == 5 and karim["total"] == 5
    assert len(tan["lessons"]) == 5
    boss = client.get("/api/team/safety", headers=h(t["boss"])).get_json()
    assert len(boss["workers"]) == 50 and 1 not in {w["id"] for w in boss["workers"]}
    gb = group_id(client, t["boss"], "Group B")
    one = client.get(f"/api/team/safety?group={gb}", headers=h(t["boss"])).get_json()
    assert {w["id"] for w in one["workers"]} == set(range(12, 22))
    for who in ("rahim", "twc2"):
        assert client.get("/api/team/safety", headers=h(t[who])).status_code == 403
    # nothing private in the team answer
    assert all(set(w) == {"id", "name", "employee_no", "trade", "group", "done", "count", "total", "for_you"}
               for w in boss["workers"])


# --- Singapore laws page --------------------------------------------------------------------------

def test_laws_page_is_public_in_five_languages(client):
    for lang, word in (("en", "10.30pm"), ("bn", "10:30"), ("ta", "10.30"), ("my", "10:30"), ("zh", "10:30")):
        r = client.get(f"/laws?lang={lang}")
        assert r.status_code == 200 and r.mimetype == "text/html"
        page = r.get_data(as_text=True)
        assert word in page and f'href="/rights?lang={lang}"' in page
    assert "Singapore laws for daily life" in client.get("/laws?lang=xx").get_data(as_text=True)
