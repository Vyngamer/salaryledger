"""One-tap sealed evidence pack: one printable document (Print -> Save as PDF) the worker can hand to MOM, TADM,
TWC2 or MWC, with a verify code anyone can check at /verify/<code>.

    POST /api/workers/<worker_id>/evidence-pack   {months?: ["2026-11", ...]}   the worker
         -> 201 {pack_id, code, fingerprint, url}; 400 nothing_to_pack
    GET  /api/evidence-packs/<pack_id>/page?lang=bn&print=1&token=...         the worker (a browser tab cannot
         send the header, so the token may come in the query, like the claim summary)

A pack is a case (app.make_case, sealed by proof.seal_case) kept by the worker: ngo "SELF", status "pack". It is
never listed for an NGO (app.list_cases) and the verify page calls it "Evidence pack kept by the worker". Every
section printed comes from the sealed copy, so /verify proves the paper is unchanged. No PDF library: the
browser prints it with the app's own Noto fonts, so Bengali, Tamil, Burmese and Chinese print correctly.
Headings print in the worker's language with English underneath (officers at MOM and TADM read English).
The Bengali, Tamil, Burmese and Chinese text was written by AI and still needs a native speaker's check.
"""
from flask import Blueprint, g, jsonify, render_template, request

import case_builder
import db
import proof
import rights
import timesheet
from common import body, fail, get_db

pack_bp = Blueprint("pack", __name__)
PACK_NGO = "SELF"
LANGS = [("en", "English"), ("bn", "বাংলা"), ("ta", "தமிழ்"), ("my", "မြန်မာ"), ("zh", "中文")]
HOOKS = {}  # set by app.py: make_case, shareable, deadline, get_worker, month_span

T = {
    "en": {
        "title": "Evidence pack", "sealed": "Sealed record from Saksi", "check_at": "Check this pack is unchanged at {url}",
        "code": "Verify code", "fingerprint": "Fingerprint", "anchor": "Daily fingerprint",
        "worker": "Worker", "employer": "Employer", "employee_no": "Employee no.", "site": "Site", "trade": "Trade",
        "basic": "Basic salary", "period": "Period", "made_on": "Made on",
        "owed_total": "Amount owed (estimate)", "by_type": "By type", "ot": "Unpaid overtime", "rest": "Unpaid rest days",
        "ph": "Unpaid public holidays", "basic_short": "Basic salary short", "by_month": "Month by month",
        "col_month": "Month", "col_payslip": "Payslip", "col_record": "Saksi record", "col_owed": "Owed",
        "grace_title": "Short overtime not counted",
        "grace_line": "{minutes} min of overtime ({amount}) in {month} was not counted under the company's {grace}-minute grace. The law says all overtime must be paid: a caseworker may claim it.",
        "deadline_title": "Deadline to file at TADM", "deadline_line": "Last day to file for {month} pay: {date}.",
        "deadline_none": "No money owed found, so no deadline.", "claims_title": "Pay claims sent to the company",
        "claims_none": "No pay claim sent from Saksi.", "contacts_title": "Free help",
        "shifts_title": "Every shift", "col_date": "Date", "col_sched": "Work hours", "col_in": "In", "col_out": "Out",
        "col_break": "Break", "col_hours": "Hours", "col_ot": "OT", "col_place": "Location", "col_set_by": "Finish time set by",
        "col_status": "Site Supervisor", "col_coworkers": "Co-workers", "col_seal": "Seal",
        "salary_title": "Salary paid late or not paid (worker's statement)", "salary_none": "Nothing logged.",
        "how_title": "How to check this pack",
        "how_steps": ["Open the verify page with the link or QR code on the first page, or go to /verify and type the code.",
                      "Green ticks mean the pack and every shift in it are exactly as sealed.",
                      "A red line shows what was changed after sealing."],
        "estimate": "Estimate from the worker's own sealed record. Not legal advice: MOM or TADM decides the claim.",
        "print": "Print or save as PDF", "ai_note": "",
    },
    "bn": {
        "title": "প্রমাণের ফাইল", "sealed": "Saksi থেকে সিল করা রেকর্ড", "check_at": "এই ফাইল বদলানো হয়নি কিনা দেখুন: {url}",
        "code": "যাচাই কোড", "fingerprint": "ফিঙ্গারপ্রিন্ট", "anchor": "দৈনিক ফিঙ্গারপ্রিন্ট",
        "worker": "কর্মী", "employer": "মালিক", "employee_no": "কর্মী নম্বর", "site": "সাইট", "trade": "কাজ",
        "basic": "মূল বেতন", "period": "সময়কাল", "made_on": "তৈরির তারিখ",
        "owed_total": "পাওনা টাকা (আনুমানিক)", "by_type": "ধরন অনুযায়ী", "ot": "না দেওয়া ওভারটাইম", "rest": "না দেওয়া ছুটির দিন",
        "ph": "না দেওয়া সরকারি ছুটি", "basic_short": "মূল বেতন কম", "by_month": "মাস অনুযায়ী",
        "col_month": "মাস", "col_payslip": "পে-স্লিপ", "col_record": "Saksi রেকর্ড", "col_owed": "পাওনা",
        "grace_title": "অল্প ওভারটাইম, গোনা হয়নি",
        "grace_line": "{month}-এ {minutes} মিনিট ওভারটাইম ({amount}) কোম্পানির {grace} মিনিটের ছাড়ের কারণে গোনা হয়নি। আইন বলে সব ওভারটাইমের টাকা দিতে হবে: কেসওয়ার্কার এটা দাবি করতে পারেন।",
        "deadline_title": "TADM-এ দাবি করার শেষ তারিখ", "deadline_line": "{month}-এর বেতনের দাবির শেষ দিন: {date}।",
        "deadline_none": "কোনো পাওনা পাওয়া যায়নি, তাই শেষ তারিখ নেই।", "claims_title": "কোম্পানিকে পাঠানো বেতনের দাবি",
        "claims_none": "Saksi থেকে কোনো বেতনের দাবি পাঠানো হয়নি।", "contacts_title": "বিনা খরচে সাহায্য",
        "shifts_title": "সব শিফট", "col_date": "তারিখ", "col_sched": "কাজের সময়", "col_in": "শুরু", "col_out": "শেষ",
        "col_break": "বিরতি", "col_hours": "ঘণ্টা", "col_ot": "ওভারটাইম", "col_place": "জায়গা", "col_set_by": "শেষের সময় কে দিয়েছে",
        "col_status": "সাইট সুপারভাইজার", "col_coworkers": "সহকর্মী", "col_seal": "সিল",
        "salary_title": "দেরিতে দেওয়া বা না দেওয়া বেতন (কর্মীর বক্তব্য)", "salary_none": "কিছু লেখা হয়নি।",
        "how_title": "এই ফাইল কীভাবে যাচাই করবেন",
        "how_steps": ["প্রথম পাতার লিংক বা QR কোড দিয়ে যাচাই পাতা খুলুন, অথবা /verify-এ গিয়ে কোড লিখুন।",
                      "সবুজ টিক মানে ফাইল ও এর প্রতিটি শিফট ঠিক সিল করার মতোই আছে।",
                      "লাল লাইন দেখায় সিল করার পরে কী বদলানো হয়েছে।"],
        "estimate": "কর্মীর নিজের সিল করা রেকর্ড থেকে আনুমানিক হিসাব। আইনি পরামর্শ নয়: দাবির সিদ্ধান্ত MOM বা TADM নেয়।",
        "print": "প্রিন্ট বা PDF হিসেবে সেভ করুন", "ai_note": "এই অনুবাদ AI দিয়ে করা হয়েছে।",
    },
    "ta": {
        "title": "சான்றுக் கோப்பு", "sealed": "Saksi-இலிருந்து முத்திரையிட்ட பதிவு", "check_at": "இந்தக் கோப்பு மாற்றப்படவில்லை என்று சரிபாருங்கள்: {url}",
        "code": "சரிபார்ப்புக் குறியீடு", "fingerprint": "கைரேகை", "anchor": "தினசரி கைரேகை",
        "worker": "தொழிலாளர்", "employer": "முதலாளி", "employee_no": "ஊழியர் எண்", "site": "தளம்", "trade": "வேலை",
        "basic": "அடிப்படைச் சம்பளம்", "period": "காலம்", "made_on": "உருவாக்கிய நாள்",
        "owed_total": "நிலுவைத் தொகை (மதிப்பீடு)", "by_type": "வகைவாரியாக", "ot": "தராத கூடுதல் நேரம்", "rest": "தராத ஓய்வு நாட்கள்",
        "ph": "தராத பொது விடுமுறைகள்", "basic_short": "அடிப்படைச் சம்பளம் குறைவு", "by_month": "மாதவாரியாக",
        "col_month": "மாதம்", "col_payslip": "சம்பளச் சீட்டு", "col_record": "Saksi பதிவு", "col_owed": "நிலுவை",
        "grace_title": "கணக்கில் எடுக்காத குறைந்த கூடுதல் நேரம்",
        "grace_line": "{month}-இல் {minutes} நிமிடக் கூடுதல் நேரம் ({amount}) நிறுவனத்தின் {grace} நிமிடச் சலுகையால் கணக்கில் எடுக்கப்படவில்லை. எல்லாக் கூடுதல் நேரத்துக்கும் சம்பளம் தர வேண்டும் என்று சட்டம் சொல்கிறது: வழக்குப் பணியாளர் இதைக் கோரலாம்.",
        "deadline_title": "TADM-இல் கோரிக்கை செய்யக் கடைசி நாள்", "deadline_line": "{month} சம்பளக் கோரிக்கைக்குக் கடைசி நாள்: {date}.",
        "deadline_none": "நிலுவை இல்லை, அதனால் கடைசி நாள் இல்லை.", "claims_title": "நிறுவனத்துக்கு அனுப்பிய சம்பளக் கோரிக்கைகள்",
        "claims_none": "Saksi-இலிருந்து சம்பளக் கோரிக்கை எதுவும் அனுப்பப்படவில்லை.", "contacts_title": "இலவச உதவி",
        "shifts_title": "எல்லா ஷிஃப்ட்களும்", "col_date": "தேதி", "col_sched": "வேலை நேரம்", "col_in": "வருகை", "col_out": "வெளியேறல்",
        "col_break": "இடைவேளை", "col_hours": "மணி", "col_ot": "கூடுதல்", "col_place": "இடம்", "col_set_by": "முடிவு நேரத்தை யார் இட்டார்",
        "col_status": "தள மேற்பார்வையாளர்", "col_coworkers": "சக தொழிலாளர்கள்", "col_seal": "முத்திரை",
        "salary_title": "தாமதமாக அல்லது தராத சம்பளம் (தொழிலாளரின் கூற்று)", "salary_none": "எதுவும் பதிவு செய்யப்படவில்லை.",
        "how_title": "இந்தக் கோப்பை எப்படிச் சரிபார்ப்பது",
        "how_steps": ["முதல் பக்கத்திலுள்ள இணைப்பு அல்லது QR குறியீட்டால் சரிபார்ப்புப் பக்கத்தைத் திறங்கள், அல்லது /verify-க்குச் சென்று குறியீட்டை இடுங்கள்.",
                      "பச்சை டிக் என்றால் கோப்பும் அதன் ஒவ்வொரு ஷிஃப்டும் முத்திரையிட்டபடியே உள்ளன.",
                      "சிவப்பு வரி முத்திரையிட்ட பிறகு எது மாற்றப்பட்டது என்று காட்டும்."],
        "estimate": "தொழிலாளரின் சொந்த முத்திரையிட்ட பதிவிலிருந்து மதிப்பீடு. சட்ட ஆலோசனை அல்ல: கோரிக்கையை MOM அல்லது TADM முடிவு செய்யும்.",
        "print": "அச்சிடு அல்லது PDF ஆகச் சேமி", "ai_note": "இந்த மொழிபெயர்ப்பு AI மூலம் செய்யப்பட்டது.",
    },
    "my": {
        "title": "သက်သေ ဖိုင်", "sealed": "Saksi မှ တံဆိပ်ခတ်ထားသော မှတ်တမ်း", "check_at": "ဤဖိုင် မပြောင်းလဲကြောင်း စစ်ပါ: {url}",
        "code": "စစ်ဆေးကုဒ်", "fingerprint": "လက်ဗွေ", "anchor": "နေ့စဉ် လက်ဗွေ",
        "worker": "အလုပ်သမား", "employer": "အလုပ်ရှင်", "employee_no": "ဝန်ထမ်းနံပါတ်", "site": "လုပ်ငန်းခွင်", "trade": "အလုပ်အမျိုးအစား",
        "basic": "အခြေခံလစာ", "period": "ကာလ", "made_on": "ပြုလုပ်သည့်ရက်",
        "owed_total": "ရရန်ငွေ (ခန့်မှန်း)", "by_type": "အမျိုးအစားအလိုက်", "ot": "မပေးရသေးသော အချိန်ပို", "rest": "မပေးရသေးသော အနားယူရက်",
        "ph": "မပေးရသေးသော အများပြည်သူ ရုံးပိတ်ရက်", "basic_short": "အခြေခံလစာ လျော့", "by_month": "လအလိုက်",
        "col_month": "လ", "col_payslip": "လစာစလစ်", "col_record": "Saksi မှတ်တမ်း", "col_owed": "ရရန်",
        "grace_title": "မရေတွက်သော အချိန်ပို အနည်းငယ်",
        "grace_line": "{month} တွင် အချိန်ပို {minutes} မိနစ် ({amount}) ကို ကုမ္ပဏီ၏ {grace} မိနစ် ကင်းလွတ်ချိန်ကြောင့် မရေတွက်ပါ။ ဥပဒေအရ အချိန်ပိုအားလုံးကို ပေးရမည် - အမှုတွဲ ဝန်ထမ်းက တောင်းဆိုနိုင်သည်။",
        "deadline_title": "TADM တွင် တောင်းဆိုရန် နောက်ဆုံးရက်", "deadline_line": "{month} လစာ တောင်းဆိုရန် နောက်ဆုံးနေ့: {date}။",
        "deadline_none": "ရရန်ငွေ မတွေ့ပါ၊ ထို့ကြောင့် နောက်ဆုံးရက် မရှိပါ။", "claims_title": "ကုမ္ပဏီသို့ ပို့ခဲ့သော လစာတောင်းဆိုမှုများ",
        "claims_none": "Saksi မှ လစာတောင်းဆိုမှု မပို့ရသေးပါ။", "contacts_title": "အခမဲ့ အကူအညီ",
        "shifts_title": "အလုပ်ချိန် အားလုံး", "col_date": "ရက်စွဲ", "col_sched": "အလုပ်ချိန်", "col_in": "ဝင်", "col_out": "ဆင်း",
        "col_break": "နားချိန်", "col_hours": "နာရီ", "col_ot": "အချိန်ပို", "col_place": "နေရာ", "col_set_by": "ပြီးချိန်ကို ထည့်သူ",
        "col_status": "ကြီးကြပ်ရေးမှူး", "col_coworkers": "လုပ်ဖော်ကိုင်ဖက်", "col_seal": "တံဆိပ်",
        "salary_title": "နောက်ကျ၍ ပေးသော သို့မဟုတ် မပေးသော လစာ (အလုပ်သမား၏ ထွက်ဆိုချက်)", "salary_none": "ဘာမှ မမှတ်ထားပါ။",
        "how_title": "ဤဖိုင်ကို စစ်ဆေးနည်း",
        "how_steps": ["ပထမစာမျက်နှာရှိ လင့်ခ် သို့မဟုတ် QR ကုဒ်ဖြင့် စစ်ဆေးစာမျက်နှာကို ဖွင့်ပါ၊ သို့မဟုတ် /verify သို့ သွား၍ ကုဒ်ကို ရိုက်ပါ။",
                      "အစိမ်းရောင် အမှန်ခြစ်များသည် ဖိုင်နှင့် အလုပ်ချိန်တိုင်း တံဆိပ်ခတ်ချိန်အတိုင်း ရှိနေကြောင်း ပြသည်။",
                      "အနီရောင် စာကြောင်းသည် တံဆိပ်ခတ်ပြီးနောက် ပြောင်းလဲခဲ့သည်ကို ပြသည်။"],
        "estimate": "အလုပ်သမား၏ ကိုယ်ပိုင် တံဆိပ်ခတ်မှတ်တမ်းမှ ခန့်မှန်းချက်။ ဥပဒေအကြံပေးချက် မဟုတ်ပါ - MOM သို့မဟုတ် TADM က ဆုံးဖြတ်သည်။",
        "print": "ပုံနှိပ်ရန် သို့မဟုတ် PDF အဖြစ် သိမ်းရန်", "ai_note": "ဤဘာသာပြန်ကို AI ဖြင့် လုပ်ထားသည်။",
    },
    "zh": {
        "title": "证据文件", "sealed": "来自 Saksi 的密封记录", "check_at": "到这里检查这份文件没有被改动：{url}",
        "code": "验证码", "fingerprint": "指纹", "anchor": "每日指纹",
        "worker": "工人", "employer": "雇主", "employee_no": "员工编号", "site": "工地", "trade": "工种",
        "basic": "基本工资", "period": "期间", "made_on": "制作日期",
        "owed_total": "欠款（估算）", "by_type": "按类型", "ot": "未付加班费", "rest": "未付休息日工资",
        "ph": "未付公共假期工资", "basic_short": "基本工资不足", "by_month": "按月",
        "col_month": "月份", "col_payslip": "工资单", "col_record": "Saksi 记录", "col_owed": "欠款",
        "grace_title": "未计算的短时间加班",
        "grace_line": "{month} 有 {minutes} 分钟加班（{amount}）因公司的 {grace} 分钟宽限没有计算。法律规定所有加班都必须付钱：个案工作者可以索赔。",
        "deadline_title": "向 TADM 提出索赔的截止日期", "deadline_line": "{month} 工资索赔的最后一天：{date}。",
        "deadline_none": "没有发现欠款，所以没有截止日期。", "claims_title": "发给公司的工资索赔",
        "claims_none": "没有从 Saksi 发出工资索赔。", "contacts_title": "免费帮助",
        "shifts_title": "全部班次", "col_date": "日期", "col_sched": "工作时间", "col_in": "上班", "col_out": "下班",
        "col_break": "休息", "col_hours": "小时", "col_ot": "加班", "col_place": "地点", "col_set_by": "下班时间由谁填写",
        "col_status": "工地主管", "col_coworkers": "同事", "col_seal": "密封",
        "salary_title": "迟发或未发的工资（工人的陈述）", "salary_none": "没有记录。",
        "how_title": "如何检查这份文件",
        "how_steps": ["用第一页的链接或二维码打开验证页面，或者到 /verify 输入验证码。",
                      "绿色勾表示文件和其中每个班次都和密封时完全一样。",
                      "红色的行显示密封后哪里被改动了。"],
        "estimate": "根据工人自己的密封记录估算。不是法律意见：由人力部或 TADM 决定索赔。",
        "print": "打印或另存为 PDF", "ai_note": "这份翻译由 AI 完成。",
    },
}


def lang_of(raw):
    return raw if raw in T else "en"


def _money(x):
    return f"${(x or 0):,.2f}"


@pack_bp.post("/api/workers/<int:worker_id>/evidence-pack")
def make_pack(worker_id):
    """Seal everything the worker has into one pack. months: default everything (every shift and every checked
    payslip); with months, only those months."""
    conn = get_db()
    worker = HOOKS["get_worker"](conn, worker_id)
    months = body().get("months")
    if months is not None and (not isinstance(months, list) or not all(isinstance(m, str) and timesheet.valid_month(m) for m in months)):
        fail(400, "months must be a list of YYYY-MM")
    checked = [r[0] for r in conn.execute("SELECT DISTINCT month FROM payslips WHERE worker_id=? AND check_json IS NOT NULL "
                                          "ORDER BY month", (worker_id,))]
    months = sorted(set(months)) if months else None
    shifts = [s for s in db.worker_shifts(conn, worker_id) if s.get("end") and (not months or s["start"][:7] in months)]
    checked = [m for m in checked if not months or m in months]
    if not shifts and not checked:
        fail(400, "Nothing to put in a pack yet: check in for your shifts and check a payslip first.", "nothing_to_pack")
    shift_months = sorted({s["start"][:7] for s in shifts})
    rows = []
    for m in shift_months:
        rows += [dict(r, month=m) for r in timesheet.build(conn, worker, m)["rows"] if r["hours"] is not None]
    extra = {
        "kind": "evidence_pack",
        "pack_worker": {k: worker.get(k) for k in ("name", "employer", "employee_no", "site", "trade", "basic_salary", "language")},
        "pack_period": HOOKS["month_span"](sorted(set(checked) | set(shift_months))),
        "pack_checks": [dict(timesheet.pay_check(conn, worker_id, m) or {}, month=m) for m in checked],
        "pack_shifts": rows,
        "pack_deadline": HOOKS["deadline"](conn, worker),
        "pack_claims": pack_claims(conn, worker_id),
        "pack_contacts": contacts_list(),
    }
    pid = HOOKS["make_case"](conn, worker, PACK_NGO, months, list(HOOKS["shareable"]), use_ai=False,
                             extra=extra, status="pack")
    seal = proof.seal_of(conn, pid)
    return jsonify(pack_id=pid, code=seal["code"], fingerprint=proof.group(seal["case_sha256"]),
                   url=f"/api/evidence-packs/{pid}/page"), 201


def pack_claims(conn, worker_id):
    """Pay claims the worker sent from Saksi and what happened to them (claims.py adds the stages)."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(raises)")}
    sql = "SELECT * FROM raises WHERE worker_id=? ORDER BY id"
    out = []
    for r in conn.execute(sql, (worker_id,)).fetchall():
        r = dict(r)
        out.append({"month": r.get("month"), "owed": r.get("owed"), "to": r.get("to_whom"), "sent_at": r.get("sent_at"),
                    "stage": r.get("stage") if "stage" in cols else None, "status": r.get("status"),
                    "decided_at": r.get("decided_at"), "decision_note": r.get("decision_note"), "pay_by": r.get("pay_by")})
    return out


def contacts_list():
    try:
        import contacts
        return contacts.CONTACTS
    except ImportError:
        return rights.CONTACTS


@pack_bp.get("/api/evidence-packs/<int:pack_id>/page")
def pack_page(pack_id):
    conn = get_db()
    row = conn.execute("SELECT * FROM cases WHERE id=? AND ngo=?", (pack_id, PACK_NGO)).fetchone()
    if row is None:
        fail(404, "evidence pack not found")
    c = db.case_out(row)
    case = c["case"] or {}
    seal = proof.seal_of(conn, pack_id)
    proof.log_access(conn, pack_id, g.get("who"), "downloaded the evidence pack")
    lang = lang_of(request.args.get("lang", (case.get("pack_worker") or {}).get("language") or "en"))
    verify_url = request.host_url.rstrip("/") + "/verify/" + seal["code"]
    grace = [dict(f, month=m["month"]) for m in case.get("months", []) for f in m.get("flags", [])
             if isinstance(f, dict) and f.get("kind") == "ot_within_grace"]
    return render_template(
        "evidence_pack.html", t=T[lang], en=T["en"], lang=lang, langs=LANGS, case=case, c=c, seal=seal,
        fingerprint=proof.group(seal["case_sha256"]), verify_url=verify_url, grace=grace, money=_money,
        status_text=timesheet.STATUS_TEXT, disclaimer=case_builder.DISCLAIMER, estimate_en=case_builder.ESTIMATE_NOTE,
        print_now=request.args.get("print") == "1", token=request.args.get("token") or "",
        rights_t=rights.T[lang])
