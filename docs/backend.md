# Saksi back end (Person B · Yisan)

Flask + SQLite, serving the worker app (`static/`) and the API (`/api`) from one address. Every setting comes from
`.env` (see `.env.example`). Built to the v2 handover (8 Dec 2026) and Alif's [worker-app-api.md](worker-app-api.md).
How to run it: [README](../README.md).

| File | What it is |
|---|---|
| `app.py` | Routes: worker app files, shifts, confirmations, disputes, payslips, cases. `python app.py --https` for a self-signed certificate. |
| `auth.py` | Sign-up, SMS code and PIN routes |
| `common.py` | Database handle per request, request bodies, `{error, message}` errors |
| `db.py` | Tables (older `saksi.db` files get new columns automatically), sealing, the 48-hour rule |
| `config.py` | Reads `.env` |
| `seed.py` | `python seed.py` resets the demo; `--full` gives the end state (November payslip checked, case shared with TWC2) |
| `ai/ai.py` | Haaris: Saksi Reader. Called as `ai.extract_payslip`, `ai.transcribe`, `ai.summarise_case` (`ai/__init__.py` also lets `import ai` call them directly). |
| `rules.py`, `case_builder.py`, `templates/claim_summary.html` | Fahim's part: the rules engine and case builder (tests in `tests/test_rules.py`): `check_pay(shifts, figures, basic)`, `build(worker, shifts, checks)`, Jinja vars `c`, `case`, `generated`. Pay settings (`NORMAL_DAY_HOURS`, `DAYS_PER_WEEK`, `WEEKLY_HOURS`, `OT_MULTIPLIER`, `PAY_TOLERANCE`) come from `.env`. |

The rules engine follows the handover formulas, so the demo numbers come out right: Rahim's November payslip → **$360.14**
owed; the Jul–Nov case → **$1,720.26** (160 h OT $1,258.74 + 6 rest days $461.52), **92%** evidence strength,
141 shifts. Engine `rules-v2` counts overtime past 8 h a day or 44 h a week and an extra day's pay for work on a
public holiday (`ph_unpaid`); `check_pay(shifts, figures, basic, before=db.week_before(...))`.

## AI (ai/ai.py)

- Settings (Haaris's notes, 8 Dec): `AI_BACKEND` (`gemini` until Saksi Reader is running), `SAKSI_URL`, `SAKSI_MODEL`,
  `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite` (new keys can no longer use gemini-2.5-flash), `AI_TIMEOUT`
  (seconds per request; each step retries once), `DEMO_MODE`, `DEMO_FALLBACK`. `ai.py` only reads the environment;
  `config.py` loads `.env` and passes these on normalised, including the model name, since `ai.py`'s own default is the old one.
- `DEMO_MODE=true`: every AI call returns `ai/demo_answers/` (no network, no Ollama). Otherwise Gemini reads the photo or
  audio, then Saksi Reader (`AI_BACKEND=saksi`, Ollama at `SAKSI_URL`) or Gemini (`AI_BACKEND=gemini`) understands it.
- When a call fails: with `DEMO_FALLBACK=true` (stage) a payslip read returns the saved answer; with `DEMO_FALLBACK=false`
  (testing) it returns nothing and the route answers `422 photo_unreadable`, so real errors show. A failed voice note always
  returns the saved answer. Every AI call is also wrapped in `try/except` in `app.py`: an unexpected error is logged and
  becomes `422 photo_unreadable`, `502 voice_failed`, or (for the case statement) the case builder's own statement.
- Payslip figures are stored exactly as `extract_payslip()` returns them (`month, basic, ot_hours, ot_pay, rest_days_worked,
  rest_day_pay, deductions, net, confidence, missing`) and returned as `figures_raw`. The routes also return the worker app's
  shape: `figures` = `[{key, label, value, confidence, unit}]` with `basic` → `basic_pay` and `net` → `net_pay`, `missing` in
  the app's keys, and `payslip_id`. `POST /payslips/{id}/check` takes that list back (or ai.py's keys).
- `POST /cases` asks `summarise_case()` for the caseworker statement, sending the case in the shape the model was trained on
  (`ai/make_dataset.py` `make_case()`: worker, period, shift counts, checks with `ot_underpaid` / `rest_day_unpaid` items and
  `ot_cap_exceeded` / `day_over_12h` flags). `ai.py` rejects any summary that quotes an amount not in the case.
- `ai/demo_answers/payslip.json` (Haaris) matches `sample_data/payslip_2026-11.png`, the photo used in the demo: 40 h overtime paid,
  $314.68, confidence 0.83, and "rest days worked" unread because that line is not on the payslip. A real Gemini read of the
  photo gives the same figures, so the result is about $360 owed whether the AI reads the photo or falls back.
- `rules.py`: a figure the AI could not read is **unknown, not zero**. Unread rest-day pay leaves rest days out of
  the amount owed and adds the flag `rest_day_pay_unread`; unread overtime hours and pay leave overtime out (`ot_pay_unread`).
  Once the worker types the figure in, the re-check counts it. A missing payslip (paid in cash) counts only `amount_paid`: anything above the basic is set against overtime, then rest-day pay. Overtime compares pay, not just hours: unpaid hours plus any shortfall in what the listed hours were paid (brief's example: 72 h, $420 paid → $146.43 owed); differences under one cent are payslip rounding.

## Seed data

| id | Who | Notes |
|---|---|---|
| worker 1 | Murugan Selvam, Tamil, phone 8000 0001 | Paid in cash, no payslip; case already shared with MWC (fills the inbox) |
| worker 2 | Karim Hossain, phone 8000 0002 | Rahim's co-worker, no shifts (use for live tests) |
| worker 3 | Rahim Uddin, Bengali, $1,000, Tuas Block C, phone **8000 0003** | 137 sealed shifts Jul–Nov 2026 (Nov: 3 days over 12 h, 1 `no_reply` on 6 Nov, 1 `disputed` with an open dispute on 19 Nov, voice notes on the long days) and 6 in December (3 Dec `no_reply`). Payslips Jul–Oct checked. |
| staff 1–4 | Manager, director, TWC2 caseworker, MWC caseworker | Sign in with usernames `manager`, `director`, `twc2`, `mwc` and `STAFF_DEMO_PASSWORD` |

All names, phone numbers and employers are sample data.

## Worker app ↔ back end

- The app is on the live API by default (`?source=mock` for mock data). `static/js/api.js` converts the replies listed in
  [worker-app-api.md](worker-app-api.md) "Answers".
- Every `python seed.py` writes a new `seed_id` (`GET /api/health`). On its next load a phone forgets its open shift, offline
  queue and shared case, and goes back to sign-up if its worker no longer exists. It also takes the server's open shift as the truth.
- No SMS provider is connected. Codes are printed in the server console; with `SMS_DEMO_CODE` set, that code works for every phone.

## Sign-in and who may see what (auth.py, guard.py)

Every `/api` route needs `Authorization: Bearer <token>`, except health, the SMS code routes, sign-up
(`POST /workers`), PIN reset and the two log-in routes. No token or a bad one → **401** `unauthorized`;
a token that may not use the route → **403** `forbidden`. A route with no rule in `guard.RULES` is refused,
and a test fails until it gets one. `AUTH_REQUIRED=false` turns all checks off (local testing only).

| Route | Body | Returns |
|---|---|---|
| POST `/auth/login` | `{"phone":"80000003","pin":"4826"}` | `{worker, token}`. Wrong PIN → 401 `wrong_pin` `{tries_left}`; 5 wrong in a row → 429 `locked` `{retry_in}` for 15 min (PIN reset clears it) |
| POST `/staff/login` | `{"username":"manager","password":"..."}` | `{staff, token, expires_at}` (12 h). Wrong → 401 `wrong_password` `{tries_left}`; 5 wrong → 429 `locked` |
| GET `/auth/me` | | `{kind:"worker", worker}` or `{kind:"staff", staff}` |
| POST `/auth/logout` | | `{ok}`; the token stops working |

- **Worker:** only their own record. `checkin`, `POST /payslips` and `POST /cases` take the worker from the token
  when `worker_id` is left out; another worker's id → 403. May confirm a co-worker's shift (same employer, not their own).
- **Manager / director:** shifts, disputes and workers of their own employer (`staff.org` = `workers.employer`);
  `GET /shifts`, `/disputes` and `/workers` are filtered to it. Only the **director** decides disputes. Never payslips or cases.
- **Caseworker:** only workers who shared a case with their NGO (`cases.ngo` = `staff.org`): those cases (status too),
  shifts and payslips. `GET /cases` is filtered to their NGO.
- **Claim summary page:** `GET /cases/{id}/export?token=<token>` (a browser tab cannot send a header).
- Not covered: `/uploads/...` files stay open (random 128-bit names); tokens are not rate-limited per IP.

## API (prefix `/api`)

Bodies are JSON **or** form fields; file uploads are `multipart/form-data`. Errors are `{"error": "<code>", "message": "...", "status": 4xx}`
(codes: `bad_request`, `not_found`, `conflict`, ... or a specific one such as `already_checked_in`, `photo_unreadable`, `wrong_code`). Times are Singapore local ISO, e.g. `2026-12-07T20:15`.

| Method | Route | Body / query | Returns |
|---|---|---|---|
| POST | `/auth/sms/send` | `{"phone": "81234567"}` | `{resend_in, tries}`; within 60 s the same code stays valid |
| POST | `/auth/sms/call` | `{phone}` | `{ok}` (`400 no_code` without a code) |
| POST | `/auth/sms/verify` | `{phone, code}` | `{verify_token}`; `400 wrong_code` + `tries_left`, `429 too_many_tries`, `400 code_expired` |
| POST | `/workers` | `{verify_token, name, phone, basic_monthly, hours_per_day, pay_day, days_per_week, language, pin, company_code, consent}` | `{worker, token, existing}`. A phone that already has a worker signs in to it (record kept, new PIN and language) |
| POST | `/auth/pin-reset` | `{verify_token, pin}` | `{ok}`; `404 no_worker` |
| GET | `/health` | | `ai_backend`, `demo_mode`, server time, `seed_id` (changes on every `seed.py`) |
| GET | `/workers`, `/workers/{id}` | | worker (detail adds `open_shift_id`, `site_radius_m`) |
| GET | `/staff` | | staff of the caller's own employer or NGO |
| POST | `/shifts/checkin` | `worker_id`, `lat`, `lng`, `selfie` (file), `taken_at` or `start` (optional: time taken offline; not in the future, at most 7 days old, not inside the last shift: `400 time_in_future` / `checkin_too_old` / `checkin_overlaps`; marked `start_set_by: offline` and sealed) | shift + `selfie_reused`, `on_site` (true/false/null), `distance_m`, `location_check` {`result`: on_site / not_at_usual_site / no_location / unknown_site}. `409 already_checked_in` + `open_shift_id` if a shift is already open (checked and inserted in one transaction, so simultaneous requests cannot open two) |
| POST | `/shifts/{id}/voice` | `audio` (file), `language` or `lang` (default: worker's) | `{text, english, facts, shift, transcript, audio_path}`; `502 voice_failed` if the AI gave nothing. Use `facts.end` to offer the end time. 409 once sealed |
| POST | `/shifts/{id}/checkout` | `end` (optional), `set_by_worker` (bool) or `end_source` = `live` \| `set_by_worker`, `lat`, `lng`, `break_min` | sealed shift with `end_set_by` (+ `on_site`, `location_check`). `end` may equal `start` (the app records whole minutes), not be before it, not be in the future (`400 time_in_future`), and a shift is at most 24 h. A live check-out (`set_by_worker` false) more than 15 min old gets the server's time |
| GET | `/shifts/{id}` | | shift |
| GET | `/workers/{id}/shifts?month=YYYY-MM` | | shifts (48-hour rule applied first; each ended shift has `confirm_by`) |
| GET | `/workers/{id}/timesheet?month=YYYY-MM` (`&format=csv`) | | the worker's month as a printable page (Print → Save as PDF) or a CSV: every shift with times, hours, OT, location check, manager status and seal, the pay check if a payslip was checked, and whether the chain still verifies. Worker only (it shows pay). `400` bad month (`timesheet.py`, `templates/timesheet.html`) |
| GET | `/workers/{id}/verify` | | `{ok, checked, broken:[{shift_id, problems}], head}` |
| GET | `/shifts?date=YYYY-MM-DD&status=&site=&open=1` | | manager dashboard: shifts for a day, with `worker_name` |
| POST | `/shifts/{id}/confirm` | `{"decision":"confirm"}` or `{"decision":"report","report":"...","end":"optional"}` | confirm → shift; report → `{shift, dispute_id}`. A report on an open shift ends it (`end_source: manager`). More than 48 h after the shift ended → `409 confirm_window_closed` `{confirm_by}` |
| POST | `/shifts/{id}/coworker` | `{"decision":"confirm"\|"deny","end":"optional"}` | `{shift_id, coworker_confirms, status}`. One answer per co-worker per shift (`409 already_answered`); only a keyed hash (`voter`) is stored, never who it was |
| GET | `/disputes?status=open`, `/disputes/{id}` | | dispute + `shift` + `worker` |
| POST | `/disputes/{id}/reply` | `{"reply":"..."}` or `audio` (file) | dispute. 409 once decided |
| POST | `/disputes/{id}/decide` | `{"decision":"worker"\|"manager","note":"..."}` | dispute; locked after this (409 on repeat) |
| POST | `/payslips` | `worker_id` (or the sign-in token), `photo` (file), `month` (optional). No payslip: `worker_id`, `month`, `payment_method`=cash \| bank_no_payslip, `amount_paid` | `{id, payslip_id, month, figures (app list), missing, confidence, figures_raw (as ai.py read it), check, photo_path}`; `422 photo_unreadable` if nothing could be read |
| POST | `/payslips/{id}/check` | `{"figures": [{"key": "ot_pay", "value": null}, ...]}` (the app's list) or `{"figures": {"ot_pay": null}}` (ai.py keys) | the worker marks a misread line "not shown" (null, never $0): stored (`figures_raw.edited_by_worker`, `missing`), pay check re-run, payslip returned. Figures come only from the photo: any number other than the one read is `400 figures_from_photo` |
| GET | `/workers/{id}/payslips`, `/payslips/{id}` | | payslips, same shape |
| POST | `/cases` | `{"worker_id":1,"ngo":"TWC2"\|"MWC","months":[...] (optional),"shared":["shifts","voice_notes","payslips","pay_check"] (optional, default all)}` | case row + `case` (build() dict, with `shared`). Only what the worker ticked goes in: no `voice_notes` → notes removed; no `pay_check` → no amounts; no `shifts` → no timeline |
| GET | `/workers/{id}/case-summary` | | totals for the worker's Share case screen: `months` ("Jul to Nov 2026"), `ot_unpaid_hours`, `ot_unpaid_amount`, `rest_days_unpaid`, `rest_days_amount`, `total_owed`, `shifts_logged`, `payslips`, `voice_notes` |
| GET | `/cases?ngo=TWC2` | | inbox: `total_owed`, `evidence_strength`, `months`, `worker_name` |
| GET | `/cases/{id}` | | case file |
| POST | `/cases/{id}/status` | `{"status":"shared"\|"reviewing"\|"filed"\|"closed"}` | case |
| GET | `/cases/{id}/export` | | claim summary HTML page (print to PDF) |

Uploaded files are served at `/uploads/<path>` (e.g. `selfie_path`). Shift `status` is one of `pending`, `confirmed`, `no_reply`, `disputed`, `decided`.

Example shift:

```json
{ "id": 12, "worker_id": 1, "site": "Tuas Block C",
  "start": "2026-12-07T08:02", "end": "2026-12-07T20:15", "end_source": "live",
  "break_min": 60, "hours": 11.22, "status": "pending", "sealed": true,
  "coworker_confirms": 1, "manager": null, "dispute": null,
  "note_text": "Told to stay until 8pm", "note_facts": {"end": "20:00", "issue": "stayed_late"},
  "hash": "9f2c…", "prev_hash": "41ab…" }
```

## Rules

- **Sealing.** At check-out, `hash = sha256(prev_hash + shift as sorted JSON)`, chained per worker (first `prev_hash` is 64 zeros). The JSON covers every fact of the shift, `note_facts` included: start, end, end_source, break, both locations, selfie, note, chain position and sealed time. It does not cover `status`, which is supposed to change; those changes live in the append-only `confirmations` and `disputes` tables. A sealed shift's facts never change (its voice note route returns 409).
- **verify** catches an edited row (hash mismatch), a deleted, inserted or reordered row (`prev_hash` / position mismatch at the next row), and a selfie photo that was swapped or deleted after sealing (each selfie's SHA-256 is sealed: `selfie_sha256`, `end_selfie_sha256`).
- **Times from the phone.** The server's clock is the record: no check-in or check-out time in the future (2 minutes' leeway for a fast phone clock), offline check-ins at most 7 days old and marked `start_source = offline` (sealed), no shift longer than 24 h.
- **Same selfie twice.** A selfie that is byte-for-byte the photo of an earlier shift sets `selfie_reused` and gives the manager an amber `selfie` alert (someone may be checking in for the worker).
- **48-hour rule.** Whenever shifts are read, sealed `pending` shifts whose end is older than `CONFIRM_HOURS` become `no_reply`. The manager's window is enforced: confirming or reporting a sealed shift after `confirm_by` (end + `CONFIRM_HOURS`) gets `409 confirm_window_closed`, and the worker's times stand. `seed.py` leaves Hossain one shift from yesterday waiting, so the demo Confirm screen has something to confirm.
- **Disputes.** A manager report sets the shift to `disputed`; the director's decision sets it to `decided` and locks the dispute.
- **Co-workers** are anonymous: the `confirmations` table stores only `voter` = HMAC(server secret, co-worker id + shift id), enough to count one answer each but not to tell who answered.

## Additions beyond the handover table (small, all backwards compatible)

- `workers.site_lat/site_lng` for the "Not at usual site" check (`SITE_RADIUS_M`, default 300 m).
- `shifts.end_lat/end_lng` (location is checked at check-out too), `end_source` ("set by you"), `seal_seq`, `sealed_at`.
- `disputes.manager_end`, `decision_note`, `created_at`, `decided_at`; a `staff` table; `payslips.created_at`.
- Extra read routes for Vincent's dashboard (`/shifts?date=`, `/disputes`, `/staff`, `/cases/{id}/status`).
- Two extra `.env` keys: `UPLOAD_DIR`, `SITE_RADIUS_M`, plus `TIMEZONE`, `HOST`, `PORT`, `CORS_ORIGINS`.
- A `meta` table (holds `seed_id`). Older `saksi.db` files get it automatically on first request.
- Routes the worker app needed: `/workers/{id}/case-summary`, `/payslips/{id}/check`, `shared` on `POST /cases`, sign-up (`auth.py`); shifts carry `end_set_by`, `rest_day`, `manager_end`, `manager_report`, and `dispute` with `report`, `manager_end`, `worker_reply`, `decision_note`.
- Worker columns for sign-up: `trade`, `phone` (unique), `hours_per_day`, `pay_day`, `days_per_week`, `company_code`, `consent_at`, `pin_hash` (salted PBKDF2, never returned); tables `sms_codes`, `verify_tokens`, `auth_tokens`. `.env` key `SMS_DEMO_CODE`.

## Team screens and staff-list sign-up (merged with Alif's worker app, 8 Dec)

- **Staff list.** `companies` (code, name) and `staff_list` (company_code + employee_no, role worker / manager / boss). `POST /api/auth/staff-lookup {company_code, employee_no}` gives a masked name and role. `sms/send`, `sms/call` and `sms/verify` take `{company_code, employee_no}` as well as `{phone}`; send returns `phone_last4`. For a manager or boss, verify returns a staff `token` (boss = director) and they need no PIN. `register` with `employee_no` takes the name and phone from the list and sets `verified=1`. `worker/login` also takes `{verify_token, pin}`.
- **Sites.** `sites.py`: `sites` (circle or polygon), `site_workers`, `day_passes`. `location-check` and check-in use a worker's site, then a site of the same name, then the old `site_lat/site_lng`. A worker with no site gets `nosite` in the app instead of a wrong warning. `/api/workers/{id}` also returns today's `day_pass` (site, address, circle or boundary), so the phone shows "Inside site" at the day-pass site too. Outside every site the worker can still **Check in/out here** ("Work at another site"): the shift is saved with the real check-in location, which the manager and the timesheet show.
- **Team routes** (`team.py`, manager or director): `GET /team/summary`, `/team/live`, `/team/alerts`, `POST /team/alerts/{id}/dismiss`, `GET /team/workers/{id}`, `/team/to-confirm`, `GET/POST /team/sites`, `PUT /team/sites/{id}`, `POST /team/sites/{id}/day-pass`, `GET /team/overview` (director only).
- **Shift routes:** `POST /shifts/{id}/manager-checkout`, `POST /shifts/{id}/report`, `POST /disputes/{id}/decision {side}`. Check-out takes `reason`, `note` and a `selfie` (sealed only when set, so old hashes still verify).
- **Pay check:** `check` now carries `record` (basic, OT, rest-day pay, total). The payslip figure `net` is shown as `total_paid`; `rest_days_worked` is still stored but not asked for. `POST /payslips/{id}/raise` sends the shortfall to the director, or to a caseworker (builds a case without AI). Reply due in 7 days.
- **Real maps (OneMap).** The check-in/out screen, the manager's Live map and the Work sites map use the OneMap base map (Singapore Land Authority) through Leaflet 1.9.4, stored in `static/vendor/leaflet` (BSD-2 licence; hashes match the official release). Tiles need no token; the OneMap logo and attribution must stay on the map. The Work sites map also lays OneMap's land-lot tiles (lot lines and numbers, `maps/tiles/LandLot`) over the street map and outlines each site in blue, one site at a time (OneMap's tiles stop at zoom 11, too close to fit sites across the island on a phone). Adding or editing a site uses the same map: tap to place the centre (or each corner of a boundary), or "Use my location"; the latitude/longitude boxes only appear when the map can't load. The editor sends `address`, `lot` and `area` back so editing a site keeps them. Without internet the drawn map comes back (`static/js/map.js`). Sites have optional `lot` and `area` (POST/PUT `/team/sites`; old databases get the columns on first use). `/team/live` gives the site's position and shape, and for an away worker only a rough `direction` (8 compass points) and distance: the manager never gets a worker's exact position, as the app promises workers.
- **Privacy.** Team screens never show pay, cases or voice notes (`voice` is always null in `/team/live`; the onboarding promises managers never hear them). `overview.ngo_cases` is null on purpose. The `pay` alert goes to the director only.
- **Demo logins** (seed): company `SBPL`, worker `E10427` (Rahim), manager `M00012` (Tan), boss `D00001` (Lim); SMS code `123456` with `SMS_DEMO_CODE`.

## Assigning, safety lessons and Singapore laws (10 Dec)

- **Assign a worker** (`groups.py`, Site Manager): `POST /api/team/workers/{id}/assign` with `{group_id}` (into that group and its site), `{supervisor_id}` (into that Site Supervisor's group, the smallest if they run several; 409 `no_group` if they have none) or `{group_id: null}` (out of every group; the worker keeps their site). Returns `{ok, worker_id, from_group, group, supervisor}`. Moving a worker now also updates their `staff_list.site`. A group's Site Supervisor is still set with `PUT /api/team/groups/{id} {supervisor_id}`; the app warns when the old one is left without a group or the new one's other groups will move site.
- **Safety lessons** (`safety.py`): `GET /api/safety?lang=` (any signed-in caller) gives 5 lessons (basics, cranes and lifting, heavy vehicles, work at height, heat) with a 3-question quiz each, and 7 official Singapore courses (CSOC, rigger and signalman, lifting supervisor, crane operator, LCOC, forklift, excavator). The quiz answers stay on the server. `POST /api/workers/{id}/safety {lesson, answers}` (the worker) grades it; all answers right = passed, the first pass is kept in `safety_passes`. `GET /api/workers/{id}/safety` (the worker, their Site Manager, their group's Site Supervisor) and `GET /api/team/safety` (Site Supervisor: own group; Site Manager: everyone or `?group=`) give progress. These are not official certificates and the screens say so.
- **Singapore laws page** (`laws.py`, public like `/rights`): `GET /laws?lang=` with everyday rules (no public drinking 10.30pm to 7am, MRT rules, littering and smoking, vapes and drugs, work permit conditions, gambling, fireworks, e-scooters). Sources and the date checked are in the module docstring.
- **Past payslip checks** open again from the Payslip screen (the server's stored figures and check; nothing is recomputed).
- Translations for bn, ta, my, zh were written by AI and need a native speaker's check.

## Spec features (10 Dec): grace, work hours, evidence pack, deadline, pay claims, hotlines

- **Overtime grace** (`rules.py`, engine `rules-v3`, `OT_GRACE_MIN`): a day's overtime counts only when the check-out is more than 15 minutes after the designated end (sealed `sched_end`, else check-in + 8 h + break). Shorter overtime is flagged `ot_within_grace` with minutes and value, never added to owed (the law pays all overtime). Weekly overtime untouched; Rahim's totals unchanged.
- **Work hours per group** (`groups.py`): `PUT /api/team/groups/{id}` takes `work_start`, `work_end`, `work_end_sat` (HH:MM, "" = company default). Check-in seals `sched_start` / `sched_end` on the shift (`db.SEALED_IF_SET`). Shifts, `/api/team/live` and the timesheet carry `late_min` / `early_min` (15-minute buffer); new grey alert `late`; `GET /api/workers/{id}` has `schedule`. Labels only: pay is never docked.
- **Evidence pack** (`evidence_pack.py`): `POST /api/workers/{id}/evidence-pack` -> `{pack_id, code, url}`; `GET /api/evidence-packs/{id}/page?lang=&print=1&token=`. A sealed case with ngo `SELF`, status `pack`, never listed for an NGO; `/verify` says "Evidence pack kept by the worker".
- **Claim deadline** (`deadline.py`): `GET /api/workers/{id}/claim-deadline`, `POST /api/workers/{id}/left-job {left_on}`; also in `case-summary`.
- **Pay claims** (`claims.py`, `notify.py`): `POST /api/payslips/{id}/raise {to: "supervisor"}` -> Site Supervisor 48 h -> Site Manager 120 h -> unsuccessful (notification + web push). `GET /api/claims`, `GET /api/claims/{id}`, `POST /api/claims/{id}/answer {decision, pay_by, note}`, `POST /api/claims/{id}/withdraw`, `GET /api/workers/{id}/notifications`, `POST /api/notifications/{id}/read`, `GET /api/push/key`, `POST /api/push/subscribe|unsubscribe`. Staff see only that month's check, without basic salary or rates.
- **Hotlines** (`contacts.py`): `GET /api/help/contacts` (public), one list used by the Hotlines tab, `/rights`, the evidence pack and What to do next.

## Demo laptop and HTTPS (Day 3)

Run Flask on the same laptop as Ollama (`SAKSI_URL=http://localhost:11434/v1/chat/completions`) and tunnel to it so the phone gets HTTPS (needed for camera and location):

```bash
python app.py
cloudflared tunnel --url http://localhost:5000     # prints https://<random>.trycloudflare.com
# or: ngrok http 5000
```

The worker app is served from the same HTTPS address as the API, so no CORS setup is needed. `CORS_ORIGINS` only matters if a screen is hosted somewhere else (e.g. Vincent's dashboard on another port). Voice and payslip routes can take up to about 30 s (two AI steps); the app waits 60 s, and the Flask dev server and the tunnel have no shorter timeout. Sharing a case also calls Saksi Reader for the statement, so the app gives it 60 s as well.

Switches: `AI_BACKEND=saksi` / `gemini`, `DEMO_MODE=true` (saved answers); `/api/health` shows both.

## Not done here

- Worker app screens not built yet (Alif): the forgotten check-out flow (`API.checkout(shift, end, true)` sends `set_by_worker`), replying to a dispute (`POST /disputes/{id}/reply`), and the break control: live shifts are sealed with `break_min` 0 until it exists.
- Workers who sign up themselves have no work site until one is set (no `site_lat`/`site_lng`): their check-ins save the location without an on-site check.
- Uploaded photos and voice notes (`/uploads/...`) are served to anyone who has the link. The names are random (128 bits) and only appear in signed-in replies, but a real launch should check the token there too.
- No SMS or voice-call provider: codes go to the server console (or `SMS_DEMO_CODE`).
