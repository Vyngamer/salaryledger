// Saksi API client. Talks to Yisan's Flask API, to static/mock/, or to both.
//
// Data source (Settings sheet: tap the pill in the top-right corner, or use the URL):
//   live  - only Yisan's API; errors are shown (default)      ?source=live
//   mock  - only static/mock/*.json                          ?source=mock
//   mixed - Yisan's API; a route that is missing (404) or     ?source=mixed
//           unreachable falls back to mock and is listed in Settings
// API address: same origin by default (Yisan's Flask serves static/). Set another with ?api=https://...
(function () {
  const qs = new URLSearchParams(location.search);
  if (qs.has("source")) localStorage.setItem("saksi.source", qs.get("source"));
  if (qs.has("mock")) localStorage.setItem("saksi.source", qs.get("mock") === "0" ? "live" : "mock"); // old switch
  if (qs.has("api")) localStorage.setItem("saksi.apiBase", qs.get("api").replace(/\/$/, ""));
  // Developer tools (data source, API address, reset) are hidden: open the app once with ?dev=1 to turn them on
  // on this phone, ?dev=0 to turn them off. Everyone else always uses the live server the app came from.
  const devQ = new URLSearchParams(location.search).get("dev");
  if (devQ === "1") localStorage.setItem("saksi.dev", "1");
  if (devQ === "0") localStorage.removeItem("saksi.dev");
  const DEV = localStorage.getItem("saksi.dev") === "1";
  const stored = localStorage.getItem("saksi.source");
  const SOURCE = DEV && ["mock", "live", "mixed"].includes(stored) ? stored : "live";
  const BASE = (DEV && localStorage.getItem("saksi.apiBase")) || "";
  // Routes that fell back to mock in mixed mode (kept for this browser tab).
  const fallbacks = new Set(JSON.parse(sessionStorage.getItem("saksi.fallbacks") || "[]"));

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const cache = {};
  async function mockFile(name) {
    if (!cache[name]) {
      const r = await fetch(`/static/mock/${name}.json`);
      if (!r.ok) throw new Error(`mock ${name} missing`);
      cache[name] = await r.json();
    }
    return structuredClone(cache[name]);
  }
  function demo() {
    try { return JSON.parse(localStorage.getItem("saksi.demo")) || {}; } catch { return {}; }
  }
  // File name for a recording, by its type (the server accepts .webm .ogg .m4a ...).
  const audioName = (a) => `voice.${/mp4|m4a|aac/.test(a?.type || "") ? "m4a" : /ogg/.test(a?.type || "") ? "ogg" : "webm"}`;
  function apiError(code, message, status) { const e = new Error(message || code); e.code = code; e.status = status; return e; }

  // AI routes (voice, payslip) can take ~30 s, so they get a longer timeout than the rest.
  let signedOut = false;
  async function http(method, path, body, timeoutMs = 20000) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    const opts = { method, signal: ctrl.signal, headers: {} };
    const token = JSON.parse(localStorage.getItem("saksi.token") || "null");
    if (token) opts.headers.Authorization = `Bearer ${token}`; // GUESS: token from sign-up
    if (body instanceof FormData) opts.body = body;
    else if (body) { opts.body = JSON.stringify(body); opts.headers["Content-Type"] = "application/json"; }
    let r;
    try { r = await fetch(BASE + path, opts); }
    catch (e) {
      if (e.name === "AbortError") throw apiError("timeout");
      throw apiError(navigator.onLine ? "unreachable" : "offline", e.message);
    }
    finally { clearTimeout(timer); }
    const data = await r.json().catch(() => ({}));
    // The sign-in has ended (a Site Supervisor's or Site Manager's after 12 hours, or logged out elsewhere):
    // forget it and go back to sign-in, instead of showing empty screens or sample data.
    if (r.status === 401 && token && !path.startsWith("/api/auth/") && !path.startsWith("/api/staff/")) {
      ["profile", "token", "teamView", "teamGroup"].forEach((k) => localStorage.removeItem("saksi." + k));
      sessionStorage.removeItem("saksi.unlocked");
      if (!signedOut) { signedOut = true; location.hash = ""; location.reload(); }
    }
    if (!r.ok) { const e = apiError(data.error || `http_${r.status}`, data.message || `${method} ${path}: HTTP ${r.status}`, r.status); e.data = data; throw e; }
    return data;
  }

  // Run the live call or the mock, depending on SOURCE.
  // The Site Manager looking at one group's screens (Team overview -> a group card): ?group=<id>.
  const grp = (sep) => { const g = localStorage.getItem("saksi.teamGroup"); return g ? `${sep}group=${encodeURIComponent(g)}` : ""; };
  async function call(name, live, mock) {
    if (SOURCE === "mock") return mock();
    try { return await live(); }
    catch (e) {
      const missing = e.status === 404 || e.status === 405 || e.status === 501 || e.code === "unreachable";
      if (SOURCE === "mixed" && missing && e.code !== "offline") {
        fallbacks.add(name);
        sessionStorage.setItem("saksi.fallbacks", JSON.stringify([...fallbacks]));
        console.warn(`[saksi] ${name}: live API not ready (${e.message}), using mock`);
        return mock();
      }
      if (SOURCE === "live") console.error(`[saksi] ${name}:`, e);
      throw e;
    }
  }

  function distanceM(a, b) {
    const R = 6371000, rad = (x) => (x * Math.PI) / 180;
    const dLat = rad(b.lat - a.lat), dLng = rad(b.lng - a.lng);
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
    return Math.round(2 * R * Math.asin(Math.sqrt(h)));
  }
  // Mock only: a new sign-up starts with no shifts ("empty"); Settings can switch to the "after a few weeks" sample.
  const sampleEmpty = () => localStorage.getItem("saksi.sample") === "empty";
  // The date the screens treat as today. In mock mode with the sample shifts it is Sat 12 Dec 2026 (the day after the
  // last sample shift, as in the design) unless the real date is later, or Settings sets another demo date.
  const today = () => {
    const real = nowLocal().slice(0, 10);
    const dd = demo().date;
    if (SOURCE === "mock" && dd) return dd;
    if (SOURCE === "mock" && !sampleEmpty()) return real > "2026-12-12" ? real : "2026-12-12";
    return real;
  };
  // Date and time for new check-ins and check-outs: today() plus the real clock (same as nowLocal outside a demo date).
  const now = () => today() + nowLocal().slice(10);
  const nowLocal = () => { const d = new Date(); d.setSeconds(0, 0); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };

  // ---------- live API reply -> the shapes the screens use (the mock files' shapes) ----------
  // API shift status: pending, confirmed, no_reply, disputed, decided. Screens: no_response, and open while on shift.
  function toShift(s) {
    return { ...s, status: !s.end ? "open" : s.status === "no_reply" ? "no_response" : s.status };
  }
  // site_info is the work site from the sites table (boundary, address); the worker's own site columns are the fallback.
  function toWorker(w) {
    const si = w.site_info || {};
    return { ...w, basic_monthly: w.basic_salary,
      site: { id: si.id ?? null, name: si.name || w.site, address: si.address || null, lot: si.lot || null, area: si.area || null,
        lat: si.lat ?? w.site_lat ?? null, lng: si.lng ?? w.site_lng ?? null,
        radius_m: si.radius_m ?? w.site_radius_m ?? 300, shape: si.shape || "circle", boundary: si.boundary || null },
      // Today's day pass: the manager sent the worker to another site for today (they may check in there too).
      day_pass: w.day_pass ? { id: w.day_pass.id, name: w.day_pass.name, address: w.day_pass.address || null, lot: w.day_pass.lot || null,
        area: w.day_pass.area || null, lat: w.day_pass.lat, lng: w.day_pass.lng, radius_m: w.day_pass.radius_m ?? 300,
        shape: w.day_pass.shape || "circle", boundary: Array.isArray(w.day_pass.boundary) ? w.day_pass.boundary : null } : null };
  }
  // Pay check: the rules engine's names (owed_total, items[].kind, flags[].kind, status) -> the screen's.
  const ITEM = { unpaid_overtime: ["ot_underpaid", "OT at 1.5x hourly rate"],
    unpaid_rest_day: ["rest_day_unpaid", "Rest day worked at employer's request = 2 days' pay"],
    unpaid_public_holiday: ["ph_unpaid", "Public holiday worked = an extra day's pay at the basic rate"] };
  const FLAG = { ot_over_monthly_cap: "ot_cap_exceeded", day_over_limit: "over_12h_day" };
  const STATUS = { underpaid: "short", paid_correctly: "paid_right" };
  function toCheck(c, month) {
    c = c || {};
    const items = (c.items || []).map((i) => {
      const [type, rule] = ITEM[i.kind] || [i.kind || i.type, ""];
      let detail = i.detail;
      if (!detail && i.kind === "unpaid_overtime") detail = `${i.hours} logged overtime hours not on the payslip, at $${i.rate}/h`;
      if (!detail && i.kind === "unpaid_rest_day") detail = `${i.days} rest day${i.days === 1 ? "" : "s"} worked, not paid`;
      return { type, amount: i.amount, rule: i.rule || rule, detail: detail || "" };
    });
    const flags = [...new Set((c.flags || []).map((f) => (typeof f === "string" ? f : FLAG[f.kind] || f.kind)))];
    // The same flags with their numbers ({kind, days, minutes, amount, ...}), so the text can show them.
    const flagData = (c.flags || []).map((f) => (typeof f === "string" ? { kind: FLAG[f] || f } : { ...f, kind: FLAG[f.kind] || f.kind }));
    const owed = c.owed ?? c.owed_total ?? 0;
    return { month: c.month || month, owed, status: STATUS[c.status] || c.status || (owed > 0.009 ? "short" : "paid_right"),
      record: c.record || null, items, flags, flagData };
  }
  // The API already returns the payslip figures as the screen's list (payslip_id, figures, missing).
  function toPayslip(p) {
    return { payslip_id: p.payslip_id, month: p.month, employer: p.employer || null, figures: p.figures, missing: p.missing,
      zeroed: (p.figures_raw?.zeroed || []).map((k) => ({ net: "total_paid", basic: "basic_pay" }[k] || k)),
      check: toCheck(p.check, p.month) };
  }
  // GET /api/workers/{id}/payslips lists every payslip; "Past checks" wants the newest check per month.
  function toHistory(list) {
    const byMonth = {};
    // payslip: the newest check of the month as the result screen reads it, so a past check can be opened again.
    (list || []).forEach((p) => { const c = toCheck(p.check, p.month); byMonth[p.month] = { month: p.month, status: c.status, owed: c.owed, payslip: toPayslip(p), photo_path: p.photo_path || null,
      ...(p.raise ? { raised: p.raise.to_whom, raise_id: p.raise.id, stage: p.raise.stage, ngo: p.raise.ngo, sent_at: p.raise.sent_at,
        reply_due: p.raise.reply_due, supervisor_due: p.raise.supervisor_due, manager_due: p.raise.manager_due, owed: p.raise.owed ?? c.owed } : {}) }; });
    return Object.values(byMonth).sort((a, b) => b.month.localeCompare(a.month));
  }
  // Case number shown to the worker, e.g. SK-2026-0004 (the API's case id is a plain number).
  function toCase(c) {
    return { id: c.id, case_id: `SK-${(c.created_at || "").slice(0, 4) || new Date().getFullYear()}-${String(c.id).padStart(4, "0")}`,
      ngo: c.ngo, status: c.status, created: c.created_at, shared: c.case?.shared || [],
      verify_code: c.verify?.code || null, access: c.access_log || null };
  }
  // A dispute as the boss's review screen reads it (the API keeps full times; the screen shows HH:MM).
  function toDispute(x) {
    const hm = (iso) => (iso ? iso.slice(11, 16) : "—");
    const sh = x.shift || {};
    return { id: x.id, worker_id: sh.worker_id, worker_name: x.worker?.name || "", manager_name: x.manager_name || "",
      date: (sh.start || x.created_at || "").slice(0, 10), opened: (x.created_at || "").slice(0, 10), status: x.status,
      open_days: x.open_days ?? 0, worker_end: hm(sh.end), manager_end: hm(x.manager_end), manager_report: x.report || "",
      worker_reply: x.worker_reply || "", voice: (sh.note_text || "").split("\n").filter(Boolean),
      evidence: { checkout_m: x.checkout_m ?? "?", on_site: x.checkout_on_site ?? null, coworkers_yes: x.coworkers_yes ?? 0, coworkers_of: x.coworkers_of ?? 0,
        end_proof: x.end_proof ?? sh.proof_out ?? null },
      decision: x.decision ? { side: x.decision, note: x.decision_note || null } : null };
  }

  // Mock staff list (GUESS at what the company uploads): company code -> people by employee number.
  const MOCK_STAFF = {
    SBPL: { company: "Sample Builders Pte Ltd", short: "Sample Builders", people: {
      E10427: { id: 3, role: "worker", name: "Rahim Uddin", site: "Tuas Block C", phone: "81234567" },
      E10431: { id: 4, role: "worker", name: "Karim Hossain", site: "Tuas Block C", phone: "82345671" },
      E10433: { id: 5, role: "worker", name: "Suresh Kumar", site: "Tuas Block C", phone: "83456712" },
      E10440: { id: 6, role: "worker", name: "Hossain Mia", site: "Tuas Block C", phone: "84567123" },
      M00012: { id: 12, role: "manager", name: "Tan Wei Ming", site: "Tuas Block C", phone: "91235678" },
      D00001: { id: 1, role: "boss", name: "Lim Hui Ling", site: "All sites", phone: "92340001" },
    } },
  };
  // Mock SMS: the code is always 123456, 3 tries per code, 60 s before a new code can be sent.
  const MOCK_CODE = "123456";
  let mockTries = 3;

  window.API = {
    MOCK_CODE,

    // ----- sign-up (all GUESSES: not in the API list yet; see docs/worker-app-api.md) -----
    // POST /api/auth/staff-lookup {company_code, employee_no} -> {found: true, role: "worker"/"manager"/"boss",
    //   name_masked, company, company_short, site, phone_last4}. Errors: not_found, company_not_found (404).
    staffLookup: (company_code, employee_no) => call("POST /api/auth/staff-lookup",
      () => http("POST", "/api/auth/staff-lookup", { company_code, employee_no }),
      async () => {
        await sleep(450);
        const s = MOCK_STAFF[company_code];
        if (!s) throw apiError("company_not_found", "No company with this code", 404);
        const m = s.people[employee_no];
        if (!m) throw apiError("not_found", "Not on the staff list", 404);
        const mask = m.name.split(" ").map((w) => w[0] + "•".repeat(Math.max(2, w.length - 1))).join(" ");
        return { found: true, role: m.role, name_masked: mask, company: s.company, company_short: s.short, site: m.site, phone_last4: m.phone.slice(-4) };
      }),

    // POST /api/auth/sms/send {phone} or {company_code, employee_no} (code goes to the number on the staff list) -> {resend_in, tries}
    smsSend: (who) => call("POST /api/auth/sms/send",
      () => http("POST", "/api/auth/sms/send", typeof who === "string" ? { phone: who } : who),
      async () => { await sleep(700); mockTries = 3; return { resend_in: 60, tries: 3 }; }),

    // POST /api/auth/sms/call {phone} or {company_code, employee_no} -> {ok}: a voice call that reads the code out
    smsCall: (who) => call("POST /api/auth/sms/call",
      () => http("POST", "/api/auth/sms/call", typeof who === "string" ? { phone: who } : who),
      async () => { await sleep(500); return { ok: true }; }),

    // POST /api/auth/sms/verify {phone or company_code + employee_no, code} -> {verify_token, me?}
    //   me (staff-list sign-ups): {id, role, name, employee_no, company, site, worker_id}; managers also get a token.
    //   errors: wrong_code {tries_left}, too_many_tries, code_expired
    smsVerify: (who, code) => call("POST /api/auth/sms/verify",
      () => http("POST", "/api/auth/sms/verify", { ...(typeof who === "string" ? { phone: who } : who), code }),
      async () => {
        await sleep(600);
        if (mockTries <= 0) throw apiError("too_many_tries", "Too many tries", 429);
        if (code !== MOCK_CODE) { mockTries -= 1; const e = apiError(mockTries ? "wrong_code" : "too_many_tries", "Wrong code", 400); e.data = { tries_left: mockTries }; throw e; }
        if (typeof who === "string") return { verify_token: "mock-verify-token" };
        const s = MOCK_STAFF[who.company_code], m = s?.people[who.employee_no] || {};
        return { verify_token: "mock-verify-token", token: m.role !== "worker" ? "mock-token" : undefined,
          me: { id: m.id, role: m.role, name: m.name, employee_no: who.employee_no, company: s?.company, site: m.site, worker_id: m.role === "worker" ? m.id : undefined } };
      }),

    // POST /api/workers {verify_token, name, phone, basic_monthly, hours_per_day, pay_day, days_per_week,
    //   language, pin, company_code, consent} -> {worker: {id, ...}, token}
    register: (data) => call("POST /api/workers",
      () => http("POST", "/api/workers", data),
      async () => { await sleep(800); return { worker: { id: 3, name: data.name, phone: data.phone }, token: "mock-token" }; }),

    // POST /api/auth/login {verify_token, pin} -> {worker: {...saved profile}, token}: same person on a new phone
    login: (data) => call("POST /api/auth/login",
      () => http("POST", "/api/auth/login", data),
      async () => { await sleep(700); return { worker: { id: 3, name: "Rahim Uddin", basic_monthly: 1000, hours_per_day: 8, pay_day: 7, days_per_week: 6 }, token: "mock-token" }; }),

    // POST /api/auth/logout -> {ok}: the server forgets this phone's sign-in token (worker or staff).
    logout: () => call("POST /api/auth/logout",
      () => http("POST", "/api/auth/logout", {}, 8000),
      async () => ({ ok: true })),

    // POST /api/auth/pin-reset {verify_token, pin} -> {ok}: new PIN after a "forgot PIN" SMS check
    pinReset: (verifyToken, pin) => call("POST /api/auth/pin-reset",
      () => http("POST", "/api/auth/pin-reset", { verify_token: verifyToken, pin }),
      async () => { await sleep(500); return { ok: true }; }),

    DEV, SOURCE, BASE, MOCK: SOURCE === "mock", fallbacks, distanceM, nowLocal, now, today, sampleEmpty, demo,

    // ----- team screens (manager / project director). All GUESSES, see docs/worker-app-api.md -----
    // GET /api/team/summary?as=manager|boss -> {now, me: {name, title}, alert_count}
    teamSummary: (as) => call("GET /api/team/summary", () => http("GET", `/api/team/summary?as=${as}` + grp("&")), async () => TeamMock.summary(as)),
    // GET /api/team/live -> {now, site: {id, name, radius_m}, workers: [{id, name, shift_id, start, end, state: on_site|away|out|not_in,
    //   distance_m | distance_km, voice, selfie, normal_end, worked_min, end_set_by, day_pass}]}
    teamLive: () => call("GET /api/team/live", () => http("GET", "/api/team/live" + grp("?")), async () => { await sleep(200); return TeamMock.live(); }),
    // GET /api/team/alerts?as=manager|boss -> [{id, level: red|amber|grey, kind, worker_id, worker_name, shift_id?, title, sub, action, dispute_id?}]
    teamAlerts: (as) => call("GET /api/team/alerts", () => http("GET", `/api/team/alerts?as=${as}` + grp("&")), async () => { await sleep(200); return TeamMock.alerts(as); }),
    // POST /api/team/alerts/{id}/dismiss
    teamDismiss: (id) => call("POST /api/team/alerts/{id}/dismiss", () => http("POST", `/api/team/alerts/${id}/dismiss`, {}), async () => TeamMock.dismiss(id)),
    // GET /api/team/workers/{id} -> {site, ot_month, to_confirm}
    teamWorker: (id) => call("GET /api/team/workers/{id}", () => http("GET", `/api/team/workers/${id}`), async () => TeamMock.worker(id)),
    // POST /api/shifts/{id}/manager-checkout {end, reason, note, spoke_to_worker} -> shift stays pending; the worker sees "finish time added by your manager"
    teamCheckout: (shiftId, data) => call("POST /api/shifts/{id}/manager-checkout", () => http("POST", `/api/shifts/${shiftId}/manager-checkout`, data), async () => { await sleep(500); return TeamMock.checkout(shiftId, data); }),
    // GET /api/team/to-confirm -> [{shift_id, worker_id, name, start, end, worked_min, hours_left, tag?, reason?, lapsed?, reported?}]
    teamToConfirm: () => call("GET /api/team/to-confirm", () => http("GET", "/api/team/to-confirm" + grp("?")), async () => { await sleep(200); return TeamMock.toConfirm(); }),
    // POST /api/shifts/{id}/confirm
    teamConfirm: (shiftId) => call("POST /api/shifts/{id}/confirm", () => http("POST", `/api/shifts/${shiftId}/confirm`, {}), async () => { await sleep(300); return TeamMock.confirmShift(shiftId); }),
    // POST /api/shifts/{id}/report {manager_end, report} -> opens a dispute the worker can reply to
    teamReport: (shiftId, data) => call("POST /api/shifts/{id}/report", () => http("POST", `/api/shifts/${shiftId}/report`, data), async () => { await sleep(400); return TeamMock.report(shiftId, data); }),
    // GET /api/team/sites -> {today, sites: [{id, name, address, lat, lng, shape: circle|polygon, radius_m, boundary, workers: [ids], passes: [{worker_id, date}]}], workers: [{id, name}]}
    teamSites: () => call("GET /api/team/sites", () => http("GET", "/api/team/sites"), async () => TeamMock.sites()),
    // POST /api/team/sites or PUT /api/team/sites/{id} {name, lat, lng, shape, radius_m, boundary, workers}
    teamSaveSite: (id, data) => call("POST /api/team/sites", () => http(id ? "PUT" : "POST", id ? `/api/team/sites/${id}` : "/api/team/sites", data), async () => { await sleep(400); return TeamMock.saveSite(id, data); }),
    // POST /api/team/sites/{id}/day-pass {worker_id, date}: the worker may check in there on that day only
    teamDayPass: (p) => call("POST /api/team/sites/{id}/day-pass", () => http("POST", `/api/team/sites/${p.site_id}/day-pass`, p), async () => { await sleep(300); return TeamMock.dayPass(p); }),
    // GET /api/team/overview (project director) -> {managers: [{id, name, site, workers, red, amber, on_site, to_confirm, no_reply, disputes}], workers_total, on_site, red, disputes, ngo_cases, open_dispute}
    // ----- groups (Site Manager sets up; a Site Supervisor reads their own) -----
    // GET /api/team/groups -> {groups: [{id, name, supervisor: {id, name, employee_no}, site: {id, name}, workers: [{id, name, employee_no, trade}], size}], unassigned, supervisors, sites, group_size}
    teamGroups: () => call("GET /api/team/groups", () => http("GET", "/api/team/groups"), async () => ({ groups: [], unassigned: [], supervisors: [], sites: [], group_size: 10 })),
    // POST /api/team/groups {name, supervisor_id, site_id} or PUT /api/team/groups/{id}
    teamSaveGroup: (id, data) => call("POST /api/team/groups", () => http(id ? "PUT" : "POST", id ? `/api/team/groups/${id}` : "/api/team/groups", data), async () => data),
    // POST /api/team/groups/{id}/workers {worker_id}: move a worker into this group (and its site)
    teamMoveWorker: (groupId, workerId) => call("POST /api/team/groups/{id}/workers", () => http("POST", `/api/team/groups/${groupId}/workers`, { worker_id: workerId }), async () => ({ ok: true })),
    // POST /api/team/workers/{id}/assign {group_id} | {supervisor_id} | {group_id: null} -> {ok, group | null, supervisor | null}
    teamAssignWorker: (workerId, data) => call("POST /api/team/workers/{id}/assign", () => http("POST", `/api/team/workers/${workerId}/assign`, data), async () => ({ ok: true, group: null, supervisor: null })),
    // GET /api/team/safety?lang= -> {lessons: [{id, icon, title}], workers: [{id, name, employee_no, trade, group, done: [{lesson, passed_at}], count, total, for_you}], total}
    teamSafety: (lang) => call("GET /api/team/safety", () => http("GET", `/api/team/safety?lang=${lang || "en"}` + grp("&")), async () => ({ lessons: [], workers: [], total: 5 })),
    // POST /api/team/supervisors {name, phone} -> {id, name, employee_no, username, company_code}
    teamAddSupervisor: (data) => call("POST /api/team/supervisors", () => http("POST", "/api/team/supervisors", data), async () => ({ ...data, employee_no: "M00099", username: "m00099", company_code: "SBPL" })),
    // POST /api/team/supervisors/{id}/deploy {site_id}: the Site Supervisor and their whole group go to this site
    teamDeploy: (supId, siteId) => call("POST /api/team/supervisors/{id}/deploy", () => http("POST", `/api/team/supervisors/${supId}/deploy`, { site_id: siteId }), async () => ({ ok: true })),
    teamOverview: () => call("GET /api/team/overview", () => http("GET", "/api/team/overview"), async () => { await sleep(200); return TeamMock.overview(); }),
    // GET /api/disputes, GET /api/disputes/{id}, POST /api/disputes/{id}/decision {side: worker|manager, note}
    teamDisputes: () => call("GET /api/disputes", async () => (await http("GET", "/api/disputes")).map(toDispute), async () => TeamMock.disputes()),
    teamDispute: (id) => call("GET /api/disputes/{id}", async () => toDispute(await http("GET", `/api/disputes/${id}`)), async () => TeamMock.dispute(id)),
    teamDecide: (id, data) => call("POST /api/disputes/{id}/decision", () => http("POST", `/api/disputes/${id}/decision`, data), async () => { await sleep(400); return TeamMock.decide(id, data); }),

    // GET /api/workers/{id} -> name, site {name, address, lat, lng, radius_m, shape, boundary}, open_shift_id
    worker: (id) => call("GET /api/workers/{id}",
      async () => toWorker(await http("GET", `/api/workers/${id}`)),
      () => mockFile("worker")),

    // GET /api/shifts/{id} (live only: used to pick up a shift the server already has open)
    shift: async (id) => toShift(await http("GET", `/api/shifts/${id}`)),

    // GET /api/health -> {seed_id}: changes every time the demo data is reset with seed.py
    health: () => (SOURCE === "mock" ? Promise.resolve({ ok: true, seed_id: null }) : http("GET", "/api/health", null, 8000)),

    // POST /api/shifts/checkin (worker_id, selfie or audio, lat, lng) -> Shift. The proof is a selfie, or a voice
    // note recorded instead when the camera does not work.
    async checkin({ workerId, selfie, audio, lat, lng, takenAt }) {
      if (!navigator.onLine || (SOURCE === "mock" && demo().checkin === "offline")) throw apiError("offline");
      return call("POST /api/shifts/checkin", () => {
        const f = new FormData();
        f.append("worker_id", workerId);
        if (selfie) f.append("selfie", selfie, "selfie.jpg");
        if (audio) f.append("audio", audio, audioName(audio));
        if (lat != null) { f.append("lat", lat); f.append("lng", lng); }
        if (takenAt) f.append("taken_at", takenAt); // offline check-ins keep their real time
        return http("POST", "/api/shifts/checkin", f).then(toShift);
      }, async () => {
        await sleep(900);
        if (demo().checkin === "unclear" && selfie) throw apiError("photo_unclear");
        const s = await mockFile("checkin"), w = await mockFile("worker");
        s.start = takenAt || nowLocal();
        if (lat != null) s.distance_m = distanceM(w.site, { lat, lng });
        s.on_site = demo().checkin === "away" ? false : demo().checkin === "onsite" ? true
          : lat == null ? null : s.distance_m <= w.site.radius_m;
        if (demo().checkin === "away" && (s.distance_m ?? 0) <= w.site.radius_m) s.distance_m = 2400;
        if (demo().checkin === "onsite") s.distance_m = 42;
        return s;
      });
    },

    // POST /api/shifts/{id}/checkout -> sealed Shift.
    // JSON {end, set_by_worker, reason?, note?, lat?, lng?}; with a check-out selfie it is multipart with the same
    // fields plus selfie, or audio (a voice note as proof instead of the selfie).
    checkout: (shift, end, setByWorker, extra = {}) => call("POST /api/shifts/{id}/checkout", () => {
      const fields = { end, set_by_worker: !!setByWorker, reason: extra.reason ?? null, note: extra.note ?? null, lat: extra.lat ?? null, lng: extra.lng ?? null };
      if (!extra.selfie && !extra.audio) return http("POST", `/api/shifts/${shift.id}/checkout`, fields).then(toShift);
      const f = new FormData();
      Object.entries(fields).forEach(([k, v]) => v != null && f.append(k, v));
      if (extra.selfie) f.append("selfie", extra.selfie, "selfie.jpg");
      if (extra.audio) f.append("audio", extra.audio, audioName(extra.audio));
      return http("POST", `/api/shifts/${shift.id}/checkout`, f).then(toShift);
    }, async () => { await sleep(700); const s = await mockFile("checkout");
        return { ...s, id: shift.id, site: shift.site || s.site, start: shift.start, end, end_set_by: setByWorker ? "worker" : "device", reason: extra.reason ?? null, note_text: extra.note || shift.note_text || null }; }),

    // GET /api/workers/{id}/shifts?month=YYYY-MM -> [Shift]
    shifts: (workerId, month) => call("GET /api/workers/{id}/shifts",
      async () => (await http("GET", `/api/workers/${workerId}/shifts?month=${month}`)).map(toShift),
      async () => { await sleep(250); return sampleEmpty() ? [] : (await mockFile("shifts"))[month] || []; }),

    // POST /api/payslips (photo or PDF, month, worker id) -> employer, figures + missing + pay check (check.status, check.record)
    payslip: (file, month, workerId) => call("POST /api/payslips", async () => {
      const f = new FormData();
      if (workerId != null) f.append("worker_id", workerId);
      const pdf = file.type === "application/pdf";
      f.append("photo", file, file.name || (pdf ? "payslip.pdf" : "payslip.jpg")); // a PDF goes in the same field
      f.append("month", month);
      return toPayslip(await http("POST", "/api/payslips", f, 90000));
    }, async () => {
      await sleep(5200); // long enough to see the reading steps
      const all = await mockFile("payslip"), scenario = demo().payslip || "owed";
      if (scenario === "unreadable") throw apiError("photo_unreadable");
      return { ...all[scenario], month, check: { ...all[scenario].check, month } };
    }),

    // POST /api/payslips/{id}/check {figures: [{key, value}]} after the worker fixes figures -> pay check
    recheck: (payslip, figures) => call("POST /api/payslips/{id}/check", async () => {
      const list = figures.map((f) => ({ key: f.key, value: Number.isFinite(f.value) ? f.value : null }));
      const p = await http("POST", `/api/payslips/${payslip.payslip_id}/check`, { figures: list });
      return toCheck(p.check, p.month);
    },
      async () => {
        await sleep(900);
        const rec = payslip.check.record, v = (k) => Number(figures.find((x) => x.key === k)?.value ?? 0);
        const paid = v("total_paid") || v("basic_pay") + v("ot_pay") + v("allowances") - v("deductions");
        const owed = Math.max(0, Math.round((rec.total - paid) * 100) / 100);
        return { ...payslip.check, owed, status: owed > 0.009 ? "short" : "paid_right" };
      }),

    // GET /api/workers/{id}/timesheet?month=YYYY-MM[&format=csv] -> the month's timesheet as a file (Blob):
    // a printable page, or a spreadsheet. Live only: it is built from the server's sealed record.
    async timesheet(workerId, month, format) {
      if (SOURCE === "mock") throw apiError("mock_only", "The timesheet comes from the server's record.");
      if (!navigator.onLine) throw apiError("offline");
      const headers = {};
      const token = JSON.parse(localStorage.getItem("saksi.token") || "null");
      if (token) headers.Authorization = `Bearer ${token}`;
      const path = `/api/workers/${workerId}/timesheet?month=${encodeURIComponent(month)}${format === "csv" ? "&format=csv" : ""}`;
      let r;
      try { r = await fetch(BASE + path, { headers }); }
      catch (e) { throw apiError(navigator.onLine ? "unreachable" : "offline", e.message); }
      if (!r.ok) {
        const data = await r.json().catch(() => ({}));
        throw apiError(data.error || `http_${r.status}`, data.message || `GET ${path}: HTTP ${r.status}`, r.status);
      }
      return r.blob();
    },

    // POST /api/workers/{id}/evidence-pack {months?} -> {pack_id, code, fingerprint, url}
    evidencePack: (workerId, months) => call("POST /api/workers/{id}/evidence-pack", () => http("POST", `/api/workers/${workerId}/evidence-pack`, months ? { months } : {}),
      async () => { throw apiError("mock_only", "The evidence pack comes from the server's sealed record."); }),

    // ----- claim deadline (deadline.py) -----
    // GET /api/workers/{id}/claim-deadline -> {deadline, months_left, days_left, unit, month, rule, passed, passed_month, warn, left_on, source_checked}
    claimDeadline: (workerId) => call("GET /api/workers/{id}/claim-deadline", () => http("GET", `/api/workers/${workerId}/claim-deadline`), async () => ({ deadline: null })),
    // POST /api/workers/{id}/left-job {left_on: "YYYY-MM-DD" | null} -> {left_on, deadline}
    leftJob: (workerId, leftOn) => call("POST /api/workers/{id}/left-job", () => http("POST", `/api/workers/${workerId}/left-job`, { left_on: leftOn }), async () => ({ left_on: leftOn, deadline: null })),

    // ----- safety lessons (safety.py) -----
    // GET /api/safety?lang= -> {lessons: [{id, icon, title, summary, points, quiz: [{q, options}], for_you}], courses: [{name, who}], records_url, report_url}
    safetyLessons: (lang) => call("GET /api/safety", () => http("GET", `/api/safety?lang=${lang || "en"}`), async () => ({ lessons: [], courses: [] })),
    // GET /api/workers/{id}/safety -> {done: [{lesson, score, total, passed_at}], total, for_you}
    safetyProgress: (workerId) => call("GET /api/workers/{id}/safety", () => http("GET", `/api/workers/${workerId}/safety`), async () => ({ done: [], total: 5, for_you: [] })),
    // POST /api/workers/{id}/safety {lesson, answers} -> {passed, correct, total, wrong: [question indexes], passed_at}
    safetySubmit: (workerId, lesson, answers) => call("POST /api/workers/{id}/safety", () => http("POST", `/api/workers/${workerId}/safety`, { lesson, answers }),
      async () => ({ passed: false, correct: 0, total: answers.length, wrong: answers.map((_, i) => i), passed_at: null })),

    // GET /api/workers/{id}/payslips -> [{month, status, owed}] for "Past checks" (newest check per month)
    payslipHistory: (workerId) => call("GET /api/workers/{id}/payslips",
      async () => toHistory(await http("GET", `/api/workers/${workerId}/payslips`)),
      async () => (await mockFile("payslip")).history),

    // POST /api/payslips/{id}/raise {to: "supervisor"|"caseworker", ngo?, message, attachments[], lang, share_photo}
    // (+ voice file, multipart) -> {sent_at, reply_due, status}; a pay claim also gets {raise_id, stage,
    // supervisor_due, manager_due}. Errors: not_underpaid (400), claim_open (409).
    raise: (payslipId, data, voice) => call("POST /api/payslips/{id}/raise", () => {
      data = { ...data, share_photo: !!data.share_photo };
      if (!voice) return http("POST", `/api/payslips/${payslipId}/raise`, data);
      const f = new FormData();
      Object.entries(data).forEach(([k, val]) => f.append(k, Array.isArray(val) ? val.join(",") : typeof val === "boolean" ? String(val) : val ?? ""));
      f.append("voice", voice, "voice" + (voice.type.includes("mp4") ? ".m4a" : voice.type.includes("ogg") ? ".ogg" : ".webm"));
      return http("POST", `/api/payslips/${payslipId}/raise`, f);
    }, async () => {
      await sleep(900);
      if (!navigator.onLine) throw apiError("offline");
      const sent = now(), due = new Date(sent + ":00"); due.setDate(due.getDate() + 7);
      return { status: "waiting", sent_at: sent, reply_due: due.toISOString().slice(0, 10) };
    }),

    // ----- pay claims (claims.py): the worker's raise goes to their Site Supervisor (48 h), then the Site Manager -----
    // GET /api/claims (staff) -> [{id, worker_id, worker_name, month, owed, stage, due, hours_left, sent_at, decided_at, pay_by}]
    claimsList: () => call("GET /api/claims", () => http("GET", "/api/claims"), async () => []),
    // GET /api/claims/{id} -> {id, worker_name, month, owed, stage, message, sent_at, supervisor, supervisor_due, manager_due,
    //   due, hours_left, decided_at, decided_by, decision_note, reason, pay_by, share_photo, photo, check: {record, paid, items}}
    claim: (id) => call("GET /api/claims/{id}", () => http("GET", `/api/claims/${encodeURIComponent(id)}`),
      async () => { throw apiError("mock_only", "Pay claims come from the server."); }),
    // POST /api/claims/{id}/answer {decision: approve|not_approved, pay_by?, note?} -> claim
    claimAnswer: (id, data) => call("POST /api/claims/{id}/answer", () => http("POST", `/api/claims/${encodeURIComponent(id)}/answer`, data),
      async () => { throw apiError("mock_only", "Pay claims come from the server."); }),
    // POST /api/claims/{id}/withdraw (worker) -> claim
    claimWithdraw: (id) => call("POST /api/claims/{id}/withdraw", () => http("POST", `/api/claims/${encodeURIComponent(id)}/withdraw`, {}),
      async () => ({ id, stage: "withdrawn" })),
    // GET /api/workers/{id}/notifications -> [{id, kind: claim_unsuccessful|claim_approved, raise_id, read_at, month, owed, ...}]
    notifications: (workerId) => call("GET /api/workers/{id}/notifications", () => http("GET", `/api/workers/${workerId}/notifications`, null, 10000), async () => []),
    // POST /api/notifications/{id}/read
    notificationRead: (id) => call("POST /api/notifications/{id}/read", () => http("POST", `/api/notifications/${encodeURIComponent(id)}/read`, {}), async () => ({ ok: true })),
    // Web push: GET /api/push/key -> {key, enabled}; POST /api/push/subscribe {endpoint, keys}; POST /api/push/unsubscribe {endpoint}
    pushKey: () => call("GET /api/push/key", () => http("GET", "/api/push/key", null, 8000), async () => ({ key: null, enabled: false })),
    pushSubscribe: (sub) => call("POST /api/push/subscribe", () => http("POST", "/api/push/subscribe", sub), async () => ({ ok: true, push: false })),
    pushUnsubscribe: (endpoint) => call("POST /api/push/unsubscribe", () => http("POST", "/api/push/unsubscribe", { endpoint }), async () => ({ ok: true })),
    // GET /api/help/contacts (public) -> {contacts: [{id, name, short, tel?, wa?, web?, show, key, hours, kind: help|emergency}], checked, tadm_claim_form}
    helpContacts: () => call("GET /api/help/contacts", () => http("GET", "/api/help/contacts", null, 10000),
      async () => ({ contacts: [], checked: null, tadm_claim_form: null })),

    // POST /api/shifts/{id}/voice (audio, language) -> { text, english, facts }. Screen comes on Day 2.
    voice: (shiftId, audio, language) => call("POST /api/shifts/{id}/voice", () => {
      const f = new FormData();
      f.append("audio", audio, audioName(audio));
      f.append("language", language);
      return http("POST", `/api/shifts/${shiftId}/voice`, f, 60000);
    }, async () => { await sleep(2500); return mockFile("voice"); }),

    // GET /api/workers/{id}/case-summary -> totals for the Share case screen
    caseSummary: (workerId) => call("GET /api/workers/{id}/case-summary",
      () => http("GET", `/api/workers/${workerId}/case-summary`),
      () => mockFile("summary")),

    // POST /api/cases (NGO) -> case id + status
    shareCase: (workerId, ngo, shared) => call("POST /api/cases",
      // Saksi Reader drafts the caseworker statement here, so allow as long as the other AI calls.
      async () => toCase(await http("POST", "/api/cases", { worker_id: workerId, ngo, shared }, 60000)),
      async () => { await sleep(1000); const c = await mockFile("case"); return { ...c, ngo, shared, created: nowLocal() }; }),

    // GET /api/cases/{id} -> the case's status now (the caseworker moves it along)
    caseStatus: (c) => (SOURCE === "mock" || c.id == null ? Promise.resolve(c)
      : http("GET", `/api/cases/${c.id}`).then(toCase)),

    // POST /api/cases/{id}/withdraw -> the worker stops sharing the case with the NGO
    withdrawCase: (c) => (SOURCE === "mock" || c.id == null ? Promise.resolve({ ...c, status: "withdrawn" })
      : http("POST", `/api/cases/${c.id}/withdraw`, {}).then(toCase)),

    // Salary not paid / received (the worker's own log): GET and POST /api/workers/{id}/salary
    salaryList: (workerId) => (SOURCE === "mock" ? Promise.resolve([]) : http("GET", `/api/workers/${workerId}/salary`)),
    salaryLog: (workerId, month, kind, amount, date, photo) => {
      if (SOURCE === "mock") return Promise.resolve({ month, kind, amount, received_on: date, late_days: 0 });
      const f = new FormData();
      f.append("month", month); f.append("kind", kind);
      if (amount != null) f.append("amount", amount);
      if (date) f.append("date", date);
      if (photo) f.append("photo", photo, photo.name || "photo.jpg");
      return http("POST", `/api/workers/${workerId}/salary`, f, 30000);
    },
  };
})();
