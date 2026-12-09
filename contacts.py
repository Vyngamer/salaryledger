"""The one list of free help numbers, used by the Hotlines tab (GET /api/help/contacts), the rights page,
the evidence pack and the What to do next screen, so they never disagree.

Checked on the official pages on 9 Dec 2026:
  mwc.org.sg/how-we-help/24-hour-helpline (6536 2692, 24 hours)
  twc2.org.sg/find-us-2 (WhatsApp +65 6247 7001, Mon to Fri 9.30am to 6pm). TWC2's older "Info for clients" page
      gives +65 6297 7564 for calls and WhatsApp: ask TWC2 which one to use before the demo.
  mom.gov.sg/contact-us (6438 5122, Mon to Fri 8.30am to 5.30pm; the page said phone lines were closed when checked)
  tal.sg/tadm/contact-us (by appointment, Mon to Fri 8.30am to 5.30pm; no phone number listed)
  999 police, 995 ambulance and fire (Singapore's emergency numbers)
`key` is the rights page's text key (rights.T); `hours` is the app's i18n key for the hours line.
"""
from flask import Blueprint, jsonify

contacts_bp = Blueprint("contacts", __name__)
CHECKED = "2026-12-09"
TADM_CLAIM_FORM = "https://www.tal.sg/tadm/eServices/Employees-file-employment-claim"

CONTACTS = [
    {"id": "mwc", "name": "Migrant Workers' Centre (MWC)", "short": "MWC", "tel": "+6565362692", "show": "6536 2692",
     "key": "c_mwc", "hours": "hl_mwc_hours", "kind": "help"},
    {"id": "twc2", "name": "TWC2 (Transient Workers Count Too)", "short": "TWC2", "wa": "6562477001",
     "show": "+65 6247 7001 (WhatsApp)", "key": "c_twc2", "hours": "hl_twc2_hours", "kind": "help"},
    {"id": "mom", "name": "Ministry of Manpower (MOM)", "short": "MOM", "tel": "+6564385122", "show": "6438 5122",
     "key": "c_mom", "hours": "hl_mom_hours", "kind": "help"},
    {"id": "tadm", "name": "TADM (salary claims)", "short": "TADM", "web": "https://www.tal.sg/tadm", "show": "tal.sg/tadm",
     "key": "c_tadm", "hours": "hl_tadm_hours", "kind": "help"},
    {"id": "police", "name": "Police", "short": "999", "tel": "999", "show": "999", "key": "c_police",
     "hours": "hl_emergency", "kind": "emergency"},
    {"id": "scdf", "name": "Ambulance / Fire (SCDF)", "short": "995", "tel": "995", "show": "995", "key": "c_995",
     "hours": "hl_emergency", "kind": "emergency"},
]


@contacts_bp.get("/api/help/contacts")
def help_contacts():
    """Public: the Hotlines tab works before sign-in and is cached for offline use."""
    return jsonify(contacts=CONTACTS, checked=CHECKED, tadm_claim_form=TADM_CLAIM_FORM)
