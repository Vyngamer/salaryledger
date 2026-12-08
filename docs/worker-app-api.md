# Worker app ↔ back end: what Alif needs from Yisan

The phone app (static/) calls these routes. Every shape below is also a file in `static/mock/`,
which is the contract the app is built against. **Bold** items are not in the worker brief yet, so please confirm or
tell Alif the name you used.

## Answers (Yisan, 8 Dec): every route below is built

- **Accepted as written:** `taken_at`, `set_by_worker`, `language` (voice), `shared`, `POST /api/payslips/{id}/check`,
  `GET /api/workers/{id}`, `GET /api/workers/{id}/case-summary`, and all five sign-up routes, with the error codes listed
  (`wrong_code` + `tries_left`, `too_many_tries`, `code_expired`). Limits as guessed: 3 tries, 60 s, codes last 10 min.
- **Returned as written:** `on_site`, `distance_m`, `end_set_by`, `hash`, `manager_end`, `manager_report`, `rest_day`,
  `text`/`english`/`facts`, errors as `{"error", "message"}`; check-in with a shift already open is `409 already_checked_in`
  with `open_shift_id`; an unreadable payslip is `422 photo_unreadable`.
- **Payslip:** returned as written (`payslip_id`, `figures` list, `missing`), built by the back end from Saksi Reader's
  answer (`basic` → `basic_pay`, `net` → `net_pay`; one `confidence` for every figure that was read, 0 for unread ones).
  `POST /api/payslips/{id}/check` takes the `figures` list back as the app sends it.
- **Different names, converted in `static/js/api.js`:** shift status is `no_reply` (handover name) → `no_response`, and a shift
  with no end → `open`; the worker's site is flat (`site`, `site_lat`, `site_lng`, `site_radius_m`) → `site: {...}`; the pay check
  is the rules engine's (`owed_total`, `items[].kind`, `flags[].kind`) → `owed`, `items[].type`, `flags`; a case is `{id,
  created_at}` → `case_id` "SK-2026-0004", `created`. Statuses `decided` (shift) and `shared`/`filed`/`closed` (case) are new.
- **Payslip:** send `worker_id` too (the app does); without it the sign-in token is used.
- **Seed:** worker 3 = Rahim Uddin, phone 8000 0003; 3 Dec has no manager reply. No SMS provider: the code is `SMS_DEMO_CODE`
  (123456 in `.env.example`) and is printed in the server console. Signing up with a phone that already has a worker signs in
  to that worker (record kept, new PIN). The server stores a salted PBKDF2 hash of the PIN, never the PIN.
- **Not checked yet:** the `Authorization` token is issued and used to find the worker for payslips, but routes do not
  require it yet.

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

### Sign-up and PIN (new, all guesses)

The app signs a worker up with an SMS code, then a 4-digit PIN. The PIN opens the app on the phone
(checked on the phone against a hash, so it works offline); the server should store its own hash.

| Route | App sends | App expects back | Errors the app handles |
|---|---|---|---|
| **`POST /api/auth/sms/send`** | JSON: `phone` (8 digits, no +65) | `{resend_in: 60, tries: 3}` | `offline`, anything else as a message |
| **`POST /api/auth/sms/call`** | JSON: `phone` | `{ok: true}` (voice call reads the code) | |
| **`POST /api/auth/sms/verify`** | JSON: `phone`, `code` (6 digits) | `{verify_token}` | `wrong_code` with `tries_left`; `too_many_tries`; `code_expired` |
| **`POST /api/workers`** | JSON: `verify_token`, `name`, `phone` (`+65...`), `basic_monthly`, `hours_per_day`, `pay_day` (1–31), `days_per_week` (5, 5.5, 6), `language` (`bn`/`ta`/`my`/`zh`/`en`), `pin`, `company_code` (or null), `consent: true` | `{worker: {id, ...}, token}` | |
| **`POST /api/auth/pin-reset`** | JSON: `verify_token`, `pin` (after "forgot PIN" SMS check) | `{ok: true}` | |

After sign-up every request sends `Authorization: Bearer <token>`. Guesses at limits: 3 tries per
code, 60 s before a new code, 5 wrong PINs on the lock screen before it asks for an SMS reset.
Mock mode: the SMS code is always `123456`.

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
