"""Work groups, Site Supervisors and the Site Manager.

Who is who on the company side (the database keeps its older role names):
  Site Manager     staff.role 'director' (staff-list role 'boss'). One per company, at HQ. Creates and edits
                   work sites, creates Site Supervisor accounts, puts every worker into a group of about 10,
                   gives each group a Site Supervisor and a site, moves a worker from one group to another,
                   decides disputed shifts, and sees every group's monthly hours.
  Site Supervisor  staff.role 'manager' (staff-list role 'manager'). Runs one group on one site: today's
                   check-ins, confirm or report shifts within 48 h, help a worker check out. A report goes to
                   the Site Manager to decide. Sees ONLY the workers of their own group; cannot add sites or
                   move workers.
  Worker           belongs to one group (workers.group_id) and can see who their Site Supervisor is.

Nobody on the company side ever sees pay, payslips, voice note contents or cases (see guard.py).

    GET  /api/team/groups                 {groups, unassigned, supervisors, sites}  (a supervisor: own groups only)
    POST /api/team/groups                 {name, supervisor_id, site_id}            Site Manager
    PUT  /api/team/groups/<id>            {name?, supervisor_id?, site_id?}         Site Manager
    POST /api/team/groups/<id>/workers    {worker_id}: move the worker into this group   Site Manager
    POST /api/team/workers/<id>/assign    {group_id} | {supervisor_id} | {group_id: null}: assign a worker to a
                                          group, to a Site Supervisor, or to no group         Site Manager
    POST /api/team/supervisors            {name, phone}: a new Site Supervisor account  Site Manager
    POST /api/team/supervisors/<id>/deploy {site_id}: deploy a Site Supervisor to a site; their whole
                                          group of workers is assigned to the same site      Site Manager
"""
import re

from flask import Blueprint, g, jsonify, request

import config
import db
import rules
from common import body, fail, get_db

groups_bp = Blueprint("groups", __name__)

GROUP_SIZE = 10   # the usual group: one Site Supervisor for 10 workers (a move may leave 9 or 11 for a while)


# --- who may see which workers ------------------------------------------------------------

def supervised_ids(conn, staff_id):
    """Worker ids in the groups this Site Supervisor runs."""
    return {r[0] for r in conn.execute(
        "SELECT w.id FROM workers w JOIN work_groups gr ON gr.id=w.group_id WHERE gr.supervisor_id=?", (staff_id,))}


def supervises(conn, staff_id, worker_id):
    return conn.execute("SELECT 1 FROM workers w JOIN work_groups gr ON gr.id=w.group_id "
                        "WHERE w.id=? AND gr.supervisor_id=?", (worker_id, staff_id)).fetchone() is not None


def group_filter(conn, org):
    """?group=<id> on a team screen: that group's worker ids (the Site Manager looking at one group), or None."""
    raw = request.args.get("group") if request else None
    if not raw:
        return None
    try:
        gid = int(raw)
    except ValueError:
        fail(400, "group must be a number")
    row = conn.execute("SELECT id FROM work_groups WHERE id=? AND org=?", (gid, org)).fetchone()
    if row is None:
        fail(404, "group not found")
    return {r[0] for r in conn.execute("SELECT id FROM workers WHERE group_id=?", (gid,))}


def scope(conn, org):
    """The worker ids the caller may see on the team screens, or None for every worker of the employer.
    A Site Supervisor: their own group(s), always. The Site Manager (or sign-in switched off): everyone,
    or one group with ?group=."""
    who = g.get("who")
    if who and who["kind"] == "staff" and who["row"].get("role") == "manager":
        return supervised_ids(conn, who["id"])
    return group_filter(conn, org)


# --- groups ---------------------------------------------------------------------------------

def caller_org():
    who = g.get("who")
    if who and who["kind"] == "staff":
        return who["row"].get("org")
    conn = get_db()
    row = conn.execute("SELECT org FROM staff WHERE role IN ('manager','director') ORDER BY id LIMIT 1").fetchone()
    return request.args.get("org") or (row["org"] if row else None)


def get_group(conn, group_id, org):
    row = conn.execute("SELECT * FROM work_groups WHERE id=? AND org=?", (group_id, org)).fetchone()
    if row is None:
        fail(404, "group not found")
    return dict(row)


def group_out(conn, gr):
    sup = conn.execute("SELECT s.id, s.name, l.employee_no FROM staff s LEFT JOIN staff_list l ON l.staff_id=s.id "
                       "WHERE s.id=?", (gr["supervisor_id"],)).fetchone() if gr["supervisor_id"] else None
    site = conn.execute("SELECT id, name, address FROM sites WHERE id=?", (gr["site_id"],)).fetchone() \
        if gr["site_id"] else None
    workers = [{"id": r["id"], "name": r["name"], "employee_no": r["employee_no"], "trade": r["trade"]}
               for r in conn.execute("SELECT id, name, employee_no, trade FROM workers WHERE group_id=? ORDER BY name",
                                     (gr["id"],))]
    return {"id": gr["id"], "name": gr["name"], "supervisor": dict(sup) if sup else None,
            "site": dict(site) if site else None, "workers": workers, "size": len(workers),
            "work_start": gr.get("work_start"), "work_end": gr.get("work_end"), "work_end_sat": gr.get("work_end_sat"),
            "hours": group_hours(gr)}


HHMM = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def group_hours(gr):
    """The group's work hours, or the company default for each one it has not set."""
    gr = gr or {}
    end = gr.get("work_end") or config.WORK_END
    return {"start": gr.get("work_start") or config.WORK_START, "end": end,
            "end_sat": gr.get("work_end_sat") or config.WORK_END_SAT or end}


def schedule_for(conn, worker, day=None):
    """{start, end} (HH:MM) for this worker on `day`: their group's hours, else the company default; Saturday
    uses the Saturday end. None on a Sunday or a public holiday: no schedule, so no lateness."""
    day = day or db.now().date()
    if day.weekday() == 6 or day.isoformat() in getattr(config, "PUBLIC_HOLIDAYS", rules.PUBLIC_HOLIDAYS):
        return None
    gr = None
    if worker.get("group_id"):
        row = conn.execute("SELECT * FROM work_groups WHERE id=?", (worker["group_id"],)).fetchone()
        gr = dict(row) if row else None
    h = group_hours(gr)
    return {"start": h["start"], "end": h["end_sat"] if day.weekday() == 5 else h["end"]}


def schedule_out(conn, worker, day=None):
    """What the worker app shows: today's hours, until when a check-in is on time, and the buffer / grace."""
    sch = schedule_for(conn, worker, day)
    buf = config.CHECK_BUFFER_MIN
    until = None
    if sch:
        hh, mm = map(int, sch["start"].split(":"))
        t = hh * 60 + mm + int(buf)
        until = f"{t // 60 % 24:02d}:{t % 60:02d}"
    return {"start": sch["start"] if sch else None, "end": sch["end"] if sch else None, "until": until,
            "buffer_min": int(buf) if buf == int(buf) else buf,
            "ot_grace_min": int(config.OT_GRACE_MIN) if config.OT_GRACE_MIN == int(config.OT_GRACE_MIN) else config.OT_GRACE_MIN}


def worker_group(conn, worker):
    """{group, supervisor, site} for the worker's own app (who their Site Supervisor is), or None."""
    if not worker.get("group_id"):
        return None
    gr = conn.execute("SELECT * FROM work_groups WHERE id=?", (worker["group_id"],)).fetchone()
    if gr is None:
        return None
    sup = conn.execute("SELECT name FROM staff WHERE id=?", (gr["supervisor_id"],)).fetchone() if gr["supervisor_id"] else None
    site = conn.execute("SELECT name FROM sites WHERE id=?", (gr["site_id"],)).fetchone() if gr["site_id"] else None
    return {"id": gr["id"], "name": gr["name"], "supervisor": sup["name"] if sup else None,
            "site": site["name"] if site else None}


def put_on_site(conn, worker_id, site_id):
    """The worker's permanent site is now this one (their own site columns follow, for older screens)."""
    conn.execute("DELETE FROM site_workers WHERE worker_id=?", (worker_id,))
    if site_id is None:
        return
    site = conn.execute("SELECT * FROM sites WHERE id=?", (site_id,)).fetchone()
    conn.execute("INSERT INTO site_workers (site_id, worker_id) VALUES (?, ?)", (site_id, worker_id))
    conn.execute("UPDATE workers SET site=?, site_lat=?, site_lng=? WHERE id=?",
                 (site["name"], site["lat"], site["lng"], worker_id))


def group_body(conn, org, partial=False, group_id=None):
    b = body()
    out = {}
    if "name" in b or not partial:
        name = str(b.get("name") or "").strip()
        if not 1 <= len(name) <= 40:
            fail(400, "name is required")
        if conn.execute("SELECT 1 FROM work_groups WHERE org=? AND lower(name)=lower(?) AND id IS NOT ?",
                        (org, name, group_id)).fetchone():
            fail(409, "there is already a group with this name", "name_taken")
        out["name"] = name
    if "supervisor_id" in b or not partial:
        sid = b.get("supervisor_id")
        if sid in (None, ""):
            out["supervisor_id"] = None
        else:
            try:
                sid = int(sid)
            except (TypeError, ValueError):
                fail(400, "supervisor_id must be a number")
            if conn.execute("SELECT 1 FROM staff WHERE id=? AND org=? AND role='manager'", (sid, org)).fetchone() is None:
                fail(400, "supervisor_id must be one of your Site Supervisors")
            out["supervisor_id"] = sid
    for key in ("work_start", "work_end", "work_end_sat"):
        if key in b:
            v = b.get(key)
            if v in (None, ""):
                out[key] = None  # the company default (config.WORK_START / WORK_END / WORK_END_SAT)
            elif not isinstance(v, str) or not HHMM.fullmatch(v.strip()):
                fail(400, f"{key} must be HH:MM")
            else:
                out[key] = v.strip()
    if "site_id" in b or not partial:
        site_id = b.get("site_id")
        if site_id in (None, ""):
            out["site_id"] = None
        else:
            try:
                site_id = int(site_id)
            except (TypeError, ValueError):
                fail(400, "site_id must be a number")
            if conn.execute("SELECT 1 FROM sites WHERE id=? AND org=?", (site_id, org)).fetchone() is None:
                fail(400, "site_id must be one of your sites")
            out["site_id"] = site_id
    return out


@groups_bp.get("/api/team/groups")
def list_groups():
    conn = get_db()
    org = caller_org()
    who = g.get("who")
    supervisor = who and who["kind"] == "staff" and who["row"].get("role") == "manager"
    sql, args = "SELECT * FROM work_groups WHERE org=?", [org]
    if supervisor:
        sql += " AND supervisor_id=?"
        args.append(who["id"])
    groups = [group_out(conn, dict(r)) for r in conn.execute(sql + " ORDER BY name, id", args)]
    if supervisor:
        return jsonify(groups=groups, unassigned=[], supervisors=[], sites=[], group_size=GROUP_SIZE)
    unassigned = [{"id": r["id"], "name": r["name"], "employee_no": r["employee_no"], "trade": r["trade"]}
                  for r in conn.execute("SELECT id, name, employee_no, trade FROM workers WHERE employer=? AND "
                                        "(group_id IS NULL OR group_id NOT IN (SELECT id FROM work_groups)) "
                                        "ORDER BY name", (org,))]
    sups = []
    for s in conn.execute("SELECT s.id, s.name, s.username, l.employee_no FROM staff s "
                          "LEFT JOIN staff_list l ON l.staff_id=s.id WHERE s.org=? AND s.role='manager' ORDER BY s.id",
                          (org,)):
        site = conn.execute("SELECT si.id, si.name FROM work_groups gr JOIN sites si ON si.id=gr.site_id "
                            "WHERE gr.supervisor_id=? LIMIT 1", (s["id"],)).fetchone()
        sups.append({"id": s["id"], "name": s["name"], "employee_no": s["employee_no"], "username": s["username"],
                     "site": dict(site) if site else None,
                     "groups": [r[0] for r in conn.execute("SELECT id FROM work_groups WHERE supervisor_id=?", (s["id"],))]})
    sites = [{"id": r["id"], "name": r["name"]} for r in conn.execute("SELECT id, name FROM sites WHERE org=? ORDER BY id", (org,))]
    return jsonify(groups=groups, unassigned=unassigned, supervisors=sups, sites=sites, group_size=GROUP_SIZE,
                   defaults=hours_defaults())


def hours_defaults():
    """The company default work hours and the buffer, for the group editor's help line."""
    buf = config.CHECK_BUFFER_MIN
    return {"start": config.WORK_START, "end": config.WORK_END, "end_sat": config.WORK_END_SAT or None,
            "buffer_min": int(buf) if buf == int(buf) else buf}


@groups_bp.post("/api/team/groups")
def add_group():
    conn = get_db()
    org = caller_org()
    data = group_body(conn, org)
    if data["supervisor_id"] and not data["site_id"]:  # a new group goes where its Site Supervisor is deployed
        row = conn.execute("SELECT site_id FROM work_groups WHERE supervisor_id=? AND site_id IS NOT NULL LIMIT 1",
                           (data["supervisor_id"],)).fetchone()
        data["site_id"] = row["site_id"] if row else None
    gid = conn.execute("INSERT INTO work_groups (org, name, supervisor_id, site_id, work_start, work_end, work_end_sat) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (org, data["name"], data["supervisor_id"], data["site_id"], data.get("work_start"),
                        data.get("work_end"), data.get("work_end_sat"))).lastrowid
    if data["supervisor_id"] and data["site_id"]:
        deploy(conn, data["supervisor_id"], data["site_id"])  # a Site Supervisor is at one site
    return jsonify(group_out(conn, get_group(conn, gid, org))), 201


@groups_bp.put("/api/team/groups/<int:group_id>")
def edit_group(group_id):
    conn = get_db()
    org = caller_org()
    gr = get_group(conn, group_id, org)
    data = group_body(conn, org, partial=True, group_id=group_id)
    if not data:
        fail(400, "nothing to change")
    conn.execute("BEGIN IMMEDIATE")
    try:
        sets = ", ".join(f"{k}=?" for k in data)
        conn.execute(f"UPDATE work_groups SET {sets} WHERE id=?", (*data.values(), group_id))
        if "site_id" in data and data["site_id"] != gr["site_id"]:
            # The whole group moves to the new site.
            for (wid,) in conn.execute("SELECT id FROM workers WHERE group_id=?", (group_id,)).fetchall():
                put_on_site(conn, wid, data["site_id"])
        new = get_group(conn, group_id, org)
        if new["supervisor_id"] and new["site_id"]:
            # A Site Supervisor is at one site: all their groups (and workers) follow this group's site.
            deploy(conn, new["supervisor_id"], new["site_id"])
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    return jsonify(group_out(conn, get_group(conn, group_id, org)))


def org_worker(conn, org, worker_id):
    """The worker row, only if they work for this employer (404 otherwise, so other companies stay hidden)."""
    try:
        wid = int(worker_id)
    except (TypeError, ValueError):
        fail(400, "worker_id is required")
    w = conn.execute("SELECT * FROM workers WHERE id=? AND employer=?", (wid, org)).fetchone()
    if w is None:
        fail(404, "worker not found")
    return dict(w)


def join_group(conn, worker_id, gr):
    """The worker leaves their old group and joins this one (gr), and this group's site if it has one;
    gr None takes them out of every group (they keep their site, so check-in still works).
    The caller holds the transaction."""
    conn.execute("UPDATE workers SET group_id=? WHERE id=?", (gr["id"] if gr else None, worker_id))
    if gr and gr["site_id"]:
        put_on_site(conn, worker_id, gr["site_id"])
        site = conn.execute("SELECT name FROM sites WHERE id=?", (gr["site_id"],)).fetchone()
        conn.execute("UPDATE staff_list SET site=? WHERE worker_id=?", (site["name"], worker_id))


@groups_bp.post("/api/team/groups/<int:group_id>/workers")
def move_worker(group_id):
    """{worker_id}: the worker leaves their old group and joins this one (and this group's site)."""
    conn = get_db()
    org = caller_org()
    gr = get_group(conn, group_id, org)
    w = org_worker(conn, org, body().get("worker_id"))
    conn.execute("BEGIN IMMEDIATE")
    try:
        join_group(conn, w["id"], gr)
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    return jsonify(ok=True, worker_id=w["id"], from_group=w["group_id"],
                   group=group_out(conn, get_group(conn, group_id, org)))


@groups_bp.post("/api/team/workers/<int:worker_id>/assign")
def assign_worker(worker_id):
    """The Site Manager assigns a worker. Send one of:
        {group_id: <id>}        into this group (and its site)
        {supervisor_id: <id>}   to this Site Supervisor: into their group, or their smallest group if they
                                run more than one; 409 no_group if they have no group yet
        {group_id: null}        out of every group (the worker keeps their site)
    -> {ok, worker_id, from_group, group (or null), supervisor (or null)}"""
    conn = get_db()
    org = caller_org()
    b = body()
    w = org_worker(conn, org, worker_id)
    if "supervisor_id" in b and b.get("supervisor_id") not in (None, ""):
        try:
            sid = int(b["supervisor_id"])
        except (TypeError, ValueError):
            fail(400, "supervisor_id must be a number")
        if conn.execute("SELECT 1 FROM staff WHERE id=? AND org=? AND role='manager'", (sid, org)).fetchone() is None:
            fail(400, "supervisor_id must be one of your Site Supervisors")
        row = conn.execute("SELECT gr.* FROM work_groups gr LEFT JOIN workers w ON w.group_id=gr.id "
                           "WHERE gr.supervisor_id=? AND gr.org=? GROUP BY gr.id ORDER BY COUNT(w.id), gr.id LIMIT 1",
                           (sid, org)).fetchone()
        if row is None:
            fail(409, "This Site Supervisor has no group yet. Give them a group first.", "no_group")
        gr = dict(row)
    elif "group_id" in b:
        gr = None
        if b["group_id"] not in (None, ""):
            try:
                gid = int(b["group_id"])
            except (TypeError, ValueError):
                fail(400, "group_id must be a number or null")
            gr = get_group(conn, gid, org)
    else:
        fail(400, "send group_id (a group, or null for no group) or supervisor_id")
    conn.execute("BEGIN IMMEDIATE")
    try:
        join_group(conn, w["id"], gr)
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    out = group_out(conn, get_group(conn, gr["id"], org)) if gr else None
    return jsonify(ok=True, worker_id=w["id"], from_group=w["group_id"], group=out,
                   supervisor=out["supervisor"] if out else None)


def deploy(conn, supervisor_id, site_id):
    """The Site Supervisor goes to this site, and every group they run (with all its workers) goes with them.
    Returns the ids of the workers moved. The caller holds the transaction."""
    site = conn.execute("SELECT * FROM sites WHERE id=?", (site_id,)).fetchone()
    moved = []
    for (gid,) in conn.execute("SELECT id FROM work_groups WHERE supervisor_id=?", (supervisor_id,)).fetchall():
        conn.execute("UPDATE work_groups SET site_id=? WHERE id=?", (site_id, gid))
        for (wid,) in conn.execute("SELECT id FROM workers WHERE group_id=?", (gid,)).fetchall():
            put_on_site(conn, wid, site_id)
            conn.execute("UPDATE staff_list SET site=? WHERE worker_id=?", (site["name"], wid))
            moved.append(wid)
    conn.execute("UPDATE staff_list SET site=? WHERE staff_id=?", (site["name"], supervisor_id))
    return moved


@groups_bp.post("/api/team/supervisors/<int:supervisor_id>/deploy")
def deploy_supervisor(supervisor_id):
    """{site_id}: the Site Manager deploys a Site Supervisor to a site; their whole group follows."""
    conn = get_db()
    org = caller_org()
    sup = conn.execute("SELECT * FROM staff WHERE id=? AND org=? AND role='manager'", (supervisor_id, org)).fetchone()
    if sup is None:
        fail(404, "Site Supervisor not found")
    try:
        site_id = int(body().get("site_id"))
    except (TypeError, ValueError):
        fail(400, "site_id is required")
    site = conn.execute("SELECT id, name FROM sites WHERE id=? AND org=?", (site_id, org)).fetchone()
    if site is None:
        fail(400, "site_id must be one of your sites")
    if conn.execute("SELECT 1 FROM work_groups WHERE supervisor_id=?", (supervisor_id,)).fetchone() is None:
        fail(409, "This Site Supervisor has no group yet. Give them a group first.", "no_group")
    conn.execute("BEGIN IMMEDIATE")
    try:
        moved = deploy(conn, supervisor_id, site_id)
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    return jsonify(ok=True, supervisor={"id": sup["id"], "name": sup["name"]}, site={"id": site["id"], "name": site["name"]},
                   workers_moved=len(moved))


@groups_bp.post("/api/team/supervisors")
def add_supervisor():
    """{name, phone}: a Site Supervisor account. They sign in with the company code and the employee number
    this returns (SMS code to that phone), or with the username and the demo staff password."""
    from auth import hash_pin, norm_phone
    conn = get_db()
    org = caller_org()
    b = body()
    name = str(b.get("name") or "").strip()
    if not 2 <= len(name) <= 60:
        fail(400, "name is required")
    phone = norm_phone(b.get("phone"))
    company = conn.execute("SELECT * FROM companies WHERE name=?", (org,)).fetchone()
    if company is None:
        fail(409, "your company has no company code yet", "conflict")
    if conn.execute("SELECT 1 FROM staff_list WHERE phone=?", (phone,)).fetchone():
        fail(409, "this phone number is already on the staff list", "conflict")
    nums = [int(m.group(1)) for (e,) in conn.execute("SELECT employee_no FROM staff_list WHERE company_code=?",
                                                       (company["code"],))
            if (m := re.fullmatch(r"M(\d+)", e or ""))]
    eno = f"M{(max(nums) if nums else 0) + 1:05d}"
    username = eno.lower()
    conn.execute("BEGIN IMMEDIATE")
    try:
        sid = conn.execute("INSERT INTO staff (name, role, org, username, password_hash) VALUES (?, 'manager', ?, ?, ?)",
                           (name, org, username, hash_pin(config.STAFF_DEMO_PASSWORD))).lastrowid
        conn.execute("INSERT INTO staff_list (company_code, employee_no, role, name, phone, site, staff_id) "
                     "VALUES (?, ?, 'manager', ?, ?, NULL, ?)", (company["code"], eno, name, phone, sid))
        conn.execute("COMMIT")
    finally:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    return jsonify(id=sid, name=name, employee_no=eno, username=username, company_code=company["code"]), 201
