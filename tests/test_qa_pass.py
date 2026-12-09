"""Full test pass, 9 Dec 2026: privacy of the company side and bad input.

The worker app promises that the Site Supervisor and Site Manager never hear or read a voice note, never
see a worker's exact position and never see pay (guard.company_view). Rahim's seeded dispute shift has a
voice note ("Told to finish the slab pour...").
"""
from test_team import NOW, client, h, t, verify, worker_signup  # noqa: F401  (pytest fixtures)

import db

HIDDEN = ("note_text", "note_facts", "start_voice_path", "end_voice_path", "lat", "lng", "end_lat", "end_lng")


def dispute_shift(client):
    return db.connect().execute("SELECT shift_id FROM disputes ORDER BY id LIMIT 1").fetchone()[0]


def test_company_never_gets_voice_notes_positions_or_pay(client, t):
    sid = dispute_shift(client)
    # the worker and the caseworker still see the voice note and position
    mine = client.get(f"/api/shifts/{sid}", headers=h(t["rahim"])).get_json()
    assert mine["note_text"] and mine["lat"] is not None
    for who in ("manager", "boss"):
        sh = client.get(f"/api/shifts/{sid}", headers=h(t[who])).get_json()
        assert sh["id"] == sid and all(sh[k] is None for k in HIDDEN), who
        assert sh["start"] and sh["proof_in"] in ("selfie", "voice", None)  # times and proof kind stay
        d = client.get("/api/disputes", headers=h(t[who])).get_json()[0]
        assert all(d["shift"][k] is None for k in HIDDEN) and d["worker"]["basic_salary"] is None
        assert d["checkout_m"] is not None  # the distance is worked out on the server, before blanking
        shifts = client.get("/api/workers/3/shifts", headers=h(t[who])).get_json()
        assert shifts and all(s.get(k) is None for s in shifts for k in HIDDEN)
        assert client.get("/api/workers/3", headers=h(t[who])).get_json()["basic_salary"] is None
        assert all(w["basic_salary"] is None for w in client.get("/api/workers", headers=h(t[who])).get_json())
        day = client.get("/api/shifts?date=2026-12-09", headers=h(t[who])).get_json()
        assert day and all(s.get(k) is None for s in day for k in HIDDEN)
    # sites keep their own map position
    sites = client.get("/api/team/sites", headers=h(t["boss"])).get_json()
    sites = sites.get("sites", sites) if isinstance(sites, dict) else sites
    assert all(s["lat"] is not None for s in sites)


def test_odd_field_types_are_400_not_500(client, t):
    sid = dispute_shift(client)
    did = db.connect().execute("SELECT id FROM disputes ORDER BY id LIMIT 1").fetchone()[0]
    r = client.post(f"/api/disputes/{did}/decision", json={"side": ["worker"]}, headers=h(t["boss"]))
    assert r.status_code == 400
    r = client.post(f"/api/disputes/{did}/decide", json={"decision": {"x": 1}}, headers=h(t["boss"]))
    assert r.status_code == 400
    r = client.post(f"/api/shifts/{sid}/coworker", json={"decision": {"x": 1}}, headers=h(t["suresh"]))
    assert r.status_code < 500
    r = client.post("/api/payslips", json={"month": "0000-00", "payment_method": "cash"}, headers=h(t["rahim"]))
    assert r.status_code == 400
    r = client.post("/api/payslips", json={"month": ["2026-11"], "payment_method": "cash"}, headers=h(t["rahim"]))
    assert r.status_code == 400


def test_caseworker_gets_only_what_the_worker_shared(client, t):
    sid = dispute_shift(client)
    r = client.post("/api/cases", json={"worker_id": 3, "ngo": "TWC2", "shared": ["shifts"]}, headers=h(t["rahim"]))
    assert r.status_code == 201
    cw = h(t["twc2"])
    # payslips and the pay check were not ticked
    assert client.get("/api/workers/3/payslips", headers=cw).status_code == 403
    pid = db.connect().execute("SELECT id FROM payslips WHERE worker_id=3 LIMIT 1").fetchone()[0]
    assert client.get(f"/api/payslips/{pid}", headers=cw).status_code == 403
    assert client.get("/api/workers/3/salary", headers=cw).status_code == 403
    # shifts were shared, but not the voice notes in them
    sh = client.get(f"/api/shifts/{sid}", headers=cw).get_json()
    assert sh["start"] and all(sh[k] is None for k in ("note_text", "note_facts", "start_voice_path", "end_voice_path"))
    assert all(s["note_text"] is None for s in client.get("/api/workers/3/shifts", headers=cw).get_json())
    assert client.get(f"/api/cases/{r.get_json()['id']}", headers=cw).status_code == 200
    # a second case that shares everything opens it all up
    assert client.post("/api/cases", json={"worker_id": 3, "ngo": "TWC2"}, headers=h(t["rahim"])).status_code == 201
    assert client.get("/api/workers/3/payslips", headers=cw).status_code == 200
    assert client.get(f"/api/shifts/{sid}", headers=cw).get_json()["note_text"]


def test_caseworker_shifts_need_shifts_shared(client, t):
    r = client.post("/api/cases", json={"worker_id": 3, "ngo": "TWC2", "shared": ["payslips"]}, headers=h(t["rahim"]))
    assert r.status_code == 201
    cw = h(t["twc2"])
    assert client.get("/api/workers/3/shifts", headers=cw).status_code == 403
    assert client.get(f"/api/shifts/{dispute_shift(client)}", headers=cw).status_code == 403
    assert client.get("/api/workers/3/payslips", headers=cw).status_code == 200


def test_gps_must_be_a_real_position(client, t):
    for bad in ({"lat": "nan", "lng": "nan"}, {"lat": "inf", "lng": 103.6}, {"lat": 95, "lng": 103.6}, {"lat": 1.3, "lng": 200}):
        assert client.post("/api/shifts/checkin", json=bad, headers=h(t["rahim"])).status_code == 400, bad
    # nothing was opened by the refused tries
    assert db.connect().execute("SELECT COUNT(*) FROM shifts WHERE worker_id=3 AND end IS NULL").fetchone()[0] == 0
    corners = [[1.32, 103.64], [1.32, 103.65], ["nan", 103.65]]
    r = client.post("/api/team/sites", json={"name": "X", "lat": 1.32, "lng": 103.64, "shape": "polygon",
                                             "boundary": corners}, headers=h(t["boss"]))
    assert r.status_code == 400


def test_dispute_says_if_checkout_was_on_site(client, t):
    d = client.get("/api/disputes", headers=h(t["boss"])).get_json()[0]
    assert d["checkout_on_site"] is True and d["checkout_m"] < 300


def test_group_names_are_unique(client, t):
    b = h(t["boss"])
    r = client.post("/api/team/groups", json={"name": "group a", "supervisor_id": None}, headers=b)
    assert r.status_code == 409 and r.get_json()["error"] == "name_taken"
    gid = db.connect().execute("SELECT id FROM work_groups WHERE name='Group A'").fetchone()[0]
    assert client.put(f"/api/team/groups/{gid}", json={"name": "Group A"}, headers=b).status_code == 200  # own name
    assert client.put(f"/api/team/groups/{gid}", json={"name": "Group B"}, headers=b).status_code == 409


def test_gzip_and_redaction_together(client, t):
    import gzip as gz
    import json as js
    r = client.get("/static/i18n/en.json", headers={"Accept-Encoding": "gzip, br"})
    assert r.status_code == 200 and r.headers["Content-Encoding"] == "gzip"
    assert "tm_help_title" in js.loads(gz.decompress(r.data))
    sid = dispute_shift(client)
    r = client.get(f"/api/shifts/{sid}", headers={**h(t["boss"]), "Accept-Encoding": "gzip"})
    sh = js.loads(gz.decompress(r.data)) if r.headers.get("Content-Encoding") == "gzip" else r.get_json()
    assert sh["note_text"] is None and sh["lat"] is None
    assert client.get("/static/i18n/en.json").headers.get("Content-Encoding") is None  # no gzip unless asked
