"""Running on a free cloud host (Render) instead of the demo Mac.

Render's free plan stops a web service after 15 minutes without a request and takes about a minute to
start again. keep_awake() asks the app's own public address for /api/health every 10 minutes, so judges
never wait. The request goes out through Render's front door, so it counts as a visit.
It runs only when KEEP_ALIVE_URL is set, or on Render (RENDER_EXTERNAL_URL), and KEEP_ALIVE is not false.
"""
import os
import threading
import time
import urllib.request

_started = False


def keep_awake():
    global _started
    url = (os.environ.get("KEEP_ALIVE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    if _started or not url or os.environ.get("KEEP_ALIVE", "true").lower() == "false":
        return
    _started = True
    every = max(60, int(os.environ.get("KEEP_ALIVE_SECONDS", "600")))

    def loop():
        while True:
            time.sleep(every)
            try:
                urllib.request.urlopen(url + "/api/health", timeout=30).read()
            except Exception as e:  # noqa: BLE001  the next ping tries again
                print("keep_awake:", e, flush=True)

    threading.Thread(target=loop, daemon=True, name="keep_awake").start()
