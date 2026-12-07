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
    const opts = { method, signal: ctrl.signal };
    if (body instanceof FormData) opts.body = body;
    else if (body) { opts.body = JSON.stringify(body); opts.headers = { "Content-Type": "application/json" }; }
    let r;
    try { r = await fetch(BASE + path, opts); }
    catch (e) {
      if (e.name === "AbortError") throw apiError("timeout");
      throw apiError(navigator.onLine ? "unreachable" : "offline", e.message);
    }
    finally { clearTimeout(timer); }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw apiError(data.error || `http_${r.status}`, data.message || `${method} ${path}: HTTP ${r.status}`, r.status);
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

  window.API = {
    SOURCE, BASE, MOCK: SOURCE === "mock", fallbacks, distanceM, nowLocal, demo,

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

    // POST /api/shifts/{id}/checkout (end time) -> sealed Shift
    checkout: (shift, end, setByWorker) => call("POST /api/shifts/{id}/checkout",
      () => http("POST", `/api/shifts/${shift.id}/checkout`, { end, set_by_worker: !!setByWorker }),
      async () => { await sleep(700); const s = await mockFile("checkout");
        return { ...s, id: shift.id, start: shift.start, end, end_set_by: setByWorker ? "worker" : "device" }; }),

    // GET /api/workers/{id}/shifts?month=YYYY-MM -> [Shift]
    shifts: (workerId, month) => call("GET /api/workers/{id}/shifts",
      () => http("GET", `/api/workers/${workerId}/shifts?month=${month}`),
      async () => { await sleep(250); return (await mockFile("shifts"))[month] || []; }),

    // POST /api/payslips (photo, month) -> figures + missing + pay check
    payslip: (photo, month) => call("POST /api/payslips", () => {
      const f = new FormData();
      f.append("photo", photo, "payslip.jpg");
      f.append("month", month);
      return http("POST", "/api/payslips", f, 60000);
    }, async () => {
      await sleep(1600);
      const all = await mockFile("payslip"), scenario = demo().payslip || "owed";
      if (scenario === "unreadable") throw apiError("photo_unreadable");
      return { ...all[scenario], month };
    }),

    // GUESS: re-run the check after the worker edits figures. Not in the API list yet.
    recheck: (payslip, figures) => call("POST /api/payslips/{id}/check",
      () => http("POST", `/api/payslips/${payslip.payslip_id}/check`, { figures }),
      async () => { await sleep(700); return payslip.check; }),

    // POST /api/shifts/{id}/voice (audio, language) -> { text, english, facts }. Screen comes on Day 2.
    voice: (shiftId, audio, language) => call("POST /api/shifts/{id}/voice", () => {
      const f = new FormData();
      f.append("audio", audio, "voice.webm");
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
