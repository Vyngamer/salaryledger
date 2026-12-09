// Saksi worker app: screens, routing and local state.
(function () {
  // Worker id comes from sign-up (profile). 3 = demo worker Rahim until then.
  let WORKER_ID = (() => { try { return JSON.parse(localStorage.getItem("saksi.profile"))?.worker_id ?? 3; } catch { return 3; } })();
  const $ = (sel, el = document) => el.querySelector(sel);
  const main = $("#main");
  let STR = {};   // English screen text
  let L2 = {};    // the worker's own language, shown under English where the design is bilingual
  let LANG = "en";
  let worker = null;

  // ---------- text ----------
  // A worker who picked Bengali, Tamil, Burmese or Chinese sees the whole app in that language (English only
  // where a line has no translation yet). The EN / own-language switch in the app bar flips to English.
  const native = () => LANG !== "en" && showL2();
  function t(key, vars = {}) {
    let s = (native() && L2[key]) || STR[key] || key;
    for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, v);
    return s;
  }
  // Second line under English labels. Not used any more: the whole app shows one language (t() above).
  // Kept so screens can still call it; always "".
  function l2() { return ""; }
  // EN / বাংলা switch in the app bar: true = the worker's own language, false = English.
  function showL2() { try { return JSON.parse(localStorage.getItem("saksi.showL2") ?? "true"); } catch { return true; } }
  async function setLang(code) {
    LANG = code; store.set("lang", code);
    L2 = code === "en" ? {} : await fetch(`/static/i18n/${code}.json`).then((r) => (r.ok ? r.json() : {})).catch(() => ({}));
    document.documentElement.lang = code;
  }
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  // Dates and times in the worker's language, with 0-9 digits so they match the dollar amounts.
  const LOCALES = { bn: "bn-u-nu-latn", ta: "ta-u-nu-latn", my: "my-u-nu-latn", zh: "zh-SG" };
  const loc = () => (native() && LOCALES[LANG]) || "en-SG";
  const money = (n) => "$" + Number(n).toLocaleString("en-SG", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const d = (iso) => new Date(iso);
  const time = (iso) => iso ? d(iso).toLocaleTimeString("en-SG", { hour: "numeric", minute: "2-digit" }) /* short "8:02 am" in every language */ : "—";
  // Dates in the worker's language. Phones' browsers know Bengali, Tamil and Chinese date names, but Chrome has
  // none for Burmese (it falls back to English), so Burmese names come from this table (CLDR's, with 0-9 digits).
  const MY_DATES = {
    month: ["ဇန်နဝါရီ", "ဖေဖော်ဝါရီ", "မတ်", "ဧပြီ", "မေ", "ဇွန်", "ဇူလိုင်", "ဩဂုတ်", "စက်တင်ဘာ", "အောက်တိုဘာ", "နိုဝင်ဘာ", "ဒီဇင်ဘာ"],
    monthShort: ["ဇန်", "ဖေ", "မတ်", "ဧ", "မေ", "ဇွန်", "ဇူ", "ဩ", "စက်", "အောက်", "နို", "ဒီ"],
    weekday: ["တနင်္ဂနွေ", "တနင်္လာ", "အင်္ဂါ", "ဗုဒ္ဓဟူး", "ကြာသပတေး", "သောကြာ", "စနေ"],
  };
  const hasDates = (code) => { try { return Intl.DateTimeFormat.supportedLocalesOf([code]).length > 0; } catch { return false; } };
  function fmtDate(dt, opts) {
    if (!(native() && LANG === "my" && !hasDates("my"))) return dt.toLocaleDateString(loc(), opts);
    const parts = [];
    if (opts.weekday) parts.push(MY_DATES.weekday[dt.getDay()]);
    if (opts.day) parts.push(String(dt.getDate()));
    if (opts.month) parts.push((opts.month === "long" ? MY_DATES.month : MY_DATES.monthShort)[dt.getMonth()]);
    if (opts.year) parts.push(String(dt.getFullYear()));
    return parts.join(" ");
  }
  const dayLabel = (iso) => fmtDate(d(iso), { weekday: "long", day: "numeric", month: "short" });
  const monthLabel = (ym) => fmtDate(new Date(ym + "-01T00:00"), { month: "long", year: "numeric" });
  const hours = (s) => s.end ? Math.max(0, (d(s.end) - d(s.start)) / 3.6e6 - (s.break_min || 0) / 60) : 0;
  const fmtH = (h) => (Math.round(h * 10) / 10).toString();
  const thisMonth = () => API.today().slice(0, 7);
  // "12h 38m" from hours
  const hm = (h) => { const m = Math.round(h * 60); return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`; };
  const ymd = (dt) => `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;

  // ---------- local state ----------
  const store = {
    get(k, def) { try { return JSON.parse(localStorage.getItem("saksi." + k)) ?? def; } catch { return def; } },
    set(k, v) { localStorage.setItem("saksi." + k, JSON.stringify(v)); },
  };
  // openShift: the shift the worker is on now; localShifts: shifts made on this phone (shown in My record).
  const state = {
    get openShift() { return store.get("openShift", null); },
    set openShift(v) { store.set("openShift", v); },
    get localShifts() { return store.get("localShifts", []); },
    addLocal(s) { const l = state.localShifts.filter((x) => x.id !== s.id); l.push(s); store.set("localShifts", l); },
    get queue() { return store.get("queue", []); },
    set queue(v) { store.set("queue", v); },
  };

  // ---------- ui helpers ----------
  // In live mode show the real error so problems with the API are easy to spot.
  const errText = (e) => (API.SOURCE !== "mock" && e?.message ? `${t("error_generic")} (${e.message})` : t("error_generic"));
  function toast(msg, ms = 2600) {
    const el = document.createElement("div");
    el.className = "toast"; el.textContent = msg;
    document.body.appendChild(el);
    setTimeout(() => el.remove(), ms);
  }
  // Bottom sheets. Every sheet closes with ✕, a tap outside it, Escape, or the phone's Back button: opening one
  // adds a history entry with the same address, so Back takes that entry away and closes the sheet instead of
  // leaving the screen. Closing it any other way removes the entry again, unless the app has already moved on
  // (a new screen or another sheet), so Back never jumps somewhere unexpected.
  let sheetSeq = 0;
  function sheet(html, bind) {
    const id = `${++sheetSeq}.${Date.now()}`;
    const bg = document.createElement("div");
    bg.className = "sheet-bg";
    bg.innerHTML = `<div class="sheet" role="dialog" aria-modal="true"><button class="sheet-x" aria-label="${t("close")}">✕</button>${html}</div>`;
    const close = () => {
      if (!bg.isConnected) return;
      bg.remove();
      setTimeout(() => { if (history.state?.sheet === id) history.back(); }, 0);
    };
    bg.closeSheet = close;
    bg.addEventListener("click", (e) => { if (e.target === bg || e.target.closest(".sheet-x")) close(); });
    try { history.pushState({ ...(history.state || {}), sheet: id }, ""); } catch { /* history unavailable: ✕ still works */ }
    document.body.appendChild(bg);
    bind?.(bg.firstElementChild, close);
    return bg;
  }
  // Back button (or swipe back) while a sheet is open: the sheet's entry is gone, so just take the sheet away.
  window.addEventListener("popstate", () => document.querySelectorAll(".sheet-bg").forEach((b) => b.remove()));
  function setTop({ title, back, sub } = {}) {
    $("#topbar").innerHTML = `
      ${back ? `<button class="back" aria-label="${t("back")}" ${typeof back === "string" ? `data-go="${back}"` : ""}>←</button>` : ""}
      ${title ? `<div><h2>${esc(title)}</h2>${sub ? `<div class="bi">${sub}</div>` : ""}</div>` : `<div class="brand">Saks<b>i</b></div>`}
      <div class="spacer"></div>`;
    if (typeof back === "function") $("#topbar .back").onclick = back;
  }
  function setTab(name) {
    document.querySelectorAll(".tabbar a").forEach((a) => a.classList.toggle("active", a.dataset.tab === name));
    $(".tabbar").hidden = !name;
    paintDot();
  }

  // ---------- pay claim answers (claims.py notifications) ----------
  // Checked on start and every 60 s while the app is open (worker profiles only). The last list is kept so
  // Today shows its banner without waiting; a push notification (sw.js) brings the worker here too.
  let NOTES = [];
  const unread = (kind) => NOTES.filter((n) => !n.read_at && n.kind === kind);
  const isWorkerProfile = () => { const p = store.get("profile", null); return !!p && (!p.role || p.role === "worker"); };
  function noteBanners() {
    const bad = unread("claim_unsuccessful"), ok = unread("claim_approved");
    return bad.map((n) => `<button class="status-banner bad note-bn" data-go="#next/${esc(n.raise_id)}"><div class="icon">⚠</div><div style="flex:1"><b>${t("cl_banner_unsuccessful", { month: esc(monthLabel(n.month)) })}</b></div><span>›</span></button>`).join("")
      + ok.map((n) => `<button class="status-banner ok note-bn" data-go="#claim/${esc(n.raise_id)}"><div class="icon">✓</div><div style="flex:1"><b>${t("cl_approved_banner", { month: esc(monthLabel(n.month)) })}</b></div><span>›</span></button>`).join("");
  }
  // Red dot on the Payslip tab while a "not approved" answer is unread.
  function paintDot() {
    const a = document.querySelector('.tabbar a[data-tab="payslip"]');
    if (!a) return;
    const on = unread("claim_unsuccessful").length > 0;
    let dot = a.querySelector(".tab-dot");
    if (on && !dot) { dot = document.createElement("i"); dot.className = "tab-dot"; a.appendChild(dot); }
    if (!on && dot) dot.remove();
  }
  async function pollNotes() {
    if (API.MOCK || !isWorkerProfile() || document.hidden || !navigator.onLine) return;
    try { NOTES = await API.notifications(WORKER_ID); } catch { return; }
    // Keep this phone's past check up to date with the claim's answer.
    NOTES.forEach((n) => { if (n.month && payChecks()[n.month]?.raise_id === n.raise_id) saveCheck(n.month, { stage: n.stage }); });
    const box = $("#noteBanners");
    if (box) box.innerHTML = noteBanners();
    paintDot();
  }
  let notesTimer = null;
  function startNotes() {
    pollNotes();
    clearInterval(notesTimer);
    notesTimer = setInterval(pollNotes, 60000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) pollNotes(); });
  }
  // Mark the answer for this claim as seen (What to do next, or the approved screen).
  async function markRead(raiseId) {
    if (API.MOCK || !isWorkerProfile()) return;
    if (!NOTES.some((n) => String(n.raise_id) === String(raiseId))) {
      try { NOTES = await API.notifications(WORKER_ID); } catch { return; }
    }
    NOTES.filter((n) => String(n.raise_id) === String(raiseId) && !n.read_at).forEach((n) => {
      n.read_at = API.now();
      API.notificationRead(n.id).catch(() => {});
    });
    paintDot();
  }
  // The id after "#next/", "#claim/" or "#lesson?".
  const hashId = () => decodeURIComponent((location.hash.split(/[?/]/)[1] || "").trim());
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") [...document.querySelectorAll(".sheet-bg")].pop()?.closeSheet(); });
  document.addEventListener("click", (e) => {
    const go = e.target.closest("[data-go]");
    if (go) { e.preventDefault(); if (location.hash === go.dataset.go) route(); else location.hash = go.dataset.go; }
  });

  // Shrink a photo to a JPEG blob (for upload) and a small data URL (for preview/offline queue).
  async function prepPhoto(file, max = 960) {
    const img = await new Promise((res, rej) => {
      const i = new Image(); i.onload = () => res(i); i.onerror = rej; i.src = URL.createObjectURL(file);
    });
    const scale = Math.min(1, max / Math.max(img.width, img.height));
    const c = document.createElement("canvas");
    c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale);
    const ctx = c.getContext("2d");
    ctx.drawImage(img, 0, 0, c.width, c.height);
    // Clarity check (GUESS at a simple heuristic): too dark, too bright, or flat = unclear.
    const s = document.createElement("canvas"); s.width = s.height = 48;
    const sc = s.getContext("2d"); sc.drawImage(img, 0, 0, 48, 48);
    const px = sc.getImageData(0, 0, 48, 48).data;
    let sum = 0, sq = 0, n = px.length / 4;
    for (let i = 0; i < px.length; i += 4) { const y = 0.299 * px[i] + 0.587 * px[i + 1] + 0.114 * px[i + 2]; sum += y; sq += y * y; }
    const mean = sum / n, sd = Math.sqrt(sq / n - mean * mean);
    const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.82));
    const small = document.createElement("canvas");
    const s2 = Math.min(1, 360 / Math.max(img.width, img.height));
    small.width = Math.round(img.width * s2); small.height = Math.round(img.height * s2);
    small.getContext("2d").drawImage(img, 0, 0, small.width, small.height);
    URL.revokeObjectURL(img.src);
    return { blob, dataUrl: small.toDataURL("image/jpeg", 0.7), unclear: mean < 30 || mean > 245 || sd < 6 };
  }
  const dataUrlToBlob = async (u) => (await fetch(u)).blob();

  function getLocation() {
    return new Promise((resolve, reject) => {
      if (!("geolocation" in navigator)) return reject(Object.assign(new Error("unsupported"), { code: "unsupported" }));
      if (!window.isSecureContext) return reject(Object.assign(new Error("insecure"), { code: "insecure" }));
      navigator.geolocation.getCurrentPosition(
        (p) => resolve({ lat: p.coords.latitude, lng: p.coords.longitude, accuracy: Math.round(p.coords.accuracy) }),
        (err) => reject(Object.assign(new Error(err.message), { code: ["", "denied", "unavailable", "timeout"][err.code] || "unavailable" })),
        { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 }
      );
    });
  }

  // ---------- offline queue ----------
  let flushing = false; // "online" can fire more than once: never send the queue twice at the same time
  async function flushQueue() {
    const q = state.queue;
    if (flushing || !q.length || !navigator.onLine) return;
    flushing = true;
    const left = [];
    try {
      for (const item of q) {
        try {
          let s;
          try {
            s = await API.checkin({ ...item, selfie: item.selfieDataUrl ? await dataUrlToBlob(item.selfieDataUrl) : null,
              audio: item.audioDataUrl ? await dataUrlToBlob(item.audioDataUrl) : null });
          }
          catch (e) {
            // Already on the server (an earlier send got through): that counts as sent.
            if (e.code !== "already_checked_in" || !e.data?.open_shift_id) throw e;
            s = await API.shift(e.data.open_shift_id);
            if (s.start !== item.takenAt) throw e;
          }
          if (state.openShift?.queued && state.openShift.start === item.takenAt) state.openShift = s;
        } catch (e) {
          // The server will never take this one (too old, in the future, or inside the last shift): drop it.
          if (["checkin_too_old", "checkin_overlaps", "time_in_future"].includes(e.code)) {
            if (state.openShift?.queued && state.openShift.start === item.takenAt) state.openShift = null;
            toast(errText(e), 5000);
          } else left.push(item);
        }
      }
      state.queue = left;
    } finally { flushing = false; }
    if (left.length < q.length) { toast(t("queue_sent", { n: q.length - left.length })); route(); }
  }
  window.addEventListener("online", () => { renderOffline(); flushQueue(); });
  window.addEventListener("offline", renderOffline);
  function renderOffline() { $("#offline").hidden = navigator.onLine; }

  // ---------- screens ----------
  const screens = {};
  // Screens load data before drawing. If the worker has moved to another screen by the time a reply
  // comes back, the reply must not draw over it: still() is false once route() has run again.
  let view = 0;
  const here = () => { const v = view; return () => v === view; };

  // ---------- Today (dashboard, Figma "7 · Dashboard") ----------
  // Off shift: selfie (step 1), optional voice note (step 2) and location (step 3) on one card, then
  // "Check in at 7:58 am". On shift: timer, voice note and check-out.
  let ci = { photo: null, loc: null, locState: "idle", locErr: null, voice: { state: "idle" } };
  let recorder = null;
  const resetCi = () => { ci = { photo: null, loc: null, locState: "idle", locErr: null, voice: { state: "idle" } }; };
  const biLine = (key, vars) => { const b = l2(key, vars); return b ? `<div class="bi">${b}</div>` : ""; };
  const withL2 = (text, key) => { const b = l2(key); return b ? `${text} · ${b}` : text; };
  const LANG_NATIVE = { bn: "বাংলা", ta: "தமிழ்", my: "မြန်မာ", zh: "中文" };
  const greetKey = () => { const h = new Date().getHours(); return h < 12 ? "good_morning" : h < 18 ? "good_afternoon" : "good_evening"; };
  const mmss = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  const ICON = {
    mic: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>`,
    stop: `<svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>`,
    pin: `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 21s7-6.2 7-11.5A7 7 0 0 0 5 9.5C5 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/></svg>`,
    clock: `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>`,
    clockBig: `<svg viewBox="0 0 24 24" width="34" height="34" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>`,
    cash: `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2"><rect x="2.5" y="6" width="19" height="12" rx="2"/><circle cx="12" cy="12" r="2.5"/><path d="M6 9.5v5M18 9.5v5"/></svg>`,
    doc: `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 16h6"/></svg>`,
    cam: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/></svg>`,
  };

  // ---------- Today (dashboard) ----------
  // New user (no shifts yet): "Welcome", How Saksi works, month at 0h. After a few weeks: progress bars,
  // pay estimate and the last 3 shifts with "See all" (My shifts). Check in opens the check-in screen.
  const profile = () => store.get("profile", {}) || {};
  const basicPay = () => Number(profile().basic_monthly || worker.basic_monthly || 0);
  // Employment Act: hourly basic = 12 x monthly basic / (52 x 44); overtime = 1.5 x hourly.
  const otRate = () => (12 * basicPay()) / (52 * 44) * 1.5;
  // Overtime as the rules engine counts it: the server sends each saved shift's ot_hours (past 8 h a day or 44 h a
  // week). A shift not on the server yet (just checked out, offline) shows the hours past the normal day.
  const otOf = (s) => !s.end ? 0 : typeof s.ot_hours === "number" ? s.ot_hours : Math.max(0, hours(s) - (profile().hours_per_day || 8));
  function monthTotals(all) {
    const done = all.filter((s) => s.end);
    return { worked: done.reduce((a, s) => a + hours(s), 0), ot: done.reduce((a, s) => a + otOf(s), 0), days: new Set(done.map((s) => s.start.slice(0, 10))).size };
  }
  // Next payday on the worker's pay day (default 7th), after today.
  function nextPayday() {
    const day = profile().pay_day || 7, td = d(API.today() + "T00:00");
    let p = new Date(td.getFullYear(), td.getMonth(), day);
    if (p <= td) p = new Date(td.getFullYear(), td.getMonth() + 1, day);
    return { date: p, label: fmtDate(p, { day: "numeric", month: "short" }), inDays: Math.round((p - td) / 864e5) };
  }
  const dayShort = (iso) => fmtDate(d(iso), { weekday: "short", day: "numeric" });
  const roundDollars = (n) => "$" + Math.round(n).toLocaleString("en-SG");

  screens.home = async () => {
    $("#topbar").hidden = true; setTab("home");
    const open = state.openShift;
    main.innerHTML = `<div class="card"><div class="spinner dark"></div></div>`;
    const still = here();
    const month = thisMonth();
    let list = [];
    try { list = await API.shifts(WORKER_ID, month); } catch { /* offline: show local only */ }
    if (!still()) return;
    const all = mergeLocal(list, month);
    const fresh = !all.length && !state.localShifts.length && !open; // brand-new user
    const q = state.queue.length;
    const first = esc(worker.name.split(" ")[0]);
    const titleKey = fresh ? "welcome_name" : greetKey();
    const forgot = open && open.start.slice(0, 10) < API.today();
    // GUESS: Sunday is the rest day (days_per_week up to 6)
    const restToday = d(API.today() + "T12:00").getDay() === 0 && (profile().days_per_week || 6) <= 6;

    main.innerHTML = `
      <div>
        <p class="muted small">${esc(fmtDate(d(API.today() + "T12:00"), { weekday: "short", day: "numeric", month: "short" }).replace(",", ""))}</p>
        <h1>${t(titleKey, { name: first })}</h1>
        ${biLine(titleKey, { name: first })}
      </div>
      <div id="noteBanners" class="stack">${noteBanners()}</div>
      ${q ? `<div class="status-banner warn"><div class="icon">⏳</div><div><h3>${t("queue_title", { n: q })}</h3><p class="small">${t("queue_body")}</p></div></div>` : ""}
      ${forgot ? forgotCard(open) : open ? onShiftCard(open) : checkinCard()}
      ${restToday && !open ? restDayCard() : ""}
      ${open ? "" : fresh ? howCard() : ""}
      ${open ? "" : monthCard(all, fresh)}
      ${open || fresh ? "" : recentCard(all)}
      ${open ? "" : safetyCard()}`;

    if (open && !forgot) bindOnShift(open);
    if (!open) API.safetyProgress(WORKER_ID).then((p) => {
      const sub = $("#sfSub");
      if (sub && still()) sub.textContent = t("sf_home_sub", { n: p.done.length, total: p.total });
    }).catch(() => {});
  };

  // ---------- Safety lessons (safety.py): list, one lesson with its quiz ----------
  // Short lessons for work near cranes, heavy vehicles, heights and heat. The server grades the quiz (the app
  // never has the answers); a lesson is done when every answer is right. Not an official course: the screen says so.
  function safetyCard() {
    return `
      <button class="card sf-card" data-go="#safety"><span class="sf-ic">🦺</span>
        <div style="flex:1;min-width:0"><b>${t("sf_title")}</b><div class="tiny" id="sfSub">${t("sf_home_sub_start")}</div></div><span class="muted">→</span></button>`;
  }
  const safetyFail = (e) => {
    main.innerHTML = `<div class="status-banner bad"><div class="icon">⚠</div><div><h2>${t("error_generic")}</h2>${API.SOURCE !== "mock" && e?.message ? `<p class="small">${esc(e.message)}</p>` : ""}</div></div>
      <button class="btn primary" id="sfRetry">${t("try_again")}</button>`;
    $("#sfRetry").onclick = route;
  };
  screens.safety = async () => {
    setTop({ title: t("sf_title"), back: "#home" }); setTab(null);
    main.innerHTML = `<div class="card"><div class="spinner dark"></div></div>`;
    const still = here();
    let L, P;
    try { [L, P] = await Promise.all([API.safetyLessons(LANG), API.safetyProgress(WORKER_ID)]); }
    catch (e) { if (still()) safetyFail(e); return; }
    if (!still()) return;
    const done = new Map(P.done.map((x) => [x.lesson, x]));
    const total = L.lessons.length || P.total || 0;
    const pct = total ? Math.round((done.size / total) * 100) : 0;
    main.innerHTML = `
      <p class="small muted">${t("sf_intro")}</p>
      <div class="card sum"><div class="r"><span>${t("sf_progress")}</span><b>${t("sf_done_n", { n: done.size, total })}</b></div>
        <div class="bar"><span class="g" style="width:${pct}%"></span></div></div>
      ${L.lessons.map((x) => `
        <button class="card sf-card" data-go="#lesson?${esc(x.id)}"><span class="sf-ic">${esc(x.icon)}</span>
          <div style="flex:1;min-width:0"><b>${esc(x.title)}</b><div class="tiny">${esc(x.summary)}</div>${x.for_you ? `<span class="tag amber">${t("sf_for_you")}</span>` : ""}</div>
          ${done.has(x.id) ? `<span class="tag green">✓ ${t("sf_done")}</span>` : `<span class="muted">→</span>`}</button>`).join("")}
      ${L.courses?.length ? `<div class="card stack small"><b>${t("sf_courses")}</b><p class="tiny">${t("sf_courses_intro")}</p>
        ${L.courses.map((c) => `<div class="sf-course"><b>${esc(c.name)}</b><div class="tiny">${esc(c.who)}</div></div>`).join("")}
        ${L.records_url ? `<a class="link-btn" href="${esc(L.records_url)}" target="_blank" rel="noopener">${t("sf_records")}</a>` : ""}</div>` : ""}
      <div class="status-banner warn"><div class="icon">📣</div><div><p class="small">${t("sf_report")}</p></div></div>
      <p class="tiny muted">${t("sf_not_official")}${L.ai_translated ? ` ${t("sf_ai_note")}` : ""}</p>`;
  };
  screens.lesson = async () => {
    const id = decodeURIComponent((location.hash.split("?")[1] || "").trim());
    setTop({ title: t("sf_title"), back: "#safety" }); setTab(null);
    main.innerHTML = `<div class="card"><div class="spinner dark"></div></div>`;
    const still = here();
    let L, P;
    try { [L, P] = await Promise.all([API.safetyLessons(LANG), API.safetyProgress(WORKER_ID)]); }
    catch (e) { if (still()) safetyFail(e); return; }
    if (!still()) return;
    const x = L.lessons.find((l) => l.id === id);
    if (!x) { location.hash = "#safety"; return; }
    const doneBefore = P.done.some((d) => d.lesson === x.id);
    const picks = x.quiz.map(() => null);
    main.innerHTML = `
      <div><span class="sf-big">${esc(x.icon)}</span><h1>${esc(x.title)}</h1><p class="muted small">${esc(x.summary)}</p>
        ${doneBefore ? `<span class="tag green">✓ ${t("sf_done")}</span>` : ""}</div>
      <div class="card how">${x.points.map((p, i) => `<div class="how-step"><span class="num">${i + 1}</span><div class="small">${esc(p)}</div></div>`).join("")}</div>
      <div><h2>${t("sf_quiz")}</h2><p class="small muted">${t("sf_quiz_intro", { n: x.quiz.length })}</p></div>
      ${x.quiz.map((q, qi) => `
        <div class="card stack sf-q" data-q="${qi}"><b>${qi + 1}. ${esc(q.q)}</b>
          ${q.options.map((o, oi) => `<button class="choice" data-o="${oi}">${esc(o)}</button>`).join("")}
          <span class="tiny err-txt" hidden>${t("sf_wrong")}</span></div>`).join("")}
      <div id="sfRes"></div>
      <div class="ob-foot sticky"><button class="btn primary" id="sfCheck">${t("sf_check")}</button></div>`;
    main.querySelectorAll(".sf-q").forEach((card) => card.addEventListener("click", (e) => {
      const b = e.target.closest("[data-o]"); if (!b) return;
      picks[Number(card.dataset.q)] = Number(b.dataset.o);
      card.querySelectorAll(".choice").forEach((c) => c.classList.toggle("on", c === b));
      card.classList.remove("bad"); card.querySelector(".err-txt").hidden = true;
    }));
    const btn = $("#sfCheck");
    btn.onclick = async () => {
      if (picks.some((p) => p === null)) { toast(t("sf_pick_all")); return; }
      btn.innerHTML = `<div class="spinner"></div>`;
      try {
        const r = await API.safetySubmit(WORKER_ID, x.id, picks);
        if (!still()) return;
        if (r.passed) return lessonDone(L, x, P);
        r.wrong.forEach((qi) => { const c = main.querySelector(`.sf-q[data-q="${qi}"]`); if (!c) return; c.classList.add("bad"); c.querySelector(".err-txt").hidden = false; });
        $("#sfRes").innerHTML = `<div class="status-banner warn"><div class="icon">↺</div><div><p class="small">${t("sf_failed", { n: r.wrong.length })}</p></div></div>`;
        main.querySelector(".sf-q.bad")?.scrollIntoView({ behavior: "smooth", block: "center" });
      } catch (e) { toast(errText(e)); }
      btn.textContent = t("sf_check");
    };
  };
  function lessonDone(L, x, P) {
    window.scrollTo(0, 0);
    const done = new Set([...P.done.map((d) => d.lesson), x.id]);
    const next = L.lessons.find((l) => !done.has(l.id));
    main.innerHTML = `
      <div class="done-ic">✓</div>
      <div><h1>${t("sf_passed")}</h1><p class="muted small">${esc(x.title)} · ${t("sf_done_n", { n: done.size, total: L.lessons.length })}</p></div>
      <div class="ob-foot sticky">
        ${next ? `<button class="btn primary" data-go="#lesson?${esc(next.id)}">${t("sf_next")}: ${esc(next.title)}</button>` : ""}
        <button class="btn ${next ? "white" : "primary"}" data-go="#safety">${t("sf_back_list")}</button>
      </div>`;
  }

  function checkinCard() {
    return `
      <div class="ci-dark">
        <div class="row between"><span class="site">${ICON.pin} ${esc(worker.site?.name || "")}</span><span class="pill">${t("not_checked_in")}</span></div>
        ${worker.schedule?.start ? `<p class="tiny dimw" id="startWin">${t("home_start_window", { start: time(API.today() + "T" + worker.schedule.start), until: time(API.today() + "T" + worker.schedule.until) })}</p>` : ""}
        <button class="btn primary" data-go="#checkin">${ICON.clock} ${withL2(t("check_in"), "check_in")}</button>
      </div>`;
  }

  function howCard() {
    return `
      <div class="card how">
        <h3>${t("how_title")}</h3>
        ${[1, 2, 3].map((n) => `<div class="how-step"><span class="num">${n}</span><div><b>${t("how_" + n)}</b><div class="tiny">${t("how_" + n + "_sub")}</div></div></div>`).join("")}
      </div>`;
  }

  function monthCard(all, fresh) {
    const p = profile(), tot = monthTotals(all), pay = nextPayday();
    const monthName = fmtDate(d(thisMonth() + "-01T00:00"), { month: "long" });
    // GUESS: the hours bar is measured against a full month of normal days (hours a day x working days in the month).
    const [y, m] = thisMonth().split("-").map(Number);
    const dim = new Date(y, m, 0).getDate();
    let workDays = 0; for (let i = 1; i <= dim; i++) if (new Date(y, m - 1, i).getDay() !== 0 || (p.days_per_week || 6) > 6) workDays++;
    const fullH = (p.hours_per_day || 8) * workDays;
    const bar = (v, max, cls) => `<div class="bar"><span class="${cls}" style="width:${Math.min(100, (v / max) * 100).toFixed(1)}%"></span></div>`;
    const otPay = Math.round(tot.ot * otRate());
    return `
      <div class="card month">
        <div class="row between"><h3>${t("month_so_far", { month: monthName })}</h3><span class="tiny">${t(tot.days === 1 ? "day_worked_1" : "days_worked", { n: tot.days })}</span></div>
        <div class="row between small"><span class="muted">${t("hours_worked")}</span><b>${Math.round(tot.worked)}h</b></div>
        ${bar(tot.worked, fullH, "g")}
        <div class="row between small"><span class="muted">${t("ot_legal")}</span><b class="${tot.ot > 72 ? "red" : "amber"}">${Math.round(tot.ot)}h</b></div>
        ${bar(tot.ot, 72, tot.ot > 72 ? "r" : "a")}
        <div class="pay-row">
          <span class="cash">${ICON.cash}</span>
          ${fresh ? `
            <div><div class="tiny">${t("basic_line", { amount: roundDollars(basicPay()) })}</div><b>${t("payday_on", { date: pay.label })}</b></div>
            <div class="tiny right">${t("est_later")}</div>` : `
            <div><div class="tiny">${t("payday_in", { date: pay.label, n: pay.inDays })}</div><b>${t("est_pay", { amount: roundDollars(basicPay() + otPay) })}</b></div>
            <div class="tiny right nw">${t("basic_short", { amount: roundDollars(basicPay()) })}<br>${t("ot_short", { amount: roundDollars(otPay) })}</div>`}
        </div>
      </div>`;
  }

  function recentCard(all) {
    const recent = all.filter((s) => s.end).slice(-3).reverse();
    if (!recent.length) return "";
    return `
      <div class="card recent">
        <div class="row between"><h3>${t("recent_shifts")}</h3><a href="#shifts" class="see-all">${t("see_all")}</a></div>
        ${recent.map((s) => shiftRow(s, "g")).join("")}
      </div>`;
  }

  // One line of a shift list: "Fri 11 | 8:02 am – 9:40 pm / 12h 38m worked | +4h 38m OT"
  function shiftRow(s, otCls) {
    return `<div class="srow">
      <span class="day">${esc(dayShort(s.start))}</span>
      <div class="mid"><b>${time(s.start)} – ${s.end ? time(s.end) : t("now")}</b><div class="tiny">${s.end ? t("worked_dur", { d: hm(hours(s)) }) : esc(s.site)}${s.rest_day ? " · " + t("rest_day") : ""}</div></div>
      ${s.end ? `<span class="ot ${otCls}">${t("ot_dur", { d: hm(otOf(s)) })}</span>` : ""}
    </div>`;
  }

  // ---------- My shifts ("See all") ----------
  let shiftsMonth = null;
  screens.shifts = async () => {
    setTop({ title: t("my_shifts"), back: "#home", sub: l2("my_shifts") }); setTab(null);
    const cur = thisMonth();
    // GUESS: months the worker can page through. Mock data has Nov and Dec; live shows the last 3 months.
    const months = [];
    { const [y, m] = cur.split("-").map(Number); for (let i = API.MOCK ? 1 : 2; i >= 0; i--) { const dt = new Date(y, m - 1 - i, 1); months.push(ymd(dt).slice(0, 7)); } }
    shiftsMonth = months.includes(shiftsMonth) ? shiftsMonth : cur;
    const i = months.indexOf(shiftsMonth);
    main.innerHTML = `
      <div class="card month-bar">
        <button id="prev" ${i <= 0 ? "disabled" : ""} aria-label="${t("prev_month")}">‹</button>
        <b>${esc(monthLabel(shiftsMonth))}</b>
        <button id="next" ${i >= months.length - 1 ? "disabled" : ""} aria-label="${t("next_month")}">›</button>
      </div>
      <div id="sl"><div class="card"><div class="spinner dark"></div></div></div>`;
    $("#prev").onclick = () => { shiftsMonth = months[i - 1]; screens.shifts(); };
    $("#next").onclick = () => { shiftsMonth = months[i + 1]; screens.shifts(); };
    let list = [];
    try { list = await API.shifts(WORKER_ID, shiftsMonth); } catch (e) { toast(errText(e)); }
    const all = mergeLocal(list, shiftsMonth);
    const tot = monthTotals(all);
    const totals = `
      <div class="card totals">
        <div><b>${Math.round(tot.worked)}h</b><span class="tiny">${t("worked_lbl")}</span></div>
        <div><b>${Math.round(tot.ot)}h</b><span class="tiny">${t("overtime_lbl")}</span></div>
        <div><b>${tot.days}</b><span class="tiny">${t("days_lbl")}</span></div>
      </div>`;
    if (!all.length) {
      $("#sl").style.cssText = "display:flex;flex-direction:column;flex:1";
      $("#sl").innerHTML = `${totals}
        <div class="empty">
          <div class="ic">${ICON.clockBig}</div>
          <h2>${t("no_shifts_yet")}</h2>${biLine("no_shifts_yet")}
          <p class="muted">${t("no_shifts_body")}</p>
        </div>
        <div class="ob-foot"><button class="btn primary" data-go="#checkin">${ICON.clock} ${t("check_in_now")}</button></div>`;
      return;
    }
    $("#sl").innerHTML = totals + weeks(all, shiftsMonth);
  };

  // Group a month's shifts by week (Monday to Sunday), newest first, with rest days (Sundays with no shift, up to today).
  function weeks(all, month) {
    const [y, m] = month.split("-").map(Number);
    const today = API.today(), last = new Date(y, m, 0).getDate();
    const byDay = {}; all.forEach((s) => (byDay[s.start.slice(0, 10)] ??= []).push(s));
    const groups = [];
    for (let day = 1; day <= last; day++) {
      const dt = new Date(y, m - 1, day), key = ymd(dt);
      if (key > today) break;
      const monday = new Date(dt); monday.setDate(dt.getDate() - ((dt.getDay() + 6) % 7));
      const wk = ymd(monday);
      let g = groups.find((x) => x.wk === wk);
      if (!g) groups.push(g = { wk, from: dt, to: dt, rows: [] });
      g.to = dt;
      if (byDay[key]) byDay[key].forEach((s) => g.rows.push(shiftRow(s, "a")));
      else if (dt.getDay() === 0) g.rows.push(`<div class="srow rest"><span class="day">${esc(dayShort(key + "T12:00"))}</span><div class="mid tiny">${t("rest_day")}</div></div>`);
    }
    const tdM = d(today + "T00:00"); const thisMon = new Date(tdM); thisMon.setDate(tdM.getDate() - ((tdM.getDay() + 6) % 7));
    const lastMon = new Date(thisMon); lastMon.setDate(thisMon.getDate() - 7);
    const range = (g) => {
      const a = g.from.getDate(), b = g.to, sameMonth = true;
      // show the whole Mon–Sun week for the current week, as in the design ("7–13 Dec")
      const end = g.wk === ymd(thisMon) ? new Date(thisMon.getFullYear(), thisMon.getMonth(), thisMon.getDate() + 6) : b;
      const endTxt = fmtDate(end, { day: "numeric", month: "short" });
      return `${a}–${endTxt}`;
    };
    return groups.filter((g) => g.rows.length).reverse().map((g) => {
      const name = g.wk === ymd(thisMon) ? t("this_week") : g.wk === ymd(lastMon) ? t("last_week") : "";
      return `<div class="wk-head">${name ? esc(name) + " · " : ""}${esc(range(g))}</div><div class="card wk">${g.rows.reverse().join("")}</div>`;
    }).join("");
  }

  function renderVoice(el, { shift = null } = {}) {
    if (!el) return;
    const v = ci.voice;
    const row = (btnCls, icon, title, sub, extra = "") =>
      `<button class="mic ${btnCls}" id="mic" aria-label="${t("voice_title")}">${icon}</button><div style="flex:1"><b>${title}</b><div class="tiny">${sub}</div></div>${extra}`;
    if (v.state === "idle") el.innerHTML = row("", ICON.mic, `${t("voice_title")} <span class="tiny">· ${t("voice_optional")}</span>`, t("voice_hint"));
    if (v.state === "recording") el.innerHTML = row("rec", ICON.stop, t("voice_rec", { time: mmss(v.secs || 0) }), t("voice_stop"));
    if (v.state === "ready") el.innerHTML = row("", ICON.mic, t("voice_ready", { time: mmss(v.secs) }), t("voice_ready_sub"), `<button class="link-btn" id="vAgain">${t("voice_again")}</button>`);
    if (v.state === "processing") el.innerHTML = `<div class="spinner dark"></div><div style="flex:1"><b>${t("voice_processing")}</b><div class="tiny">${t("voice_processing_sub")} · <span id="vSec">0</span> s</div></div>`;
    if (v.state === "done") el.innerHTML = `<span class="mic done">${ICON.mic}</span><div style="flex:1"><b>${v.secs ? t("voice_ready", { time: mmss(v.secs) }) : t("voice_title")}</b>
      ${v.text ? `<div class="small" lang="${LANG}">“${esc(v.text)}”</div>` : ""}<div class="tiny">— “${esc(v.english)}”</div><div class="tiny">✨ ${t("read_by_ai_voice")}</div></div>`;
    if (v.state === "error") el.innerHTML = row("", ICON.mic, t("voice_title"), esc(v.msg), `<button class="link-btn" id="vAgain">${t("try_again")}</button>`);
    el.className = "voice-row " + v.state;

    $("#mic", el)?.addEventListener("click", async () => {
      if (v.state === "recording") return stopRec(el, shift);
      if (v.state !== "idle") return;
      try {
        if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw Object.assign(new Error(), { name: "NotSupportedError" });
        recorder = await startRecording((secs) => {
          ci.voice.secs = secs;
          const b = el.querySelector("b"); if (b && ci.voice.state === "recording") b.textContent = t("voice_rec", { time: mmss(secs) });
          if (secs >= 90) stopRec(el, shift); // keep notes short
        });
        ci.voice = { state: "recording", secs: 0 }; renderVoice(el, { shift });
      } catch (e) {
        ci.voice = { state: "error", msg: t(e.name === "NotAllowedError" ? "voice_blocked" : "voice_unsupported") }; renderVoice(el, { shift });
      }
    });
    $("#vAgain", el)?.addEventListener("click", () => { ci.voice = { state: "idle" }; renderVoice(el, { shift }); });
  }

  async function stopRec(el, shift) {
    if (!recorder) return;
    const r = await recorder.stop(); recorder = null;
    ci.voice = { state: "ready", secs: r.secs, blob: r.blob };
    if (shift) return uploadVoice(el, shift);
    renderVoice(el);
  }

  async function startRecording(onTick) {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const type = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg"].find((m) => MediaRecorder.isTypeSupported?.(m)) || "";
    const rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    const chunks = [];
    rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    const t0 = Date.now();
    const iv = setInterval(() => onTick(Math.round((Date.now() - t0) / 1000)), 500);
    rec.start(250);
    return {
      stop: () => new Promise((res) => {
        rec.onstop = () => {
          clearInterval(iv); stream.getTracks().forEach((tr) => tr.stop());
          res({ blob: new Blob(chunks, { type: rec.mimeType || type || "audio/webm" }), secs: Math.max(1, Math.round((Date.now() - t0) / 1000)) });
        };
        rec.stop();
      }),
    };
  }

  // Send the voice note for a shift: shows "processing" (can take ~30 s), then the text and English.
  async function uploadVoice(el, shift) {
    const secs = ci.voice.secs, blob = ci.voice.blob;
    ci.voice = { state: "processing", secs }; renderVoice(el, { shift });
    const t0 = Date.now();
    const iv = setInterval(() => { const s = el.querySelector("#vSec"); if (!s) return clearInterval(iv); s.textContent = Math.round((Date.now() - t0) / 1000); }, 1000);
    try {
      const r = await API.voice(shift.id, blob, LANG);
      ci.voice = { state: "done", secs, text: r.text, english: r.english, facts: r.facts };
      const open = state.openShift;
      if (open && open.id === shift.id) state.openShift = { ...open, note_text: r.english, note_native: r.text, voice_secs: secs, voice_facts: r.facts };
    } catch (e) {
      ci.voice = { state: "error", msg: e.code === "timeout" ? t("slow_body") : errText(e), blob, secs };
    }
    clearInterval(iv);
    renderVoice(el, { shift });
    if (ci.voice.state === "error") { // retry sends the same recording again
      $("#vAgain", el)?.replaceWith(Object.assign(document.createElement("button"), { className: "link-btn", textContent: t("try_again"), onclick: () => { ci.voice = { state: "ready", secs, blob }; uploadVoice(el, shift); } }));
    }
  }

  // Installing the app on the home screen: Android / desktop Chrome offer it (beforeinstallprompt); on an iPhone
  // the worker adds it from Safari's Share menu, so the app says how. Hidden once it runs as an installed app.
  let installEvt = null;
  window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installEvt = e; });
  window.addEventListener("appinstalled", () => { installEvt = null; toast(t("install_done"), 3000); });
  const installed = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
  async function installApp() {
    if (installEvt) { installEvt.prompt(); await installEvt.userChoice.catch(() => null); installEvt = null; return; }
    const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
    sheet(`<h2>${t("menu_install")}</h2><p>${t(ios ? "install_ios" : "install_other")}</p>
      <button class="btn primary" id="iOk">${t("done")}</button>`, (el, close) => { $("#iOk", el).onclick = close; });
  }

  // The developer Settings (data source, API address, reset) are hidden from workers. Open the app once with
  // ?dev=1 to show them on this phone (?dev=0 hides them again); mock or mixed data shows them too.
  const devMode = () => API.DEV; // ?dev=1 (api.js)
  function menuSheet() {
    const p = store.get("profile", {}) || {};
    const isWorker = !p.role || p.role === "worker";
    sheet(`
      <h2>${esc(p.name || worker?.name || "")}</h2>
      ${isWorker && worker?.group?.supervisor ? `<p class="small muted" id="mSup">👷 ${t("my_supervisor", { name: esc(worker.group.supervisor), group: esc(worker.group.name), site: esc(worker.group.site || worker.site?.name || "") })}</p>` : ""}
      ${isWorker ? `<button class="btn ghost" data-go="#share" id="mHelp">${t("menu_help")}</button>` : ""}
      ${isWorker ? `<a class="btn ghost" href="/rights?lang=${LANG}" id="mRights">📞 ${t("menu_rights")}</a>` : ""}
      ${isWorker ? `<button class="btn ghost" data-go="#safety" id="mSafety">🦺 ${t("menu_safety")}</button>` : ""}
      ${isWorker ? `<a class="btn ghost" href="/laws?lang=${LANG}" id="mLaws">⚖️ ${t("menu_laws")}</a>` : ""}
      ${installed() ? "" : `<button class="btn ghost" id="mInstall">📲 ${t("menu_install")}</button>`}
      <button class="btn ghost" id="mLang">🌐 ${t("menu_language")} · <span lang="${LANG}">${LANG_NATIVE[LANG] || "English"}</span></button>
      ${p.pin_hash ? `<button class="btn ghost" id="mLock">🔒 ${t("menu_lock")}</button>` : ""}
      ${p.pin_hash && !p.bio_id ? `<button class="btn ghost" id="mBio" hidden>👆 ${t("ob_bio_turn_on", { m: Onboarding.bio.name() })}</button>` : ""}
      ${devMode() ? `<button class="btn ghost" id="mSet">⚙ ${t("menu_settings")}</button>` : ""}
      <button class="btn ghost danger" id="mOut">↩ ${t("menu_logout")}</button>
      ${isWorker ? `<button class="btn ghost danger" id="mExit">⚡ ${t("menu_exit")}</button>` : ""}`, (el, close) => {
      // Quick exit: lock the app and leave to a neutral page (Back does not come back here).
      $("#mExit", el)?.addEventListener("click", () => { sessionStorage.removeItem("saksi.unlocked"); location.replace("https://www.google.com/"); });
      $("#mHelp", el)?.addEventListener("click", close);
      $("#mSafety", el)?.addEventListener("click", close);
      $("#mLang", el).onclick = () => { close(); Onboarding.langSheet(route); };
      $("#mLock", el)?.addEventListener("click", () => { close(); sessionStorage.removeItem("saksi.unlocked"); route(); });
      // Only where this phone has a fingerprint or face unlock the app can use.
      if ($("#mBio", el)) Onboarding.bio.available().then((ok) => { const b = $("#mBio", el); if (ok && b) b.hidden = false; });
      $("#mBio", el)?.addEventListener("click", async () => { close(); await Onboarding.bio.turnOn(); });
      $("#mSet", el)?.addEventListener("click", () => { close(); demoPanel(); });
      $("#mInstall", el)?.addEventListener("click", () => { close(); installApp(); });
      $("#mOut", el).onclick = () => { close(); logOutSheet(); };
    });
  }

  // ---------- log out (workers, managers, directors) ----------
  // What this phone keeps about the person signed in. The language and the demo settings stay: they belong to
  // the phone, so the next person still sees the app in the language that was chosen.
  const PERSONAL = ["profile", "token", "teamView", "teamGroup", "teamGroupName", "teamMock", "openShift", "localShifts", "queue", "case", "payChecks", "pinFails"];
  function logOutSheet() {
    const p = store.get("profile", {}) || {};
    const waiting = state.queue.length;
    if (waiting) flushQueue(); // try to send them now; if that works the worker can log out next time
    sheet(`
      <h2>${t("logout_title")}</h2>
      ${waiting ? `<div class="status-banner warn" style="padding:12px 14px"><div class="icon" style="font-size:20px">⚠</div><p class="small">${t("logout_queued", { n: waiting })}</p></div>`
        : `<p class="small muted">${t(p.role && p.role !== "worker" ? "logout_body_staff" : "logout_body")}</p>
           <button class="btn primary" id="loGo">${t("menu_logout")}</button>`}
      <button class="btn white" id="loNo">${t("cancel")}</button>`, (el, close) => {
      $("#loNo", el).onclick = close;
      $("#loGo", el)?.addEventListener("click", async () => {
        $("#loGo", el).disabled = true; $("#loGo", el).innerHTML = `<div class="spinner"></div>`;
        await pushOff(); // before the token goes: the server must forget this phone's push address for this worker
        try { await API.logout(); } catch { /* offline: the phone still forgets the sign-in */ }
        PERSONAL.forEach((k) => localStorage.removeItem("saksi." + k));
        ["saksi.unlocked", "saksi.signup"].forEach((k) => sessionStorage.removeItem(k));
        stopCam();
        WORKER_ID = 3; worker = null;
        close();
        history.replaceState(null, "", location.pathname + location.search);
        route();
        toast(t("logged_out"));
      });
    });
  }

  function elapsed(start) {
    const m = Math.max(0, Math.round((Date.now() - d(start)) / 60000));
    return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}`;
  }
  function mergeLocal(list, month) {
    const ids = new Set(list.map((s) => s.id));
    return [...list, ...state.localShifts.filter((s) => s.start.startsWith(month) && !ids.has(s.id))]
      .sort((a, b) => a.start.localeCompare(b.start));
  }

  // ---------- Check in / check out (design "Check in · only inside the site area", 8 Dec) ----------
  // Location first (map with the site boundary): inside the site -> "Check in now" / "Check out now" -> selfie.
  // Not at the site: can't check in; at check-out, "I already left · add my finish time". Location off: ask to turn it on.
  // Forgot to check out: next day the dashboard asks for the finish time and a reason.
  let flow = null; // { kind: "in"|"out", stage: "loc"|"selfie", loc, check, at, err }
  let camStream = null;
  const stopCam = () => { camStream?.getTracks().forEach((tr) => tr.stop()); camStream = null; };
  window.addEventListener("hashchange", stopCam);
  window.addEventListener("hashchange", () => window.SaksiMap?.clear());
  const site = () => worker.site || {};
  const yest = () => { const x = d(API.today() + "T12:00"); x.setDate(x.getDate() - 1); return ymd(x); };
  const nowMin = () => d(API.now());
  const elapsedMin = (start) => Math.max(0, Math.round((nowMin() - d(start)) / 60000));
  const dateLine = (iso) => fmtDate(d(iso), { weekday: "short", day: "numeric", month: "short" }).replace(",", "");
  const tick = (txt) => `<span class="tickl">✓ ${txt}</span>`;

  // Is a point inside the work site, or inside the site the manager sent the worker to for today (day pass)?
  // pass: the day-pass site when that is where the worker is.
  function siteCheck(loc) {
    const home = inSite(site(), loc), dp = worker.day_pass;
    if (home.inside || !loc || !dp || dp.lat == null || dp.lng == null) return home;
    const there = inSite(dp, loc);
    return there.inside ? { ...there, pass: dp } : home;
  }
  // Is a point inside one site? Uses the boundary polygon (lat, lng corners) when the API gives one, else radius_m.
  function inSite(s, loc) {
    const b = s.boundary;
    if (!loc) return { inside: false, distance_m: null };
    // No work site set yet (e.g. "Register anyway"): nothing to compare with, so don't block; the location is still saved.
    if ((!Array.isArray(b) || b.length < 3) && (s.lat == null || s.lng == null)) return { inside: true, distance_m: null, nosite: true };
    if (!Array.isArray(b) || b.length < 3) {
      const dm = API.distanceM(s, loc);
      return { inside: dm <= (s.radius_m || 300), distance_m: Math.max(0, dm - (s.radius_m || 300)) };
    }
    let inside = false;
    for (let i = 0, j = b.length - 1; i < b.length; j = i++) {
      const [yi, xi] = b[i], [yj, xj] = b[j];
      if ((yi > loc.lat) !== (yj > loc.lat) && loc.lng < ((xj - xi) * (loc.lat - yi)) / (yj - yi) + xi) inside = !inside;
    }
    if (inside) return { inside: true, distance_m: 0 };
    // metres to the nearest edge (flat-earth is fine at this size)
    const k = 111320, kx = k * Math.cos((loc.lat * Math.PI) / 180), P = (pt) => [(pt[1] - loc.lng) * kx, (pt[0] - loc.lat) * k];
    let best = Infinity;
    for (let i = 0; i < b.length; i++) {
      const [ax, ay] = P(b[i]), [bx, by] = P(b[(i + 1) % b.length]);
      const dx = bx - ax, dy = by - ay, tt = Math.max(0, Math.min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy || 1)));
      best = Math.min(best, Math.hypot(ax + tt * dx, ay + tt * dy));
    }
    return { inside: false, distance_m: Math.round(best) };
  }

  // Mock: pretend locations (Settings → Check-in location). Default pretends you're inside, since a laptop isn't in Tuas.
  async function findMe() {
    const mode = API.MOCK ? (API.demo().checkin || "onsite") : "real";
    if (mode === "real") return getLocation();
    await sleep(1100);
    const s = site();
    if (mode === "locoff") throw Object.assign(new Error("denied"), { code: "denied" });
    if (mode === "away") return { lat: s.lat + 0.0085, lng: s.lng + 0.0085, accuracy: 15 };
    return { lat: s.lat + 0.0003, lng: s.lng + 0.0004, accuracy: 12 };
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // Drawn map (no map tiles, so it works offline): roads, the site boundary and you.
  function mapSvg(state) {
    const poly = "120,58 190,44 236,110 214,172 140,184 98,120";
    const outside = state === "out";
    const inside = state === "in";
    const pc = outside ? "#B3261E" : "#0B6B50", pf = outside ? "rgba(194,54,43,.16)" : "rgba(11,107,80,.14)";
    const dot = inside ? `<circle cx="176" cy="132" r="14" fill="rgba(37,99,235,.18)"/><circle cx="176" cy="132" r="6.5" fill="#2563EB" stroke="#fff" stroke-width="2.5"/>`
      : outside ? `<path d="M232 106 L300 56" stroke="#B3261E" stroke-width="2" stroke-dasharray="5 5"/><circle cx="304" cy="52" r="14" fill="rgba(37,99,235,.18)"/><circle cx="304" cy="52" r="6.5" fill="#2563EB" stroke="#fff" stroke-width="2.5"/>`
      : `<circle cx="168" cy="128" r="20" fill="none" stroke="#7C8884" stroke-dasharray="3 4" class="pulse"/><circle cx="168" cy="128" r="6.5" fill="#7C8884" stroke="#fff" stroke-width="2.5"/>`;
    return `<svg class="map-svg" viewBox="0 0 360 300" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <rect width="360" height="300" fill="#EDEFEC"/>
      <rect x="0" y="190" width="70" height="80" fill="#D7EBD9"/><rect x="290" y="70" width="70" height="60" fill="#D7EBD9"/><rect x="250" y="0" width="60" height="22" fill="#D7EBD9"/>
      <path d="M0 26 L360 14" stroke="#fff" stroke-width="14"/><path d="M0 210 L360 236" stroke="#fff" stroke-width="10"/>
      <path d="M78 0 L66 300" stroke="#fff" stroke-width="12"/><path d="M262 0 L252 300" stroke="#fff" stroke-width="10"/>
      <path d="M0 262 C60 248 110 276 170 266 S290 250 360 268" stroke="#BFDDF0" stroke-width="9" fill="none"/>
      <text x="150" y="12" font-size="7" fill="#7C8884">${esc(site().name || "")}</text><text x="200" y="296" font-size="7" fill="#7C8884">Tuas West Dr</text>
      <polygon points="${poly}" fill="${pf}" stroke="${pc}" stroke-width="2"/>
      <rect x="130" y="88" width="30" height="20" rx="3" fill="rgba(15,26,23,.08)"/><rect x="176" y="136" width="22" height="26" rx="3" fill="rgba(15,26,23,.08)"/><rect x="138" y="146" width="18" height="14" rx="3" fill="rgba(15,26,23,.08)"/>
      <circle cx="26" cy="134" r="5" fill="#4A5753"/><text x="36" y="137" font-size="7.5" fill="#4A5753">Bus stop</text>
      <circle cx="270" cy="110" r="5" fill="#FF6A2B"/><text x="280" y="113" font-size="7.5" fill="#4A5753">Site canteen</text>
      <circle cx="270" cy="160" r="5" fill="#0B6B50"/><text x="280" y="163" font-size="7.5" fill="#4A5753">Tuas Lodge</text>
      ${dot}
    </svg>`;
  }

  // Check-in / check-out location screen (designs 2, 3, 3b, 6, 6b)
  async function locScreen(kind) {
    stopCam(); stopProofRec();
    const open = state.openShift;
    if (kind === "in" && open) { location.hash = "#home"; return; }
    if (kind === "out" && !open) { location.hash = "#home"; return; }
    flow = { kind, stage: "loc", loc: null, check: null, err: null, at: null };
    $("#topbar").hidden = true; setTab(null);
    paintLoc();
    try { flow.loc = await findMe(); flow.check = siteCheck(flow.loc); }
    catch (e) { flow.err = e.code || "unavailable"; }
    if (flow?.stage === "loc" && flow.kind === kind) paintLoc();
  }

  function paintLoc() {
    const f = flow, s = f.check?.pass || site(), open = state.openShift;
    if (f.err === "denied" || f.err === "unsupported" || f.err === "insecure") return locOff();
    const st = !f.check && !f.err ? "checking" : f.err ? "err" : f.check.inside ? "in" : "out";
    const label = { checking: [t("loc_checking"), ""], in: [t(f.kind === "in" ? "loc_inside" : "loc_inside"), "ok"], out: [t("loc_not_in"), "bad"], err: [t("loc_no_fix"), "bad"] }[st];
    const km = f.check?.distance_m != null ? (f.check.distance_m / 1000).toFixed(1) : "?";
    const msg = st === "checking" ? `<div class="loc-msg">${ICON.pin} ${t("loc_finding")}</div>`
      : st === "in" && f.check.nosite ? `<div class="loc-msg">${ICON.pin} ${t("loc_nosite")}</div>`
      : st === "in" ? `<div class="loc-msg ok">✓ ${t(f.kind === "in" ? "loc_in_msg" : "loc_still_in", { m: f.loc?.accuracy ?? "?" })}</div>`
      : st === "out" ? `<div class="loc-msg bad">⚠ ${t(f.kind === "in" ? "loc_out_msg" : "loc_out_msg_co", { km })}</div>`
      : `<div class="loc-msg bad">⚠ ${t("loc_err_" + (f.err || "unavailable"))}</div>`;
    const nowT = time(API.now());
    const ciT = f.kind === "out" ? time(open.start) : st === "in" ? nowT : "-- : --";
    const coT = f.kind === "out" && st === "in" ? nowT : "-- : --";
    let btn;
    if (f.kind === "in") btn = `<button class="btn primary" id="go" ${st === "in" ? "" : "disabled"}>${st === "in" ? "" : "🔒 "}${t("check_in_now")}</button>`;
    else btn = st === "in" ? `<button class="btn primary" id="go">${t("check_out_now")}</button>`
      : st === "checking" ? `<button class="btn primary" disabled>${t("check_out_now")}</button>`
      : `<button class="btn primary" id="left">${t("already_left")}</button>`;
    const real = window.SaksiMap?.usable();
    main.innerHTML = `
      <div class="map-wrap">${real ? `<div class="map-live" id="locMap"></div>` : mapSvg(st === "in" ? "in" : st === "out" ? "out" : "checking")}
        <button class="map-back" data-go="#home" aria-label="${t("back")}">‹</button>
        <span class="map-chip">${ICON.pin} ${t("site_boundary")}${s.lot ? ` · Lot ${esc(s.lot)}` : ""}</span>
        ${real ? "" : `<span class="map-attr">${t("map_drawn")}</span>`}
      </div>
      <div class="loc-sheet">
        <div class="row between"><b class="loc-title">${t("location")}</b><span class="loc-state ${label[1]}">${label[0]}</span></div>
        <div><b>${esc(s.address || s.name || "")}</b><div class="tiny">${s.lot ? `${t("land_lot", { lot: esc(s.lot) })} · ` : ""}${esc(s.area || "")}</div></div>
        ${msg}
        <div class="times"><div><span class="tiny">${t("check_in")}</span><b class="${ciT.startsWith("--") ? "dim" : ""}">${ciT}</b></div><div><span class="tiny">${t("check_out")}</span><b class="${coT.startsWith("--") ? "dim" : ""}">${coT}</b></div></div>
        ${btn}
        ${st === "out" || st === "err" ? `<button class="btn link" id="again">${t("check_loc_again")}</button>` : ""}
        ${st === "out" ? `<button class="btn link" id="other">${t(f.kind === "in" ? "other_site_in" : "other_site_out")}</button>` : ""}
      </div>`;
    // Real OneMap map; if it can't load (offline, blocked), put the drawn map back in its place.
    if (real) {
      const drawn = mapSvg(st === "in" ? "in" : st === "out" ? "out" : "checking");
      const shown = SaksiMap.checkin("locMap", { site: s, me: f.loc, state: st === "checking" ? "checking" : st,
        onFail: () => { const el = $("#locMap"); if (el) { el.outerHTML = drawn + `<span class="map-attr">${t("map_drawn")}</span>`; } } });
      if (!shown) { const el = $("#locMap"); if (el) el.outerHTML = drawn + `<span class="map-attr">${t("map_drawn")}</span>`; }
    }
    $("#again")?.addEventListener("click", () => locScreen(f.kind));
    $("#other")?.addEventListener("click", otherSite);
    $("#left")?.addEventListener("click", () => { location.hash = "#finish"; });
    $("#go")?.addEventListener("click", () => { flow.at = API.now(); selfieScreen(); });
  }

  // Working at another site today, and the manager hasn't added it (no day pass): the worker can still
  // check in or out where they are. The location is saved as "not at the usual site" and the manager sees it.
  function otherSite() {
    const k = flow.kind, name = esc(site().name || "");
    sheet(`<h2>${t(k === "in" ? "other_title_in" : "other_title_out")}</h2>
      <p class="small">${t("other_best", { site: name })}</p>
      <p class="small muted">${t(k === "in" ? "other_body_in" : "other_body_out", { site: name })}</p>
      <button class="btn primary" id="oGo">${t(k === "in" ? "other_go_in" : "other_go_out")}</button>
      <button class="btn white" id="oNo">${t("cancel")}</button>`, (el, close) => {
      $("#oNo", el).onclick = close;
      $("#oGo", el).onclick = () => { close(); flow.at = API.now(); selfieScreen(); };
    });
  }

  function locOff() {
    const k = flow.kind;
    $("#topbar").hidden = false;
    setTop({ title: t(k === "in" ? "check_in" : "check_out"), back: "#home", sub: l2(k === "in" ? "check_in" : "check_out") });
    main.innerHTML = `
      <div class="empty">
        <div class="ic warm">${ICON.pin}</div>
        <h2>${t(k === "in" ? "loc_off_title" : "loc_off_title_co")}</h2>${biLine(k === "in" ? "loc_off_title" : "loc_off_title_co")}
        <p class="muted small">${t("loc_off_body")}</p>
      </div>
      <div class="ob-foot">
        <button class="btn primary" id="on">${t("turn_on_loc")}</button>
        <p class="tiny" style="text-align:center">${t("loc_off_hint")}</p>
        ${k === "out" ? `<button class="btn link" data-go="#finish">${t("already_left")}</button>` : ""}
      </div>`;
    $("#on").onclick = () => {
      if (API.MOCK && API.demo().checkin === "locoff") { const dm = API.demo(); delete dm.checkin; store.set("demo", dm); }
      locScreen(k);
    };
  }

  // Proof (designs 4 and 7): a selfie OR a voice note, both offered on one screen, so a worker whose camera does
  // not work can still prove they came (voice note: name, place, time, in their own words). The live front camera
  // with an oval guide falls back to the phone's camera app. Either one is sealed with the shift (SHA-256).
  let proofRec = null; // { state: "idle"|"recording"|"ready"|"sending", secs, blob }
  // Leaving the proof screen while recording: stop the microphone.
  function stopProofRec() {
    if (proofRec?.state === "recording" && recorder) { recorder.stop().catch(() => {}); recorder = null; }
    proofRec = null;
  }
  window.addEventListener("hashchange", stopProofRec);
  async function selfieScreen() {
    flow.stage = "selfie";
    const k = flow.kind;
    proofRec = { state: "idle" };
    $("#topbar").hidden = false;
    setTop({ title: t("proof_title"), back: k === "in" ? "#checkin" : "#checkout", sub: l2("proof_title") });
    main.innerHTML = `
      <div class="ok-strip">✓ ${t(k === "in" ? "checked_in_at" : "checked_out_at", { time: time(flow.at) })}</div>
      <div class="cam">
        <span class="cam-chip">${ICON.cam} ${t("front_camera")}</span>
        <video id="vid" playsinline muted autoplay></video>
        <img id="shot" alt="" hidden>
        <div class="cam-oval"></div>
        <span class="cam-hint" id="camHint">${t("fit_face")}</span>
      </div>
      <p class="tiny" style="text-align:center">${t("selfie_why")}</p>
      <input type="file" accept="image/*" capture="user" id="selfieFile" hidden>
      <button class="shutter" id="snap" aria-label="${t("take_selfie")}"></button>
      <div class="or-line"><span>${t("or")}</span></div>
      <div class="card proof-voice" id="pv"></div>`;
    paintProofVoice();
    const vid = $("#vid");
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error("no camera api");
      camStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user", width: { ideal: 960 } }, audio: false });
      if (flow?.stage !== "selfie") return stopCam();
      vid.srcObject = camStream;
    } catch { vid.hidden = true; $("#camHint").textContent = t("cam_fallback"); }
    $("#snap").onclick = async () => {
      if (proofRec.state === "recording" || proofRec.state === "sending") return;
      if (!camStream) return $("#selfieFile").click();
      const c = document.createElement("canvas"); c.width = vid.videoWidth || 640; c.height = vid.videoHeight || 480;
      const g = c.getContext("2d"); g.translate(c.width, 0); g.scale(-1, 1); g.drawImage(vid, 0, 0, c.width, c.height);
      const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.9));
      stopCam(); gotSelfie(await prepPhoto(blob));
    };
    $("#selfieFile").addEventListener("change", async (e) => { const fl = e.target.files[0]; if (fl) gotSelfie(await prepPhoto(fl)); });
  }

  // The voice note card on the proof screen: record -> listen back / record again -> "Check in with this voice note".
  function paintProofVoice() {
    const el = $("#pv"); if (!el || !proofRec) return;
    const k = flow?.kind, r = proofRec;
    const head = `<div><b>${t("proof_voice_title")}</b><div class="tiny">${t("proof_voice_sub")}</div></div>`;
    if (r.state === "idle" || r.state === "error") el.innerHTML = `${head}
      <div class="voice-row"><button class="mic" id="pvMic" aria-label="${t("voice_title")}">${ICON.mic}</button>
        <div style="flex:1"><b>${t("proof_voice_tap")}</b><div class="tiny ${r.state === "error" ? "err-txt" : ""}">${r.state === "error" ? esc(r.msg) : t("proof_voice_say")}</div></div></div>`;
    if (r.state === "recording") el.innerHTML = `${head}
      <div class="voice-row recording"><button class="mic rec" id="pvMic" aria-label="${t("voice_stop")}">${ICON.stop}</button>
        <div style="flex:1"><b id="pvTime">${t("voice_rec", { time: mmss(r.secs || 0) })}</b><div class="tiny">${t("voice_stop")}</div></div></div>`;
    if (r.state === "ready" || r.state === "sending") el.innerHTML = `${head}
      <div class="voice-row ready"><span class="mic done">${ICON.mic}</span>
        <div style="flex:1"><b>${t("voice_ready", { time: mmss(r.secs) })}</b><audio controls preload="metadata" src="${r.url}" style="width:100%;height:32px;margin-top:4px"></audio></div>
        ${r.state === "ready" ? `<button class="link-btn" id="pvAgain">${t("voice_again")}</button>` : ""}</div>
      <button class="btn primary" id="pvUse" ${r.state === "sending" ? "disabled" : ""}>${r.state === "sending" ? `<div class="spinner"></div>` : t(k === "in" ? "proof_voice_use_in" : "proof_voice_use_out")}</button>`;
    $("#pvMic", el)?.addEventListener("click", async () => {
      if (proofRec.state === "recording") {
        if (!recorder) return;
        const out = await recorder.stop(); recorder = null;
        proofRec = { state: "ready", secs: out.secs, blob: out.blob, url: URL.createObjectURL(out.blob) };
        return paintProofVoice();
      }
      try {
        if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw Object.assign(new Error(), { name: "NotSupportedError" });
        stopCam(); // the camera and the microphone at once fail on some phones; the selfie can start again after
        const v = $("#vid"); if (v) v.hidden = true; const hint = $("#camHint"); if (hint) hint.textContent = t("proof_cam_paused");
        recorder = await startRecording((secs) => {
          if (proofRec?.state !== "recording") return;
          proofRec.secs = secs; const b = $("#pvTime"); if (b) b.textContent = t("voice_rec", { time: mmss(secs) });
          if (secs >= 60) $("#pvMic")?.click(); // a short note is enough
        });
        proofRec = { state: "recording", secs: 0 }; paintProofVoice();
      } catch (e) {
        proofRec = { state: "error", msg: t(e.name === "NotAllowedError" ? "voice_blocked" : "voice_unsupported") }; paintProofVoice();
      }
    });
    $("#pvAgain", el)?.addEventListener("click", () => { proofRec = { state: "idle" }; paintProofVoice(); });
    $("#pvUse", el)?.addEventListener("click", async () => {
      const { blob, secs } = proofRec;
      proofRec = { ...proofRec, state: "sending" }; paintProofVoice();
      stopCam(); $("#snap")?.setAttribute("disabled", "");
      const proof = { kind: "voice", audio: blob, secs };
      return flow.kind === "in" ? finishCheckin(proof) : finishCheckout(proof);
    });
  }
  const blobToDataUrl = (b) => new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(b); });

  async function gotSelfie(photo) {
    if (proofRec?.state === "recording" || proofRec?.state === "sending") return;
    if (photo.unclear) { toast(t("res_unclear_body"), 4000); return selfieScreen(); }
    $("#shot").src = photo.dataUrl; $("#shot").hidden = false; $("#vid").hidden = true;
    $("#snap").outerHTML = `<div class="spinner dark" style="align-self:center"></div>`;
    $("#pvMic")?.setAttribute("disabled", ""); $("#pvUse")?.setAttribute("disabled", "");
    const proof = { kind: "selfie", selfie: photo.blob, dataUrl: photo.dataUrl };
    return flow.kind === "in" ? finishCheckin(proof) : finishCheckout(proof);
  }

  // A voice note sent as proof at check-in is also read (as any voice note on a shift): its words and facts
  // show on Today. This runs after the check-in, so the worker is not kept waiting.
  let proofToRead = null; // { shiftId, blob, secs }

  async function finishCheckin(proof) {
    const loc = flow.loc, takenAt = flow.at;
    const isVoice = proof.kind === "voice";
    const payload = { workerId: WORKER_ID, selfie: isVoice ? null : proof.selfie, audio: isVoice ? proof.audio : null,
      lat: loc?.lat ?? null, lng: loc?.lng ?? null, takenAt };
    const proofFields = { selfie_ok: !isVoice, proof_in: proof.kind };
    const still = here();
    try {
      const s = await API.checkin(payload);
      state.openShift = { ...s, site: s.site || site().name, on_site: s.on_site ?? flow?.check?.inside ?? null, ...proofFields };
      if (isVoice && !API.MOCK) proofToRead = { shiftId: s.id, blob: proof.audio, secs: proof.secs };
    } catch (e) {
      const offline = ["offline", "unreachable", "timeout"].includes(e.code);
      if (!still() && !offline) return; // the worker is already on another screen
      if (e.code === "already_checked_in" && e.data?.open_shift_id) {
        // Checked in already (e.g. from another phone): pick up that shift.
        try { state.openShift = await API.shift(e.data.open_shift_id); } catch { /* keep going */ }
        resetCi(); flow = null; toast(t("already_on_shift")); location.hash = "#home"; return;
      }
      if (e.code === "photo_unclear") { toast(t("res_unclear_body"), 4000); return selfieScreen(); }
      if (!offline) { toast(errText(e)); return selfieScreen(); }
      // No internet: keep it on the phone; the time is sealed now, not when it sends.
      const item = { workerId: WORKER_ID, lat: payload.lat, lng: payload.lng, takenAt };
      if (isVoice) item.audioDataUrl = await blobToDataUrl(proof.audio); else item.selfieDataUrl = proof.dataUrl;
      state.queue = [...state.queue, item];
      state.openShift = { id: "local-" + Date.now(), worker_id: WORKER_ID, site: site().name, start: takenAt, end: null, status: "open", queued: true, on_site: flow?.check?.inside ?? null, ...proofFields };
      toast(t("res_offline_title"), 3500);
    }
    resetCi(); flow = null;
    if (still()) location.hash = "#home";
  }

  async function finishCheckout(proof) {
    const open = state.openShift, loc = flow.loc, isVoice = proof.kind === "voice";
    try {
      // A voice note at check-out is read first (it may say "no lunch break today"), at most ~20 s; the shift
      // seals with the recording as proof either way.
      if (isVoice && !API.MOCK && !open.note_text) {
        await Promise.race([API.voice(open.id, proof.audio, LANG).catch(() => null), sleep(20000)]);
      }
      const s = await API.checkout(open, flow.at, false, { selfie: isVoice ? null : proof.selfie, audio: isVoice ? proof.audio : null, lat: loc?.lat, lng: loc?.lng });
      const done = { ...open, ...s, start: open.start, site: open.site, break_min: s.break_min ?? 60, on_site_out: true, proof_out: proof.kind };
      state.addLocal(done); state.openShift = null; resetCi(); flow = null;
      shiftSummary(done, "done");
    } catch (e) { toast(e.code === "offline" ? t("ob_need_internet") : errText(e)); selfieScreen(); }
  }

  // Shift done (8) / Shift saved (11)
  function shiftSummary(s, kind) {
    stopCam(); $("#topbar").hidden = true; setTab(null);
    const normal = profile().hours_per_day || 8, w = hours(s), ot = otOf(s);
    const first = esc(worker.name.split(" ")[0]);
    const reasonTxt = s.reason ? t("reason_" + s.reason) : "";
    main.innerHTML = `
      <div class="done-ic">✓</div>
      <div><h1>${kind === "done" ? t("shift_done", { name: first }) : t("shift_saved")}</h1>
        <p class="tiny">${esc(dateLine(s.start))} · ${esc(s.site || site().name || "")}</p></div>
      ${kind === "saved" ? `<span class="tag-amber">${t("added_by_you")}${reasonTxt ? " · " + esc(reasonTxt) : ""}</span>` : ""}
      <div class="card sum">
        <div class="r"><span>${t("checked_in")}</span><b>${time(s.start)}</b></div>
        <div class="r"><span>${t("checked_out")}</span><b>${time(s.end)}</b></div>
        <div class="r"><span>${t("lunch_break")}</span><b>− ${Math.round((s.break_min ?? 60) / 60 * 10) / 10}h</b></div>
        <div class="r"><span>${t("time_worked")}</span><b>${hm(w)}</b></div>
        <div class="r"><span>${t("normal_hours")}</span><b>${normal}h</b></div>
        <div class="r"><span>${t("overtime")}</span><b class="amber">${hm(ot)}</b></div>
        <div class="ticks">${kind === "done" ? tick(t((s.proof_in || "selfie") === "selfie" && (s.proof_out || "selfie") === "selfie" ? "two_selfies" : "proof_in_out")) + tick(t("at_site_in_out")) + tick(t("locked")) : tick(t((s.proof_in || "selfie") === "selfie" ? "checkin_selfie" : "checkin_voice_proof")) + tick(t("at_site_checkin")) + tick(t("reason_saved"))}</div>
      </div>
      <div class="ot-pay"><span class="cash">${ICON.cash}</span><div style="flex:1"><div class="tiny">${t(kind === "done" ? "ot_earned_today" : "ot_earned_day")}</div><b>${money(ot * otRate())}</b></div><span class="tiny">${hm(ot)} × ${money(otRate())}</span></div>
      <div class="ob-foot"><button class="btn primary" data-go="#home">${withL2(t("ok"), "ok")}</button></div>`;
  }

  // Add your finish time (10): forgot to check out, or left the site before checking out.
  const REASONS = ["battery", "no_signal", "forgot", "company_transport", "other"];
  screens.finish = () => {
    stopCam();
    const open = state.openShift;
    if (!open) { location.hash = "#home"; return; }
    setTop({ title: t("add_finish"), back: "#home", sub: l2("add_finish") }); setTab(null);
    const sameDay = open.start.slice(0, 10) === API.today();
    const pre = open.voice_facts?.end || (sameDay ? API.now().slice(11, 16) : "");
    let reason = null;
    main.innerHTML = `
      <div class="card fin-top"><div class="tiny">${esc(dateLine(open.start))} · ${esc(open.site || "")}</div>
        <div class="row between"><span class="muted small">${t("checked_in")}</span><b>🔒 ${time(open.start)}</b></div></div>
      <label class="small"><b>${t("what_time_finish")}</b>
        <input type="time" id="endT" class="time-in" value="${esc(pre)}"></label>
      <span class="tiny" id="endHint">${t(sameDay ? "finish_rule_today" : "finish_rule", { start: time(open.start) })}</span>
      <div class="small"><b>${t("why_no_checkout")}</b></div>
      <div class="chips" id="chips">${REASONS.map((r) => `<button type="button" data-r="${r}">${t("reason_" + r)}</button>`).join("")}</div>
      <div class="note-box"><textarea id="note" rows="3" placeholder="${t("note_ph")}"></textarea><button class="mic sm" id="nMic" aria-label="${t("voice_title")}">${ICON.mic}</button></div>
      <span class="tiny" id="nHint">${t("note_hint")}</span>
      <div class="ob-foot"><p class="tiny">👁 ${t("finish_shows")}</p><button class="btn primary" id="save">${t("save_finish")}</button></div>`;
    $("#chips").addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      reason = b.dataset.r; document.querySelectorAll("#chips button").forEach((x) => x.classList.toggle("on", x === b));
      $("#chips").classList.remove("bad");
    });
    // Voice: record, send, put the words in the box; if it heard a finish time, fill it in.
    let rec = null;
    $("#nMic").onclick = async () => {
      const btn = $("#nMic");
      if (rec) {
        const r = await rec.stop(); rec = null; btn.classList.remove("rec"); btn.innerHTML = `<div class="spinner"></div>`;
        $("#nHint").textContent = t("voice_processing");
        try {
          const v = await API.voice(open.id, r.blob, LANG);
          $("#note").value = [$("#note").value, v.text && LANG !== "en" ? v.text : v.english].filter(Boolean).join(" ");
          if (v.facts?.end && !$("#endT").value) $("#endT").value = v.facts.end;
          $("#nHint").textContent = v.english && LANG !== "en" ? `— “${v.english}”` : t("note_hint");
        } catch (e) { $("#nHint").textContent = errText(e); }
        btn.innerHTML = ICON.mic; return;
      }
      try { rec = await startRecording(() => {}); btn.classList.add("rec"); btn.innerHTML = ICON.stop; $("#nHint").textContent = t("voice_stop"); }
      catch (e) { $("#nHint").textContent = t(e.name === "NotAllowedError" ? "voice_blocked" : "voice_unsupported"); }
    };
    $("#endT").addEventListener("input", () => $("#endT").classList.remove("bad"));
    $("#save").onclick = async () => {
      const v = $("#endT").value;
      const end = v ? `${open.start.slice(0, 10)}T${v}` : null;
      const okTime = end && end > open.start && end <= API.now();
      $("#endT").classList.toggle("bad", !okTime);
      if (!okTime) { $("#endHint").classList.add("err-txt"); $("#endT").focus(); return; }
      if (!reason) { $("#chips").classList.add("bad"); toast(t("pick_reason")); return; }
      $("#save").innerHTML = `<div class="spinner"></div>`;
      try {
        const s = await API.checkout(open, end, true, { reason, note: $("#note").value.trim() || null });
        const done = { ...open, ...s, start: open.start, site: open.site, break_min: s.break_min ?? 60, end_set_by: "worker", reason };
        state.addLocal(done); state.openShift = null; resetCi();
        shiftSummary(done, "saved");
      } catch (e) { toast(e.code === "offline" ? t("ob_need_internet") : errText(e)); $("#save").textContent = t("save_finish"); }
    };
  };

  screens.checkin = () => locScreen("in");
  screens.checkout = () => locScreen("out");

  // Checked-in dashboard card (5): timer, bar to the end of normal hours, Check out
  function onShiftCard(open) {
    const p = profile();
    // The work hours sealed on the shift at check-in (sched_end), else normal hours + 1h lunch.
    let endNormal = new Date(d(open.start).getTime() + ((p.hours_per_day || 8) * 60 + 60) * 60000);
    if (open.sched_end) { endNormal = d(open.start.slice(0, 10) + "T" + open.sched_end); if (endNormal <= d(open.start)) endNormal = new Date(endNormal.getTime() + 864e5); }
    const normal = Math.max(1, (endNormal - d(open.start)) / 60000);
    const m = elapsedMin(open.start);
    return `
      <div class="ci-dark">
        <div class="row between"><span class="site">${ICON.pin} ${esc(open.site || site().name || "")}</span><span class="pill on">● ${t("checked_in_pill", { time: time(open.start) })}</span></div>
        <div class="timer"><b id="elapsed">${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m</b> <span>${t("on_shift_lc")}</span></div>
        <div class="shift-bar"><span id="sbar" style="width:${Math.min(100, (m / normal) * 100).toFixed(1)}%"></span></div>
        <div class="row between tiny dimw"><span>${time(open.start)}</span><span>${t("normal_end", { time: time(ymd(endNormal) + "T" + String(endNormal.getHours()).padStart(2, "0") + ":" + String(endNormal.getMinutes()).padStart(2, "0")) })}</span><span>${t("then_ot")}</span></div>
        <button class="btn white" data-go="#checkout">${ICON.clock} ${withL2(t("check_out"), "check_out")}</button>
      </div>
      <div class="card proof">
        <h3>${t("todays_proof")}</h3>
        <div class="r"><span>${t("checkin_time")}</span><b>${time(open.start)}</b></div>
        ${open.late_min && open.sched_start ? `<p class="tiny" style="color:var(--amber)">${t("home_checked_late", { min: open.late_min, start: time(open.start.slice(0, 10) + "T" + open.sched_start) })}</p>` : ""}
        ${(open.proof_in || (open.selfie_ok === false ? null : "selfie")) === "voice"
          ? `<div class="r"><span>${t("proof_voice_row")}</span><b class="ok">${t("saved_tick")}</b></div>`
          : `<div class="r"><span>${t("selfie")}</span><b class="${open.selfie_ok === false ? "" : "ok"}">${open.selfie_ok === false ? "—" : t("saved_tick")}</b></div>`}
        <div class="r"><span>${t("location")}</span><b class="${open.on_site === false ? "amber" : open.on_site ? "ok" : ""}">${open.on_site === false ? t("away_from_site") : open.on_site ? t("at_site_tick") : "—"}</b></div>
        <div class="r"><span>${t("lunch_break")}</span><b>${t("lunch_unpaid")}</b></div>
        ${open.queued ? `<p class="tiny" style="color:var(--amber)">⏳ ${t("queue_body")}</p>` : ""}
        <div class="voice-row" id="voice"></div>
      </div>`;
  }

  function bindOnShift(open) {
    if (open.note_text) ci.voice = { state: "done", text: open.note_native, english: open.note_text, secs: open.voice_secs };
    else if (ci.voice.state === "done") ci.voice = { state: "idle" };
    if (proofToRead && proofToRead.shiftId === open.id && !open.note_text && !open.queued) {
      // The voice note given as check-in proof: read it now, as if recorded here.
      ci.voice = { state: "ready", secs: proofToRead.secs, blob: proofToRead.blob }; proofToRead = null;
      uploadVoice($("#voice"), open);
      return bindTimer(open);
    }
    renderVoice($("#voice"), { shift: open.queued ? null : open });
    bindTimer(open);
  }
  function bindTimer(open) {
    const normal = (profile().hours_per_day || 8) * 60 + 60;
    const iv = setInterval(() => {
      const el = $("#elapsed"); if (!el) return clearInterval(iv);
      const m = elapsedMin(open.start); el.textContent = `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
      $("#sbar").style.width = Math.min(100, (m / normal) * 100).toFixed(1) + "%";
    }, 30000);
  }

  // Next day, still checked in (9)
  function forgotCard(open) {
    return `
      <div class="forgot">
        <div class="row" style="align-items:flex-start"><span class="fi">${ICON.clock}</span>
          <div><b>${t("forgot_title")}</b>${biLine("forgot_title")}
          <p class="small">${t("forgot_body", { date: esc(dateLine(open.start)), time: time(open.start) })}</p></div></div>
        <button class="btn primary" data-go="#finish">${t("add_my_finish")}</button>
      </div>
      <div class="card tight reminder">📞 ${t("reminded_9pm")}</div>`;
  }
  function restDayCard() {
    return `<div class="card rest-card"><span class="ri">♡</span><div><b>${t("rest_today")}</b><div class="tiny">${t("rest_today_sub")}</div></div></div>`;
  }


  let recordMonth = null;
  screens.record = async () => {
    setTop({ title: t("my_record") }); setTab("record");
    const months = API.MOCK ? ["2026-11", "2026-12"] : lastMonths(6); // mock data only has Nov and Dec
    if (!months.includes(thisMonth())) months.push(thisMonth());
    recordMonth ??= months.includes(thisMonth()) ? thisMonth() : months.at(-1);
    const i = months.indexOf(recordMonth);
    main.innerHTML = `
      <div class="month-switch">
        <button id="prev" ${i <= 0 ? "disabled" : ""} aria-label="${t("prev_month")}">‹</button>
        <h2>${esc(monthLabel(recordMonth))}</h2>
        <button id="next" ${i >= months.length - 1 ? "disabled" : ""} aria-label="${t("next_month")}">›</button>
      </div>
      <div id="rec"><div class="card"><div class="spinner dark"></div></div></div>`;
    $("#prev").onclick = () => { recordMonth = months[i - 1]; screens.record(); };
    $("#next").onclick = () => { recordMonth = months[i + 1]; screens.record(); };
    let list = [];
    const still = here();
    try { list = await API.shifts(WORKER_ID, recordMonth); } catch (e) { if (still()) toast(errText(e)); }
    if (!still()) return;
    const all = mergeLocal(list, recordMonth).reverse();
    const total = all.reduce((a, s) => a + hours(s), 0);
    const att = all.filter((s) => s.status === "no_response" || s.status === "disputed").length;
    $("#rec").innerHTML = `
      <div class="stats">
        <div class="card"><div class="tiny">${t("hours")}</div><div class="v">${fmtH(total)}</div></div>
        <div class="card"><div class="tiny">${t("shifts")}</div><div class="v">${all.length}</div></div>
        <div class="card"><div class="tiny">${t("to_check")}</div><div class="v" style="color:${att ? "var(--amber)" : "inherit"}">${att}</div></div>
      </div>
      ${all.length && !API.MOCK ? `<button class="btn white" id="exportTs" style="margin-top:12px">${ICON.doc} ${t("ts_export")}</button>` : ""}
      <div class="card" style="margin-top:14px">
        ${all.length ? all.map(shiftItem).join("") : `<p class="muted">${t("no_shifts")}</p>`}
      </div>`;
    document.querySelectorAll("[data-reply]").forEach((b) => b.addEventListener("click", () => toast(t("reply_soon"))));
    $("#exportTs")?.addEventListener("click", () => exportTimesheet(recordMonth));
  };

  // Export the month's timesheet (the worker's sealed record) to back up a pay claim:
  // a printable page (Print -> Save as PDF) or a spreadsheet, shared or downloaded.
  function exportTimesheet(month) {
    sheet(`<h2>${t("ts_title", { month: esc(monthLabel(month)) })}</h2>
      <p class="small muted">${t("ts_sub")}</p>
      <button class="btn primary" id="tsPage">${t("ts_page")}</button>
      <button class="btn white" id="tsCsv">${t("ts_csv")}</button>
      <button class="btn link" id="tsClose">${t("close")}</button>`, (el, close) => {
      $("#tsClose", el).onclick = close;
      $("#tsPage", el).onclick = async (e) => {
        // Open the tab now, while the tap still counts, or the phone blocks it after the download.
        const win = window.open("", "_blank");
        const btn = e.currentTarget; btn.innerHTML = `<div class="spinner"></div>`;
        try {
          const blob = await API.timesheet(WORKER_ID, month, "page");
          const url = URL.createObjectURL(blob);
          if (win) win.location.href = url; else saveFile(blob, `saksi-timesheet-${month}.html`);
          setTimeout(() => URL.revokeObjectURL(url), 60000);
          close();
        } catch (err) { win?.close(); btn.textContent = t("ts_page"); toast(errText(err)); }
      };
      $("#tsCsv", el).onclick = async (e) => {
        const btn = e.currentTarget; btn.innerHTML = `<div class="spinner dark"></div>`;
        try {
          const blob = await API.timesheet(WORKER_ID, month, "csv");
          const name = `saksi-timesheet-${month}.csv`;
          const file = new File([blob], name, { type: "text/csv" });
          if (navigator.canShare?.({ files: [file] })) {
            try { await navigator.share({ files: [file], title: name }); } catch (x) { if (x.name !== "AbortError") saveFile(blob, name); }
          } else saveFile(blob, name);
          close();
        } catch (err) { btn.textContent = t("ts_csv"); toast(errText(err)); }
      };
    });
  }
  // One tap: seal everything into an evidence pack (evidence_pack.py) and open it ready to print as a PDF.
  const packButton = () => API.MOCK ? "" : `<button class="btn white ep-btn" data-ep="1"><b>📄 ${t("ep_button")}</b><span class="tiny" style="display:block">${t("ep_button_sub")}</span></button>`;
  function bindPack(root = main) {
    root.querySelectorAll("[data-ep]").forEach((b) => b.onclick = () => makePack(b));
  }
  async function makePack(btn) {
    const win = window.open("", "_blank"); // now, while the tap still counts, or the phone blocks the tab
    if (win) win.document.write(`<p style="font-family:sans-serif;padding:20px">${esc(t("ep_making"))}</p>`);
    const label = btn.innerHTML; btn.innerHTML = `<div class="spinner dark"></div>`;
    try {
      const p = await API.evidencePack(WORKER_ID);
      const token = JSON.parse(localStorage.getItem("saksi.token") || "null");
      const url = `${p.url}?print=1&lang=${encodeURIComponent(LANG)}&token=${encodeURIComponent(token || "")}`;
      if (win) win.location.href = url; else window.open(url, "_blank");
      sheet(`<h2>${t("ep_ready")}</h2><p class="small">${t("ep_ready_body")}</p>
        <div class="card" style="text-align:center"><b style="font-size:24px;letter-spacing:2px;font-family:monospace">${esc(p.code)}</b></div>
        <button class="btn primary" id="epOk">${t("ok_got_it")}</button>`, (el, close) => { $("#epOk", el).onclick = close; });
    } catch (e) {
      win?.close();
      toast(e.code === "nothing_to_pack" ? t("ep_none") : e.code === "offline" ? t("ob_need_internet") : t("ep_error"));
    }
    btn.innerHTML = label;
  }
  function saveFile(blob, name) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    toast(t("ts_saved", { name }));
  }
  // The last n months up to this one, oldest first: ["2026-07", ..., "2026-12"].
  function lastMonths(n) {
    const [y, m] = thisMonth().split("-").map(Number);
    return Array.from({ length: n }, (_, i) => {
      const dt = new Date(y, m - 1 - (n - 1 - i), 1);
      return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}`;
    });
  }
  function shiftItem(s) {
    const dt = d(s.start);
    return `<div class="shift-item">
      <div class="date"><div class="d">${dt.getDate()}</div><div class="w">${fmtDate(dt, { weekday: "short" })}</div></div>
      <div class="body">
        <div class="row between"><b>${time(s.start)} – ${s.end ? time(s.end) : t("now")}</b><span class="badge ${s.status}">${t("st_" + s.status)}</span></div>
        <div class="tiny">${s.end ? t("h_worked", { h: fmtH(hours(s)) }) + " · " : ""}${esc(s.site)}${s.rest_day ? " · " + t("rest_day") : ""}${s.end_set_by === "worker" ? " · " + t("set_by_you") : s.end_set_by === "manager" ? " · " + t("set_by_manager") : ""}</div>
        ${s.coworker_confirms ? `<div class="tiny">👥 ${t("cw_confirmed", { n: s.coworker_confirms })}</div>` : ""}
        ${s.ot_grace_min ? `<div class="tiny"><span class="tag amber">${t("sh_grace_tag")} · ${s.ot_grace_min} min</span> ${t("ts_grace_note", { grace: worker?.schedule?.ot_grace_min ?? 15 })}</div>` : ""}
        ${s.note_text ? `<div class="note">🎙 “${esc(s.note_text)}”</div>` : ""}
        ${s.status === "disputed" && s.manager_report ? `<div class="dispute"><b>${t("manager_says", { time: time(s.manager_end) })}</b><br>${esc(s.manager_report)}<br><button class="btn link" style="padding:6px 0 0;justify-content:flex-start;color:var(--red)" data-reply="${s.id}">${t("reply")} →</button></div>` : ""}
        ${s.status === "no_response" ? `<div class="tiny" style="color:var(--amber);margin-top:4px">${t("no_response_help")}</div>` : ""}
      </div></div>`;
  }

  // ---------- Payslip check (designs P1 to P7) ----------
  // P1 home -> P2 photo / P2b file -> P3 AI reading -> P4 "Is this right?" (P4b fix) -> P5 short / P5b paid right
  // -> P6 raise it -> P7 sent. The AI only reads the payslip; the pay maths (check.record) comes from the rules engine.
  let pay = null; // { month, src, file, preview, isPdf, name, res, figs, check, run }
  const PI = {
    camera: `<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/></svg>`,
    file: `<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 16h6"/></svg>`,
    alert: `<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17v.5"/></svg>`,
    send: `<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M21 3 3 10l7 3 3 7z"/><path d="m10 13 4-4"/></svg>`,
    people: `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="9" cy="8" r="3"/><path d="M3 19c0-3 3-5 6-5s6 2 6 5M16 5.5a3 3 0 0 1 0 5.5M18 14c2 .6 3 2.3 3 5"/></svg>`,
    heart: `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M12 20s-8-4.8-8-10.5A4.5 4.5 0 0 1 12 7a4.5 4.5 0 0 1 8 2.5C20 15.2 12 20 12 20z"/></svg>`,
    lock: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>`,
    clip: `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M20 11 12 19a5 5 0 0 1-7-7l8-8a3.5 3.5 0 0 1 5 5l-8 8a2 2 0 0 1-3-3l7-7"/></svg>`,
  };
  // The month to check: last month (pay for a month is paid by the 7th of the next one).
  const payMonth = () => { const td = d(API.today() + "T00:00"), p = new Date(td.getFullYear(), td.getMonth() - 1, 1); return `${p.getFullYear()}-${String(p.getMonth() + 1).padStart(2, "0")}`; };
  const monthOnly = (ym) => fmtDate(d(ym + "-01T00:00"), { month: "long" });
  const dayMon = (dt) => fmtDate(dt, { day: "numeric", month: "short" });
  // Checks done on this phone, by month: { status, owed, raised, sent_at, reply_due }
  const payChecks = () => store.get("payChecks", {}) || {};
  const saveCheck = (m, v) => store.set("payChecks", { ...payChecks(), [m]: { ...(payChecks()[m] || {}), ...v } });
  const figLabel = (f) => (t("fig_" + f.key) === "fig_" + f.key ? f.label : t("fig_" + f.key));
  const fmtFig = (f) => f.value == null ? "—" : f.unit === "h" ? `${f.value}h` : money(f.value);
  const figVal = (key) => pay.figs.find((f) => f.key === key)?.value;
  const isShort = (c) => c.status === "short" || (c.status == null && Number(c.owed) > 0.009);
  const checkTag = (c) => c.status === "no_record" ? `<span class="tag grey">${t("ps_tag_norec")}</span>` : isShort(c) ? `<span class="tag red">${t("ps_tag_short", { amount: money(c.owed) })}</span>` : `<span class="tag green">${t("ps_paid_right")}</span>`;

  // P1: Check your payslip
  screens.payslip = async () => {
    stopCam(); $("#topbar").hidden = true; setTab("payslip");
    const month = payMonth(), td = d(API.today() + "T00:00");
    const paidOn = new Date(td.getFullYear(), td.getMonth(), profile().pay_day || 7);
    const mine = payChecks()[month];
    main.innerHTML = `
      <div class="ps-head"><h1>${t("ps_title")}</h1>${biLine("ps_title")}<p class="muted small">${t("ps_intro")}</p></div>
      <button class="ps-banner ${mine?.raised ? "sent" : ""}" id="psBanner" ${mine?.raised ? "" : "disabled"}>${ICON.cash}<div>
        <b>${mine?.raised ? t("ps_banner_sent", { month: monthOnly(month), amount: money(mine.owed) }) : mine ? t("ps_banner_done", { month: monthOnly(month) }) : td >= paidOn ? t("ps_banner_ready", { month: monthOnly(month) }) : t("ps_banner_due", { month: monthOnly(month), date: dayMon(paidOn) })}</b>
        <div class="tiny" id="psSub">${mine?.raised ? bannerSub(mine) : ""}</div></div></button>
      <div class="ps-tiles">
        <button class="ps-tile dark" data-go="#payphoto"><span class="ti">${PI.camera}</span><b>${t("ps_take")}</b><span class="tiny">${t("ps_take_sub")}</span></button>
        <button class="ps-tile" data-go="#payfile"><span class="ti">${PI.file}</span><b>${t("ps_upload")}</b><span class="tiny">${t("ps_upload_sub")}</span></button>
      </div>
      <div class="card ps-past" id="psPast"><b>${t("ps_past")}</b><div class="spinner dark"></div></div>
      <button class="btn link" id="none">${t("no_payslip")}</button>`;
    $("#none").onclick = noPayslip;
    if (mine?.raised) $("#psBanner").onclick = () => sentScreen({ month, ...mine });
    // Shift count for the banner, and past checks (server history + checks on this phone).
    API.shifts(WORKER_ID, month).then((list) => {
      const n = mergeLocal(list, month).filter((s) => s.end).length, sub = $("#psSub");
      if (!sub || mine?.raised) return;
      const shifts = n ? t("ps_n_shifts", { n, month: monthOnly(month) }) : t("ps_no_shifts", { month: monthOnly(month) });
      sub.textContent = !mine && td >= paidOn ? `${t("ps_paid_on", { date: dayMon(paidOn) })} · ${shifts}` : shifts;
    }).catch(() => {});
    let hist = [];
    try { hist = await API.payslipHistory(WORKER_ID); } catch { /* offline: local only */ }
    const byMonth = {};
    hist.forEach((h) => (byMonth[h.month] = h));
    Object.entries(payChecks()).forEach(([m, c]) => (byMonth[m] = { month: m, ...byMonth[m], ...c }));
    const rows = Object.values(byMonth).filter((h) => h.status).sort((a, b) => b.month.localeCompare(a.month));
    const past = $("#psPast"); if (!past) return;
    // A check the server kept (h.payslip) opens again: its result, or what was sent if it was raised.
    past.innerHTML = `<b>${t("ps_past")}</b>` + (rows.length
      ? rows.map((h) => h.payslip
        ? `<button class="r ps-past-open" data-pm="${esc(h.month)}"><span>${esc(monthLabel(h.month))}${h.raised ? ` <span class="tiny">· ${t("ps_sent_short")}</span>` : ""}</span><span class="row" style="gap:6px">${checkTag(h)}<span class="muted">›</span></span></button>`
        : `<div class="r"><span>${esc(monthLabel(h.month))}${h.raised ? ` <span class="tiny">· ${t("ps_sent_short")}</span>` : ""}</span>${checkTag(h)}</div>`).join("")
      : `<p class="tiny">${t("ps_no_past")}</p>`);
    past.querySelectorAll("[data-pm]").forEach((b) => b.onclick = () => openPastCheck(rows.find((h) => h.month === b.dataset.pm)));
  };

  // Under the banner for a month that was sent: until when they have to answer, or the claim's answer.
  function bannerSub(m) {
    if (m.stage === "approved") return t("tm_claim_st_approved");
    if (m.stage === "unsuccessful") return t("tm_claim_not_approved");
    if (m.stage === "withdrawn") return t("tm_claim_st_withdrawn");
    const due = isClaim(m) ? (m.stage === "manager" ? m.manager_due : m.supervisor_due || m.manager_due) || m.reply_due : m.reply_due;
    if (!due) return "";
    const dt = d(String(due).length === 10 ? due + "T00:00" : due);
    return isNaN(dt) ? "" : t("ps_waiting_until", { date: dayMon(dt) });
  }
  // Open a past payslip check again (Past checks on the payslip screen). The figures and the pay check are the
  // server's, as stored when the photo was read; nothing is worked out again here.
  function openPastCheck(h) {
    if (!h?.payslip) return;
    const p = h.payslip, path = h.photo_path, isPdf = !!path && /\.pdf$/i.test(path);
    pay = { month: p.month || h.month, src: "#payslip", file: null, isPdf, name: null, run: Date.now(), hash: location.hash,
      preview: path && !isPdf ? `/uploads/${path}` : null, fileUrl: path ? `/uploads/${path}` : null,
      res: p, figs: (p.figures || []).map((f) => ({ ...f })), check: p.check };
    const sent = { ...(h.sent_at ? h : {}), ...(payChecks()[h.month] || {}) };
    if (h.raised && sent.sent_at) return sentScreen({ ...sent, month: h.month });
    showResult();
  }

  // P2: Take a photo (rear camera with corner guides; falls back to the phone's camera app)
  screens.payphoto = async () => {
    stopCam(); setTab(null);
    setTop({ title: t("ps_take"), back: "#payslip", sub: l2("ps_take") });
    main.innerHTML = `
      <div class="cam doc">
        <span class="cam-chip doc-chip" id="docChip">${t("ps_fit_corners")}</span>
        <video id="vid" playsinline muted autoplay></video>
        <div class="corners"><i></i><i></i><i></i><i></i></div>
        <span class="cam-hint" id="camHint"></span>
      </div>
      <p class="tiny ps-tips"><span>✓ ${t("ps_tip_flat")}</span><span>✓ ${t("ps_tip_light")}</span><span>✓ ${t("ps_tip_whole")}</span></p>
      <input type="file" accept="image/*" capture="environment" id="docFile" hidden>
      <button class="shutter" id="snap" aria-label="${t("ps_take")}"></button>`;
    const vid = $("#vid"), here = location.hash;
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error("no camera api");
      camStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment", width: { ideal: 1920 } }, audio: false });
      if (location.hash !== here || !$("#vid")) return stopCam();
      vid.srcObject = camStream;
    } catch { vid.hidden = true; $("#camHint").textContent = t("ps_cam_fallback"); }
    $("#snap").onclick = async () => {
      if (!camStream) return $("#docFile").click();
      const c = document.createElement("canvas"); c.width = vid.videoWidth || 1280; c.height = vid.videoHeight || 960;
      c.getContext("2d").drawImage(vid, 0, 0, c.width, c.height);
      const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.92));
      stopCam();
      const photo = await prepPhoto(blob, 1600);
      readPayslip({ file: photo.blob, preview: photo.dataUrl, isPdf: false, src: "#payphoto" });
    };
    $("#docFile").addEventListener("change", async (e) => {
      const f = e.target.files[0]; if (!f) return;
      const photo = await prepPhoto(f, 1600);
      readPayslip({ file: photo.blob, preview: photo.dataUrl, isPdf: false, src: "#payphoto" });
    });
  };

  // P2b: Upload a file (PDF, photo or screenshot)
  const MAX_FILE_MB = 10; // GUESS: ask Yisan what the server accepts
  screens.payfile = () => {
    stopCam(); setTab(null);
    setTop({ title: t("ps_upload"), back: "#payslip", sub: l2("ps_upload") });
    main.innerHTML = `
      <label class="ps-drop" for="pf">
        <span class="ti">${PI.file}</span><b>${t("ps_choose")}</b><span class="tiny">${t("ps_choose_sub")}</span>
        <span class="src"><span>${t("ps_src_files")}</span><span>${t("ps_src_photos")}</span></span>
      </label>
      <input type="file" id="pf" accept="application/pdf,image/*" hidden>
      <div id="sel"></div>
      <div class="ob-foot sticky"><button class="btn primary" id="go" disabled>${t("ps_check_this")}</button></div>`;
    let file = null;
    $("#pf").addEventListener("change", (e) => {
      const f = e.target.files[0]; if (!f) return;
      const pdf = f.type === "application/pdf" || /\.pdf$/i.test(f.name), img = f.type.startsWith("image/");
      const tooBig = f.size > MAX_FILE_MB * 1048576, bad = !pdf && !img;
      file = bad || tooBig ? null : f;
      const kb = f.size < 1048576 ? `${Math.max(1, Math.round(f.size / 1024))} KB` : `${(f.size / 1048576).toFixed(1)} MB`;
      $("#sel").innerHTML = `<p class="tiny lbl">${t("ps_selected")}</p>
        <div class="ps-file ${file ? "on" : "bad"}"><span class="thumb">${PI.file}</span>
          <div style="flex:1;min-width:0"><b class="ell">${esc(f.name)}</b><div class="tiny">${pdf ? "PDF" : t("ps_image")} · ${kb}</div>
          ${bad ? `<div class="tiny err-txt">${t("ps_bad_type")}</div>` : tooBig ? `<div class="tiny err-txt">${t("ps_too_big", { mb: MAX_FILE_MB })}</div>` : ""}</div>
          ${file ? `<span class="okc">✓</span>` : ""}</div>`;
      $("#go").disabled = !file;
    });
    $("#go").onclick = async () => {
      if (!file) return;
      const pdf = file.type === "application/pdf" || /\.pdf$/i.test(file.name);
      if (pdf) return readPayslip({ file, preview: null, isPdf: true, name: file.name, src: "#payfile" });
      const photo = await prepPhoto(file, 1600);
      readPayslip({ file: photo.blob, preview: photo.dataUrl, isPdf: false, name: file.name, src: "#payfile" });
    };
  };

  // P3: Reading your payslip. The ticks are paced on a timer (the API answers once, at the end), so they
  // only show the AI is still working; the last step waits for the real answer (up to 90 s).
  const READ_STEPS = ["ps_step_1", "ps_step_2", "ps_step_3", "ps_step_4"];
  async function readPayslip(input) {
    const run = Date.now();
    pay = { ...input, month: payMonth(), run, hash: location.hash };
    window.scrollTo(0, 0);
    $("#topbar").hidden = true; setTab(null);
    main.innerHTML = `
      <div class="ps-read">
        <div class="doc-scan">${input.preview ? `<img src="${input.preview}" alt="">` : `<i class="l h"></i><i class="l"></i><i class="l"></i><i class="l s"></i><i class="l"></i><i class="l s"></i>`}<span class="scan"></span></div>
        <div><h2>${t("ps_reading")}</h2>${biLine("ps_reading")}</div>
        <div class="card ps-steps" id="steps">${READ_STEPS.map((k, i) => `<div class="st" data-i="${i}"><span class="dot"></span>${t(k)}</div>`).join("")}</div>
        <p class="tiny">${t("ps_ai_only")}</p>
        <p class="tiny amber-txt" id="slow" hidden>${t("ps_slow")}</p>
      </div>`;
    const live = () => pay?.run === run && location.hash === pay.hash && $("#steps");
    let step = 0;
    const paint = (n, done) => document.querySelectorAll("#steps .st").forEach((el, i) => { el.className = "st " + (i < n || done ? "done" : i === n ? "now" : ""); });
    paint(0);
    const iv = setInterval(() => {
      if (!live()) return clearInterval(iv);
      if (step < READ_STEPS.length - 1) paint(++step);
      if (Date.now() - run > 15000) $("#slow").hidden = false;
    }, 1300);
    try {
      const res = await API.payslip(input.file, pay.month, WORKER_ID);
      clearInterval(iv);
      if (!live()) return;
      paint(0, true);
      pay.res = res; pay.month = res.month || pay.month;
      pay.figs = (res.figures || []).map((f) => ({ ...f }));
      pay.check = res.check;
      await sleep(450);
      if (live()) confirmScreen();
    } catch (err) {
      clearInterval(iv);
      if (!live()) return;
      if (err.code === "photo_unreadable" || err.code === "photo_unclear") return unreadable();
      $("#topbar").hidden = false; setTop({ title: t("ps_title"), back: "#payslip" });
      const slow = err.code === "timeout" || err.code === "ai_busy";
      main.innerHTML = `<div class="status-banner bad"><div class="icon">${slow ? "⏱" : "⚠"}</div><div><h2>${t(slow ? "slow_title" : "error_generic")}</h2>
          ${slow ? `<p>${t("slow_body")}</p>` : API.SOURCE !== "mock" ? `<p class="small">${esc(err.message)}</p>` : ""}</div></div>
        <button class="btn primary" data-go="${input.src}">${t("try_again")}</button>`;
    }
  }

  function unreadable() {
    window.scrollTo(0, 0);
    $("#topbar").hidden = false; setTop({ title: t("ps_title"), back: "#payslip" });
    main.innerHTML = `
      <div class="status-banner bad"><div class="icon">📄</div><div><h2>${t("unreadable_title")}</h2><p>${t("unreadable_body")}</p></div></div>
      <div class="card small stack"><b>${t("tips")}</b><div>• ${t("tip1")}</div><div>• ${t("tip2")}</div><div>• ${t("tip3")}</div></div>
      <button class="btn primary" data-go="#payphoto">${PI.camera} ${t("ps_retake")}</button>
      <button class="btn white" data-go="#payfile">${PI.file} ${t("ps_upload_again")}</button>`;
  }
  function noPayslip() {
    main.innerHTML = `
      <div class="status-banner warn"><div class="icon">💵</div><div><h2>${t("nopay_title")}</h2><p>${t("nopay_body")}</p></div></div>
      <div class="card stack small"><b>${t("nopay_what")}</b><div>• ${t("nopay_1")}</div><div>• ${t("nopay_2")}</div><div>• ${t("nopay_3")}</div></div>
      <div class="card stack" id="salLog"><b>${t("sal_title", { month: monthOnly(payMonth()) })}</b>
        <div class="tiny">${t("sal_due", { date: dayMon(salaryDue(payMonth())) })}</div>
        <button class="btn ghost" id="salNo">${t("sal_not_paid", { month: monthOnly(payMonth()) })}</button>
        <button class="btn ghost" id="salGot">${t("sal_got")}</button>
        <div id="salList"></div></div>
      <button class="btn primary" data-go="#share">${t("get_help")}</button>
      <button class="btn link" data-go="#payslip">${t("back")}</button>`;
    salaryLog();
  }

  // Salary not paid / received: the worker's own log, shared with the NGO in the case (salary.py).
  function salaryDue(ym) { const [y, m] = ym.split("-").map(Number); return new Date(y, m, 7); }  // 7 days after month end
  function salaryLog() {
    const month = payMonth(), list = $("#salList");
    const show = (rows) => { if (list) list.innerHTML = rows.map((e) => `<div class="small">${esc(monthOnly(e.month))}: ${e.kind === "not_paid"
      ? t("sal_logged_none") : t("sal_logged_got", { amount: money(e.amount), date: dayMon(d(e.received_on + "T00:00")) })}${e.late_days ? ` · <span class="muted">${t("sal_late", { n: e.late_days })}</span>` : ""}</div>`).join(""); };
    API.salaryList(WORKER_ID).then(show).catch(() => {});
    const save = async (kind, amount, date, photo) => {
      try { await API.salaryLog(WORKER_ID, month, kind, amount, date, photo); toast(t("sal_saved")); show(await API.salaryList(WORKER_ID)); }
      catch (e) { toast(e.code === "not_due_yet" ? t("sal_not_due", { date: dayMon(salaryDue(month)) }) : e.code === "already_received" ? t("sal_saved") : errText(e)); }
    };
    $("#salNo").onclick = () => save("not_paid");
    $("#salGot").onclick = () => receivedSheet(month, () => API.salaryList(WORKER_ID).then(show).catch(() => {}));
  }

  // Show what was read: an image in a sheet, a PDF in a new tab.
  function viewPayslip() {
    if (pay.isPdf) { window.open(pay.file ? URL.createObjectURL(pay.file) : pay.fileUrl, "_blank"); return; }
    if (!pay.preview) return;
    sheet(`<img src="${esc(pay.preview)}" alt="" style="width:100%;border-radius:12px"><button class="btn white" id="x">${t("close")}</button>`, (el, close) => { $("#x", el).onclick = close; });
  }
  // Lines still unread after the server counted missing pay lines as $0 (only basic pay or the total can be).
  // Overtime hours read as missing while overtime pay was read are worked out from the pay: not unread.
  const unreadKeys = () => {
    const keys = new Set([...(pay.res.missing || []), ...pay.figs.filter((f) => f.value == null).map((f) => f.key)]);
    if (figVal("ot_pay") != null) keys.delete("ot_hours");
    return keys;
  };

  // P4: Is this right?
  function confirmScreen() {
    window.scrollTo(0, 0);
    $("#topbar").hidden = false; setTab(null);
    setTop({ title: t("ps_is_right"), back: pay.src, sub: l2("ps_is_right") });
    const unread = unreadKeys().size;
    main.innerHTML = `
      <div class="card ps-view"><span class="thumb">${pay.preview ? `<img src="${pay.preview}" alt="">` : PI.file}</span>
        <p class="small muted">${t("ps_we_read")}</p><button class="link-btn u" id="view">${t("ps_view")}</button></div>
      ${unread ? `<div class="status-banner warn" style="padding:12px 14px"><div class="icon" style="font-size:20px">!</div><p class="small">${t("unread_n", { n: unread })}</p></div>` : ""}
      <div class="card sum">
        <div class="r"><span>${t("ps_employer")}</span><b>${esc(pay.res.employer || "—")}</b></div>
        <div class="r"><span>${t("ps_pay_month")}</span><b>${esc(monthLabel(pay.month))}</b></div>
        ${pay.figs.map((f) => `<div class="r"><span>${esc(figLabel(f))}${(pay.res.zeroed || []).includes(f.key) ? `<span class="tiny muted"> · ${t("ps_not_on_slip")}</span>` : ""}</span><b class="${f.value == null && unreadKeys().has(f.key) ? "amber" : ""}">${fmtFig(f)}</b></div>`).join("")}
      </div>
      <p class="tiny">✨ ${t("read_by_ai")}</p>
      <div class="ob-foot sticky">
        <button class="btn primary" id="yes">✓ ${t("ps_yes")}</button><button class="btn white" id="no">${t("ps_no")}</button>
      </div>`;
    $("#view").onclick = viewPayslip;
    $("#no").onclick = fixScreen;
    $("#yes")?.addEventListener("click", () => showResult());
  }

  // P4b: Something is wrong or missing. Workers don't type figures in: every number must come from the
  // payslip itself, so the employer can't say the worker made it up. They retake the photo or upload the
  // file again. A pay line not on the payslip already counts as $0 (server: zero_missing_lines); only basic
  // pay or the total can still be unread, and the worker can go on without it.
  function fixScreen() {
    window.scrollTo(0, 0);
    setTop({ title: t("ps_fix_title"), back: confirmScreen, sub: l2("ps_fix_title") });
    const unread = unreadKeys();
    const flagged = pay.figs.filter((f) => unread.has(f.key) || f.confidence < 0.8);
    main.innerHTML = `
      <p class="small muted">${t("ps_fix_photo_only")}</p>
      ${flagged.length ? `<div class="card sum">${flagged.map((f) => `<div class="r"><span>${esc(figLabel(f))}</span><b class="amber">${unread.has(f.key) ? t("ps_not_found_short") : fmtFig(f) + " ?"}</b></div>`).join("")}</div>` : ""}
      <div class="card small stack"><b>${t("tips")}</b><div>• ${t("tip1")}</div><div>• ${t("tip2")}</div><div>• ${t("tip3")}</div></div>
      <button class="btn primary" data-go="#payphoto">${PI.camera} ${t("ps_retake")}</button>
      <button class="btn white" data-go="#payfile">${PI.file} ${t("ps_upload_again")}</button>
      ${unread.size ? `<button class="btn link" id="goOn">${t("ps_go_on_read")}</button><p class="tiny">${t("ps_go_on_hint")}</p>` : ""}`;
    $("#goOn")?.addEventListener("click", () => showResult());
  }

  // "June 2026 – October 2026" in the worker's language (the server's own text is English).
  function caseMonths(sum) {
    const list = sum.month_list || [];
    if (!list.length) return sum.months || "";
    const first = monthLabel(list[0]), last = monthLabel(list[list.length - 1]);
    return first === last ? first : `${first} – ${last}`;
  }

  // What else the check found (unread lines, limits); shown on both results.
  // Flags carry their numbers (api.js flagData), so a line such as the overtime grace can say how much.
  const flagVars = (f) => Object.fromEntries(Object.entries(f).filter(([k]) => k !== "kind")
    .map(([k, v]) => [k, k === "amount" && typeof v === "number" ? v.toLocaleString("en-SG", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : esc(v)]));
  const flagsCard = (c) => {
    const seen = new Set(), list = (c.flagData || (c.flags || []).map((k) => ({ kind: k }))).filter((f) => !seen.has(f.kind) && seen.add(f.kind));
    return list.length ? `<div class="card stack small"><b>${t("also_found")}</b>${list.map((f) => `<div>⚠ ${t("flag_" + f.kind) === "flag_" + f.kind ? esc(f.kind) : t("flag_" + f.kind, flagVars(f))}</div>`).join("")}</div>` : "";
  };

  // P5 short / P5b paid right
  function showResult() {
    window.scrollTo(0, 0);
    const c = pay.check, r = c.record || {}, m = esc(monthLabel(pay.month));
    $("#topbar").hidden = false; setTab(null);
    setTop({ title: t("ps_title"), back: "#payslip" });
    saveCheck(pay.month, { status: c.status === "no_record" ? "no_record" : isShort(c) ? "short" : "paid_right", owed: Number(c.owed) || 0 });
    if (c.status === "no_record") {
      // No shifts in Saksi for the payslip's month: nothing to compare, so no claim either way.
      main.innerHTML = `
        <div class="ps-res"><span class="res-ic">${PI.alert}</span><div>
          <h1>${t("ps_norec_title", { month: m })}</h1>${biLine("ps_norec_title", { month: m })}
          <p class="muted small">${t("ps_norec_sub")}</p></div></div>
        <div class="ob-foot sticky"><button class="btn primary" data-go="#payslip">${withL2(t("done"), "done")}</button></div>`;
      return;
    }
    if (!isShort(c)) {
      // "unknown": nothing short in the lines that were read, but a line was unread or the law's overtime rules
      // don't cover this salary, so the app does not say "paid right".
      const unsure = c.status === "unknown";
      main.innerHTML = `
        <div class="done-ic">✓</div>
        <div><h1>${t(unsure ? "ps_unknown_title" : "ps_right_title")}</h1>${biLine(unsure ? "ps_unknown_title" : "ps_right_title")}<p class="muted small">${m} · ${t(unsure ? "ps_unknown_sub" : "ps_right_sub")}</p></div>
        <div class="card sum">
          <div class="r head"><b>${t("ps_adds_up")}</b></div>
          <div class="r"><span>${t("fig_basic_pay")}</span><b>${money(r.basic_pay ?? figVal("basic_pay"))}</b></div>
          <div class="r"><span>${t("overtime")} · ${r.ot_hours}h × ${money(r.ot_rate)}</span><b>${money(r.ot_pay)}</b></div>
          <div class="r"><span>${t("ps_rest_pay")}</span><b>${money(r.rest_day_pay || 0)}</b></div>
          ${r.ph_pay ? `<div class="r"><span>${t("ps_ph_pay")}</span><b>${money(r.ph_pay)}</b></div>` : ""}
          ${r.allowances ? `<div class="r"><span>${t("fig_allowances")}</span><b>${money(r.allowances)}</b></div>` : ""}
          <div class="r"><span>${t("fig_deductions")}</span><b>−${money(r.deductions || 0)}</b></div>
          <div class="r total"><b>${t("ps_should_get")}</b><b>${money(r.total)}</b></div>
          <div class="r paid"><span>${t("ps_payslip_says")}</span><b>${money(figVal("total_paid"))} ✓</b></div>
        </div>
        <p class="tiny">${t("ps_rate_note", { hourly: money(r.hourly), basic: roundDollars(r.basic_pay ?? figVal("basic_pay")) })}</p>
        ${flagsCard(c)}
        <div class="ob-foot sticky"><button class="btn primary" data-go="#payslip">${withL2(t("done"), "done")}</button></div>`;
      return;
    }
    const rows = [
      ["fig_basic_pay", figVal("basic_pay"), r.basic_pay, money],
      ["fig_ot_hours", figVal("ot_hours"), r.ot_hours, (v) => `${v}h`],
      ["fig_ot_pay", figVal("ot_pay"), r.ot_pay, money],
      ...(r.rest_day_pay ? [["ps_rest_pay", null, r.rest_day_pay, money]] : []),
      ...(r.ph_pay ? [["ps_ph_pay", null, r.ph_pay, money]] : []),
      ...(r.allowances || figVal("allowances") ? [["fig_allowances", figVal("allowances"), r.allowances, money]] : []),
      ["fig_deductions", figVal("deductions"), r.deductions, money],
    ];
    const otDiff = Math.abs((figVal("ot_hours") ?? 0) - (r.ot_hours ?? 0)) > 0.009;
    main.innerHTML = `
      <div class="ps-res"><span class="res-ic bad">${PI.alert}</span><div>
        <h1>${t("ps_short_title", { amount: money(c.owed) })}</h1>${biLine("ps_short_title", { amount: money(c.owed) })}
        <p class="muted small">${m} · ${t("ps_short_sub")}</p></div></div>
      <div class="card ps-cmp">
        <div class="r hd"><span></span><span>${t("ps_col_payslip")}</span><span>${t("ps_col_record")}</span></div>
        ${rows.map(([k, a, b, f]) => { const diff = Math.abs((a ?? 0) - (b ?? 0)) > 0.009; return `<div class="r ${diff ? "diff" : ""}"><span>${t(k)}</span><span>${a == null ? "—" : f(a)}</span><b>${f(b ?? 0)}</b></div>`; }).join("")}
        <div class="r total"><b>${t("total")}</b><b>${money(figVal("total_paid"))}</b><b>${money(r.total)}</b></div>
      </div>
      <div class="ps-note">${otDiff ? t("ps_ot_note", { h: r.ot_hours, n: r.shifts, rate: money(r.ot_rate), pay: money(r.ot_pay) }) : t("ps_gen_note", { n: r.shifts })}</div>
      ${flagsCard(c)}
      <div class="row between ps-links"><button class="link-btn u" id="seeShifts">${t("ps_see_shifts", { month: monthOnly(pay.month) })}</button><button class="link-btn u" id="wrong">${t("ps_details_wrong")}</button></div>
      ${packButton()}
      ${API.MOCK ? "" : `<button class="btn white" id="exportTs">${t("ts_export_proof")}</button>`}
      <div class="ob-foot sticky"><button class="btn primary" id="raise">${withL2(t("ps_raise"), "ps_raise")}</button></div>`;
    $("#seeShifts").onclick = () => { shiftsMonth = pay.month; location.hash = "#shifts"; };
    $("#wrong").onclick = fixScreen;
    $("#raise").onclick = () => raiseScreen();
    $("#exportTs")?.addEventListener("click", () => exportTimesheet(pay.month));
    bindPack();
  }

  // P6: Raise this. GUESS: the server knows who the project director is and delivers the message.
  function raiseMessage() {
    const c = pay.check, r = c.record || {};
    const otDiff = Math.abs((figVal("ot_hours") ?? 0) - (r.ot_hours ?? 0)) > 0.009;
    const body = otDiff
      ? t("ps_msg_ot", { ph: figVal("ot_hours"), pp: money(figVal("ot_pay")), rh: r.ot_hours, rp: money(r.ot_pay) })
      : t("ps_msg_total", { paid: money(figVal("total_paid")), rec: money(r.total) });
    return { title: t("ps_msg_title", { month: monthLabel(pay.month), amount: money(c.owed) }), body: `${body} ${t("ps_msg_end")}` };
  }
  function raiseScreen() {
    window.scrollTo(0, 0);
    // First choice: a pay claim to the worker's own Site Supervisor (48 hours, then the Site Manager). A worker with
    // no Site Supervisor still sends to "supervisor": the server starts the claim at the Site Manager.
    if (pay.to !== "caseworker") pay.to = "supervisor";
    pay.ngo = pay.ngo || "TWC2"; pay.voice = null;
    $("#topbar").hidden = false; setTab(null);
    setTop({ title: t("ps_raise"), back: showResult, sub: l2("ps_raise") });
    const msg = raiseMessage(), r = pay.check.record || {};
    const sup = worker?.group?.supervisor || null;
    const opt = (k, ic, title, sub) => `<button class="ps-opt ${pay.to === k ? "on" : ""}" data-to="${k}"><span class="oi">${ic}</span><span style="flex:1"><b>${title}</b><span class="tiny">${sub}</span></span><span class="radio"></span></button>`;
    main.innerHTML = `
      <p class="small muted">${t("ps_who")}</p>
      <div class="stack" id="opts">
        ${sup ? opt("supervisor", PI.people, t("cl_to_supervisor"), t("cl_to_supervisor_sub", { name: esc(sup) }))
          : opt("supervisor", PI.people, t("ps_to_director"), t("ps_to_director_sub"))}
        ${opt("caseworker", PI.heart, t("ps_to_caseworker"), t("ps_to_caseworker_sub"))}
      </div>
      <div class="chips" id="ngo" ${pay.to === "caseworker" ? "" : "hidden"}><button class="${pay.ngo === "TWC2" ? "on" : ""}" data-ngo="TWC2">TWC2</button><button class="${pay.ngo === "MWC" ? "on" : ""}" data-ngo="MWC">MWC</button></div>
      <p class="small muted">${t("ps_we_send")}</p>
      <div class="card ps-msg"><b>${esc(msg.title)}</b><p class="small">${esc(msg.body)}</p>
        <div class="att"><span>${PI.clip} ${t(pay.isPdf ? "ps_att_file" : "ps_att_photo")}</span><span>${PI.clip} ${t("ps_att_shifts", { n: r.shifts ?? 0 })}</span><span>${PI.clip} ${t("ps_att_breakdown")}</span></div></div>
      <div class="card ps-voice" id="pv"></div>
      <div class="stack" id="supExtra" ${pay.to === "supervisor" ? "" : "hidden"}>
        ${pay.preview || pay.fileUrl || pay.file ? `<label class="check-row small"><input type="checkbox" id="sharePhoto" ${pay.sharePhoto ? "checked" : ""}> ${t("cl_include_photo")}</label>` : ""}
        <p class="tiny lockline">${PI.lock} ${t("cl_what_they_see")}</p>
      </div>
      <div class="ob-foot sticky"><button class="btn primary" id="send"></button></div>`;
    const paintSend = () => ($("#send").innerHTML = `${PI.send} ${pay.to === "supervisor" ? t("cl_send") : t("ps_send_ngo", { ngo: pay.ngo })}`);
    paintSend();
    $("#sharePhoto")?.addEventListener("change", (e) => { pay.sharePhoto = e.target.checked; });
    $("#opts").addEventListener("click", (e) => {
      const b = e.target.closest("[data-to]"); if (!b) return;
      pay.to = b.dataset.to;
      document.querySelectorAll("#opts .ps-opt").forEach((o) => o.classList.toggle("on", o === b));
      $("#ngo").hidden = pay.to !== "caseworker"; $("#supExtra").hidden = pay.to !== "supervisor"; paintSend();
    });
    $("#ngo").addEventListener("click", (e) => {
      const b = e.target.closest("[data-ngo]"); if (!b) return;
      pay.ngo = b.dataset.ngo; document.querySelectorAll("#ngo button").forEach((o) => o.classList.toggle("on", o === b)); paintSend();
    });
    // Optional voice note in the worker's language, sent with the message as it is.
    let rec = null;
    const pv = $("#pv");
    const paintVoice = (state, secs) => {
      pv.innerHTML = `<div style="flex:1">${state === "rec" ? `<b>${t("voice_rec", { time: mmss(secs || 0) })}</b><div class="tiny">${t("voice_stop")}</div>`
        : state === "ready" ? `<b>✓ ${t("ps_voice_ready", { time: mmss(pay.voice.secs) })}</b> <button class="link-btn" id="vDel">${t("ps_voice_remove")}</button>`
        : `<span class="small muted">${t("ps_voice_ph")}</span>${state ? `<div class="tiny err-txt">${esc(state)}</div>` : ""}`}</div>
        ${state === "ready" ? "" : `<button class="mic ${state === "rec" ? "rec" : ""}" id="vMic" aria-label="${t("voice_title")}">${state === "rec" ? ICON.stop : ICON.mic}</button>`}`;
      $("#vDel", pv)?.addEventListener("click", () => { pay.voice = null; paintVoice(""); });
      $("#vMic", pv)?.addEventListener("click", async () => {
        if (rec) { const v = await rec.stop(); rec = null; pay.voice = v; return paintVoice("ready"); }
        try { rec = await startRecording((s) => { if ($("#vMic")) paintVoiceTick(s); }); paintVoice("rec", 0); }
        catch (e) { paintVoice(t(e.name === "NotAllowedError" ? "voice_blocked" : "voice_unsupported")); }
      });
    };
    const paintVoiceTick = (s) => { const b = $("#pv b"); if (b) b.textContent = t("voice_rec", { time: mmss(s) }); };
    paintVoice("");
    window.addEventListener("hashchange", () => { rec?.stop(); rec = null; }, { once: true });
    $("#send").onclick = async () => {
      if (rec) { pay.voice = await rec.stop(); rec = null; }
      $("#send").innerHTML = `<div class="spinner"></div>`;
      const claim = pay.to === "supervisor";
      const data = { to: pay.to, ngo: claim ? null : pay.ngo, month: pay.month, owed: Number(pay.check.owed), message: `${msg.title}\n${msg.body}`,
        attachments: ["payslip", "shifts", "breakdown"], lang: LANG, share_photo: claim && !!$("#sharePhoto")?.checked };
      try {
        const res = await API.raise(pay.res.payslip_id, data, pay.voice?.blob || null);
        const done = claim
          ? { raised: "supervisor", ngo: null, raise_id: res.raise_id ?? null, sent_at: res.sent_at || API.now(), reply_due: res.reply_due || null,
            supervisor_due: res.supervisor_due || null, manager_due: res.manager_due || null, stage: res.stage || "supervisor", status: "short", owed: data.owed }
          : { raised: pay.to, ngo: data.ngo, sent_at: res.sent_at || API.now(), reply_due: res.reply_due || null, status: "short", owed: data.owed };
        saveCheck(pay.month, done);
        sentScreen({ month: pay.month, ...done });
        if (claim) askNotify();
      } catch (e) {
        // A claim for this payslip is already waiting for an answer: show that one.
        if (e.code === "claim_open") {
          const mine = payChecks()[pay.month] || {};
          return sentScreen({ month: pay.month, owed: data.owed, ...mine, raised: "supervisor" });
        }
        toast(e.code === "offline" ? t("ob_need_internet") : errText(e)); paintSend();
      }
    };
  }

  // After a pay claim is sent: may Saksi tell the worker the answer with a notification (web push, notify.py)?
  // Asked only after the claim, and the phone's own permission prompt only comes after "Turn on".
  const pushReady = () => "Notification" in window && "serviceWorker" in navigator && "PushManager" in window && window.isSecureContext;
  function notifyOff() {
    if (store.get("notifyOffShown", false)) return;
    store.set("notifyOffShown", true);
    toast(t("cl_notify_off"), 4000);
  }
  function urlBase64ToUint8Array(b64) {
    const pad = "=".repeat((4 - (b64.length % 4)) % 4);
    const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(raw, (c) => c.charCodeAt(0));
  }
  // Log out: stop pay-claim notifications on this phone, so the next person to sign in does not get them.
  async function pushOff() {
    try {
      if (!("serviceWorker" in navigator)) return;
      const reg = await navigator.serviceWorker.getRegistration();
      const sub = await reg?.pushManager?.getSubscription();
      if (!sub) return;
      await Promise.race([API.pushUnsubscribe(sub.endpoint).catch(() => null), new Promise((r) => setTimeout(r, 4000))]);
      await sub.unsubscribe();
    } catch { /* never stops the log-out */ }
  }
  async function askNotify() {
    if (API.MOCK) return;
    if (!pushReady()) return notifyOff();
    if (Notification.permission === "denied") return notifyOff();
    // Already on for this phone: nothing to ask.
    if (Notification.permission === "granted") {
      const reg = await navigator.serviceWorker.getRegistration().catch(() => null);
      if (await reg?.pushManager.getSubscription().catch(() => null)) return;
    }
    const keyP = API.pushKey().catch(() => null); // fetched now, so the permission prompt still follows the tap
    sheet(`<h2>${t("cl_notify_q")}</h2>
      <button class="btn primary" id="nYes">${t("cl_notify_yes")}</button>
      <button class="btn link" id="nNo">${t("cl_notify_no")}</button>`, (el, close) => {
      $("#nNo", el).onclick = () => { close(); notifyOff(); };
      $("#nYes", el).onclick = async () => {
        close();
        try {
          const perm = await Notification.requestPermission();
          const k = await keyP;
          if (perm !== "granted" || !k?.enabled || !k.key) return notifyOff();
          const reg = await navigator.serviceWorker.ready;
          const sub = (await reg.pushManager.getSubscription())
            || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(k.key) });
          await API.pushSubscribe(sub.toJSON());
        } catch { notifyOff(); }
      };
    });
  }

  // P7: Sent, with what happens next.
  // A pay claim to the company (claims.py), not a case shared with a caseworker or an old raise to the director.
  const isClaim = (s) => s.raised === "supervisor" || (!!s.raise_id && s.raised !== "caseworker" && s.raised !== "director");
  const CLOSED = ["approved", "unsuccessful", "withdrawn"];
  const whenTxt = (iso) => `${fmtDate(d(iso), { weekday: "short", day: "numeric", month: "short" }).replace(",", "")}, ${time(iso)}`;
  function sentScreen(s) {
    window.scrollTo(0, 0);
    $("#topbar").hidden = true; setTab(null);
    if (isClaim(s)) return claimStatus(s);
    const dir = s.raised === "director";
    const sent = d(s.sent_at), when = `${fmtDate(sent, { weekday: "short", day: "numeric", month: "short" }).replace(",", "")}, ${time(s.sent_at)}`;
    main.innerHTML = `
      <span class="res-ic ok big">${PI.send}</span>
      <div><h1>${dir ? t("ps_sent_director") : t("ps_sent_ngo", { ngo: esc(s.ngo || "TWC2") })}</h1>${dir ? biLine("ps_sent_director") : biLine("ps_sent_ngo", { ngo: esc(s.ngo || "TWC2") })}
        <p class="muted small">${esc(monthLabel(s.month))} · ${t("ps_tag_short", { amount: money(s.owed) })}</p></div>
      <div class="card ps-time">
        <div class="tl done"><span class="dot"></span><div><b>${t("ps_tl_sent")}</b><div class="tiny">${esc(when)}</div></div></div>
        <div class="tl now"><span class="dot"></span><div><b>${t("ps_tl_wait")}</b><div class="tiny">${s.reply_due ? t("ps_tl_wait_sub", { date: dayMon(d(s.reply_due + "T00:00")) }) : t("ps_tl_wait_7")}</div></div></div>
        <div class="tl"><span class="dot"></span><div><b>${t("ps_tl_decision")}</b><div class="tiny">${t("ps_tl_decision_sub")}</div></div></div>
      </div>
      ${dir ? `<div class="ps-note">${t("ps_next_ngo")}</div>` : ""}
      <p class="tiny lockline">${PI.lock} ${t("ps_stays")}</p>
      <div class="ob-foot sticky"><button class="btn primary" data-go="#payslip">${withL2(t("done"), "done")}</button></div>`;
  }

  // P7 for a pay claim: where it is now (Sent -> Site Supervisor -> Site Manager -> Answer). Drawn first from
  // what this phone kept, then again from the server (GET /api/claims/<id>).
  function claimStatus(s) {
    const still = here();
    paintClaim(s);
    if (!s.raise_id || API.MOCK) return;
    API.claim(s.raise_id).then((c) => {
      if (!still()) return;
      if (c.month) saveCheck(c.month, { stage: c.stage, raise_id: c.id, supervisor_due: c.supervisor_due, manager_due: c.manager_due });
      paintClaim({ ...s, ...c, raise_id: c.id, owed: c.owed ?? s.owed });
    }).catch(() => {});
  }
  function paintClaim(c) {
    const stage = c.stage || "supervisor", closed = CLOSED.includes(stage), id = c.raise_id ?? c.id;
    // No Site Supervisor: the claim started with the Site Manager, so that step is left out.
    const hadSup = !!(c.supervisor || c.supervisor_due);
    const mgrUntil = c.manager_due || (c.supervisor_due ? new Date(d(c.supervisor_due).getTime() + 120 * 3.6e6) : null);
    const cls = (done, now) => (done ? "done" : now ? "now" : "");
    const step = (k, sub, klass) => `<div class="tl ${klass}"><span class="dot"></span><div><b>${k}</b>${sub ? `<div class="tiny">${sub}</div>` : ""}</div></div>`;
    const amount = money(c.owed ?? 0), month = esc(monthLabel(c.month));
    const answer = stage === "approved" ? t("cl_approved", { name: esc(c.decided_by || t("role_boss")), date: esc(c.pay_by ? dayLong(c.pay_by) : "—") })
      : stage === "unsuccessful" ? t("nx_not_approved", { month, amount }) : stage === "withdrawn" ? t("tm_claim_st_withdrawn") : t("ps_tl_decision_sub");
    const head = stage === "approved" ? `<span class="res-ic ok big">✓</span><div><h1>${answer}</h1>`
      : stage === "unsuccessful" ? `<span class="res-ic bad big">${PI.alert}</span><div><h1>${answer}</h1>`
      : `<span class="res-ic ok big">${PI.send}</span><div><h1>${stage === "withdrawn" ? t("tm_claim_st_withdrawn") : t("cl_sent_title")}</h1>`;
    main.innerHTML = `
      ${head}
        <p class="muted small">${month} · ${t("ps_tag_short", { amount })}</p></div>
      <div class="card ps-time">
        ${step(t("ps_tl_sent"), c.sent_at ? esc(whenTxt(c.sent_at)) : "", "done")}
        ${hadSup ? step(t("cl_tl_supervisor", { when: c.supervisor_due ? esc(whenTxt(c.supervisor_due)) : "—" }), esc(c.supervisor?.name || worker?.group?.supervisor || ""), cls(stage !== "supervisor", stage === "supervisor")) : ""}
        ${step(t("cl_tl_manager", { when: mgrUntil ? esc(whenTxt(mgrUntil)) : "—" }), "", cls(closed, stage === "manager"))}
        ${step(t("cl_tl_answer"), closed ? answer : "", cls(closed, false))}
      </div>
      ${stage === "unsuccessful" && c.reason === "rejected" && c.decision_note ? `<div class="ps-note">${t("nx_reason", { note: esc(c.decision_note) })}</div>` : ""}
      ${stage === "unsuccessful" && c.reason === "timeout" ? `<div class="ps-note">${t("nx_no_answer")}</div>` : ""}
      <p class="tiny lockline">${PI.lock} ${t("cl_what_they_see")}</p>
      <div class="ob-foot sticky stack">
        ${stage === "approved" ? `<button class="btn primary" id="clGot">${t("cl_log_received")}</button><button class="btn white" data-go="#payslip">${t("done")}</button>`
          : stage === "unsuccessful" && id != null ? `<button class="btn primary" data-go="#next/${esc(id)}">${t("nx_title")} →</button><button class="btn white" data-go="#payslip">${t("done")}</button>`
          : `<button class="btn primary" data-go="#payslip">${withL2(t("done"), "done")}</button>`}
        ${!closed && id != null && !API.MOCK ? `<button class="btn link danger" id="clBack">${t("cl_withdraw")}</button>` : ""}
      </div>`;
    $("#clGot")?.addEventListener("click", () => receivedSheet(c.month));
    $("#clBack")?.addEventListener("click", () => withdrawSheet(c, id));
  }

  // Take back a pay claim that is still with the Site Supervisor or the Site Manager (POST /api/claims/<id>/withdraw).
  function withdrawSheet(c, id) {
    const still = here();
    sheet(`<h2>${t("cl_withdraw_q")}</h2>
      <p class="small muted">${t("cl_withdraw_body")}</p>
      <button class="btn primary danger" id="wdYes">${t("cl_withdraw_yes")}</button>
      <button class="btn white" id="wdNo">${t("cancel")}</button>`, (el, close) => {
      $("#wdNo", el).onclick = close;
      $("#wdYes", el).onclick = async () => {
        $("#wdYes", el).disabled = true; $("#wdYes", el).innerHTML = `<div class="spinner"></div>`;
        try {
          const r = await API.claimWithdraw(id);
          close();
          if (c.month) saveCheck(c.month, { stage: "withdrawn", raise_id: id });
          toast(t("cl_withdraw_done"));
          if (still()) paintClaim({ ...c, ...r, raise_id: id, owed: r.owed ?? c.owed });
        } catch (e) {
          close();
          toast(errText(e));
          if (still()) route();
        }
      };
    });
  }

  // "I got the money" for a month: the same form as the salary log (salary.py).
  function receivedSheet(month, after) {
    sheet(`
      <h2>${t("sal_got")}</h2>
      <label class="small">${t("sal_amount")}<input id="salAmt" type="number" inputmode="decimal" min="1" step="0.01" class="time-in" style="display:block;width:100%;margin:6px 0 12px"></label>
      <label class="small">${t("sal_date")}<input id="salDate" type="date" class="time-in" style="display:block;width:100%;margin:6px 0 12px" value="${API.today()}" max="${API.today()}"></label>
      <label class="small">${t("sal_photo")}<input id="salPic" type="file" accept="image/*,application/pdf" style="display:block;margin:6px 0 12px"></label>
      <button class="btn primary" id="salOk">${t("sal_save")}</button>
      <button class="btn link" id="salX">${t("cancel")}</button>`, (el, close) => {
      $("#salX", el).onclick = close;
      $("#salOk", el).onclick = async () => {
        const amt = Number($("#salAmt", el).value);
        if (!(amt > 0)) return toast(t("sal_amount"));
        const date = $("#salDate", el).value, photo = $("#salPic", el).files[0];
        close();
        try { await API.salaryLog(WORKER_ID, month, "received", amt, date, photo); toast(t("sal_saved")); }
        catch (e) { toast(e.code === "not_due_yet" ? t("sal_not_due", { date: dayMon(salaryDue(month)) }) : e.code === "already_received" ? t("sal_saved") : errText(e)); }
        after?.();
      };
    });
  }

  // #claim/<id> (a push notification or the green banner): the claim's answer, or where it is now.
  screens.claim = async () => {
    $("#topbar").hidden = true; setTab(null);
    const id = hashId(), still = here();
    main.innerHTML = `<div class="card"><div class="spinner dark"></div></div>`;
    markRead(id);
    const local = Object.entries(payChecks()).map(([m, c]) => ({ month: m, ...c })).find((c) => String(c.raise_id) === String(id));
    let c = null;
    try { c = await API.claim(id); } catch (e) { if (!local) { if (still()) claimFail(e); return; } }
    if (!still()) return;
    if (c?.month) saveCheck(c.month, { stage: c.stage, raise_id: c.id });
    paintClaim(c ? { ...(local || {}), ...c, raise_id: c.id } : local);
  };
  function claimFail(e) {
    main.innerHTML = `<div class="status-banner bad"><div class="icon">⚠</div><div><h2>${t("error_generic")}</h2>${API.SOURCE !== "mock" && e?.message ? `<p class="small">${esc(e.message)}</p>` : ""}</div></div>
      <button class="btn primary" id="clRetry">${t("try_again")}</button>
      <button class="btn link" data-go="#home">${t("back")}</button>`;
    $("#clRetry").onclick = route;
  }

  // #next/<id>: the company did not approve the pay claim (or did not answer in time). File at TADM, bring the
  // evidence pack, and free help from MWC or TWC2.
  const TADM_FORM = "https://www.tal.sg/tadm/eServices/Employees-file-employment-claim";
  const safeUrl = (u, def) => (typeof u === "string" && /^https:\/\//.test(u) ? u : def);
  screens.next = async () => {
    $("#topbar").hidden = false; setTab(null);
    setTop({ title: t("nx_title"), back: "#home" });
    const id = hashId(), still = here();
    main.innerHTML = `<div class="card"><div class="spinner dark"></div></div>`;
    await markRead(id);
    if (!still()) return;
    const [c, dl, hc] = await Promise.all([
      API.claim(id).catch(() => null), API.claimDeadline(WORKER_ID).catch(() => null), API.helpContacts().catch(() => null)]);
    if (!still()) return;
    if (hc?.contacts?.length) store.set("contacts", hc);
    const n = NOTES.find((x) => String(x.raise_id) === String(id));
    const local = Object.entries(payChecks()).map(([m, x]) => ({ month: m, ...x })).find((x) => String(x.raise_id) === String(id));
    const info = c || n || local;
    if (!info) return claimFail(null);
    const month = esc(monthLabel(info.month)), amount = money(info.owed ?? 0);
    const tadm = safeUrl((hc || store.get("contacts", null))?.tadm_claim_form, TADM_FORM);
    const left = !dl?.deadline ? "" : dl.passed ? t("dl_passed", { month: esc(monthLabel(dl.month)) })
      : dl.unit === "days" ? t("dl_left_days", { n: dl.days_left }) : t("dl_left", { n: dl.months_left });
    const wa = `https://wa.me/6562477001?text=${encodeURIComponent(t("nx_wa_text", { month: monthLabel(info.month), amount }))}`;
    main.innerHTML = `
      <div class="status-banner bad"><div class="icon">⚠</div><div><h2>${t("nx_not_approved", { month, amount })}</h2>
        ${info.reason === "rejected" && info.decision_note ? `<p class="small">${t("nx_reason", { note: esc(info.decision_note) })}</p>` : ""}
        ${info.reason === "timeout" ? `<p class="small">${t("nx_no_answer")}</p>` : ""}</div></div>
      <div class="card stack nx-card"><span class="nx-n">1</span><h3>${t("nx_file_tadm")}</h3>
        <p class="small">${t("nx_file_tadm_body")}</p>
        ${left ? `<p class="small"><b>⏳ ${left}</b></p>` : ""}
        <a class="btn primary" href="${esc(tadm)}" target="_blank" rel="noopener">${t("nx_open_tadm")} ↗</a></div>
      <div class="card stack nx-card"><span class="nx-n">2</span><h3>${t("nx_bring_pack")}</h3>
        ${packButton()}</div>
      <div class="card stack nx-card"><span class="nx-n">3</span><h3>${t("nx_free_help")}</h3>
        <a class="btn white" href="tel:+6565362692">📞 ${t("hl_call", { name: "MWC" })}</a>
        <a class="btn white" href="${esc(wa)}" target="_blank" rel="noopener">💬 ${t("hl_whatsapp", { name: "TWC2" })}</a>
        <a class="btn link" href="#hotlines">${t("nx_see_hotlines")} →</a></div>`;
    bindPack();
  };

  // ---------- Hotlines tab: free help numbers (contacts.py), kept on the phone for when there is no internet ----------
  const HOTLINES_OFFLINE = { checked: "2026-12-09", contacts: [
    { id: "mwc", name: "Migrant Workers' Centre (MWC)", short: "MWC", tel: "+6565362692", show: "6536 2692", hours: "hl_mwc_hours", kind: "help" },
    { id: "twc2", name: "TWC2 (Transient Workers Count Too)", short: "TWC2", wa: "6562477001", show: "+65 6247 7001 (WhatsApp)", hours: "hl_twc2_hours", kind: "help" },
    { id: "police", name: "Police", short: "999", tel: "999", show: "999", hours: "hl_emergency", kind: "emergency" },
    { id: "scdf", name: "Ambulance / Fire (SCDF)", short: "995", tel: "995", show: "995", hours: "hl_emergency", kind: "emergency" }] };
  function hotlineCard(c) {
    const name = esc(c.short || c.name);
    const btn = c.tel ? `<a class="btn primary" href="tel:${esc(String(c.tel).replace(/[^\d+]/g, ""))}">📞 ${t("hl_call", { name })}</a>`
      : c.wa ? `<a class="btn primary" href="https://wa.me/${esc(String(c.wa).replace(/\D/g, ""))}" target="_blank" rel="noopener">💬 ${t("hl_whatsapp", { name })}</a>`
      : c.web && safeUrl(c.web) ? `<a class="btn white" href="${esc(c.web)}" target="_blank" rel="noopener">${t("hl_open_site")} ↗</a>` : "";
    const line = [c.hours && t(c.hours) !== c.hours ? t(c.hours) : "", c.show || ""].filter(Boolean).map(esc).join(" · ");
    return `<div class="card stack hl-card"><div><b>${esc(c.name)}</b>${line ? `<div class="tiny">${line}</div>` : ""}</div>${btn}</div>`;
  }
  function paintHotlines(H) {
    const list = H.contacts || [];
    const help = list.filter((c) => c.kind !== "emergency"), sos = list.filter((c) => c.kind === "emergency");
    main.innerHTML = `
      <div><h1>${t("hl_title")}</h1></div>
      ${help.map(hotlineCard).join("")}
      ${sos.length ? `<h3>${t("hl_emergency")}</h3>${sos.map(hotlineCard).join("")}` : ""}
      <a class="btn ghost" href="/rights?lang=${encodeURIComponent(LANG)}">⚖️ ${t("menu_rights")}</a>
      ${H.checked ? `<p class="tiny muted">${t("hl_src", { date: esc(dayLong(H.checked)) })}</p>` : ""}`;
  }
  screens.hotlines = async () => {
    $("#topbar").hidden = true; setTab("hotlines");
    const still = here();
    const kept = store.get("contacts", null);
    paintHotlines(kept?.contacts?.length ? kept : HOTLINES_OFFLINE);
    try {
      const fresh = await API.helpContacts();
      if (!fresh?.contacts?.length) return;
      store.set("contacts", fresh);
      if (still()) paintHotlines(fresh);
    } catch { /* offline: the saved list stays */ }
  };

  // Time left to file a salary claim at TADM (deadline.py): the oldest month still owed counts. Amber when
  // close (CLAIM_WARN_DAYS), red when passed.
  const dayLong = (iso) => fmtDate(d(iso + "T12:00"), { day: "numeric", month: "long", year: "numeric" });
  function deadlineCard(dl) {
    if (!dl || !dl.deadline) return `<div class="card small"><b>${t("dl_title")}</b><p class="tiny muted">${t("dl_none")}</p></div>`;
    const cls = dl.passed ? "bad" : dl.warn ? "warn" : "ok";
    const big = dl.passed ? t("dl_passed", { month: esc(monthLabel(dl.month)) })
      : dl.unit === "days" ? t("dl_left_days", { n: dl.days_left }) : t("dl_left", { n: dl.months_left });
    return `
      <div class="status-banner ${cls}" id="dlCard"><div class="icon">⏳</div><div style="flex:1">
        <div class="tiny"><b>${t("dl_title")}</b></div>
        <h2 style="margin:4px 0">${big}</h2>
        ${dl.passed ? "" : `<p class="small">${t("dl_for_month", { month: esc(monthLabel(dl.month)), date: esc(dayLong(dl.deadline)) })}</p>`}
        ${!dl.passed && dl.passed_month ? `<p class="small">${t("dl_passed", { month: esc(monthLabel(dl.passed_month)) })}</p>` : ""}
        ${dl.rule === "left_6m" && dl.left_on ? `<p class="small">${t("dl_left_rule", { date: esc(dayLong(dl.deadline)) })}</p>` : ""}
        <button class="link-btn" id="dlLeft">${t("dl_left_q")}</button>
        <p class="tiny muted">${t("dl_src", { date: esc(dayLong(dl.source_checked || "2026-12-09")) })}</p>
      </div></div>`;
  }
  function leftJobSheet(dl) {
    sheet(`<h2>${t("dl_left_q")}</h2>
      <label class="small">${t("dl_left_yes")}<input id="dlDate" type="date" class="time-in" style="display:block;width:100%;margin:6px 0 12px" max="${API.today()}" value="${esc(dl?.left_on || "")}"></label>
      <button class="btn primary" id="dlYes">${t("dl_left_yes")}</button>
      <button class="btn white" id="dlNo">${t("dl_left_no")}</button>`, (el, close) => {
      const save = async (v) => {
        try { await API.leftJob(WORKER_ID, v); close(); route(); }
        catch (e) { toast(errText(e)); }
      };
      $("#dlYes", el).onclick = () => { const v = $("#dlDate", el).value; if (!v) { $("#dlDate", el).classList.add("bad"); return; } save(v); };
      $("#dlNo", el).onclick = () => save(null);
    });
  }

  screens.share = async () => {
    setTop({ title: t("share_case") }); setTab("share");
    const existing = store.get("case", null);
    const still = here();
    if (existing) {
      try {
        const fresh = await API.caseStatus(existing);
        if (fresh.status !== "withdrawn") { store.set("case", fresh); return still() && caseSent(fresh); }
        localStorage.removeItem("saksi.case");   // the worker stopped sharing it: they may share again
      }
      catch (e) { if (e.status !== 404) return still() && caseSent(existing); localStorage.removeItem("saksi.case"); }
    }
    main.innerHTML = `<div class="card"><div class="spinner dark"></div></div>`;
    let sum;
    try { sum = await API.caseSummary(WORKER_ID); }
    catch (e) {
      if (!still()) return;
      main.innerHTML = `<div class="status-banner bad"><div class="icon">⚠</div><div><h2>${t("error_generic")}</h2><p class="small">${esc(errText(e))}</p></div></div>
        <button class="btn primary" data-go="#home">${t("back")}</button>`;
      return;
    }
    if (!still()) return;
    let ngo = null;
    main.innerHTML = `
      ${deadlineCard(sum.deadline)}
      <div class="card stack">
        <div class="tiny">${t("your_case", { months: esc(caseMonths(sum)) })}</div>
        <div class="big-num" style="color:var(--red)">${money(sum.total_owed)}</div>
        <div class="small muted">${t("case_breakdown", { h: sum.ot_unpaid_hours, ot: money(sum.ot_unpaid_amount), d: sum.rest_days_unpaid, rd: money(sum.rest_days_amount) })}${sum.ph_days_unpaid ? `<br>${t("case_breakdown_ph", { d: sum.ph_days_unpaid, amt: money(sum.ph_amount) })}` : ""}</div>
      </div>
      ${packButton()}
      <h3>${t("choose_ngo")}</h3>
      <label class="choice" data-ngo="TWC2"><input type="radio" name="ngo" value="TWC2"><div class="logo">TWC2</div><div><b>Transient Workers Count Too</b><div class="small muted">${t("twc2_sub")}</div></div></label>
      <label class="choice" data-ngo="MWC"><input type="radio" name="ngo" value="MWC"><div class="logo">MWC</div><div><b>Migrant Workers' Centre</b><div class="small muted">${t("mwc_sub")}</div></div></label>
      <div class="card">
        <h3>${t("what_shared")}</h3>
        ${[["shifts", t("sh_shifts", { n: sum.shifts_logged })], ["voice_notes", t("sh_voice", { n: sum.voice_notes })], ["payslips", t("sh_payslips", { n: sum.payslips })], ["pay_check", t("sh_check")]]
          .map(([k, l]) => `<label class="check-row"><input type="checkbox" value="${k}" checked> ${l}</label>`).join("")}
        <p class="tiny" style="margin-top:6px">🔒 ${t("employer_never")}</p>
      </div>
      <button class="btn primary" id="send" disabled>${t("choose_first")}</button>`;
    $("#dlLeft")?.addEventListener("click", () => leftJobSheet(sum.deadline));
    bindPack();
    document.querySelectorAll(".choice").forEach((c) => c.addEventListener("click", () => {
      ngo = c.dataset.ngo;
      document.querySelectorAll(".choice").forEach((x) => x.classList.toggle("on", x === c));
      $("#send").disabled = false; $("#send").textContent = t("send_to", { ngo });
    }));
    $("#send").onclick = () => {
      const shared = [...document.querySelectorAll(".check-row input:checked")].map((i) => i.value);
      if (!shared.length) return toast(t("pick_one"));
      sheet(`
        <h2>${t("confirm_send", { ngo })}</h2>
        <p class="muted">${t("confirm_send_body", { ngo })}</p>
        <button class="btn primary" id="yes">${t("yes_send")}</button>
        <button class="btn ghost" id="no">${t("cancel")}</button>`, (el, close) => {
        $("#no", el).onclick = close;
        $("#yes", el).onclick = async () => {
          $("#yes", el).innerHTML = `<div class="spinner"></div>`;
          try { const c = await API.shareCase(WORKER_ID, ngo, shared); store.set("case", c); close(); caseSent(c); }
          catch (e) { close(); toast(errText(e)); }
        };
      });
    };
  };
  function caseSent(c) {
    main.innerHTML = `
      <div class="status-banner ok"><div class="icon">📨</div><div><h2>${t("sent_title", { ngo: esc(c.ngo) })}</h2><p>${t("sent_body", { ngo: esc(c.ngo) })}</p></div></div>
      <div class="card stack">
        <div class="row between"><span class="muted">${t("case_id")}</span><b>${esc(c.case_id)}</b></div>
        <div class="row between"><span class="muted">${t("status")}</span><span class="badge pending">${t("case_" + c.status)}</span></div>
        <div class="row between"><span class="muted">${t("sent_on")}</span><span>${esc(dayLabel(c.created))}, ${time(c.created)}</span></div>
        ${c.verify_code ? `<div class="row between"><span class="muted">${t("case_verify")}</span><b>${esc(c.verify_code)}</b></div>` : ""}
      </div>
      ${c.access ? `<div class="card stack"><h3>${t("case_seen_title")}</h3>
        ${c.access.length ? c.access.slice(0, 8).map((a) => `<div class="small">${esc(a.staff ? a.who : t("acc_public"))} ${t({ opened: "acc_opened", verified: "acc_verified" }[a.action] || "acc_downloaded")}<div class="tiny muted">${esc(dayLabel(a.at))}, ${time(a.at)}</div></div>`).join("")
          : `<div class="small muted">${t("case_seen_none")}</div>`}</div>` : ""}
      <p class="tiny">${t("sent_note")}</p>
      <button class="btn primary" data-go="#home">${t("done")}</button>
      ${c.id != null ? `<button class="btn link" id="stopShare">${t("stop_sharing")}</button>` : ""}`;
    // The worker can take the case back: the NGO can no longer open it (a copy already saved stays theirs).
    const stop = $("#stopShare");
    if (stop) stop.onclick = () => sheet(`
      <h2>${t("stop_sharing_q", { ngo: esc(c.ngo) })}</h2>
      <p class="small">${t("stop_sharing_body", { ngo: esc(c.ngo) })}</p>
      <button class="btn primary" id="ssYes">${t("stop_sharing")}</button>
      <button class="btn link" id="ssNo">${t("cancel")}</button>`, (el, close) => {
      $("#ssNo", el).onclick = close;
      $("#ssYes", el).onclick = async () => {
        try { await API.withdrawCase(c); localStorage.removeItem("saksi.case"); close(); toast(t("stop_sharing_done", { ngo: c.ngo })); location.hash = "#home"; }
        catch (e) { close(); toast(errText(e)); }
      };
    });
  }

  // ---------- settings: data source, API address, demo outcomes ----------
  function demoPanel() {
    const dm = API.demo();
    const opt = (k, v, label) => `<option value="${v}" ${(dm[k] || "") === v ? "selected" : ""}>${label}</option>`;
    const src = (v, label, sub) => `<label class="check-row"><input type="radio" name="src" value="${v}" ${API.SOURCE === v ? "checked" : ""}><span><b>${label}</b><br><span class="tiny">${sub}</span></span></label>`;
    const fb = [...API.fallbacks];
    sheet(`
      <h2>Settings</h2>
      <div>${src("mock", "Mock data", "Only the files in static/mock/")}${src("mixed", "Live + mock", "Yisan's API; routes not built yet use mock")}${src("live", "Live", "Only Yisan's API")}</div>
      <label class="small"><b>API address</b> <span class="tiny">(blank = this server)</span>
        <input id="dBase" value="${esc(API.BASE)}" placeholder="https://..." style="display:block;width:100%;margin-top:6px;padding:10px;border-radius:10px;border:1.5px solid var(--line)"></label>
      ${API.SOURCE === "mixed" ? `<p class="small">${fb.length ? `<b>Still on mock:</b> ${fb.map(esc).join(", ")}` : "All routes used so far came from the live API."}</p>` : ""}
      ${API.SOURCE === "mock" ? `
      <label class="small"><b>Check-in location</b>
        <select id="dCheckin">${opt("checkin", "", "Pretend I'm inside the site")}${opt("checkin", "real", "Use my real location")}${opt("checkin", "away", "Pretend I'm 1.2 km away")}${opt("checkin", "locoff", "Location turned off")}${opt("checkin", "offline", "No internet (saved for later)")}${opt("checkin", "unclear", "Photo unclear")}</select></label>
      <label class="small"><b>Payslip result</b>
        <select id="dPay">${opt("payslip", "", "Money owed")}${opt("payslip", "correct", "Paid correctly")}${opt("payslip", "unreadable", "Photo unreadable")}</select></label>
      <label class="small"><b>Shifts</b>
        <select id="dSample"><option value="weeks" ${API.sampleEmpty() ? "" : "selected"}>After a few weeks (sample: 10 days, 102h)</option><option value="empty" ${API.sampleEmpty() ? "selected" : ""}>New user (no shifts yet)</option></select></label>
      <label class="small"><b>Demo date</b> <span class="tiny">(blank = 12 Dec with sample shifts, else today)</span>
        <input id="dDate" type="date" value="${esc(dm.date || "")}" style="display:block;width:100%;margin-top:6px;padding:10px;border-radius:10px;border:1.5px solid var(--line)"></label>` : ""}
      <button class="btn primary" id="dSave">Save</button>
      ${API.SOURCE === "mock" ? `<button class="btn ghost" id="dForgot">Pretend I forgot to check out yesterday</button>` : ""}
      <button class="btn ghost" id="dReset">Reset phone data (shifts, payslip checks, case, queue)</button>
      <button class="btn ghost" id="dSignup">Start sign-up again</button>`, (el, close) => {
      $("#dSignup", el).onclick = () => {
        ["profile", "token"].forEach((k) => localStorage.removeItem("saksi." + k));
        sessionStorage.removeItem("saksi.unlocked"); close(); route();
      };
      $("#dSave", el).onclick = () => {
        if ($("#dCheckin", el)) {
          store.set("demo", { checkin: $("#dCheckin", el).value, payslip: $("#dPay", el).value, date: $("#dDate", el).value || undefined });
          localStorage.setItem("saksi.sample", $("#dSample", el).value);
        }
        const newSrc = $("input[name=src]:checked", el).value, newBase = $("#dBase", el).value.trim().replace(/\/$/, "");
        if (newSrc !== API.SOURCE || newBase !== API.BASE) {
          localStorage.setItem("saksi.source", newSrc);
          localStorage.setItem("saksi.apiBase", newBase);
          location.reload(); return;
        }
        close(); toast("Saved"); route();
      };
      $("#dForgot", el)?.addEventListener("click", () => {
        state.openShift = { id: 9001, worker_id: WORKER_ID, site: worker.site.name, start: yest() + "T07:58", end: null, status: "open", on_site: true, selfie_ok: true };
        close(); location.hash = "#home"; route();
      });
      $("#dReset", el).onclick = () => {
        TeamMock.reset();
        ["openShift", "localShifts", "queue", "case", "payChecks"].forEach((k) => localStorage.removeItem("saksi." + k));
        close(); toast("Phone data cleared"); route();
      };
    });
  }

  async function loadWorker() {
    const me = store.get("profile", null);
    if (!me) { worker = { id: null, name: "", site: {} }; return; } // not signed up yet: nothing to load (and no token)
    if (["manager", "boss"].includes(me.role)) { worker = { id: null, name: me.name, site: {} }; return; } // team screens only
    try { worker = await API.worker(WORKER_ID); }
    catch (e) { // keep the app usable if the worker route is down
      worker = await fetch("/static/mock/worker.json").then((r) => r.json());
      toast(errText(e), 5000);
    }
    const p = store.get("profile", null);
    if (p?.name) worker = { ...worker, name: p.name };
  }

  // Shared helpers for onboarding.js
  window.Saksi = {
    t, l2, esc, money, store, toast, sheet, setTab, setLang, route, main, $, errText, loc, fmtDate,
    get lang() { return LANG; },
    async signedUp(profile) {
      if (API.MOCK) localStorage.setItem("saksi.sample", "empty"); // a new user has no shifts yet (Settings can switch to the sample)
      WORKER_ID = profile.worker_id; await loadWorker(); await syncOpenShift(); location.hash = "#home"; route();
    },
  };

  // ---------- app bar ----------
  // Menu, data source pill (developers only, ?dev=1) and EN / own-language switch, kept at the top of every screen after sign-up.
  function renderAppbar() {
    const bar = $("#appbar"), toggle = LANG !== "en" && LANG_NATIVE[LANG];
    bar.hidden = false;
    bar.innerHTML = `
      <button class="icon-btn" id="menu" aria-label="${t("menu")}">☰</button>
      ${devMode() ? `<button class="pill-mock ${API.SOURCE}" id="demoBtn">${API.SOURCE === "mock" ? t("mock_data") : API.SOURCE === "live" ? "Live" : "Live + mock"}</button>` : ""}
      <span class="spacer"></span>
      ${toggle ? `<button class="lang-toggle" id="langT" aria-label="${t("lang_toggle")}"><span class="${showL2() ? "" : "on"}">EN</span> / <span class="${showL2() ? "on" : ""}">${LANG_NATIVE[LANG]}</span></button>` : ""}`;
    document.querySelectorAll("[data-t]").forEach((el) => (el.textContent = t(el.dataset.t))); // tab bar, offline bar
    $("#menu", bar).onclick = menuSheet;
    $("#demoBtn", bar)?.addEventListener("click", demoPanel);
    $("#langT", bar)?.addEventListener("click", () => { store.set("showL2", !showL2()); route(); });
  }

  // ---------- router ----------
  function route() {
    view++; // any screen still loading must not draw over what comes next
    // Sign-up first, then the PIN lock, then the screens.
    $("#appbar").hidden = true;
    if (!store.get("profile", null)) { Onboarding.start(); return; }
    if (store.get("profile").pin_hash && !sessionStorage.getItem("saksi.unlocked")) { Onboarding.lock(); return; }
    $("#topbar").hidden = false;
    renderAppbar();
    // "#lesson?3", "#next/12", "#claim/12": the screen name is cut at the first "?" or "/" (hashId() reads the rest).
    const name = (location.hash || "#home").slice(1).split(/[?/]/)[0];
    if (Team.route(name)) { window.scrollTo(0, 0); return; } // manager / project director screens
    (screens[name] || screens.home)();
    window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", route);
  // An installed app is rarely closed, only put away: after 5 minutes away it asks for the PIN (or fingerprint /
  // face) again, as a banking app does. A quick trip to the camera for a selfie or a payslip is under that.
  const AUTO_LOCK_MS = 5 * 60 * 1000;
  let hiddenAt = 0;
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { hiddenAt = Date.now(); return; }
    const p = store.get("profile", {}) || {};
    if (hiddenAt && Date.now() - hiddenAt > AUTO_LOCK_MS && p.pin_hash && sessionStorage.getItem("saksi.unlocked")) {
      sessionStorage.removeItem("saksi.unlocked");
      route();
    }
    hiddenAt = 0;
  });

  // After `python seed.py` the server is back at the demo start: forget what this phone remembers about
  // shifts and cases, and the sign-up too if this worker no longer exists on the server.
  async function syncReset() {
    if (API.SOURCE === "mock") return;
    try {
      const h = await API.health();
      if (!h.seed_id || store.get("seedId", null) === h.seed_id) return;
      ["openShift", "localShifts", "queue", "case"].forEach((k) => localStorage.removeItem("saksi." + k));
      store.set("seedId", h.seed_id);
      const me = store.get("profile", null);
      if (me) {
        try { await (["manager", "boss"].includes(me.role) ? API.teamSummary(me.role) : API.worker(WORKER_ID)); }
        catch (e) {
          if (e.status === 404 || e.status === 401) {
            ["profile", "token", "teamView"].forEach((k) => localStorage.removeItem("saksi." + k));
            sessionStorage.removeItem("saksi.unlocked");
            WORKER_ID = 3;
          }
        }
      }
    } catch { /* offline: keep phone data */ }
  }
  // The server's open shift wins over the one this phone remembers (unless it is still waiting to be sent).
  async function syncOpenShift() {
    if (API.SOURCE === "mock" || !worker || worker.open_shift_id === undefined) return;
    const open = state.openShift;
    if (open?.queued) return;
    if (worker.open_shift_id == null) { if (open) state.openShift = null; }
    else if (!open || open.id !== worker.open_shift_id) {
      try { state.openShift = await API.shift(worker.open_shift_id); } catch { /* keep local */ }
    }
  }

  async function boot() {
    STR = await fetch("/static/i18n/en.json").then((r) => r.json()).catch(() => ({}));
    await setLang(store.get("lang", "en"));
    document.querySelectorAll("[data-t]").forEach((el) => (el.textContent = t(el.dataset.t)));
    await syncReset();
    await loadWorker();
    await syncOpenShift();
    renderOffline();
    route();
    flushQueue();
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
      // A tapped push notification on a phone whose browser cannot move the open window itself (sw.js).
      navigator.serviceWorker.addEventListener("message", (e) => {
        const go = e.data?.go;
        if (typeof go === "string" && go.startsWith(location.origin + "/")) location.href = go;
      });
    }
    startNotes();
  }
  boot();
})();
