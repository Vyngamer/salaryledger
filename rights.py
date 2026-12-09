"""Know your rights + help numbers, in the five app languages: GET /rights?lang=bn

Every rule and number below was read on the source page on 9 Dec 2026:
  mom.gov.sg/employment-practices/salary/paying-salary            (7 days, 14 days for OT, non-payment is an offence)
  mom.gov.sg/employment-practices/hours-of-work-overtime-and-rest-days (1.5x, 72 h a month, 12 h a day, rest day pay)
  mom.gov.sg/employment-practices/public-holidays-entitlement-and-pay  (11 public holidays, extra day's salary)
  mom.gov.sg/employment-practices/managing-employment-disputes, tal.sg/tadm (claim within 1 year; 6 months after leaving)
  mwc.org.sg/how-we-help/24-hour-helpline (6536 2692)   twc2.org.sg/find-us-2 (WhatsApp +65 6247 7001, office hours)
  tal.sg/tadm/contact-us (service centres, hours)       mom.gov.sg/contact-us (6438 5122)
999 (police) and 995 (ambulance, fire) are Singapore's emergency numbers.
The four translations were written by AI and still need a native speaker's check.
"""
from flask import Blueprint, render_template, request

rights_bp = Blueprint("rights", __name__)

CONTACTS = [
    {"name": "Migrant Workers' Centre (MWC)", "tel": "+6565362692", "show": "6536 2692", "key": "c_mwc"},
    {"name": "TWC2 (Transient Workers Count Too)", "wa": "6562477001", "show": "+65 6247 7001 (WhatsApp)", "key": "c_twc2"},
    {"name": "TADM (salary claims)", "web": "https://www.tal.sg/tadm", "show": "tal.sg/tadm", "key": "c_tadm"},
    {"name": "Ministry of Manpower (MOM)", "tel": "+6564385122", "show": "6438 5122", "key": "c_mom"},
    {"name": "Police", "tel": "999", "show": "999", "key": "c_police"},
    {"name": "Ambulance / Fire (SCDF)", "tel": "995", "show": "995", "key": "c_995"},
]

T = {
    "en": {
        "title": "Your rights and help numbers",
        "intro": "Short rules from the Ministry of Manpower (MOM). Saksi is not a lawyer: ask MWC or TWC2 if you are unsure.",
        "rules": [
            "Your salary must be paid at least once a month, within 7 days after the salary period ends. Overtime pay: within 14 days. Not paying salary is an offence.",
            "Overtime is paid at least 1.5 times your hourly basic rate. At most 72 overtime hours a month, and at most 12 hours of work a day.",
            "You get 1 rest day every week. If your employer asks you to work on it for more than half a day, you get 2 days' salary.",
            "There are 11 paid public holidays a year. If you work on one, you get an extra day's salary or a day off in lieu.",
            "Salary not paid? Ask your employer first. Then file a claim at TADM, early: there are time and amount limits.",
            "Do not sign papers you do not understand. Call MWC or TWC2 first, especially if you are told your work permit will be cancelled.",
            "Salary claims at TADM: while you still work there, within 1 year after the salary was due. After you leave, within 6 months of your last day, and only for salary from the last 12 months.",
        ],
        "help": "Help numbers",
        "c_mwc": "24 hours, free help for migrant workers", "c_twc2": "Mon to Fri, 9.30am to 6pm",
        "c_tadm": "Salary claims. Mon to Fri, 8.30am to 5.30pm, by appointment", "c_mom": "Mon to Fri, 8.30am to 5.30pm",
        "c_police": "Emergency", "c_995": "Emergency",
        "exit": "Quick exit", "back": "Back to Saksi", "src": "Sources: mom.gov.sg, mwc.org.sg, twc2.org.sg, tal.sg (checked 9 Dec 2026).",
        "ai_note": "",
    },
    "bn": {
        "title": "আপনার অধিকার ও সাহায্যের নম্বর",
        "intro": "জনশক্তি মন্ত্রণালয় (MOM)-এর ছোট নিয়ম। Saksi আইনজীবী নয়: নিশ্চিত না হলে MWC বা TWC2-কে জিজ্ঞাসা করুন।",
        "rules": [
            "বেতন মাসে অন্তত একবার, বেতনের সময়কাল শেষ হওয়ার ৭ দিনের মধ্যে দিতে হবে। ওভারটাইমের টাকা: ১৪ দিনের মধ্যে। বেতন না দেওয়া অপরাধ।",
            "ওভারটাইম আপনার ঘণ্টাপ্রতি মূল বেতনের অন্তত ১.৫ গুণ। মাসে সর্বোচ্চ ৭২ ঘণ্টা ওভারটাইম, দিনে সর্বোচ্চ ১২ ঘণ্টা কাজ।",
            "প্রতি সপ্তাহে ১ দিন ছুটি (রেস্ট ডে)। মালিক বললে সেদিন অর্ধেক দিনের বেশি কাজ করলে ২ দিনের বেতন পাবেন।",
            "বছরে ১১টি বেতনসহ সরকারি ছুটি। সেদিন কাজ করলে এক দিনের বাড়তি বেতন বা বদলে একটি ছুটি পাবেন।",
            "বেতন পাননি? আগে মালিককে জিজ্ঞাসা করুন। তারপর তাড়াতাড়ি TADM-এ দাবি করুন: সময় ও টাকার সীমা আছে।",
            "যে কাগজ বোঝেন না তাতে সই করবেন না। আগে MWC বা TWC2-কে ফোন করুন, বিশেষ করে ওয়ার্ক পারমিট বাতিলের কথা বললে।",
            "TADM-এ বেতনের দাবি: সেখানে কাজ করার সময়, বেতন পাওনা হওয়ার 1 বছরের মধ্যে। চাকরি ছাড়ার পরে, শেষ কাজের দিনের 6 মাসের মধ্যে, আর শুধু গত 12 মাসের বেতনের জন্য।",
        ],
        "help": "সাহায্যের নম্বর",
        "c_mwc": "২৪ ঘণ্টা, অভিবাসী শ্রমিকদের জন্য বিনামূল্যে সাহায্য", "c_twc2": "সোম থেকে শুক্র, সকাল ৯.৩০ থেকে সন্ধ্যা ৬টা",
        "c_tadm": "বেতনের দাবি। সোম থেকে শুক্র, সকাল ৮.৩০ থেকে বিকেল ৫.৩০, অ্যাপয়েন্টমেন্ট নিয়ে", "c_mom": "সোম থেকে শুক্র, সকাল ৮.৩০ থেকে বিকেল ৫.৩০",
        "c_police": "জরুরি", "c_995": "জরুরি",
        "exit": "দ্রুত বের হন", "back": "Saksi-তে ফিরে যান", "src": "সূত্র: mom.gov.sg, mwc.org.sg, twc2.org.sg, tal.sg (৯ ডিসেম্বর ২০২৬ দেখা)।",
        "ai_note": "এই অনুবাদ AI করেছে।",
    },
    "ta": {
        "title": "உங்கள் உரிமைகளும் உதவி எண்களும்",
        "intro": "மனிதவள அமைச்சின் (MOM) சுருக்கமான விதிகள். Saksi வழக்கறிஞர் அல்ல: சந்தேகம் இருந்தால் MWC அல்லது TWC2-இடம் கேளுங்கள்.",
        "rules": [
            "சம்பளம் மாதம் ஒருமுறையாவது, சம்பளக் காலம் முடிந்து 7 நாட்களுக்குள் கொடுக்கப்பட வேண்டும். கூடுதல் நேர (OT) சம்பளம்: 14 நாட்களுக்குள். சம்பளம் கொடுக்காதது குற்றம்.",
            "கூடுதல் நேரத்துக்கு உங்கள் மணிநேர அடிப்படைச் சம்பளத்தின் குறைந்தது 1.5 மடங்கு. மாதத்துக்கு அதிகபட்சம் 72 மணிநேர OT, நாளுக்கு அதிகபட்சம் 12 மணிநேர வேலை.",
            "வாரத்துக்கு 1 ஓய்வு நாள். முதலாளி கேட்டு அன்று அரை நாளுக்கு மேல் வேலை செய்தால் 2 நாள் சம்பளம்.",
            "ஆண்டுக்கு 11 சம்பளத்துடன் கூடிய பொது விடுமுறைகள். அன்று வேலை செய்தால் கூடுதல் ஒரு நாள் சம்பளம் அல்லது பதிலாக ஒரு விடுப்பு நாள்.",
            "சம்பளம் வரவில்லையா? முதலில் முதலாளியிடம் கேளுங்கள். பிறகு விரைவில் TADM-இல் கோரிக்கை பதிவு செய்யுங்கள்: நேர, தொகை வரம்புகள் உண்டு.",
            "புரியாத காகிதங்களில் கையெழுத்திட வேண்டாம். முதலில் MWC அல்லது TWC2-ஐ அழையுங்கள், குறிப்பாக உங்கள் வேலை அனுமதி ரத்து செய்யப்படும் என்று சொன்னால்.",
            "TADM-இல் சம்பளக் கோரிக்கை: அங்கே வேலை செய்யும்போது, சம்பளம் வர வேண்டிய நாளிலிருந்து 1 ஆண்டுக்குள். வேலையை விட்ட பிறகு, கடைசி வேலை நாளிலிருந்து 6 மாதத்துக்குள், கடந்த 12 மாதச் சம்பளத்துக்கு மட்டும்.",
        ],
        "help": "உதவி எண்கள்",
        "c_mwc": "24 மணிநேரம், புலம்பெயர் தொழிலாளர்களுக்கு இலவச உதவி", "c_twc2": "திங்கள் முதல் வெள்ளி, காலை 9.30 முதல் மாலை 6 வரை",
        "c_tadm": "சம்பளக் கோரிக்கைகள். திங்கள் முதல் வெள்ளி, காலை 8.30 முதல் மாலை 5.30, முன்பதிவுடன்", "c_mom": "திங்கள் முதல் வெள்ளி, காலை 8.30 முதல் மாலை 5.30",
        "c_police": "அவசரம்", "c_995": "அவசரம்",
        "exit": "உடனே வெளியேறு", "back": "Saksi-க்குத் திரும்பு", "src": "ஆதாரங்கள்: mom.gov.sg, mwc.org.sg, twc2.org.sg, tal.sg (9 டிசம்பர் 2026 அன்று பார்த்தது).",
        "ai_note": "இந்த மொழிபெயர்ப்பை AI செய்தது.",
    },
    "zh": {
        "title": "你的权利和求助电话",
        "intro": "人力部（MOM）的简短规定。Saksi 不是律师：不确定时请问 MWC 或 TWC2。",
        "rules": [
            "工资至少每月发一次，在工资期结束后 7 天内发放。加班费：14 天内。不发工资是违法的。",
            "加班费至少是每小时基本工资的 1.5 倍。每月加班最多 72 小时，每天工作最多 12 小时。",
            "每周有 1 天休息日。雇主要求你在休息日工作超过半天，你应得 2 天工资。",
            "每年有 11 个带薪公共假期。在公共假期工作，可得多一天工资或补休一天。",
            "没拿到工资？先问雇主。然后尽早到 TADM 提出索赔：有时间和金额的限制。",
            "不要签你看不懂的文件。先打电话给 MWC 或 TWC2，特别是有人说要取消你的工作准证时。",
            "在 TADM 提出工资索赔：还在那里工作时，要在工资到期后 1 年内提出。离职后，要在最后工作日起 6 个月内提出，而且只能索赔最近 12 个月的工资。",
        ],
        "help": "求助电话",
        "c_mwc": "24 小时，为外籍劳工提供免费帮助", "c_twc2": "周一至周五，上午 9:30 至下午 6:00",
        "c_tadm": "工资索赔。周一至周五，上午 8:30 至下午 5:30，需预约", "c_mom": "周一至周五，上午 8:30 至下午 5:30",
        "c_police": "紧急", "c_995": "紧急",
        "exit": "快速退出", "back": "返回 Saksi", "src": "来源：mom.gov.sg、mwc.org.sg、twc2.org.sg、tal.sg（2026 年 12 月 9 日查阅）。",
        "ai_note": "本译文由 AI 翻译。",
    },
    "my": {
        "title": "သင့်အခွင့်အရေးများနှင့် အကူအညီဖုန်းနံပါတ်များ",
        "intro": "လူအင်အားဝန်ကြီးဌာန (MOM) ၏ စည်းမျဉ်းအတိုများ။ Saksi သည် ရှေ့နေ မဟုတ်ပါ။ မသေချာလျှင် MWC သို့မဟုတ် TWC2 ကို မေးပါ။",
        "rules": [
            "လစာကို တစ်လလျှင် အနည်းဆုံး တစ်ကြိမ်၊ လစာကာလ ပြီးဆုံးပြီး ၇ ရက်အတွင်း ပေးရမည်။ အချိန်ပိုလုပ်ခ - ၁၄ ရက်အတွင်း။ လစာမပေးခြင်းသည် ပြစ်မှုဖြစ်သည်။",
            "အချိန်ပိုလုပ်ခကို တစ်နာရီ အခြေခံလစာ၏ အနည်းဆုံး ၁.၅ ဆ ပေးရမည်။ တစ်လလျှင် အချိန်ပို အများဆုံး ၇၂ နာရီ၊ တစ်ရက်လျှင် အလုပ် အများဆုံး ၁၂ နာရီ။",
            "တစ်ပတ်လျှင် အနားယူရက် ၁ ရက် ရသည်။ အလုပ်ရှင်က ခိုင်း၍ ထိုနေ့တွင် နေ့တစ်ဝက်ထက်ပို လုပ်လျှင် ၂ ရက်စာ လစာ ရမည်။",
            "တစ်နှစ်လျှင် လစာပါသော အများပြည်သူ ရုံးပိတ်ရက် ၁၁ ရက် ရှိသည်။ ထိုနေ့ အလုပ်လုပ်လျှင် နောက်ထပ် တစ်ရက်စာ လစာ သို့မဟုတ် အစားထိုး ပိတ်ရက် တစ်ရက် ရမည်။",
            "လစာ မရဘူးလား? ပထမ အလုပ်ရှင်ကို မေးပါ။ ပြီးလျှင် TADM တွင် စောစော တောင်းဆိုပါ - အချိန်နှင့် ငွေပမာဏ ကန့်သတ်ချက်များ ရှိသည်။",
            "နားမလည်သော စာရွက်များကို လက်မှတ် မထိုးပါနှင့်။ အထူးသဖြင့် အလုပ်ပါမစ် ပယ်ဖျက်မည်ဟု ပြောလျှင် MWC သို့မဟုတ် TWC2 ကို အရင် ဖုန်းဆက်ပါ။",
            "TADM တွင် လစာတောင်းဆိုခြင်း - ထိုနေရာတွင် အလုပ်လုပ်နေဆဲဖြစ်လျှင် လစာရရမည့်နေ့မှ 1 နှစ်အတွင်း။ အလုပ်ထွက်ပြီးနောက် နောက်ဆုံးအလုပ်လုပ်သည့်နေ့မှ 6 လအတွင်း၊ နောက်ဆုံး 12 လ၏ လစာအတွက်သာ။",
        ],
        "help": "အကူအညီ ဖုန်းနံပါတ်များ",
        "c_mwc": "၂၄ နာရီ၊ ရွှေ့ပြောင်းလုပ်သားများအတွက် အခမဲ့ အကူအညီ", "c_twc2": "တနင်္လာမှ သောကြာ၊ နံနက် ၉:၃၀ မှ ညနေ ၆:၀၀",
        "c_tadm": "လစာ တောင်းဆိုမှုများ။ တနင်္လာမှ သောကြာ၊ နံနက် ၈:၃၀ မှ ညနေ ၅:၃၀၊ ချိန်းဆို၍", "c_mom": "တနင်္လာမှ သောကြာ၊ နံနက် ၈:၃၀ မှ ညနေ ၅:၃၀",
        "c_police": "အရေးပေါ်", "c_995": "အရေးပေါ်",
        "exit": "အမြန်ထွက်မည်", "back": "Saksi သို့ ပြန်သွားမည်", "src": "ရင်းမြစ်များ - mom.gov.sg, mwc.org.sg, twc2.org.sg, tal.sg (၂၀၂၆ ဒီဇင်ဘာ ၉ တွင် စစ်ဆေးခဲ့)။",
        "ai_note": "ဤဘာသာပြန်ကို AI ဖြင့် ပြုလုပ်ထားသည်။",
    },
}


@rights_bp.get("/rights")
def rights():
    lang = request.args.get("lang", "en")
    lang = lang if lang in T else "en"
    return render_template("rights.html", t=T[lang], en=T["en"], lang=lang, contacts=CONTACTS,
                           langs=[("en", "English"), ("bn", "বাংলা"), ("ta", "தமிழ்"), ("my", "မြန်မာ"), ("zh", "中文")])
