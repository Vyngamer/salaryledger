"""Saksi worker app: serves the PWA from static/.

Person B's real API will live in this same Flask app (or another one).
Until then the front end reads the mock JSON in static/mock/.

Run:
    python app.py            # http://localhost:5000  (geolocation works on localhost)
    python app.py --https    # https://<your-LAN-IP>:5000 with a self-signed cert,
                             # so a phone on the same Wi-Fi can use camera + location
"""
import os
import sys

from flask import Flask, send_from_directory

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


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    if "--https" in sys.argv:
        # Needs: pip install cryptography. The phone will warn about the
        # certificate once; accept it to continue.
        app.run(host="0.0.0.0", port=port, ssl_context="adhoc", debug=True)
    else:
        app.run(host="0.0.0.0", port=port, debug=True)
