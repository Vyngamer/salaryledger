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
  function t(key, vars = {}) {
    let s = STR[key] ?? key;
    for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, v);
    return s;
  }
  // Second-language line for bilingual labels ("" when the language is English or the text is missing).
  function l2(key, vars = {}) {
    if (LANG === "en" || !L2[key] || !showL2()) return "";
    let s = L2[key];
    for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, v);
    return s;
  }
  // EN / বাংলা switch on Today: show the worker's language under English, or English only.
  function showL2() { try { return JSON.parse(localStorage.getItem("saksi.showL2") ?? "true"); } catch { return true; } }
  async function setLang(code) {
    LANG = code; store.set("lang", code);
    L2 = code === "en" ? {} : await fetch(`/static/i18n/${code}.json`).then((r) => (r.ok ? r.json() : {})).catch(() => ({}));
    document.documentElement.lang = code;
  }
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const money = (n) => "$" + Number(n).toLocaleString("en-SG", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const d = (iso) => new Date(iso);
  const time = (iso) => iso ? d(iso).toLocaleTimeString("en-SG", { hour: "numeric", minute: "2-digit" }) : "—";
  const dayLabel = (iso) => d(iso).toLocaleDateString("en-SG", { weekday: "long", day: "numeric", month: "short" });
  const monthLabel = (ym) => new Date(ym + "-01T00:00").toLocaleDateString("en-SG", { month: "long", year: "numeric" });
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
  function sheet(html, bind) {
    const bg = document.createElement("div");
    bg.className = "sheet-bg";
    bg.innerHTML = `<div class="sheet" role="dialog">${html}</div>`;
    bg.addEventListener("click", (e) => { if (e.target === bg) bg.remove(); });
    document.body.appendChild(bg);
    bind?.(bg.firstElementChild, () => bg.remove());
    return bg;
  }
  function setTop({ title, back, sub } = {}) {
    $("#topbar").innerHTML = `
      ${back ? `<button class="back" aria-label="${t("back")}" data-go="${back}">←</button>` : ""}
      ${title ? `<div><h2>${esc(title)}</h2>${sub ? `<div class="bi">${sub}</div>` : ""}</div>` : `<div class="brand">Saks<b>i</b></div>`}
      <div class="spacer"></div>
      <button class="pill-mock ${API.SOURCE}" id="demoBtn">${API.SOURCE === "mock" ? t("mock_data") : API.SOURCE === "live" ? "Live" : "Live + mock"}</button>`;
    $("#demoBtn")?.addEventListener("click", demoPanel);
  }
  function setTab(name) {
    document.querySelectorAll(".tabbar a").forEach((a) => a.classList.toggle("active", a.dataset.tab === name));
    $(".tabbar").hidden = !name;
  }
  document.addEventListener("click", (e) => {
    const go = e.target.closest("[data-go]");
    if (go) { e.preventDefault(); location.hash = go.dataset.go; }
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
  async function flushQueue() {
    const q = state.queue;
    if (!q.length || !navigator.onLine) return;
    const left = [];
    for (const item of q) {
      try {
        const s = await API.checkin({ ...item, selfie: await dataUrlToBlob(item.selfieDataUrl) });
        if (state.openShift?.queued && state.openShift.start === item.takenAt) state.openShift = s;
      } catch (e) { left.push(item); }
    }
    state.queue = left;
    if (left.length < q.length) { toast(t("queue_sent", { n: q.length - left.length })); route(); }
  }
  window.addEventListener("online", () => { renderOffline(); flushQueue(); });
  window.addEventListener("offline", renderOffline);
  function renderOffline() { $("#offline").hidden = navigator.onLine; }

  // ---------- screens ----------
  const screens = {};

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
    cam: `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/></svg>`,
  };

  // ---------- Today (dashboard) ----------
  // New user (no shifts yet): "Welcome", How Saksi works, month at 0h. After a few weeks: progress bars,
  // pay estimate and the last 3 shifts with "See all" (My shifts). Check in opens the check-in screen.
  const profile = () => store.get("profile", {}) || {};
  const basicPay = () => Number(profile().basic_monthly || worker.basic_monthly || 0);
  // Employment Act: hourly basic = 12 x monthly basic / (52 x 44); overtime = 1.5 x hourly.
  const otRate = () => (12 * basicPay()) / (52 * 44) * 1.5;
  // GUESS at a simple rule until the rules engine answers: overtime = hours past the normal day, and every hour on a rest day.
  const otOf = (s) => !s.end ? 0 : s.rest_day ? hours(s) : Math.max(0, hours(s) - (profile().hours_per_day || 8));
  function monthTotals(all) {
    const done = all.filter((s) => s.end);
    return { worked: done.reduce((a, s) => a + hours(s), 0), ot: done.reduce((a, s) => a + otOf(s), 0), days: new Set(done.map((s) => s.start.slice(0, 10))).size };
  }
  // Next payday on the worker's pay day (default 7th), after today.
  function nextPayday() {
    const day = profile().pay_day || 7, td = d(API.today() + "T00:00");
    let p = new Date(td.getFullYear(), td.getMonth(), day);
    if (p <= td) p = new Date(td.getFullYear(), td.getMonth() + 1, day);
    return { date: p, label: p.toLocaleDateString("en-SG", { day: "numeric", month: "short" }), inDays: Math.round((p - td) / 864e5) };
  }
  const dayShort = (iso) => d(iso).toLocaleDateString("en-SG", { weekday: "short", day: "numeric" });
  const roundDollars = (n) => "$" + Math.round(n).toLocaleString("en-SG");

  screens.home = async () => {
    $("#topbar").hidden = true; setTab("home");
    const open = state.openShift;
    main.innerHTML = `<div class="card"><div class="spinner dark"></div></div>`;
    const month = thisMonth();
    let list = [];
    try { list = await API.shifts(WORKER_ID, month); } catch { /* offline: show local only */ }
    const all = mergeLocal(list, month);
    const fresh = !all.length && !state.localShifts.length && !open; // brand-new user
    const q = state.queue.length;
    const showToggle = LANG !== "en" && LANG_NATIVE[LANG];
    const first = esc(worker.name.split(" ")[0]);
    const titleKey = fresh ? "welcome_name" : greetKey();
    const forgot = open && open.start.slice(0, 10) < API.today();
    // GUESS: Sunday is the rest day (days_per_week up to 6)
    const restToday = d(API.today() + "T12:00").getDay() === 0 && (profile().days_per_week || 6) <= 6;

    main.innerHTML = `
      <div class="dash-top">
        <button class="icon-btn" id="menu" aria-label="${t("menu")}">☰</button>
        <button class="pill-mock ${API.SOURCE}" id="demoBtn">${API.SOURCE === "mock" ? t("mock_data") : API.SOURCE === "live" ? "Live" : "Live + mock"}</button>
        <span class="spacer"></span>
        ${showToggle ? `<button class="lang-toggle" id="langT" aria-label="${t("lang_toggle")}"><span class="${showL2() ? "" : "on"}">EN</span> / <span class="${showL2() ? "on" : ""}">${LANG_NATIVE[LANG]}</span></button>` : ""}
      </div>
      <div>
        <p class="muted small">${esc(d(API.today() + "T12:00").toLocaleDateString("en-SG", { weekday: "short", day: "numeric", month: "short" }).replace(",", ""))}</p>
        <h1>${t(titleKey, { name: first })}</h1>
        ${biLine(titleKey, { name: first })}
      </div>
      ${q ? `<div class="status-banner warn"><div class="icon">⏳</div><div><h3>${t("queue_title", { n: q })}</h3><p class="small">${t("queue_body")}</p></div></div>` : ""}
      ${forgot ? forgotCard(open) : open ? onShiftCard(open) : checkinCard()}
      ${restToday && !open ? restDayCard() : ""}
      ${open ? "" : fresh ? howCard() : ""}
      ${open ? "" : monthCard(all, fresh)}
      ${open || fresh ? "" : recentCard(all)}`;

    $("#menu").onclick = menuSheet;
    $("#demoBtn").onclick = demoPanel;
    $("#langT")?.addEventListener("click", () => { store.set("showL2", !showL2()); screens.home(); });
    if (open && !forgot) bindOnShift(open);
  };

  function checkinCard() {
    return `
      <div class="ci-dark">
        <div class="row between"><span class="site">${ICON.pin} ${esc(worker.site?.name || "")}</span><span class="pill">${t("not_checked_in")}</span></div>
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
    const monthName = d(thisMonth() + "-01T00:00").toLocaleDateString("en-SG", { month: "long" });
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
      const endTxt = end.toLocaleDateString("en-SG", { day: "numeric", month: "short" });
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

  function menuSheet() {
    const p = store.get("profile", {}) || {};
    sheet(`
      <h2>${esc(p.name || worker.name)}</h2>
      <button class="btn ghost" data-go="#share" id="mHelp">${t("menu_help")}</button>
      ${p.pin_hash ? `<button class="btn ghost" id="mLock">🔒 ${t("menu_lock")}</button>` : ""}
      <button class="btn ghost" id="mSet">⚙ ${t("menu_settings")}</button>`, (el, close) => {
      $("#mHelp", el).addEventListener("click", close);
      $("#mLock", el)?.addEventListener("click", () => { close(); sessionStorage.removeItem("saksi.unlocked"); route(); });
      $("#mSet", el).onclick = () => { close(); demoPanel(); };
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
  const site = () => worker.site || {};
  const yest = () => { const x = d(API.today() + "T12:00"); x.setDate(x.getDate() - 1); return ymd(x); };
  const nowMin = () => d(API.now());
  const elapsedMin = (start) => Math.max(0, Math.round((nowMin() - d(start)) / 60000));
  const dateLine = (iso) => d(iso).toLocaleDateString("en-SG", { weekday: "short", day: "numeric", month: "short" }).replace(",", "");
  const tick = (txt) => `<span class="tickl">✓ ${txt}</span>`;

  // Is a point inside the site? Uses the boundary polygon (lat, lng corners) when the API gives one, else radius_m.
  function siteCheck(loc) {
    const s = site(), b = s.boundary;
    if (!loc) return { inside: false, distance_m: null };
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
    stopCam();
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
    const f = flow, s = site(), open = state.openShift;
    if (f.err === "denied" || f.err === "unsupported" || f.err === "insecure") return locOff();
    const st = !f.check && !f.err ? "checking" : f.err ? "err" : f.check.inside ? "in" : "out";
    const label = { checking: [t("loc_checking"), ""], in: [t(f.kind === "in" ? "loc_inside" : "loc_inside"), "ok"], out: [t("loc_not_in"), "bad"], err: [t("loc_no_fix"), "bad"] }[st];
    const km = f.check?.distance_m != null ? (f.check.distance_m / 1000).toFixed(1) : "?";
    const msg = st === "checking" ? `<div class="loc-msg">${ICON.pin} ${t("loc_finding")}</div>`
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
    main.innerHTML = `
      <div class="map-wrap">${mapSvg(st === "in" ? "in" : st === "out" ? "out" : "checking")}
        <button class="map-back" data-go="#home" aria-label="${t("back")}">‹</button>
        <span class="map-chip">${ICON.pin} ${t("site_boundary")} · Lot ${esc(s.lot || "—")}</span>
        <span class="map-attr">${t("map_drawn")}</span>
      </div>
      <div class="loc-sheet">
        <div class="row between"><b class="loc-title">${t("location")}</b><span class="loc-state ${label[1]}">${label[0]}</span></div>
        <div><b>${esc(s.address || s.name || "")}</b><div class="tiny">${s.lot ? `Land lot ${esc(s.lot)} · ` : ""}${esc(s.area || "")}</div></div>
        ${msg}
        <div class="times"><div><span class="tiny">${t("check_in")}</span><b class="${ciT.startsWith("--") ? "dim" : ""}">${ciT}</b></div><div><span class="tiny">${t("check_out")}</span><b class="${coT.startsWith("--") ? "dim" : ""}">${coT}</b></div></div>
        ${btn}
        ${st === "out" || st === "err" ? `<button class="btn link" id="again">${t("check_loc_again")}</button>` : ""}
      </div>`;
    $("#again")?.addEventListener("click", () => locScreen(f.kind));
    $("#left")?.addEventListener("click", () => { location.hash = "#finish"; });
    $("#go")?.addEventListener("click", () => { flow.at = API.now(); selfieScreen(); });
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

  // Selfie (designs 4 and 7): live front camera with an oval guide; falls back to the phone's camera app.
  async function selfieScreen() {
    flow.stage = "selfie";
    const k = flow.kind;
    $("#topbar").hidden = false;
    setTop({ title: t("take_selfie"), back: k === "in" ? "#checkin" : "#checkout" });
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
      <button class="shutter" id="snap" aria-label="${t("take_selfie")}"></button>`;
    const vid = $("#vid");
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error("no camera api");
      camStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user", width: { ideal: 960 } }, audio: false });
      if (flow?.stage !== "selfie") return stopCam();
      vid.srcObject = camStream;
    } catch { vid.hidden = true; $("#camHint").textContent = t("cam_fallback"); }
    $("#snap").onclick = async () => {
      if (!camStream) return $("#selfieFile").click();
      const c = document.createElement("canvas"); c.width = vid.videoWidth || 640; c.height = vid.videoHeight || 480;
      const g = c.getContext("2d"); g.translate(c.width, 0); g.scale(-1, 1); g.drawImage(vid, 0, 0, c.width, c.height);
      const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.9));
      stopCam(); gotSelfie(await prepPhoto(blob));
    };
    $("#selfieFile").addEventListener("change", async (e) => { const fl = e.target.files[0]; if (fl) gotSelfie(await prepPhoto(fl)); });
  }

  async function gotSelfie(photo) {
    if (photo.unclear) { toast(t("res_unclear_body"), 4000); return selfieScreen(); }
    $("#shot").src = photo.dataUrl; $("#shot").hidden = false; $("#vid").hidden = true;
    $("#snap").outerHTML = `<div class="spinner dark" style="align-self:center"></div>`;
    return flow.kind === "in" ? finishCheckin(photo) : finishCheckout(photo);
  }

  async function finishCheckin(photo) {
    const loc = flow.loc, takenAt = flow.at;
    const payload = { workerId: WORKER_ID, selfie: photo.blob, lat: loc?.lat ?? null, lng: loc?.lng ?? null, takenAt };
    try {
      const s = await API.checkin(payload);
      state.openShift = { ...s, site: s.site || site().name, on_site: s.on_site ?? flow.check?.inside ?? null, selfie_ok: true };
    } catch (e) {
      if (e.code === "photo_unclear") { toast(t("res_unclear_body"), 4000); return selfieScreen(); }
      if (!["offline", "unreachable", "timeout"].includes(e.code)) { toast(errText(e)); return selfieScreen(); }
      // No internet: keep it on the phone; the time is sealed now, not when it sends.
      state.queue = [...state.queue, { workerId: WORKER_ID, lat: payload.lat, lng: payload.lng, takenAt, selfieDataUrl: photo.dataUrl }];
      state.openShift = { id: "local-" + Date.now(), worker_id: WORKER_ID, site: site().name, start: takenAt, end: null, status: "open", queued: true, on_site: flow.check?.inside ?? null, selfie_ok: true };
      toast(t("res_offline_title"), 3500);
    }
    resetCi(); flow = null; location.hash = "#home";
  }

  async function finishCheckout(photo) {
    const open = state.openShift, loc = flow.loc;
    try {
      const s = await API.checkout(open, flow.at, false, { selfie: photo.blob, lat: loc?.lat, lng: loc?.lng });
      const done = { ...open, ...s, start: open.start, site: open.site, break_min: s.break_min ?? 60, on_site_out: true };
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
        <div class="ticks">${kind === "done" ? tick(t("two_selfies")) + tick(t("at_site_in_out")) + tick(t("locked")) : tick(t("checkin_selfie")) + tick(t("at_site_checkin")) + tick(t("reason_saved"))}</div>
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
    const p = profile(), normal = (p.hours_per_day || 8) * 60 + 60; // normal hours + 1h lunch (GUESS)
    const m = elapsedMin(open.start), endNormal = new Date(d(open.start).getTime() + normal * 60000);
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
        <div class="r"><span>${t("selfie")}</span><b class="${open.selfie_ok === false ? "" : "ok"}">${open.selfie_ok === false ? "—" : t("saved_tick")}</b></div>
        <div class="r"><span>${t("location")}</span><b class="${open.on_site === false ? "amber" : open.on_site ? "ok" : ""}">${open.on_site === false ? t("away_from_site") : open.on_site ? t("at_site_tick") : "—"}</b></div>
        <div class="r"><span>${t("lunch_break")}</span><b>${t("lunch_unpaid")}</b></div>
        ${open.queued ? `<p class="tiny" style="color:var(--amber)">⏳ ${t("queue_body")}</p>` : ""}
        <div class="voice-row" id="voice"></div>
      </div>`;
  }

  function bindOnShift(open) {
    if (open.note_text) ci.voice = { state: "done", text: open.note_native, english: open.note_text, secs: open.voice_secs };
    else if (ci.voice.state === "done") ci.voice = { state: "idle" };
    renderVoice($("#voice"), { shift: open.queued ? null : open });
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
    const months = ["2026-11", "2026-12"]; // GUESS: months that have mock data; real API could return the list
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
    try { list = await API.shifts(WORKER_ID, recordMonth); } catch (e) { toast(errText(e)); }
    const all = mergeLocal(list, recordMonth).reverse();
    const total = all.reduce((a, s) => a + hours(s), 0);
    const att = all.filter((s) => s.status === "no_response" || s.status === "disputed").length;
    $("#rec").innerHTML = `
      <div class="stats">
        <div class="card"><div class="tiny">${t("hours")}</div><div class="v">${fmtH(total)}</div></div>
        <div class="card"><div class="tiny">${t("shifts")}</div><div class="v">${all.length}</div></div>
        <div class="card"><div class="tiny">${t("to_check")}</div><div class="v" style="color:${att ? "var(--amber)" : "inherit"}">${att}</div></div>
      </div>
      <div class="card" style="margin-top:14px">
        ${all.length ? all.map(shiftItem).join("") : `<p class="muted">${t("no_shifts")}</p>`}
      </div>`;
    document.querySelectorAll("[data-reply]").forEach((b) => b.addEventListener("click", () => toast(t("reply_soon"))));
  };
  function shiftItem(s) {
    const dt = d(s.start);
    return `<div class="shift-item">
      <div class="date"><div class="d">${dt.getDate()}</div><div class="w">${dt.toLocaleDateString("en-SG", { weekday: "short" })}</div></div>
      <div class="body">
        <div class="row between"><b>${time(s.start)} – ${s.end ? time(s.end) : t("now")}</b><span class="badge ${s.status}">${t("st_" + s.status)}</span></div>
        <div class="tiny">${s.end ? t("h_worked", { h: fmtH(hours(s)) }) + " · " : ""}${esc(s.site)}${s.rest_day ? " · " + t("rest_day") : ""}${s.end_set_by === "worker" ? " · " + t("set_by_you") : ""}</div>
        ${s.coworker_confirms ? `<div class="tiny">👥 ${t("cw_confirmed", { n: s.coworker_confirms })}</div>` : ""}
        ${s.note_text ? `<div class="note">🎙 “${esc(s.note_text)}”</div>` : ""}
        ${s.status === "disputed" && s.manager_report ? `<div class="dispute"><b>${t("manager_says", { time: time(s.manager_end) })}</b><br>${esc(s.manager_report)}<br><button class="btn link" style="padding:6px 0 0;justify-content:flex-start;color:var(--red)" data-reply="${s.id}">${t("reply")} →</button></div>` : ""}
        ${s.status === "no_response" ? `<div class="tiny" style="color:var(--amber);margin-top:4px">${t("no_response_help")}</div>` : ""}
      </div></div>`;
  }

  screens.payslip = async () => {
    setTop({ title: t("payslip") }); setTab("payslip");
    const prev = new Date(); prev.setDate(1); prev.setMonth(prev.getMonth() - 1);
    const defMonth = `${prev.getFullYear()}-${String(prev.getMonth() + 1).padStart(2, "0")}`;
    main.innerHTML = `
      <div class="card stack">
        <h2>${t("payslip_title")}</h2>
        <p class="muted">${t("payslip_intro")}</p>
        <label class="small"><b>${t("which_month")}</b>
          <input type="month" id="month" value="${defMonth}" style="display:block;width:100%;margin-top:6px;padding:12px;border-radius:10px;border:1.5px solid var(--line)">
        </label>
      </div>
      <label class="btn primary" style="cursor:pointer">📄 ${t("photo_payslip")}
        <input type="file" accept="image/*" capture="environment" id="photo" hidden>
      </label>
      <button class="btn ghost" id="none">${t("no_payslip")}</button>`;
    $("#none").onclick = noPayslip;
    $("#photo").addEventListener("change", async (e) => {
      const f = e.target.files[0]; if (!f) return;
      const month = $("#month").value || defMonth;
      const photo = await prepPhoto(f, 1600);
      main.innerHTML = `
        <img src="${photo.dataUrl}" alt="" style="width:100%;max-height:220px;object-fit:cover;border-radius:16px">
        <div class="card row"><div class="spinner dark"></div><div><b id="procMsg">${t("reading")}</b><div class="tiny">${t("reading_sub")} · <span id="procSec">0</span> s</div></div></div>`;
      const stop = processing(["reading", "reading_2", "reading_3"]);
      try {
        const p = await API.payslip(photo.blob, month);
        stop(); figures(p, photo);
      } catch (err) {
        stop();
        if (err.code === "timeout") {
          main.innerHTML = `<div class="status-banner bad"><div class="icon">⏱</div><div><h2>${t("slow_title")}</h2><p>${t("slow_body")}</p></div></div>
            <button class="btn primary" data-go="#payslip">${t("try_again")}</button>`;
          return;
        }
        if (err.code === "photo_unreadable" || (err.code === "photo_unclear")) return unreadable();
        main.innerHTML = `<div class="status-banner bad"><div class="icon">⚠</div><div><h2>${t("error_generic")}</h2>${API.SOURCE !== "mock" ? `<p class="small">${esc(err.message)}</p>` : ""}</div></div>
          <button class="btn primary" data-go="#payslip">${t("try_again")}</button>`;
      }
    });
  };
  // Keeps a slow AI step visibly alive: counts seconds and changes the message as time passes.
  function processing(keys) {
    const t0 = Date.now();
    const iv = setInterval(() => {
      const sec = Math.round((Date.now() - t0) / 1000);
      const el = $("#procSec"), msg = $("#procMsg");
      if (!el) return clearInterval(iv);
      el.textContent = sec;
      msg.textContent = t(keys[Math.min(keys.length - 1, Math.floor(sec / 8))]);
    }, 1000);
    return () => clearInterval(iv);
  }

  function unreadable() {
    main.innerHTML = `
      <div class="status-banner bad"><div class="icon">📄</div><div><h2>${t("unreadable_title")}</h2><p>${t("unreadable_body")}</p></div></div>
      <div class="card small stack"><b>${t("tips")}</b><div>• ${t("tip1")}</div><div>• ${t("tip2")}</div><div>• ${t("tip3")}</div></div>
      <button class="btn primary" id="again">${t("retake")}</button>`;
    $("#again").onclick = () => screens.payslip();
  }
  function noPayslip() {
    main.innerHTML = `
      <div class="status-banner warn"><div class="icon">💵</div><div><h2>${t("nopay_title")}</h2><p>${t("nopay_body")}</p></div></div>
      <div class="card stack small"><b>${t("nopay_what")}</b><div>• ${t("nopay_1")}</div><div>• ${t("nopay_2")}</div><div>• ${t("nopay_3")}</div></div>
      <button class="btn primary" data-go="#share">${t("get_help")}</button>
      <button class="btn link" data-go="#payslip">${t("back")}</button>`;
  }
  function figures(p, photo) {
    const confText = (f) => (f.value == null || (p.missing || []).includes(f.key)) ? t("conf_missing") : f.confidence < 0.8 ? t("conf_low", { p: Math.round(f.confidence * 100) }) : t("conf_ok", { p: Math.round(f.confidence * 100) });
    const missing = new Set([...(p.missing || []), ...p.figures.filter((f) => f.value == null).map((f) => f.key)]);
    const cls = (f) => missing.has(f.key) ? "missing" : f.confidence < 0.8 ? "low" : "";
    const unread = missing.size;
    main.innerHTML = `
      <div class="row"><img src="${photo.dataUrl}" alt="" style="width:64px;height:64px;object-fit:cover;border-radius:12px"><div><h2>${t("check_numbers")}</h2><p class="small muted">${t("check_numbers_sub", { month: esc(monthLabel(p.month)) })}</p></div></div>
      ${unread ? `<div class="status-banner warn" style="padding:12px 14px"><div class="icon" style="font-size:20px">✎</div><p class="small">${t("unread_n", { n: unread })}</p></div>` : ""}
      <p class="tiny">✨ ${t("read_by_ai")}</p>
      <form class="card" id="figs">
        ${p.figures.map((f) => `
          <div class="fig ${cls(f)}" data-key="${esc(f.key)}">
            <label for="f_${esc(f.key)}">${esc(t("fig_" + f.key) === "fig_" + f.key ? f.label : t("fig_" + f.key))}${f.unit && f.unit !== "$" ? ` <span class="tiny">(${esc(f.unit)})</span>` : ""}</label>
            <input id="f_${esc(f.key)}" inputmode="decimal" value="${f.value ?? ""}" placeholder="${f.value == null ? t("type_it") : ""}">
            <div class="conf">${confText(f)}</div>
          </div>`).join("")}
      </form>
      <button class="btn primary" id="run">${t("check_my_pay")}</button>
      <button class="btn link" id="retake">${t("retake")}</button>`;
    let edited = false;
    $("#figs").addEventListener("input", (e) => { edited = true; e.target.closest(".fig").classList.add("edited"); e.target.closest(".fig").classList.remove("missing", "low"); });
    $("#figs").addEventListener("submit", (e) => e.preventDefault());
    $("#retake").onclick = () => screens.payslip();
    $("#run").onclick = async () => {
      $("#run").innerHTML = `<div class="spinner"></div>`;
      const figs = p.figures.map((f) => { const v = $("#f_" + f.key).value.trim(); return { ...f, value: v === "" ? null : Number(v.replace(/[$,]/g, "")) }; });
      try {
        const check = edited ? await API.recheck(p, figs) : p.check;
        payResult(check);
      } catch (e) { toast(errText(e)); $("#run").textContent = t("check_my_pay"); }
    };
  }
  function payResult(c) {
    const owed = Number(c.owed) > 0;
    const flagText = (f) => t("flag_" + f) === "flag_" + f ? f : t("flag_" + f);
    main.innerHTML = owed ? `
      <div class="status-banner bad"><div class="icon">⚠</div><div>
        <h2>${t("owed_title", { amount: "$" + Math.round(c.owed).toLocaleString("en-SG") })}</h2>
        <p>${t("owed_body", { month: esc(monthLabel(c.month)) })}</p></div></div>
      <div class="card">
        ${c.items.map((it) => `<div class="owed-item"><div><b>${esc(t("item_" + it.type) === "item_" + it.type ? it.type : t("item_" + it.type))}</b><div class="tiny">${esc(it.detail || "")}</div><div class="tiny">${t("rule")}: ${esc(it.rule)}</div></div><div class="money">${money(it.amount)}</div></div>`).join("")}
        <div class="owed-item"><b>${t("total")}</b><div class="money" style="color:var(--red)">${money(c.owed)}</div></div>
      </div>
      ${c.flags?.length ? `<div class="card stack small"><b>${t("also_found")}</b>${c.flags.map((f) => `<div>⚠ ${esc(flagText(f))}</div>`).join("")}</div>` : ""}
      <p class="tiny">✨ ${t("read_by_ai_check")} ${t("owed_disclaimer")}</p>
      <button class="btn primary" data-go="#share">${t("share_with_ngo")}</button>
      <button class="btn link" data-go="#home">${t("not_now")}</button>`
    : `
      <div class="status-banner ok"><div class="icon">✅</div><div><h2>${t("correct_title")}</h2><p>${t("correct_body", { month: esc(monthLabel(c.month)) })}</p></div></div>
      <button class="btn primary" data-go="#home">${t("done")}</button>`;
  }

  screens.share = async () => {
    setTop({ title: t("share_case") }); setTab("share");
    const existing = store.get("case", null);
    if (existing) return caseSent(existing);
    main.innerHTML = `<div class="card"><div class="spinner dark"></div></div>`;
    const sum = await API.caseSummary(WORKER_ID);
    let ngo = null;
    main.innerHTML = `
      <div class="card stack">
        <div class="tiny">${t("your_case", { months: esc(sum.months) })}</div>
        <div class="big-num" style="color:var(--red)">${money(sum.total_owed)}</div>
        <div class="small muted">${t("case_breakdown", { h: sum.ot_unpaid_hours, ot: money(sum.ot_unpaid_amount), d: sum.rest_days_unpaid, rd: money(sum.rest_days_amount) })}</div>
      </div>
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
      </div>
      <p class="tiny">${t("sent_note")}</p>
      <button class="btn primary" data-go="#home">${t("done")}</button>`;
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
      <button class="btn ghost" id="dReset">Reset phone data (shifts, case, queue)</button>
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
        ["openShift", "localShifts", "queue", "case"].forEach((k) => localStorage.removeItem("saksi." + k));
        close(); toast("Phone data cleared"); route();
      };
    });
  }

  async function loadWorker() {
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
    t, l2, esc, money, store, toast, sheet, setTab, setLang, route, main, $, errText,
    get lang() { return LANG; },
    async signedUp(profile) {
      if (API.MOCK) localStorage.setItem("saksi.sample", "empty"); // a new user has no shifts yet (Settings can switch to the sample)
      WORKER_ID = profile.worker_id; await loadWorker(); location.hash = "#home"; route();
    },
  };

  // ---------- router ----------
  function route() {
    // Sign-up first, then the PIN lock, then the screens.
    if (!store.get("profile", null)) { Onboarding.start(); return; }
    if (store.get("profile").pin_hash && !sessionStorage.getItem("saksi.unlocked")) { Onboarding.lock(); return; }
    $("#topbar").hidden = false;
    const name = (location.hash || "#home").slice(1).split("?")[0];
    (screens[name] || screens.home)();
    window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", route);

  async function boot() {
    STR = await fetch("/static/i18n/en.json").then((r) => r.json()).catch(() => ({}));
    await setLang(store.get("lang", "en"));
    document.querySelectorAll("[data-t]").forEach((el) => (el.textContent = t(el.dataset.t)));
    await loadWorker();
    renderOffline();
    route();
    flushQueue();
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  boot();
})();
