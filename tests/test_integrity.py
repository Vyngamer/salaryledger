"""The record can't be bent: times from the phone, co-worker answers, sealed selfie photos, payslip figures
only from the photo, no made-up voice notes, and the pay rules' salary limit. Sign-in on, as in production.

The clock is fixed at Wed 9 Dec 2026, 21:05 (test_team.py). Rahim's last seeded shift ended on 7 Dec.
"""
import io
from datetime import datetime, timedelta

import pytest

import db
import rules
from ai import ai
from test_team import NOW, PNG, TUAS, client, h, t  # noqa: F401  (fixtures)

JPEG_A = b"\xff\xd8\xff\xe0" + b"A" * 64
JPEG_B = b"\xff\xd8\xff\xe0" + b"B" * 64


def checkin(client, token, taken_at=None, selfie=None):
    data = {"lat": str(TUAS[0]), "lng": str(TUAS[1])}
    if taken_at:
        data["taken_at"] = taken_at
    if selfie:
        data["selfie"] = (io.BytesIO(selfie), "s.jpg")
    return client.post("/api/shifts/checkin", data=data, content_type="multipart/form-data", headers=h(token))


# --- times sent by the phone -------------------------------------------------------------------

def test_checkin_time_cannot_be_faked(client, t):
    r = checkin(client, t["rahim"], "2026-12-09T23:00")
    assert r.status_code == 400 and r.get_json()["error"] == "time_in_future"
    r = checkin(client, t["rahim"], "2026-11-30T08:00")
    assert r.status_code == 400 and r.get_json()["error"] == "checkin_too_old"
    r = checkin(client, t["rahim"], "2026-12-07T09:00")          # inside the 7 Dec shift
    assert r.status_code == 400 and r.get_json()["error"] == "checkin_overlaps"
    s = checkin(client, t["rahim"], "2026-12-09T21:06").get_json()   # 1 minute ahead: the phone clock is a bit fast
    assert s["start"] == "2026-12-09T21:05" and s["start_set_by"] == "device"


def test_offline_checkin_is_marked_and_sealed(client, t):
    s = checkin(client, t["rahim"], "2026-12-09T07:58").get_json()
    assert s["start"] == "2026-12-09T07:58" and s["start_set_by"] == "offline"
    out = client.post(f"/api/shifts/{s['id']}/checkout", json={}, headers=h(t["rahim"])).get_json()
    assert out["end"] == "2026-12-09T21:05" and out["end_set_by"] == "device"
    conn = db.connect()
    row = db.row_dict(conn.execute("SELECT * FROM shifts WHERE id=?", (s["id"],)).fetchone())
    assert '"start_source":"offline"' in db.sealed_json(row)     # part of the hash
    assert client.get("/api/workers/3/verify", headers=h(t["rahim"])).get_json()["ok"] is True
    conn.execute("UPDATE shifts SET start_source=NULL WHERE id=?", (s["id"],))
    conn.commit()
    assert client.get("/api/workers/3/verify", headers=h(t["rahim"])).get_json()["ok"] is False


def test_checkout_time_cannot_be_faked(client, t):
    sid = checkin(client, t["rahim"], "2026-12-09T08:00").get_json()["id"]
    for body in ({"end": "2026-12-09T23:30"}, {"end": "2026-12-09T23:30", "set_by_worker": True}):
        r = client.post(f"/api/shifts/{sid}/checkout", json=body, headers=h(t["rahim"]))
        assert r.status_code == 400 and r.get_json()["error"] == "time_in_future", body
    # "Check out now" sent with an old time: the server's clock is the live check-out time
    out = client.post(f"/api/shifts/{sid}/checkout", json={"end": "2026-12-09T12:00"}, headers=h(t["rahim"])).get_json()
    assert out["end"] == "2026-12-09T21:05" and out["end_set_by"] == "device"


def test_no_shift_longer_than_a_day(client, t):
    sid = checkin(client, t["rahim"], "2026-12-08T07:00").get_json()["id"]
    r = client.post(f"/api/shifts/{sid}/checkout", json={"end": "2026-12-09T08:00", "set_by_worker": True},
                    headers=h(t["rahim"]))
    assert r.status_code == 400 and "24 hours" in r.get_json()["message"]
    r = client.post(f"/api/shifts/{sid}/manager-checkout", json={"end": "2026-12-09T08:00", "reason": "forgot"},
                    headers=h(t["manager"]))
    assert r.status_code == 400
    r = client.post(f"/api/shifts/{sid}/checkout", json={"end": "2026-12-08T19:00", "set_by_worker": True,
                                                         "reason": "forgot"}, headers=h(t["rahim"]))
    assert r.status_code == 200 and r.get_json()["end_set_by"] == "worker"


def test_manager_end_not_in_the_future(client, t):
    sid = checkin(client, t["rahim"], "2026-12-09T08:00").get_json()["id"]
    r = client.post(f"/api/shifts/{sid}/report", json={"manager_end": "2026-12-09T23:00", "report": "Left late"},
                    headers=h(t["manager"]))
    assert r.status_code == 400 and r.get_json()["error"] == "time_in_future"


# --- co-workers ---------------------------------------------------------------------------------

def test_coworker_answers_once_and_stays_anonymous(client, t):
    sid = db.connect().execute("SELECT id FROM shifts WHERE worker_id=3 AND start LIKE '2026-12-07%'").fetchone()[0]
    before = client.get(f"/api/shifts/{sid}", headers=h(t["rahim"])).get_json()["coworker_confirms"]
    assert client.post(f"/api/shifts/{sid}/coworker", json={}, headers=h(t["suresh"])).status_code == 201
    for decision in ("confirm", "deny"):
        r = client.post(f"/api/shifts/{sid}/coworker", json={"decision": decision}, headers=h(t["suresh"]))
        assert r.status_code == 409 and r.get_json()["error"] == "already_answered"
    assert client.get(f"/api/shifts/{sid}", headers=h(t["rahim"])).get_json()["coworker_confirms"] == before + 1
    rows = db.connect().execute("SELECT * FROM confirmations WHERE shift_id=? AND voter IS NOT NULL", (sid,)).fetchall()
    assert len(rows) == 1 and len(rows[0]["voter"]) == 64 and "4" not in (rows[0]["note"] or "")


# --- selfie photos ------------------------------------------------------------------------------

def test_selfie_photo_is_sealed(client, t):
    s = checkin(client, t["rahim"], "2026-12-09T08:00", JPEG_A).get_json()
    client.post(f"/api/shifts/{s['id']}/checkout", data={"selfie": (io.BytesIO(JPEG_B), "o.jpg")},
                content_type="multipart/form-data", headers=h(t["rahim"]))
    assert client.get("/api/workers/3/verify", headers=h(t["rahim"])).get_json()["ok"] is True
    path = db.connect().execute("SELECT selfie_path FROM shifts WHERE id=?", (s["id"],)).fetchone()[0]
    import config
    (config.UPLOAD_DIR / path).write_bytes(JPEG_B)          # someone swaps the photo on the server
    v = client.get("/api/workers/3/verify", headers=h(t["rahim"])).get_json()
    assert v["ok"] is False and "check-in selfie photo was changed after sealing" in v["broken"][0]["problems"]


WEBM = b"\x1aE\xdf\xa3" + b"V" * 64


def test_voice_note_instead_of_selfie_is_proof_and_sealed(client, t):
    # Camera not working: the worker records a voice note at check-in and at check-out instead.
    r = client.post("/api/shifts/checkin", data={"lat": str(TUAS[0]), "lng": str(TUAS[1]), "taken_at": "2026-12-09T08:00",
                                                 "audio": (io.BytesIO(WEBM), "in.webm")},
                    content_type="multipart/form-data", headers=h(t["rahim"]))
    s = r.get_json()
    assert r.status_code == 201 and s["proof_in"] == "voice" and s["selfie_path"] is None
    assert s["start_voice_path"].startswith("voice/")
    live = client.get("/api/team/live", headers=h(t["manager"])).get_json()
    assert [w["proof"] for w in live["workers"] if w["id"] == 3] == ["voice"]
    out = client.post(f"/api/shifts/{s['id']}/checkout", data={"audio": (io.BytesIO(WEBM + b"2"), "out.webm")},
                      content_type="multipart/form-data", headers=h(t["rahim"])).get_json()
    assert out["proof_out"] == "voice" and out["end_voice_path"].startswith("voice/") and out["sealed"]
    assert client.get("/api/workers/3/verify", headers=h(t["rahim"])).get_json()["ok"] is True
    import config
    (config.UPLOAD_DIR / out["start_voice_path"]).write_bytes(b"someone else")   # swapped on the server
    v = client.get("/api/workers/3/verify", headers=h(t["rahim"])).get_json()
    assert v["ok"] is False and "check-in voice note was changed after sealing" in v["broken"][0]["problems"]


def test_selfie_is_still_the_proof_when_sent(client, t):
    s = checkin(client, t["rahim"], "2026-12-09T08:00", JPEG_A).get_json()
    assert s["proof_in"] == "selfie" and s["proof_out"] is None


def test_same_selfie_again_is_flagged(client, t):
    first = checkin(client, t["rahim"], "2026-12-09T07:00", JPEG_A).get_json()
    assert first["selfie_reused"] is False
    client.post(f"/api/shifts/{first['id']}/checkout", json={"end": "2026-12-09T08:00", "set_by_worker": True},
                headers=h(t["rahim"]))
    again = checkin(client, t["rahim"], "2026-12-09T09:00", JPEG_A).get_json()
    assert again["selfie_reused"] is True
    A = client.get("/api/team/alerts", headers=h(t["manager"])).get_json()
    assert [a["shift_id"] for a in A if a["kind"] == "selfie"] == [again["id"]]
    assert client.get(f"/api/shifts/{first['id']}", headers=h(t["rahim"])).get_json()["selfie_reused"] is False


# --- AI ------------------------------------------------------------------------------------------

def test_failed_voice_note_is_never_made_up(monkeypatch, tmp_path):
    def down(parts):
        raise ai.AIError("HTTP Error 503")
    monkeypatch.setattr(ai, "call_gemini", down)
    monkeypatch.setattr(ai.time, "sleep", lambda s: None)
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    audio = tmp_path / "v.webm"
    audio.write_bytes(b"webm")
    monkeypatch.setenv("DEMO_FALLBACK", "false")
    with pytest.raises(ai.AIBusy):
        ai.transcribe(str(audio), "bn")
    monkeypatch.setenv("DEMO_FALLBACK", "true")   # on stage only: the saved answer keeps the demo going
    assert ai.transcribe(str(audio), "bn")["english"]


# --- pay rules ------------------------------------------------------------------------------------

def shifts(n, hours):
    return [{"id": i, "start": f"2026-11-{i:02d}T08:00", "end": (datetime(2026, 11, i, 8) + timedelta(hours=hours)).isoformat(),
             "break_min": 0, "rest_day": False} for i in range(2, 2 + n)]


def test_printed_basic_above_contract_sets_the_rate():
    fig = {"basic": 1200, "ot_hours": 0, "ot_pay": 0, "rest_day_pay": 0, "deductions": 0, "net": 1200}
    c = rules.check_pay(shifts(1, 10), fig, 1000)        # 2 OT hours at 1.5 x 12 x 1200 / 2288
    assert c["rates"]["hourly"] == round(12 * 1200 / 2288, 4) and c["owed"] == round(2 * 1.5 * 12 * 1200 / 2288, 2)
    assert not [i for i in c["items"] if i["kind"] == "basic_underpaid"] and c["record"]["basic_pay"] == 1200


def test_above_part4_salary_gets_no_overtime_claim():
    fig = {"basic": 10000, "ot_hours": 0, "ot_pay": 0, "rest_day_pay": 0, "deductions": 0, "net": 10000}
    c = rules.check_pay(shifts(5, 12), fig, 10000)
    assert c["owed"] == 0 and c["items"] == [] and c["status"] == "unknown"
    assert {"kind": "above_part4", "limit": 4500} in c["flags"]
    c = rules.check_pay(shifts(5, 12), dict(fig, basic=9000), 10000)   # basic still checked
    assert [i["kind"] for i in c["items"]] == ["basic_underpaid"] and c["owed"] == 1000


def test_no_rest_day_line_is_not_unknown():
    fig = {"basic": 1000, "ot_hours": 2, "ot_pay": 15.73, "rest_day_pay": None, "deductions": 0, "net": 1015.73}
    c = rules.check_pay(shifts(1, 10), fig, 1000)        # no rest day worked: the unread line doesn't matter
    assert c["status"] == "paid_correctly"


def test_voice_note_read_by_gemini_first_trained_reader_as_fallback(monkeypatch):
    good = '{"english": "Started 8am", "start": "08:00", "end": null, "break_min": null, "issue": "none"}'
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    monkeypatch.setenv("AI_BACKEND", "saksi")
    monkeypatch.setattr(ai.time, "sleep", lambda s: None)
    asked = []
    monkeypatch.setattr(ai, "call_gemini", lambda parts: asked.append("gemini") or good)
    monkeypatch.setattr(ai, "call_saksi", lambda p: asked.append("saksi") or good)
    assert ai._read_note("TASK: note\nlang: bn\n...")["start"] == "08:00" and asked == ["gemini"]

    def down(parts):
        raise ai.AIError("HTTP Error 503")
    asked.clear()
    monkeypatch.setattr(ai, "call_gemini", down)
    assert ai._read_note("TASK: note\nlang: bn\n...")["issue"] == "none" and asked == ["saksi"]
    monkeypatch.setattr(ai, "call_saksi", lambda p: '{"english": "x", "issue": "made_up"}')
    with pytest.raises(ai.AIError):
        ai._read_note("TASK: note\nlang: bn\n...")


def test_same_gps_point_again_is_flagged(client, t):
    """A fake-location app sends the very same point every day; a real GPS fix moves a little."""
    first = checkin(client, t["rahim"], "2026-12-09T07:00").get_json()
    assert first["location_reused"] is False
    client.post(f"/api/shifts/{first['id']}/checkout", json={"end": "2026-12-09T08:00", "set_by_worker": True},
                headers=h(t["rahim"]))
    again = checkin(client, t["rahim"], "2026-12-09T09:00").get_json()        # TUAS again, to every decimal
    assert again["location_reused"] is True
    A = client.get("/api/team/alerts", headers=h(t["manager"])).get_json()
    assert [a["shift_id"] for a in A if a["kind"] == "location"] == [again["id"]]


def test_lunch_break_taken_off_unless_the_worker_said_otherwise(client, t):
    """The app shows "Lunch break: 1h, unpaid", so a sealed shift of 6 hours or more takes it off; a voice
    note saying there was no break wins; a short shift has none."""
    def shift(start, end, facts=None):
        sid = checkin(client, t["rahim"], start).get_json()["id"]
        if facts:
            conn = db.connect()
            conn.execute("UPDATE shifts SET note_facts=? WHERE id=?", (facts, sid))
            conn.commit()
        return client.post(f"/api/shifts/{sid}/checkout", json={"end": end, "set_by_worker": True},
                           headers=h(t["rahim"])).get_json()
    long_day = shift("2026-12-08T08:00", "2026-12-08T20:00")
    assert long_day["break_min"] == 60 and long_day["hours"] == 11
    no_lunch = shift("2026-12-09T06:00", "2026-12-09T13:00", '{"break_min": 0, "issue": "no_break"}')
    assert no_lunch["break_min"] == 0 and no_lunch["hours"] == 7
    short = shift("2026-12-09T14:00", "2026-12-09T18:00")
    assert short["break_min"] == 0


def test_worker_can_stop_sharing_a_case(client, t):
    case_id = client.post("/api/cases", json={"worker_id": 3, "ngo": "TWC2"}, headers=h(t["rahim"])).get_json()["id"]
    assert client.get(f"/api/cases/{case_id}", headers=h(t["twc2"])).status_code == 200
    assert client.get("/api/workers/3/shifts", headers=h(t["twc2"])).status_code == 200
    assert client.post(f"/api/cases/{case_id}/withdraw", headers=h(t["twc2"])).status_code == 403   # not the NGO
    assert client.post(f"/api/cases/{case_id}/withdraw", headers=h(t["suresh"])).status_code == 403  # nor another worker
    r = client.post(f"/api/cases/{case_id}/withdraw", headers=h(t["rahim"]))
    assert r.status_code == 200 and r.get_json()["status"] == "withdrawn"
    for path in (f"/api/cases/{case_id}", f"/api/cases/{case_id}/export", "/api/workers/3/shifts", "/api/workers/3/payslips"):
        assert client.get(path, headers=h(t["twc2"])).status_code == 403, path
    assert client.post(f"/api/cases/{case_id}/status", json={"status": "reviewing"}, headers=h(t["twc2"])).status_code == 403
    assert case_id not in [c["id"] for c in client.get("/api/cases", headers=h(t["twc2"])).get_json()]
    assert client.get(f"/api/cases/{case_id}", headers=h(t["rahim"])).get_json()["status"] == "withdrawn"
