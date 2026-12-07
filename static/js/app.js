// Saksi worker app: screens, routing and local state.
(function () {
  const WORKER_ID = 3; // GUESS: demo worker (Rahim). Comes from sign-in later.
  const $ = (sel, el = document) => el.querySelector(sel);
  const main = $("#main");
  let STR = {};
  let worker = null;

  // ---------- text ----------
  function t(key, vars = {}) {
    let s = STR[key] ?? key;
    for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, v);
    return s;
  }
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const money = (n) => "$" + Number(n).toLocaleString("en-SG", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const d = (iso) => new Date(iso);
  const time = (iso) => iso ? d(iso).toLocaleTimeString("en-SG", { hour: "numeric", minute: "2-digit" }) : "—";
  const dayLabel = (iso) => d(iso).toLocaleDateString("en-SG", { weekday: "long", day: "numeric", month: "short" });
  const monthLabel = (ym) => new Date(ym + "-01T00:00").toLocaleDateString("en-SG", { month: "long", year: "numeric" });
  const hours = (s) => s.end ? Math.max(0, (d(s.end) - d(s.start)) / 3.6e6 - (s.break_min || 0) / 60) : 0;
  const fmtH = (h) => (Math.round(h * 10) / 10).toString();
  const thisMonth = () => API.nowLocal().slice(0, 7);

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
  function setTop({ title, back } = {}) {
    $("#topbar").innerHTML = `
      ${back ? `<button class="back" aria-label="${t("back")}" data-go="${back}">←</button>` : ""}
      ${title ? `<h2>${esc(title)}</h2>` : `<div class="brand">Saks<b>i</b></div>`}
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

  screens.home = async () => {
    setTop(); setTab("home");
    const open = state.openShift;
    const month = thisMonth();
    main.innerHTML = `<div class="card"><div class="spinner dark"></div></div>`;
    let list = [];
    try { list = await API.shifts(WORKER_ID, month); } catch { /* offline: show local only */ }
    const all = mergeLocal(list, month);
    const total = all.reduce((a, s) => a + hours(s), 0);
    const attention = all.filter((s) => s.status === "no_response" || s.status === "disputed").length;
    const today = API.nowLocal().slice(0, 10);
    const todays = all.filter((s) => s.start.slice(0, 10) === today && s.end);
    const q = state.queue.length;

    main.innerHTML = `
      <div>
        <p class="muted">${esc(dayLabel(API.nowLocal()))}</p>
        <h1>${t("hello", { name: esc(worker.name.split(" ")[0]) })}</h1>
      </div>
      ${q ? `<div class="status-banner warn"><div class="icon">⏳</div><div><h3>${t("queue_title", { n: q })}</h3><p class="small">${t("queue_body")}</p></div></div>` : ""}
      ${open ? `
        <div class="card stack">
          <div class="row between"><span class="badge ok">${t("on_shift")}</span><span class="tiny">${esc(open.site)}</span></div>
          <div class="row between">
            <div><div class="tiny">${t("since")}</div><div class="big-num">${time(open.start)}</div></div>
            <div style="text-align:right"><div class="tiny">${t("so_far")}</div><div class="big-num" id="elapsed">${elapsed(open.start)}</div></div>
          </div>
          ${open.on_site === false ? `<p class="small" style="color:var(--amber)">⚠ ${t("away_marked")}</p>` : ""}
        </div>
        <button class="btn huge" id="checkoutBtn">${t("check_out")}<small>${t("check_out_sub")}</small></button>`
      : `
        <button class="btn primary huge" data-go="#checkin">${t("check_in")}<small>${t("check_in_sub")}</small></button>`}
      <div class="card stack">
        <h3>${t("today")}</h3>
        ${todays.length ? todays.map((s) => `<div class="row between"><span>${time(s.start)} – ${time(s.end)}</span><span class="badge ${s.status}">${t("st_" + s.status)}</span></div>`).join("")
          : `<p class="muted small">${open ? t("today_open") : t("today_none")}</p>`}
      </div>
      <div class="card">
        <div class="row between">
          <div><div class="tiny">${t("hours_month", { month: esc(monthLabel(month)) })}</div><div class="big-num">${fmtH(total)}</div></div>
          <div style="text-align:right"><div class="tiny">${t("shifts")}</div><div class="big-num">${all.length}</div></div>
        </div>
        ${attention ? `<button class="btn link" data-go="#record" style="justify-content:flex-start;padding-left:0;color:var(--amber)">⚠ ${t("need_attention", { n: attention })} →</button>` : ""}
      </div>`;
    $("#checkoutBtn")?.addEventListener("click", checkoutSheet);
    if (open) {
      const tick = setInterval(() => { const el = $("#elapsed"); if (!el) return clearInterval(tick); el.textContent = elapsed(open.start); }, 30000);
    }
  };
  function elapsed(start) {
    const m = Math.max(0, Math.round((Date.now() - d(start)) / 60000));
    return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}`;
  }
  function mergeLocal(list, month) {
    const ids = new Set(list.map((s) => s.id));
    return [...list, ...state.localShifts.filter((s) => s.start.startsWith(month) && !ids.has(s.id))]
      .sort((a, b) => a.start.localeCompare(b.start));
  }

  // Simple check-out for Day 1. The forgot-check-out flow (set your own end time) is Day 2.
  function checkoutSheet() {
    const open = state.openShift;
    sheet(`
      <h2>${t("checkout_confirm", { time: time(API.nowLocal()) })}</h2>
      <p class="muted">${t("checkout_confirm_body", { start: time(open.start) })}</p>
      <button class="btn primary" id="go">${t("check_out_now")}</button>
      <button class="btn ghost" id="cancel">${t("cancel")}</button>`, (el, close) => {
      $("#cancel", el).onclick = close;
      $("#go", el).onclick = async () => {
        $("#go", el).innerHTML = `<div class="spinner"></div>`;
        try {
          const s = await API.checkout(open, API.nowLocal(), false);
          state.addLocal({ ...s, break_min: s.break_min ?? 60 });
          state.openShift = null;
          close(); toast(t("checked_out", { time: time(s.end) })); route();
        } catch (e) { close(); toast(errText(e)); }
      };
    });
  }

  screens.checkin = async () => {
    setTop({ title: t("check_in"), back: "#home" }); setTab(null);
    if (state.openShift) { location.hash = "#home"; return; }
    let photo = null;
    main.innerHTML = `
      <label class="selfie-drop" id="drop">
        <input type="file" accept="image/*" capture="user" id="selfie">
        <div class="cam">📷</div>
        <div><b>${t("take_selfie")}</b><br><span class="small">${t("take_selfie_sub")}</span></div>
      </label>
      <div class="card stack">
        <div class="step" id="st1"><div class="dot">1</div><div>${t("step_selfie")}</div></div>
        <div class="step" id="st2"><div class="dot">2</div><div><div>${t("step_location")}</div><div class="tiny" id="locmsg">${t("step_location_sub")}</div></div></div>
        <div class="step" id="st3"><div class="dot">3</div><div>${t("step_send")}</div></div>
      </div>
      <button class="btn primary" id="go" disabled>${t("check_in")}</button>
      <p class="tiny" style="text-align:center">${t("privacy_line")}</p>`;
    const step = (n, cls, msg) => {
      const el = $("#st" + n); el.className = "step " + (cls || "");
      $(".dot", el).textContent = cls === "done" ? "✓" : cls === "fail" ? "!" : n;
      if (msg != null && n === 2) $("#locmsg").textContent = msg;
    };
    $("#selfie").addEventListener("change", async (e) => {
      const f = e.target.files[0]; if (!f) return;
      photo = await prepPhoto(f);
      $("#drop").querySelector("img")?.remove();
      $("#drop").insertAdjacentHTML("beforeend", `<img alt="" src="${photo.dataUrl}">`);
      step(1, "done"); $("#go").disabled = false;
    });
    $("#go").addEventListener("click", async () => {
      const btn = $("#go"); btn.disabled = true; btn.innerHTML = `<div class="spinner"></div>`;
      if (photo.unclear) return result("unclear");
      step(2, "busy", t("loc_finding"));
      let loc = null;
      try {
        loc = await getLocation();
        step(2, "done", t("loc_found", { m: loc.accuracy }));
      } catch (err) {
        step(2, "fail", t("loc_err_" + err.code));
        const proceed = await new Promise((res) => sheet(`
          <h2>${t("loc_fail_title")}</h2><p class="muted">${t("loc_err_" + err.code)}</p>
          <button class="btn primary" id="retry">${t("try_again")}</button>
          <button class="btn ghost" id="skip">${t("checkin_without_loc")}</button>`, (el, close) => {
          $("#retry", el).onclick = () => { close(); res("retry"); };
          $("#skip", el).onclick = () => { close(); res("skip"); };
        }));
        if (proceed === "retry") { btn.disabled = false; btn.textContent = t("check_in"); return step(2, "", t("step_location_sub")); }
      }
      step(3, "busy");
      const takenAt = API.nowLocal();
      const payload = { workerId: WORKER_ID, selfie: photo.blob, lat: loc?.lat ?? null, lng: loc?.lng ?? null, takenAt };
      try {
        const s = await API.checkin(payload);
        step(3, "done");
        state.openShift = s;
        result(s.on_site === false ? "away" : "done", s);
      } catch (e) {
        if (e.code === "photo_unclear") return result("unclear");
        if (["offline", "unreachable", "timeout"].includes(e.code)) {
          // Save for later; the time is sealed now, not when it sends.
          state.queue = [...state.queue, { workerId: WORKER_ID, lat: payload.lat, lng: payload.lng, takenAt, selfieDataUrl: photo.dataUrl }];
          state.openShift = { id: "local-" + Date.now(), worker_id: WORKER_ID, site: worker.site.name, start: takenAt, end: null, status: "open", queued: true };
          return result("offline", state.openShift);
        }
        step(3, "fail"); btn.disabled = false; btn.textContent = t("try_again"); toast(errText(e));
      }
    });

    function result(kind, s) {
      const map = {
        done: ["ok", "✅", t("res_done_title"), t("res_done_body", { time: time(s?.start), site: esc(s?.site), m: s?.distance_m ?? "?" })],
        away: ["warn", "📍", t("res_away_title"), t("res_away_body", { km: ((s?.distance_m ?? 0) / 1000).toFixed(1), site: esc(worker.site.name) })],
        offline: ["warn", "📶", t("res_offline_title"), t("res_offline_body", { time: time(s?.start) })],
        unclear: ["bad", "🙈", t("res_unclear_title"), t("res_unclear_body")],
      };
      const [cls, icon, title, body] = map[kind];
      main.innerHTML = `
        ${photo ? `<img src="${photo.dataUrl}" alt="" style="width:96px;height:96px;object-fit:cover;border-radius:50%;align-self:center;border:4px solid #fff">` : ""}
        <div class="status-banner ${cls}"><div class="icon">${icon}</div><div><h2>${title}</h2><p>${body}</p></div></div>
        ${kind === "unclear" ? `<button class="btn primary" id="again">${t("retake")}</button>` : `<button class="btn primary" data-go="#home">${t("done")}</button>`}
        ${kind === "done" || kind === "away" ? `<button class="btn ghost" id="voice">🎙 ${t("add_voice")}</button>` : ""}`;
      $("#again")?.addEventListener("click", () => screens.checkin());
      $("#voice")?.addEventListener("click", () => toast(t("voice_soon")));
    }
  };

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
      <label class="small"><b>Check-in result</b>
        <select id="dCheckin">${opt("checkin", "", "Use real location vs site")}${opt("checkin", "onsite", "Verified on site")}${opt("checkin", "away", "Away from site")}${opt("checkin", "offline", "No internet (saved for later)")}${opt("checkin", "unclear", "Photo unclear")}</select></label>
      <label class="small"><b>Payslip result</b>
        <select id="dPay">${opt("payslip", "", "Money owed")}${opt("payslip", "correct", "Paid correctly")}${opt("payslip", "unreadable", "Photo unreadable")}</select></label>` : ""}
      <button class="btn primary" id="dSave">Save</button>
      <button class="btn ghost" id="dReset">Reset phone data (shifts, case, queue)</button>`, (el, close) => {
      $("#dSave", el).onclick = () => {
        if ($("#dCheckin", el)) store.set("demo", { checkin: $("#dCheckin", el).value, payslip: $("#dPay", el).value });
        const newSrc = $("input[name=src]:checked", el).value, newBase = $("#dBase", el).value.trim().replace(/\/$/, "");
        if (newSrc !== API.SOURCE || newBase !== API.BASE) {
          localStorage.setItem("saksi.source", newSrc);
          localStorage.setItem("saksi.apiBase", newBase);
          location.reload(); return;
        }
        close(); toast("Saved");
      };
      $("#dReset", el).onclick = () => {
        ["openShift", "localShifts", "queue", "case"].forEach((k) => localStorage.removeItem("saksi." + k));
        close(); toast("Phone data cleared"); route();
      };
    });
  }

  // ---------- router ----------
  function route() {
    const name = (location.hash || "#home").slice(1).split("?")[0];
    (screens[name] || screens.home)();
    window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", route);

  async function boot() {
    const lang = store.get("lang", "en");
    STR = await fetch(`/static/i18n/${lang}.json`).then((r) => r.json()).catch(() => ({}));
    if (lang !== "en") { // fall back to English for missing keys
      const en = await fetch("/static/i18n/en.json").then((r) => r.json());
      STR = { ...en, ...STR };
    }
    document.querySelectorAll("[data-t]").forEach((el) => (el.textContent = t(el.dataset.t)));
    try { worker = await API.worker(WORKER_ID); }
    catch (e) { // keep the app usable if the worker route is down
      worker = await fetch("/static/mock/worker.json").then((r) => r.json());
      toast(errText(e), 5000);
    }
    renderOffline();
    route();
    flushQueue();
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  boot();
})();
