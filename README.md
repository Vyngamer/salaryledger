# salaryledger (Saksi)

Saksi: the worker app (Alif), an installable phone web app (PWA) in plain HTML, CSS and JavaScript in `static/`,
served by the Flask back end (Yisan: `app.py`, `auth.py`, `db.py`, SQLite), which calls Saksi Reader
(Haaris: `ai/ai.py`) and the rules engine and case builder (Fahim: `rules.py`, `case_builder.py`, still placeholders).

## Run it

```bat
:: Windows; on macOS/Linux use  source env/bin/activate  and  cp
python -m venv env
env\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      :: then fill GEMINI_API_KEY and set AI_BACKEND=gemini until Saksi Reader runs;
                            :: DEMO_MODE=true runs without any AI, DEMO_FALLBACK=false shows AI errors while testing
python seed.py              :: demo data; run again before every rehearsal
python app.py               :: http://localhost:5000
python -m pytest -q tests   :: 34 back-end tests
```

First launch runs sign-up. To be the demo worker **Rahim Uddin**, sign up with phone **8000 0003**; the SMS
code is **123456** (no SMS provider is connected: `SMS_DEMO_CODE` in `.env`, and every code is also printed in
the server console). Any other number creates a new worker. Back-end details: [docs/backend.md](docs/backend.md).

Open http://localhost:5000 in Chrome and turn on the phone view in DevTools (Ctrl+Shift+M).
Camera and location work on `localhost`.

### On a real phone (needs HTTPS)

Phone browsers only allow location (and installing the app) over HTTPS. Two options:

1. **Self-signed, same Wi-Fi:** `python app.py --https`, then open `https://<your laptop's IP>:5000`
   on the phone (find the IP with `ipconfig`). Accept the certificate warning once.
   Windows may ask to let Python through the firewall: allow it on private networks.
2. **Tunnel, any network:** run `python app.py`, then `cloudflared tunnel --url http://localhost:5000`
   (or `ngrok http 5000`) and open the https link it prints. This is the better choice for the demo.

## Mock data and the real API

All API calls go through `static/js/api.js`. Tap the pill in the top-right corner to choose the data source:

- **Live** (default): only Yisan's API, with the real error shown when something fails. `api.js` turns the
  API's replies into the shapes the screens use (e.g. `no_reply` → `no_response`, the rules engine's pay check).
- **Mock data**: only `static/mock/*.json`. The same sheet picks each demo outcome (check-in verified /
  away / no internet / photo unclear; payslip owed / paid correctly / unreadable).
- **Live + mock**: Yisan's API; a route that returns 404 falls back to mock and is listed in the sheet.

URL shortcuts: `?source=mock|mixed|live`, and `?api=https://...` when the API is on another address.
After `python seed.py`, the phone notices on its next load (the server's `seed_id` changed) and forgets its
open shift, offline queue and shared case; a worker who no longer exists is sent back to sign-up.

What the app needs from the back end, route by route: [docs/worker-app-api.md](docs/worker-app-api.md).

## Today screen (Figma dashboard)

Home is the "7 · Dashboard" design: greeting, "Start today's shift", one card with the selfie frame (step 1),
an optional voice note (recorded with MediaRecorder, sent after check-in, then shown with its English translation)
and the on-site row (location checked once when the selfie is taken), then "Check in at 7:58 am". Below it:
hours this month, overtime out of 72h and confirmed days. The overtime tile is a rough guide (hours past the
worker's normal day, plus rest days); the rules engine decides real overtime. The EN / বাংলা pill turns the second
language on or off. The menu (☰) has Get help, Lock Saksi and Settings. On shift, the card shows the timer,
a voice note and Check out.

## Sign-up and PIN

First launch runs the sign-up from the Figma: choose language → your details (with the hourly rate preview) →
SMS code (wrong code shows red boxes and tries left; resend timer; "call me instead") → set PIN → confirm PIN
(mismatch shows "Start over with a new PIN") → before you start (who sees what, company code) → Home.
Labels show English with the chosen language underneath (`static/i18n/bn.json`, `ta.json`, `my.json`, `zh.json`; machine translations of the sign-up and check-in labels, each needs a native reader's check). After that the app opens on a PIN lock, with "Forgot your PIN?" going through an SMS code.
In mock mode the SMS code is `123456`. Settings → **Start sign-up again** clears the profile.

## Screens

| Screen | Route | States built |
|---|---|---|
| Home | `#home` | Off shift (big check-in), on shift (timer, big check-out), today, hours this month, saved check-ins waiting |
| Check-in | `#checkin` | Selfie (`capture="user"`), one-off location, then: verified on site, away from site, no internet (saved for later, time sealed), photo unclear, location blocked |
| My record | `#record` | Month list with badges: waiting for manager, confirmed, manager did not respond (seeded 3 Dec), disputed with manager report (4 Dec) |
| Payslip | `#payslip` | Photo, editable figures with confidence (low and unread highlighted), result: money owed, paid correctly, photo unreadable, no payslip |
| Share case | `#share` | Case total, choose TWC2 or MWC, choose what to share, confirm, sent with case number and status |

Simple check-out is on Home. The forgot-check-out flow, voice notes, dispute reply, co-worker confirm,
language switch and Bengali text come in Day 2 and Day 3. Screen text is already in `static/i18n/en.json`,
so Bengali is a new `bn.json` file.

Slow AI replies (v2 brief): voice and payslip calls wait up to 60 s. The payslip screen shows a spinner, a seconds counter and changing messages, and a "try again" screen if it times out. `API.voice()` and `static/mock/voice.json` (with `facts`) are ready for the Day 2 voice screen; `facts.end` can pre-fill the forgot-check-out time.

Fonts (Inter, Space Grotesk, Noto Sans Bengali) are served from `static/fonts/`, not Google, so the app looks right on the demo laptop with Wi-Fi off. Tamil, Myanmar and Chinese (Noto Sans SC, cut down to only the characters in zh.json) are there too. If you add Chinese text, download a new SC file from Google Fonts with text=&lt;all the Chinese characters&gt; and update fonts.css and sw.js.

AI wording follows handover v2: Saksi Reader (our model) reads payslips and voice notes, and plain code works out every dollar. The app only shows "Read by Saksi AI"; it never talks to Ollama or Gemini directly.

Offline: check-ins made without internet are kept in `localStorage` (with a small selfie) and sent when the
phone is back online. The service worker caches the app so it opens offline.

## Worker app ↔ back end

Every route in [docs/worker-app-api.md](docs/worker-app-api.md) is built; the answers to its bold guesses are
at the top of that file. Full API reference: [docs/backend.md](docs/backend.md).
