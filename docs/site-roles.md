# Site Manager, Site Supervisors and groups of 10

Branch `extended_manager_functionality`. Back end: `groups.py` (new), `team.py`, `guard.py`, `app.py`, `seed.py`.
Screens: `static/js/team.js`, `static/js/api.js`, `static/js/app.js` (worker menu), `static/css/app.css`, all 5 `static/i18n/*.json`.

## Who does what

| In the app | Database role | How many (demo) | Does |
|---|---|---|---|
| **Site Manager** | `staff.role = 'director'` (staff list `boss`) | 1 | Creates and edits work sites. Creates Site Supervisor accounts. Puts every worker into a group and gives each group one Site Supervisor. **Deploys a Site Supervisor to a site: their whole group of 10 goes to the same site automatically.** moves a worker to another group. Gives day passes. Decides disputed shifts. Sees every group and this month's hours and overtime (never pay). |
| **Site Supervisor** | `staff.role = 'manager'` (staff list `manager`) | 5 | Runs one group of 10 on one site: Today's check-ins, Alerts, Confirm hours (48 h), Help check out, File report (goes to the Site Manager). Sees **only their own group**: other workers 403 / 404. Cannot add sites, move workers or give day passes. |
| **Worker** | worker | 50 | Unchanged app. Belongs to one group (`workers.group_id`). The menu shows their Site Supervisor, group and site. |

The database keeps the old role names (`manager`, `director`, `boss`) so old tokens, tests and Vincent's dashboard keep working; only the words on screen changed.

Privacy is unchanged: no company-side role sees pay, payslips, voice note contents or cases.

## Routes

- `GET /api/team/groups`: Site Manager gets every group, ungrouped workers, supervisors and sites; a Site Supervisor gets only their own group.
- `POST /api/team/groups`, `PUT /api/team/groups/<id>` `{name, supervisor_id, site_id}`: Site Manager only. Changing a group's site moves all its workers there.
- `POST /api/team/supervisors/<id>/deploy {site_id}`: Site Manager only. The Site Supervisor and every worker in their group(s) move to that site (site_workers, workers.site, staff_list.site). 404 unknown supervisor, 400 bad site, 409 `no_group` if they have no group yet. Screens: **Deploy a Site Supervisor here** on each Sites card, **Deploy to a site** on each Groups card. A new group given to a supervisor starts at that supervisor's site.
- `POST /api/team/groups/<id>/workers {worker_id}`: Site Manager only. The worker gets the new group's supervisor and site; past shifts are untouched.
- `POST /api/team/supervisors {name, phone}`: Site Manager only. Returns the new employee number (M000NN) and username.
- `GET /api/team/overview`: now has `groups` (per group: supervisor, site, counts, `hours_month`, `ot_month`), plus `managers` kept for old screens.
- `?group=<id>` on `/api/team/live`, `/alerts`, `/to-confirm`, `/summary`: the Site Manager looks at one group (tap a group on Overview).
- Site Supervisor scoping also applies to `/api/workers`, `/api/shifts`, `/api/disputes`, confirm / report / manager-checkout, worker and shift detail (`guard.employer_staff`).
- Now Site Manager only: `POST/PUT /api/team/sites`, `POST /api/team/sites/<id>/day-pass`.

## Demo logins (company code SBPL, SMS code = SMS_DEMO_CODE; or username + STAFF_DEMO_PASSWORD)

| Who | Employee no | Username | Group | Site |
|---|---|---|---|---|
| Lim Hui Ling, Site Manager | D00001 | director | all | all |
| Tan Wei Ming, Site Supervisor | M00012 | manager | Group A (Rahim, Karim, Suresh, Hossain + 6) | Tuas Block C |
| Muthu Rajan, Site Supervisor | M00013 | supervisor2 | Group B | Tuas Block C |
| Aung Kyaw Min, Site Supervisor | M00014 | supervisor3 | Group C | Punggol grass cutting |
| Chen Jian Hua, Site Supervisor | M00015 | supervisor4 | Group D | Tengah Block 5 (new) |
| Siti Rahmah, Site Supervisor | M00016 | supervisor5 | Group E | Changi depot (new) |

Workers keep their numbers (Rahim E10427, Karim E10431, Suresh E10433, Hossain E10440); the 46 new ones are E10501-E10546
(phones +65 8000 1001-1046). Rahim's totals are unchanged: $1,720.26, November $360.14, 141 shifts.
