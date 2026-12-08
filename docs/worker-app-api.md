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
| `POST /api/shifts/{id}/checkout` | JSON: `end`, **`set_by_worker`** (bool), **`reason`** (`battery`/`no_signal`/`forgot`/`company_transport`/`other`, when the worker adds the finish time), **`note`**, `lat`, `lng`. **Multipart** with the same fields plus **`selfie`** when checking out at the site (GUESS, new 8 Dec) | sealed Shift + **`end_set_by`** (`device`/`worker`), `reason`, **`hash`** | checkout.json |
| `GET /api/workers/{id}/shifts?month=YYYY-MM` | | list of Shifts | shifts.json |
| `POST /api/shifts/{id}/voice` | multipart: `audio` (webm), `language` (`bn`, `ta`, `my`, `zh`, `en`) | `{text, english, facts: {start, end, break_min, issue}}` | voice.json |
| `POST /api/payslips` | multipart: `photo` (jpg, **or a PDF in the same field**, GUESS), `month` | `{payslip_id, month, **employer**, figures: [{key, label, value, confidence, unit}], missing, check}`. **`check.status`** (`short`/`paid_right`), `check.owed`, **`check.record`** = what Saksi's record says the payslip should show: `{basic_pay, ot_hours, ot_pay, rest_day_pay, allowances, deductions, total, shifts, hourly, ot_rate}` (GUESS, new 8 Dec) | payslip.json `owed` / `correct` |
| **`POST /api/payslips/{id}/check`** | JSON: `{figures}` with a misread line set to null ("not shown"); typed numbers are refused (`400 figures_from_photo`) | Same `check` shape, recomputed | payslip.json `check` |
| **`GET /api/workers/{id}/payslips`** | | Past checks: `[{month, status, owed}]` (GUESS, new 8 Dec) | payslip.json `history` |
| **`POST /api/payslips/{id}/raise`** | JSON `{to: "director"/"caseworker", ngo (TWC2/MWC when caseworker), month, owed, message, attachments: ["payslip","shifts","breakdown"], lang}`; **multipart** with the same fields plus `voice` (audio) when the worker records a voice note. The server knows who the project director is and sends it (GUESS, new 8 Dec) | `{status: "waiting", sent_at, reply_due}` (`reply_due` = `YYYY-MM-DD`, 7 days) | |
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

**New sign-up by staff list (design of 8 Dec, all GUESSES).** A worker or manager now signs up with the
company code (4 letters) and employee number from the company's staff list. The SMS code goes to the phone
number on that list, not a number the person types. The role (worker / manager / project director) comes from the list.

| Route | App sends | App expects back | Errors the app handles |
|---|---|---|---|
| **`POST /api/auth/staff-lookup`** | JSON: `company_code`, `employee_no` | `{found: true, role: "worker"/"manager"/"boss", name_masked, company, company_short, site, phone_last4}` | 404 `not_found`, 404 `company_not_found` |
| **`POST /api/auth/sms/send`** | JSON: `{company_code, employee_no}` **instead of** `phone` | same as above | |
| **`POST /api/auth/sms/verify`** | JSON: `company_code`, `employee_no`, `code` | `{verify_token, me: {role, staff_id or worker_id, name, company, site, basic_monthly, hours_per_day, pay_day, days_per_week}}`; for a manager or boss also `token` | same as above |
| **`POST /api/auth/login`** | JSON: `verify_token`, `pin` (same person, new phone) | `{worker: {...profile}, token}` | |
| **`POST /api/workers`** | also `company_code`, `employee_no`, `verified` (false when "Register anyway" was used) | | |

Managers and the project director get **no PIN** in the app (guess). Fingerprint unlock is on the phone only
(WebAuthn); nothing goes to the server. "Register anyway" (not on the list) keeps the old phone sign-up and marks
records "not verified by employer". Mock staff: company `SBPL`, workers `E10427` (Rahim), `E10431`, `E10433`,
`E10440`, manager `M00012` (Tan Wei Ming), director `D00001`.

### Manager and project director screens (new 8 Dec, all GUESSES)

Vincent's dashboards may already cover these; the app has them too so the demo works on one phone. A manager sees
times, locations and selfies, never a worker's payslips.

| Route | App sends | App expects back |
|---|---|---|
| **`GET /api/team/summary?as=manager\|boss`** | | `{now, me: {name, title}, alert_count}` |
| **`GET /api/team/live`** | | `{now, site: {id, name, radius_m}, workers: [{id, name, shift_id, start, end, state: on_site/away/out/not_in, distance_m or distance_km, voice, selfie, normal_end, worked_min, end_set_by, day_pass}]}` (app refreshes every 20 s) |
| **`GET /api/team/alerts?as=manager\|boss`** | | `[{id, level: red/amber/grey, kind, worker_id, worker_name, shift_id, title, sub, action: open_record/help_out/confirm/open_worker/review, dispute_id, p}]`. **`p`** holds the values (`km`, `site`, `date`, `time`, `min`, `h`, `reason`, `mgr`, `n`) so the app writes the alert in the user's language; `title`/`sub` are the English fallback. Kinds: `away`, `over12`, `forgot`, `added`, `due`, `ot72`, `notin`, `dispute` |
| **`POST /api/team/alerts/{id}/dismiss`** | | `{ok}` |
| **`GET /api/team/workers/{id}`** | | `{site, ot_month, to_confirm}` |
| **`POST /api/shifts/{id}/manager-checkout`** | `{end, reason, note, spoke_to_worker}` | shift stays pending; worker sees "finish time added by your manager" |
| **`GET /api/team/to-confirm`** | | `[{shift_id, worker_id, name, start, end, worked_min, hours_left, tag, reason, lapsed, reported}]` (48 h, then the worker's record stands) |
| **`POST /api/shifts/{id}/confirm`** | | `{ok}` |
| **`POST /api/shifts/{id}/report`** | `{manager_end, report}` | opens a dispute the worker can reply to |
| **`GET /api/team/sites`** | | `{today, sites: [{id, name, address, lat, lng, shape: circle/polygon, radius_m, boundary: [[lat,lng]...], workers: [ids], passes: [{worker_id, date}]}], workers: [{id, name}]}` |
| **`POST /api/team/sites`**, **`PUT /api/team/sites/{id}`** | `{name, lat, lng, shape, radius_m, boundary, workers}` | the site |
| **`POST /api/team/sites/{id}/day-pass`** | `{worker_id, date}` | worker may check in there on that day only |
| **`GET /api/team/overview`** | | `{managers: [{id, name, site, workers, red, amber, on_site, to_confirm, no_reply, disputes}], workers_total, on_site, red, disputes, ngo_cases, open_dispute}` |
| **`GET /api/disputes`**, **`GET /api/disputes/{id}`** | | disputes with both times, evidence (check-out location, selfie, co-workers) |
| **`POST /api/disputes/{id}/decision`** | `{side: worker/manager, note}` | `{ok}`; both sides see it |

After sign-up every request sends `Authorization: Bearer <token>`. Guesses at limits: 3 tries per
code, 60 s before a new code, 5 wrong PINs on the lock screen before it asks for an SMS reset.
Mock mode: the SMS code is always `123456`.

## 3. Values the app relies on

- Shift `status`: **`pending`, `confirmed`, `no_response`, `disputed`** (and `open` while on shift).
  Disputed shifts carry **`manager_end`** and **`manager_report`**; rest days carry **`rest_day: true`**.
- Times are local Singapore time, `YYYY-MM-DDTHH:MM`, no time zone suffix.
- Payslip figure keys: `basic_pay`, `ot_hours`, `ot_pay`, `allowances`, `deductions`, `total_paid` (the payslip
  check screens compare these with `check.record`). Unread values are `null` and listed in `missing`; a
  `confidence` under 0.8 makes the app ask the worker to check that line.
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


## Check in / check out rules in the app (8 Dec design)

- Check-in and check-out only work **inside the site boundary**. GUESS: `GET /api/workers/{id}` returns
  `site.boundary` as a list of `[lat, lng]` corners (plus `site.address`, `site.lot`, `site.area`); without it the app
  uses `site.radius_m` around `site.lat/lng`. The server should still check `lat/lng` itself.
- Check-in sends `taken_at` = the time the worker tapped "Check in now"; the selfie is taken right after.
- Outside the site at check-out, or the next day after forgetting, the worker adds the finish time with a reason
  (`set_by_worker: true`); the shift shows "finish time added by you".
