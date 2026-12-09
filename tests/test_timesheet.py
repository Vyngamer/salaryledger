"""Timesheet export: GET /api/workers/{id}/timesheet (page and CSV). Who may call it is at the end."""
import csv
import io
import json

import pytest

import db
import rules
from test_auth import client, h, signup, staff, status  # noqa: F401  (fixtures and helpers)


@pytest.fixture()
def tokens(client):  # noqa: F811
    return {"rahim": signup(client, "80000003"), "karim": signup(client, "80000002", "1357"),
            "manager": staff(client, "manager"), "twc2": staff(client, "twc2")}


def csv_rows(client, token, month):
    r = client.get(f"/api/workers/3/timesheet?month={month}&format=csv", headers=h(token))
    assert r.status_code == 200 and r.mimetype == "text/csv"
    assert f'filename="saksi-timesheet-{month}.csv"' in r.headers["Content-Disposition"]
    text = r.get_data(as_text=True)
    assert text.startswith("﻿")  # Excel reads it as UTF-8
    return list(csv.reader(io.StringIO(text.lstrip("﻿"))))


def test_csv_matches_the_record(client, tokens):
    rows = csv_rows(client, tokens["rahim"], "2026-11")
    assert rows[0][0] == "Saksi timesheet: Rahim Uddin" and rows[0][3] == "2026-11"
    assert rows[1][:6] == ["date", "day", "start", "end", "break_min", "hours"]
    shifts = db.worker_shifts(db.connect(), 3, "2026-11")
    body = rows[2:2 + len(shifts)]
    assert [r[0] for r in body] == [s["start"][:10] for s in shifts]
    assert [r[2] for r in body] == [s["start"][11:16] for s in shifts]
    assert [float(r[5]) for r in body] == [s["hours"] for s in shifts]
    total = next(r for r in rows if r and r[0] == "total")
    logged = rules.logged(shifts)
    assert float(total[5]) == round(sum(s["hours"] for s in shifts), 2)
    assert float(total[6]) == round(logged["ot_hours"], 2) and int(total[7]) == len(logged["rest_days"])
    # what the manager did with each shift, in words; the 48-hour rule is applied before export
    managers = {r[10] for r in body}
    assert "Confirmed by the Site Supervisor" in managers
    assert "No Site Supervisor reply within 48 hours: the worker's record stands" in managers
    assert "Site Supervisor disputed it: waiting for the Site Manager" in managers
    assert all(len(r[12]) == 12 for r in body)  # each row's seal
    assert next(r for r in rows if r and r[0] == "record check")[1] == "unchanged since saved"


def test_page_shows_shifts_pay_check_and_seal(client, tokens):
    r = client.get("/api/workers/3/timesheet?month=2026-10", headers=h(tokens["rahim"]))
    assert r.status_code == 200 and r.mimetype == "text/html"
    page = r.get_data(as_text=True)
    assert "Timesheet · October 2026" in page and "Rahim Uddin" in page and "Sample Builders" in page
    owed = json.loads(db.connect().execute(
        "SELECT check_json FROM payslips WHERE worker_id=3 AND month='2026-10' ORDER BY id DESC").fetchone()[0])["owed_total"]
    assert f"${owed:,.2f} may be owed" in page
    assert "none was changed, removed or added" in page
    assert page.count("<tr") == 1 + len(db.worker_shifts(db.connect(), 3, "2026-10"))


def test_page_says_when_the_record_was_changed(client, tokens):
    conn = db.connect()
    sid = conn.execute("SELECT id FROM shifts WHERE worker_id=3 AND start LIKE '2026-11-%' AND hash IS NOT NULL "
                       "ORDER BY start LIMIT 1").fetchone()[0]
    assert conn.execute("UPDATE shifts SET break_min=break_min+30 WHERE id=?", (sid,)).rowcount == 1  # 30 min less work
    conn.commit()
    page = client.get("/api/workers/3/timesheet?month=2026-11", headers=h(tokens["rahim"])).get_data(as_text=True)
    assert "the record was changed after it was saved" in page


def test_empty_month_and_bad_month(client, tokens):
    page = client.get("/api/workers/3/timesheet?month=2025-01", headers=h(tokens["rahim"])).get_data(as_text=True)
    assert "No shifts recorded this month." in page and "Pay check" not in page
    for bad in ("2026-13", "2026-1", "nov", "2026-11-01"):
        assert status(client, "GET", f"/api/workers/3/timesheet?month={bad}", tokens["rahim"]) == 400


def test_names_are_escaped(client, tokens):
    conn = db.connect()
    conn.execute("UPDATE workers SET name='<script>x</script>' WHERE id=3")
    conn.commit()
    page = client.get("/api/workers/3/timesheet?month=2026-11", headers=h(tokens["rahim"])).get_data(as_text=True)
    assert "<script>x</script>" not in page and "&lt;script&gt;" in page


def test_only_the_worker_exports_it(client, tokens):
    path = "/api/workers/3/timesheet?month=2026-11"
    assert status(client, "GET", path, tokens["rahim"]) == 200
    assert status(client, "GET", path, tokens["karim"]) == 403    # another worker
    assert status(client, "GET", path, tokens["manager"]) == 403  # it carries pay: never the employer
    assert status(client, "GET", path, tokens["twc2"]) == 403     # a caseworker gets it from the worker
    assert status(client, "GET", path) == 401
