"""Saksi AI module (Person C, Haaris). Same three public functions and shapes as before:

    extract_payslip(image_path) -> payslip figures JSON (+ confidence, missing)
    transcribe(audio_path, lang) -> {"text": original, "english": translation, "facts": {...}}
    summarise_case(case)        -> ~80-word English summary string

Who does what:
    Gemini (eyes and ears)  : photo -> raw payslip text, audio -> raw transcript
    Saksi Reader (trained on Adaption, served by Ollama on the laptop):
                              raw text -> figures / English + facts / case summary
    rules.py (Fahim)        : every dollar owed. Nothing here calculates money.

.env keys (add to .env.example):
    AI_BACKEND=saksi          saksi | gemini   (gemini = original plan, no trained model)
    SAKSI_URL=http://localhost:11434/v1/chat/completions
    SAKSI_MODEL=saksi-reader
    GEMINI_API_KEY=...        GEMINI_MODEL=gemini-3.5-flash-lite
    DEMO_MODE=false
    AI_TIMEOUT=35             seconds for one HTTP call
    AI_BUDGET=60              seconds for a whole public call, retries included (the app waits 90 s)
Standard library only (urllib). No google-genai.
"""
import base64
import contextvars
import functools
import json
import mimetypes
import os
import platform
import re
import shutil
import subprocess
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PROMPTS = os.path.join(HERE, "prompts")
DEMO = os.path.join(HERE, "demo_answers")
LOG = os.path.join(HERE, "logs", "ai_errors.log")
MAC_OCR_SRC = os.path.join(HERE, "ocr_mac.swift")
MAC_OCR_BIN = os.path.join(HERE, ".bin", "ocr_mac")
# Time limits, read at call time so a .env loaded after import still applies.
#   AI_TIMEOUT: seconds for one HTTP call (default 35; reading a phone photo can take 15 s)
#   AI_BUDGET : seconds for a whole extract_payslip / transcribe / summarise_case call,
#               retries included (default 60, under the app's 90 s wait)
_deadline = contextvars.ContextVar("ai_deadline", default=None)

PAYSLIP_KEYS = ["month", "basic", "ot_hours", "ot_pay", "rest_days_worked",
                "rest_day_pay", "deductions", "net"]
# What a real monthly payslip can show. A value outside its range is not a reading of that line
# (a "basic" of $20 is a daily rate, not the month's basic pay), so it is never kept as that line.
RANGES = {"basic": (300, 50000), "ot_hours": (0, 300), "ot_pay": (0, 50000), "rest_days_worked": (0, 31),
          "rest_day_pay": (0, 50000), "deductions": (0, 50000), "net": (0, 100000)}
ISSUES = {"none", "stayed_late", "unpaid_ot", "rest_day_work", "no_break", "injury"}


class AIError(Exception):
    pass


class AIBusy(AIError):
    """The photo may be fine, but an AI service needed to read it did not answer (busy, offline,
    too slow). The worker should try again, not retake the photo."""


def _env(key, default=""):
    return os.environ.get(key, default)


def _log(where, err):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {where}: {err}\n")


def _demo(name):
    with open(os.path.join(DEMO, name), encoding="utf-8") as f:
        return json.load(f)


def _remaining():
    d = _deadline.get()
    return None if d is None else d - time.monotonic()


def _call_timeout():
    per_call = float(_env("AI_TIMEOUT", "35"))
    left = _remaining()
    if left is None:
        return per_call
    if left < 2:
        raise AIError("time budget used up")
    return min(per_call, left)


def _budget(fn):
    """Give one public call AI_BUDGET seconds in total, then it falls back."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        token = _deadline.set(time.monotonic() + float(_env("AI_BUDGET", "60")))
        try:
            return fn(*args, **kwargs)
        finally:
            _deadline.reset(token)
    return wrapper


def _post(url, body, headers):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=_call_timeout()) as r:
        return json.load(r)


def _json_from(text):
    """Models sometimes wrap JSON in ``` fences; take the first {...} block."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise AIError("no JSON in reply")
    return json.loads(m.group(0))


# ------------------------------------------------------------------ model calls
def call_gemini(parts):
    """parts: list of str (text) or file paths prefixed with 'file:' (image/audio)."""
    model = _env("GEMINI_MODEL", "gemini-3.5-flash-lite")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    out = []
    for p in parts:
        if p.startswith("file:"):
            path = p[5:]
            mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
            with open(path, "rb") as f:
                out.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(f.read()).decode()}})
        else:
            out.append({"text": p})
    res = _post(url, {"contents": [{"parts": out}], "generationConfig": {"temperature": 0}},
                {"x-goog-api-key": _env("GEMINI_API_KEY")})
    parts_out = res["candidates"][0]["content"].get("parts", [])
    return "".join(p.get("text", "") for p in parts_out if not p.get("thought"))


def call_saksi(prompt):
    """Trained Saksi Reader via an OpenAI-compatible endpoint (Ollama or llama-server).
    The prompt must look exactly like the training rows: 'TASK: ...' first line, no system message."""
    res = _post(_env("SAKSI_URL", "http://localhost:11434/v1/chat/completions"),
                {"model": _env("SAKSI_MODEL", "saksi-reader"), "temperature": 0, "max_tokens": 400,
                 # thinking off: the model was trained to answer straight away, and with thinking on
                 # Ollama spends the 400 tokens reasoning and returns an empty answer
                 "reasoning_effort": "none",
                 "messages": [{"role": "user", "content": prompt}]},
                {"Authorization": "Bearer " + _env("SAKSI_API_KEY", "ollama")})
    text = res["choices"][0]["message"]["content"] or ""
    # Qwen 3.5 can wrap reasoning in <think>...</think>; keep only the answer after it.
    return re.sub(r"^\s*<think>.*?</think>\s*", "", text, flags=re.S)


def _prompt_file(name):
    with open(os.path.join(PROMPTS, name), encoding="utf-8") as f:
        return f.read()


def _understand(task_prompt, gemini_prompt_file):
    """Trained model first; Gemini with the same instructions if the backend is gemini."""
    if _env("AI_BACKEND", "saksi") == "saksi":
        return call_saksi(task_prompt)
    return call_gemini([_prompt_file(gemini_prompt_file), task_prompt])


def _nonempty(text):
    if not text or not text.strip():
        raise AIError("empty reply")


def _with_retry(where, fn, check):
    """One try, one retry, then log and raise. check() raises AIError with a reason.
    The retry waits a moment first: Gemini's 503 "busy" answers usually clear within a second or two."""
    last = None
    for attempt in range(2):
        if attempt:
            left = _remaining()
            if left is not None and left < 8:
                break
            time.sleep(1.5)
        try:
            result = fn()
            check(result)
            return result
        except Exception as e:  # noqa: BLE001  network, JSON or check failure
            last = e
    _log(where, last)
    raise AIError(f"{where} failed: {last}")


# ------------------------------------------------------------------ reading text off a photo
# On a Mac (the demo laptop) the photo is read by Apple's own text recognition, on the laptop: about a
# second, no network. Gemini was taking 3 to 80 seconds a photo when busy, or failing with 503.
# Gemini still reads PDFs, photos the Mac finds no numbers on (handwriting), and everything off a Mac.
_build_lock = threading.Lock()


def _mac_ocr_ready():
    """Path of the compiled reader, or None. The first call on a Mac starts compiling it in the
    background (about a minute); prepare() does that when the app starts."""
    if platform.system() != "Darwin" or _env("MAC_OCR", "true") != "true":
        return None
    if os.path.exists(MAC_OCR_BIN) and os.path.getmtime(MAC_OCR_BIN) >= os.path.getmtime(MAC_OCR_SRC):
        return MAC_OCR_BIN
    if shutil.which("swiftc") and _build_lock.acquire(blocking=False):
        def build():
            try:
                os.makedirs(os.path.dirname(MAC_OCR_BIN), exist_ok=True)
                tmp = MAC_OCR_BIN + ".tmp"
                r = subprocess.run(["swiftc", "-O", MAC_OCR_SRC, "-o", tmp], capture_output=True, text=True, timeout=600)
                if r.returncode == 0:
                    os.replace(tmp, MAC_OCR_BIN)
                else:
                    _log("mac_ocr_build", r.stderr[-500:])
            except Exception as e:  # noqa: BLE001
                _log("mac_ocr_build", e)
            finally:
                _build_lock.release()
        threading.Thread(target=build, daemon=True).start()
    return None


def prepare():
    """Called once when the app starts: gets the Mac text reader compiled before the first payslip."""
    _mac_ocr_ready()


def _rows(pieces):
    """Vision's pieces of text -> lines. Pieces whose middles sit at the same height form one row,
    read left to right and joined with " | ", the way a person reads a payslip table."""
    pieces = sorted(pieces, key=lambda p: p["y"] + p["h"] / 2)
    rows = []
    for p in pieces:
        mid = p["y"] + p["h"] / 2
        if rows:
            row = rows[-1]
            ref = sum(q["y"] + q["h"] / 2 for q in row) / len(row)
            tol = 0.5 * min(min(q["h"] for q in row), p["h"])
            if abs(mid - ref) <= tol:
                row.append(p)
                continue
        rows.append([p])
    return "\n".join(" | ".join(q["t"] for q in sorted(row, key=lambda q: q["x"])) for row in rows)


def mac_ocr(image_path):
    """Text on the photo, rows rebuilt, or None if the Mac reader isn't available or fails."""
    exe = _mac_ocr_ready()
    if not exe:
        return None
    try:
        r = subprocess.run([exe, image_path], capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            raise AIError(r.stderr.strip()[-300:] or "failed")
        pieces = [json.loads(line) for line in r.stdout.splitlines() if line.strip()]
    except Exception as e:  # noqa: BLE001
        _log("mac_ocr", e)
        return None
    return _rows(pieces)


def _photo_text(image_path):
    """Raw text of a payslip photo or PDF: the Mac's reader first, Gemini if that finds no numbers."""
    if not image_path.lower().endswith(".pdf"):
        text = mac_ocr(image_path)
        if text and re.search(r"\d", text):
            return text
    return _with_retry("payslip_ocr", lambda: call_gemini(
        ["Copy every line of text on this payslip exactly as printed, top to bottom. "
         "Write ### for anything you cannot read. Do not add, fix or calculate anything.",
         "file:" + image_path]), _nonempty)


# ------------------------------------------------------------------ payslip
def _check_payslip(fig):
    """The reply has the right shape. Odd values are not checked here: see _odd_lines."""
    if not isinstance(fig, dict):
        raise AIError("reply is not an object")
    for k in PAYSLIP_KEYS + ["missing"]:
        if k not in fig:
            raise AIError(f"missing key {k}")


def _printed_numbers(text):
    """Every number printed in the text, as floats: "$1,314.68" -> 1314.68, "26" -> 26.0."""
    out = set()
    for m in re.finditer(r"\d[\d,]*(?:\.\d+)?", text or ""):
        try:
            out.add(round(float(m.group(0).replace(",", "")), 2))
        except ValueError:
            pass
    return out


def _odd_lines(fig, raw_text=None):
    """Keys whose value can't be that payslip line. An empty list means the reading makes sense.
    A value is odd if it is not a number, is outside RANGES, is also listed as missing (the reader
    wasn't sure), or is not printed anywhere on the payslip (the reader may never calculate or guess;
    0 is allowed, since a blank or "-" line means nothing was paid). Overtime hours equal to a dollar
    line (the overtime pay, the deductions...) means one number was put in two lines."""
    odd = []
    if fig.get("month") is not None and not re.fullmatch(r"\d{4}-\d{2}", str(fig["month"])):
        odd.append("month")
    unsure = set(fig.get("missing") or [])
    printed = _printed_numbers(raw_text) if raw_text is not None else None
    for k, (lo, hi) in RANGES.items():
        v = fig.get(k)
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi or k in unsure:
            odd.append(k)
        elif printed is not None and v != 0 and round(float(v), 2) not in printed:
            odd.append(k)
    hours, pay = fig.get("ot_hours"), fig.get("ot_pay")
    money = {fig.get(k) for k in ("basic", "ot_pay", "rest_day_pay", "deductions", "net")}
    if "ot_hours" not in odd and hours and hours in money:
        odd.append("ot_hours")      # one number put in two lines (the hours are a dollar amount)
    # A line like "Overtime 5 h x 18.75 = 93.75" has the hours and the hourly rate side by side, and the
    # reader can take the rate as the hours. Hours are counted in whole or half hours (45, 26.5); a rate
    # rarely is (18.75, 7.87). Hours that are not, next to a printed rate that is, go to the second look.
    elif ("ot_hours" not in odd and printed is not None and isinstance(hours, (int, float))
          and isinstance(pay, (int, float)) and hours > 0 and pay > 0 and (hours * 2) % 1):
        other = round(pay / hours, 2)
        if other != round(float(hours), 2) and other in printed and not (other * 2) % 1:
            odd.append("ot_hours")
    return odd


SECOND_LOOK = ("The text below was copied from the photo by a machine. It can have misread numbers and "
               "table rows broken apart. The photo is what counts: read every figure from the photo.")


def _read_figures(raw_text, image_path):
    """Raw payslip text -> figures. Saksi Reader (the trained model) reads the text first. It learned
    from tidy payslips, so on an unusual layout it can take the wrong number (a daily rate as the basic
    pay). When its reading has a line that can't be right, or it fails, Gemini looks at the photo itself
    as a second opinion (the copied text can be wrong too). Whatever is still odd after that is set to
    null and listed as missing: the worker sees "not found" for that line, never a wrong number."""
    task = "TASK: payslip\n" + raw_text.strip()
    # (where, ask, text the numbers must be printed in; None for a reader that looks at the photo)
    readers = [("payslip_read", lambda: _understand(task, "payslip.txt"), raw_text)]
    if _env("GEMINI_API_KEY"):
        readers.append(("payslip_read_photo", lambda: call_gemini(
            [_prompt_file("payslip.txt"), SECOND_LOOK, task, "file:" + image_path]), None))
    photo_failed = False
    for where, ask, printed_in in readers:
        try:
            fig = _with_retry(where, lambda: _json_from(ask()), _check_payslip)
        except AIError:
            photo_failed = printed_in is None
            continue
        odd = _odd_lines(fig, printed_in)
        if not odd:
            return fig
        _log(where, f"odd lines {odd}: " + ", ".join(f"{k}={fig.get(k)}" for k in odd))
        if printed_in is None:
            # Gemini looked at the photo itself: its other lines stand, the odd ones become "not found".
            for k in odd:
                fig[k] = None
            fig["missing"] = sorted(set(fig.get("missing") or []) | set(odd))
            return fig
    # Only a reading of the text that got a line impossible, or none at all. Such a reading misread the
    # layout, so none of its numbers are shown.
    if photo_failed:
        raise AIBusy("the second look at the photo did not answer")
    raise AIError("the payslip text could not be read")


@_budget
def extract_payslip(image_path):
    if _env("DEMO_MODE") == "true":
        return _demo("payslip.json")
    try:
        raw_text = _photo_text(image_path)
    except AIError as e:
        # No text at all: the network or Gemini is down. Only then may the stage demo show the
        # sample payslip's figures; a payslip that was read is never swapped for the sample.
        if _env("DEMO_FALLBACK", "true") == "true":
            return _demo("payslip.json")
        raise AIBusy(str(e)) from e
    try:
        fig = _read_figures(raw_text, image_path)
    except AIBusy:
        raise
    except AIError:
        return None
    missing = sorted({k for k in PAYSLIP_KEYS if fig.get(k) is None} | set(fig.get("missing") or []))
    missing = [k for k in missing if k in PAYSLIP_KEYS]
    fig["missing"] = missing
    # Confidence is decided by code, not by the model: fewer unreadable fields, higher confidence.
    fig["confidence"] = round(max(0.3, 0.95 - 0.12 * len(missing)), 2)
    return {k: fig[k] for k in PAYSLIP_KEYS + ["confidence", "missing"]}


# ------------------------------------------------------------------ voice note
def _check_note(j):
    if not isinstance(j.get("english"), str) or not j["english"].strip():
        raise AIError("no english")
    for k in ("start", "end"):
        if j.get(k) is not None and not re.fullmatch(r"\d{2}:\d{2}", str(j[k])):
            raise AIError(f"{k} not HH:MM")
    if j.get("issue") not in ISSUES:
        raise AIError(f"issue {j.get('issue')} unknown")


def _read_note(task):
    """Transcript -> {english, start, end, break_min, issue}. Gemini reads it first: it has just heard the
    note, and in tests (12 notes in Bengali, Tamil, Chinese and English, 9 Dec) it got every time, break and
    issue right, while the small trained reader got 35 of 48 and twice made up what the worker said ("the
    manager sent me to the hospital" for "did not send me"). A wrong translation sealed into a worker's
    record is worse than a slower one, so the trained reader is only the fallback when Gemini fails."""
    readers = []
    if _env("GEMINI_API_KEY"):
        readers.append(("voice_read", lambda: _json_from(call_gemini([_prompt_file("note.txt"), task]))))
    if _env("AI_BACKEND", "saksi") == "saksi":
        readers.append(("voice_read_saksi", lambda: _json_from(call_saksi(task))))
    last = AIError("no reader for voice notes")
    for where, ask in readers:
        try:
            return _with_retry(where, ask, _check_note)
        except AIError as e:
            last = e
    raise last


@_budget
def transcribe(audio_path, lang):
    if _env("DEMO_MODE") == "true":
        return _demo("voice.json")
    try:
        text = _with_retry("voice_asr", lambda: call_gemini(
            [f"Transcribe this voice note word for word in its original language ({lang}). "
             "Use that language's own script. Output only the transcript.", "file:" + audio_path]),
            _nonempty)
        j = _read_note(f"TASK: note\nlang: {lang}\n{text.strip()}")
    except AIError as e:
        # A made-up note must never be sealed into a real worker's record: only the stage demo
        # (DEMO_FALLBACK=true) may show the saved answer; otherwise the app says "try again".
        if _env("DEMO_FALLBACK", "true") == "true":
            return _demo("voice.json")
        raise AIBusy(str(e)) from e
    facts = {k: j.get(k) for k in ("start", "end", "break_min", "issue")}
    return {"text": text.strip(), "english": j["english"].strip(), "facts": facts}


# ------------------------------------------------------------------ case summary
def _amounts(obj):
    """Every number in the case, as cents, so the summary can only repeat these."""
    found = set()
    if isinstance(obj, dict):
        for v in obj.values():
            found |= _amounts(v)
    elif isinstance(obj, list):
        for v in obj:
            found |= _amounts(v)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        found.add(round(float(obj) * 100))
    return found


def _check_summary(case):
    allowed = _amounts(case)

    def check(text):
        words = len(text.split())
        if not 30 <= words <= 140:
            raise AIError(f"{words} words")
        for m in re.findall(r"\$\s?([\d,]+(?:\.\d+)?)", text):
            if round(float(m.replace(",", "")) * 100) not in allowed:
                raise AIError(f"amount ${m} not in case")
    return check


def _template_summary(case):
    w, c = case.get("worker", {}), case.get("checks", {})
    return (f"{w.get('name', 'The worker')} may be owed ${c.get('owed', 0):,.2f} according to Saksi's "
            f"records. See the timeline and pay check items below, and review the evidence before filing.")


@_budget
def summarise_case(case):
    if _env("DEMO_MODE") == "true":
        return _demo("summary.json")["summary"]
    prompt = "TASK: summary\n" + json.dumps(case, ensure_ascii=False)
    try:
        return _with_retry("summary", lambda: _understand(prompt, "summary.txt").strip(), _check_summary(case))
    except AIError:
        return _template_summary(case)
