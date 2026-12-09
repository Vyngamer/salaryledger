"""Team screens for a manager and the project director ("boss") in the worker app (static/js/team.js),
also usable by the manager dashboard.

    GET  /api/team/summary?as=manager|boss   {now, me: {name, title}, alert_count}
    GET  /api/team/live                      {now, site, workers: [...]}: who is on site now
    GET  /api/team/alerts?as=manager|boss    [{id, level, kind, worker_id, worker_name, shift_id, title, sub, action, p, ...}]
    POST /api/team/alerts/<id>/dismiss       {ok}
    GET  /api/team/workers/<id>              {site, ot_month, to_confirm}
    GET  /api/team/to-confirm                shifts waiting for the manager (48 h, then the worker's record stands)
    GET  /api/team/sites                     {today, sites, workers}
    POST /api/team/sites, PUT /api/team/sites/<id>, POST /api/team/sites/<id>/day-pass
    GET  /api/team/overview                  the project director's view of every manager's team

Every list covers only the caller's own employer (staff.org == workers.employer). Payslips, pay and
cases never appear here: an employer sees times, places and selfies only. Alerts are worked out on
each read from the shifts, so they are always current; dismissing one hides it for that person only.
"""
import json
import math
import re
from datetime import timedelta

from flask import Blueprint, g, jsonify, request

import claims
import config
import db
import groups
import rules
import sites
from common import body, fail, get_db

team_bp = Blueprint("team", __name__)

LEVEL_ORDER = {"red": 0, "amber": 1, "grey": 2}
BREAK_MIN = 60          # the app's normal lunch break, used for the normal end of the day
FORGOT_AFTER_H = 2      # an open shift this long past its normal end: "may have forgotten to check out"
DUE_WITHIN_H = 12       # a shift to confirm with less time than this left shows as an alert
LAPSED_DAYS = 7         # shifts that went to no reply in the last week stay on the confirm list


# --- who and where -------------------------------------------------------------

def caller():
    return g.get("who")


def org():
    """The caller's employer. With sign-in switched off (AUTH_REQUIRED=false): ?org=, else the first
    manager's employer, so the screens work in local testing."""
    w = caller()
    if w and w["kind"] == "staff":
        return w["row"].get("org")
    conn = get_db()
    name = request.args.get("org")
    if name:
        return name
    row = conn.execute("SELECT org FROM staff WHERE role IN ('manager','director') ORDER BY id LIMIT 1").fetchone()
    return row["org"] if row else None


def staff_id():
    w = caller()
    return w["id"] if w and w["kind"] == "staff" else 0


def hm(iso):
    return iso[11:16] if iso else None


def first(name):
    return str(name or "").split(" ")[0]


def org_workers(conn, employer, scoped=True):
    """The employer's workers the caller may see: a Site Supervisor only their own group (groups.scope)."""
    rows = [dict(r) for r in conn.execute("SELECT * FROM workers WHERE employer=? ORDER BY id", (employer,))]
    allowed = groups.scope(conn, employer) if scoped else None
    return rows if allowed is None else [w for w in rows if w["id"] in allowed]


def get_org_worker(conn, worker_id, employer):
    w = conn.execute("SELECT * FROM workers WHERE id=? AND employer=?", (worker_id, employer)).fetchone()
    allowed = groups.scope(conn, employer) if w is not None else None
    if w is None or (allowed is not None and worker_id not in allowed):
        fail(404, "worker not found")
    return dict(w)


def main_site(conn, employer, ids=None):
    """The site most of these workers (default: all the employer's) belong to (the Live screen's title), or None."""
    if ids is not None:
        if not ids:
            return None
        marks = ",".join("?" * len(ids))
        row = conn.execute(f"SELECT s.*, COUNT(sw.worker_id) AS n FROM sites s JOIN site_workers sw ON sw.site_id=s.id "
                           f"WHERE s.org=? AND sw.worker_id IN ({marks}) GROUP BY s.id ORDER BY n DESC, s.id LIMIT 1",
                           (employer, *ids)).fetchone()
        return dict(row) if row else None
    row = conn.execute("SELECT s.*, COUNT(sw.worker_id) AS n FROM sites s LEFT JOIN site_workers sw ON sw.site_id=s.id "
                       "WHERE s.org=? GROUP BY s.id ORDER BY n DESC, s.id LIMIT 1", (employer,)).fetchone()
    return dict(row) if row else None


# --- each worker's day ------------------------------------------------------------

def today_shift(conn, worker_id, today):
    """The shift still open (even from yesterday), else today's latest."""
    row = conn.execute("SELECT * FROM shifts WHERE worker_id=? AND end IS NULL ORDER BY start DESC LIMIT 1",
                       (worker_id,)).fetchone()
    if row is None:
        row = conn.execute("SELECT * FROM shifts WHERE worker_id=? AND substr(start,1,10)=? "
                           "ORDER BY start DESC LIMIT 1", (worker_id, today)).fetchone()
    return dict(row) if row else None


def normal_end(worker, start, shift=None):
    """When the day should end: the work hours sealed on the shift at check-in, else check-in + the normal day."""
    if shift and shift.get("sched_end"):
        return rules.designated_end({"start": start, "sched_end": shift["sched_end"]})
    hours = worker.get("hours_per_day") or config.NORMAL_DAY_HOURS
    return db.parse_time(start) + timedelta(hours=hours, minutes=BREAK_MIN)


def direction(site, lat, lng):
    """Compass direction (0, 45, ... 315 degrees) from the site to an away worker, for the Live map.
    The manager never gets a worker's exact position: the app promises workers their manager sees only
    times and selfies, so the map places an away worker by this rough direction and the distance."""
    if not site or lat is None or lng is None:
        return None
    dy = lat - site["lat"]
    dx = (lng - site["lng"]) * math.cos(math.radians(site["lat"]))
    return round(math.degrees(math.atan2(dx, dy)) % 360 / 45) % 8 * 45


def live_worker(conn, worker, now):
    """One card on the Live screen."""
    today = now.date().isoformat()
    out = {"id": worker["id"], "name": worker["name"], "shift_id": None, "start": None, "end": None,
           "state": "not_in", "now": db.iso(now), "site": worker.get("site"), "selfie": False, "proof": None, "voice": None,
           "normal_end": None, "worked_min": None, "end_set_by": None, "day_pass": None, "direction": None,
           "sched_start": None, "sched_end": None, "late_min": 0, "early_min": 0}
    s = today_shift(conn, worker["id"], today)
    if s is None:
        return out
    loc = sites.check(conn, worker, s["lat"], s["lng"], s["start"][:10])
    # voice stays None: the app promises workers that their manager never hears or reads their voice notes.
    out.update(shift_id=s["id"], start=s["start"], end=s["end"], selfie=bool(s["selfie_path"]),
               proof=db.proof_kind(s["selfie_path"], s["start_voice_path"]),
               normal_end=db.iso(normal_end(worker, s["start"], s)),
               sched_start=s.get("sched_start"), sched_end=s.get("sched_end"), **db.schedule_marks(s),
               end_set_by={"set_by_worker": "worker", "manager": "manager"}.get(s["end_source"], "device" if s["end"] else None),
               day_pass=loc.get("day_pass"))
    if s["end"]:
        mins = (db.parse_time(s["end"]) - db.parse_time(s["start"])).total_seconds() / 60 - (s["break_min"] or 0)
        out.update(state="out", worked_min=max(0, round(mins)))
        return out
    if loc["result"] == "not_at_usual_site":
        out.update(state="away", distance_km=round(loc["distance_m"] / 1000, 1) if loc.get("distance_m") is not None else None,
                   distance_m=loc.get("distance_m"), direction=direction(sites.worker_site(conn, worker), s["lat"], s["lng"]))
    else:  # on site, or no location to compare (the server still has the check-in selfie)
        out.update(state="on_site", distance_m=loc.get("distance_m"))
    return out


def month_ot(conn, worker_id, month):
    return rules.logged(db.worker_shifts(conn, worker_id, month), before=db.week_before(conn, worker_id, month))["ot_hours"]


def to_confirm_rows(conn, employer, now):
    """Sealed shifts waiting for the manager, soonest deadline first; then reported ones; then lapsed ones."""
    db.apply_confirm_rule(conn)
    out = []
    allowed = groups.scope(conn, employer)
    rows = conn.execute(
        "SELECT s.*, w.name FROM shifts s JOIN workers w ON w.id=s.worker_id "
        "WHERE w.employer=? AND s.hash IS NOT NULL AND s.status IN ('pending','no_reply','disputed') ORDER BY s.end",
        (employer,)).fetchall()
    for r in rows:
        if allowed is not None and r["worker_id"] not in allowed:
            continue
        end = db.parse_time(r["end"])
        mins = (end - db.parse_time(r["start"])).total_seconds() / 60 - (r["break_min"] or 0)
        item = {"shift_id": r["id"], "worker_id": r["worker_id"], "name": r["name"], "start": r["start"],
                "end": r["end"], "worked_min": max(0, round(mins)), "hours_left": None, "tag": None,
                "reason": r["end_reason"], "lapsed": False, "reported": False}
        if r["end_source"] == "set_by_worker":
            item["tag"] = "tm_tag_worker_added"
        elif r["end_source"] == "manager":
            item["tag"] = "tm_tag_mgr_ended"
        if r["status"] == "pending":
            left = config.CONFIRM_HOURS - (now - end).total_seconds() / 3600
            item["hours_left"] = max(0, int(left))
        elif r["status"] == "no_reply":
            if (now - end).days > LAPSED_DAYS:
                continue
            item["lapsed"] = True
        else:  # disputed: show it as reported while the report is fresh
            d = conn.execute("SELECT * FROM disputes WHERE shift_id=? AND status='open' ORDER BY id DESC LIMIT 1",
                             (r["id"],)).fetchone()
            if d is None or (now - db.parse_time(d["created_at"])).total_seconds() > config.CONFIRM_HOURS * 3600:
                continue
            item.update(reported=True, manager_end=d["manager_end"])
        out.append(item)
    out.sort(key=lambda x: (x["lapsed"], x["reported"], x["hours_left"] if x["hours_left"] is not None else 999))
    return out


# --- alerts ---------------------------------------------------------------------------

def alert(kind, level, worker, title, sub, action, p, **extra):
    return {"id": extra.pop("id"), "level": level, "kind": kind, "worker_id": worker["id"],
            "worker_name": worker["name"], "shift_id": extra.pop("shift_id", None), "title": title, "sub": sub,
            "action": action, "dispute_id": extra.pop("dispute_id", None), "p": p, **extra}


def build_alerts(conn, employer, boss, now):
    claims.advance(conn, now)  # pay claims whose time ran out move on before the list is drawn
    today = now.date().isoformat()
    month = today[:7]
    cap = config.OT_MONTHLY_CAP
    out = []
    allowed = groups.scope(conn, employer)
    for w in org_workers(conn, employer):
        name = first(w["name"])
        L = live_worker(conn, w, now)
        s = today_shift(conn, w["id"], today)
        if L["state"] == "away":
            km = L.get("distance_km")
            out.append(alert("away", "red", w, f"{name} checked in {km} km from {w.get('site') or 'the site'}",
                             f"{hm(L['start'])}", "open_record",
                             {"km": km, "site": w.get("site"), "date": L["start"][:10], "time": hm(L["start"])},
                             id=f"away-{L['shift_id']}", shift_id=L["shift_id"]))
        # Checked in after the start time + the buffer: a label only, pay is never docked for it.
        if s and s["start"][:10] == today and L.get("late_min"):
            out.append(alert("late", "grey", w, f"{name} checked in {L['late_min']} min late",
                             f"Starts {s['sched_start']} · checked in {hm(s['start'])}", "open_record",
                             {"min": L["late_min"], "time": s["sched_start"], "in": hm(s["start"])},
                             id=f"late-{s['id']}", shift_id=s["id"]))
        if s and not s["end"]:
            open_min = round((now - db.parse_time(s["start"])).total_seconds() / 60)
            past = (now - normal_end(w, s["start"], s)).total_seconds() / 3600
            if open_min > config.MAX_DAY_HOURS * 60:
                out.append(alert("over12", "red", w, f"{name} has worked over {config.MAX_DAY_HOURS:g} hours",
                                 f"Open since {hm(s['start'])}", "help_out", {"time": hm(s["start"]), "min": open_min},
                                 id=f"over12-{s['id']}", shift_id=s["id"]))
            elif past >= FORGOT_AFTER_H:
                out.append(alert("forgot", "amber", w, f"{name} may have forgotten to check out",
                                 f"Normal end {hm(db.iso(normal_end(w, s['start'], s)))} · {int(past)}h past", "help_out",
                                 {"time": hm(db.iso(normal_end(w, s["start"], s))), "h": int(past)},
                                 id=f"forgot-{s['id']}", shift_id=s["id"]))
        elif s is None and now.weekday() != 6:  # Sunday is the rest day
            out.append(alert("notin", "grey", w, f"{name} hasn't checked in today", "No check-in yet", None, {},
                             id=f"notin-{w['id']}-{today}"))
        # The very same selfie photo as an earlier shift: someone may be checking in for the worker.
        since = (now - timedelta(days=LAPSED_DAYS)).date().isoformat()
        for r in conn.execute("SELECT * FROM shifts WHERE worker_id=? AND start>=? AND "
                              "(selfie_sha256 IS NOT NULL OR end_selfie_sha256 IS NOT NULL) ORDER BY start",
                              (w["id"], since)).fetchall():
            if db.selfie_reused(conn, dict(r)):
                out.append(alert("selfie", "amber", w, f"{name} sent the same selfie photo as before",
                                 f"{r['start'][:10]} · ask to see them on site", None, {"date": r["start"][:10]},
                                 id=f"selfie-{r['id']}", shift_id=r["id"]))
        # The very same GPS point as an earlier check-in, to every decimal: a fake-location app, most likely.
        for r in conn.execute("SELECT * FROM shifts WHERE worker_id=? AND start>=? AND lat IS NOT NULL ORDER BY start",
                              (w["id"], since)).fetchall():
            if db.location_reused(conn, dict(r)):
                out.append(alert("location", "amber", w, f"{name}'s location was exactly the same as before",
                                 f"{r['start'][:10]} · a fake-location app? Ask to see them on site", None,
                                 {"date": r["start"][:10]}, id=f"location-{r['id']}", shift_id=r["id"]))
        ot = month_ot(conn, w["id"], month)
        if ot >= cap - 8:
            out.append(alert("ot72", "amber", w, f"{name}'s overtime near the {cap:g} h limit", f"{ot:g}h this month",
                             "open_worker", {"h": round(ot, 1)}, id=f"ot72-{w['id']}-{month}"))
    for c in to_confirm_rows(conn, employer, now):
        if c["lapsed"] or c["reported"]:
            continue
        w = {"id": c["worker_id"], "name": c["name"]}
        if c["tag"] == "tm_tag_worker_added":
            out.append(alert("added", "amber", w, f"{first(c['name'])} added their own finish time",
                             f"{c['end'][:10]} · {hm(c['end'])}", "confirm",
                             {"date": c["end"][:10], "time": hm(c["end"]), "reason": c["reason"]},
                             id=f"added-{c['shift_id']}", shift_id=c["shift_id"]))
        elif c["hours_left"] is not None and c["hours_left"] < DUE_WITHIN_H:
            out.append(alert("due", "amber", w, f"Confirm {first(c['name'])}'s {c['start'][:10]} hours",
                             f"{c['hours_left']} hours left before {config.CONFIRM_HOURS:g} h", "confirm",
                             {"date": c["start"][:10], "h": c["hours_left"]},
                             id=f"due-{c['shift_id']}", shift_id=c["shift_id"]))
    if boss:
        for d in conn.execute(
                "SELECT d.*, s.start, w.id AS wid, w.name FROM disputes d JOIN shifts s ON s.id=d.shift_id "
                "JOIN workers w ON w.id=s.worker_id WHERE w.employer=? AND d.status='open' ORDER BY d.id",
                (employer,)).fetchall():
            if allowed is not None and d["wid"] not in allowed:
                continue
            n = conn.execute("SELECT COUNT(*) FROM confirmations WHERE shift_id=? AND kind='coworker' "
                             "AND decision IN ('confirmed','confirmed_end')", (d["shift_id"],)).fetchone()[0]
            mgr = conn.execute("SELECT name FROM staff WHERE id=?", (d["reported_by"],)).fetchone() if d["reported_by"] else None
            mgr = mgr or conn.execute("SELECT name FROM staff WHERE role='manager' AND org=? ORDER BY id LIMIT 1",
                                      (employer,)).fetchone()
            mname = mgr["name"] if mgr else "the manager"
            out.insert(0, alert("dispute", "red", {"id": d["wid"], "name": d["name"]},
                                f"Open dispute: {first(d['name'])}, {d['start'][:10]}",
                                f"Report by {mname} · {'worker replied' if d['worker_reply'] else 'no reply yet'} · "
                                f"{n} co-workers confirmed", "review",
                                {"date": d["start"][:10], "mgr": mname, "n": n},
                                id=f"dispute-{d['id']}", shift_id=d["shift_id"], dispute_id=d["id"]))
        # Pay claims the worker sent (claims.py) now with the Site Manager, and older raises to the director.
        for r in conn.execute("SELECT r.*, w.name FROM raises r JOIN workers w ON w.id=r.worker_id "
                              "WHERE w.employer=? AND ((r.stage='manager') OR (r.stage IS NULL AND r.to_whom='director' "
                              "AND r.status='waiting')) ORDER BY r.id", (employer,)).fetchall():
            if allowed is not None and r["worker_id"] not in allowed:
                continue
            owed = f"${r['owed']:,.2f}" if r["owed"] is not None else "money"
            left = claims.hours_left(dict(r), now) if r["stage"] else None
            out.append(alert("pay", "red", {"id": r["worker_id"], "name": r["name"]},
                             f"{first(r['name'])} says {r['month']} pay is short by {owed}",
                             (r["message"] or "").split("\n")[0][:140], "claim" if r["stage"] else None,
                             {"month": r["month"], "amount": r["owed"], "h": left}, id=f"pay-{r['id']}", raise_id=r["id"]))
    # A pay claim waiting for this Site Supervisor (their 48 hours).
    who = caller()
    if who and who["kind"] == "staff" and who["row"].get("role") == "manager":
        for r in conn.execute("SELECT r.*, w.name FROM raises r JOIN workers w ON w.id=r.worker_id "
                              "WHERE r.stage='supervisor' AND r.supervisor_id=? ORDER BY r.supervisor_due", (who["id"],)).fetchall():
            left = claims.hours_left(dict(r), now)
            out.append(alert("claim", "amber", {"id": r["worker_id"], "name": r["name"]},
                             f"{first(r['name'])}'s {r['month']} pay claim", f"{left} hours left to answer", "claim",
                             {"month": r["month"], "h": left}, id=f"claim-{r['id']}", raise_id=r["id"]))
    hidden = {r[0] for r in conn.execute("SELECT alert_id FROM alert_dismissals WHERE staff_id=?", (staff_id(),))}
    out = [a for a in out if a["id"] not in hidden or a["kind"] == "dispute"]
    out.sort(key=lambda a: LEVEL_ORDER[a["level"]])
    return out


def as_boss():
    """?as=boss is only for the project director; a manager always gets the manager's list."""
    w = caller()
    wants = request.args.get("as") == "boss"
    return wants and (w is None or w["row"].get("role") == "director")


# --- routes ------------------------------------------------------------------------------

@team_bp.get("/api/team/summary")
def summary():
    conn = get_db()
    w = caller()
    if w:
        name = w["row"]["name"]
    else:  # sign-in switched off: the employer's manager or director
        row = conn.execute("SELECT name FROM staff WHERE org=? AND role=? ORDER BY id LIMIT 1",
                           (org(), "director" if as_boss() else "manager")).fetchone()
        name = row["name"] if row else ""
    me = {"name": name, "title": ""}
    if w and w["kind"] == "staff" and w["row"].get("role") == "manager":  # Site Supervisor: their group(s)
        me["groups"] = [r[0] for r in conn.execute("SELECT name FROM work_groups WHERE supervisor_id=? ORDER BY name",
                                                   (w["id"],))]
        me["title"] = ", ".join(me["groups"])
    return jsonify(now=db.iso(db.now()), me=me, alert_count=len(build_alerts(conn, org(), as_boss(), db.now())))


@team_bp.get("/api/team/live")
def live():
    conn = get_db()
    employer, now = org(), db.now()
    mine = org_workers(conn, employer)
    allowed = groups.scope(conn, employer)
    site = main_site(conn, employer, None if allowed is None else [w["id"] for w in mine])
    workers = [live_worker(conn, w, now) for w in mine]
    order = {"away": 0, "on_site": 1, "not_in": 2, "out": 3}
    workers.sort(key=lambda x: (order[x["state"]], x["name"]))
    out = {"id": None, "name": workers[0]["site"] if workers else None, "radius_m": config.SITE_RADIUS_M,
           "address": None, "lot": None, "area": None, "lat": None, "lng": None, "shape": "circle", "boundary": None}
    if site:
        out.update({k: site[k] for k in ("id", "name", "radius_m", "address", "lot", "area", "lat", "lng", "shape")},
                   boundary=sites._boundary(site))
    return jsonify(now=db.iso(now), site=out, workers=workers)


@team_bp.get("/api/team/alerts")
def alerts():
    return jsonify(build_alerts(get_db(), org(), as_boss(), db.now()))


@team_bp.post("/api/team/alerts/<alert_id>/dismiss")
def dismiss(alert_id):
    if not re.fullmatch(r"[a-z0-9-]{1,64}", alert_id):
        fail(400, "bad alert id")
    if alert_id.startswith("dispute-"):
        fail(409, "A dispute can't be dismissed, only decided.", "conflict")
    get_db().execute("INSERT OR IGNORE INTO alert_dismissals (staff_id, alert_id, created_at) VALUES (?, ?, ?)",
                     (staff_id(), alert_id, db.iso(db.now())))
    return jsonify(ok=True)


@team_bp.get("/api/team/workers/<int:worker_id>")
def worker(worker_id):
    conn = get_db()
    employer, now = org(), db.now()
    w = get_org_worker(conn, worker_id, employer)
    home = sites.worker_site(conn, w)
    waiting = [c for c in to_confirm_rows(conn, employer, now)
               if c["worker_id"] == worker_id and not c["lapsed"] and not c["reported"]]
    return jsonify(id=w["id"], name=w["name"], site=home["name"] if home else w.get("site"),
                   ot_month=round(month_ot(conn, worker_id, now.strftime("%Y-%m")), 2),
                   ot_cap=config.OT_MONTHLY_CAP, to_confirm=len(waiting))


@team_bp.get("/api/team/to-confirm")
def to_confirm():
    return jsonify(to_confirm_rows(get_db(), org(), db.now()))


# --- work sites -----------------------------------------------------------------------------

def site_body(conn, employer):
    b = body()
    name = str(b.get("name") or "").strip()
    if not 1 <= len(name) <= 80:
        fail(400, "name is required")
    try:
        lat, lng = float(b.get("lat")), float(b.get("lng"))
    except (TypeError, ValueError):
        fail(400, "lat and lng must be numbers")
    if not (abs(lat - 1.35) < 0.3 and abs(lng - 103.82) < 0.4):
        fail(400, "the site must be in Singapore")
    shape = b.get("shape") or "circle"
    if shape not in ("circle", "polygon"):
        fail(400, "shape must be circle or polygon")
    try:
        radius = float(b.get("radius_m") or config.SITE_RADIUS_M)
    except (TypeError, ValueError):
        fail(400, "radius_m must be a number")
    if not 20 <= radius <= 2000:
        fail(400, "radius_m must be between 20 and 2000")
    boundary = None
    if shape == "polygon":
        boundary = b.get("boundary")
        try:
            boundary = [[float(p[0]), float(p[1])] for p in boundary]
        except (TypeError, ValueError, IndexError, KeyError):
            fail(400, "boundary must be a list of [lat, lng] corners")
        if len(boundary) < 3 or len(boundary) > 50:
            fail(400, "a boundary needs 3 to 50 corners")
        if not all(abs(la - 1.35) < 0.3 and abs(ln - 103.82) < 0.4 for la, ln in boundary):
            fail(400, "every corner of the boundary must be in Singapore")
    ids = b.get("workers")
    if ids is None:  # the Site Manager's site editor: groups decide who works here (groups.py)
        ids = None
    elif not isinstance(ids, list):
        fail(400, "workers must be a list of worker ids")
    mine = {w["id"] for w in org_workers(conn, employer, scoped=False)}
    try:
        ids = None if ids is None else sorted({int(i) for i in ids})
    except (TypeError, ValueError):
        fail(400, "workers must be a list of worker ids")
    if ids and any(i not in mine for i in ids):
        fail(400, "workers must be your own workers")
    address = str(b.get("address") or "").strip() or f"{lat:.4f}, {lng:.4f}"
    lot = str(b.get("lot") or "").strip()[:40] or None
    area = str(b.get("area") or "").strip()[:60] or None
    return {"name": name, "address": address[:120], "lot": lot, "area": area, "lat": lat, "lng": lng,
            "shape": shape, "radius_m": radius,
            "boundary": json.dumps(boundary) if boundary else None}, ids


def assign(conn, site, ids):
    """These workers' permanent site is now this one (their own site columns follow, for older screens).
    ids None: leave the site's workers as they are."""
    if ids is None:
        return
    conn.execute("DELETE FROM site_workers WHERE site_id=?", (site["id"],))
    for wid in ids:
        conn.execute("DELETE FROM site_workers WHERE worker_id=?", (wid,))
        conn.execute("INSERT INTO site_workers (site_id, worker_id) VALUES (?, ?)", (site["id"], wid))
        conn.execute("UPDATE workers SET site=?, site_lat=?, site_lng=? WHERE id=?",
                     (site["name"], site["lat"], site["lng"], wid))


def get_org_site(conn, site_id, employer):
    row = conn.execute("SELECT * FROM sites WHERE id=? AND org=?", (site_id, employer)).fetchone()
    if row is None:
        fail(404, "site not found")
    return dict(row)


@team_bp.get("/api/team/sites")
def list_sites():
    conn = get_db()
    employer, today = org(), db.now().date().isoformat()
    rows = conn.execute("SELECT * FROM sites WHERE org=? ORDER BY id", (employer,)).fetchall()
    out = [sites.site_out(conn, r, today) for r in rows]
    for x in out:  # the Site Supervisors deployed here, with their group
        x["supervisors"] = [dict(r) for r in conn.execute(
            "SELECT s.id, s.name, gr.name AS grp FROM work_groups gr JOIN staff s ON s.id=gr.supervisor_id "
            "WHERE gr.site_id=? ORDER BY gr.name", (x["id"],))]
    sups = [dict(r) for r in conn.execute(
        "SELECT s.id, s.name, (SELECT group_concat(name, ', ') FROM work_groups WHERE supervisor_id=s.id) AS grp, "
        "(SELECT si.name FROM work_groups gr JOIN sites si ON si.id=gr.site_id WHERE gr.supervisor_id=s.id LIMIT 1) AS site, "
        "(SELECT COUNT(*) FROM workers w JOIN work_groups gr ON gr.id=w.group_id WHERE gr.supervisor_id=s.id) AS workers "
        "FROM staff s WHERE s.org=? AND s.role='manager' ORDER BY s.id", (employer,))]
    return jsonify(today=today, sites=out, supervisors=sups,
                   workers=[{"id": w["id"], "name": w["name"], "group_id": w.get("group_id")}
                            for w in org_workers(conn, employer)])


@team_bp.post("/api/team/sites")
def add_site():
    conn = get_db()
    employer = org()
    data, ids = site_body(conn, employer)
    conn.execute("BEGIN IMMEDIATE")
    try:
        cur = conn.execute("INSERT INTO sites (org, name, address, lot, area, lat, lng, shape, radius_m, boundary) "
                           "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (employer, data["name"], data["address"], data["lot"], data["area"], data["lat"],
                            data["lng"], data["shape"], data["radius_m"], data["boundary"]))
        site = get_org_site(conn, cur.lastrowid, employer)
        assign(conn, site, ids)
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    return jsonify(sites.site_out(conn, get_org_site(conn, site["id"], employer), db.now().date().isoformat())), 201


@team_bp.put("/api/team/sites/<int:site_id>")
def edit_site(site_id):
    conn = get_db()
    employer = org()
    get_org_site(conn, site_id, employer)
    data, ids = site_body(conn, employer)
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("UPDATE sites SET name=?, address=?, lot=?, area=?, lat=?, lng=?, shape=?, radius_m=?, boundary=? "
                     "WHERE id=?",
                     (data["name"], data["address"], data["lot"], data["area"], data["lat"], data["lng"],
                      data["shape"], data["radius_m"],
                      data["boundary"], site_id))
        assign(conn, get_org_site(conn, site_id, employer), ids)
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    return jsonify(sites.site_out(conn, get_org_site(conn, site_id, employer), db.now().date().isoformat()))


@team_bp.post("/api/team/sites/<int:site_id>/day-pass")
def day_pass(site_id):
    """{worker_id, date}: the worker may check in at this site on that date only (today up to 7 days ahead)."""
    conn = get_db()
    employer = org()
    get_org_site(conn, site_id, employer)
    b = body()
    try:
        wid = int(b.get("worker_id"))
    except (TypeError, ValueError):
        fail(400, "worker_id is required")
    get_org_worker(conn, wid, employer)
    date = str(b.get("date") or "")
    today = db.now().date()
    try:
        day = db.parse_time(date + "T00:00").date()
    except ValueError:
        fail(400, "date must be YYYY-MM-DD")
    if not today <= day <= today + timedelta(days=7):
        fail(400, "date must be today or within the next 7 days")
    conn.execute("INSERT OR REPLACE INTO day_passes (site_id, worker_id, date) VALUES (?, ?, ?)",
                 (site_id, wid, day.isoformat()))
    return jsonify(ok=True, site_id=site_id, worker_id=wid, date=day.isoformat()), 201


# --- Site Manager (staff role 'director') ------------------------------------------------------

def month_totals(conn, worker_ids, month):
    """Hours worked and overtime hours this month, added up over these workers (times only, never pay)."""
    hours = ot = 0.0
    for wid in worker_ids:
        shifts = db.worker_shifts(conn, wid, month)
        hours += sum(rules.net_hours(x) for x in shifts if x.get("end"))
        ot += rules.logged(shifts, before=db.week_before(conn, wid, month))["ot_hours"]
    return round(hours, 1), round(ot, 1)


@team_bp.get("/api/team/overview")
def overview():
    """Every group at a glance: its Site Supervisor, site, who is on site, alerts, shifts to confirm and this
    month's hours. NGO cases are not counted here: whether a worker went to an NGO is the worker's private
    business (ngo_cases is null on purpose)."""
    conn = get_db()
    employer, now = org(), db.now()
    month = now.strftime("%Y-%m")
    everyone = org_workers(conn, employer)
    live = {w["id"]: live_worker(conn, w, now) for w in everyone}
    all_alerts = build_alerts(conn, employer, False, now)
    confirm_list = to_confirm_rows(conn, employer, now)
    open_disputes = conn.execute(
        "SELECT d.id, d.shift_id, s.start, w.name, w.id AS wid FROM disputes d JOIN shifts s ON s.id=d.shift_id "
        "JOIN workers w ON w.id=s.worker_id WHERE w.employer=? AND d.status='open' ORDER BY d.id", (employer,)).fetchall()
    out_groups = []
    for gr in conn.execute("SELECT * FROM work_groups WHERE org=? ORDER BY name, id", (employer,)).fetchall():
        ids = {w["id"] for w in everyone if w.get("group_id") == gr["id"]}
        sup = conn.execute("SELECT id, name FROM staff WHERE id=?", (gr["supervisor_id"],)).fetchone() if gr["supervisor_id"] else None
        site = conn.execute("SELECT name FROM sites WHERE id=?", (gr["site_id"],)).fetchone() if gr["site_id"] else None
        hours, ot = month_totals(conn, ids, month)
        out_groups.append({
            "id": gr["id"], "name": gr["name"], "supervisor": dict(sup) if sup else None,
            "site": site["name"] if site else None, "workers": len(ids),
            "red": sum(1 for a in all_alerts if a["level"] == "red" and a["worker_id"] in ids),
            "amber": sum(1 for a in all_alerts if a["level"] == "amber" and a["worker_id"] in ids),
            "on_site": sum(1 for i in ids if live[i]["state"] == "on_site"),
            "to_confirm": sum(1 for c in confirm_list if c["worker_id"] in ids and not c["lapsed"] and not c["reported"]),
            "no_reply": sum(1 for c in confirm_list if c["worker_id"] in ids and c["lapsed"]),
            "disputes": sum(1 for d in open_disputes if d["wid"] in ids),
            "hours_month": hours, "ot_month": ot})
    # Older screens read "managers": one card per Site Supervisor's group.
    managers = [{"id": x["supervisor"]["id"] if x["supervisor"] else 0, "name": x["supervisor"]["name"] if x["supervisor"] else x["name"],
                 "group_id": x["id"], "group": x["name"], **{k: x[k] for k in ("site", "workers", "red", "amber", "on_site",
                                                                                "to_confirm", "no_reply", "disputes")}}
                for x in out_groups]
    first_open = open_disputes[0] if open_disputes else None
    ungrouped = sum(1 for w in everyone if not w.get("group_id"))
    return jsonify(
        groups=out_groups, managers=managers, workers_total=len(everyone), ungrouped=ungrouped,
        supervisors_total=conn.execute("SELECT COUNT(*) FROM staff WHERE org=? AND role='manager'", (employer,)).fetchone()[0],
        on_site=sum(1 for w in live.values() if w["state"] == "on_site"),
        red=sum(1 for a in build_alerts(conn, employer, True, now) if a["level"] == "red"),
        disputes=len(open_disputes), ngo_cases=None, month=month,
        hours_month=round(sum(x["hours_month"] for x in out_groups), 1),
        ot_month=round(sum(x["ot_month"] for x in out_groups), 1),
        open_dispute={"id": first_open["id"], "worker_name": first_open["name"], "date": first_open["start"][:10]}
        if first_open else None)
