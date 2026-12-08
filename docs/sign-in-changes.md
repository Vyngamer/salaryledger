# Sign-in: what the worker app and the manager dashboard must change

From 8 Dec 2026 every `/api` route needs `Authorization: Bearer <token>` (see "Sign-in" in
[backend.md](backend.md)). Without it the API answers **401** `{"error": "unauthorized"}`; with a
token that may not use the route, **403** `{"error": "forbidden"}`.

Emergency switch for the demo laptop only: `AUTH_REQUIRED=false` in `.env` opens every route again.

## Alif: worker app (`static/js`)

Already right: `api.js` sends `Authorization: Bearer <saksi.token>` on every call, and sign-up stores the token.

1. **PIN lock screen (`onboarding.js` `lock()`).** It checks the PIN on the phone only. Also call
   `POST /api/auth/login {"phone": "+65XXXXXXXX", "pin": "1234"}` and store the new `token`
   (`store.set("token", r.token)`). Errors: `wrong_pin` with `tries_left`, `locked` with `retry_in` seconds
   (show "Try again in N minutes" and the Forgot PIN link). If the phone is offline, keep the local check.
2. **Any 401** from `http()` in `api.js`: the token is no longer valid (log-out, demo reset). Send the
   worker to the PIN lock screen, which then gets a fresh token from `/api/auth/login`.
3. **Demo reset (new `seed_id`, `app.js` around line 845):** also remove `"profile"` and `"token"`, because
   `seed.py` deletes every token and every PIN. The phone then goes back to sign-up (8000 0003 = Rahim).
4. **Sign out (`app.js` line 788):** call `POST /api/auth/logout` before removing the token.
5. `checkin`, `payslip` and `shareCase` may keep sending `worker_id`; it must be the signed-in worker's own id.

## Vincent: manager dashboard

1. **Login page first.** `POST /api/staff/login {"username": "manager", "password": "..."}` returns
   `{staff, token, expires_at}`. Keep `token` (for example in `sessionStorage`) and send
   `Authorization: Bearer <token>` on every call. Errors: 401 `wrong_password` with `tries_left`,
   429 `locked` with `retry_in`.
2. **On any 401** (token expired after 12 hours, or the demo was reset): show the login page again.
3. **Demo accounts** (password = `STAFF_DEMO_PASSWORD` in `.env`, default `saksi-demo`):

   | Username | Role | Sees |
   |---|---|---|
   | `manager` | manager, Sample Builders | Rahim's and Karim's shifts and disputes; confirm or report shifts |
   | `director` | director, Sample Builders | the same, and decides disputes (`POST /api/disputes/{id}/decide`) |
   | `twc2` | caseworker, TWC2 | cases shared with TWC2 |
   | `mwc` | caseworker, MWC | cases shared with MWC (Murugan's seeded case) |

4. `GET /api/auth/me` returns who is signed in (`staff.name`, `staff.role`, `staff.org`) for the header.
5. Managers no longer see other employers' workers, payslips or cases: `GET /api/shifts`, `/api/disputes`
   and `/api/workers` are filtered to their employer. Only the director can decide a dispute (manager gets 403).
6. Caseworker screens: `GET /api/cases` only lists the caseworker's own NGO's cases (`?ngo=` cannot widen it).
   The claim summary page needs the token in the link: `/api/cases/{id}/export?token=<token>`.
7. Log out: `POST /api/auth/logout`.
