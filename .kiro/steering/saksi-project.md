---
inclusion: always
---

# Saksi: project rules

Saksi ("witness") gives migrant workers in Singapore their own sealed record of each shift, checks payslips against
that record with Employment Act rules, and turns it into a case a worker can share with an NGO caseworker (TWC2 or
MWC). Source of these rules: `docs/kiro-handover.pdf` (sections 6, 11 and 18), read from `main` at commit 28d97b0.

## Repository and deploy

- This repo (`faelif-II/salaryledger`) is a fork of `Vyngamer/salaryledger`. Render (https://saksi.onrender.com)
  deploys `main` of the upstream repo, not this fork, and only after a Manual Deploy. Pushing here never deploys.
- Every Render restart or deploy wipes data back to `seed.py`.
- Do not touch Haaris's Mac stage copy (port 5050).
- Keep the app's look as it is (Vincent's and Alif's designs). Visual changes need their OK; back-end and behaviour
  changes are fine.

## Stack and conventions

- One Flask app serves the API (`/api/...`) and the PWA in `static/`. SQLite via plain `sqlite3`, no ORM.
  AI calls go out from `ai/ai.py` over `urllib`.
- One connection per request via `common.get_db()`. Errors via `common.fail(status, message, error_code)`.
- Read input with `common.body()`, `common.word()` and the helpers in `app.py` (`num`, `coord`, `time_value`,
  `short_text`) so bad input answers 400, never 500.
- Writes that must not race use `conn.execute("BEGIN IMMEDIATE")` (autocommit otherwise).
- New columns go in the right `*_COLUMNS` dict in `db.py` so `migrate()` adds them. A new table also goes in
  `db.SCHEMA`, `drop_all()` and `seed.py`.
- Times are local Singapore time as naive ISO text (`db.now()`, `db.iso()`).
- Front end: no framework, no build step. Screens are functions in `screens` (`static/js/app.js`) or
  `static/js/team.js`, routed by `location.hash`. Every server call goes through `static/js/api.js`.
- Every screen string goes in all five `static/i18n/{en,bn,ta,my,zh}.json` with the same key; keep `{placeholders}`.
  Words on screen are plain and short.
- After any change under `static/`, bump `CACHE` in `static/sw.js` (currently `saksi-v50`).
- Keep OneMap's logo and attribution on every map.
- Commit messages: short plain sentences describing what changed for the user (see `git log`).

## Where to add things

| To add | Put it in |
|---|---|
| API route | Its area's module (or a new blueprint registered in `app.py`), **plus a rule in `guard.RULES`** keyed by endpoint name (`blueprint.function`), plus a test in `tests/test_auth.py` for who may call it. Unlisted routes answer 403. |
| Worker screen | `screens.<name>` in `app.js`, API call in `api.js`, strings in all 5 i18n files, CSS in `static/css/app.css` |
| Site Supervisor / Site Manager screen | `team.js` (`TABS` and screens); back end in `team.py` or `groups.py` |
| Caseworker screen (not built yet) | `team.js` view `cw` (placeholder), using `/api/cases`, `/api/cases/<id>`, `/status`, `/export` |
| Pay rule | `rules.py` only, with hand-worked tests in `tests/test_rules.py`; bump `ENGINE` |
| Alert | `team.build_alerts()` |
| AI behaviour | `ai/ai.py` and `ai/prompts/`; keep `extract_payslip`, `transcribe`, `summarise_case` and their return shapes |
| Demo data | `seed.py`; check the demo numbers below still hold |

## Roles (staff.role in the DB -> name in the app)

- `worker`: only their own record. May answer for a co-worker's shift (same employer, never their own, once per shift).
- `manager` = **Site Supervisor**: only workers in their own group (`groups.supervises`). Confirms/reports shifts
  within 48 h, helps check out. Cannot edit sites, give day passes, move workers or decide disputes.
- `director` = **Site Manager**: every worker of their own employer. Sites, supervisor accounts, groups, moving
  workers, deploying a supervisor (group follows), day passes, deciding disputes, hours/OT overview (never pay).
- `caseworker` (TWC2 / MWC): only workers who shared a case with their NGO, only the items the worker ticked.
  API only for now.

Enforcement lives in `guard.py`: `check()` before every request, `PUBLIC`, `RULES`, `employer_staff()`,
`shared_items()`, `case_reader()`, and `company_view()` after every request. List routes filter the same way in SQL.

## Privacy and integrity rules (never break)

1. The company side (Site Supervisor, Site Manager) never gets pay, payslips, timesheets, cases, voice note audio or
   text, or exact GPS. A new shift or worker field holding any of these must be added to `COMPANY_HIDDEN_SHIFT` /
   `COMPANY_HIDDEN_WORKER` in `guard.py`.
2. A Site Supervisor sees only their own group: use `guard.employer_staff()` in rules and the group filter in list SQL.
3. A caseworker sees only what the worker ticked, and nothing after the worker withdraws (`guard.shared_items`,
   `guard.case_reader`).
4. Co-worker answers store no identity, only the keyed `voter` hash.
5. Payslip figures come only from the photo. Never accept a typed number (`400 figures_from_photo`).
6. The AI never computes money. `rules.py` works out every dollar; the case summary repeats only amounts in the case.
7. Never change a sealed shift's facts (`db.SEALED_FIELDS`); record later changes in `confirmations` / `disputes`.
   New sealed facts go in `db.SEALED_IF_SET` so old hashes still verify.
8. The server's clock is the record: keep the time checks in check-in / check-out (no future times beyond 2 min,
   offline check-ins at most 7 days old, no shift over 24 h, late "live" check-outs get server time).
9. No secrets in the repo. `.env` and `ai/.env` are git-ignored. Never commit an API key.
10. Keep `AUTH_REQUIRED=true` anywhere other people can reach.

## Demo numbers to keep stable

Rahim Uddin (SBPL + E10427, worker id 3): November 2026 owed **$360.14** ($1,674.82 due, $1,314.68 paid).
Jul to Nov 2026 case **$1,720.26** (160 h unpaid overtime $1,258.74 + 6 unpaid rest days $461.52),
evidence strength **92%**, 141 shifts. `tests/test_backend.py` and `tests/test_groups.py` check these.
For experiments on shared copies use an E105xx worker and leave Rahim for the demo.

## Checking your work

```
python -m pytest -q tests      # all must pass (213 at commit 28d97b0)
python seed.py --full          # Rahim: Nov owed $360.14, case $1,720.26, 92%
```

Tests set `DEMO_MODE=true` (no network), use a temp DB, freeze `db.now()` at 9 Dec 2026 23:00, and turn
`AUTH_REQUIRED` off except where sign-in is under test.
