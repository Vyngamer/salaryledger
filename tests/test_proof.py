"""Public verify page, case seals, daily anchors, the tamper demo and the case access log (proof.py)."""
import db
import proof
from test_team import client, h, t  # noqa: F401  (fixtures)


def share(client, t, ngo="TWC2"):
    r = client.post("/api/cases", json={"worker_id": 3, "ngo": ngo}, headers=h(t["rahim"]))
    assert r.status_code == 201, r.get_json()
    return r.get_json()


def test_shared_case_gets_a_verify_code_and_fingerprint(client, t):
    c = share(client, t)
    v = c["verify"]
    assert len(v["code"]) == 14 and v["code"].count("-") == 2
    assert len(v["fingerprint"].replace(" ", "")) == 32 and v["anchor"]["root"]
    page = client.get(f"/api/cases/{c['id']}/export?token={t['twc2']}").get_data(as_text=True)
    assert v["code"] in page and "/verify/" + v["code"] in page
    assert "Not legal advice" in page and "estimate" in page
    assert "How this is worked out" in page and "DEMO DATA" in page
    assert "Employment Act Part 4" in page and "covered by Part 4" in page


def test_verify_page_is_public_and_intact(client, t):
    code = share(client, t)["verify"]["code"]
    r = client.get(f"/api/verify/{code}")                 # no sign-in
    j = r.get_json()
    assert r.status_code == 200 and j["status"] == "intact" and all(c["ok"] for c in j["checks"])
    assert j["worker_initials"] == "R. H." or j["worker_initials"].startswith("R.")
    assert "Rahim" not in r.get_data(as_text=True)          # no names on the public page
    html = client.get(f"/verify/{code.lower().replace('-', '')}").get_data(as_text=True)  # code typed loosely
    assert "Intact" in html
    assert client.get("/verify?code=AAAA-BBBB-CCCC").status_code == 200
    assert client.get("/api/verify/AAAA-BBBB-CCCC").status_code == 404


def test_tamper_demo_breaks_then_restores(client, t):
    code = share(client, t)["verify"]["code"]
    conn = db.connect()
    info = proof.tamper(conn, 3)
    j = client.get(f"/api/verify/{code}").get_json()
    assert j["status"] == "broken"
    assert any(b["date"] == info["end"][:10] for b in j["broken"])
    assert "Changed" in client.get(f"/verify/{code}").get_data(as_text=True)
    proof.restore(conn)
    assert client.get(f"/api/verify/{code}").get_json()["status"] == "intact"


def test_edited_case_file_is_caught(client, t):
    c = share(client, t)
    conn = db.connect()
    import json
    summary = json.loads(conn.execute("SELECT summary FROM cases WHERE id=?", (c["id"],)).fetchone()[0])
    summary["total_owed"] = round(summary["total_owed"] - 100, 2)      # someone lowers the amount owed
    conn.execute("UPDATE cases SET summary=? WHERE id=?", (json.dumps(summary), c["id"]))
    conn.commit()
    j = client.get(f"/api/verify/{c['verify']['code']}").get_json()
    assert j["status"] == "broken" and not j["checks"][0]["ok"]


def test_rewritten_chain_breaks_the_anchor(client, t):
    """Even a fully re-sealed (rewritten) chain no longer matches the daily fingerprint printed on copies."""
    code = share(client, t)["verify"]["code"]
    conn = db.connect()
    last = conn.execute("SELECT id, prev_hash FROM shifts WHERE worker_id=3 AND hash IS NOT NULL "
                        "ORDER BY seal_seq DESC LIMIT 1").fetchone()
    conn.execute("UPDATE shifts SET end=datetime(end, '-2 hours') WHERE id=?", (last["id"],))
    row = conn.execute("SELECT * FROM shifts WHERE id=?", (last["id"],)).fetchone()
    conn.execute("UPDATE shifts SET hash=? WHERE id=?", (db.compute_hash(last["prev_hash"], db.row_dict(row)), last["id"]))
    conn.commit()
    j = client.get(f"/api/verify/{code}").get_json()
    labels = {c["label"]: c["ok"] for c in j["checks"]}
    assert j["status"] == "broken"
    assert any(not ok for label, ok in labels.items() if "daily fingerprint" in label)


def test_withdrawn_case_shows_no_details(client, t):
    c = share(client, t)
    client.post(f"/api/cases/{c['id']}/withdraw", headers=h(t["rahim"]))
    j = client.get(f"/api/verify/{c['verify']['code']}").get_json()
    assert j["status"] == "withdrawn" and "checks" not in j


def test_access_log_shows_who_opened_the_case(client, t):
    c = share(client, t)
    client.get(f"/api/cases/{c['id']}", headers=h(t["twc2"]))
    client.get(f"/api/cases/{c['id']}/export?token={t['twc2']}")
    client.get(f"/api/verify/{c['verify']['code']}")      # JSON check: not logged
    client.get(f"/verify/{c['verify']['code']}")          # page view: logged
    client.get(f"/api/cases/{c['id']}", headers=h(t["rahim"]))  # the worker's own view: not logged
    log = client.get(f"/api/cases/{c['id']}/access", headers=h(t["rahim"])).get_json()
    actions = [(e["who"].split(" (")[0] != "", e["action"]) for e in log]
    assert [a for _, a in actions] == ["verified", "downloaded the summary", "opened"]
    assert "TWC2" in log[-1]["who"]
    assert client.get(f"/api/cases/{c['id']}/access", headers=h(t["twc2"])).status_code == 403
    assert "access_log" in client.get(f"/api/cases/{c['id']}", headers=h(t["rahim"])).get_json()
    assert "access_log" not in client.get(f"/api/cases/{c['id']}", headers=h(t["twc2"])).get_json()


def test_anchor_reused_until_chain_moves(client, t):
    conn = db.connect()
    a1 = proof.anchor(conn)
    a2 = proof.anchor(conn)
    assert a1["id"] == a2["id"] and proof.check_anchor(conn, conn.execute(
        "SELECT * FROM anchors WHERE id=?", (a1["id"],)).fetchone())[0]


def test_daily_fingerprint_gets_a_timestamp_when_configured(client, t, monkeypatch):
    import config
    monkeypatch.setattr(config, "ANCHOR_TSA_URL", "http://tsa.test")
    monkeypatch.setattr(proof, "tsa_stamp", lambda root: {"tsa": "tsa.test", "token": "AAEC", "time": "Dec  9 01:00:00 2026 GMT"})
    code = share(client, t)["verify"]["code"]
    j = client.get(f"/api/verify/{code}").get_json()
    assert any("timestamped by tsa.test" in c["label"] for c in j["checks"])
    r = client.get(f"/verify/{code}/timestamp.tsr")
    assert r.status_code == 200 and r.data == b"\x00\x01\x02"


def test_rights_page_is_public_in_five_languages(client):
    for lang, word in (("en", "6536 2692"), ("bn", "অধিকার"), ("ta", "உரிமை"), ("my", "အခွင့်အရေး"), ("zh", "权利")):
        page = client.get(f"/rights?lang={lang}").get_data(as_text=True)
        assert word in page and "tel:+6565362692" in page, lang
    assert "7 days" in client.get("/rights?lang=xx").get_data(as_text=True)   # unknown language: English
