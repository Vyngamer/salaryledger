# salaryledger (Saksi)

Saksi worker app: an installable phone web app (PWA) in plain HTML, CSS and JavaScript, served by Flask.
Day 1 build: Home, Check-in, My record, Payslip and Share case screens, running on mock data.

## Run it

```bash
pip install -r requirements.txt
python app.py            # http://localhost:5000
```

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

All API calls go through `static/js/api.js`. By default it reads `static/mock/*.json`.

- `?mock=0` on the URL switches to Yisan's (Person B) real API (same origin) and is remembered; `?mock=1` switches back.
- To point at B's API on another host: `localStorage.setItem("saksi.apiBase", "https://...")` in the console.
  B's API then needs CORS for this origin.
- In mock mode, tap the **Mock data** pill (top right) to pick each outcome for the demo:
  check-in verified / away from site / no internet / photo unclear, and payslip owed / paid correctly / unreadable.
  It also resets the phone's saved data.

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

Fonts (Inter, Space Grotesk, Noto Sans Bengali) are served from `static/fonts/`, not Google, so the app looks right on the demo laptop with Wi-Fi off. Tamil, Myanmar and Chinese fonts are not added yet.

AI wording follows handover v2: Saksi Reader (our model) reads payslips and voice notes, and plain code works out every dollar. The app only shows "Read by Saksi AI"; it never talks to Ollama or Gemini directly.

Offline: check-ins made without internet are kept in `localStorage` (with a small selfie) and sent when the
phone is back online. The service worker caches the app so it opens offline.

## Guesses to confirm with Yisan (Person B, back end)

These are marked `GUESS` in the code or `_note` in the mock files.

- Shift `status` values: `pending`, `confirmed`, `no_response`, `disputed` (plus `open` while on shift).
- Check-in response also has `on_site` and `distance_m`; check-in form sends `taken_at` so offline check-ins keep their real time.
- Check-out body: `{ "end": "...", "set_by_worker": true|false }`; sealed Shift adds `end_set_by` and `hash`.
- Disputed shifts carry `manager_end` and `manager_report`; rest days carry `rest_day: true`.
- Payslip response: `{ payslip_id, month, figures: [{ key, label, value|null, confidence, unit }], missing: [keys], check }` (v2 adds `missing`; its top-level place is a guess).
- Re-check after the worker edits figures: `POST /api/payslips/{id}/check` with `{ figures }` (not in the API list).
- `GET /api/workers/{id}` and `GET /api/workers/{id}/case-summary` (not in the API list).
- `POST /api/cases` body: `{ worker_id, ngo, shared: [...] }`.
- Worker id is fixed at 3 (Rahim) until there is sign-in. Site coordinates for Tuas Block C are approximate.
- "Photo unclear" uses a simple brightness check on the phone; the real check should come from the API.
