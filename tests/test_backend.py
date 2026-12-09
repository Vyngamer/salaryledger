import io
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DEMO_MODE"] = "true"  # ai/ai.py answers from ai/demo_answers/: no network in tests

import config  # noqa: E402
import db  # noqa: E402
import seed  # noqa: E402
from app import app  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
NOW = datetime(2026, 12, 9, 23, 0)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(seed, "SAMPLE_DIR", tmp_path / "sample")
    # A fixed "now" after the test shifts of 9 Dec: the server refuses times in the future.
    monkeypatch.setattr(db, "now", lambda: NOW)
    # These tests cover what each route does; tests/test_auth.py covers who may call it.
    monkeypatch.setattr(config, "AUTH_REQUIRED", False)
    seed.main(full=False)
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_seed_state(client):
    shifts = client.get("/api/workers/3/shifts?month=2026-11").get_json()
    statuses = [s["status"] for s in shifts]
    assert statuses.count("disputed") == 1
    assert statuses.count("no_reply") == 1          # 48-hour rule applied on read
    assert any(s["hours"] > 12 for s in shifts)     # several long days
    long_note = next(s for s in shifts if s["note_facts"])
    assert long_note["note_facts"]["issue"] in db.ISSUES
    assert client.get("/api/workers/3/verify").get_json()["ok"] is True
    assert client.get("/api/cases").get_json()[0]["ngo"] == "MWC"   # Murugan only


def test_seed_is_reproducible(client, tmp_path):
    def snapshot():
        conn = db.connect()
        rows = conn.execute("SELECT start, end, hash FROM shifts ORDER BY id").fetchall()
        conn.close()
        return [tuple(r) for r in rows]
    first = snapshot()
    seed.main(full=False)
    assert snapshot() == first


def test_demo_path_end_to_end(client):
    # 1. Rahim checks in with a selfie, on site
    r = client.post("/api/shifts/checkin", data={
        "worker_id": "3", "lat": "1.3197", "lng": "103.6487", "start": "2026-12-09T08:01",
        "selfie": (io.BytesIO(PNG), "me.png")}, content_type="multipart/form-data")
    assert r.status_code == 201, r.get_json()
    shift = r.get_json()
    assert shift["status"] == "pending" and shift["location_check"]["result"] == "on_site"
    sid = shift["id"]
    # a second check-in while one is open is refused
    assert client.post("/api/shifts/checkin", json={"worker_id": 3}).status_code == 409

    # voice note in Bengali -> english + facts, facts returned for the app
    r = client.post(f"/api/shifts/{sid}/voice", data={
        "audio": (io.BytesIO(b"webm"), "note.webm")}, content_type="multipart/form-data")
    v = r.get_json()
    assert v["facts"]["end"] == "20:00" and v["shift"]["note_facts"]["issue"] == "stayed_late"

    # 2. forgot to check out: sets 9:40 pm himself, Karim confirms anonymously
    r = client.post(f"/api/shifts/{sid}/checkout", json={"end": "2026-12-09T21:40", "end_source": "set_by_worker",
                                                          "break_min": 60})
    sealed = r.get_json()
    assert sealed["end_source"] == "set_by_worker" and sealed["hash"] and sealed["prev_hash"]
    r = client.post(f"/api/shifts/{sid}/coworker", json={"decision": "confirm", "end": "2026-12-09T21:40",
                                                          "name": "Karim"})
    assert r.get_json()["coworker_confirms"] == 1
    conn = db.connect()
    stored = [dict(x) for x in conn.execute("SELECT * FROM confirmations WHERE shift_id=?", (sid,))]
    assert "Karim" not in json.dumps(stored)       # identity never stored
    # sealed shift notes cannot change
    assert client.post(f"/api/shifts/{sid}/voice", data={"audio": (io.BytesIO(b"x"), "n.webm")},
                       content_type="multipart/form-data").status_code == 409

    # 3. November payslip photo -> about $360 owed
    r = client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11",
                                           "photo": (io.BytesIO(PNG), "payslip.png")},
                    content_type="multipart/form-data")
    p = r.get_json()
    assert r.status_code == 201 and p["check"]["owed_total"] == 360.14
    assert p["figures_raw"]["ot_hours"] == 40

    # 4. share with TWC2
    r = client.post("/api/cases", json={"worker_id": 3, "ngo": "TWC2",
                                        "months": ["2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]})
    case = r.get_json()
    assert case["case"]["total_owed"] == 1720.26
    assert case["case"]["evidence_strength"] == 92

    # 5. caseworker inbox, case file, export
    inbox = client.get("/api/cases?ngo=TWC2").get_json()
    assert inbox[0]["total_owed"] == 1720.26
    html = client.get(f"/api/cases/{case['id']}/export").get_data(as_text=True)
    assert "1,720.26" in html and "Not an official TADM form" in html
    assert client.get("/api/workers/3/verify").get_json()["ok"] is True


def test_tampering_is_caught(client):
    conn = db.connect()
    target = conn.execute("SELECT id FROM shifts WHERE worker_id=3 ORDER BY seal_seq LIMIT 1 OFFSET 40").fetchone()[0]
    conn.execute("UPDATE shifts SET end=substr(end,1,11)||'17:00' WHERE id=?", (target,))
    v = client.get("/api/workers/3/verify").get_json()
    assert v["ok"] is False and [b["shift_id"] for b in v["broken"]] == [target]

    # deleting a row is caught at the next row
    seed.main(full=False)
    conn = db.connect()
    rows = conn.execute("SELECT id FROM shifts WHERE worker_id=3 ORDER BY seal_seq").fetchall()
    conn.execute("PRAGMA foreign_keys = OFF")  # someone editing the file directly
    conn.execute("DELETE FROM shifts WHERE id=?", (rows[10][0],))
    v = client.get("/api/workers/3/verify").get_json()
    assert v["ok"] is False and v["broken"][0]["shift_id"] == rows[11][0]

    # editing note_facts is caught too
    seed.main(full=False)
    conn = db.connect()
    sid = conn.execute("SELECT id FROM shifts WHERE note_facts IS NOT NULL LIMIT 1").fetchone()[0]
    conn.execute("UPDATE shifts SET note_facts='{\"issue\":\"none\"}' WHERE id=?", (sid,))
    assert client.get("/api/workers/3/verify").get_json()["broken"][0]["shift_id"] == sid

    # status changes are NOT tampering (they are meant to change)
    seed.main(full=False)
    conn = db.connect()
    conn.execute("UPDATE shifts SET status='confirmed' WHERE status='no_reply'")
    assert client.get("/api/workers/3/verify").get_json()["ok"] is True


def test_48_hour_rule(client, monkeypatch):
    start = db.iso(db.now() - timedelta(hours=3))
    r = client.post("/api/shifts/checkin", json={"worker_id": 2, "start": start})
    sid = r.get_json()["id"]
    client.post(f"/api/shifts/{sid}/checkout", json={})
    assert client.get(f"/api/shifts/{sid}").get_json()["status"] == "pending"
    real_now = db.now
    monkeypatch.setattr(db, "now", lambda: real_now() + timedelta(hours=config.CONFIRM_HOURS + 1))
    assert client.get("/api/workers/2/shifts").get_json()[-1]["status"] == "no_reply"
    # after 48 hours the manager can no longer confirm or report: the worker's record stands
    late = client.post(f"/api/shifts/{sid}/confirm", json={"decision": "confirm"})
    assert late.status_code == 409 and late.get_json()["error"] == "confirm_window_closed"
    late = client.post(f"/api/shifts/{sid}/report", json={"manager_end": start, "report": "Left early"})
    assert late.status_code == 409 and late.get_json()["error"] == "confirm_window_closed"
    assert client.get(f"/api/shifts/{sid}").get_json()["status"] == "no_reply"


def test_48_hour_window_counts_from_the_shift_end(client, monkeypatch):
    """No one read the shifts in between (status still 'pending' in the table): the window is by time."""
    start = db.iso(db.now() - timedelta(hours=3))
    sid = client.post("/api/shifts/checkin", json={"worker_id": 2, "start": start}).get_json()["id"]
    end = client.post(f"/api/shifts/{sid}/checkout", json={}).get_json()["end"]
    assert client.get(f"/api/shifts/{sid}").get_json()["confirm_by"] == db.iso(db.parse_time(end) + timedelta(hours=48))
    real_now = db.now
    monkeypatch.setattr(db, "now", lambda: real_now() + timedelta(hours=47))
    assert client.post(f"/api/shifts/{sid}/confirm", json={}).get_json()["status"] == "confirmed"  # 47 h: in time
    sid2 = client.post("/api/shifts/checkin", json={"worker_id": 2, "start": db.iso(real_now())}).get_json()["id"]
    monkeypatch.setattr(db, "now", real_now)
    end2 = client.post(f"/api/shifts/{sid2}/checkout", json={}).get_json()["end"]
    monkeypatch.setattr(db, "now", lambda: db.parse_time(end2) + timedelta(hours=48, minutes=1))
    assert client.post(f"/api/shifts/{sid2}/confirm", json={}).status_code == 409


def test_manager_ends_shift_then_director_decides(client):
    sid = client.post("/api/shifts/checkin", json={"worker_id": 2, "start": "2026-12-09T08:00"}).get_json()["id"]
    assert client.post(f"/api/shifts/{sid}/confirm", json={"decision": "confirm"}).status_code == 409  # still open
    assert client.post(f"/api/shifts/{sid}/confirm", json={"decision": "report"}).status_code == 400   # report needed
    r = client.post(f"/api/shifts/{sid}/confirm", json={"decision": "report", "report": "Left early",
                                                         "end": "2026-12-09T17:00"})
    body = r.get_json()
    assert body["shift"]["status"] == "disputed" and body["shift"]["end_source"] == "manager"
    did = body["dispute_id"]
    client.post(f"/api/disputes/{did}/reply", json={"reply": "I stayed until 8pm"})
    r = client.post(f"/api/disputes/{did}/reply", data={"audio": (io.BytesIO(b"x"), "r.webm")},
                    content_type="multipart/form-data")
    assert "I stayed until 8pm" in r.get_json()["worker_reply"]
    assert client.get("/api/disputes?status=open").get_json()
    d = client.post(f"/api/disputes/{did}/decide", json={"decision": "worker", "note": "Co-workers agree"}).get_json()
    assert d["status"] == "decided" and d["shift"]["status"] == "decided"
    # locked
    assert client.post(f"/api/disputes/{did}/decide", json={"decision": "manager"}).status_code == 409
    assert client.post(f"/api/disputes/{did}/reply", json={"reply": "more"}).status_code == 409
    assert client.get("/api/workers/2/verify").get_json()["ok"] is True


def test_cash_no_payslip(client):
    r = client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11", "payment_method": "cash",
                                           "amount_paid": "1000"})
    check = r.get_json()["check"]
    assert {"kind": "paid_in_cash"} in check["flags"] and check["owed_total"] > 0


def test_bad_inputs(client):
    assert client.post("/api/shifts/checkin", json={}).status_code == 400
    assert client.post("/api/shifts/checkin", json={"worker_id": 99}).status_code == 404
    assert client.post("/api/cases", json={"worker_id": 3, "ngo": "Employer"}).status_code == 400
    sid = client.post("/api/shifts/checkin", json={"worker_id": 2, "start": "2026-12-09T08:00"}).get_json()["id"]
    by_hand = {"set_by_worker": True}
    assert client.post(f"/api/shifts/{sid}/checkout", json={"end": "2026-12-09T07:00", **by_hand}).status_code == 400
    # same minute as check-in is allowed (the app records whole minutes)
    same = client.post("/api/shifts/checkin", json={"worker_id": 3, "start": "2026-12-09T08:00"}).get_json()["id"]
    assert client.post(f"/api/shifts/{same}/checkout", json={"end": "2026-12-09T08:00", **by_hand}).status_code == 200
    assert client.post(f"/api/shifts/{sid}/checkout", json={"end": "yesterday"}).status_code == 400
    r = client.post("/api/shifts/checkin", data={"worker_id": "3", "selfie": (io.BytesIO(b"x"), "evil.html")},
                    content_type="multipart/form-data")
    assert r.status_code == 400


# --- integration with the worker app (static/) ---------------------------------

def test_serves_worker_app(client):
    r = client.get("/")
    assert r.status_code == 200 and b'<script src="/static/js/api.js">' in r.data
    r = client.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.mimetype and r.headers["Cache-Control"] == "no-cache"
    assert client.get("/manifest.webmanifest").mimetype == "application/manifest+json"
    for path in ("/static/js/api.js", "/static/js/app.js", "/static/i18n/en.json", "/static/css/app.css"):
        assert client.get(path).status_code == 200, path
    assert client.get("/api/nope").status_code == 404
    assert client.get("/api/nope").get_json()["status"] == 404


def test_seed_id_changes_on_reset(client):
    first = client.get("/api/health").get_json()["seed_id"]
    assert first
    seed.main(full=False)
    assert client.get("/api/health").get_json()["seed_id"] != first


def test_worker_detail_for_app(client):
    w = client.get("/api/workers/3").get_json()
    assert w["name"] == "Rahim Uddin" and w["site_radius_m"] == config.SITE_RADIUS_M
    assert w["site_lat"] and w["open_shift_id"] is None


def test_case_summary(client):
    s = client.get("/api/workers/3/case-summary").get_json()
    assert s["months"] == "Jul to Oct 2026" and s["payslips"] == 4
    assert s["total_owed"] == 1360.12
    client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11",
                                       "photo": (io.BytesIO(PNG), "p.png")}, content_type="multipart/form-data")
    s = client.get("/api/workers/3/case-summary").get_json()
    assert s == {**s, "months": "Jul to Nov 2026", "ot_unpaid_hours": 160, "ot_unpaid_amount": 1258.74,
                 "rest_days_unpaid": 6, "rest_days_amount": 461.52, "total_owed": 1720.26,
                 "shifts_logged": 141, "payslips": 5, "voice_notes": 4}


def test_month_span():
    from app import month_span
    assert month_span([]) == ""
    assert month_span(["2026-11"]) == "Nov 2026"
    assert month_span(["2025-12", "2026-02"]) == "Dec 2025 to Feb 2026"


def test_payslip_recheck(client):
    p = client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11",
                                           "photo": (io.BytesIO(PNG), "p.png")},
                    content_type="multipart/form-data").get_json()
    assert p["check"]["owed_total"] == 360.14
    # Figures come only from the photo: a typed-in number is refused, even one that would lower the claim
    for typed in ({"ot_hours": 76, "ot_pay": 597.90}, {"basic": 900}, {"rest_days_worked": 2}):
        r = client.post(f"/api/payslips/{p['id']}/check", json={"figures": typed})
        assert r.status_code == 400 and r.get_json()["error"] == "figures_from_photo", typed
    read = p["figures_raw"]
    # the value that was read may be sent back unchanged; a line the reader got wrong is marked not shown (null)
    r = client.post(f"/api/payslips/{p['id']}/check", json={"figures": {"basic": read["basic"], "ot_pay": None}})
    q = r.get_json()
    assert r.status_code == 200 and q["figures_raw"]["edited_by_worker"] == ["ot_pay"]
    # a pay line not shown on the payslip counts as $0 paid (the worker saw $0.00 and agreed)
    assert q["figures_raw"]["ot_pay"] == 0 and "ot_pay" in q["figures_raw"]["zeroed"] and q["missing"] == []
    assert client.get(f"/api/payslips/{p['id']}").get_json()["check"] == q["check"]
    assert client.post(f"/api/payslips/{p['id']}/check", json={"figures": {"ot_hours": "lots"}}).status_code == 400
    assert client.post(f"/api/payslips/{p['id']}/check", json={}).status_code == 400
    assert client.post("/api/payslips/999/check", json={"figures": {"ot_hours": 1}}).status_code == 404


def test_case_respects_what_worker_shares(client):
    client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11",
                                       "photo": (io.BytesIO(PNG), "p.png")}, content_type="multipart/form-data")
    c = client.post("/api/cases", json={"worker_id": 3, "ngo": "TWC2",
                                        "shared": ["shifts", "payslips", "pay_check"]}).get_json()["case"]
    assert c["shared"] == ["shifts", "payslips", "pay_check"] and c["total_owed"] == 1720.26
    assert all(t["note"] is None for t in c["timeline"])
    c = client.post("/api/cases", json={"worker_id": 3, "ngo": "MWC", "shared": ["shifts"]}).get_json()["case"]
    assert c["total_owed"] == 0 and c["timeline"]
    c = client.post("/api/cases", json={"worker_id": 3, "ngo": "MWC"}).get_json()["case"]
    assert c["shared"] == ["shifts", "voice_notes", "payslips", "pay_check"]
    assert any(t["note"] for t in c["timeline"])
    assert client.post("/api/cases", json={"worker_id": 3, "ngo": "MWC", "shared": ["employer"]}).status_code == 400
    assert client.post("/api/cases", json={"worker_id": 3, "ngo": "MWC", "shared": []}).status_code == 400


def test_disputed_shift_carries_report(client):
    s = next(x for x in client.get("/api/workers/3/shifts?month=2026-11").get_json() if x["status"] == "disputed")
    assert s["dispute"]["report"].startswith("Worker was released")
    assert s["dispute"]["manager_end"] == "2026-11-19T18:00" and s["dispute"]["worker_reply"]


def test_simultaneous_checkins_open_one_shift(client):
    import threading
    codes, barrier = [], threading.Barrier(8)

    def go():
        with app.test_client() as c:
            barrier.wait()
            codes.append(c.post("/api/shifts/checkin", json={"worker_id": 2, "start": "2026-12-09T08:00"}).status_code)
    threads = [threading.Thread(target=go) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [201] + [409] * 7
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM shifts WHERE worker_id=2 AND end IS NULL").fetchone()[0] == 1


# --- worker app contract (docs/worker-app-api.md) ------------------------------

def test_contract_seed(client):
    w = client.get("/api/workers/3").get_json()
    assert w["name"] == "Rahim Uddin" and w["phone"] == "+6580000003" and "pin_hash" not in w
    dec = {s["start"][:10]: s for s in client.get("/api/workers/3/shifts?month=2026-12").get_json()}
    assert dec["2026-12-03"]["status"] == "no_reply" and dec["2026-12-03"]["coworker_confirms"] == 1
    assert all(s["status"] == "confirmed" for d, s in dec.items() if d != "2026-12-03")
    assert "2026-12-06" not in dec  # Sunday off


def test_errors_have_code_and_message(client):
    r = client.post("/api/shifts/checkin", json={"worker_id": 99})
    assert r.status_code == 404 and r.get_json()["error"] == "not_found" and r.get_json()["message"]
    client.post("/api/shifts/checkin", json={"worker_id": 2, "start": "2026-12-09T08:00"})
    e = client.post("/api/shifts/checkin", json={"worker_id": 2}).get_json()
    assert e["error"] == "already_checked_in" and e["open_shift_id"] and e["status"] == 409
    assert client.get("/api/nope").get_json()["error"] == "not_found"


def test_contract_field_names(client):
    r = client.post("/api/shifts/checkin", data={"worker_id": "3", "lat": "1.3197", "lng": "103.6487",
                                                 "taken_at": "2026-12-09T07:58"}, content_type="multipart/form-data")
    s = r.get_json()
    assert s["start"] == "2026-12-09T07:58" and s["on_site"] is True and s["distance_m"] < 50
    v = client.post(f"/api/shifts/{s['id']}/voice", data={"audio": (io.BytesIO(b"x"), "v.webm"), "language": "bn"},
                    content_type="multipart/form-data").get_json()
    assert v["text"] and v["english"] == "I was told to stay until 8pm" and v["facts"]["end"] == "20:00"
    c = client.post(f"/api/shifts/{s['id']}/checkout", json={"end": "2026-12-09T21:40", "set_by_worker": True}).get_json()
    assert c["end_set_by"] == "worker" and c["end_source"] == "set_by_worker" and c["hash"]
    far = client.post("/api/shifts/checkin", data={"worker_id": "2", "lat": "1.3644", "lng": "103.9915"},
                      content_type="multipart/form-data").get_json()
    assert far["on_site"] is False and far["distance_m"] > 30000
    none = client.post("/api/shifts/checkin", data={"worker_id": "1"}, content_type="multipart/form-data").get_json()
    assert none["on_site"] is None and none["distance_m"] is None


def test_shift_fields_for_app(client):
    nov = client.get("/api/workers/3/shifts?month=2026-11").get_json()
    d = next(s for s in nov if s["status"] == "disputed")
    assert d["manager_end"] == "2026-11-19T18:00" and d["manager_report"].startswith("Worker was released")
    assert [s["start"][:10] for s in nov if s["rest_day"]] == ["2026-11-15"]
    assert all(s["end_set_by"] == "device" for s in nov)


def test_payslip_unreadable(client, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module.ai, "extract_payslip", lambda path: None)
    r = client.post("/api/payslips", data={"worker_id": "3", "photo": (io.BytesIO(PNG), "p.png")},
                    content_type="multipart/form-data")
    assert r.status_code == 422 and r.get_json()["error"] == "photo_unreadable"
    monkeypatch.setattr(app_module.ai, "extract_payslip", lambda path: {"month": None, "basic": None, "ot_hours": None,
                        "ot_pay": None, "rest_days_worked": None, "rest_day_pay": None, "deductions": None, "net": None})
    assert client.post("/api/payslips", data={"worker_id": "3", "photo": (io.BytesIO(PNG), "p.png")},
                       content_type="multipart/form-data").status_code == 422


def test_recheck_clears_missing(client, monkeypatch):
    import app as app_module
    fig = {"month": "2026-11", "basic": 1000, "ot_hours": None, "ot_pay": 314.68, "rest_days_worked": 0,
           "rest_day_pay": 0, "deductions": 0, "net": 1314.68, "confidence": 0.83, "missing": ["ot_hours"]}
    monkeypatch.setattr(app_module.ai, "extract_payslip", lambda path: dict(fig))
    p = client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11", "photo": (io.BytesIO(PNG), "p.png")},
                    content_type="multipart/form-data").get_json()
    assert p["figures_raw"]["missing"] == ["ot_hours"] and p["missing"] == ["ot_hours"]
    r = client.post(f"/api/payslips/{p['id']}/check", json={"figures": {"ot_hours": 40}})
    assert r.status_code == 400 and r.get_json()["error"] == "figures_from_photo"   # never typed in
    q = client.post(f"/api/payslips/{p['id']}/check", json={"figures": {"deductions": None}}).get_json()
    assert q["figures_raw"]["missing"] == ["ot_hours"] and q["missing"] == ["ot_hours"]   # overtime hours come from the pay
    assert q["figures_raw"]["deductions"] == 0 and q["figures_raw"]["zeroed"] == ["deductions"]


def test_case_statement_from_saksi_reader(client, monkeypatch):
    import app as app_module
    seen = {}
    monkeypatch.setattr(app_module.ai, "summarise_case", lambda case: seen.setdefault("case", case) and "Summary.")
    client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11", "photo": (io.BytesIO(PNG), "p.png")},
                content_type="multipart/form-data")
    c = client.post("/api/cases", json={"worker_id": 3, "ngo": "TWC2"}).get_json()["case"]
    assert c["statement"] == "Summary."
    case = seen["case"]  # the shape Saksi Reader was trained on (ai/make_dataset.py make_case)
    assert set(case) == {"worker", "period", "shifts", "checks"}
    assert case["worker"] == {"name": "Rahim Uddin", "trade": "rebar worker", "basic_salary": 1000.0,
                              "employer": "Sample Builders Pte Ltd", "site": "Tuas Block C"}
    assert case["period"] == {"from": "2026-07", "to": "2026-11"}
    assert case["shifts"] == {"total": 141, "confirmed": 126, "no_reply": 14, "disputed": 1}
    assert case["checks"]["owed"] == 1720.26
    assert sorted(case["checks"]["items"], key=lambda i: i["type"]) == [
        {"type": "ot_underpaid", "amount": 1258.74}, {"type": "rest_day_unpaid", "amount": 461.52}]
    assert case["checks"]["flags"] == ["ot_cap_exceeded", "day_over_12h"]


def test_demo_summary_used_in_demo_mode(client):
    client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11", "photo": (io.BytesIO(PNG), "p.png")},
                content_type="multipart/form-data")
    c = client.post("/api/cases", json={"worker_id": 3, "ngo": "TWC2"}).get_json()["case"]
    assert "$1,720.26" in c["statement"]


# --- sign-up, SMS code and PIN ------------------------------------------------------

def _verify(client, phone, code="123456"):
    client.post("/api/auth/sms/send", json={"phone": phone})
    return client.post("/api/auth/sms/verify", json={"phone": phone, "code": code}).get_json()["verify_token"]


SIGNUP = {"name": "Sujon Mia", "basic_monthly": 900, "hours_per_day": 8, "pay_day": 7, "days_per_week": 6,
          "language": "bn", "pin": "4826", "company_code": "tuas-4821", "consent": True}


@pytest.fixture()
def demo_code(monkeypatch):
    monkeypatch.setattr(config, "SMS_DEMO_CODE", "123456")


def test_sms_code_flow(client, demo_code):
    r = client.post("/api/auth/sms/send", json={"phone": "9123 4567"}).get_json()
    assert r == {"resend_in": 60, "tries": 3, "phone_last4": "4567"}
    again = client.post("/api/auth/sms/send", json={"phone": "91234567"}).get_json()
    assert again["resend_in"] <= 60 and again["tries"] == 3           # same code, no new SMS
    assert client.post("/api/auth/sms/call", json={"phone": "91234567"}).get_json() == {"ok": True}
    e = client.post("/api/auth/sms/verify", json={"phone": "91234567", "code": "000000"})
    assert e.status_code == 400 and e.get_json()["error"] == "wrong_code" and e.get_json()["tries_left"] == 2
    client.post("/api/auth/sms/verify", json={"phone": "91234567", "code": "000001"})
    e = client.post("/api/auth/sms/verify", json={"phone": "91234567", "code": "000002"})
    assert e.status_code == 429 and e.get_json()["error"] == "too_many_tries"
    e = client.post("/api/auth/sms/verify", json={"phone": "91234567", "code": "123456"})
    assert e.get_json()["error"] == "too_many_tries"                  # right code is too late now
    assert client.post("/api/auth/sms/verify", json={"phone": "81111111", "code": "123456"}).get_json()["error"] == "code_expired"
    assert client.post("/api/auth/sms/send", json={"phone": "1234"}).get_json()["error"] == "bad_phone"
    assert client.post("/api/auth/sms/call", json={"phone": "81111111"}).get_json()["error"] == "no_code"


def test_sms_code_expires(client, demo_code, monkeypatch):
    client.post("/api/auth/sms/send", json={"phone": "91234567"})
    real_now = db.now
    monkeypatch.setattr(db, "now", lambda: real_now() + timedelta(minutes=11))
    e = client.post("/api/auth/sms/verify", json={"phone": "91234567", "code": "123456"}).get_json()
    assert e["error"] == "code_expired"


def test_random_code_without_demo_code(client, capsys, monkeypatch):
    monkeypatch.setattr(config, "SMS_DEMO_CODE", "")
    client.post("/api/auth/sms/send", json={"phone": "91234567"})
    code = capsys.readouterr().out.strip().rsplit(" ", 1)[-1]
    assert len(code) == 6 and code.isdigit()
    assert client.post("/api/auth/sms/verify", json={"phone": "91234567", "code": code}).get_json()["verify_token"]


def test_register_new_worker(client, demo_code):
    token = _verify(client, "91234567")
    r = client.post("/api/workers", json={**SIGNUP, "verify_token": token, "phone": "+6591234567"})
    body = r.get_json()
    assert r.status_code == 201 and body["token"] and body["existing"] is False
    w = body["worker"]
    assert w["name"] == "Sujon Mia" and w["basic_salary"] == 900 and w["company_code"] == "TUAS-4821"
    assert w["phone"] == "+6591234567" and "pin_hash" not in w
    conn = db.connect()
    stored = conn.execute("SELECT pin_hash FROM workers WHERE id=?", (w["id"],)).fetchone()[0]
    assert stored.startswith("pbkdf2_sha256$") and "4826" not in stored
    # token is used up; it cannot register twice
    again = client.post("/api/workers", json={**SIGNUP, "verify_token": token, "phone": "+6591234567"})
    assert again.status_code == 401 and again.get_json()["error"] == "bad_token"
    assert all("pin_hash" not in x for x in client.get("/api/workers").get_json())


def test_register_existing_phone_signs_in(client, demo_code):
    token = _verify(client, "80000003")
    body = client.post("/api/workers", json={**SIGNUP, "name": "Rahim", "basic_monthly": 1500,
                                             "verify_token": token, "phone": "+6580000003"}).get_json()
    assert body["existing"] is True and body["worker"]["id"] == 3
    w = client.get("/api/workers/3").get_json()
    assert w["name"] == "Rahim Uddin" and w["basic_salary"] == 1000 and w["language"] == "bn"   # record kept


def test_payslip_uses_sign_in_token(client, demo_code):
    token = client.post("/api/workers", json={**SIGNUP, "verify_token": _verify(client, "80000003"),
                                              "phone": "+6580000003"}).get_json()["token"]
    r = client.post("/api/payslips", data={"month": "2026-11", "photo": (io.BytesIO(PNG), "p.png")},
                    headers={"Authorization": "Bearer " + token}, content_type="multipart/form-data")
    assert r.status_code == 201 and r.get_json()["worker_id"] == 3 and r.get_json()["check"]["owed_total"] == 360.14
    r = client.post("/api/payslips", data={"month": "2026-11", "photo": (io.BytesIO(PNG), "p.png")},
                    headers={"Authorization": "Bearer wrong"}, content_type="multipart/form-data")
    assert r.status_code == 400


def test_register_validation(client, demo_code):
    token = _verify(client, "91234567")
    bad = [({"phone": "+6591234568"}, "bad_phone"), ({"pin": "12a4"}, "bad_pin"), ({"days_per_week": 4}, "bad_days_per_week"),
           ({"language": "fr"}, "bad_language"), ({"consent": False}, "no_consent"), ({"name": ""}, "bad_name"),
           ({"pay_day": 40}, "bad_pay_day"), ({"basic_monthly": "lots"}, "bad_basic_monthly")]
    for change, code in bad:
        r = client.post("/api/workers", json={**SIGNUP, "verify_token": token, "phone": "+6591234567", **change})
        assert r.status_code == 400 and r.get_json()["error"] == code, (change, r.get_json())
    # the token survived the failed attempts
    assert client.post("/api/workers", json={**SIGNUP, "verify_token": token, "phone": "+6591234567"}).status_code == 201


def test_pin_reset(client, demo_code):
    client.post("/api/workers", json={**SIGNUP, "verify_token": _verify(client, "91234567"), "phone": "+6591234567"})
    conn = db.connect()
    before = conn.execute("SELECT pin_hash FROM workers WHERE phone='+6591234567'").fetchone()[0]
    r = client.post("/api/auth/pin-reset", json={"verify_token": _verify(client, "91234567"), "pin": "1357"})
    assert r.get_json() == {"ok": True}
    assert conn.execute("SELECT pin_hash FROM workers WHERE phone='+6591234567'").fetchone()[0] != before
    r = client.post("/api/auth/pin-reset", json={"verify_token": _verify(client, "92222222"), "pin": "1357"})
    assert r.status_code == 404 and r.get_json()["error"] == "no_worker"


def test_old_database_gets_new_columns(tmp_path, monkeypatch):
    import sqlite3
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("CREATE TABLE workers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, language TEXT NOT NULL DEFAULT 'en', "
                      "basic_salary REAL NOT NULL, employer TEXT, site TEXT, site_lat REAL, site_lng REAL);"
                      "INSERT INTO workers (name, basic_salary) VALUES ('Old', 800);")
    old.commit(); old.close()
    conn = db.connect(path)
    db.init_db(conn)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(workers)")}
    assert set(db.WORKER_COLUMNS) <= cols
    assert conn.execute("SELECT name FROM workers").fetchone()[0] == "Old"


# --- Haaris's notes (8 Dec): payslip figures list, fallbacks, settings ------------

def test_payslip_figures_list_for_app(client):
    p = client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11", "photo": (io.BytesIO(PNG), "p.png")},
                    content_type="multipart/form-data").get_json()
    # Haaris's saved answer for the sample photo: no "rest days worked" line on it. The pay check does not
    # use that figure (rest days come from the shifts), so it is stored but not listed for the worker.
    assert p["payslip_id"] == p["id"] and p["missing"] == [] and p["confidence"] == 0.83
    assert p["figures"] == [
        {"key": "basic_pay", "label": "Basic pay", "value": 1000.0, "unit": "$", "confidence": 0.83},
        {"key": "ot_hours", "label": "Overtime hours", "value": 40, "unit": "h", "confidence": 0.83},
        {"key": "ot_pay", "label": "Overtime pay", "value": 314.68, "unit": "$", "confidence": 0.83},
        {"key": "rest_day_pay", "label": "Rest day pay", "value": 0.0, "unit": "$", "confidence": 0.83},
        {"key": "deductions", "label": "Deductions", "value": 0.0, "unit": "$", "confidence": 0.83},
        {"key": "total_paid", "label": "Total paid", "value": 1314.68, "unit": "$", "confidence": 0.83},
    ]
    assert p["figures_raw"]["rest_days_worked"] is None
    assert p["check"]["owed_total"] == 360.14
    assert p["employer"] == "Sample Builders Pte Ltd"
    # what the payslip should show by Rahim's record: the app's "Your record" column
    assert p["check"]["record"] == {"basic_pay": 1000.0, "ot_hours": 76, "ot_pay": 597.9, "rest_day_pay": 76.92,
                                    "ph_pay": 0.0, "allowances": 0.0, "deductions": 0.0, "total": 1674.82,
                                    "shifts": 25,  # Mon 9 Nov is Deepavali: Rahim has it off
                                    "hourly": 5.24, "ot_rate": 7.87}
    assert round(p["check"]["record"]["total"] - 1314.68, 2) == p["check"]["owed"]
    # stored exactly as ai.extract_payslip() returned it
    assert p["figures_raw"]["basic"] == 1000 and p["figures_raw"]["net"] == 1314.68 and "basic_pay" not in p["figures_raw"]
    assert client.get(f"/api/payslips/{p['id']}").get_json()["figures"] == p["figures"]
    assert client.get("/api/workers/3/payslips").get_json()[-1]["figures"] == p["figures"]


def test_unread_figures_in_list(client, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module.ai, "extract_payslip", lambda path: {
        "month": "2026-11", "basic": 1000, "ot_hours": None, "ot_pay": 314.68, "rest_days_worked": None,
        "rest_day_pay": 0, "deductions": 0, "net": None, "confidence": 0.71, "missing": ["net", "ot_hours", "rest_days_worked"]})
    p = client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11", "photo": (io.BytesIO(PNG), "p.png")},
                    content_type="multipart/form-data").get_json()
    assert p["missing"] == ["ot_hours", "total_paid"]
    by_key = {f["key"]: f for f in p["figures"]}
    assert by_key["total_paid"]["value"] is None and by_key["total_paid"]["confidence"] == 0.0
    assert by_key["basic_pay"]["confidence"] == 0.71


def test_recheck_with_app_list(client):
    p = client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11", "photo": (io.BytesIO(PNG), "p.png")},
                    content_type="multipart/form-data").get_json()
    # the app sends its whole list back with the wrong line set to null ("not shown")
    edited = [dict(f, value=None) if f["key"] == "ot_pay" else f for f in p["figures"]]
    q = client.post(f"/api/payslips/{p['id']}/check", json={"figures": edited}).get_json()
    assert q["figures_raw"]["edited_by_worker"] == ["ot_pay"] and {f["key"]: f["value"] for f in q["figures"]}["ot_pay"] == 0
    typed = [dict(f, value=597.90) if f["key"] == "ot_pay" else f for f in p["figures"]]
    assert client.post(f"/api/payslips/{p['id']}/check", json={"figures": typed}).status_code == 400
    for bad in ([{"key": "salary", "value": 1}], [{"value": 1}], ["x"], {"confidence": 1}):
        r = client.post(f"/api/payslips/{p['id']}/check", json={"figures": bad})
        assert r.status_code == 400, bad


def test_no_payslip_has_empty_figures(client):
    p = client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11", "payment_method": "cash"}).get_json()
    assert p["figures"] == [] and p["missing"] == []


def test_ai_exceptions_do_not_crash_routes(client, monkeypatch):
    import app as app_module
    def boom(*a):
        raise RuntimeError("model crashed")
    monkeypatch.setattr(app_module.ai, "extract_payslip", boom)
    monkeypatch.setattr(app_module.ai, "transcribe", boom)
    monkeypatch.setattr(app_module.ai, "summarise_case", boom)
    r = client.post("/api/payslips", data={"worker_id": "3", "photo": (io.BytesIO(PNG), "p.png")},
                    content_type="multipart/form-data")
    assert r.status_code == 422 and r.get_json()["error"] == "photo_unreadable"
    sid = client.post("/api/shifts/checkin", json={"worker_id": 2}).get_json()["id"]
    r = client.post(f"/api/shifts/{sid}/voice", data={"audio": (io.BytesIO(b"x"), "v.webm")}, content_type="multipart/form-data")
    assert r.status_code == 502 and r.get_json()["error"] == "voice_failed"
    assert client.get(f"/api/shifts/{sid}").get_json()["note_text"] is None
    c = client.post("/api/cases", json={"worker_id": 3, "ngo": "TWC2"})
    assert c.status_code == 201 and c.get_json()["case"]["statement"]   # case builder's statement kept


def test_summary_none_keeps_builder_statement(client, monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module.ai, "summarise_case", lambda case: None)
    c = client.post("/api/cases", json={"worker_id": 3, "ngo": "TWC2"}).get_json()["case"]
    assert c["statement"].startswith("Rahim Uddin worked as a rebar worker")


def test_settings_passed_to_ai(monkeypatch):
    import importlib
    for k in ("GEMINI_MODEL", "DEMO_FALLBACK", "DEMO_MODE", "AI_BACKEND"):
        monkeypatch.delenv(k, raising=False)
    try:
        monkeypatch.setenv("DEMO_FALLBACK", "False")
        monkeypatch.setenv("AI_BACKEND", "Gemini")
        importlib.reload(config)
        assert os.environ["GEMINI_MODEL"] == "gemini-3.5-flash-lite"   # ai.py's own default is the retired model
        assert os.environ["DEMO_FALLBACK"] == "false" and os.environ["AI_BACKEND"] == "gemini"
        monkeypatch.delenv("DEMO_FALLBACK")
        importlib.reload(config)
        # the default when nothing sets it; a local .env (copied from .env.example) may set it itself
        env = config.BASE_DIR / ".env"
        if not (env.exists() and any(line.strip().startswith("DEMO_FALLBACK=")
                                     for line in env.read_text(encoding="utf-8").splitlines())):
            assert os.environ["DEMO_FALLBACK"] == "true"
    finally:
        monkeypatch.setenv("DEMO_MODE", "true")
        for k in ("GEMINI_MODEL", "DEMO_FALLBACK", "AI_BACKEND"):
            monkeypatch.delenv(k, raising=False)
        importlib.reload(config)


# --- Haaris's merge notes (8 Dec): an unread figure is unknown, not zero -------------

def test_missing_pay_lines_count_as_zero(client, monkeypatch):
    import app as app_module
    read = {"month": "2026-11", "basic": 1000.0, "ot_hours": 40, "ot_pay": 314.68, "rest_days_worked": None,
            "rest_day_pay": 0.0, "deductions": 0.0, "net": 1314.68, "confidence": 0.83, "missing": ["rest_days_worked"]}

    def post(fig):
        monkeypatch.setattr(app_module.ai, "extract_payslip", lambda path: dict(fig))
        return client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11", "photo": (io.BytesIO(PNG), "p.png")},
                           content_type="multipart/form-data").get_json()
    # no rest-day pay line: $0 paid, so the 15 Nov rest day worked is owed (same as a $0 line)
    p = post(dict(read, rest_day_pay=None, missing=["rest_days_worked", "rest_day_pay"]))
    assert p["check"]["owed_total"] == 360.14 and p["missing"] == []
    assert {f["key"]: f["value"] for f in p["figures"]}["rest_day_pay"] == 0
    assert [i["kind"] for i in p["check"]["items"]] == ["unpaid_overtime", "unpaid_rest_day"]
    assert not any(f["kind"].endswith("_unread") for f in p["check"]["flags"])
    # the worker still cannot type a number in: only a clearer photo can change a line
    r = client.post(f"/api/payslips/{p['id']}/check", json={"figures": [{"key": "rest_day_pay", "value": 50}]})
    assert r.status_code == 400 and r.get_json()["error"] == "figures_from_photo"
    # no overtime lines at all: no overtime paid, so all 76 logged hours are owed
    p = post(dict(read, ot_hours=None, ot_pay=None, missing=["ot_hours", "ot_pay"]))
    assert p["check"]["owed_total"] == round(597.90 + 76.92, 2) and p["missing"] == []
    # overtime pay read but not the hours: the hours come from the pay, nothing extra is claimed
    p = post(dict(read, ot_hours=None, missing=["ot_hours"]))
    assert p["check"]["owed_total"] == 360.14 and p["missing"] == ["ot_hours"]
    # basic pay is never set to $0 (that would claim the whole salary): it stays "not shown"
    p = post(dict(read, basic=None, missing=["basic"]))
    assert p["missing"] == ["basic_pay"] and not any(i["kind"] == "basic_underpaid" for i in p["check"]["items"])

def test_no_payslip_still_counts_as_unpaid(client):
    p = client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11", "payment_method": "cash"}).get_json()
    assert p["check"]["owed_total"] == round(round(76 * 7.8671, 2) + 76.92, 2)
    assert not [f for f in p["check"]["flags"] if f["kind"].endswith("_unread")]


def test_ai_package_import():
    import ai as ai_pkg
    from ai import ai as ai_module
    assert ai_pkg.extract_payslip is ai_module.extract_payslip and ai_pkg.summarise_case is ai_module.summarise_case
