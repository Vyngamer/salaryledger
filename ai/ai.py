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
    AI_TIMEOUT=20             seconds for one HTTP call
    AI_BUDGET=45              seconds for a whole public call, retries included
Standard library only (urllib). No google-genai.
"""
import base64
import contextvars
import functools
import json
import mimetypes
import os
import re
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PROMPTS = os.path.join(HERE, "prompts")
DEMO = os.path.join(HERE, "demo_answers")
LOG = os.path.join(HERE, "logs", "ai_errors.log")
# Time limits, read at call time so a .env loaded after import still applies.
#   AI_TIMEOUT: seconds for one HTTP call (default 20)
#   AI_BUDGET : seconds for a whole extract_payslip / transcribe / summarise_case call,
#               retries included (default 45, under the app's 60 s wait)
_deadline = contextvars.ContextVar("ai_deadline", default=None)

PAYSLIP_KEYS = ["month", "basic", "ot_hours", "ot_pay", "rest_days_worked",
                "rest_day_pay", "deductions", "net"]
RANGES = {"basic": (300, 5000), "ot_hours": (0, 200), "ot_pay": (0, 5000), "rest_days_worked": (0, 10),
          "rest_day_pay": (0, 3000), "deductions": (0, 3000), "net": (0, 10000)}
ISSUES = {"none", "stayed_late", "unpaid_ot", "rest_day_work", "no_break", "injury"}


class AIError(Exception):
    pass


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
    per_call = float(_env("AI_TIMEOUT", "20"))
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
        token = _deadline.set(time.monotonic() + float(_env("AI_BUDGET", "45")))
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
    """One try, one retry, then log and raise. check() raises AIError with a reason."""
    last = None
    for _ in range(2):
        try:
            result = fn()
            check(result)
            return result
        except Exception as e:  # noqa: BLE001  network, JSON or check failure
            last = e
    _log(where, last)
    raise AIError(f"{where} failed: {last}")


# ------------------------------------------------------------------ payslip
def _check_payslip(fig):
    for k in PAYSLIP_KEYS + ["missing"]:
        if k not in fig:
            raise AIError(f"missing key {k}")
    if fig["month"] is not None and not re.fullmatch(r"\d{4}-\d{2}", str(fig["month"])):
        raise AIError("month not YYYY-MM")
    for k, (lo, hi) in RANGES.items():
        v = fig[k]
        if v is not None and not (isinstance(v, (int, float)) and lo <= v <= hi):
            raise AIError(f"{k}={v} outside {lo}-{hi}")


@_budget
def extract_payslip(image_path):
    if _env("DEMO_MODE") == "true":
        return _demo("payslip.json")
    try:
        raw_text = _with_retry("payslip_ocr", lambda: call_gemini(
            ["Copy every line of text on this payslip exactly as printed, top to bottom. "
             "Write ### for anything you cannot read. Do not add, fix or calculate anything.",
             "file:" + image_path]), _nonempty)
        fig = _with_retry("payslip_read",
                          lambda: _json_from(_understand("TASK: payslip\n" + raw_text.strip(), "payslip.txt")),
                          _check_payslip)
    except AIError:
        return _demo("payslip.json") if _env("DEMO_FALLBACK", "true") == "true" else None
    missing = sorted({k for k in PAYSLIP_KEYS if fig.get(k) is None} | set(fig.get("missing") or []))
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


@_budget
def transcribe(audio_path, lang):
    if _env("DEMO_MODE") == "true":
        return _demo("voice.json")
    try:
        text = _with_retry("voice_asr", lambda: call_gemini(
            [f"Transcribe this voice note word for word in its original language ({lang}). "
             "Use that language's own script. Output only the transcript.", "file:" + audio_path]),
            _nonempty)
        j = _with_retry("voice_read",
                        lambda: _json_from(_understand(f"TASK: note\nlang: {lang}\n{text.strip()}", "note.txt")),
                        _check_note)
    except AIError:
        return _demo("voice.json")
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
