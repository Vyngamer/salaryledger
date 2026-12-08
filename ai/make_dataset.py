"""Build the Saksi Reader training set for Adaption AutoScientist.

Run:  python make_dataset.py            (writes into ./data/)
Out:  data/train.csv      prompt,completion   -> upload this to Adaption
      data/holdout.jsonl  same rows, never uploaded, used by eval_holdout.py
      data/note_seeds.csv English voice-note rows to translate with translate_notes.py

Three tasks share one model; the first line of every prompt says which task:
  TASK: payslip   OCR-style payslip text  -> payslip figures JSON (no confidence; ai.py adds it)
  TASK: note      worker voice-note text  -> {"english", "start", "end", "break_min", "issue"}
  TASK: summary   case JSON               -> ~80-word English summary using only given amounts

Every label is produced by this script, so every label is exactly right.
Standard library only.
"""
import csv
import json
import os
import random

random.seed(2026)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

N_PAYSLIP, N_NOTE, N_SUMMARY = 1050, 260, 360   # before the hold-out split
HOLDOUT_SHARE = 0.15

# ---------------------------------------------------------------- payslips
LABELS = {
    "basic": ["Basic Salary", "Basic Pay", "BASIC", "Basic Wage", "Basic Salary (基本工资)", "Monthly Basic"],
    "ot_hours": ["OT Hours", "Overtime Hrs", "O/T HRS", "OT (hrs)", "Total OT Hour", "加班时数 OT Hrs"],
    "ot_pay": ["OT Pay", "Overtime Pay", "O/T Amount", "OT Amt", "Overtime Payment"],
    "rest_days_worked": ["Rest Day Worked", "RD Worked (days)", "Sunday Work Days", "Rest Days Worked"],
    "rest_day_pay": ["Rest Day Pay", "RD Pay", "Sunday Pay", "Rest Day Work Pay"],
    "deductions": ["Total Deductions", "Deductions", "Less: Deductions", "TOTAL DEDUCTION"],
    "net": ["Net Pay", "Nett Salary", "Amount Payable", "Take Home Pay", "NET SALARY", "Net Amount Paid"],
}
DEDUCTION_ITEMS = ["Accommodation", "Meals", "Salary Advance", "Absent (1 day)", "Damage", "Transport", "Late"]
ALLOWANCES = ["Fixed Allowance", "Transport Allowance", "Site Allowance", "Attendance Bonus"]
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
FULL = ["January", "February", "March", "April", "May", "June", "July", "August",
        "September", "October", "November", "December"]
COMPANIES = ["[COMPANY] Construction Pte Ltd", "[COMPANY] Engineering Pte. Ltd.",
             "[COMPANY] Builders", "[COMPANY] Marine & Offshore Pte Ltd", "[COMPANY] M&E Services"]
OCR_SWAPS = {"0": "O", "1": "l", "5": "S", "8": "B", "a": "@", "e": "c", "i": "1", "o": "0"}
UNREADABLE = ["###", "?.??", "", "~~~", "(smudged)", "x,xxx.xx"]


def money(v):
    style = random.choice(["plain", "comma", "dollar", "sgd", "nodp"])
    if style == "plain":
        return f"{v:.2f}"
    if style == "comma":
        return f"{v:,.2f}"
    if style == "dollar":
        return f"${v:,.2f}"
    if style == "sgd":
        return f"S$ {v:,.2f}"
    return f"{v:,.0f}" if v == int(v) else f"{v:,.2f}"


def ocr_noise(text, rate):
    """Mangle letters in labels the way phone OCR does. Numbers are left alone."""
    out = []
    for ch in text:
        if ch.isalpha() and ch.lower() in OCR_SWAPS and random.random() < rate:
            out.append(OCR_SWAPS[ch.lower()])
        else:
            out.append(ch)
    return "".join(out)


def month_text(y, m):
    return random.choice([
        f"{MONTHS[m-1]} {y}", f"{m:02d}/{y}", f"{FULL[m-1]} {y}",
        f"Salary Period: 01/{m:02d}/{y} - 28/{m:02d}/{y}", f"Pay Month: {y}-{m:02d}",
        f"Period {FULL[m-1][:3]}-{str(y)[2:]}",
    ])


def make_payslip():
    y = random.choice([2025, 2026])
    m = random.randint(1, 12)
    basic = float(random.choice([450, 500, 550, 600, 650, 700, 750, 800, 850, 900, 950, 1000,
                                 1050, 1100, 1200, 1300, 1400, 1500, 1600, 1800, 2000, 2200, 2500]))
    hourly = 12 * basic / (52 * 44)
    ot_hours = random.choice([0, 8, 16, 24, 30, 36, 40, 48, 52, 60, 64, 72, 80, 88, 96, 104, 120])
    ot_hours += random.choice([0, 0, 0, 0.5])
    ot_style = random.random()
    if ot_style < 0.45:      # paid correctly
        ot_pay = round(1.5 * hourly * ot_hours, 2)
    elif ot_style < 0.8:     # flat hourly rate (common underpayment)
        ot_pay = round(random.choice([3.5, 4.0, 4.5, 5.0]) * ot_hours, 2)
    else:                    # capped or lump sum
        ot_pay = float(random.choice([100, 150, 200, 250, 300, 420]))
    rd = random.choice([0, 0, 0, 1, 2, 2, 3, 4])
    rd_pay = round(rd * 2 * 12 * basic / (52 * 6), 2) if random.random() < 0.5 else float(random.choice([0, 0, 20 * rd, 30 * rd]))
    ded_items = random.sample(DEDUCTION_ITEMS, random.randint(0, 3))
    ded_vals = [float(random.choice([20, 30, 50, 60, 80, 100, 120, 150, 200])) for _ in ded_items]
    deductions = round(sum(ded_vals), 2)
    allow_items = random.sample(ALLOWANCES, random.randint(0, 2))
    allow_vals = [float(random.choice([30, 50, 80, 100, 150])) for _ in allow_items]
    net = round(basic + ot_pay + rd_pay + sum(allow_vals) - deductions, 2)

    truth = {"month": f"{y}-{m:02d}", "basic": basic, "ot_hours": ot_hours, "ot_pay": ot_pay,
             "rest_days_worked": rd, "rest_day_pay": rd_pay, "deductions": deductions, "net": net}

    # Decide which fields the "photo" lost. About 30% of slips lose 1-2 fields.
    missing = []
    if random.random() < 0.3:
        missing = random.sample([k for k in truth if k != "month"], random.randint(1, 2))
    if random.random() < 0.05:
        missing.append("month")
    # Some payslips simply do not have a rest-day line at all.
    omit_rd_lines = rd == 0 and random.random() < 0.5

    def val(key, v):
        if key in missing:
            return random.choice(UNREADABLE)
        if key in ("ot_hours", "rest_days_worked"):
            return f"{v:g}"
        return money(v)

    layout = random.choice(["colon", "dots", "pipes", "spaces"])

    def line(label, value):
        if layout == "colon":
            return f"{label}: {value}"
        if layout == "dots":
            return f"{label} {'.' * random.randint(3, 12)} {value}"
        if layout == "pipes":
            return f"| {label} | {value} |"
        return f"{label}{' ' * random.randint(3, 20)}{value}"

    rows = []
    rows.append(random.choice(COMPANIES))
    rows.append(random.choice(["ITEMISED PAYSLIP", "PAY SLIP", "Salary Slip", "PAYSLIP / 工资单"]))
    rows.append(f"Employee: [NAME]   FIN: [ID]")
    rows.append("Period: (unreadable)" if "month" in missing else month_text(y, m))
    rows.append(random.choice(["Designation: Rebar Worker", "Trade: Formwork", "Position: General Worker",
                               "Occupation: Scaffolder", "Job: Welder"]))
    rows.append(line(random.choice(LABELS["basic"]), val("basic", basic)))
    for a, v in zip(allow_items, allow_vals):
        rows.append(line(a, money(v)))
    rows.append(line(random.choice(LABELS["ot_hours"]), val("ot_hours", ot_hours)))
    rows.append(line(random.choice(LABELS["ot_pay"]), val("ot_pay", ot_pay)))
    if not omit_rd_lines:
        rows.append(line(random.choice(LABELS["rest_days_worked"]), val("rest_days_worked", rd)))
        rows.append(line(random.choice(LABELS["rest_day_pay"]), val("rest_day_pay", rd_pay)))
    for d, v in zip(ded_items, ded_vals):
        rows.append(line(f"  - {d}", money(v)))
    rows.append(line(random.choice(LABELS["deductions"]), val("deductions", deductions)))
    rows.append(line(random.choice(LABELS["net"]), val("net", net)))
    if random.random() < 0.3:
        rows.append("Date of payment: " + random.choice(["07/", "10/", "15/"]) + f"{m:02d}/{y}")
    if random.random() < 0.25:
        rows.append("Employer CPF / Levy not deducted from employee")

    rate = random.choice([0, 0, 0.03, 0.06, 0.1])
    text = "\n".join(ocr_noise(r, rate) if not any(c.isdigit() for c in r[-3:]) else
                     ocr_noise(r.rsplit(" ", 1)[0], rate) + " " + r.rsplit(" ", 1)[-1] if " " in r else r
                     for r in rows)

    label = dict(truth)
    if omit_rd_lines:
        # Not on the slip: unknown, not zero. Never guess.
        missing = sorted(set(missing) | {"rest_days_worked", "rest_day_pay"})
    for k in missing:
        label[k] = None
    label["missing"] = sorted(set(missing))
    return "TASK: payslip\n" + text, json.dumps(label, ensure_ascii=False)


# ---------------------------------------------------------------- voice notes (English seeds)
def hhmm(h, mi):
    return f"{h:02d}:{mi:02d}"


def say_time(h, mi):
    styles = [
        lambda: f"{h % 12 or 12}{'' if mi == 0 else ':' + format(mi, '02d')} {'am' if h < 12 else 'pm'}",
        lambda: f"{h:02d}{mi:02d}",
        lambda: f"{h % 12 or 12} o'clock" if mi == 0 else f"half past {h % 12 or 12}" if mi == 30 else f"{h % 12 or 12}.{mi:02d}",
        lambda: f"{h % 12 or 12} {'in the morning' if h < 12 else 'at night' if h >= 19 else 'in the evening'}" if mi == 0 else f"{h % 12 or 12}:{mi:02d}",
    ]
    return random.choice(styles)()


NOTE_TEMPLATES = [
    ("Today I started at {s} and finished at {e}. Lunch only {b} minutes.", "none"),
    ("Supervisor told me to stay until {e}. I started {s}. Break {b} minutes.", "stayed_late"),
    ("boss say must stay until {e}, start {s}, no OT paid", "unpaid_ot"),
    ("Sunday also must work. Start {s} finish {e}. Rest day but manager ask.", "rest_day_work"),
    ("Start {s}. No break today, finish {e}.", "no_break"),
    ("I work from {s} to {e}, tea break and lunch together {b} min.", "none"),
    ("Manager say today cannot go home, finish only {e}. Start {s}.", "stayed_late"),
    ("Today rest day, but company call me to work {s} until {e}.", "rest_day_work"),
    ("{s} start work. {e} finish. My hand injured at work today.", "injury"),
    ("Start at {s}, end {e}. They say overtime money not giving this month.", "unpaid_ot"),
    ("Morning {s} I reach site. Go home {e}. Lunch {b} minutes.", "none"),
    ("Forgot to check out yesterday. Real finish time was {e}. Started {s}.", "none"),
]


def make_note():
    sh = random.choice([6, 7, 7, 8, 8, 8, 9])
    sm = random.choice([0, 0, 0, 15, 30])
    eh = random.choice([17, 18, 19, 19, 20, 20, 21, 21, 22, 23])
    em = random.choice([0, 0, 15, 30, 40, 45])
    b = random.choice([30, 45, 60, 60, 60, 90])
    tpl, issue = random.choice(NOTE_TEMPLATES)
    text = tpl.format(s=say_time(sh, sm), e=say_time(eh, em), b=b)
    has_break = "{b}" in tpl
    english = text[0].upper() + text[1:]
    label = {"english": english, "start": hhmm(sh, sm), "end": hhmm(eh, em),
             "break_min": b if has_break else (0 if issue == "no_break" else None), "issue": issue}
    return text, label


# ---------------------------------------------------------------- case summaries
FIRST = ["Rahim", "Karim", "Sujon", "Arif", "Murugan", "Selvam", "Kyaw", "Aung", "Wei", "Jun", "Rafiq", "Hasan"]
LAST = ["Uddin", "Hossain", "Mia", "Rahman", "Kumar", "Raj", "Min", "Htet", "Zhang", "Li", "Ahmed", "Islam"]
TRADES = ["rebar worker", "formwork carpenter", "scaffolder", "welder", "general worker", "plumber"]
# The item types rules.check_pay() produces (app.summary_input() passes them through as "type").
ITEM_TEXT = {"ot_underpaid": "unpaid overtime", "rest_day_unpaid": "unpaid rest-day work",
             "basic_underpaid": "basic salary paid short"}


def make_case():
    name = f"{random.choice(FIRST)} {random.choice(LAST)}"
    basic = float(random.choice([600, 700, 800, 900, 1000, 1100, 1200, 1400]))
    months = random.randint(1, 6)
    start_m = random.randint(1, 12 - months + 1)
    items = []
    for t in random.sample(list(ITEM_TEXT), random.randint(1, 3)):
        items.append({"type": t, "amount": round(random.uniform(40, 1400), 2)})
    owed = round(sum(i["amount"] for i in items), 2)
    shifts = random.randint(20 * months, 26 * months)
    confirmed = random.randint(0, shifts)
    no_reply = random.randint(0, shifts - confirmed)
    disputed = random.randint(0, min(3, shifts - confirmed - no_reply))
    flags = random.sample(["ot_cap_exceeded", "day_over_12h"], random.randint(0, 2))
    case = {"worker": {"name": name, "trade": random.choice(TRADES), "basic_salary": basic,
                       "employer": "[EMPLOYER]", "site": random.choice(["Tuas Block C", "Jurong West", "Punggol Site 4", "Changi T5"])},
            "period": {"from": f"2026-{start_m:02d}", "to": f"2026-{start_m + months - 1:02d}"},
            "shifts": {"total": shifts, "confirmed": confirmed, "no_reply": no_reply, "disputed": disputed},
            "checks": {"owed": owed, "items": items, "flags": flags}}

    parts = [ITEM_TEXT[i["type"]] + f" (${i['amount']:,.2f})" for i in items]
    issues = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    flag_txt = {"ot_cap_exceeded": "overtime above the 72-hour monthly limit",
                "day_over_12h": "days longer than 12 hours"}
    flag_sentence = ("Saksi also flagged " + " and ".join(flag_txt[f] for f in flags) + ". ") if flags else ""
    p = case["period"]
    templates = [
        "{n}, a {t} at {site} on a basic salary of ${b:,.2f}, recorded {s} shifts from {pf} to {pt}. "
        "{c} were confirmed by the manager, {nr} got no manager reply and {d} are disputed. "
        "The pay check found {iss}, a total of ${o:,.2f} that may be owed. {fl}"
        "Please check the payslips and shift records before filing.",
        "Case for {n} ({t}, basic ${b:,.2f}). Between {pf} and {pt} he logged {s} shifts: "
        "{c} confirmed, {nr} without manager reply, {d} disputed. The rules engine found {iss}, "
        "totalling ${o:,.2f}. {fl}These figures come from Saksi's records and need a caseworker's review.",
        "{n} works as a {t} at {site}. His record covers {pf} to {pt}, with {s} shifts, of which {c} "
        "are manager-confirmed, {nr} had no reply and {d} are disputed. Amount that may be owed: "
        "${o:,.2f}, made up of {iss}. {fl}Review the evidence before any claim is filed.",
    ]
    summary = random.choice(templates).format(
        n=name, t=case["worker"]["trade"], site=case["worker"]["site"], b=basic, s=shifts,
        pf=p["from"], pt=p["to"], c=confirmed, nr=no_reply, d=disputed, iss=issues, o=owed, fl=flag_sentence)
    return "TASK: summary\n" + json.dumps(case, ensure_ascii=False), summary.replace("  ", " ").strip()


# ---------------------------------------------------------------- write files
def split(rows):
    random.shuffle(rows)
    k = int(len(rows) * HOLDOUT_SHARE)
    return rows[k:], rows[:k]


def main():
    os.makedirs(OUT, exist_ok=True)
    pay = [make_payslip() + ("payslip",) for _ in range(N_PAYSLIP)]
    summ = [make_case() + ("summary",) for _ in range(N_SUMMARY)]
    seeds = [make_note() for _ in range(N_NOTE)]
    notes = [("TASK: note\nlang: en\n" + t, json.dumps(l, ensure_ascii=False), "note") for t, l in seeds]

    train, hold = [], []
    for group in (pay, summ, notes):
        tr, ho = split(group)
        train += tr
        hold += ho
    random.shuffle(train)

    with open(os.path.join(OUT, "train.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["prompt", "completion"])
        for p, c, _ in train:
            w.writerow([p, c])
    with open(os.path.join(OUT, "holdout.jsonl"), "w", encoding="utf-8") as f:
        for p, c, task in hold:
            f.write(json.dumps({"task": task, "prompt": p, "completion": c}, ensure_ascii=False) + "\n")
    # English seeds for translate_notes.py (training split only, so the hold-out stays unseen)
    train_note_ids = {p for p, _, t in train if t == "note"}
    with open(os.path.join(OUT, "note_seeds.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["english_note", "label_json"])
        for t, l in seeds:
            if "TASK: note\nlang: en\n" + t in train_note_ids:
                w.writerow([t, json.dumps(l, ensure_ascii=False)])

    hold_note_ids = {p for p, _, t in hold if t == "note"}
    with open(os.path.join(OUT, "holdout_note_seeds.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["english_note", "label_json"])
        for t, l in seeds:
            if "TASK: note\nlang: en\n" + t in hold_note_ids:
                w.writerow([t, json.dumps(l, ensure_ascii=False)])

    by = {}
    for _, _, t in train:
        by[t] = by.get(t, 0) + 1
    print("train rows:", len(train), by, "| hold-out rows:", len(hold))
    print("next: python translate_notes.py  (adds Bengali/Tamil/Burmese/Chinese note rows)")


if __name__ == "__main__":
    main()
