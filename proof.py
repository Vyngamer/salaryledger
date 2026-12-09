"""Proof that a shared case has not been changed: case seals, daily anchors and the public verify page.

Case seal
---------
When a worker shares a case, seal_case() stores:
  * case_sha256  SHA-256 of the case exactly as shared (worker, NGO, time, every figure and shift hash).
  * code         a random verify code (e.g. K7QF-2M9P-XA4D), printed on the claim summary with a QR code.
  * the worker's chain head at that moment (seal_seq + hash of the newest sealed shift).
Anyone holding the printed summary (caseworker, tribunal, employer) opens /verify/<code>. The server
re-computes everything from the database and says, check by check, whether it still matches.

Daily anchor
------------
anchor() stores one "root" per day: SHA-256 over every worker's chain head. The root is printed on each
claim summary shared that day, so every NGO copy is an outside witness: if the server's chain were
rewritten later, the root printed on paper would no longer match. With ANCHOR_TSA_URL set (for example
http://timestamp.digicert.com, a free public RFC 3161 service), each day's
root gets a timestamp token from that authority when the first case is shared (and `python proof.py anchor --stamp` also gets an RFC 3161 timestamp for the
root from that authority (only the 64-character root is sent: no names, no figures).

Tamper demo:  python proof.py tamper  (moves one sealed shift's finish time 2 h earlier, as an employer
erasing overtime would)  ->  the verify page turns red  ->  python proof.py restore.
"""
import base64
import hashlib
import json
import re
import secrets
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from flask import Blueprint, Response, jsonify, render_template, request

import config
import db
from common import get_db

proof_bp = Blueprint("proof", __name__)

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I
TAMPER_KEY = "tamper_demo"


def init(conn):
    """The tables live in db.SCHEMA; kept so callers on an old database still work."""
    db.init_db(conn)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def new_code():
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(12))
    return "-".join(raw[i:i + 4] for i in range(0, 12, 4))


def norm_code(code):
    raw = "".join(ch for ch in str(code or "").upper() if ch.isalnum())
    return "-".join(raw[i:i + 4] for i in range(0, len(raw), 4))


def case_fingerprint(row):
    """SHA-256 of the case as shared: who, which NGO, when, and the full case JSON."""
    r = db.row_dict(row)
    body = json.dumps({"id": r["id"], "worker_id": r["worker_id"], "ngo": r["ngo"],
                       "created_at": r["created_at"], "summary": r["summary"]},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return _sha(body)


def group(h, n=4, parts=8):
    return " ".join(h[i:i + n] for i in range(0, n * parts, n))


# --- anchors --------------------------------------------------------------------

def chain_heads(conn):
    rows = conn.execute(
        "SELECT worker_id, seal_seq, hash FROM shifts s WHERE hash IS NOT NULL AND seal_seq = "
        "(SELECT MAX(seal_seq) FROM shifts WHERE worker_id=s.worker_id AND hash IS NOT NULL) ORDER BY worker_id")
    return {str(r["worker_id"]): [r["seal_seq"], r["hash"]] for r in rows}


def root_of(heads):
    return _sha(json.dumps(heads, sort_keys=True, separators=(",", ":")))


def anchor(conn, stamp=False):
    """Today's anchor (a new one whenever the chain heads moved since the last). Returns the row as a dict."""
    heads = chain_heads(conn)
    root = root_of(heads)
    last = conn.execute("SELECT * FROM anchors ORDER BY id DESC LIMIT 1").fetchone()
    if last and last["root"] == root:
        row = db.row_dict(last)
    else:
        now = db.now()
        cur = conn.execute("INSERT INTO anchors (day, root, heads_json, created_at) VALUES (?, ?, ?, ?)",
                           (now.strftime("%Y-%m-%d"), root, json.dumps(heads), db.iso(now)))
        row = db.row_dict(conn.execute("SELECT * FROM anchors WHERE id=?", (cur.lastrowid,)).fetchone())
    if stamp and not row.get("tsa_token"):
        got = tsa_stamp(root)
        if got:
            conn.execute("UPDATE anchors SET tsa=?, tsa_token=?, tsa_time=? WHERE id=?",
                         (got["tsa"], got["token"], got["time"], row["id"]))
            row.update(tsa=got["tsa"], tsa_token=got["token"], tsa_time=got["time"])
    conn.commit()
    return row


def tsa_stamp(root_hex, url=None):
    """RFC 3161 timestamp for the root from ANCHOR_TSA_URL (needs the openssl command). None on any failure."""
    url = url or getattr(config, "ANCHOR_TSA_URL", "")
    if not url:
        return None
    try:
        with tempfile.TemporaryDirectory() as d:
            q, r = Path(d, "q.tsq"), Path(d, "r.tsr")
            subprocess.run(["openssl", "ts", "-query", "-digest", root_hex, "-sha256", "-cert", "-out", str(q)],
                           check=True, capture_output=True, timeout=10)
            req = urllib.request.Request(url, data=q.read_bytes(),
                                         headers={"Content-Type": "application/timestamp-query"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                r.write_bytes(resp.read())
            text = subprocess.run(["openssl", "ts", "-reply", "-in", str(r), "-text"], check=True,
                                  capture_output=True, text=True, timeout=10).stdout
            lines = text.splitlines()
            at = next((i for i, ln in enumerate(lines) if ln.strip().startswith("Message data")), None)
            got = ""
            if at is not None:
                for ln in lines[at + 1:at + 4]:   # "0000 - aa bb ...-cc dd   ascii" rows
                    hexpart = ln.split(" - ", 1)[1][:48] if " - " in ln else ""
                    got += re.sub(r"[^0-9a-fA-F]", "", hexpart)
            if "Granted" not in text or got.lower() != root_hex.lower():
                return None
            when = next((ln.split(":", 1)[1].strip() for ln in lines if ln.startswith("Time stamp:")), None)
            return {"tsa": url.split("/")[2], "token": base64.b64encode(r.read_bytes()).decode(), "time": when}
    except Exception as e:  # noqa: BLE001  the anchor still stands on the printed copies
        print("[saksi] timestamp failed:", e)
        return None


def check_anchor(conn, a):
    """Every chain head the anchor recorded must still be in its chain, with the same hash."""
    heads = json.loads(a["heads_json"])
    if root_of(heads) != a["root"]:
        return False, "the stored anchor does not match its own root"
    for wid, (seq, h) in heads.items():
        row = conn.execute("SELECT hash FROM shifts WHERE worker_id=? AND seal_seq=?", (int(wid), seq)).fetchone()
        if row is None or row["hash"] != h:
            return False, "a shift recorded in this anchor was changed or removed"
    return True, None


# --- case seals ----------------------------------------------------------------------

def seal_case(conn, case_id):
    row = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
    head = conn.execute("SELECT seal_seq, hash FROM shifts WHERE worker_id=? AND hash IS NOT NULL "
                        "ORDER BY seal_seq DESC LIMIT 1", (row["worker_id"],)).fetchone()
    a = anchor(conn, stamp=bool(getattr(config, "ANCHOR_TSA_URL", "")))
    code = new_code()
    while conn.execute("SELECT 1 FROM case_seals WHERE code=?", (code,)).fetchone():
        code = new_code()
    conn.execute("INSERT INTO case_seals (case_id, code, case_sha256, head_seq, head_hash, anchor_id, created_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (case_id, code, case_fingerprint(row), head["seal_seq"] if head else None,
                  head["hash"] if head else None, a["id"], db.iso(db.now())))
    return seal_of(conn, case_id)


def seal_of(conn, case_id):
    s = conn.execute("SELECT * FROM case_seals WHERE case_id=?", (case_id,)).fetchone()
    if s is None:
        return None
    s = db.row_dict(s)
    a = conn.execute("SELECT * FROM anchors WHERE id=?", (s["anchor_id"],)).fetchone()
    s["anchor"] = {k: a[k] for k in ("day", "root", "tsa", "tsa_time")} if a else None
    return s


def verify_case(conn, code):
    """The checks the public page shows. Never returns names or figures beyond what the page prints."""
    s = conn.execute("SELECT * FROM case_seals WHERE code=?", (norm_code(code),)).fetchone()
    if s is None:
        return {"found": False}
    row = conn.execute("SELECT * FROM cases WHERE id=?", (s["case_id"],)).fetchone()
    base = {"found": True, "code": s["code"], "case_id": s["case_id"], "ngo": row["ngo"],
            "kind": "pack" if row["ngo"] == "SELF" else "case",  # an evidence pack the worker keeps (evidence_pack.py)
            "shared_at": row["created_at"], "fingerprint": group(s["case_sha256"])}
    if row["status"] == "withdrawn":
        return dict(base, status="withdrawn")
    case = json.loads(row["summary"] or "{}")
    timeline = case.get("timeline") or []
    checks = []

    same = case_fingerprint(row) == s["case_sha256"]
    checks.append({"ok": same, "label": "Case file unchanged since it was shared",
                   "detail": None if same else "the amounts or shifts in the stored case differ from the sealed copy"})

    broken = []
    for t in timeline:
        r = conn.execute("SELECT * FROM shifts WHERE id=?", (t.get("shift_id"),)).fetchone()
        if r is None:
            broken.append({"date": t.get("date"), "problem": "shift removed"})
        elif r["hash"] != t.get("hash") or db.compute_hash(r["prev_hash"] or "", db.row_dict(r)) != r["hash"]:
            broken.append({"date": t.get("date"), "problem": "times or details changed after sealing"})
    checks.append({"ok": not broken, "label": f"All {len(timeline)} shifts in the case are still exactly as sealed",
                   "detail": f"{len(broken)} shift(s) changed" if broken else None})

    chain = db.verify_chain(conn, row["worker_id"])
    checks.append({"ok": chain["ok"], "label": f"Worker's hash chain unbroken ({chain['checked']} sealed shifts)",
                   "detail": None if chain["ok"] else f"{len(chain['broken'])} link(s) broken"})
    for b in chain["broken"]:
        date = (b.get("start") or "")[:10]
        if not any(x["date"] == date for x in broken):
            broken.append({"date": date, "problem": "; ".join(b.get("problems", [])) or "chain link broken"})

    if s["head_seq"] is not None:
        h = conn.execute("SELECT hash FROM shifts WHERE worker_id=? AND seal_seq=?",
                         (row["worker_id"], s["head_seq"])).fetchone()
        ok = h is not None and h["hash"] == s["head_hash"]
        checks.append({"ok": ok, "label": "Newest shift at sharing time is still in place",
                       "detail": None if ok else "the chain was rewritten after the case was shared"})

    a = conn.execute("SELECT * FROM anchors WHERE id=?", (s["anchor_id"],)).fetchone()
    if a is not None:
        ok, why = check_anchor(conn, a)
        label = f"Matches the daily fingerprint of {a['day']} printed on shared copies"
        if a["tsa_time"]:
            label += f" (timestamped by {a['tsa']} at {a['tsa_time']})"
        checks.append({"ok": ok, "label": label, "detail": why, "root": group(a["root"]),
                       "token": bool(a["tsa_token"])})

    ok = all(c["ok"] for c in checks)
    period = case.get("period")
    return dict(base, status="intact" if ok else "broken", checks=checks, broken=broken, period=period,
                shifts=len(timeline), worker_initials=_initials((case.get("worker") or {}).get("name")))


def _initials(name):
    return ". ".join(p[0].upper() for p in str(name or "").split() if p) + "." if name else "—"


def log_access(conn, case_id, who, action):
    """Record that a caseworker (or the public verify page) opened a case."""
    if who is None:
        staff_id, label = None, "Someone with the verify code"
    elif who.get("kind") == "staff":
        r = who["row"]
        staff_id, label = r["id"], f"{r.get('name')} ({r.get('org') or r.get('role')})"
    else:
        return  # the worker opening their own case is not logged
    conn.execute("INSERT INTO case_access (case_id, staff_id, who, action, at) VALUES (?, ?, ?, ?, ?)",
                 (case_id, staff_id, label, action, db.iso(db.now())))
    conn.commit()


def access_log(conn, case_id):
    return [db.row_dict(r) for r in conn.execute(
        "SELECT who, action, at, staff_id IS NOT NULL AS staff FROM case_access WHERE case_id=? ORDER BY id DESC LIMIT 200", (case_id,))]


# --- routes (public) --------------------------------------------------------------------

@proof_bp.get("/verify")
def verify_form():
    code = request.args.get("code")
    result = verify_case(get_db(), code) if code else None
    if result and result.get("found"):
        log_access(get_db(), result["case_id"], None, "verified")
    return render_template("verify.html", r=result, code=norm_code(code) if code else "")


@proof_bp.get("/verify/<code>")
def verify_page(code):
    result = verify_case(get_db(), code)
    if result.get("found"):
        log_access(get_db(), result["case_id"], None, "verified")
    return render_template("verify.html", r=result, code=norm_code(code)), (200 if result.get("found") else 404)


@proof_bp.get("/verify/<code>/timestamp.tsr")
def verify_timestamp(code):
    """The RFC 3161 token for the case's daily fingerprint: check it with
    openssl ts -verify -digest <root> -in timestamp.tsr -CAfile <the authority's certificates>."""
    conn = get_db()
    s = conn.execute("SELECT a.tsa_token FROM case_seals s JOIN anchors a ON a.id=s.anchor_id WHERE s.code=?",
                     (norm_code(code),)).fetchone()
    if s is None or not s["tsa_token"]:
        return jsonify(error="not_found", message="no timestamp for this record"), 404
    return Response(base64.b64decode(s["tsa_token"]), mimetype="application/timestamp-reply",
                    headers={"Content-Disposition": "attachment; filename=saksi-anchor.tsr"})


@proof_bp.get("/api/verify/<code>")
def verify_api(code):
    result = verify_case(get_db(), code)
    return jsonify(result), (200 if result.get("found") else 404)


# --- command line: anchor, tamper demo ---------------------------------------------------

def _worker_for_demo(conn, worker_id=None):
    if worker_id:
        return worker_id
    r = conn.execute("SELECT worker_id FROM cases ORDER BY id DESC LIMIT 1").fetchone()
    return r["worker_id"] if r else 3  # Rahim


def tamper(conn, worker_id=None):
    """Move one sealed shift's finish 2 hours earlier straight in the database (no API, no re-seal)."""
    if db.get_meta(conn, TAMPER_KEY):
        return json.loads(db.get_meta(conn, TAMPER_KEY))
    wid = _worker_for_demo(conn, worker_id)
    r = conn.execute("SELECT id, start, end FROM shifts WHERE worker_id=? AND hash IS NOT NULL AND end IS NOT NULL "
                     "AND (julianday(end)-julianday(start))*24 > 10 ORDER BY start DESC LIMIT 1", (wid,)).fetchone() \
        or conn.execute("SELECT id, start, end FROM shifts WHERE worker_id=? AND hash IS NOT NULL AND end IS NOT NULL "
                        "ORDER BY start DESC LIMIT 1", (wid,)).fetchone()
    if r is None:
        raise SystemExit("no sealed shift to change")
    new_end = db.iso(db.parse_time(r["end"]) - __import__("datetime").timedelta(hours=2))
    info = {"shift_id": r["id"], "end": r["end"], "new_end": new_end}
    conn.execute("UPDATE shifts SET end=? WHERE id=?", (new_end, r["id"]))
    db.set_meta(conn, TAMPER_KEY, json.dumps(info))
    conn.commit()
    return info


def restore(conn):
    info = db.get_meta(conn, TAMPER_KEY)
    if not info:
        return None
    info = json.loads(info)
    conn.execute("UPDATE shifts SET end=? WHERE id=?", (info["end"], info["shift_id"]))
    conn.execute("DELETE FROM meta WHERE key=?", (TAMPER_KEY,))
    conn.commit()
    return info


def main(argv):
    conn = db.connect()
    db.init_db(conn)
    cmd = argv[1] if len(argv) > 1 else "help"
    if cmd == "anchor":
        a = anchor(conn, stamp="--stamp" in argv)
        print(f"anchor {a['day']}  root {a['root']}" + (f"  stamped by {a['tsa']} at {a['tsa_time']}"
                                                         if a.get("tsa_time") else ""))
    elif cmd == "tamper":
        i = tamper(conn, int(argv[2]) if len(argv) > 2 else None)
        print(f"Changed shift {i['shift_id']}: finish {i['end'][11:]} -> {i['new_end'][11:]} on {i['end'][:10]}. "
              "Refresh the verify page: it now shows the break. Undo: python proof.py restore")
    elif cmd == "restore":
        i = restore(conn)
        print(f"Restored shift {i['shift_id']} finish to {i['end']}." if i else "Nothing to restore.")
    elif cmd == "codes":
        for r in conn.execute("SELECT s.case_id, s.code, c.ngo, c.status FROM case_seals s JOIN cases c "
                              "ON c.id=s.case_id ORDER BY s.case_id"):
            print(f"case {r['case_id']}  {r['code']}  {r['ngo']}  {r['status']}  -> /verify/{r['code']}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv)
