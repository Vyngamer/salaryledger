# Worker app + back end merge: what changed (8 Dec)

Branch: `integrate/worker-app` (Alif's `worker-app` merged into Yisan's `yisan/backend`, plus the back end his screens need). All 125 tests pass, and the manager and worker sides were clicked through in a browser against the live server.

Demo logins (after `python seed.py`): company **SBPL**, worker **E10427** (Rahim), manager **M00012** (Tan), boss **D00001** (Lim). SMS code **123456** when `SMS_DEMO_CODE=123456` is set.

## For Alif (front end)

- `API.SOURCE` defaults to `"live"`. api.js now converts server replies to the shapes your screens use (`toShift`, `toWorker`, `toCheck`, `toPayslip`, `toDispute`...), so screens should not need changes.
- Pay check status names: server `underpaid` is your `short`, `paid_correctly` is `paid_right`. The full pay record comes through as `check.record`.
- Payslip figure `net` is now **total_paid**. `rest_days_worked` is no longer asked for (still stored if sent).
- A worker with no site set now shows `loc_nosite` instead of a wrong "not at site" warning.
- The welcome screen no longer calls the server before sign-up (was showing a 401 toast).
- `smsCall` was sending `{phone: {...}}` when given the staff-list object; fixed. **Please check** the "code sent" screen: `fmtPhone` may be given an object there; show `phone_last4` instead.
- Team screens: **voice notes are never sent** to `/team/live` (`voice` is always null), because onboarding promises managers never hear them. `overview.ngo_cases` is null on purpose (team.js shows "—").
- Raising a shortfall (`POST /payslips/{id}/raise`) to a caseworker builds a case without AI, so it returns fast. To the director it creates a `pay` alert that only the director sees.
- Service worker cache bumped to `saksi-v19`.
- Onboarding pay details are prefilled from the server for someone already on the staff list.

## For Yisan (back end)

- New files: `sites.py` (site circle/polygon check, day passes) and `team.py` (all `/api/team/*` routes, blueprint `team`).
- New tables: `companies`, `staff_list`, `sites`, `site_workers`, `day_passes`, `alert_dismissals`, `raises`. New columns: workers `employee_no`, `verified`; shifts `end_selfie_path`, `end_reason`, `end_note`; disputes `reported_by`.
- Hash chain: the three new shift fields are sealed **only when set**, so existing hashes still verify.
- `auth.py`: `staff-lookup`; `sms/*` and `register` take `{company_code, employee_no}`; managers and boss get a staff token from `sms/verify` (no PIN); `worker/login` takes `{verify_token, pin}`.
- `app.py`: manager check-out, `/shifts/{id}/report`, `/disputes/{id}/decision`, `/payslips/{id}/raise`; check-out takes reason, note and selfie. `guard.py` has rules for every new route (default deny still holds).
- `rules.check_pay` returns a `record` block. November demo: 1674.82 due, 1314.68 paid, 360.14 owed.
- Seed adds Suresh and Hossain, both companies, the staff list and three sites. If seeded after 08:05 on a weekday, Suresh has an open shift 1.2 km off site so the "away" alert shows.
- Full list in `docs/backend.md` under "Team screens and staff-list sign-up".

## Still open

- The sign-in PDF for Alif describes the old flows; it needs the staff-list sign-in.
- `integrate/worker-app` is not yet merged into `main` or `yisan/backend`.
