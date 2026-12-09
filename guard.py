"""Who may call which API route. app.py runs check() before every request.

Every /api route needs 'Authorization: Bearer <token>' (from sign-up, POST /api/auth/login or
POST /api/staff/login), except the public ones in PUBLIC. A route that is not listed in RULES
is refused, so a new route stays closed until someone decides who may use it.

Who sees what (staff.role in the database -> name in the app; see groups.py):
  worker      only their own record: shifts, payslips, cases, disputes. May confirm a
              co-worker's shift (same employer, never their own).
  manager     the SITE SUPERVISOR: shifts and disputes of the workers in their own group only
              (work_groups.supervisor_id); confirms or reports shifts, helps check out. Cannot add or
              edit sites, give day passes or move workers. Never sees payslips or cases.
  director    the SITE MANAGER: every worker of their own employer (staff.org == worker.employer);
              sites, Site Supervisor accounts, groups, moving workers, deciding disputes, the overview.
  caseworker  only workers who shared a case with their NGO (cases.ngo == staff.org): those
              cases, and those workers' shifts and payslips. Moves the case status along.

The claim summary page (GET /api/cases/<id>/export) opens in a browser tab, which cannot send a
header, so that one route also takes ?token=.

AUTH_REQUIRED=false in .env switches all of this off (local testing only, never on a demo
that other people can reach).
"""
import json

from flask import g, request

import config
import groups
from auth import principal
from common import fail, get_db

PUBLIC = {
    "health", "index", "service_worker", "manifest", "static", "uploads",
    "auth.sms_send", "auth.sms_call", "auth.sms_verify", "auth.register", "auth.pin_reset",
    "auth.worker_login", "auth.staff_login", "auth.staff_lookup",
    "proof.verify_form", "proof.verify_page", "proof.verify_api", "proof.verify_timestamp",
    "rights.rights",                                                 # rights + help numbers, no sign-in   # public: anyone with the printed code
    "laws.laws",                                                     # Singapore laws for daily life, no sign-in
    "contacts.help_contacts", "claims.push_key",                     # hotlines; the web push public key
}
EMPLOYER_ROLES = ("manager", "director")


# --- who owns what ------------------------------------------------------------

def _one(conn, sql, args):
    row = conn.execute(sql, args).fetchone()
    return row[0] if row else None


def worker_of_shift(conn, shift_id):
    return _one(conn, "SELECT worker_id FROM shifts WHERE id=?", (shift_id,))


def worker_of_payslip(conn, payslip_id):
    return _one(conn, "SELECT worker_id FROM payslips WHERE id=?", (payslip_id,))


def worker_of_dispute(conn, dispute_id):
    return _one(conn, "SELECT s.worker_id FROM disputes d JOIN shifts s ON s.id=d.shift_id WHERE d.id=?",
                (dispute_id,))


def employer_of(conn, worker_id):
    return _one(conn, "SELECT employer FROM workers WHERE id=?", (worker_id,))


def body_worker_id():
    data = request.get_json(silent=True)
    value = (data if isinstance(data, dict) else request.form).get("worker_id")
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None  # the route itself answers 400 for a bad worker_id


# --- checks -------------------------------------------------------------------

def is_worker(who, worker_id=None):
    return who["kind"] == "worker" and (worker_id is None or who["id"] == worker_id)


def is_staff(who, *roles):
    return who["kind"] == "staff" and (not roles or who["row"]["role"] in roles)


def employer_staff(conn, who, worker_id, *roles):
    """The Site Manager (director) of this worker's employer, or the Site Supervisor (manager) of the worker's
    own group (or only the roles given)."""
    roles = roles or EMPLOYER_ROLES
    if not (is_staff(who, *roles) and worker_id is not None
            and who["row"].get("org") is not None and employer_of(conn, worker_id) == who["row"]["org"]):
        return False
    return who["row"]["role"] != "manager" or groups.supervises(conn, who["id"], worker_id)


ALL_SHARED = ("shifts", "voice_notes", "payslips", "pay_check")  # app.SHAREABLE


def shared_items(conn, who, worker_id):
    """What this worker chose to share with the caseworker's NGO, over all their cases still shared
    (the tick boxes on the Share screen). A case from before the choice existed shares everything."""
    if not is_staff(who, "caseworker") or worker_id is None:
        return set()
    out = set()
    for row in conn.execute("SELECT summary FROM cases WHERE worker_id=? AND ngo=? AND status<>'withdrawn'",
                            (worker_id, who["row"]["org"])):
        try:
            shared = (json.loads(row["summary"] or "{}") or {}).get("shared")
        except (ValueError, AttributeError):
            shared = None
        out |= set(shared) if isinstance(shared, list) else set(ALL_SHARED)
    return out


def caseworker_for(conn, who, worker_id, item=None):
    """A caseworker whose NGO this worker shared a case with (and, if given, shared this item in it)."""
    items = shared_items(conn, who, worker_id)
    return bool(items) and (item is None or item in items)


def can_read_worker(conn, who, worker_id, item=None):
    if worker_id is None:
        return True  # unknown id: let the route answer 404
    return (is_worker(who, worker_id) or employer_staff(conn, who, worker_id)
            or caseworker_for(conn, who, worker_id, item))


def owner_only(conn, who, worker_id):
    return worker_id is None or is_worker(who, worker_id)


def private_reader(conn, who, worker_id, item="payslips"):
    """Payslips: the worker, or a caseworker they shared their payslips with. Never the employer."""
    return worker_id is None or is_worker(who, worker_id) or caseworker_for(conn, who, worker_id, item)


def case_reader(conn, who, case_id, write=False):
    row = conn.execute("SELECT worker_id, ngo, status FROM cases WHERE id=?", (case_id,)).fetchone()
    if row is None:
        return True  # let the route answer 404
    # A case the worker stopped sharing is closed to the NGO from then on.
    caseworker = (is_staff(who, "caseworker") and who["row"].get("org") == row["ngo"]
                  and row["status"] != "withdrawn")
    return caseworker if write else (caseworker or is_worker(who, row["worker_id"]))


def coworker(conn, who, shift_id):
    owner = worker_of_shift(conn, shift_id)
    if owner is None:
        return True
    return (is_worker(who) and who["id"] != owner
            and who["row"].get("employer") is not None and who["row"]["employer"] == employer_of(conn, owner))


def employer_of_shift(conn, who):
    """Manager or director of the shift's worker (unknown shift: any of them, the route answers 404)."""
    owner = worker_of_shift(conn, view("shift_id"))
    return employer_staff(conn, who, owner) if owner is not None else is_staff(who, *EMPLOYER_ROLES)


def director_of_dispute(conn, who):
    owner = worker_of_dispute(conn, view("dispute_id"))
    return employer_staff(conn, who, owner, "director") if owner is not None else is_staff(who, "director")


def claim_reader(conn, who, raise_id, answer=False):
    """A pay claim (claims.py): the worker it belongs to (not to answer it), the Site Supervisor named on it,
    or the Site Manager of the worker's employer. Unknown id: let the route answer 404."""
    r = conn.execute("SELECT worker_id, supervisor_id FROM raises WHERE id=?", (raise_id,)).fetchone()
    if r is None:
        return True
    if is_worker(who, r["worker_id"]):
        return not answer
    if is_staff(who, "manager"):
        return r["supervisor_id"] is not None and who["id"] == r["supervisor_id"] and employer_of(conn, r["worker_id"]) == who["row"].get("org")
    return employer_staff(conn, who, r["worker_id"], "director")


def notification_owner(conn, who, nid):
    r = conn.execute("SELECT worker_id FROM notifications WHERE id=?", (nid,)).fetchone()
    return r is None or is_worker(who, r["worker_id"])


def view(name):
    return (request.view_args or {}).get(name)


RULES = {
    "auth.me": lambda c, w: True,
    "auth.logout": lambda c, w: True,
    # workers and staff
    "list_workers": lambda c, w: is_staff(w),                       # the route filters by employer / NGO
    "list_staff": lambda c, w: is_staff(w),
    "worker_detail": lambda c, w: can_read_worker(c, w, view("worker_id")),
    "worker_shifts": lambda c, w: can_read_worker(c, w, view("worker_id"), "shifts"),
    "verify": lambda c, w: can_read_worker(c, w, view("worker_id"), "shifts"),
    # the worker's own actions
    "checkin": lambda c, w: is_worker(w) and owner_only(c, w, body_worker_id()),
    "checkout": lambda c, w: owner_only(c, w, worker_of_shift(c, view("shift_id"))) and is_worker(w),
    "voice": lambda c, w: owner_only(c, w, worker_of_shift(c, view("shift_id"))) and is_worker(w),
    "shift_detail": lambda c, w: can_read_worker(c, w, worker_of_shift(c, view("shift_id")), "shifts"),
    "coworker_confirm": lambda c, w: coworker(c, w, view("shift_id")),
    # manager dashboard
    "manager_shifts": lambda c, w: is_staff(w, *EMPLOYER_ROLES),    # the route filters by employer
    "manager_confirm": lambda c, w: employer_of_shift(c, w),
    "list_disputes": lambda c, w: is_staff(w, *EMPLOYER_ROLES),     # the route filters by employer
    "dispute_detail": lambda c, w: can_read_worker(c, w, worker_of_dispute(c, view("dispute_id")), "shifts"),
    "dispute_reply": lambda c, w: is_worker(w) and owner_only(c, w, worker_of_dispute(c, view("dispute_id"))),
    "dispute_decide": lambda c, w: director_of_dispute(c, w),
    "dispute_decision": lambda c, w: director_of_dispute(c, w),
    "manager_checkout": lambda c, w: employer_of_shift(c, w),
    "manager_report": lambda c, w: employer_of_shift(c, w),
    # team screens (team.py): every route lists only the caller's own employer
    "team.summary": lambda c, w: is_staff(w, *EMPLOYER_ROLES),
    "team.live": lambda c, w: is_staff(w, *EMPLOYER_ROLES),
    "team.alerts": lambda c, w: is_staff(w, *EMPLOYER_ROLES),
    "team.dismiss": lambda c, w: is_staff(w, *EMPLOYER_ROLES),
    "team.worker": lambda c, w: is_staff(w, *EMPLOYER_ROLES),
    "team.to_confirm": lambda c, w: is_staff(w, *EMPLOYER_ROLES),
    "team.list_sites": lambda c, w: is_staff(w, *EMPLOYER_ROLES),
    # only the Site Manager sets up sites and moves workers (a day pass sends a worker to another site)
    "team.add_site": lambda c, w: is_staff(w, "director"),
    "team.edit_site": lambda c, w: is_staff(w, "director"),
    "team.day_pass": lambda c, w: is_staff(w, "director"),
    "team.overview": lambda c, w: is_staff(w, "director"),
    # groups (groups.py): a Site Supervisor may read their own group; the Site Manager runs them all
    "groups.list_groups": lambda c, w: is_staff(w, *EMPLOYER_ROLES),
    "groups.add_group": lambda c, w: is_staff(w, "director"),
    "groups.edit_group": lambda c, w: is_staff(w, "director"),
    "groups.move_worker": lambda c, w: is_staff(w, "director"),
    "groups.assign_worker": lambda c, w: is_staff(w, "director"),
    "groups.add_supervisor": lambda c, w: is_staff(w, "director"),
    "groups.deploy_supervisor": lambda c, w: is_staff(w, "director"),
    # payslips: the worker, or their caseworker (read only)
    "payslip_check": lambda c, w: is_worker(w) and owner_only(c, w, body_worker_id()),
    "payslip_recheck": lambda c, w: is_worker(w) and owner_only(c, w, worker_of_payslip(c, view("payslip_id"))),
    "payslip_raise": lambda c, w: is_worker(w) and owner_only(c, w, worker_of_payslip(c, view("payslip_id"))),
    "payslip_detail": lambda c, w: private_reader(c, w, worker_of_payslip(c, view("payslip_id"))),
    "worker_payslips": lambda c, w: private_reader(c, w, view("worker_id")),
    # cases: the worker and the NGO they shared it with; never the employer
    "case_summary": lambda c, w: is_worker(w) and owner_only(c, w, view("worker_id")),
    # the TADM claim deadline and "I have left this job": the worker only
    "claim_deadline": lambda c, w: is_worker(w) and owner_only(c, w, view("worker_id")),
    "left_job": lambda c, w: is_worker(w) and owner_only(c, w, view("worker_id")),
    # the timesheet carries the pay check, so only the worker exports it (employers never see pay)
    "worker_timesheet": lambda c, w: is_worker(w) and owner_only(c, w, view("worker_id")),
    "create_case": lambda c, w: is_worker(w) and owner_only(c, w, body_worker_id()),
    "list_cases": lambda c, w: is_staff(w, "caseworker"),            # the route filters by NGO
    "case_detail": lambda c, w: case_reader(c, w, view("case_id")),
    "case_export": lambda c, w: case_reader(c, w, view("case_id")),
    "case_status": lambda c, w: case_reader(c, w, view("case_id"), write=True),
    "case_withdraw": lambda c, w: is_worker(w) and case_reader(c, w, view("case_id")),
    # salary not paid / received: the worker logs it; their caseworker may read it
    "salary.log_salary": lambda c, w: is_worker(w) and owner_only(c, w, view("worker_id")),
    "salary.list_salary": lambda c, w: private_reader(c, w, view("worker_id"), "pay_check"),
    "case_access": lambda c, w: is_worker(w) and case_reader(c, w, view("case_id")),
    # the evidence pack (evidence_pack.py): the worker's own sealed file; staff and caseworkers never open it here
    "pack.make_pack": lambda c, w: is_worker(w) and owner_only(c, w, view("worker_id")),
    "pack.pack_page": lambda c, w: is_worker(w) and case_reader(c, w, view("pack_id")),
    # pay claims (claims.py): the worker, the Site Supervisor named on the claim, the Site Manager
    "claims.list_claims": lambda c, w: is_staff(w, *EMPLOYER_ROLES),
    "claims.claim_detail": lambda c, w: claim_reader(c, w, view("raise_id")),
    "claims.answer": lambda c, w: is_staff(w, *EMPLOYER_ROLES) and claim_reader(c, w, view("raise_id"), answer=True),
    "claims.withdraw": lambda c, w: is_worker(w) and claim_reader(c, w, view("raise_id")),
    "claims.notifications": lambda c, w: is_worker(w) and owner_only(c, w, view("worker_id")),
    "claims.read_notification": lambda c, w: is_worker(w) and notification_owner(c, w, view("notification_id")),
    "claims.push_subscribe": lambda c, w: is_worker(w),
    "claims.push_unsubscribe": lambda c, w: is_worker(w),
    # safety lessons (safety.py): the lessons are for anyone signed in; a worker's progress is theirs, their
    # Site Manager's and their own group's Site Supervisor's; only the worker answers the quiz
    "safety.lessons": lambda c, w: True,
    "safety.worker_progress": lambda c, w: is_worker(w, view("worker_id")) or employer_staff(c, w, view("worker_id")),
    "safety.submit_quiz": lambda c, w: is_worker(w) and owner_only(c, w, view("worker_id")),
    "safety.team_progress": lambda c, w: is_staff(w, *EMPLOYER_ROLES),
}


def check(conn):
    """Sets g.who, or answers 401 (no or bad token) / 403 (not allowed)."""
    g.who = None
    if request.method == "OPTIONS" or not getattr(config, "AUTH_REQUIRED", True):
        return
    endpoint = request.endpoint
    if endpoint is None or endpoint in PUBLIC:
        return  # unknown paths 404 by themselves
    token = None
    if endpoint in ("case_export", "pack.pack_page"):  # opened in a browser tab, which cannot send a header
        token = request.args.get("token")
    who = principal(conn, token)
    if who is None:
        fail(401, "Please sign in again.", "unauthorized")
    g.who = who
    rule = RULES.get(endpoint)
    if rule is None or not rule(conn, who):
        fail(403, "You do not have access to this.", "forbidden")


# --- what the company side never receives ------------------------------------------
# The worker app promises that the Site Supervisor and Site Manager never hear or read a voice note,
# never see a worker's exact position, and never see pay. Routes they may call still share shift and
# worker rows with the worker's own screens, so every JSON answer to a manager or director passes
# through here: these keys are blanked wherever they appear. The worker and their caseworker keep them.
COMPANY_HIDDEN_SHIFT = ("note_text", "note_facts", "start_voice_path", "end_voice_path",
                        "lat", "lng", "end_lat", "end_lng")
COMPANY_HIDDEN_WORKER = ("basic_salary", "hours_per_day", "pay_day", "days_per_week")


def _blank(obj):
    if isinstance(obj, list):
        for x in obj:
            _blank(x)
    elif isinstance(obj, dict):
        if "worker_id" in obj and "start" in obj:  # a shift row (sites keep their own lat / lng)
            for k in COMPANY_HIDDEN_SHIFT:
                if k in obj:
                    obj[k] = None
        if "basic_salary" in obj:  # a worker row
            for k in COMPANY_HIDDEN_WORKER:
                if k in obj:
                    obj[k] = None
        for v in obj.values():
            _blank(v)


VOICE_FIELDS = ("note_text", "note_facts", "start_voice_path", "end_voice_path")


def _blank_voice(obj, conn, who, cache):
    """A caseworker sees voice notes only of a worker who ticked 'voice notes' when sharing."""
    if isinstance(obj, list):
        for x in obj:
            _blank_voice(x, conn, who, cache)
    elif isinstance(obj, dict):
        if "worker_id" in obj and "start" in obj:
            wid = obj["worker_id"]
            if wid not in cache:
                cache[wid] = "voice_notes" in shared_items(conn, who, wid)
            if not cache[wid]:
                for k in VOICE_FIELDS:
                    if k in obj:
                        obj[k] = None
        for v in obj.values():
            _blank_voice(v, conn, who, cache)


def company_view(resp):
    """after_request: blanks voice notes, exact positions and pay in answers to a manager or director,
    and voice notes the worker did not share in answers to a caseworker."""
    who = g.get("who")
    if not (who and is_staff(who)) or resp.mimetype != "application/json" or resp.direct_passthrough:
        return resp
    if is_staff(who, "caseworker") and request.endpoint in ("case_detail", "case_export", "list_cases"):
        return resp  # the case itself was built with only what the worker shared
    try:
        data = json.loads(resp.get_data())
    except ValueError:
        return resp
    if is_staff(who, "caseworker"):
        _blank_voice(data, get_db(), who, {})
    else:
        _blank(data)
    resp.set_data(json.dumps(data, ensure_ascii=False))
    return resp
