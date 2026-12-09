"""Work hours per group and the 15-minute check-in / check-out buffer (groups.schedule_for, db.schedule_marks).
Clock fixed at Wed 9 Dec 2026, 21:05 (test_team.py). Rahim (worker 3) is in Group A; his last seeded shift
ended on 7 Dec, so he can check in today with a phone time (taken_at)."""
import db
import groups
import rules
from test_integrity import checkin
from test_team import client, h, t, verify  # noqa: F401  (fixtures)


def group_a(client, boss):
    gs = client.get("/api/team/groups", headers=h(boss)).get_json()["groups"]
    return next(g for g in gs if g["name"] == "Group A")


def set_hours(client, t, start="08:30", end="17:30", sat=None):
    ga = group_a(client, t["boss"])
    r = client.put(f"/api/team/groups/{ga['id']}", json={"work_start": start, "work_end": end, "work_end_sat": sat},
                   headers=h(t["boss"]))
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def shift(client, t, start, end=None):
    s = checkin(client, t["rahim"], start).get_json()
    if end:
        r = client.post(f"/api/shifts/{s['id']}/checkout", json={"end": end, "set_by_worker": True, "reason": "forgot"},
                        headers=h(t["rahim"]))
        assert r.status_code == 200, r.get_json()
        s = r.get_json()
    return s


def test_group_work_hours_saved_and_validated(client, t):
    g = set_hours(client, t)
    assert (g["work_start"], g["work_end"]) == ("08:30", "17:30") and g["hours"]["end_sat"] == "17:30"
    ga = g["id"]
    for bad in ({"work_start": "8.30"}, {"work_end": "25:00"}, {"work_end_sat": 830}, {"work_start": "8:30"}):
        r = client.put(f"/api/team/groups/{ga}", json=bad, headers=h(t["boss"]))
        assert r.status_code == 400 and "must be HH:MM" in r.get_json()["message"], bad
    r = client.put(f"/api/team/groups/{ga}", json={"work_start": ""}, headers=h(t["boss"]))
    assert r.get_json()["work_start"] is None and r.get_json()["hours"]["start"] == "08:00"   # company default
    assert client.put(f"/api/team/groups/{ga}", json={"work_start": "07:00"}, headers=h(t["manager"])).status_code == 403


def test_checkin_seals_the_schedule_on_the_shift(client, t):
    set_hours(client, t)
    s = shift(client, t, "2026-12-09T08:40", "2026-12-09T17:30")
    assert (s["sched_start"], s["sched_end"]) == ("08:30", "17:30")
    row = db.row_dict(db.connect().execute("SELECT * FROM shifts WHERE id=?", (s["id"],)).fetchone())
    sealed = db.sealed_json(row)
    assert '"sched_start":"08:30"' in sealed and '"sched_end":"17:30"' in sealed
    assert client.get("/api/workers/3/verify", headers=h(t["rahim"])).get_json()["ok"] is True


def test_old_shifts_without_schedule_keep_their_hash(client, t):
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM shifts WHERE worker_id=3 AND sched_start IS NOT NULL").fetchone()[0] == 0
    v = client.get("/api/workers/3/verify", headers=h(t["rahim"])).get_json()
    assert v["ok"] is True and v["checked"] >= 141


def test_late_only_after_buffer(client, t):
    set_hours(client, t)
    assert shift(client, t, "2026-12-09T08:45")["late_min"] == 0
    conn = db.connect()
    conn.execute("DELETE FROM shifts WHERE worker_id=3 AND end IS NULL")
    assert shift(client, t, "2026-12-09T08:46")["late_min"] == 16
    marks = db.schedule_marks({"start": "2026-12-09T08:47", "sched_start": "08:30"})
    assert marks == {"late_min": 17, "early_min": 0}   # counted from the start time, not from 8:45


def test_left_early_only_before_buffer(client, t):
    m = lambda end: db.schedule_marks({"start": "2026-12-09T08:30", "end": end, "sched_start": "08:30", "sched_end": "17:30"})  # noqa: E731
    assert m("2026-12-09T17:15")["early_min"] == 0
    assert m("2026-12-09T17:10")["early_min"] == 20
    assert m("2026-12-09T17:45")["early_min"] == 0
    # overtime against the same hours (feature 4): 17:45 none, 17:46 counts 16 minutes
    for end, ot in (("17:45", 0), ("17:46", 16)):
        s = {"id": 1, "start": "2026-12-09T08:30", "end": f"2026-12-09T{end}", "break_min": 60, "sched_end": "17:30"}
        assert round(rules.logged([s])["ot_hours"] * 60) == ot


def test_rest_day_and_public_holiday_never_late(client, t):
    from datetime import date
    w = {"id": 3, "group_id": None}
    conn = db.connect()
    assert groups.schedule_for(conn, w, date(2026, 12, 13)) is None    # Sunday
    assert groups.schedule_for(conn, w, date(2026, 12, 25)) is None    # Christmas Day
    assert groups.schedule_for(conn, w, date(2026, 12, 12)) == {"start": "08:00", "end": "17:00"}  # Saturday, default
    assert db.schedule_marks({"start": "2026-12-13T11:00", "sched_start": None})["late_min"] == 0


def test_saturday_end_and_company_default(client, t):
    from datetime import date
    set_hours(client, t, "08:30", "17:30", "12:30")
    conn = db.connect()
    rahim = db.row_dict(conn.execute("SELECT * FROM workers WHERE id=3").fetchone())
    assert groups.schedule_for(conn, rahim, date(2026, 12, 12)) == {"start": "08:30", "end": "12:30"}
    assert groups.schedule_for(conn, rahim, date(2026, 12, 11)) == {"start": "08:30", "end": "17:30"}
    no_group = {"id": 99, "group_id": None}
    assert groups.schedule_for(conn, no_group, date(2026, 12, 11)) == {"start": "08:00", "end": "17:00"}


def test_changing_group_hours_does_not_change_sealed_shift(client, t):
    set_hours(client, t)
    s = shift(client, t, "2026-12-09T08:30", "2026-12-09T17:40")    # 10 min past 17:30: within the grace
    before = rules.logged(db.worker_shifts(db.connect(), 3, "2026-12"))
    set_hours(client, t, "08:30", "18:30")
    after_rows = db.worker_shifts(db.connect(), 3, "2026-12")
    assert next(x for x in after_rows if x["id"] == s["id"])["sched_end"] == "17:30"
    assert rules.logged(after_rows)["ot_hours"] == before["ot_hours"]
    assert client.get("/api/workers/3/verify", headers=h(t["rahim"])).get_json()["ok"] is True


def test_late_alert_for_supervisor_only_own_group(client, t):
    set_hours(client, t)
    s = shift(client, t, "2026-12-09T08:50")
    tan = client.get("/api/team/alerts?as=manager", headers=h(t["manager"])).get_json()
    late = [a for a in tan if a["kind"] == "late"]
    assert [a["id"] for a in late] == [f"late-{s['id']}"]
    assert late[0]["level"] == "grey" and late[0]["p"] == {"min": 20, "time": "08:30", "in": "08:50"}
    sup2 = verify(client, eno="M00013")["token"]
    assert not [a for a in client.get("/api/team/alerts?as=manager", headers=h(sup2)).get_json() if a["kind"] == "late"]
    live = client.get("/api/team/live", headers=h(t["manager"])).get_json()
    rahim = next(w for w in live["workers"] if w["id"] == 3)
    assert rahim["late_min"] == 20 and rahim["sched_end"] == "17:30" and rahim["normal_end"] == "2026-12-09T17:30"


def test_worker_detail_returns_schedule(client, t):
    set_hours(client, t)
    sch = client.get("/api/workers/3", headers=h(t["rahim"])).get_json()["schedule"]
    assert sch == {"start": "08:30", "end": "17:30", "until": "08:45", "buffer_min": 15, "ot_grace_min": 15}


def test_rahim_seeded_shifts_have_no_late_labels(client, t):
    shifts = db.worker_shifts(db.connect(), 3)
    assert len(shifts) >= 141 and all(s["late_min"] == 0 and s["early_min"] == 0 for s in shifts)
