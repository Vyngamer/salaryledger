"""Reset the demo to the same starting state every time.

    python seed.py          demo start: Rahim's Jul-Nov shifts, Jul-Oct payslips checked,
                            November payslip NOT yet checked, Rahim's case NOT yet shared
                            (the live demo does those two steps).
    python seed.py --full   demo end state: also checks the November payslip and shares
                            Rahim's case with TWC2 (for building the caseworker screens).

Workers: Murugan is 1, Karim 2, Rahim 3 (the worker app's demo worker; sign up with 8000 0003, or with
company code SBPL and employee number E10427), Suresh 4 and Hossain 5 (Sample Builders, for the team screens).
Staff list (sign-up by company code + employee number, SMS code = SMS_DEMO_CODE): see STAFF_LIST.
Rahim's numbers match the handover: 160 h unpaid overtime ($1,258.74) and 6 unpaid
rest days ($461.52) over Jul-Nov 2026, total $1,720.26; November alone is $360.14.
"""
import json
import os
import random
import shutil
import sys
import uuid
from calendar import monthrange
from datetime import date, datetime, timedelta
from pathlib import Path

import case_builder
import proof
import config
import db
import rules

SAMPLE_DIR = config.BASE_DIR / "sample_data"

# Inserted in this order, so Murugan is worker 1, Karim 2 and Rahim 3 (the worker app's demo worker).
# Phone numbers are sample data: signing up in the app with 8000 0003 signs in as Rahim.
MURUGAN = dict(name="Murugan Selvam", language="ta", basic_salary=900.0, trade="general worker",
               employer="Sample Marine Pte Ltd", site="Jurong Port Road",
               site_lat=1.3080, site_lng=103.7180, phone="+6580000001",
               hours_per_day=8, pay_day=7, days_per_week=6)
KARIM = dict(name="Karim Hossain", language="bn", basic_salary=1000.0, trade="rebar worker",
             employer="Sample Builders Pte Ltd", site="Tuas Block C",
             site_lat=1.3196, site_lng=103.6486, phone="+6580000002",
             hours_per_day=8, pay_day=7, days_per_week=6)
RAHIM = dict(name="Rahim Uddin", language="bn", basic_salary=1000.0, trade="rebar worker",
             employer="Sample Builders Pte Ltd", site="Tuas Block C",
             site_lat=1.3196, site_lng=103.6486, phone="+6580000003",
             hours_per_day=8, pay_day=7, days_per_week=6)
SURESH = dict(name="Suresh Kumar", language="ta", basic_salary=1000.0, trade="formwork carpenter",
              employer="Sample Builders Pte Ltd", site="Tuas Block C",
              site_lat=1.3196, site_lng=103.6486, phone="+6580000004",
              hours_per_day=8, pay_day=7, days_per_week=6)
HOSSAIN = dict(name="Hossain Mia", language="bn", basic_salary=950.0, trade="general worker",
               employer="Sample Builders Pte Ltd", site="Tuas Block C",
               site_lat=1.3196, site_lng=103.6486, phone="+6580000005",
               hours_per_day=8, pay_day=7, days_per_week=6)
COMPANIES = [("SBPL", "Sample Builders Pte Ltd", "Sample Builders"),
             ("SMPL", "Sample Marine Pte Ltd", "Sample Marine")]
# (company code, employee no, role, name, phone, site, worker key or staff username). Sample data only.
STAFF_LIST = [("SBPL", "E10427", "worker", "Rahim Uddin", "+6580000003", "Tuas Block C", "rahim"),
              ("SBPL", "E10431", "worker", "Karim Hossain", "+6580000002", "Tuas Block C", "karim"),
              ("SBPL", "E10433", "worker", "Suresh Kumar", "+6580000004", "Tuas Block C", "suresh"),
              ("SBPL", "E10440", "worker", "Hossain Mia", "+6580000005", "Tuas Block C", "hossain"),
              ("SBPL", "M00012", "manager", "Tan Wei Ming", "+6580000012", "Tuas Block C", "manager"),
              ("SBPL", "M00013", "manager", "Muthu Rajan", "+6580000013", "Tuas Block C", "supervisor2"),
              ("SBPL", "M00014", "manager", "Aung Kyaw Min", "+6580000014", "Punggol grass cutting", "supervisor3"),
              ("SBPL", "M00015", "manager", "Chen Jian Hua", "+6580000015", "Tengah Block 5", "supervisor4"),
              ("SBPL", "M00016", "manager", "Siti Rahmah", "+6580000016", "Changi depot", "supervisor5"),
              ("SBPL", "D00001", "boss", "Lim Hui Ling", "+6580000101", "All sites", "director"),
              ("SMPL", "E20001", "worker", "Murugan Selvam", "+6580000001", "Jurong Port Road", "murugan")]
# (org, name, address, area, lat, lng, radius_m, worker keys). Addresses are the streets at these points on
# the OneMap base map; no land lot numbers, since we have no real ones (the app shows a lot only when set).
SITES = [("Sample Builders Pte Ltd", "Tuas Block C", "Tuas Avenue 11", "Tuas", 1.3196, 103.6486, 300,
          ["karim", "rahim", "suresh", "hossain"]),
         ("Sample Builders Pte Ltd", "Punggol grass cutting", "Sentul Crescent, by Punggol Waterway", "Punggol",
          1.4103, 103.9026, 150, []),
         ("Sample Builders Pte Ltd", "Tengah Block 5", "Tengah Drive", "Tengah", 1.3580, 103.7360, 250, []),
         ("Sample Builders Pte Ltd", "Changi depot", "Changi Business Park Crescent", "Changi", 1.3340, 103.9650, 200, []),
         ("Sample Marine Pte Ltd", "Jurong Port Road", "Jalan Buroh, Jurong Wharf", "Jurong", 1.3080, 103.7180, 300,
          ["murugan"])]
# (name, role, org, sign-in username). Every demo staff password is config.STAFF_DEMO_PASSWORD.
# In the app: role 'manager' = Site Supervisor (one per group of 10 workers), 'director' = Site Manager.
STAFF = [("Tan Wei Ming", "manager", "Sample Builders Pte Ltd", "manager"),
         ("Muthu Rajan", "manager", "Sample Builders Pte Ltd", "supervisor2"),
         ("Aung Kyaw Min", "manager", "Sample Builders Pte Ltd", "supervisor3"),
         ("Chen Jian Hua", "manager", "Sample Builders Pte Ltd", "supervisor4"),
         ("Siti Rahmah", "manager", "Sample Builders Pte Ltd", "supervisor5"),
         ("Lim Hui Ling", "director", "Sample Builders Pte Ltd", "director"),
         ("Priya Nair", "caseworker", "TWC2", "twc2"),
         ("Daniel Ong", "caseworker", "MWC", "mwc")]
_staff_hashes = {}  # hashing is slow on purpose: once per username per process


def staff_password_hash(username):
    from auth import hash_pin
    key = (username, config.STAFF_DEMO_PASSWORD)
    if key not in _staff_hashes:
        _staff_hashes[key] = hash_pin(config.STAFF_DEMO_PASSWORD)
    return _staff_hashes[key]

# Overtime logged per month (Mon-Sat). Payslips pay 40 h each month,
# so unpaid = 30, 30, 32, 32, 36 = 160 h. Rest days worked (Sundays), none paid: 6.
# Rahim's normal week is the usual 44 hours: 8 h Monday to Friday and 4 h on Saturday (8 h on a Saturday
# when the week has fewer working weekdays), so every hour past that is overtime by the day or by the
# 44-hour week. He has public holidays off (National Day on Mon 10 Aug, Deepavali on Mon 9 Nov).
OT_LOGGED = {"2026-07": 70, "2026-08": 70, "2026-09": 72, "2026-10": 72, "2026-11": 76}
SUNDAYS_WORKED = {"2026-07": [12], "2026-08": [16], "2026-09": [13], "2026-10": [11, 25], "2026-11": [15]}
NOV_LONG_DAYS = [10, 19, 26]          # net > 12 h: "several long days"
NOV_NO_REPLY = 6                      # manager never answered
NOV_DISPUTED = 19                     # manager's end-shift report, open for the director
# Earlier shifts the manager never answered (keeps evidence strength at 92%).
OLD_NO_REPLY = {"2026-07": [3, 17, 24, 31], "2026-08": [7, 21, 28], "2026-09": [4, 18], "2026-10": [9, 23, 30]}
COWORKER_BACKED = {"2026-07": [17], "2026-11": [NOV_NO_REPLY]}

NOTES = {
    10: ("আজ রাত সাড়ে নটা পর্যন্ত কাজ করতে বলা হয়েছে", "I was told to work until 9:30 tonight",
         {"start": None, "end": "21:30", "break_min": None, "issue": "stayed_late"}),
    19: ("স্ল্যাব ঢালাই শেষ করতে বলা হয়েছিল, রাত সাড়ে নটা পর্যন্ত ছিলাম", "Told to finish the slab pour, stayed until 9:30pm",
         {"start": None, "end": "21:30", "break_min": None, "issue": "stayed_late"}),
    26: ("ওভারটাইম দেওয়া হবে না বলেছে", "They said this overtime will not be paid",
         {"start": None, "end": None, "break_min": None, "issue": "unpaid_ot"}),
}


def working_day(day):
    """Rahim works Monday to Saturday, but not on a public holiday."""
    return day.weekday() != 6 and day.isoformat() not in rules.PUBLIC_HOLIDAYS


def normal_hours(day):
    """The normal hours of Rahim's working day: 8, and on Saturday what is left of the 44-hour week
    after the weekdays he worked (Jul-Dec 2026; the first shift is on Wed 1 Jul)."""
    if day.weekday() < 5:
        return 8.0
    monday = day - timedelta(days=5)
    weekdays = [monday + timedelta(days=i) for i in range(5)]
    worked = sum(1 for d in weekdays if d >= date(2026, 7, 1) and working_day(d))
    return float(min(8, max(0, 44 - 8 * worked)))


def ot_plan(month, total_hours, long_days=()):
    """Spread total_hours of overtime (in quarter hours) over the month's working days."""
    y, m = map(int, month.split("-"))
    days = [d for d in range(1, monthrange(y, m)[1] + 1) if working_day(date(y, m, d))]
    units = total_hours * 4
    plan = {d: 20 for d in long_days}  # 5 h overtime -> 13 h net day
    rest = [d for d in days if d not in plan]
    left = units - sum(plan.values())
    base, extra = divmod(left, len(rest))
    for i, d in enumerate(rest):
        plan[d] = base + (1 if i < extra else 0)
    assert sum(plan.values()) == units
    return {d: plan[d] / 4 for d in days}


def make_payslip_image(path: Path, month_label: str):
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (900, 1200), "white")
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 28)
        big = ImageFont.truetype("DejaVuSans-Bold.ttf", 36)
    except OSError:
        font = big = ImageFont.load_default()
    lines = [
        ("SAMPLE BUILDERS PTE LTD", big), ("Itemised Payslip (SAMPLE DATA)", font), ("", font),
        (f"Pay period: {month_label}", font), ("Employee: Rahim Uddin", font),
        ("Date of payment: 05 Dec 2026", font), ("Mode of payment: Bank transfer", font), ("", font),
        ("Basic salary                 1,000.00", font),
        ("Overtime hours               40.0", font),
        ("Overtime pay                   314.68", font),
        ("Rest day pay                     0.00", font),
        ("Allowances                       0.00", font),
        ("Deductions                       0.00", font), ("", font),
        ("NET PAY                      1,314.68", big),
    ]
    y = 60
    for text, f in lines:
        d.text((60, y), text, fill="black", font=f)
        y += 56
    path.parent.mkdir(parents=True, exist_ok=True)
    img = img.rotate(1.5, expand=False, fillcolor="white")  # looks photographed
    img.save(path)


def reset_files():
    db_in_use = False
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(config.DATABASE_PATH) + suffix)
        if p.exists():
            try:
                p.unlink()
            except PermissionError:  # Windows: app.py still has the database open
                db_in_use = True
    if db_in_use:
        conn = db.connect()
        db.drop_all(conn)
        conn.close()
    if config.UPLOAD_DIR.exists():
        shutil.rmtree(config.UPLOAD_DIR, ignore_errors=True)
    for sub in ("selfies", "voice", "payslips"):
        (config.UPLOAD_DIR / sub).mkdir(parents=True, exist_ok=True)


def add_worker(conn, w):
    cols = ", ".join(w)
    return conn.execute(f"INSERT INTO workers ({cols}) VALUES ({', '.join('?' * len(w))})",
                        tuple(w.values())).lastrowid


def add_shift(conn, rng, worker, start_dt, net_hours, break_min=60, note=None):
    jitter = rng.randint(-4, 6)
    start = start_dt + timedelta(minutes=jitter)
    end = start + timedelta(minutes=break_min + round(net_hours * 60))
    lat = worker["site_lat"] + rng.uniform(-0.0004, 0.0004)
    lng = worker["site_lng"] + rng.uniform(-0.0004, 0.0004)
    sid = conn.execute(
        "INSERT INTO shifts (worker_id, start, break_min, lat, lng, status) VALUES (?, ?, ?, ?, ?, 'pending')",
        (worker["id"], db.iso(start), break_min, round(lat, 6), round(lng, 6))).lastrowid
    if note:
        text, english, facts = note
        conn.execute("UPDATE shifts SET note_text=?, note_facts=? WHERE id=?",
                     (english, json.dumps(facts, ensure_ascii=False), sid))
    db.seal_shift(conn, sid, end=db.iso(end), end_source="live",
                  end_lat=round(lat + rng.uniform(-0.0002, 0.0002), 6),
                  end_lng=round(lng + rng.uniform(-0.0002, 0.0002), 6),
                  sealed_at=db.iso(end + timedelta(seconds=rng.randint(5, 50))))
    return sid, end


def confirm(conn, sid, end, kind="manager", decision="confirmed", note=None, delay_h=14):
    conn.execute("INSERT INTO confirmations (shift_id, kind, decision, note, created_at) VALUES (?, ?, ?, ?, ?)",
                 (sid, kind, decision, note, db.iso(end + timedelta(hours=delay_h))))
    if kind == "manager" and decision == "confirmed":
        conn.execute("UPDATE shifts SET status='confirmed' WHERE id=?", (sid,))


def seed_rahim(conn, rng, worker):
    for month, ot_total in OT_LOGGED.items():
        y, m = map(int, month.split("-"))
        plan = ot_plan(month, ot_total, NOV_LONG_DAYS if month == "2026-11" else ())
        rows = [(d, normal_hours(date(y, m, d)) + ot) for d, ot in plan.items()] + \
               [(d, 8.0) for d in SUNDAYS_WORKED[month]]
        for d, net in sorted(rows):
            note = NOTES.get(d) if month == "2026-11" else None
            sid, end = add_shift(conn, rng, worker, datetime(y, m, d, 8, 0), net, note=note)
            if month == "2026-11" and d == NOV_DISPUTED:
                report = "Worker was released at 6:00 pm after the pour. Hours after 6 pm not approved."
                manager_end = db.iso(datetime(y, m, d, 18, 0))
                confirm(conn, sid, end, decision="report", note=report, delay_h=13)
                conn.execute(
                    "INSERT INTO disputes (shift_id, report, manager_end, worker_reply, status, created_at) "
                    "VALUES (?, ?, ?, ?, 'open', ?)",
                    (sid, report, manager_end,
                     "Supervisor told us to finish the slab pour. We stopped at 9:30 pm. Others were there.",
                     db.iso(end + timedelta(hours=13))))
                conn.execute("UPDATE shifts SET status='disputed' WHERE id=?", (sid,))
                for _ in range(2):  # two co-workers back him up, anonymously
                    confirm(conn, sid, end, kind="coworker", delay_h=15)
                continue
            no_reply = (month == "2026-11" and d == NOV_NO_REPLY) or d in OLD_NO_REPLY.get(month, [])
            if d in COWORKER_BACKED.get(month, []):
                confirm(conn, sid, end, kind="coworker", delay_h=20)
            if not no_reply:
                confirm(conn, sid, end, delay_h=rng.randint(10, 30))
            # no_reply shifts stay 'pending'; the 48-hour rule turns them into no_reply on read.


# December so far (this month at demo time). The 3 Dec shift gets no manager reply (worker app contract).
DECEMBER = [  # (day, net hours, manager confirms, co-worker confirms, voice note)
    (1, 11.0, True, 0, None),
    (2, 11.5, True, 1, None),
    (3, 12.0, False, 1, ("স্ল্যাব শেষ করতে রাত ৯টা পর্যন্ত থাকতে বলা হয়েছিল", "Told to stay until 9pm to finish the slab",
                         {"start": None, "end": "21:00", "break_min": None, "issue": "stayed_late"})),
    (4, 11.0, True, 0, None),
    (5, 6.5, True, 0, None),     # Saturday: 4 normal hours + 2.5 overtime
    (7, 10.0, True, 0, None),
]


def seed_rahim_december(conn, rng, worker):
    now = db.now()
    for d, net, manager, coworkers, note in DECEMBER:
        if datetime(2026, 12, d, 8, 0) + timedelta(hours=net + 2) > now:
            continue  # never seed a shift that has not happened yet
        sid, end = add_shift(conn, rng, worker, datetime(2026, 12, d, 8, 0), net, note=note)
        for _ in range(coworkers):
            confirm(conn, sid, end, kind="coworker", delay_h=15)
        if manager:
            confirm(conn, sid, end, delay_h=rng.randint(10, 20))


def add_payslip(conn, worker, month, figures, photo=None):
    shifts = db.worker_shifts(conn, worker["id"], month)
    check = rules.check_pay(shifts, figures, worker["basic_salary"], db.week_before(conn, worker["id"], month))
    conn.execute("INSERT INTO payslips (worker_id, month, photo_path, figures_json, check_json, created_at) "
                 "VALUES (?, ?, ?, ?, ?, ?)",
                 (worker["id"], month, photo, json.dumps(figures, ensure_ascii=False),
                  json.dumps(check, ensure_ascii=False), f"{month}-28T20:00"))
    return check


def rahim_figures(month):
    """Rahim's payslip for a month, as ai.extract_payslip() reads the sample photo (ai/demo_answers/payslip.json):
    the payslip has no "rest days worked" line, so that figure is unread."""
    return {"month": month, "basic": 1000.0, "ot_hours": 40, "ot_pay": 314.68, "rest_days_worked": None,
            "rest_day_pay": 0.0, "deductions": 0.0, "net": 1314.68, "confidence": 0.83,
            "missing": ["rest_days_worked"]}


def share_case(conn, worker, ngo, status, created_at):
    shifts = db.worker_shifts(conn, worker["id"])
    rows = conn.execute("SELECT month, check_json FROM payslips WHERE worker_id=? ORDER BY month, id",
                        (worker["id"],)).fetchall()
    checks = list({r["month"]: json.loads(r["check_json"]) for r in rows}.values())
    case = case_builder.build(worker, shifts, checks)
    conn.execute("INSERT INTO cases (worker_id, ngo, status, summary, created_at) VALUES (?, ?, ?, ?, ?)",
                 (worker["id"], ngo, status, json.dumps(case, ensure_ascii=False), created_at))
    proof.seal_case(conn, conn.execute("SELECT MAX(id) FROM cases").fetchone()[0])  # verify code for the summary
    return case


def seed_team(conn, workers, staff_ids):
    """Companies, their staff lists and work sites (team screens and staff-list sign-up)."""
    for code, name, short in COMPANIES:
        conn.execute("INSERT INTO companies (code, name, short) VALUES (?, ?, ?)", (code, name, short))
    for code, eno, role, name, phone, site, key in STAFF_LIST:
        conn.execute("INSERT INTO staff_list (company_code, employee_no, role, name, phone, site, worker_id, staff_id) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (code, eno, role, name, phone, site, workers[key]["id"] if role == "worker" else None,
                      staff_ids[key] if role != "worker" else None))
        if role == "worker":
            conn.execute("UPDATE workers SET company_code=?, employee_no=?, verified=1 WHERE id=?",
                         (code, eno, workers[key]["id"]))
    for org, name, address, area, lat, lng, radius, keys in SITES:
        sid = conn.execute("INSERT INTO sites (org, name, address, area, lat, lng, shape, radius_m) "
                           "VALUES (?, ?, ?, ?, ?, ?, 'circle', ?)", (org, name, address, area, lat, lng, radius)).lastrowid
        for k in keys:
            conn.execute("INSERT INTO site_workers (site_id, worker_id) VALUES (?, ?)", (sid, workers[k]["id"]))


def seed_today(conn, suresh):
    """Today at Tuas Block C for the manager's Live screen and alerts: Suresh checked in at 08:05 but
    1.2 km from the site (sent elsewhere by his supervisor). Not seeded before 08:05 or on a Sunday."""
    now = db.now()
    start = now.replace(hour=8, minute=5, second=0)
    if now.weekday() == 6 or now < start:
        return
    conn.execute("INSERT INTO shifts (worker_id, start, break_min, lat, lng, status, note_text) "
                 "VALUES (?, ?, 60, ?, ?, 'pending', ?)",
                 (suresh["id"], db.iso(start), round(suresh["site_lat"] + 0.0108, 6),
                  round(suresh["site_lng"] + 0.0004, 6), "Sent to Punggol by the supervisor"))  # his own voice note


def seed_to_confirm(conn, hossain):
    """Hossain's last working day (yesterday, or Saturday after a Sunday): checked out at the site and
    sealed, still waiting for the manager. Gives the demo's Confirm hours screen a shift inside its
    48 hours."""
    day = db.now().date() - timedelta(days=1)
    if day.weekday() == 6:
        day -= timedelta(days=1)
    start = datetime(day.year, day.month, day.day, 8, 0)
    end = start + timedelta(hours=11, minutes=30)
    lat, lng = hossain["site_lat"] + 0.0004, hossain["site_lng"] - 0.0003
    sid = conn.execute("INSERT INTO shifts (worker_id, start, break_min, lat, lng, status) "
                       "VALUES (?, ?, 60, ?, ?, 'pending')", (hossain["id"], db.iso(start), lat, lng)).lastrowid
    db.seal_shift(conn, sid, end=db.iso(end), end_lat=lat, end_lng=lng, sealed_at=db.iso(end))


# The rest of Sample Builders' 50 workers (sample names; employee numbers E10501-E10546, phones +65 8000 1001-1046).
CREW = [
    ("Abdul Karim", "bn", "rebar worker"), ("Mohammad Rafiq", "bn", "general worker"), ("Shahidul Islam", "bn", "scaffolder"),
    ("Jahangir Alam", "bn", "rebar worker"), ("Nurul Amin", "bn", "concreter"), ("Rubel Hossain", "bn", "general worker"),
    ("Sohel Rana", "bn", "formwork carpenter"), ("Mizanur Rahman", "bn", "rebar worker"), ("Faruk Ahmed", "bn", "scaffolder"),
    ("Kamal Uddin", "bn", "general worker"), ("Monir Hossain", "bn", "concreter"), ("Arif Hasan", "bn", "rebar worker"),
    ("Shafiqul Islam", "bn", "general worker"), ("Rasel Mia", "bn", "formwork carpenter"), ("Habibur Rahman", "bn", "scaffolder"),
    ("Delwar Hossain", "bn", "general worker"),
    ("Murali Krishnan", "ta", "formwork carpenter"), ("Senthil Kumar", "ta", "general worker"), ("Rajesh Pandian", "ta", "electrician"),
    ("Vignesh Raman", "ta", "plumber"), ("Karthik Subramaniam", "ta", "general worker"), ("Ganesan Velu", "ta", "concreter"),
    ("Prakash Arumugam", "ta", "formwork carpenter"), ("Saravanan Muthu", "ta", "general worker"), ("Arjun Selvaraj", "ta", "rebar worker"),
    ("Manikandan Ravi", "ta", "scaffolder"), ("Balaji Natarajan", "ta", "electrician"),
    ("Kyaw Zin Htet", "my", "general worker"), ("Min Thu Aung", "my", "scaffolder"), ("Zaw Lin Oo", "my", "rebar worker"),
    ("Htet Aung Naing", "my", "general worker"), ("Thant Zin Win", "my", "concreter"), ("Soe Moe Kyaw", "my", "formwork carpenter"),
    ("Ye Min Tun", "my", "general worker"), ("Naing Lin Aung", "my", "plumber"), ("Win Ko Ko", "my", "general worker"),
    ("Wang Jun", "zh", "formwork carpenter"), ("Li Qiang", "zh", "general worker"), ("Zhang Wei", "zh", "electrician"),
    ("Liu Yang", "zh", "rebar worker"), ("Chen Gang", "zh", "concreter"), ("Zhao Lei", "zh", "general worker"),
    ("Huang Ming", "zh", "scaffolder"), ("Zhou Bin", "zh", "plumber"), ("Wu Hao", "zh", "general worker"),
    ("Xu Feng", "zh", "formwork carpenter"),
]
# (group, Site Supervisor username, site). Group A is the demo group: Rahim, Karim, Suresh, Hossain and 6 more.
GROUPS = [("Group A", "manager", "Tuas Block C"), ("Group B", "supervisor2", "Tuas Block C"),
          ("Group C", "supervisor3", "Punggol grass cutting"), ("Group D", "supervisor4", "Tengah Block 5"),
          ("Group E", "supervisor5", "Changi depot")]
NOT_IN_TODAY = {7, 19, 33, 44}      # CREW indexes with no check-in yet today (grey "hasn't checked in" alerts)
PENDING_YESTERDAY = {2, 11, 25, 38}  # CREW indexes whose last working day still waits for their Site Supervisor


def last_working_day(today):
    day = today - timedelta(days=1)
    return day - timedelta(days=1) if day.weekday() == 6 else day


def seed_crew(conn, staff_ids, demo_workers):
    """46 more Sample Builders workers, 5 groups of 10 (each with a Site Supervisor and a site), and their
    December so far: Monday to Saturday, confirmed by their supervisor; most checked in this morning.
    Uses its own random numbers, so Rahim's record and totals do not change."""
    rng = random.Random(23)
    site_of = {r["name"]: dict(r) for r in conn.execute("SELECT * FROM sites WHERE org='Sample Builders Pte Ltd'")}
    group_ids = []
    for name, username, site in GROUPS:
        group_ids.append(conn.execute("INSERT INTO work_groups (org, name, supervisor_id, site_id) VALUES (?, ?, ?, ?)",
                                      ("Sample Builders Pte Ltd", name, staff_ids[username], site_of[site]["id"])).lastrowid)
    # Group A: the four demo workers + the first 6 of the crew; then 10 to a group.
    members = {0: [w["id"] for w in demo_workers]}
    now = db.now()
    today = now.date()
    yesterday = last_working_day(today)
    crew = []
    for i, (name, lang, trade) in enumerate(CREW):
        gi = 0 if i < 6 else 1 + (i - 6) // 10
        site = site_of[GROUPS[gi][2]]
        w = dict(name=name, language=lang, basic_salary=float(rng.choice([900, 950, 1000, 1050, 1100])), trade=trade,
                 employer="Sample Builders Pte Ltd", site=site["name"], site_lat=site["lat"], site_lng=site["lng"],
                 phone=f"+658000{1001 + i}", hours_per_day=8, pay_day=7, days_per_week=6)
        w["id"] = add_worker(conn, w)
        eno = f"E{10501 + i}"
        conn.execute("UPDATE workers SET company_code='SBPL', employee_no=?, verified=1 WHERE id=?", (eno, w["id"]))
        conn.execute("INSERT INTO staff_list (company_code, employee_no, role, name, phone, site, worker_id) "
                     "VALUES ('SBPL', ?, 'worker', ?, ?, ?, ?)", (eno, name, w["phone"], site["name"], w["id"]))
        members.setdefault(gi, []).append(w["id"])
        crew.append((i, w))
    for gi, ids in members.items():
        site = site_of[GROUPS[gi][2]]
        for wid in ids:
            conn.execute("UPDATE workers SET group_id=? WHERE id=?", (group_ids[gi], wid))
            conn.execute("DELETE FROM site_workers WHERE worker_id=?", (wid,))
            conn.execute("INSERT INTO site_workers (site_id, worker_id) VALUES (?, ?)", (site["id"], wid))
    for i, w in crew:
        day = date(2026, 12, 1)
        while day < today:
            if day.weekday() != 6:
                start = datetime(day.year, day.month, day.day, 8, 0)
                net = 4.0 if day.weekday() == 5 else 8.0
                net += rng.choice([0, 1, 1.5, 2, 2.5, 3])
                if start + timedelta(hours=net + 2) <= now:
                    sid, end = add_shift(conn, rng, w, start, net)
                    if not (day == yesterday and i in PENDING_YESTERDAY):
                        confirm(conn, sid, end, delay_h=rng.randint(6, 20))
            day += timedelta(days=1)
        start = now.replace(hour=7, minute=50, second=0, microsecond=0) + timedelta(minutes=rng.randint(0, 25))
        if today.weekday() != 6 and i not in NOT_IN_TODAY and start <= now:
            conn.execute("INSERT INTO shifts (worker_id, start, break_min, lat, lng, status) VALUES (?, ?, 60, ?, ?, 'pending')",
                         (w["id"], db.iso(start), round(w["site_lat"] + rng.uniform(-0.0006, 0.0006), 6),
                          round(w["site_lng"] + rng.uniform(-0.0006, 0.0006), 6)))
    return group_ids


def seed_murugan(conn, rng, worker):
    """Second case for the caseworker inbox: paid in cash, no payslips."""
    for d in range(2, 29):
        if date(2026, 11, d).weekday() == 6:
            continue
        sid, end = add_shift(conn, rng, worker, datetime(2026, 11, d, 7, 30), 10.5)
        confirm(conn, sid, end, kind="coworker", delay_h=16)
    add_payslip(conn, worker, "2026-11", {"month": "2026-11", "no_payslip": True, "payment_method": "cash",
                                          "amount_paid": 900.0, "pay_date": "2026-12-04"})
    share_case(conn, worker, "MWC", "reviewing", "2026-12-06T10:15")


def seed_safety(conn, karim, rahim, suresh):
    """A few safety lessons already passed, so the Site Supervisor's group list shows a mix (safety.py)."""
    done = {karim["id"]: ("basics", "crane", "vehicles", "height", "heat"), rahim["id"]: ("basics", "crane"),
            suresh["id"]: ("basics",)}
    for wid, lessons in done.items():
        for i, lesson in enumerate(lessons):
            conn.execute("INSERT INTO safety_passes (worker_id, lesson, score, total, passed_at) VALUES (?, ?, 3, 3, ?)",
                         (wid, lesson, f"2026-11-{10 + i:02d}T20:{15 + i:02d}"))


def seed_unsuccessful_claim(conn, rahim, staff_ids):
    """For the stage demo (48 h + 120 h cannot be shown live): Rahim's October pay claim already went to his Site
    Supervisor, then the Site Manager, and was not approved. It opens from Payslip > Past checks (timeline, then
    What to do next). The answer is marked seen, so no red banner covers the November demo on the Today screen.
    No money figure changes: claims never feed the pay check or the case."""
    import claims
    import notify
    w = dict(conn.execute("SELECT * FROM workers WHERE id=?", (rahim["id"],)).fetchone())
    p = conn.execute("SELECT id, check_json FROM payslips WHERE worker_id=? AND month='2026-10' ORDER BY id DESC LIMIT 1",
                     (w["id"],)).fetchone()
    owed = round(float(json.loads(p["check_json"]).get("owed_total") or 0), 2) if p else 0
    if not p or owed <= 0:
        return None
    now = db.now()
    sent, escalated, decided = now - timedelta(days=8), now - timedelta(days=6), now - timedelta(days=4)
    rid = claims.start(conn, payslip_id=p["id"], worker=w, to="supervisor", month="2026-10", owed=owed,
                       message="October pay is short\nMy overtime and rest days in October were not paid in full.",
                       attachments=["payslip", "shifts", "breakdown"], voice=None, lang=w.get("language") or "en",
                       share_photo=True)
    conn.execute("UPDATE raises SET sent_at=?, supervisor_due=?, escalated_at=?, manager_due=?, decision_note=?, "
                 "stage='manager', reply_due=? WHERE id=?",
                 (db.iso(sent), db.iso(sent + timedelta(hours=config.CLAIM_SUPERVISOR_HOURS)), db.iso(escalated),
                  db.iso(escalated + timedelta(hours=config.CLAIM_MANAGER_HOURS)), "Overtime was paid as per company records.",
                  (escalated + timedelta(hours=config.CLAIM_MANAGER_HOURS)).date().isoformat(), rid))
    conn.execute("UPDATE raises SET stage='unsuccessful', status='unsuccessful', decided_at=?, decided_by=?, "
                 "decision_note=?, reason='rejected' WHERE id=?",
                 (db.iso(decided), staff_ids.get("director"), "Company records show overtime was paid correctly.", rid))
    old_push = notify.push_on
    notify.push_on = lambda: False  # never push from the seed
    try:
        nid = notify.send(conn, w["id"], "claim_unsuccessful", rid)
    finally:
        notify.push_on = old_push
    conn.execute("UPDATE notifications SET created_at=?, read_at=? WHERE id=?", (db.iso(decided), db.iso(decided), nid))
    return rid


def main(full=False):
    reset_files()
    conn = db.connect()
    db.init_db(conn)
    # New id on every reset: the worker app clears its phone-side state when it changes.
    db.set_meta(conn, "seed_id", uuid.uuid4().hex)
    rng = random.Random(7)

    murugan = dict(MURUGAN, id=add_worker(conn, MURUGAN))
    karim = dict(KARIM, id=add_worker(conn, KARIM))
    rahim = dict(RAHIM, id=add_worker(conn, RAHIM))
    suresh = dict(SURESH, id=add_worker(conn, SURESH))
    hossain = dict(HOSSAIN, id=add_worker(conn, HOSSAIN))
    staff_ids = {}
    for name, role, org, username in STAFF:
        staff_ids[username] = conn.execute(
            "INSERT INTO staff (name, role, org, username, password_hash) VALUES (?, ?, ?, ?, ?)",
            (name, role, org, username, staff_password_hash(username))).lastrowid
    seed_team(conn, {"murugan": murugan, "karim": karim, "rahim": rahim, "suresh": suresh, "hossain": hossain},
              staff_ids)

    seed_rahim(conn, rng, rahim)
    seed_rahim_december(conn, rng, rahim)
    for month in ("2026-07", "2026-08", "2026-09", "2026-10"):
        add_payslip(conn, rahim, month, rahim_figures(month))

    # The payslip photo Rahim photographs live in the demo.
    SAMPLE_DIR.mkdir(exist_ok=True)
    sample = SAMPLE_DIR / "payslip_2026-11.png"
    if not sample.exists():  # keep the committed photo; Windows lacks the font used to draw it
        make_payslip_image(sample, "01-30 Nov 2026")

    seed_murugan(conn, rng, murugan)
    seed_today(conn, suresh)
    seed_to_confirm(conn, hossain)
    seed_crew(conn, staff_ids, [karim, rahim, suresh, hossain])
    seed_safety(conn, karim, rahim, suresh)
    if os.environ.get("SEED_DEMO_CLAIM", "true").strip().lower() not in ("0", "false", "no", "off"):
        seed_unsuccessful_claim(conn, rahim, staff_ids)

    if full:
        dest = config.UPLOAD_DIR / "payslips" / "seed_payslip_2026-11.png"
        shutil.copy(sample, dest)
        add_payslip(conn, rahim, "2026-11", rahim_figures("2026-11"), photo="payslips/seed_payslip_2026-11.png")
        share_case(conn, rahim, "TWC2", "shared", db.iso(db.now()))

    shifts = db.worker_shifts(conn, rahim["id"])
    chain = db.verify_chain(conn, rahim["id"])
    nov = rules.check_pay([s for s in shifts if s["start"].startswith("2026-11")],
                          rahim_figures("2026-11"), 1000.0, db.week_before(conn, rahim["id"], "2026-11"))
    print(f"Seeded {config.DATABASE_PATH.name}: workers Rahim (id {rahim['id']}), Karim (id {karim['id']}), "
          f"Murugan (id {murugan['id']}); {len(shifts)} shifts for Rahim; chain ok={chain['ok']}")
    print(f"November check (not stored unless --full): owed ${nov['owed_total']:.2f}")
    print(f"Sample payslip photo for the demo: {sample}")
    print("Staff sign-in (POST /api/staff/login): Site Supervisors manager, supervisor2-supervisor5; Site Manager "
          "director; caseworkers twc2, mwc; password from STAFF_DEMO_PASSWORD in .env")
    print("App sign-up by staff list: company SBPL, E10427 Rahim, Site Supervisors M00012-M00016, Site Manager D00001 "
          "(SMS code = SMS_DEMO_CODE)")
    conn.close()


if __name__ == "__main__":
    main(full="--full" in sys.argv)
