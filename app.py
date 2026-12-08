"""Saksi worker app: serves the PWA from static/.

Yisan's back end owns this file from now on. When it is replaced, keep the
three routes below ("/", "/sw.js", "/manifest.webmanifest") so the phone app
keeps working, and serve static/ as it is.

Run:
    python app.py              # http://localhost:5000  (geolocation works on localhost)
    python app.py --https      # https://<your-LAN-IP>:5000 with a self-signed cert
    python app.py --fake-api   # also answer the real /api/... routes from static/mock/,
                               # to test the app's live mode before the real API is up
"""
import json
import math
import os
import sys
from datetime import datetime, timedelta

from flask import Flask, abort, jsonify, request, send_from_directory

app = Flask(__name__, static_folder="static", static_url_path="/static")


@app.route("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


# The service worker must be served from the root so it can control "/".
@app.route("/sw.js")
def service_worker():
    resp = send_from_directory(app.static_folder, "sw.js")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/manifest.webmanifest")
def manifest():
    return send_from_directory(
        app.static_folder, "manifest.webmanifest", mimetype="application/manifest+json"
    )


def add_fake_api(app):
    """The worker app's API contract, answered from static/mock/. Not the real back end."""
    mock_dir = os.path.join(app.static_folder, "mock")

    def mock(name):
        with open(os.path.join(mock_dir, name + ".json"), encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data.pop("_note", None)
        return data

    def now():
        return datetime.now().strftime("%Y-%m-%dT%H:%M")

    def need(*fields, files=()):
        missing = [f for f in fields if not request.form.get(f) and not (request.is_json and request.json.get(f))]
        missing += [f for f in files if f not in request.files]
        if missing:
            abort(400, description="missing: " + ", ".join(missing))

    @app.errorhandler(400)
    def bad_request(e):
        return jsonify(error="bad_request", message=e.description), 400

    @app.get("/api/workers/<int:wid>")
    def worker(wid):
        return mock("worker")

    @app.get("/api/workers/<int:wid>/shifts")
    def shifts(wid):
        month = request.args.get("month") or abort(400, description="missing: month")
        return jsonify(mock("shifts").get(month, []))

    @app.post("/api/shifts/checkin")
    def checkin():
        need("worker_id", files=("selfie",))
        s = mock("checkin")
        s["start"] = request.form.get("taken_at") or now()
        lat, lng = request.form.get("lat"), request.form.get("lng")
        if lat and lng:
            site = mock("worker")["site"]
            dlat, dlng = math.radians(float(lat) - site["lat"]), math.radians(float(lng) - site["lng"])
            h = math.sin(dlat / 2) ** 2 + math.cos(math.radians(site["lat"])) * math.cos(math.radians(float(lat))) * math.sin(dlng / 2) ** 2
            s["distance_m"] = round(2 * 6371000 * math.asin(math.sqrt(h)))
            s["on_site"] = s["distance_m"] <= site["radius_m"]
        else:
            s["distance_m"], s["on_site"] = None, None
        return s

    @app.post("/api/shifts/<int:sid>/checkout")
    def checkout(sid):
        # JSON, or multipart when a check-out selfie is sent (GUESS, see docs/worker-app-api.md)
        body = request.get_json(silent=True) or request.form
        if not body.get("end"):
            abort(400, description="missing: end")
        s = mock("checkout")
        by_worker = str(body.get("set_by_worker")).lower() in ("true", "1")
        s.update(id=sid, end=body["end"], end_set_by="worker" if by_worker else "device", reason=body.get("reason"))
        return s

    @app.post("/api/shifts/<int:sid>/voice")
    def voice(sid):
        need("language", files=("audio",))
        return mock("voice")

    @app.post("/api/payslips")
    def payslip():
        need("month", files=("photo",))
        p = mock("payslip")["owed"]
        p["month"] = p["check"]["month"] = request.form["month"]
        return p

    @app.post("/api/payslips/<int:pid>/check")
    def recheck(pid):
        need("figures")
        # Same sum as the mock in api.js: owed = Saksi record total - what the payslip says was paid.
        c = dict(mock("payslip")["owed"]["check"])
        v = {f["key"]: f.get("value") or 0 for f in request.get_json()["figures"]}
        paid = v.get("total_paid") or (v.get("basic_pay", 0) + v.get("ot_pay", 0) + v.get("allowances", 0) - v.get("deductions", 0))
        c["owed"] = round(max(0, c["record"]["total"] - paid), 2)
        c["status"] = "short" if c["owed"] > 0.009 else "paid_right"
        return c

    @app.get("/api/workers/<int:wid>/payslips")
    def payslip_history(wid):
        return jsonify(mock("payslip")["history"])

    @app.post("/api/payslips/<int:pid>/raise")
    def raise_payslip(pid):
        need("to", "message")
        due = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
        return {"status": "waiting", "sent_at": now(), "reply_due": due}

    @app.get("/api/workers/<int:wid>/case-summary")
    def case_summary(wid):
        return mock("summary")

    @app.post("/api/cases")
    def cases():
        need("worker_id", "ngo")
        c = mock("case")
        c.update(ngo=request.json["ngo"], shared=request.json.get("shared", []), created=now())
        return c

    @app.post("/api/shifts/<int:sid>/coworker")
    @app.post("/api/disputes/<int:did>/reply")
    def ok(**_):
        return {"ok": True}


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    if "--fake-api" in sys.argv:
        add_fake_api(app)
        print(" * Fake API on: /api/... answers from static/mock/")
    if "--https" in sys.argv:
        # Needs: pip install cryptography. The phone will warn about the certificate once.
        app.run(host="0.0.0.0", port=port, ssl_context="adhoc", debug=True)
    else:
        app.run(host="0.0.0.0", port=port, debug=True)
