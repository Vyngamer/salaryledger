"""The one-tap sealed evidence pack (evidence_pack.py). Seeded with --full, as on the demo phone: Rahim's
November payslip is checked, so the pack covers Jul to Nov 2026."""
import re

import pytest

import config
import db
import proof
import seed
from test_team import NOW, client as _client, h, t, verify, worker_signup  # noqa: F401  (fixtures)

CODE = re.compile(r"^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")


@pytest.fixture()
def client(_client):
    seed.main(full=True)  # Rahim's November check and his TWC2 case, as after `python seed.py --full`
    return _client


def make(client, tok, wid=3, **body):
    return client.post(f"/api/workers/{wid}/evidence-pack", json=body, headers=h(tok))


def test_worker_makes_a_sealed_pack(client, t):
    r = make(client, t["rahim"])
    assert r.status_code == 201, r.get_json()
    p = r.get_json()
    assert CODE.match(p["code"]) and p["url"] == f"/api/evidence-packs/{p['pack_id']}/page"
    row = db.connect().execute("SELECT ngo, status FROM cases WHERE id=?", (p["pack_id"],)).fetchone()
    assert (row["ngo"], row["status"]) == ("SELF", "pack")


def test_pack_page_shows_totals_and_code(client, t):
    p = make(client, t["rahim"]).get_json()
    r = client.get(p["url"] + "?lang=en", headers=h(t["rahim"]))
    assert r.status_code == 200 and r.mimetype == "text/html"
    page = r.get_data(as_text=True)
    assert "$1,720.26" in page and p["code"] in page and "Evidence pack" in page
    assert "Every shift (141)" in page
    assert "Rahim Uddin" in page
    assert "/verify/" + p["code"] in page
    assert "2027-08-07" in page            # the TADM deadline (feature 2)
    assert "6536 2692" in page             # free help numbers


def test_pack_page_in_every_language(client, t):
    p = make(client, t["rahim"]).get_json()
    titles = {"bn": "প্রমাণের ফাইল", "ta": "சான்றுக் கோப்பு", "my": "သက်သေ ဖိုင်", "zh": "证据文件"}
    for lang, title in titles.items():
        page = client.get(f"{p['url']}?lang={lang}", headers=h(t["rahim"])).get_data(as_text=True)
        assert title in page and "Evidence pack" in page and f'lang="{lang}"' in page   # English underneath
    assert "window.print()" in client.get(p["url"] + "?print=1", headers=h(t["rahim"])).get_data(as_text=True)


def test_pack_verifies_and_tamper_breaks_it(client, t):
    p = make(client, t["rahim"]).get_json()
    conn = db.connect()
    v = proof.verify_case(conn, p["code"])
    assert v["status"] == "intact" and v["kind"] == "pack"
    assert "Evidence pack kept by the worker" in client.get(f"/verify/{p['code']}").get_data(as_text=True)
    proof.tamper(conn, 3)
    assert proof.verify_case(conn, p["code"])["status"] == "broken"
    proof.restore(conn)
    assert proof.verify_case(conn, p["code"])["status"] == "intact"


def test_pack_token_in_query_works_for_owner_only(client, t):
    p = make(client, t["rahim"]).get_json()
    assert client.get(f"{p['url']}?token={t['rahim']}").status_code == 200
    assert client.get(f"{p['url']}?token={t['suresh']}").status_code == 403
    assert client.get(f"{p['url']}?token={t['twc2']}").status_code == 403
    assert client.get(p["url"]).status_code == 401


def test_staff_cannot_make_or_open_a_pack(client, t):
    p = make(client, t["rahim"]).get_json()
    for who in ("manager", "boss", "twc2", "suresh"):
        assert make(client, t[who]).status_code == 403, who
        assert client.get(p["url"], headers=h(t[who])).status_code == 403, who


def test_packs_not_listed_for_caseworkers(client, t):
    p = make(client, t["rahim"]).get_json()
    cases = client.get("/api/cases", headers=h(t["twc2"])).get_json()
    assert cases and p["pack_id"] not in {c["id"] for c in cases}
    assert all(c["status"] != "pack" for c in cases)


def test_nothing_to_pack_is_400(client, t):
    tok = worker_signup(client, "E10546", "2468")["token"]
    wid = client.get("/api/auth/me", headers=h(tok)).get_json()
    wid = (wid.get("worker") or wid).get("id")
    conn = db.connect()
    conn.execute("DELETE FROM confirmations WHERE shift_id IN (SELECT id FROM shifts WHERE worker_id=?)", (wid,))
    conn.execute("DELETE FROM disputes WHERE shift_id IN (SELECT id FROM shifts WHERE worker_id=?)", (wid,))
    conn.execute("DELETE FROM shifts WHERE worker_id=?", (wid,))
    conn.execute("DELETE FROM payslips WHERE worker_id=?", (wid,))
    r = make(client, tok, wid)
    assert r.status_code == 400 and r.get_json()["error"] == "nothing_to_pack"
    assert make(client, t["rahim"], months="2026-11").status_code == 400
    one = make(client, t["rahim"], months=["2026-11"]).get_json()
    page = client.get(one["url"], headers=h(t["rahim"])).get_data(as_text=True)
    assert "$360.14" in page and "Nov 2026" in page
