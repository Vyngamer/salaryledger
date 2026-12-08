"""How ai.extract_payslip turns a photo into figures, with every model call faked (no network, no Ollama).

The payslips here are the ones the team photographed on 8 Dec: a daily-rate slip where "Basic Pay $20.00"
is a rate (the month's basic is $520), and a clear office payslip with a $10,000 basic.
"""
import io
import json

import pytest

from ai import ai
from test_backend import PNG, client  # noqa: F401  (fixture)

VSK_TEXT = """VSK Construction Pte Ltd
Pay Slip
Month - June 2019
Basic Pay | Over Time | Allowence | Transport | Total | Deductions | Net total
$20.00 | 45 | Advance
26 | $25.00
$520.00 | $168.75 | $ | $16.50 | $705.25 | $75.00 | $630.25"""

KEYS = ["month", "basic", "ot_hours", "ot_pay", "rest_days_worked", "rest_day_pay", "deductions", "net"]


def reading(missing=None, **vals):
    """A reader's JSON reply: the given values, every other key null and listed as missing."""
    fig = {k: None for k in KEYS}
    fig.update(vals)
    fig["missing"] = missing if missing is not None else [k for k in KEYS if fig[k] is None]
    return json.dumps(fig)


@pytest.fixture()
def fake(monkeypatch, tmp_path):
    """Fakes the three steps; returns a dict of what each step was asked and the photo path."""
    calls = {"saksi": 0, "gemini_photo": 0, "gemini_ocr": 0}
    state = {"text": VSK_TEXT, "saksi": None, "photo": None}

    def mac_ocr(path):
        return state["text"]

    def call_saksi(prompt):
        calls["saksi"] += 1
        assert prompt.startswith("TASK: payslip\n")
        if isinstance(state["saksi"], Exception):
            raise state["saksi"]
        return state["saksi"]

    def call_gemini(parts):
        if any(p.startswith("file:") for p in parts) and any("Copy every line" in p for p in parts):
            calls["gemini_ocr"] += 1
            if isinstance(state.get("ocr"), Exception):
                raise state["ocr"]
            return state.get("ocr") or "text"
        calls["gemini_photo"] += 1
        assert any(p.startswith("file:") for p in parts) and ai.SECOND_LOOK in parts
        if isinstance(state["photo"], Exception):
            raise state["photo"]
        return state["photo"]

    monkeypatch.setattr(ai, "mac_ocr", mac_ocr)
    monkeypatch.setattr(ai, "call_saksi", call_saksi)
    monkeypatch.setattr(ai, "call_gemini", call_gemini)
    monkeypatch.setattr(ai.time, "sleep", lambda s: None)
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("DEMO_FALLBACK", "false")
    monkeypatch.setenv("AI_BACKEND", "saksi")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-real")
    photo = tmp_path / "payslip.jpg"
    photo.write_bytes(b"jpeg")
    return calls, state, str(photo)


def test_rows_are_rebuilt_left_to_right():
    pieces = [{"t": "$520.00", "x": 0.08, "y": 0.73, "w": 0.07, "h": 0.035},
              {"t": "Basic Pay", "x": 0.05, "y": 0.48, "w": 0.08, "h": 0.044},
              {"t": "$168.75", "x": 0.21, "y": 0.736, "w": 0.07, "h": 0.037},
              {"t": "Over Time", "x": 0.18, "y": 0.489, "w": 0.09, "h": 0.034}]
    assert ai._rows(pieces) == "Basic Pay | Over Time\n$520.00 | $168.75"


def test_odd_lines():
    assert ai._printed_numbers("Basic $1,314.68 and 26 days") == {1314.68, 26.0}
    good = json.loads(reading(month="2019-06", basic=520.0, ot_pay=168.75, deductions=75.0, net=630.25))
    assert ai._odd_lines(good, VSK_TEXT) == []
    assert ai._odd_lines(dict(good, basic=20.0), VSK_TEXT) == ["basic"]          # a daily rate, not a basic
    assert ai._odd_lines(dict(good, net=631.0), VSK_TEXT) == ["net"]             # not printed: a guess
    assert ai._odd_lines(dict(good, deductions=0), VSK_TEXT) == []               # 0 = nothing paid, allowed
    assert ai._odd_lines(dict(good, missing=["net"]), VSK_TEXT) == ["net"]       # a value it wasn't sure of
    assert ai._odd_lines(dict(good, month="June"), VSK_TEXT) == ["month"]
    assert ai._odd_lines(dict(good, ot_hours=168.75), VSK_TEXT) == ["ot_hours"]  # one number in two lines
    assert ai._odd_lines(dict(good, basic=10000.0), None) == []                  # big office salary is fine
    assert ai._odd_lines(dict(good, ot_hours=75.0), None) == ["ot_hours"]        # the deductions read as hours
    uk = "Overtime Pay 5 18.75 93.75"                                             # hours, rate, pay on one line
    assert ai._odd_lines({"ot_hours": 18.75, "ot_pay": 93.75, "missing": []}, uk) == ["ot_hours"]  # the rate as hours
    assert ai._odd_lines({"ot_hours": 5, "ot_pay": 93.75, "missing": []}, uk) == []
    assert ai._odd_lines({"ot_hours": 45, "ot_pay": 168.75, "missing": []}, "45 3.75 168.75") == []
    assert ai._odd_lines({"ot_hours": 26.25, "ot_pay": 210.0, "missing": []}, "26.25 210.00") == []  # no rate printed


def test_clean_reading_needs_no_second_look(fake):
    calls, state, photo = fake
    state["saksi"] = reading(month="2019-06", basic=520.0, ot_hours=45, ot_pay=168.75, deductions=75.0, net=630.25)
    fig = ai.extract_payslip(photo)
    assert fig["basic"] == 520.0 and fig["net"] == 630.25 and fig["missing"] == ["rest_day_pay", "rest_days_worked"]
    assert calls == {"saksi": 1, "gemini_photo": 0, "gemini_ocr": 0}


def test_daily_rate_gets_a_second_look_at_the_photo(fake):
    calls, state, photo = fake
    state["saksi"] = reading(month="2019-06", basic=20.0, ot_pay=168.75, deductions=75.0, net=630.25)
    state["photo"] = "```json\n" + reading(month="2019-06", basic=520.0, ot_hours=45, ot_pay=168.75,
                                           deductions=75.0, net=630.25) + "\n```"
    fig = ai.extract_payslip(photo)
    assert fig["basic"] == 520.0 and fig["ot_hours"] == 45
    assert calls["saksi"] == 1 and calls["gemini_photo"] == 1


def test_second_look_odd_line_becomes_not_found(fake):
    calls, state, photo = fake
    state["saksi"] = reading(month="2019-06", basic=20.0, net=630.25)
    state["photo"] = reading(month="2019-06", basic=520.0, ot_hours=999, net=630.25)
    fig = ai.extract_payslip(photo)
    assert fig["basic"] == 520.0 and fig["ot_hours"] is None and "ot_hours" in fig["missing"]


def test_misread_layout_is_never_shown_when_the_second_look_fails(fake):
    calls, state, photo = fake
    state["saksi"] = reading(month="2019-06", basic=20.0, ot_pay=45.0, rest_day_pay=16.5, net=705.25)
    state["photo"] = ai.AIError("HTTP Error 503: Service Unavailable")
    with pytest.raises(ai.AIBusy):
        ai.extract_payslip(photo)
    assert calls["gemini_photo"] == 2   # one try, one retry


def test_no_numbers_from_the_sample_for_a_real_payslip(fake, monkeypatch):
    calls, state, photo = fake
    monkeypatch.setenv("DEMO_FALLBACK", "true")
    state["saksi"] = reading(month="2019-06", basic=20.0, net=630.25)
    state["photo"] = ai.AIError("busy")
    with pytest.raises(ai.AIBusy):
        ai.extract_payslip(photo)


def test_no_text_at_all(fake, monkeypatch):
    calls, state, photo = fake
    state["text"] = None                        # Mac reader unavailable
    state["ocr"] = ai.AIError("timed out")      # and Gemini can't read the photo
    with pytest.raises(ai.AIBusy):
        ai.extract_payslip(photo)
    monkeypatch.setenv("DEMO_FALLBACK", "true")  # on stage: the sample payslip keeps the demo going
    assert ai.extract_payslip(photo)["basic"] == 1000


def test_photo_without_numbers_goes_to_gemini(fake):
    calls, state, photo = fake
    state["text"] = "RAD | SAD"                 # a selfie: words, no numbers
    state["ocr"] = VSK_TEXT
    state["saksi"] = reading(month="2019-06", basic=520.0, net=630.25)
    assert ai.extract_payslip(photo)["basic"] == 520.0 and calls["gemini_ocr"] == 1


def test_nothing_readable_is_unreadable(fake):
    calls, state, photo = fake
    state["saksi"] = reading()
    fig = ai.extract_payslip(photo)
    assert all(fig[k] is None for k in KEYS[1:])


def test_busy_reader_says_try_again(client, monkeypatch):  # noqa: F811
    import app as app_module

    def busy(path):
        raise ai.AIBusy("503")
    monkeypatch.setattr(app_module.ai, "extract_payslip", busy)
    r = client.post("/api/payslips", data={"worker_id": "3", "photo": (io.BytesIO(PNG), "p.png")},
                    content_type="multipart/form-data")
    assert r.status_code == 503 and r.get_json()["error"] == "ai_busy"


def test_printed_month_wins_over_picked_month(client, monkeypatch):  # noqa: F811
    import app as app_module
    fig = {"month": "2026-10", "basic": 1000, "ot_hours": 40, "ot_pay": 314.68, "rest_days_worked": None,
           "rest_day_pay": 0, "deductions": 0, "net": 1314.68, "confidence": 0.83, "missing": ["rest_days_worked"]}
    monkeypatch.setattr(app_module.ai, "extract_payslip", lambda path: dict(fig))
    p = client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11", "photo": (io.BytesIO(PNG), "p.png")},
                    content_type="multipart/form-data").get_json()
    assert p["month"] == "2026-10"
    fig["month"] = None   # no month on the payslip: the month the worker picked
    p = client.post("/api/payslips", data={"worker_id": "3", "month": "2026-11", "photo": (io.BytesIO(PNG), "p.png")},
                    content_type="multipart/form-data").get_json()
    assert p["month"] == "2026-11"
