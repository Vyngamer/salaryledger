"""The one list of help numbers (contacts.py): public route, rights page and evidence pack use the same list."""
import re

import contacts
import rights
from test_team import client  # noqa: F401  (fixture)


def test_contacts_route_is_public_and_complete(client):
    r = client.get("/api/help/contacts")
    assert r.status_code == 200
    d = r.get_json()
    by = {c["id"]: c for c in d["contacts"]}
    assert by["mwc"]["tel"] == "+6565362692" and by["twc2"]["wa"] == "6562477001"
    assert by["mom"]["tel"] == "+6564385122" and by["tadm"]["web"] == "https://www.tal.sg/tadm"
    assert by["police"]["tel"] == "999" and by["scdf"]["tel"] == "995"
    assert d["checked"] == "2026-12-09" and d["tadm_claim_form"].startswith("https://www.tal.sg/tadm/")
    assert [c["kind"] for c in d["contacts"]][-2:] == ["emergency", "emergency"]   # emergency numbers last


def test_rights_page_uses_the_same_contacts(client):
    assert rights.CONTACTS is contacts.CONTACTS
    page = client.get("/rights?lang=en").get_data(as_text=True)
    for c in contacts.CONTACTS:
        assert c["show"] in page


def test_numbers_are_dialable():
    for c in contacts.CONTACTS:
        if "tel" in c:
            assert re.fullmatch(r"\+65\d{8}|\d{3}", c["tel"]), c
        if "wa" in c:
            assert re.fullmatch(r"65\d{8}", c["wa"]), c
        if "web" in c:
            assert c["web"].startswith("https://"), c
        assert c["hours"].startswith("hl_") and c["key"] in rights.T["en"]
