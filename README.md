# salaryledger (Saksi)

Saksi: the worker app (Alif), an installable phone web app (PWA) in plain HTML, CSS and JavaScript in `static/`,
served by the Flask back end (Yisan: `app.py`, `auth.py`, `db.py`, SQLite), which calls Saksi Reader
(Haaris: `ai/ai.py`) and the rules engine and case builder (Fahim's part: `rules.py`, `case_builder.py`; tests in `tests/test_rules.py`).

## Run it

```bat
:: Windows; on macOS/Linux use  source env/bin/activate  and  cp
python -m venv env
env\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      :: then fill GEMINI_API_KEY (AI_BACKEND=gemini until Saksi Reader runs);
                            :: DEMO_MODE=true runs without any AI; set DEMO_FALLBACK=true only on stage
python seed.py              :: demo data; run again before every rehearsal
python app.py               :: http://localhost:5000
python -m pytest -q tests   :: 159 back-end tests
```

First launch runs sign-up. To be the demo worker **Rahim Uddin**, sign up with phone **8000 0003**; the SMS
code is **123456** (no SMS provider is connected: `SMS_DEMO_CODE` in `.env`, and every code is also printed in
the server console). Any other number creates a new worker.

Or sign in from the staff list: company code **SBPL**, then employee number **E10427** (worker Rahim), **M00012** (manager Tan) or **D00001** (boss Lim), code **123456**. Back-end details: [docs/backend.md](docs/backend.md).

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

## Today screen and My shifts (design of 8 Dec)

**New user (no shifts yet):** "Welcome, Rahim", a dark card with the site and **Check in**, "How Saksi works"
(3 steps), and "December so far" at 0h with "Payday 7 Jan" and "We'll estimate your pay after your first shift".
"I agree, start" at the end of sign-up lands here.

**After a few weeks:** greeting, the same check-in card, "December so far" with bars for hours worked and overtime
out of the legal 72h, "Payday 7 Jan · in 26 days" and "You should get about $1,176" ($1,000 basic + $176 OT), and
the last 3 shifts with "See all", which opens **My shifts** (`#shifts`): month switcher, totals (102h worked,
22h overtime, 10 days) and shifts grouped by week with times, hours worked, overtime and rest days. With no
shifts it shows "No shifts yet" and **Check in now**.

**Check in** opens `#checkin`: selfie (step 1), optional voice note and the on-site check, then "Check in at 7:58 am".
On shift, Today shows the timer, voice note and Check out. The old **Record** tab (statuses, disputes) is unchanged.

Rough rules until the rules engine answers (GUESSES): overtime = hours past the worker's normal day (60 min break
taken off), plus every hour on a rest day; pay estimate = basic + overtime hours × 1.5 × (12 × basic / 2288); the
hours bar is out of a full month of normal days.

Mock data: `static/mock/shifts.json` December matches the design (10 days, 102h, 22h OT, rest day Sun 6 Dec).
In mock mode a fresh sign-up starts with no shifts; Settings → **Shifts** switches between "New user" and
"After a few weeks". With the sample shifts, "today" is Sat 12 Dec 2026 (the day after the last sample shift)
unless Settings → **Demo date** says otherwise. Live mode always uses the real date and the API's shifts.

## Check in and check out (design of 8 Dec)

- **Check in** (`#checkin`): a drawn map of the site boundary and your location. Only **inside the site** can you tap
  "Check in now"; then a selfie with the front camera (falls back to the phone's camera app). Not at the site: red
  boundary, "You're 1.2 km outside the site". Location off: "Turn on location to check in".
- **Checked in**: Today shows the timer, a bar to the end of normal hours (hours a day + 1h lunch, a guess), Check out
  and "Today's proof" (check-in time, selfie, location, lunch break, optional voice note).
- **Check out** (`#checkout`): still inside → "Check out now" → selfie → **Shift done** with time worked, overtime and
  overtime pay. Outside → "I already left · add my finish time".
- **Forgot to check out**: the next day Today asks for the finish time; `#finish` takes the time, a reason (chips),
  and a typed or spoken note, then shows **Shift saved** with "finish time added by you".
- Mock mode pretends you're inside the site (a laptop isn't in Tuas). Settings → **Check-in location** can use your
  real location, pretend you're 1.2 km away, or pretend location is off. Settings → **Pretend I forgot to check out
  yesterday** shows the next-day screen.

## Sign-up and PIN (design of 8 Dec, v3)

First launch: **Choose your language** (Bengali, Tamil, Burmese, Chinese, English; tapping one shows the screen in it
straight away; a phone set to one of them starts on it), then **What's your job?** in that language ("I'm a worker" or
"I'm a manager"; "Already signed up? Log in"; ‹ at the top left goes back to the language screen). The language can be changed later: the ▾ button on that screen, or
Menu → Language. Burmese dates use the app's own month and day names (phone browsers have none for Burmese).
Workers: company code + employee number (looked up on the company staff list; "Register anyway" if not found) →
6-digit SMS code to the number on file → your pay and work (from the list, editable) → PIN, with "Use fingerprint too" →
confirm PIN → your record (who sees what) → Home. Managers: company code + employee number → SMS code → Live tracking
(no PIN, a guess). The whole app shows only the chosen language; the EN / language button in the top bar flips it.
Translations in `static/i18n/*.json` are machine or Claude translations and need a native reader's check.
Mock: company `SBPL`, worker `E10427`, manager `M00012`, director `D00001`, SMS code `123456`.
Settings → **Start sign-up again** clears the profile.
Menu → **Log out** (workers, managers, directors): the server forgets the sign-in token, the phone forgets the
person (profile, shifts, cases, PIN) but keeps the language, and the app goes back to "What's your job?". It won't
log out while check-ins made offline are still waiting to be sent.

## Manager and project director screens (design of 8 Dec)

After a manager signs up, the app shows their screens (the top switch flips Boss / Manager / Caseworker for the demo):
Live tracking (list or map, help a worker check out), Alerts, Confirm hours (48 h, or file a report), Work sites
(add a site as a circle or drawn boundary, send a worker to another site for one day). Boss: Team overview, alerts for
all teams, dispute review (evidence, pick worker or manager). Caseworker is a placeholder (not designed yet).
Vincent's dashboards may cover the same ground; these are here so the demo runs on one phone. Mock team time is 21:05.

## Payslip check (design of 8 Dec)

- **Check your payslip** (`#payslip`): last month's banner ("November pay is ready to check · Paid on 7 Dec ·
  22 shifts recorded"), **Take a photo** (`#payphoto`, rear camera with corner guides, falls back to the phone's
  camera app) or **Upload a file** (`#payfile`, PDF or picture, up to 10 MB, a guess), and Past checks.
- **Reading your payslip…**: a scan animation and 4 steps. The ticks run on a timer because the API answers once;
  the last step waits for the real answer (up to ~30 s, "taking a bit longer" after 15 s).
- **Is this right?** lists what the AI read. "No, something is wrong" opens **Something wrong or missing?**: the
  worker never types figures in (every number comes from the payslip, so the employer can't say it was made up).
  It lists unsure or unread lines and offers **Retake photo** or **Upload again**; if a line couldn't be read,
  **Go on with what was read** runs the check with that line marked "not shown", never counted as $0.
- **Your pay is $360.14 short** (the demo's November): payslip vs Saksi record, differing lines in red, and how the overtime adds up.
  **You were paid right** shows how the pay adds up and the hourly rate.
- **Raise this**: project director or a free caseworker (TWC2 or MWC), the message we send, what's attached, an
  optional voice note; then **Sent** with a timeline (sent, waiting 7 days, decision).
- Mock mode: Settings → Payslip result switches between money owed, paid correctly and unreadable. Checks done on
  the phone show in Past checks; "Reset phone data" clears them.
- Not built: real corner detection (the camera chip only asks for all 4 corners), and the one-tap "send to a
  caseworker" after 7 days with no reply.

## Keeping the record honest (9 Dec)

- **Times:** the server's clock is the record. No check-in or check-out in the future, offline check-ins at most 7
  days old and marked "offline" in the sealed record, no shift longer than 24 hours, and a "Check out now" that
  reaches the server late gets the server's time.
- **Photos:** each selfie's SHA-256 is sealed with the shift, so a swapped photo breaks the chain (`/verify`). The
  same photo sent again for another shift is flagged to the manager ("sent the same selfie photo as before").
- **Co-workers:** one answer each per shift; only a keyed hash is stored, never who answered.
- **Payslip figures:** only from the photo. The API refuses any typed number; a misread line can only be marked
  "not shown".
- **Voice notes:** if the AI can't be reached, the worker is asked to try again; a saved sample sentence is used only
  with `DEMO_FALLBACK=true` (stage).
- **Pay rules:** overtime uses the higher of the contract basic and the basic printed on the payslip. Part 4 of the
  Employment Act covers workmen earning up to $4,500 basic; above that Saksi checks the basic only and says so.
- **Overtime = past 8 hours a day or 44 hours a week** (MOM's normal hours for a 6-day week): a week of six 8-hour
  days has 4 hours of overtime. Each hour is counted once, either as past the 8th of its day or as a normal hour past
  the 44th of its week, and the week is counted across the start of a month.
- **Public holidays:** the gazetted 2026 and 2027 holidays (a Sunday holiday moves to the Monday, as MOM lists it).
  Work on one earns an extra day's basic pay, and hours past 8 are overtime. Payslips often print one
  "rest day / PH" line, so that line pays rest days first, then holidays. Rahim has the holidays off and works the
  usual 44-hour week (Saturday half day), so the demo numbers stay $360.14 and $1,720.26.
- **Lunch break:** a shift of 6 hours or more is sealed with the 1-hour unpaid lunch the app shows, unless the
  worker's voice note says otherwise ("no lunch break today" -> 0). Before, live check-outs counted lunch as work.
- **Fake location:** a check-in from exactly the same GPS point as before (every decimal) is flagged and the manager
  is alerted; a real GPS fix moves a little every day, a fake-location app does not.
- **Voice notes:** Gemini reads the transcript first, the trained reader is the fallback (12 test notes in four
  languages: 48/48 facts right; the trained reader alone got 35/48 and twice changed what the worker said).
  In the case file each note is shown as the worker's own account, translated by AI.
- **Who sees what:** see the top of `guard.py`. Employers never see payslips, pay or cases.

## Screens

| Screen | Route | States built |
|---|---|---|
| Home | `#home` | Off shift (big check-in), on shift (timer, big check-out), today, hours this month, saved check-ins waiting |
| Check-in | `#checkin` | Selfie (`capture="user"`), one-off location, then: verified on site, away from site, no internet (saved for later, time sealed), photo unclear, location blocked |
| My record | `#record` | Month list with badges: waiting for manager, confirmed, manager did not respond (seeded 3 Dec), disputed with manager report (4 Dec) |
| Payslip | `#payslip`, `#payphoto`, `#payfile` | See "Payslip check" above; also photo unreadable, no payslip, taking too long |
| Manager | `#live`, `#alerts`, `#confirm`, `#sites` | See above |
| Boss | `#team`, `#balerts`, `#disputes`, `#dispute` | See above |
| Share case | `#share` | Case total, choose TWC2 or MWC, choose what to share, confirm, sent with case number and status |

Simple check-out is on Home. The forgot-check-out flow, voice notes, dispute reply, co-worker confirm,
language switch and Bengali text come in Day 2 and Day 3. Screen text is already in `static/i18n/en.json`,
so Bengali is a new `bn.json` file.

Slow AI replies (v2 brief): voice and payslip calls wait up to 60 s. The payslip screen shows the reading steps, a "taking a bit longer" line after 15 s, and a "try again" screen if it times out. `API.voice()` and `static/mock/voice.json` (with `facts`) are ready for the Day 2 voice screen; `facts.end` can pre-fill the forgot-check-out time.

Fonts (Inter, Space Grotesk, Noto Sans Bengali) are served from `static/fonts/`, not Google, so the app looks right on the demo laptop with Wi-Fi off. Tamil, Myanmar and Chinese (Noto Sans SC, cut down to only the characters in zh.json) are there too. If you add Chinese text, download a new SC file from Google Fonts with text=&lt;all the Chinese characters&gt; and update fonts.css and sw.js.

AI wording follows handover v2: Saksi Reader (our model) reads payslips and voice notes, and plain code works out every dollar. The app only shows "Read by Saksi AI"; it never talks to Ollama or Gemini directly.

Offline: check-ins made without internet are kept in `localStorage` (with a small selfie) and sent when the
phone is back online. The service worker caches the app so it opens offline.

## Worker app ↔ back end

Every route in [docs/worker-app-api.md](docs/worker-app-api.md) is built; the answers to its bold guesses are
at the top of that file. Full API reference: [docs/backend.md](docs/backend.md).
