"""Pay claims (claims.py): Site Supervisor 48 h -> Site Manager 120 h -> unsuccessful, notifications and web push.
Clock fixed at Wed 9 Dec 2026, 21:05 (test_team.py); time moves by patching db.now. Rahim (3) is in Group A
(Tan Wei Ming, M00012); Group B's supervisor is Muthu (M00013)."""
import io
import json
from datetime import datetime, timedelta

import pytest

import config
import db
import notify
import seed
from test_team import NOW, PNG, client as _client, h, t, verify  # noqa: F401  (fixtures)

MSG = {"message": "November pay is short", "attachments": ["payslip", "shifts", "breakdown"], "lang": "bn"}


@pytest.fixture()
def client(_client, monkeypatch):
    seed.main(full=True)  # Rahim's November payslip (with photo) is checked
    return _client


def clock(monkeypatch, hours):
    monkeypatch.setattr(db, "now", lambda: NOW + timedelta(hours=hours))


def nov_payslip():
    return db.connect().execute("SELECT id FROM payslips WHERE worker_id=3 AND month='2026-11' ORDER BY id DESC").fetchone()[0]


def send(client, t, **extra):
    r = client.post(f"/api/payslips/{nov_payslip()}/raise", json={**MSG, "to": "supervisor", **extra}, headers=h(t["rahim"]))
    return r


def claim(client, tok, rid):
    return client.get(f"/api/claims/{rid}", headers=h(tok))


def answer(client, tok, rid, **data):
    return client.post(f"/api/claims/{rid}/answer", json=data, headers=h(tok))


def test_claim_goes_to_the_workers_supervisor_with_48h(client, t):
    r = send(client, t)
    assert r.status_code == 201, r.get_json()
    d = r.get_json()
    assert d["stage"] == "supervisor" and d["supervisor_due"] == "2026-12-11T21:05" and d["manager_due"] is None
    tan = client.get("/api/claims", headers=h(t["manager"])).get_json()
    assert [c["id"] for c in tan] == [d["raise_id"]] and tan[0]["hours_left"] == 48 and tan[0]["owed"] == 360.14
    c = claim(client, t["rahim"], d["raise_id"]).get_json()
    assert c["supervisor"]["name"] == "Tan Wei Ming" and c["supervisor_due"] == "2026-12-11T21:05"
    assert client.get("/api/claims", headers=h(t["boss"])).get_json() == []   # not the Site Manager's yet


def test_no_supervisor_starts_at_site_manager_with_120h(client, t):
    db.connect().execute("UPDATE workers SET group_id=NULL WHERE id=3")
    d = send(client, t).get_json()
    assert d["stage"] == "manager" and d["manager_due"] == "2026-12-14T21:05"
    assert [c["id"] for c in client.get("/api/claims", headers=h(t["boss"])).get_json()] == [d["raise_id"]]


def test_supervisor_timeout_escalates_after_48h(client, t, monkeypatch):
    rid = send(client, t).get_json()["raise_id"]
    clock(monkeypatch, 47.9)
    assert claim(client, t["rahim"], rid).get_json()["stage"] == "supervisor"
    clock(monkeypatch, 48)
    c = claim(client, t["rahim"], rid).get_json()
    assert c["stage"] == "manager" and c["manager_due"] == "2026-12-16T21:05"
    assert claim(client, t["rahim"], rid).get_json()["manager_due"] == "2026-12-16T21:05"   # advance() is idempotent
    boss, tan = verify(client, eno="D00001")["token"], verify(client, eno="M00012")["token"]   # staff tokens last 12 h
    lim = client.get("/api/claims", headers=h(boss)).get_json()
    assert [x["id"] for x in lim] == [rid] and lim[0]["hours_left"] == 120
    assert client.get("/api/claims", headers=h(tan)).get_json() == []
    r = answer(client, tan, rid, decision="approve", pay_by="2026-12-15")
    assert r.status_code == 409 and r.get_json()["error"] == "claim_closed"


def test_manager_timeout_makes_it_unsuccessful_after_120h(client, t, monkeypatch):
    rid = send(client, t).get_json()["raise_id"]
    clock(monkeypatch, 48 + 119)
    assert claim(client, t["rahim"], rid).get_json()["stage"] == "manager"
    clock(monkeypatch, 48 + 120)
    c = claim(client, t["rahim"], rid).get_json()
    assert c["stage"] == "unsuccessful" and c["reason"] == "timeout" and c["decided_by"] is None
    n = client.get("/api/workers/3/notifications", headers=h(t["rahim"])).get_json()
    assert [(x["kind"], x["raise_id"], x["read_at"]) for x in n] == [("claim_unsuccessful", rid, None)]


def test_not_approved_by_supervisor_escalates_at_once(client, t):
    rid = send(client, t).get_json()["raise_id"]
    assert answer(client, t["manager"], rid, decision="not_approved").status_code == 400   # a reason is needed
    c = answer(client, t["manager"], rid, decision="not_approved", note="Overtime was not approved by me").get_json()
    assert c["stage"] == "manager" and c["manager_due"] == "2026-12-14T21:05" and c["decision_note"] == "Overtime was not approved by me"
    assert [x["id"] for x in client.get("/api/claims", headers=h(t["boss"])).get_json()] == [rid]


def test_not_approved_by_manager_is_unsuccessful_at_once(client, t):
    rid = send(client, t).get_json()["raise_id"]
    r = answer(client, t["boss"], rid, decision="not_approved", note="no")
    assert r.status_code == 409 and r.get_json()["error"] == "claim_with_supervisor"   # Tan answers first
    answer(client, t["manager"], rid, decision="not_approved", note="Ask the office")
    c = answer(client, t["boss"], rid, decision="not_approved", note="The hours are wrong").get_json()
    assert c["stage"] == "unsuccessful" and c["reason"] == "rejected" and c["decided_by"] == "Lim Hui Ling"
    assert claim(client, t["rahim"], rid).get_json()["decision_note"] == "The hours are wrong"
    n = client.get("/api/workers/3/notifications", headers=h(t["rahim"])).get_json()
    assert n[0]["kind"] == "claim_unsuccessful"
    assert client.post(f"/api/notifications/{n[0]['id']}/read", headers=h(t["rahim"])).status_code == 200
    assert client.get("/api/workers/3/notifications", headers=h(t["rahim"])).get_json()[0]["read_at"]


def test_approve_needs_pay_by_within_14_days(client, t, monkeypatch):
    rid = send(client, t).get_json()["raise_id"]
    assert answer(client, t["manager"], rid, decision="approve").get_json()["error"] == "pay_by_required"
    assert answer(client, t["manager"], rid, decision="approve", pay_by="2026-12-24").get_json()["error"] == "pay_by_range"
    assert answer(client, t["manager"], rid, decision="approve", pay_by="2026-12-08").get_json()["error"] == "pay_by_range"
    c = answer(client, t["manager"], rid, decision="approve", pay_by="2026-12-23").get_json()
    assert c["stage"] == "approved" and c["pay_by"] == "2026-12-23" and c["decided_by"] == "Tan Wei Ming"
    assert client.get("/api/workers/3/notifications", headers=h(t["rahim"])).get_json()[0]["kind"] == "claim_approved"
    # not paid after the pay-by date: unsuccessful
    clock(monkeypatch, 24 * 40)   # 18 Jan 2027
    r = client.post("/api/workers/3/salary", json={"month": "2026-12", "kind": "not_paid"}, headers=h(t["rahim"]))
    assert r.status_code == 201
    assert claim(client, t["rahim"], rid).get_json()["stage"] == "approved"   # a different month
    conn = db.connect()
    conn.execute("INSERT INTO salary_events (worker_id, month, kind, logged_at) VALUES (3, '2026-11', 'not_paid', '2027-01-18T09:00')")
    c = claim(client, t["rahim"], rid).get_json()
    assert c["stage"] == "unsuccessful" and c["reason"] == "not_paid"


def test_late_answer_is_409(client, t, monkeypatch):
    rid = send(client, t).get_json()["raise_id"]
    clock(monkeypatch, 48 + 120 + 1)
    r = answer(client, verify(client, eno="D00001")["token"], rid, decision="approve", pay_by="2026-12-20")
    assert r.status_code == 409 and r.get_json()["error"] == "claim_closed"


def test_unsuccessful_writes_one_notification(client, t, monkeypatch):
    import claims
    rid = send(client, t).get_json()["raise_id"]
    conn = db.connect()
    later = NOW + timedelta(hours=200)
    claims.advance(conn, later)
    claims.advance(conn, later)
    claims.advance(conn, later + timedelta(hours=1))
    assert conn.execute("SELECT COUNT(*) FROM notifications WHERE raise_id=?", (rid,)).fetchone()[0] == 1


def test_push_sent_to_each_subscription_and_410_removes_it(client, t, monkeypatch):
    calls = []

    class Resp:
        def __init__(self, code):
            self.status_code = code

    def fake_webpush(subscription_info, data, vapid_private_key, vapid_claims, ttl):
        calls.append((subscription_info["endpoint"], json.loads(data)))
        if "gone" in subscription_info["endpoint"]:
            raise notify.WebPushException("gone", response=Resp(410))

    monkeypatch.setattr(notify, "webpush", fake_webpush)
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", "pub")
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "priv")
    for ep in ("https://push.example/ok", "https://push.example/gone"):
        r = client.post("/api/push/subscribe", json={"endpoint": ep, "keys": {"p256dh": "k", "auth": "a"}}, headers=h(t["rahim"]))
        assert r.status_code == 200 and r.get_json()["push"] is True
    assert client.post("/api/push/subscribe", json={"endpoint": "http://x"}, headers=h(t["rahim"])).status_code == 400
    rid = send(client, t).get_json()["raise_id"]
    answer(client, t["manager"], rid, decision="not_approved", note="no")
    answer(client, t["boss"], rid, decision="not_approved", note="no")
    assert sorted(e for e, _ in calls) == ["https://push.example/gone", "https://push.example/ok"]
    msg = calls[0][1]
    assert msg["url"] == f"/#next/{rid}" and "$" not in msg["body"] and "Sample" not in msg["body"]
    assert msg["title"] == notify.T["bn"]["unsuccessful_title"]   # Rahim's language
    conn = db.connect()
    assert [r[0] for r in conn.execute("SELECT endpoint FROM push_subscriptions")] == ["https://push.example/ok"]
    assert conn.execute("SELECT pushed_at FROM notifications WHERE raise_id=?", (rid,)).fetchone()[0]


def test_no_vapid_keys_means_in_app_only(client, t, monkeypatch):
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", "")
    monkeypatch.setattr(notify, "webpush", lambda **kw: pytest.fail("must not push"))
    assert client.get("/api/push/key").get_json() == {"key": None, "enabled": False}
    client.post("/api/push/subscribe", json={"endpoint": "https://push.example/a"}, headers=h(t["rahim"]))
    rid = send(client, t).get_json()["raise_id"]
    answer(client, t["manager"], rid, decision="approve", pay_by="2026-12-20")
    row = db.connect().execute("SELECT kind, pushed_at FROM notifications WHERE raise_id=?", (rid,)).fetchone()
    assert (row[0], row[1]) == ("claim_approved", None)


def test_other_group_supervisor_gets_403(client, t):
    rid = send(client, t).get_json()["raise_id"]
    sup2 = verify(client, eno="M00013")["token"]
    assert claim(client, sup2, rid).status_code == 403
    assert answer(client, sup2, rid, decision="approve", pay_by="2026-12-20").status_code == 403
    assert claim(client, t["suresh"], rid).status_code == 403
    assert claim(client, t["twc2"], rid).status_code == 403
    assert answer(client, t["rahim"], rid, decision="approve", pay_by="2026-12-20").status_code == 403
    assert client.get("/api/claims", headers=h(t["rahim"])).status_code == 403
    assert client.post(f"/api/claims/{rid}/withdraw", headers=h(t["suresh"])).status_code == 403
    assert client.post(f"/api/claims/{rid}/withdraw", headers=h(t["rahim"])).get_json()["stage"] == "withdrawn"
    assert client.get("/api/claims", headers=h(t["manager"])).get_json() == []


def test_staff_never_get_basic_salary_or_other_months(client, t):
    rid = send(client, t).get_json()["raise_id"]
    for who in ("manager", "boss"):
        text = json.dumps(claim(client, t[who], rid).get_json())
        for word in ('"basic_pay"', '"hourly"', '"ot_rate"', '"rates"', "basic_salary", '"detail"', '"voice"', "2026-10", '"lat"', '"lng"'):
            assert word not in text, (who, word)
        assert "/uploads/" not in text   # no photo unless the worker ticked it
    mine = claim(client, t["rahim"], rid).get_json()
    assert mine["check"]["record"]["basic_pay"] == 1000.0 and mine["photo"]
    # the payslip routes stay closed to the company
    assert client.get(f"/api/payslips/{nov_payslip()}", headers=h(t["manager"])).status_code == 403


def test_photo_only_when_worker_ticked_it(client, t):
    rid = send(client, t, share_photo=True).get_json()["raise_id"]
    c = claim(client, t["manager"], rid).get_json()
    assert c["share_photo"] is True and c["photo"].startswith("/uploads/payslips/")


def test_one_open_claim_per_payslip(client, t):
    assert send(client, t).status_code == 201
    r = send(client, t)
    assert r.status_code == 409 and r.get_json()["error"] == "claim_open"


def test_only_underpaid_checks_can_be_claimed(client, t):
    conn = db.connect()
    pid = nov_payslip()
    check = json.loads(conn.execute("SELECT check_json FROM payslips WHERE id=?", (pid,)).fetchone()[0])
    check.update(status="paid_correctly", owed=0, owed_total=0)
    conn.execute("UPDATE payslips SET check_json=? WHERE id=?", (json.dumps(check), pid))
    r = send(client, t)
    assert r.status_code == 400 and r.get_json()["error"] == "not_underpaid"


def test_old_director_raise_still_works(client, t):
    r = client.post(f"/api/payslips/{nov_payslip()}/raise", json={**MSG, "to": "director"}, headers=h(t["rahim"]))
    assert r.status_code == 201 and r.get_json()["stage"] == "manager"
    B = client.get("/api/team/alerts?as=boss", headers=h(t["boss"])).get_json()
    pay = next(a for a in B if a["kind"] == "pay")
    assert pay["raise_id"] == r.get_json()["raise_id"] and pay["action"] == "claim" and pay["p"]["h"] == 120


def test_supervisor_alert_for_own_claim(client, t):
    rid = send(client, t).get_json()["raise_id"]
    A = client.get("/api/team/alerts", headers=h(t["manager"])).get_json()
    c = next(a for a in A if a["kind"] == "claim")
    assert c["raise_id"] == rid and c["level"] == "amber" and c["p"] == {"month": "2026-11", "h": 48}
    sup2 = verify(client, eno="M00013")["token"]
    assert not any(a["kind"] == "claim" for a in client.get("/api/team/alerts", headers=h(sup2)).get_json())


def test_older_database_gets_the_new_raise_columns(tmp_path):
    import sqlite3
    conn = sqlite3.connect(str(tmp_path / "old.db"), isolation_level=None)
    conn.row_factory = sqlite3.Row
    old = db.SCHEMA.replace("CHECK (to_whom IN ('director','caseworker','supervisor'))", "CHECK (to_whom IN ('director','caseworker'))")
    conn.executescript(old)
    conn.execute("INSERT INTO workers (id, name, language, basic_salary, employer, site) VALUES (1, 'A', 'en', 1000, 'E', 'S')")
    conn.execute("INSERT INTO payslips (id, worker_id, month, created_at) VALUES (1, 1, '2026-11', '2026-12-01')")
    conn.execute("INSERT INTO raises (payslip_id, worker_id, to_whom, month, owed, status, sent_at, reply_due) "
                 "VALUES (1, 1, 'director', '2026-11', 10, 'waiting', '2026-12-01T10:00', '2026-12-08')")
    db.migrate(conn)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(raises)")}
    assert {"stage", "supervisor_due", "manager_due", "pay_by", "share_photo"} <= cols
    assert conn.execute("SELECT to_whom, stage FROM raises").fetchone()[:] == ("director", None)
    conn.execute("INSERT INTO raises (payslip_id, worker_id, to_whom, month, status, sent_at, reply_due) "
                 "VALUES (1, 1, 'supervisor', '2026-11', 'waiting', '2026-12-02', '2026-12-09')")


# --- what the work report left open (seeded stage-demo claim, past checks, push off at log-out) ---------

@pytest.fixture()
def demo_claim_on(monkeypatch):
    monkeypatch.setenv("SEED_DEMO_CLAIM", "true")   # before the client fixture seeds the database


def test_seeded_demo_claim_is_unsuccessful_and_changes_no_money(demo_claim_on, client, t):
    _client = client
    conn = db.connect()
    r = conn.execute("SELECT * FROM raises WHERE worker_id=3").fetchone()
    assert (r["month"], r["stage"], r["reason"], r["supervisor_id"] is not None, r["escalated_at"] is not None) == \
        ("2026-10", "unsuccessful", "rejected", True, True)
    n = conn.execute("SELECT read_at, pushed_at FROM notifications WHERE raise_id=?", (r["id"],)).fetchone()
    assert n["read_at"] and n["pushed_at"] is None          # seen already: no red banner over the November demo
    assert client_ok(_client, t, r["id"])
    case = json.loads(conn.execute("SELECT summary FROM cases WHERE worker_id=3").fetchone()[0])
    assert case["total_owed"] == 1720.26
    # The November claim can still be sent in the demo.
    assert send(_client, t).status_code == 201


def client_ok(client, t, rid):
    c = claim(client, t["rahim"], rid).get_json()
    assert c["stage"] == "unsuccessful" and c["decision_note"]
    # Past checks on a new phone know the October check was sent, and where the claim is.
    hist = {p["month"]: p for p in client.get("/api/workers/3/payslips", headers=h(t["rahim"])).get_json()}
    assert hist["2026-10"]["raise"]["id"] == rid and hist["2026-10"]["raise"]["stage"] == "unsuccessful"
    assert hist["2026-09"]["raise"] is None
    return True


def test_past_checks_carry_the_claim_stage(client, t):
    rid = send(client, t).get_json()["raise_id"]
    hist = {p["month"]: p for p in client.get("/api/workers/3/payslips", headers=h(t["rahim"])).get_json()}
    assert hist["2026-11"]["raise"]["id"] == rid and hist["2026-11"]["raise"]["stage"] == "supervisor"
    client.post(f"/api/claims/{rid}/withdraw", headers=h(t["rahim"]))
    hist = {p["month"]: p for p in client.get("/api/workers/3/payslips", headers=h(t["rahim"])).get_json()}
    assert hist["2026-11"]["raise"]["stage"] == "withdrawn"
    assert send(client, t).status_code == 201                 # a new claim after taking one back


def test_pay_alert_has_words_for_every_language(client, t):
    for lang in ("en", "bn", "ta", "my", "zh"):
        d = json.load(open(f"static/i18n/{lang}.json", encoding="utf-8"))
        assert "{amount}" in d["tm_al_pay"] and "{name}" in d["tm_al_pay"] and "{h}" in d["tm_al_pay_sub"]
    db.connect().execute("UPDATE workers SET group_id=NULL WHERE id=3")
    send(client, t)
    a = [x for x in client.get("/api/team/alerts?as=boss", headers=h(t["boss"])).get_json() if x["kind"] == "pay"][0]
    assert a["p"]["amount"] == 360.14 and a["p"]["month"] == "2026-11" and a["p"]["h"] == 120


def test_push_unsubscribe_forgets_the_phone(client, t):
    client.post("/api/push/subscribe", json={"endpoint": "https://push.example/z", "keys": {"p256dh": "k", "auth": "a"}},
                headers=h(t["rahim"]))
    assert client.post("/api/push/unsubscribe", json={"endpoint": "https://push.example/z"}, headers=h(t["rahim"])).status_code == 200
    assert db.connect().execute("SELECT COUNT(*) FROM push_subscriptions").fetchone()[0] == 0
