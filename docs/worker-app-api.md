# Worker app ↔ back end: what Alif needs from Yisan

The phone app (static/) calls these routes. Every shape below is also a file in `static/mock/`,
which is the contract the app is built against. Run `python app.py --fake-api` to see each route
answered from those files. **Bold** items are not in the worker brief yet, so please confirm or
tell Alif the name you used.

Target: app switches to the real API by **Tue 8 Dec midday SGT**.

## 1. Hosting

- Serve the app from the same Flask app: keep the routes `/` (static/index.html), `/sw.js` and
  `/manifest.webmanifest` from today's `app.py`, and `static/` as it is. Same origin means no CORS.
- If the API runs somewhere else instead, allow CORS from the app's origin for GET/POST with
  `Content-Type: application/json` and multipart.
- HTTPS for the phone demo (camera is fine on HTTP, location is not). A tunnel (cloudflared/ngrok)
  to the laptop is enough.

## 2. Routes

| Route | App sends | App expects back | Mock file |
|---|---|---|---|
| `POST /api/shifts/checkin` | multipart: `worker_id`, `selfie` (jpg), `lat`, `lng` (absent if location blocked), **`taken_at`** (`YYYY-MM-DDTHH:MM`, set when a check-in was made offline) | Shift + **`on_site`** (bool or null), **`distance_m`** | checkin.json |
| `POST /api/shifts/{id}/checkout` | JSON: `end`, **`set_by_worker`** (bool) | sealed Shift + **`end_set_by`** (`device`/`worker`), **`hash`** | checkout.json |
| `GET /api/workers/{id}/shifts?month=YYYY-MM` | | list of Shifts | shifts.json |
| `POST /api/shifts/{id}/voice` | multipart: `audio` (webm), `language` (`bn`, `ta`, `my`, `zh`, `en`) | `{text, english, facts: {start, end, break_min, issue}}` | voice.json |
| `POST /api/payslips` | multipart: `photo` (jpg), `month` | `{payslip_id, month, figures: [{key, label, value, confidence, unit}], missing, check}` | payslip.json |
| **`POST /api/payslips/{id}/check`** | JSON: `{figures}` after the worker edits | Pay check result | payslip.json `check` |
| `POST /api/cases` | JSON: `worker_id`, `ngo` (`TWC2`/`MWC`), **`shared`** (list of `shifts`, `voice_notes`, `payslips`, `pay_check`) | `{case_id, ngo, status, created}` | case.json |
| **`GET /api/workers/{id}`** | | `{id, name, site: {name, lat, lng, radius_m}}` | worker.json |
| **`GET /api/workers/{id}/case-summary`** | | totals for the Share screen (`months`, `total_owed`, OT and rest-day amounts, counts) | summary.json |
| `POST /api/shifts/{id}/coworker`, `POST /api/disputes/{id}/reply` | (Day 3 screens) | `{ok: true}` | |

## 3. Values the app relies on

- Shift `status`: **`pending`, `confirmed`, `no_response`, `disputed`** (and `open` while on shift).
  Disputed shifts carry **`manager_end`** and **`manager_report`**; rest days carry **`rest_day: true`**.
- Times are local Singapore time, `YYYY-MM-DDTHH:MM`, no time zone suffix.
- Payslip figure keys: `basic_pay`, `ot_hours`, `ot_pay`, `rest_days_worked`, `rest_day_pay`,
  `deductions`, `net_pay`. Unread values are `null` and listed in `missing`.
- Pay check `items[].type`: `ot_underpaid`, `rest_day_unpaid` (others show their raw name).
  `flags`: `ot_cap_exceeded`, `over_12h_day`.
- Seeded demo data: worker 3 = Rahim Uddin; the 3 Dec shift must be `no_response`.

## 4. Errors

Return JSON `{"error": "<code>", "message": "..."}` with a 4xx/5xx status. Codes the app shows
its own screen for: `photo_unclear` (check-in selfie), `photo_unreadable` (payslip). Anything else
shows a generic error with the message.

AI routes (voice, payslip) may take up to ~30 s; the app waits 60 s before showing "taking too long".

## 5. Switching over

Tap the pill in the top-right corner of the app → **Live + mock**. Routes that exist are used;
routes that return 404 fall back to mock and are listed there, so each route can be switched as
soon as it lands. **Live** uses only the real API. URL shortcuts: `?source=live`, `?source=mixed`,
`?source=mock`, and `?api=https://...` for an API on another address.
