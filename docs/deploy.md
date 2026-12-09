# Free 24/7 copy on Render

The demo Mac runs Saksi with Ollama (saksi-reader) and Apple's own text reader. The cloud copy has neither, so it
runs with `AI_BACKEND=gemini` and `MAC_OCR=false`: Gemini reads payslip photos and voice notes. Tested 9 Dec 2026
with the same settings on gunicorn: sample payslip read in about 3 s, Rahim owed $360.14 (Nov) / $1,720.26 (case).

- Plan: Render Free web service (no card). It stops after 15 minutes without a visit; `cloud.py` visits
  `RENDER_EXTERNAL_URL/api/health` every 10 minutes so it stays awake (750 free hours a month covers one service).
- Data: the free disk is wiped on every restart or deploy, so the start command runs `python seed.py` first. Every
  restart gives fresh demo data (company SBPL, SMS code 123456, Rahim E10427, Site Manager D00001, Site
  Supervisors M00012-M00016; staff password `saksi-demo` for manager, director, twc2, mwc).
- Settings are in `render.yaml`. The one secret, `GEMINI_API_KEY`, is typed into Render's Environment page, never
  committed.

## Set up (once)
1. render.com -> Get started -> sign up (GitHub or email; no card).
2. New -> Web Service -> "Public Git Repository": `https://github.com/Vyngamer/salaryledger`, branch `main`.
3. Name `saksi`, Region Singapore, Language Python 3, Instance type Free.
   Build command: `pip install -r requirements.txt gunicorn`
   Start command: `python seed.py && gunicorn app:app -w 1 --threads 8 -t 120 -b 0.0.0.0:$PORT`
4. Environment variables: `PYTHON_VERSION=3.14`, `AI_BACKEND=gemini`, `MAC_OCR=false`, `DEMO_FALLBACK=true`,
   `SMS_DEMO_CODE=123456`, `STAFF_DEMO_PASSWORD=saksi-demo`, `AI_TIMEOUT=35`, `AI_BUDGET=60`, `GEMINI_API_KEY=...`
5. Advanced -> Health check path `/api/health`. Deploy.

A public-URL service does not redeploy on push: press "Manual Deploy -> Deploy latest commit" after pushing.
