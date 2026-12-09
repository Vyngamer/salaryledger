"""Telling the worker the answer to a pay claim (claims.py).

send(conn, worker_id, kind, raise_id) writes one notifications row (in-app: the Today banner, always works),
then sends a Web Push message to each of the worker's push subscriptions, where the phone allows it (Android
Chrome; iPhone Safari 16.4+ only when Saksi is on the Home Screen). No VAPID keys or no pywebpush = in-app only.
A 404 / 410 answer from the push service means that subscription is gone: it is deleted.
The lock-screen text never shows an amount or the employer's name. Text in the worker's language (T below);
the Bengali, Tamil, Burmese and Chinese text was written by AI and still needs a native speaker's check.
"""
import json
import logging

import config
import db

try:  # optional: without it (or without VAPID keys) workers still see the answer in the app
    from pywebpush import WebPushException, webpush
except ImportError:  # pragma: no cover
    webpush = None

    class WebPushException(Exception):  # same shape as pywebpush's, so the code below works without it
        def __init__(self, message="", response=None):
            super().__init__(message)
            self.response = response

log = logging.getLogger("saksi.notify")

T = {
    "en": {"unsuccessful_title": "Pay claim not approved",
           "unsuccessful_body": "Your pay claim was not approved. Tap to see what to do next.",
           "approved_title": "Pay claim approved", "approved_body": "Tap to see when you will be paid."},
    "bn": {"unsuccessful_title": "বেতনের দাবি মঞ্জুর হয়নি",
           "unsuccessful_body": "আপনার বেতনের দাবি মঞ্জুর হয়নি। এরপর কী করবেন দেখতে চাপুন।",
           "approved_title": "বেতনের দাবি মঞ্জুর হয়েছে", "approved_body": "কবে টাকা পাবেন দেখতে চাপুন।"},
    "ta": {"unsuccessful_title": "சம்பளக் கோரிக்கை ஏற்கப்படவில்லை",
           "unsuccessful_body": "உங்கள் சம்பளக் கோரிக்கை ஏற்கப்படவில்லை. அடுத்து என்ன செய்வது என்று பார்க்கத் தட்டுங்கள்.",
           "approved_title": "சம்பளக் கோரிக்கை ஏற்கப்பட்டது", "approved_body": "எப்போது பணம் கிடைக்கும் என்று பார்க்கத் தட்டுங்கள்."},
    "my": {"unsuccessful_title": "လစာတောင်းဆိုမှု အတည်မပြုပါ",
           "unsuccessful_body": "သင့်လစာတောင်းဆိုမှုကို အတည်မပြုပါ။ နောက်ဘာလုပ်ရမလဲ ကြည့်ရန် နှိပ်ပါ။",
           "approved_title": "လစာတောင်းဆိုမှု အတည်ပြုပြီ", "approved_body": "ဘယ်အချိန် ပေးမလဲ ကြည့်ရန် နှိပ်ပါ။"},
    "zh": {"unsuccessful_title": "工资索赔没有被批准",
           "unsuccessful_body": "你的工资索赔没有被批准。点这里看下一步怎么做。",
           "approved_title": "工资索赔已批准", "approved_body": "点这里看什么时候付钱。"},
}
KINDS = {"claim_unsuccessful": "unsuccessful", "claim_approved": "approved"}


def message(kind, lang, raise_id):
    t = T.get(lang) or T["en"]
    k = KINDS[kind]
    url = f"/#next/{raise_id}" if kind == "claim_unsuccessful" else f"/#claim/{raise_id}"
    return {"title": t[f"{k}_title"], "body": t[f"{k}_body"], "url": url, "raise_id": raise_id, "kind": kind}


def push_on():
    return bool(webpush and config.VAPID_PRIVATE_KEY and config.VAPID_PUBLIC_KEY)


def send(conn, worker_id, kind, raise_id):
    """One notification per claim and kind (calling it twice changes nothing). Returns the row id or None."""
    if kind not in KINDS:
        raise ValueError(kind)
    cur = conn.execute("INSERT OR IGNORE INTO notifications (worker_id, kind, raise_id, created_at) VALUES (?, ?, ?, ?)",
                       (worker_id, kind, raise_id, db.iso(db.now())))
    if not cur.rowcount:
        return None
    nid = cur.lastrowid
    if push_on():
        lang = (conn.execute("SELECT language FROM workers WHERE id=?", (worker_id,)).fetchone() or {"language": "en"})["language"]
        data = json.dumps(message(kind, lang, raise_id), ensure_ascii=False)
        sent = False
        for s in conn.execute("SELECT * FROM push_subscriptions WHERE worker_id=?", (worker_id,)).fetchall():
            try:
                webpush(subscription_info={"endpoint": s["endpoint"], "keys": {"p256dh": s["p256dh"], "auth": s["auth"]}},
                        data=data, vapid_private_key=config.VAPID_PRIVATE_KEY,
                        vapid_claims={"sub": config.VAPID_SUBJECT}, ttl=7 * 24 * 3600)
                sent = True
            except WebPushException as e:  # the push service said no
                status = getattr(getattr(e, "response", None), "status_code", None)
                if status in (404, 410):
                    conn.execute("DELETE FROM push_subscriptions WHERE id=?", (s["id"],))
                else:
                    log.warning("web push failed (%s)", status)
            except Exception:  # noqa: BLE001  a push problem must never break the claim
                log.exception("web push failed")
        if sent:
            conn.execute("UPDATE notifications SET pushed_at=? WHERE id=?", (db.iso(db.now()), nid))
    return nid
