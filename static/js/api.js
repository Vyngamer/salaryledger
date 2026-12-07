// Saksi API client. Talks to Person B's Flask API, or to static/mock/ until it is live.
// Switch: add ?mock=0 to the URL (remembered), or ?mock=1 to go back to mock data.
(function () {
  const qs = new URLSearchParams(location.search);
  if (qs.has("mock")) localStorage.setItem("saksi.mock", qs.get("mock"));
  const MOCK = (localStorage.getItem("saksi.mock") ?? "1") !== "0";
  const BASE = localStorage.getItem("saksi.apiBase") || ""; // same origin by default

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const cache = {};
  async function mock(name) {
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
  // AI routes (voice, payslip) can take ~30 s, so they get a longer timeout than the rest.
  async function http(method, path, body, timeoutMs = 20000) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    const opts = { method, signal: ctrl.signal };
    if (body instanceof FormData) opts.body = body;
    else if (body) { opts.body = JSON.stringify(body); opts.headers = { "Content-Type": "application/json" }; }
    let r;
    try { r = await fetch(BASE + path, opts); }
    catch (e) { if (e.name === "AbortError") throw apiError("timeout"); throw e; }
    finally { clearTimeout(timer); }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(data.error || `HTTP ${r.status}`); e.code = data.error; e.data = data; throw e; }
    return data;
  }
  function apiError(code, message) { const e = new Error(message || code); e.code = code; return e; }

  // Distance in metres between two lat/lng points.
  function distanceM(a, b) {
    const R = 6371000, rad = (x) => (x * Math.PI) / 180;
    const dLat = rad(b.lat - a.lat), dLng = rad(b.lng - a.lng);
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(dLng / 2) ** 2;
    return Math.round(2 * R * Math.asin(Math.sqrt(h)));
  }
  const nowLocal = () => { const d = new Date(); d.setSeconds(0, 0); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };

  window.API = {
    MOCK, distanceM, nowLocal, demo,

    async worker(id) {
      if (MOCK) return mock("worker");
      return http("GET", `/api/workers/${id}`); // GUESS: not in the API list yet
    },

    // POST /api/shifts/checkin  (worker id, selfie, lat, lng) -> Shift
    async checkin({ workerId, selfie, lat, lng, takenAt }) {
      if (!navigator.onLine || demo().checkin === "offline") throw apiError("offline");
      if (MOCK) {
        await sleep(900);
        if (demo().checkin === "unclear") throw apiError("photo_unclear");
        const s = await mock("checkin");
        const w = await mock("worker");
        s.start = takenAt || nowLocal();
        if (lat != null) s.distance_m = distanceM(w.site, { lat, lng });
        s.on_site = demo().checkin === "away" ? false
          : demo().checkin === "onsite" ? true
          : lat == null ? null : s.distance_m <= w.site.radius_m;
        if (demo().checkin === "away" && (s.distance_m ?? 0) <= w.site.radius_m) s.distance_m = 2400;
        if (demo().checkin === "onsite") s.distance_m = 42;
        return s;
      }
      const f = new FormData();
      f.append("worker_id", workerId);
      f.append("selfie", selfie, "selfie.jpg");
      if (lat != null) { f.append("lat", lat); f.append("lng", lng); }
      if (takenAt) f.append("taken_at", takenAt); // GUESS: lets queued offline check-ins keep their real time
      return http("POST", "/api/shifts/checkin", f);
    },

    // POST /api/shifts/{id}/checkout  (end time) -> sealed Shift
    async checkout(shift, end, setByWorker) {
      if (MOCK) {
        await sleep(700);
        const s = await mock("checkout");
        return { ...s, id: shift.id, start: shift.start, end, end_set_by: setByWorker ? "worker" : "device" };
      }
      return http("POST", `/api/shifts/${shift.id}/checkout`, { end, set_by_worker: !!setByWorker });
    },

    // GET /api/workers/{id}/shifts?month=YYYY-MM -> [Shift]
    async shifts(workerId, month) {
      if (MOCK) { await sleep(250); return (await mock("shifts"))[month] || []; }
      return http("GET", `/api/workers/${workerId}/shifts?month=${month}`);
    },

    // POST /api/payslips  (photo, month) -> figures + pay check
    async payslip(photo, month) {
      if (MOCK) {
        await sleep(1600);
        const all = await mock("payslip");
        const scenario = demo().payslip || "owed";
        if (scenario === "unreadable") throw apiError("photo_unreadable");
        return { ...all[scenario], month };
      }
      const f = new FormData();
      f.append("photo", photo, "payslip.jpg");
      f.append("month", month);
      return http("POST", "/api/payslips", f, 60000);
    },

    // POST /api/shifts/{id}/voice  (audio, language) -> { text, english, facts: { start, end, break_min, issue } }
    // Not wired to a screen yet (Day 2). facts.end can pre-fill the forgot-check-out end time.
    async voice(shiftId, audio, language) {
      if (MOCK) { await sleep(2500); return mock("voice"); }
      const f = new FormData();
      f.append("audio", audio, "voice.webm");
      f.append("language", language);
      return http("POST", `/api/shifts/${shiftId}/voice`, f, 60000);
    },

    // GUESS: re-run the check after the worker edits figures. Not in B's list yet.
    async recheck(payslip, figures) {
      if (MOCK) { await sleep(700); return payslip.check; }
      return http("POST", `/api/payslips/${payslip.payslip_id}/check`, { figures });
    },

    async caseSummary(workerId) {
      if (MOCK) return mock("summary");
      return http("GET", `/api/workers/${workerId}/case-summary`); // GUESS
    },

    // POST /api/cases  (NGO) -> case id + status
    async shareCase(workerId, ngo, shared) {
      if (MOCK) { await sleep(1000); const c = await mock("case"); return { ...c, ngo, shared, created: nowLocal() }; }
      return http("POST", "/api/cases", { worker_id: workerId, ngo, shared });
    },
  };
})();
