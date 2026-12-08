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
  const SOURCE = ["mock", "live", "mixed"].includes(localStorage.getItem("saksi.source")) ? localStorage.getItem("saksi.source") : "live";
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
  const nowLocal = () => { const d = new Date(); d.setSeconds(0, 0); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };

  // ---------- live API reply -> the shapes the screens use (the mock files' shapes) ----------
  // API shift status: pending, confirmed, no_reply, disputed, decided. Screens: no_response, and open while on shift.
  function toShift(s) {
    return { ...s, status: !s.end ? "open" : s.status === "no_reply" ? "no_response" : s.status };
  }
  function toWorker(w) {
    return { ...w, basic_monthly: w.basic_salary,
      site: { name: w.site, lat: w.site_lat ?? null, lng: w.site_lng ?? null, radius_m: w.site_radius_m ?? 300 } };
  }
  // Payslip figures: the API stores what Saksi Reader read (flat object, "net", one confidence number).
  const FIGS = [ // [screen key, API key, label, unit]
    ["basic_pay", "basic", "Basic pay", "$"], ["ot_hours", "ot_hours", "Overtime hours", "h"],
    ["ot_pay", "ot_pay", "Overtime pay", "$"], ["rest_days_worked", "rest_days_worked", "Rest days worked", "days"],
    ["rest_day_pay", "rest_day_pay", "Rest day pay", "$"], ["deductions", "deductions", "Deductions", "$"],
    ["net_pay", "net", "Net pay", "$"],
  ];
  const ITEM = { unpaid_overtime: ["ot_underpaid", "OT at 1.5x hourly rate"],
    unpaid_rest_day: ["rest_day_unpaid", "Rest day worked at employer's request = 2 days' pay"] };
  const FLAG = { ot_over_monthly_cap: "ot_cap_exceeded", day_over_limit: "over_12h_day" };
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
    return { month: c.month || month, owed: c.owed ?? c.owed_total ?? 0, items, flags };
  }
  function toPayslip(p) {
    const f = p.figures || {};
    const apiKey = (k) => (k === "net" && !("net" in f) && "net_pay" in f ? "net_pay" : k);
    const missingApi = new Set(f.missing || []);
    const figures = FIGS.filter(([, k]) => apiKey(k) in f || missingApi.has(k)).map(([key, k, label, unit]) => {
      const value = f[apiKey(k)] ?? null;
      const conf = typeof f.confidence === "number" ? f.confidence : f.confidence?.[k];
      return { key, label, unit, value, confidence: value == null ? 0 : conf ?? null };
    });
    return { payslip_id: p.id, month: p.month, figures, check: toCheck(p.check, p.month),
      missing: figures.filter((x) => x.value == null).map((x) => x.key) };
  }
  // Case number shown to the worker, e.g. SK-2026-0004 (the API's case id is a plain number).
  function toCase(c) {
    return { id: c.id, case_id: `SK-${(c.created_at || "").slice(0, 4) || new Date().getFullYear()}-${String(c.id).padStart(4, "0")}`,
      ngo: c.ngo, status: c.status, created: c.created_at, shared: c.case?.shared || [] };
  }

  // Mock SMS: the code is always 123456, 3 tries per code, 60 s before a new code can be sent.
  const MOCK_CODE = "123456";
  let mockTries = 3;

  window.API = {
    MOCK_CODE,

    // ----- sign-up (all GUESSES: not in the API list yet; see docs/worker-app-api.md) -----
    // POST /api/auth/sms/send {phone} -> {resend_in, tries}
    smsSend: (phone) => call("POST /api/auth/sms/send",
      () => http("POST", "/api/auth/sms/send", { phone }),
      async () => { await sleep(700); mockTries = 3; return { resend_in: 60, tries: 3 }; }),

    // POST /api/auth/sms/call {phone} -> {ok}: a voice call that reads the code out
    smsCall: (phone) => call("POST /api/auth/sms/call",
      () => http("POST", "/api/auth/sms/call", { phone }),
      async () => { await sleep(500); return { ok: true }; }),

    // POST /api/auth/sms/verify {phone, code} -> {verify_token}
    //   errors: wrong_code {tries_left}, too_many_tries, code_expired
    smsVerify: (phone, code) => call("POST /api/auth/sms/verify",
      () => http("POST", "/api/auth/sms/verify", { phone, code }),
      async () => {
        await sleep(600);
        if (mockTries <= 0) throw apiError("too_many_tries", "Too many tries", 429);
        if (code !== MOCK_CODE) { mockTries -= 1; const e = apiError(mockTries ? "wrong_code" : "too_many_tries", "Wrong code", 400); e.data = { tries_left: mockTries }; throw e; }
        return { verify_token: "mock-verify-token" };
      }),

    // POST /api/workers {verify_token, name, phone, basic_monthly, hours_per_day, pay_day, days_per_week,
    //   language, pin, company_code, consent} -> {worker: {id, ...}, token}
    register: (data) => call("POST /api/workers",
      () => http("POST", "/api/workers", data),
      async () => { await sleep(800); return { worker: { id: 3, name: data.name, phone: data.phone }, token: "mock-token" }; }),

    // POST /api/auth/pin-reset {verify_token, pin} -> {ok}: new PIN after a "forgot PIN" SMS check
    pinReset: (verifyToken, pin) => call("POST /api/auth/pin-reset",
      () => http("POST", "/api/auth/pin-reset", { verify_token: verifyToken, pin }),
      async () => { await sleep(500); return { ok: true }; }),

    SOURCE, BASE, MOCK: SOURCE === "mock", fallbacks, distanceM, nowLocal, demo,

    // GET /api/workers/{id} -> name, site {name, lat, lng, radius_m}
    worker: (id) => call("GET /api/workers/{id}",
      async () => toWorker(await http("GET", `/api/workers/${id}`)),
      () => mockFile("worker")),

    // GET /api/shifts/{id} (live only: used to pick up a shift the server already has open)
    shift: async (id) => toShift(await http("GET", `/api/shifts/${id}`)),

    // GET /api/health -> {seed_id}: changes every time the demo data is reset with seed.py
    health: () => (SOURCE === "mock" ? Promise.resolve({ ok: true, seed_id: null }) : http("GET", "/api/health", null, 8000)),

    // POST /api/shifts/checkin (worker_id, selfie, lat, lng) -> Shift
    async checkin({ workerId, selfie, lat, lng, takenAt }) {
      if (!navigator.onLine || (SOURCE === "mock" && demo().checkin === "offline")) throw apiError("offline");
      return call("POST /api/shifts/checkin", () => {
        const f = new FormData();
        f.append("worker_id", workerId);
        f.append("selfie", selfie, "selfie.jpg");
        if (lat != null) { f.append("lat", lat); f.append("lng", lng); }
        if (takenAt) f.append("taken_at", takenAt); // offline check-ins keep their real time
        return http("POST", "/api/shifts/checkin", f).then(toShift);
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

    // POST /api/shifts/{id}/checkout (end time) -> sealed Shift
    checkout: (shift, end, setByWorker) => call("POST /api/shifts/{id}/checkout",
      () => http("POST", `/api/shifts/${shift.id}/checkout`, { end, set_by_worker: !!setByWorker }).then(toShift),
      async () => { await sleep(700); const s = await mockFile("checkout");
        return { ...s, id: shift.id, start: shift.start, end, end_set_by: setByWorker ? "worker" : "device" }; }),

    // GET /api/workers/{id}/shifts?month=YYYY-MM -> [Shift]
    shifts: (workerId, month) => call("GET /api/workers/{id}/shifts",
      async () => (await http("GET", `/api/workers/${workerId}/shifts?month=${month}`)).map(toShift),
      async () => { await sleep(250); return (await mockFile("shifts"))[month] || []; }),

    // POST /api/payslips (worker id, photo, month) -> figures + missing + pay check
    payslip: (photo, month, workerId) => call("POST /api/payslips", async () => {
      const f = new FormData();
      if (workerId != null) f.append("worker_id", workerId);
      f.append("photo", photo, "payslip.jpg");
      f.append("month", month);
      return toPayslip(await http("POST", "/api/payslips", f, 60000));
    }, async () => {
      await sleep(1600);
      const all = await mockFile("payslip"), scenario = demo().payslip || "owed";
      if (scenario === "unreadable") throw apiError("photo_unreadable");
      return { ...all[scenario], month };
    }),

    // POST /api/payslips/{id}/check {figures: {basic, ot_hours, ...}} after the worker edits -> pay check
    recheck: (payslip, figures) => call("POST /api/payslips/{id}/check", async () => {
      const api = {};
      for (const f of figures) {
        const k = FIGS.find(([key]) => key === f.key)?.[1];
        if (k) api[k] = Number.isFinite(f.value) ? f.value : null;
      }
      const p = await http("POST", `/api/payslips/${payslip.payslip_id}/check`, { figures: api });
      return toCheck(p.check, p.month);
    }, async () => { await sleep(700); return payslip.check; }),

    // POST /api/shifts/{id}/voice (audio, language) -> { text, english, facts }. Screen comes on Day 2.
    voice: (shiftId, audio, language) => call("POST /api/shifts/{id}/voice", () => {
      const f = new FormData();
      const ext = /mp4|m4a/.test(audio.type) ? "m4a" : /ogg/.test(audio.type) ? "ogg" : "webm";
      f.append("audio", audio, `voice.${ext}`);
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
  };
})();
