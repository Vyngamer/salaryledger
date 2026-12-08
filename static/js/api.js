// Saksi API client. Talks to Yisan's Flask API, to static/mock/, or to both.
//
// Data source (Settings sheet: tap the pill in the top-right corner, or use the URL):
//   mock  - only static/mock/*.json                          ?source=mock
//   live  - only Yisan's API; errors are shown                ?source=live
//   mixed - Yisan's API; a route that is missing (404) or     ?source=mixed
//           unreachable falls back to mock and is listed in Settings
// API address: same origin by default (Yisan's Flask serves static/). Set another with ?api=https://...
(function () {
  const qs = new URLSearchParams(location.search);
  if (qs.has("source")) localStorage.setItem("saksi.source", qs.get("source"));
  if (qs.has("mock")) localStorage.setItem("saksi.source", qs.get("mock") === "0" ? "live" : "mock"); // old switch
  if (qs.has("api")) localStorage.setItem("saksi.apiBase", qs.get("api").replace(/\/$/, ""));
  const SOURCE = ["mock", "live", "mixed"].includes(localStorage.getItem("saksi.source")) ? localStorage.getItem("saksi.source") : "mock";
  const BASE = localStorage.getItem("saksi.apiBase") || "";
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
  function apiError(code, message, status) { const e = new Error(message || code); e.code = code; e.status = status; return e; }

  // AI routes (voice, payslip) can take ~30 s, so they get a longer timeout than the rest.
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
    if (!r.ok) { const e = apiError(data.error || `http_${r.status}`, data.message || `${method} ${path}: HTTP ${r.status}`, r.status); e.data = data; throw e; }
    return data;
  }

  // Run the live call or the mock, depending on SOURCE.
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

    // POST /api/auth/sms/call {phone} -> {ok}: a voice call that reads the code out
    smsCall: (phone) => call("POST /api/auth/sms/call",
      () => http("POST", "/api/auth/sms/call", { phone }),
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

    // POST /api/auth/pin-reset {verify_token, pin} -> {ok}: new PIN after a "forgot PIN" SMS check
    pinReset: (verifyToken, pin) => call("POST /api/auth/pin-reset",
      () => http("POST", "/api/auth/pin-reset", { verify_token: verifyToken, pin }),
      async () => { await sleep(500); return { ok: true }; }),

    SOURCE, BASE, MOCK: SOURCE === "mock", fallbacks, distanceM, nowLocal, now, today, sampleEmpty, demo,

    // ----- team screens (manager / project director). All GUESSES, see docs/worker-app-api.md -----
    // GET /api/team/summary?as=manager|boss -> {now, me: {name, title}, alert_count}
    teamSummary: (as) => call("GET /api/team/summary", () => http("GET", `/api/team/summary?as=${as}`), async () => TeamMock.summary(as)),
    // GET /api/team/live -> {now, site: {id, name, radius_m}, workers: [{id, name, shift_id, start, end, state: on_site|away|out|not_in,
    //   distance_m | distance_km, voice, selfie, normal_end, worked_min, end_set_by, day_pass}]}
    teamLive: () => call("GET /api/team/live", () => http("GET", "/api/team/live"), async () => { await sleep(200); return TeamMock.live(); }),
    // GET /api/team/alerts?as=manager|boss -> [{id, level: red|amber|grey, kind, worker_id, worker_name, shift_id?, title, sub, action, dispute_id?}]
    teamAlerts: (as) => call("GET /api/team/alerts", () => http("GET", `/api/team/alerts?as=${as}`), async () => { await sleep(200); return TeamMock.alerts(as); }),
    // POST /api/team/alerts/{id}/dismiss
    teamDismiss: (id) => call("POST /api/team/alerts/{id}/dismiss", () => http("POST", `/api/team/alerts/${id}/dismiss`, {}), async () => TeamMock.dismiss(id)),
    // GET /api/team/workers/{id} -> {site, ot_month, to_confirm}
    teamWorker: (id) => call("GET /api/team/workers/{id}", () => http("GET", `/api/team/workers/${id}`), async () => TeamMock.worker(id)),
    // POST /api/shifts/{id}/manager-checkout {end, reason, note, spoke_to_worker} -> shift stays pending; the worker sees "finish time added by your manager"
    teamCheckout: (shiftId, data) => call("POST /api/shifts/{id}/manager-checkout", () => http("POST", `/api/shifts/${shiftId}/manager-checkout`, data), async () => { await sleep(500); return TeamMock.checkout(shiftId, data); }),
    // GET /api/team/to-confirm -> [{shift_id, worker_id, name, start, end, worked_min, hours_left, tag?, reason?, lapsed?, reported?}]
    teamToConfirm: () => call("GET /api/team/to-confirm", () => http("GET", "/api/team/to-confirm"), async () => { await sleep(200); return TeamMock.toConfirm(); }),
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
    teamOverview: () => call("GET /api/team/overview", () => http("GET", "/api/team/overview"), async () => { await sleep(200); return TeamMock.overview(); }),
    // GET /api/disputes, GET /api/disputes/{id}, POST /api/disputes/{id}/decision {side: worker|manager, note}
    teamDisputes: () => call("GET /api/disputes", () => http("GET", "/api/disputes"), async () => TeamMock.disputes()),
    teamDispute: (id) => call("GET /api/disputes/{id}", () => http("GET", `/api/disputes/${id}`), async () => TeamMock.dispute(id)),
    teamDecide: (id, data) => call("POST /api/disputes/{id}/decision", () => http("POST", `/api/disputes/${id}/decision`, data), async () => { await sleep(400); return TeamMock.decide(id, data); }),

    // GUESS: not in the API list. Name and site come from here.
    worker: (id) => call("GET /api/workers/{id}",
      () => http("GET", `/api/workers/${id}`),
      () => mockFile("worker")),

    // POST /api/shifts/checkin (worker_id, selfie, lat, lng) -> Shift
    async checkin({ workerId, selfie, lat, lng, takenAt }) {
      if (!navigator.onLine || (SOURCE === "mock" && demo().checkin === "offline")) throw apiError("offline");
      return call("POST /api/shifts/checkin", () => {
        const f = new FormData();
        f.append("worker_id", workerId);
        f.append("selfie", selfie, "selfie.jpg");
        if (lat != null) { f.append("lat", lat); f.append("lng", lng); }
        if (takenAt) f.append("taken_at", takenAt); // GUESS: lets offline check-ins keep their real time
        return http("POST", "/api/shifts/checkin", f);
      }, async () => {
        await sleep(900);
        if (demo().checkin === "unclear") throw apiError("photo_unclear");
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
    // fields plus selfie (GUESS: the selfie and reason fields are new, for Yisan to confirm).
    checkout: (shift, end, setByWorker, extra = {}) => call("POST /api/shifts/{id}/checkout", () => {
      const fields = { end, set_by_worker: !!setByWorker, reason: extra.reason ?? null, note: extra.note ?? null, lat: extra.lat ?? null, lng: extra.lng ?? null };
      if (!extra.selfie) return http("POST", `/api/shifts/${shift.id}/checkout`, fields);
      const f = new FormData();
      Object.entries(fields).forEach(([k, v]) => v != null && f.append(k, v));
      f.append("selfie", extra.selfie, "selfie.jpg");
      return http("POST", `/api/shifts/${shift.id}/checkout`, f);
    }, async () => { await sleep(700); const s = await mockFile("checkout");
        return { ...s, id: shift.id, site: shift.site || s.site, start: shift.start, end, end_set_by: setByWorker ? "worker" : "device", reason: extra.reason ?? null, note_text: extra.note || shift.note_text || null }; }),

    // GET /api/workers/{id}/shifts?month=YYYY-MM -> [Shift]
    shifts: (workerId, month) => call("GET /api/workers/{id}/shifts",
      () => http("GET", `/api/workers/${workerId}/shifts?month=${month}`),
      async () => { await sleep(250); return sampleEmpty() ? [] : (await mockFile("shifts"))[month] || []; }),

    // POST /api/payslips (photo or PDF, month) -> employer, figures + missing + pay check (check.status, check.record)
    payslip: (file, month) => call("POST /api/payslips", () => {
      const f = new FormData();
      const pdf = file.type === "application/pdf";
      f.append("photo", file, file.name || (pdf ? "payslip.pdf" : "payslip.jpg")); // GUESS: a PDF goes in the same field
      f.append("month", month);
      return http("POST", "/api/payslips", f, 60000);
    }, async () => {
      await sleep(5200); // long enough to see the reading steps
      const all = await mockFile("payslip"), scenario = demo().payslip || "owed";
      if (scenario === "unreadable") throw apiError("photo_unreadable");
      return { ...all[scenario], month, check: { ...all[scenario].check, month } };
    }),

    // GUESS: re-run the check after the worker fixes figures. Not in the API list yet.
    recheck: (payslip, figures) => call("POST /api/payslips/{id}/check",
      () => http("POST", `/api/payslips/${payslip.payslip_id}/check`, { figures }),
      async () => {
        await sleep(900);
        const rec = payslip.check.record, v = (k) => Number(figures.find((x) => x.key === k)?.value ?? 0);
        const paid = v("total_paid") || v("basic_pay") + v("ot_pay") + v("allowances") - v("deductions");
        const owed = Math.max(0, Math.round((rec.total - paid) * 100) / 100);
        return { ...payslip.check, owed, status: owed > 0.009 ? "short" : "paid_right" };
      }),

    // GUESS: GET /api/workers/{id}/payslips -> [{month, status, owed}] for "Past checks"
    payslipHistory: (workerId) => call("GET /api/workers/{id}/payslips",
      () => http("GET", `/api/workers/${workerId}/payslips`),
      async () => (await mockFile("payslip")).history),

    // GUESS: POST /api/payslips/{id}/raise {to: "director"|"caseworker", ngo?, message, attachments[]} (+ voice file,
    // multipart) -> {sent_at, reply_due, status}
    raise: (payslipId, data, voice) => call("POST /api/payslips/{id}/raise", () => {
      if (!voice) return http("POST", `/api/payslips/${payslipId}/raise`, data);
      const f = new FormData();
      Object.entries(data).forEach(([k, val]) => f.append(k, Array.isArray(val) ? val.join(",") : val ?? ""));
      f.append("voice", voice, "voice" + (voice.type.includes("mp4") ? ".m4a" : voice.type.includes("ogg") ? ".ogg" : ".webm"));
      return http("POST", `/api/payslips/${payslipId}/raise`, f);
    }, async () => {
      await sleep(900);
      if (!navigator.onLine) throw apiError("offline");
      const sent = now(), due = new Date(sent + ":00"); due.setDate(due.getDate() + 7);
      return { status: "waiting", sent_at: sent, reply_due: due.toISOString().slice(0, 10) };
    }),

    // POST /api/shifts/{id}/voice (audio, language) -> { text, english, facts }. Screen comes on Day 2.
    voice: (shiftId, audio, language) => call("POST /api/shifts/{id}/voice", () => {
      const f = new FormData();
      const ext = /mp4|m4a/.test(audio.type) ? "m4a" : /ogg/.test(audio.type) ? "ogg" : "webm";
      f.append("audio", audio, `voice.${ext}`);
      f.append("language", language);
      return http("POST", `/api/shifts/${shiftId}/voice`, f, 60000);
    }, async () => { await sleep(2500); return mockFile("voice"); }),

    // GUESS: not in the API list. Totals for the Share case screen.
    caseSummary: (workerId) => call("GET /api/workers/{id}/case-summary",
      () => http("GET", `/api/workers/${workerId}/case-summary`),
      () => mockFile("summary")),

    // POST /api/cases (NGO) -> case id + status
    shareCase: (workerId, ngo, shared) => call("POST /api/cases",
      () => http("POST", "/api/cases", { worker_id: workerId, ngo, shared }),
      async () => { await sleep(1000); const c = await mockFile("case"); return { ...c, ngo, shared, created: nowLocal() }; }),
  };
})();
