// Saksi team screens. In the app the roles are called:
//   Site Supervisor (profile role "manager", staff role manager): runs one group of about 10 workers on one site:
//     Today's check-ins, Alerts, Confirm hours, My group (read only).
//   Site Manager (profile role "boss", staff role director): sets up sites, Site Supervisors and groups, moves
//     workers between groups, decides disputes: Overview (every group), Groups, Alerts, Disputes, Sites. Built from the "Dashboard v3 · phone" designs.
// Uses the helpers app.js puts on window.Saksi; data comes from API.team* (mock: TeamMock below).
window.Team = (function () {
  const S = () => window.Saksi;
  const $ = (sel, el = document) => el.querySelector(sel);
  const esc = (s) => S().esc(s);
  const t = (k, v) => S().t(k, v);
  const d = (iso) => new Date(iso);
  const hhmm = (iso) => iso ? iso.slice(11, 16) : "—";
  const dur = (mins) => `${Math.floor(mins / 60)}h ${String(Math.round(mins % 60)).padStart(2, "0")}m`;
  const minsBetween = (a, b) => Math.max(0, (d(b) - d(a)) / 60000);
  const dayLbl = (iso) => S().fmtDate(d(iso.slice(0, 10) + "T12:00"), { weekday: "short", day: "numeric", month: "short" }).replace(",", "");
  const COLORS = ["#B3541E", "#0B6B50", "#2D3B37", "#7C8884", "#5B4BA0", "#1F6FA8"];
  const avatar = (w, cls = "") => `<span class="tm-av ${cls}" style="background:${COLORS[(w.id || 0) % COLORS.length]}">${esc(initials(w.name))}</span>`;
  const initials = (n) => String(n || "").split(" ").map((x) => x[0]).join("").slice(0, 2).toUpperCase();
  const first = (n) => String(n || "").split(" ")[0];

  const ICON = {
    live: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>`,
    alert: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M12 4 3 20h18z"/><path d="M12 10v4M12 17v.3"/></svg>`,
    check: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>`,
    pin: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 21s7-6.2 7-11.5A7 7 0 0 0 5 9.5C5 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/></svg>`,
    team: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="9" cy="8" r="3"/><path d="M3 19c0-3 3-5 6-5s6 2 6 5M16 5.5a3 3 0 0 1 0 5.5M18 14c2 .6 3 2.3 3 5"/></svg>`,
    grid: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/></svg>`,
    doc: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 16h6"/></svg>`,
    bell: `<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20a2 2 0 0 0 4 0"/></svg>`,
    mic: `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>`,
  };

  // ---------- which view: manager / boss / caseworker ----------
  const profile = () => S().store.get("profile", {}) || {};
  const isTeam = () => ["manager", "boss"].includes(profile().role);
  // Demo switch (Boss · Manager · Caseworker). With real data a Site Supervisor only sees Manager and the
  // Site Manager Boss and Manager: the caseworker screen is not built, and is never the company's to open.
  const views = () => API.MOCK ? ["boss", "manager", "caseworker"] : profile().role === "boss" ? ["boss", "manager"] : ["manager"];
  const view = () => { const v = localStorage.getItem("saksi.teamView") || profile().role; return views().includes(v) ? v : views()[0]; };
  const TABS = {
    manager: [["live", "tm_tab_live", ICON.live], ["alerts", "tm_tab_alerts", ICON.alert, true], ["confirm", "tm_tab_confirm", ICON.check], ["group", "tm_tab_group", ICON.team]],
    // Alerts for every group: the bell at the top (four tabs fit a phone's tab bar)
    boss: [["team", "tm_tab_team", ICON.grid], ["groups", "tm_tab_groups", ICON.team], ["disputes", "tm_tab_disputes", ICON.doc], ["sites", "tm_tab_sites", ICON.pin]],
    caseworker: [],
  };
  const home = () => ({ manager: "#live", boss: "#team", caseworker: "#cw" }[view()]);

  let workerTabs = null; // the worker's tab bar, kept to put back
  function tabbar(active, badge) {
    const inner = $(".tabbar .inner");
    if (workerTabs === null) workerTabs = inner.innerHTML;
    const tabs = TABS[view()];
    inner.innerHTML = tabs.map(([k, label, ic, hasBadge]) => `<a href="#${k}" data-tab="${k}" class="${k === active ? "active" : ""}">${ic}${hasBadge && badge ? `<i class="tm-badge">${badge}</i>` : ""}<span>${t(label)}</span></a>`).join("");
    $(".tabbar").hidden = !tabs.length;
  }
  function restoreWorkerTabs() { if (workerTabs !== null) { $(".tabbar .inner").innerHTML = workerTabs; workerTabs = null; } }

  // Top of every team screen: view switch, bell, who and when, title.
  async function head(title, sub, active) {
    const data = await API.teamSummary(view() === "boss" ? "boss" : "manager");
    const me = data.me, nowTxt = `${dayLbl(data.now)} · ${hhmm(data.now)}`;
    tabbar(active, data.alert_count);
    $("#topbar").hidden = true;
    return `
      <div class="tm-top">
        <div class="tm-views">${views().map((v) => `<button data-view="${v}" class="${v === view() ? "on" : ""}">${t("tm_view_" + v)}</button>`).join("")}</div>
        <span class="spacer"></span>
        ${view() !== "caseworker" ? `<button class="tm-bell" data-go="${view() === "boss" ? "#balerts" : "#alerts"}" aria-label="${t("tm_tab_alerts")}">${ICON.bell}${data.alert_count ? `<i class="tm-badge">${data.alert_count}</i>` : ""}</button>` : ""}
      </div>
      <p class="tiny tm-who">${ICON.team} ${esc(me.name)} · ${t(profile().role === "boss" ? "role_boss" : "role_manager")}${me.title ? ` · ${esc(me.title)}` : ""} · ${esc(nowTxt)}</p>
      ${profile().role === "boss" && view() === "manager" ? `<p class="tiny tm-grp">${localStorage.getItem("saksi.teamGroupName") && localStorage.getItem("saksi.teamGroup") ? `${t("tm_viewing_group", { group: esc(localStorage.getItem("saksi.teamGroupName")) })} <button class="link-btn" id="allGroups">${t("tm_all_groups")}</button>` : t("tm_viewing_all")}</p>` : ""}
      <div class="tm-title"><div><h1>${title}</h1>${sub ? `<p class="small muted">${sub}</p>` : ""}</div><span id="tmAct"></span></div>`;
  }
  function bindHead() {
    document.getElementById("allGroups")?.addEventListener("click", () => { localStorage.removeItem("saksi.teamGroup"); S().route(); });
    document.querySelectorAll(".tm-views button").forEach((b) => b.onclick = () => {
      localStorage.setItem("saksi.teamView", b.dataset.view);
      localStorage.removeItem("saksi.teamGroup");
      if (location.hash === home()) S().route(); else location.hash = home();
    });
  }
  const paint = (html) => { S().main.innerHTML = html; bindHead(); };
  let liveTimer = null;
  const stopLive = () => { clearInterval(liveTimer); liveTimer = null; };
  window.addEventListener("hashchange", stopLive);
  window.addEventListener("hashchange", () => window.SaksiMap?.clear());

  // ---------- Pay claims (claims.py): the Site Supervisor has 48 h, then the Site Manager 5 days ----------
  const money = (n) => S().money(n ?? 0);
  const monthLbl = (ym) => (ym ? S().fmtDate(new Date(ym + "-01T00:00"), { month: "long", year: "numeric" }) : "");
  const OPEN_STAGES = ["supervisor", "manager"];
  const stageLbl = (st) => ({ supervisor: t("role_manager"), manager: t("role_boss"), approved: t("tm_claim_st_approved"),
    unsuccessful: t("tm_claim_not_approved"), withdrawn: t("tm_claim_st_withdrawn") }[st] || st);
  const stageTag = (st) => ({ approved: "green", unsuccessful: "red", withdrawn: "grey" }[st] || "amber");
  const canAnswer = (c) => (c.stage === "supervisor" && profile().role === "manager") || (c.stage === "manager" && profile().role === "boss");
  function claimsCard(C) {
    if (!C || !C.length) return "";
    const open = C.filter((c) => OPEN_STAGES.includes(c.stage)).length;
    return `<div class="card tm-claims"><div class="row between"><b>${t("tm_claims_title")}</b><span class="tag ${open ? "amber" : "grey"}">${open}</span></div>
      ${C.map((c) => `<button class="tm-claim-row" data-claim="${esc(c.id)}"><div style="flex:1;min-width:0"><b>${esc(c.worker_name)}</b>
        <div class="tiny">${esc(monthLbl(c.month))} · ${money(c.owed)}</div></div>
        ${OPEN_STAGES.includes(c.stage) ? (c.hours_left != null ? `<span class="tag ${c.hours_left < 12 ? "red" : "amber"}">${t("tm_claim_left", { h: esc(c.hours_left) })}</span>` : "")
          : `<span class="tag ${stageTag(c.stage)}">${esc(stageLbl(c.stage))}</span>`}<span class="muted">›</span></button>`).join("")}</div>`;
  }
  function bindClaims(after) {
    document.querySelectorAll("[data-claim]").forEach((b) => b.onclick = () => claimSheet(b.dataset.claim, after));
  }
  // One claim: the payslip against the worker's record (no rates or basic salary: the server leaves them out),
  // what is owed, the worker's message and the payslip photo if they shared it. Approve with a pay-by date, or
  // not approved with a reason the worker will see.
  const ITEM_LBL = { unpaid_overtime: "fig_ot_pay", unpaid_rest_day: "ps_rest_pay", unpaid_public_holiday: "ps_ph_pay" };
  async function claimSheet(id, after) {
    let c;
    try { c = await API.claim(id); } catch (e) { S().toast(S().errText(e)); return; }
    const rec = c.check?.record || {}, paid = c.check?.paid || {}, items = c.check?.items || [];
    const hrsF = (v) => `${v}h`;
    const rows = [["fig_ot_hours", "ot_hours", hrsF], ["fig_ot_pay", "ot_pay", money], ["ps_rest_pay", "rest_day_pay", money], ["ps_ph_pay", "ph_pay", money], ["total", "total", money]]
      .filter(([, k]) => rec[k] != null || paid[k] != null);
    const open = OPEN_STAGES.includes(c.stage), answer = open && canAnswer(c);
    const today = API.today(), max = new Date(today + "T12:00"); max.setDate(max.getDate() + 14);
    const maxDay = `${max.getFullYear()}-${String(max.getMonth() + 1).padStart(2, "0")}-${String(max.getDate()).padStart(2, "0")}`;
    S().sheet(`<h2>${esc(c.worker_name)}${c.employee_no ? ` <span class="tiny">(${esc(c.employee_no)})</span>` : ""}</h2>
      <p class="small">${esc(monthLbl(c.month))} · <b>${money(c.owed)}</b></p>
      <p class="tiny"><span class="tag ${stageTag(c.stage)}">${esc(stageLbl(c.stage))}</span>${open && c.hours_left != null ? ` ${t("tm_claim_left", { h: esc(c.hours_left) })}` : ""}
        ${!open && c.decided_by ? ` · ${esc(c.decided_by)}` : ""}${c.stage === "approved" && c.pay_by ? ` · ${t("tm_claim_pay_by")} ${esc(dayLbl(c.pay_by))}` : ""}</p>
      ${!open && c.decision_note ? `<p class="small">“${esc(c.decision_note)}”</p>` : ""}
      ${rows.length ? `<div class="card ps-cmp"><div class="r hd"><span></span><span>${t("ps_col_payslip")}</span><span>${t("ps_col_record")}</span></div>
        ${rows.map(([l, k, f]) => { const diff = Math.abs((paid[k] ?? 0) - (rec[k] ?? 0)) > 0.009 && paid[k] != null; return `<div class="r ${diff ? "diff" : ""}"><span>${t(l)}</span><span>${paid[k] == null ? "—" : f(paid[k])}</span><b>${rec[k] == null ? "—" : f(rec[k])}</b></div>`; }).join("")}</div>` : ""}
      ${items.length ? `<div class="card sum">${items.map((i) => `<div class="r"><span>${esc(ITEM_LBL[i.kind] ? t(ITEM_LBL[i.kind]) : i.kind)}</span><b>${money(i.amount)}</b></div>`).join("")}
        <div class="r total"><b>${t("total")}</b><b>${money(c.owed)}</b></div></div>` : ""}
      ${c.message ? `<div class="card tm-say worker"><div class="tiny cap">${t("tm_claim_msg_lbl", { name: esc(first(c.worker_name)) })}</div><p class="small" style="white-space:pre-line">${esc(c.message)}</p></div>` : ""}
      ${c.photo ? `<img src="${esc(c.photo)}" alt="" style="width:100%;border-radius:12px">` : ""}
      <p class="tiny muted">${t("tm_record_note")}</p>
      ${answer ? `
      <div class="tm-two" id="clBtns"><button class="btn primary sm" id="clYes">${t("tm_claim_approve")}</button><button class="btn white sm" id="clNo">${t("tm_claim_not_approved")}</button></div>
      <div class="tm-claim-form" id="clYesF" hidden>
        <label class="small"><b>${t("tm_claim_pay_by")}</b><input type="date" id="clDate" class="tm-in" min="${today}" max="${maxDay}" value="${today}"></label>
        <button class="btn primary" id="clYesGo">${t("tm_claim_approve")}</button></div>
      <div class="tm-claim-form" id="clNoF" hidden>
        <label class="small"><b>${t("tm_claim_reason")} *</b><textarea id="clNote" class="tm-in" rows="3" maxlength="500"></textarea></label>
        ${c.stage === "supervisor" ? `<div class="tm-amber">${t("tm_claim_goes_up")}</div>` : ""}
        <button class="btn primary" id="clNoGo">${t("tm_claim_not_approved")}</button></div>` : ""}
      <button class="btn white" id="clX">${t("close")}</button>`, (el, close) => {
      $("#clX", el).onclick = close;
      if (!answer) return;
      const show = (which) => { $("#clYesF", el).hidden = which !== "yes"; $("#clNoF", el).hidden = which !== "no";
        $("#clYes", el).classList.toggle("primary", which !== "no"); $("#clYes", el).classList.toggle("white", which === "no");
        $("#clNo", el).classList.toggle("primary", which === "no"); $("#clNo", el).classList.toggle("white", which !== "no"); };
      $("#clYes", el).onclick = () => show("yes");
      $("#clNo", el).onclick = () => { show("no"); $("#clNote", el).focus(); };
      const send = async (btn, data, label) => {
        btn.innerHTML = `<div class="spinner"></div>`;
        try {
          await API.claimAnswer(c.id, data);
          close(); S().toast(t("tm_claim_answered", { name: first(c.worker_name) }), 3500); after ? after() : S().route();
        } catch (e) {
          btn.textContent = label;
          if (e.status === 409) { close(); S().toast(S().errText(e), 4000); after ? after() : S().route(); return; }
          if (["pay_by_required", "pay_by_range"].includes(e.code)) $("#clDate", el).classList.add("bad");
          if (e.code === "reason_required") $("#clNote", el).classList.add("bad");
          S().toast(S().errText(e));
        }
      };
      $("#clYesGo", el).onclick = (e) => {
        const v = $("#clDate", el).value;
        const bad = !v || v < today || v > maxDay;
        $("#clDate", el).classList.toggle("bad", bad);
        if (!bad) send(e.currentTarget, { decision: "approve", pay_by: v }, t("tm_claim_approve"));
      };
      $("#clNoGo", el).onclick = (e) => {
        const note = $("#clNote", el).value.trim();
        $("#clNote", el).classList.toggle("bad", !note);
        if (note) send(e.currentTarget, { decision: "not_approved", note }, t("tm_claim_not_approved"));
      };
    });
  }

  // ---------- Manager · Today's check-ins (a list only: the app never tracks workers between check-in and out) ----------
  async function live() {
    const h = await head(t("tm_live"), "", "live");
    // Pay claims waiting for this Site Supervisor (not for the Site Manager looking at a group: theirs are on Overview).
    const [L, C] = await Promise.all([API.teamLive(), profile().role === "manager" ? API.claimsList().catch(() => []) : Promise.resolve([])]);
    const c = { on_site: 0, away: 0, out: 0, not_in: 0 };
    L.workers.forEach((w) => c[w.state]++);
    paint(`${h}
      ${claimsCard(C)}
      <p class="small muted tm-sub">${esc(L.site.name)} · ${t("tm_updates", { s: 20 })}<br>📍 ${t("tm_loc_only")}</p>
      <div class="tm-tiles four">${["on_site", "away", "out", "not_in"].map((k) => `<div class="tm-tile"><button class="tm-info" data-info="${k}" aria-label="${t("tm_info_label", { what: t("tm_st_" + k) })}">i</button><span class="tiny">${t("tm_st_" + k)}</span><b class="${k === "on_site" ? "green" : k === "away" ? "red" : k === "not_in" ? "amber" : ""}">${c[k]}</b></div>`).join("")}</div>
      <div id="liveBody">${L.workers.map(workerCard).join("")}</div>`);
    // ⓘ on each count: what that card means (closes with ✕, OK, a tap outside or Back).
    document.querySelectorAll(".tm-info").forEach((b) => b.onclick = (e) => {
      e.stopPropagation();
      const k = b.dataset.info;
      S().sheet(`<h2>${t("tm_st_" + k)}</h2><p>${t("tm_info_" + k)}</p><button class="btn primary" id="infoOk">${t("ok_got_it")}</button>`,
        (el, close) => { el.querySelector("#infoOk").onclick = close; });
    });
    bindWorkerCards(L);
    bindClaims(live);
    stopLive();
    liveTimer = setInterval(() => { if (location.hash === "#live" && !document.querySelector(".sheet-bg")) live(); else stopLive(); }, 20000);
  }
  // Check-in proof on a worker's card: the selfie, or a mic when the worker recorded a voice note instead
  // (camera not working). The manager is told a voice note exists, never what it says.
  const proofBadge = (w) => w.proof === "voice" ? `<span class="tm-voice" title="${t("tm_proof_voice")}" aria-label="${t("tm_proof_voice")}">${ICON.mic}</span>`
    : w.selfie ? `<span class="tm-selfie"></span>` : "";
  // Against the work hours sealed at check-in, with the buffer (team.py / db.schedule_marks). Labels only:
  // Saksi never docks pay for being late.
  function timeChips(w) {
    if (!w.start || !w.sched_start) return "";
    const late = w.late_min ? `<span class="tag amber">${t("tm_late_min", { min: w.late_min })}</span>` : `<span class="tag grey">${t("tm_on_time")}</span>`;
    return late + (w.end && w.early_min ? ` <span class="tag amber">${t("tm_left_early", { min: w.early_min })}</span>` : "");
  }
  function workerCard(w) {
    const open = w.state === "on_site" || w.state === "away";
    const stTag = { on_site: "green", away: "red", out: "grey", not_in: "amber" }[w.state];
    const line = w.state === "not_in" ? t("tm_not_in_line") : w.state === "out" ? `${t("tm_in")} ${hhmm(w.start)} · ${t("tm_out")} ${hhmm(w.end)}` : `${t("tm_in")} ${hhmm(w.start)} · ${dur(minsBetween(w.start, w.now))}`;
    return `<div class="card tm-w ${w.state === "away" ? "alert" : ""}" data-w="${w.id}">
      <div class="row">${avatar(w)}<div style="flex:1;min-width:0"><b>${esc(w.name)}</b><div class="tiny">${line}</div></div>${proofBadge(w)}</div>
      ${timeChips(w) ? `<div class="row" style="gap:6px;margin:6px 0 0">${timeChips(w)}</div>` : ""}
      <div class="row between tm-w-st"><span><span class="tag ${stTag}">${t(w.day_pass ? "tm_st_daypass" : "tm_st_" + w.state, { site: esc(w.day_pass || "") })}</span>
        <span class="tiny">${w.state === "away" ? t("tm_from_site", { km: w.distance_km }) : w.state === "on_site" ? t("tm_from_centre", { m: w.distance_m }) : w.state === "out" ? dur(w.worked_min) : t("tm_no_checkin")}${w.end_set_by === "manager" ? " · " + t("tm_by_you") : ""}</span></span>
        ${open ? `<button class="btn sm ${w.state === "away" ? "primary" : "white"}" data-help="${w.id}">${t("tm_help_out")}</button>` : ""}</div>
      ${w.voice ? `<p class="tiny tm-voice">${ICON.mic} “${esc(w.voice)}”</p>` : ""}
    </div>`;
  }
  function bindWorkerCards(L) {
    document.querySelectorAll("[data-help]").forEach((b) => b.onclick = (e) => { e.stopPropagation(); helpCheckout(L.workers.find((w) => String(w.id) === b.dataset.help), L); });
    document.querySelectorAll(".tm-w[data-w]").forEach((c) => c.onclick = () => workerSheet(L.workers.find((w) => String(w.id) === c.dataset.w), L));
  }
  // A worker's day, from a card or "Open record" / "Open worker".
  async function workerSheet(w, L) {
    if (!w) return;
    const [rec, sf] = await Promise.all([API.teamWorker(w.id), API.safetyProgress(w.id).catch(() => null)]);
    const boss = profile().role === "boss";
    S().sheet(`<div class="row">${avatar(w)}<div style="flex:1"><h2>${esc(w.name)}</h2><p class="tiny">${esc(rec.site || "")}</p></div></div>
      <div class="card sum">
        <div class="r"><span>${t("tm_today")}</span><b>${w.start ? `${hhmm(w.start)} – ${w.end ? hhmm(w.end) : t("now")}` : t("tm_no_checkin")}</b></div>
        ${timeChips(w) ? `<div class="r"><span>${t("tm_hours_title")}${w.sched_start ? ` · ${esc(w.sched_start)}–${esc(w.sched_end || "")}` : ""}</span><span>${timeChips(w)}</span></div>` : ""}
        <div class="r"><span>${t("location")}</span><b>${w.state === "away" ? t("tm_from_site", { km: w.distance_km }) : w.state === "on_site" ? t("tm_st_on_site") : "—"}</b></div>
        <div class="r"><span>${t("tm_ot_month")}</span><b class="${rec.ot_month >= 64 ? "amber" : ""}">${rec.ot_month}h / 72h</b></div>
        <div class="r"><span>${t("tm_to_confirm")}</span><b>${rec.to_confirm}</b></div>
        ${sf ? `<div class="r"><span>🦺 ${t("tm_safety")}</span><b class="${sf.done.length >= sf.total ? "green" : "amber"}">${sf.done.length}/${sf.total}</b></div>` : ""}
      </div>
      ${w.voice ? `<p class="small">${ICON.mic} “${esc(w.voice)}”</p>` : ""}
      <p class="tiny muted">${t("tm_record_note")}</p>
      ${(w.state === "on_site" || w.state === "away") ? `<button class="btn primary" id="wsHelp">${t("tm_help_out")}</button>` : ""}
      ${boss ? `<button class="btn white" id="wsGroup">${t("tm_change_group")}</button>` : ""}
      <button class="btn white" id="wsClose">${t("close")}</button>`, (el, close) => {
      $("#wsClose", el).onclick = close;
      $("#wsHelp", el)?.addEventListener("click", () => { close(); helpCheckout(w, L); });
      // Site Manager only: put this worker in another group, under another Site Supervisor, or in no group.
      // Load the groups first, then swap sheets in one go: closing a sheet goes Back in history a moment later,
      // which would also close a sheet opened after waiting for the network.
      $("#wsGroup", el)?.addEventListener("click", async (e) => {
        const b = e.currentTarget; b.innerHTML = `<div class="spinner dark"></div>`;
        let G;
        try { G = await API.teamGroups(); } catch (err) { S().toast(S().errText(err)); b.textContent = t("tm_change_group"); return; }
        const all = [...G.unassigned, ...G.groups.flatMap((g) => g.workers.map((x) => ({ ...x, group: g })))];
        close();
        assignSheet(all.find((x) => x.id === w.id) || { id: w.id, name: w.name }, G, () => S().route());
      });
    });
  }

  // Safety lessons a worker passed in the Saksi app (not official certificates), from My group.
  function safetySheet(x, lessons) {
    const done = new Map((x.done || []).map((d) => [d.lesson, d]));
    S().sheet(`<h2>${t("tm_safety_title", { name: esc(first(x.name)) })}</h2>
      <div class="card sum">${lessons.map((l) => `<div class="r"><span>${esc(l.icon)} ${esc(l.title)}</span>${done.has(l.id)
        ? `<span class="tag green">✓ ${esc(dayLbl(done.get(l.id).passed_at))}</span>` : `<span class="tag ${x.for_you?.includes(l.id) ? "amber" : "grey"}">${t("tm_safety_none")}</span>`}</div>`).join("")}</div>
      <p class="tiny muted">${t("tm_safety_note")}</p>
      <button class="btn white" id="sfX">${t("close")}</button>`, (el, close) => { $("#sfX", el).onclick = close; });
  }

  // Help <name> check out: finish time, reason, note, "I spoke to the worker". Stays pending for the worker.
  const MGR_REASONS = ["battery", "no_signal", "company_transport", "forgot", "sent_home", "emergency", "other"];
  function helpCheckout(w, L, after) {
    if (!w) return;
    const now = w.now || L?.now, normalEnd = w.normal_end;
    let reason = null;
    S().sheet(`
      <div class="row between"><h2>${t("tm_help_title", { name: esc(first(w.name)) })}</h2><button class="tm-x" id="x" aria-label="${t("close")}">×</button></div>
      <div class="tm-who-card">${proofBadge(w) || avatar(w)}<div><b>${esc(w.name)}</b><div class="tiny">${t("tm_in")} ${hhmm(w.start)} · ${esc(w.site || L?.site?.name || "")} · ${t("tm_st_" + w.state)}</div></div></div>
      <div><div class="lbl small"><b>${t("tm_finish_time")}</b></div>
        <div class="row" style="gap:8px"><input type="time" id="ft" class="tm-in" value="${hhmm(now)}"><button class="btn white sm" id="ftNow">${t("tm_now")}</button>${normalEnd ? `<button class="btn white sm" id="ftNormal">${t("tm_normal_end")}</button>` : ""}</div>
        <span class="tiny err-txt" id="ftErr" hidden>${t("tm_time_err")}</span></div>
      <div><div class="lbl small"><b>${t("tm_reason")} *</b></div>
        <div class="chips" id="rs">${MGR_REASONS.map((r) => `<button data-r="${r}">${t("tm_reason_" + r)}</button>`).join("")}</div></div>
      <input class="tm-in" id="note" placeholder="${t("tm_note_ph")}">
      <label class="row small"><input type="checkbox" id="spoke"> ${t("tm_spoke")}</label>
      <div class="tm-green">${t("tm_pending_note", { name: esc(first(w.name)) })}</div>
      <button class="btn primary" id="save">${t("tm_save_finish")}</button>`, (el, close) => {
      $("#x", el).onclick = close;
      $("#ftNow", el).onclick = () => ($("#ft", el).value = hhmm(now));
      $("#ftNormal", el)?.addEventListener("click", () => ($("#ft", el).value = hhmm(normalEnd)));
      $("#rs", el).onclick = (e) => { const b = e.target.closest("button"); if (!b) return; reason = b.dataset.r; el.querySelectorAll("#rs button").forEach((x) => x.classList.toggle("on", x === b)); $("#rs", el).classList.remove("bad"); };
      $("#save", el).onclick = async () => {
        const end = `${w.start.slice(0, 10)}T${$("#ft", el).value}`;
        const bad = !$("#ft", el).value || end <= w.start || end > now;
        $("#ftErr", el).hidden = !bad; $("#ft", el).classList.toggle("bad", bad);
        if (bad) return;
        if (!reason) { $("#rs", el).classList.add("bad"); S().toast(t("pick_reason")); return; }
        $("#save", el).innerHTML = `<div class="spinner"></div>`;
        try {
          await API.teamCheckout(w.shift_id, { end, reason, note: $("#note", el).value.trim() || null, spoke_to_worker: $("#spoke", el).checked });
          close(); S().toast(t("tm_saved_finish", { name: first(w.name), time: hhmm(end) }), 3500);
          after ? after() : S().route();
        } catch (e) { S().toast(S().errText(e)); $("#save", el).textContent = t("tm_save_finish"); }
      };
    });
  }

  // ---------- Alerts (manager: own team; boss: all teams) ----------
  // The server sends kind + p (values); the app writes the words in the worker-app language.
  // Unknown kinds fall back to the server's English title / sub.
  function alertText(a) {
    const p = a.p, name = first(a.worker_name);
    if (!p || t("tm_al_" + a.kind) === "tm_al_" + a.kind) return [a.title, a.sub];
    const day = p.date ? (p.date === API.today() ? t("tm_today") : dayLbl(p.date)) : "";
    const v = { ...p, name, day, dur: p.min != null ? dur(p.min) : "", reason: p.reason ? t("tm_reason_" + p.reason) : "",
      month: p.month ? monthLbl(p.month) : "", amount: p.amount != null ? money(p.amount) : "" };
    // "pay": the worker's own words under the title (an older raise to the director has no hours left).
    const sub = { away: `${day} ${p.time || ""}`, notin: t("tm_no_checkin"),
      pay: p.h != null ? t("tm_al_pay_sub", v) + (a.sub ? ` · ${a.sub}` : "") : a.sub }[a.kind] ?? t("tm_al_" + a.kind + "_sub", v);
    return [t("tm_al_" + a.kind, v), sub];
  }
  let alertFilter = "all";
  async function alerts(boss) {
    const h = await head(boss ? t("tm_alerts_all") : t("tm_tab_alerts"), "", boss ? "balerts" : "alerts");
    const A = await API.teamAlerts(boss ? "boss" : "manager");
    const n = (lvl) => A.filter((a) => a.level === lvl).length;
    const list = A.filter((a) => alertFilter === "all" || a.level === alertFilter);
    paint(`${h}
      <div class="tm-filters">${[["all", A.length], ["red", n("red")], ["amber", n("amber")], ["grey", n("grey")]].map(([k, c]) => `<button data-f="${k}" class="${k} ${alertFilter === k ? "on" : ""}">${t("tm_f_" + k)} ${c}</button>`).join("")}</div>
      ${list.length ? list.map((a) => `<div class="card tm-alert ${a.level}">
        <b>${esc(alertText(a)[0])}</b><p class="tiny">${esc(alertText(a)[1])}</p>
        <div class="row" style="gap:10px">${a.action ? `<button class="btn sm ${a.level === "red" || a.action === "review" ? "primary" : "white"}" data-a="${a.id}">${t("tm_act_" + a.action)}</button>` : ""}${a.action === "review" ? "" : `<button class="link-btn tm-dis" data-d="${a.id}">${t("tm_dismiss")}</button>`}</div>
      </div>`).join("") : `<div class="empty"><p class="muted">${t("tm_no_alerts")}</p></div>`}`);
    document.querySelectorAll(".tm-filters button").forEach((b) => b.onclick = () => { alertFilter = b.dataset.f; alerts(boss); });
    document.querySelectorAll("[data-d]").forEach((b) => b.onclick = async () => { await API.teamDismiss(b.dataset.d); alerts(boss); });
    document.querySelectorAll("[data-a]").forEach((b) => b.onclick = async () => {
      const a = A.find((x) => x.id === b.dataset.a);
      // A pay claim (kind "claim" for the Site Supervisor, "pay" for the Site Manager): open the claim itself.
      if (a.raise_id && (a.action === "claim" || a.kind === "claim")) return claimSheet(a.raise_id, () => alerts(boss));
      const L = await API.teamLive();
      const w = L.workers.find((x) => x.id === a.worker_id);
      if (a.action === "review") { location.hash = "#dispute?" + a.dispute_id; return; }
      if (a.action === "help_out") return helpCheckout(w, L, () => alerts(boss));
      if (a.action === "confirm") { await API.teamConfirm(a.shift_id); S().toast(t("tm_confirmed", { name: first(a.worker_name) })); return alerts(boss); }
      return workerSheet(w || { id: a.worker_id, name: a.worker_name, state: "out" }, L);
    });
  }

  // ---------- Manager · Confirm hours (48 h, then the worker's record stands) ----------
  async function confirm() {
    const h = await head(t("tm_confirm_title"), t("tm_confirm_sub"), "confirm");
    const C = await API.teamToConfirm();
    paint(`${h}
      ${C.map((c) => c.lapsed ? `<div class="card tm-c lapsed"><div class="row between"><b>${esc(c.name)}</b><span class="tag grey">${t("st_no_response")}</span></div>
          <p class="tiny">${esc(dayLbl(c.start))} · ${dur(c.worked_min)} · ${t("tm_counts_worker")}</p></div>`
        : `<div class="card tm-c"><div class="row between"><b>${esc(c.name)}</b>${c.hours_left != null ? `<span class="tiny ${c.hours_left < 12 ? "red-txt" : "amber-txt"}"><b>${t("tm_h_left", { h: c.hours_left })}</b></span>` : ""}</div>
          <p class="tiny">${esc(dayLbl(c.start))} · ${hhmm(c.start)}–${hhmm(c.end)} · ${dur(c.worked_min)}</p>
          ${c.tag ? `<span class="tag-amber">${esc(t(c.tag, { reason: t("tm_reason_" + c.reason) }))}</span>` : ""}
          ${c.reported ? `<p class="tiny amber-txt">${t("tm_reported", { time: hhmm(c.manager_end) })}</p>`
            : `<div class="tm-two"><button class="btn primary sm" data-ok="${c.shift_id}">${t("tm_confirm_btn")}</button><button class="btn white sm" data-rep="${c.shift_id}">${t("tm_file_report")}</button></div>`}
        </div>`).join("") || `<div class="empty"><p class="muted">${t("tm_nothing_confirm")}</p></div>`}`);
    document.querySelectorAll("[data-ok]").forEach((b) => b.onclick = async () => {
      b.innerHTML = `<div class="spinner"></div>`;
      try { await API.teamConfirm(b.dataset.ok); S().toast(t("tm_confirmed", { name: first(C.find((c) => String(c.shift_id) === b.dataset.ok).name) })); confirm(); }
      catch (e) { if (e.code === "confirm_window_closed") { S().toast(t("tm_window_closed")); confirm(); } else S().toast(S().errText(e)); }
    });
    document.querySelectorAll("[data-rep]").forEach((b) => b.onclick = () => fileReport(C.find((c) => String(c.shift_id) === b.dataset.rep)));
  }
  // File report: the manager's finish time and what happened. The worker can reply; the boss decides.
  function fileReport(c) {
    S().sheet(`<h2>${t("tm_report_title", { name: esc(first(c.name)) })}</h2>
      <p class="tiny">${esc(dayLbl(c.start))} · ${t("tm_worker_says", { time: hhmm(c.end) })}</p>
      <label class="small"><b>${t("tm_report_end")}</b><input type="time" id="me" class="tm-in" value="${hhmm(c.end)}"></label>
      <label class="small"><b>${t("tm_report_what")}</b><textarea id="mr" class="tm-in" rows="3" placeholder="${t("tm_report_ph")}"></textarea></label>
      <p class="tiny muted">${t("tm_report_note")}</p>
      <button class="btn primary" id="send">${t("tm_send_report")}</button>`, (el, close) => {
      $("#send", el).onclick = async () => {
        const text = $("#mr", el).value.trim();
        if (!text) { $("#mr", el).classList.add("bad"); return; }
        try { await API.teamReport(c.shift_id, { manager_end: `${c.start.slice(0, 10)}T${$("#me", el).value}`, report: text }); }
        catch (e) { close(); S().toast(e.code === "confirm_window_closed" ? t("tm_window_closed") : S().errText(e)); confirm(); return; }
        close(); S().toast(t("tm_report_sent")); confirm();
      };
    });
  }

  // ---------- Work sites, add a site, send a worker for one day ----------
  async function sites() {
    const h = await head(t("tm_sites"), "", "sites");
    const W = await API.teamSites();
    paint(`${h}
      ${sitesMap(W)}
      ${W.sites.map((s, i) => `<div class="card tm-site"><div class="row"><span class="tm-site-ic ${i ? "warm" : ""}">${ICON.pin}</span><div><b>${esc(s.name)}</b><div class="tiny">${esc(s.address)} · ${s.shape === "polygon" ? t("tm_boundary") : `${s.radius_m} m`}</div></div></div>
        <p class="tiny">${(s.supervisors || []).length ? `${t("role_manager")}: <b>${s.supervisors.map((x) => `${esc(x.name)} (${esc(x.grp)})`).join(", ")}</b><br>` : ""}${s.workers.length ? t(s.workers.length === 1 ? "tm_n_workers_1" : "tm_n_workers", { n: s.workers.length }) : t("tm_no_perm")}</p>
        ${W.supervisors ? `<button class="btn primary sm" data-deploy="${s.id}">${t("tm_deploy_here")}</button>` : ""}
        ${s.passes.map((p) => `<span class="tag-amber">${esc(first(W.workers.find((w) => w.id === p.worker_id)?.name))} · ${p.date === W.today ? t("tm_today_only") : esc(dayLbl(p.date))}</span>`).join(" ")}
        <div class="tm-two"><button class="btn white sm" data-edit="${s.id}">${t("tm_edit")}</button><button class="btn white sm" data-day="${s.id}">${t("tm_send_day")}</button></div></div>`).join("")}`);
    $("#tmAct").innerHTML = `<button class="btn primary sm" id="add">+ ${t("tm_add")}</button>`;
    $("#add").onclick = () => siteEditor(null, W);
    document.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => siteEditor(W.sites.find((s) => String(s.id) === b.dataset.edit), W));
    document.querySelectorAll("[data-day]").forEach((b) => b.onclick = () => sendForDay(W, Number(b.dataset.day)));
    document.querySelectorAll("[data-deploy]").forEach((b) => b.onclick = () => deploySheet(W, Number(b.dataset.deploy)));
    drawSitesMap(W);
  }
  // Real OneMap map (street map + land lots, each site outlined in blue) when it can load; the drawn map otherwise.
  let siteFocus = null; // the site the map is zoomed to, kept while the screen repaints
  function sitesMap(W) {
    if (!window.SaksiMap?.usable() || !W.sites.length) return drawnSites(W);
    const pick = (id, label) => `<button class="tm-map-chip" data-focus="${id}">${label}</button>`;
    return `<div class="card tm-map"><div class="tm-map-live" id="sitesMap" role="img" aria-label="${t("tm_sites")}"></div>
      ${W.sites.length > 1 ? `<div class="tm-map-pick">${W.sites.map((s) => pick(s.id, esc(s.name))).join("")}</div>` : ""}</div>`;
  }
  function drawSitesMap(W) {
    if (!document.getElementById("sitesMap")) return;
    if (siteFocus != null && !W.sites.some((s) => String(s.id) === String(siteFocus))) siteFocus = null;
    // One site at a time: sites can be across the island, and OneMap's tiles stop at zoom 11 (too close to fit them all on a phone)
    if (siteFocus == null) siteFocus = W.sites[0].id;
    const list = W.sites.map((s) => ({ id: s.id, name: esc(s.name), lat: s.lat, lng: s.lng, radius_m: s.radius_m,
      boundary: s.shape === "polygon" ? s.boundary : null,
      pins: s.passes.filter((p) => p.date === W.today).map((p) => esc(first(W.workers.find((w) => w.id === p.worker_id)?.name))) }));
    const fallback = () => { const el = document.getElementById("sitesMap")?.closest(".tm-map"); if (el) el.outerHTML = drawnSites(W); };
    const m = SaksiMap.sites("sitesMap", { sites: list, focus: siteFocus, onFail: fallback });
    if (!m) return fallback();
    const mark = () => document.querySelectorAll("[data-focus]").forEach((b) => b.classList.toggle("on", b.dataset.focus === String(siteFocus)));
    mark();
    document.querySelectorAll("[data-focus]").forEach((b) => b.onclick = () => {
      siteFocus = b.dataset.focus; m.show(siteFocus); mark();
    });
  }
  function drawnSites(W) {
    const pos = W.sites.map((s, i) => ({ s, x: 70 + i * 160, y: 80 }));
    return `<div class="card tm-map"><svg viewBox="0 0 300 160" role="img" aria-label="${t("tm_sites")}">
      <rect width="300" height="160" fill="#EEF0EE"/><path d="M0 120 C80 104 160 140 300 112" stroke="#BFD7E8" stroke-width="14" fill="none"/><path d="M0 30 L300 40 M120 0 L132 160" stroke="#fff" stroke-width="9"/>
      ${pos.map(({ s, x, y }, i) => `<circle cx="${x}" cy="${y}" r="${Math.min(42, 14 + s.radius_m / 12)}" fill="${i ? "rgba(255,106,43,.12)" : "rgba(11,107,80,.10)"}" stroke="${i ? "#C2362B" : "#0B6B50"}" stroke-width="1.6" stroke-dasharray="4 3"/>
        <text x="${x}" y="${y - Math.min(42, 14 + s.radius_m / 12) - 5}" text-anchor="middle" font-size="8" fill="${i ? "#B3541E" : "#0B6B50"}">${esc(s.name)}</text>
        ${s.passes.filter((p) => p.date === W.today).map((p) => `<circle cx="${x}" cy="${y}" r="5" fill="#1F6FA8" stroke="#fff" stroke-width="2"/><text x="${x + 8}" y="${y + 3}" font-size="7.5" fill="#2D3B37">${esc(first(W.workers.find((w) => w.id === p.worker_id)?.name))}</text>`).join("")}`).join("")}
      </svg><p class="tiny muted">${t("map_drawn")} · ${t("tm_map_note")}</p></div>`;
  }
  // Add / edit a work site: a circle (centre + radius) or a drawn boundary (tap the map to add corners).
  const M_PER_PX = 2; // the editor map shows 600 m x 440 m around the centre
  function siteEditor(site, W) {
    const s = site ? JSON.parse(JSON.stringify(site)) : { name: "", lat: "", lng: "", radius_m: 150, shape: "circle", boundary: [], workers: [] };
    s.boundary = Array.isArray(s.boundary) ? s.boundary : []; // a circle site has none (null broke the edit screen)
    const ref = W.sites[0];
    // The real map (OneMap): tap where the site is. The latitude/longitude boxes are only for when it can't load.
    let real = !!window.SaksiMap?.usable(), live = null;
    S().main.innerHTML = `
      <div class="ob-head"><button class="ob-back" id="back" aria-label="${t("back")}">‹</button><div><h2>${t(site ? "tm_edit_site" : "tm_add_site")}</h2></div><button type="button" class="tm-info-btn" id="bHelp" aria-label="${t("tm_bnd_help_title")}">i</button></div>
      <div class="tm-seg"><button data-sh="circle">${t("tm_circle")}</button><button data-sh="polygon">${t("tm_draw")}</button></div>
      <div class="card tm-map" id="emap"></div>
      <div id="radRow" class="row small"><b>${t("tm_radius")}</b><input type="range" id="rad" min="50" max="500" step="10" value="${s.radius_m}" style="flex:1"><b id="radV">${s.radius_m} m</b></div>
      <p class="tiny" id="polyHint" hidden>${t("tm_draw_hint")} <button type="button" class="link-btn" id="undo">${t("tm_undo")}</button> · <button type="button" class="link-btn" id="clr">${t("tm_clear")}</button></p>
      <form class="stack ob-form" id="f" novalidate>
        <label>${t("tm_site_name")}<input id="nm" value="${esc(s.name)}" placeholder="Punggol grass cutting"></label>
        <label>${t("tm_site_address")}<input id="addr" value="${esc(s.address && !/^-?[\d.]+, -?[\d.]+$/.test(s.address) ? s.address : "")}" placeholder="Sentul Crescent, by Punggol Waterway" maxlength="120"></label>
        <div class="row" id="llRow" style="gap:10px" ${real ? "hidden" : ""}><label style="flex:1">${t("tm_lat")}<input id="lat" inputmode="decimal" value="${s.lat}" placeholder="1.4103"></label>
          <label style="flex:1">${t("tm_lng")}<input id="lng" inputmode="decimal" value="${s.lng}" placeholder="103.9026"></label></div>
        <p class="tiny" id="noMap" ${real ? "hidden" : ""}>${t("tm_no_map")} <button type="button" class="link-btn" id="useRef">${t("tm_use_site", { site: esc(ref.name) })}</button></p>
        <p class="tiny muted">${t("tm_site_groups_note")}</p>
      </form>
      <div class="ob-foot sticky"><button class="btn primary" id="save">${t("tm_save_site")}</button></div>`;
    $(".tabbar").hidden = true; window.scrollTo(0, 0);
    const num = (v) => (v === "" || v == null || !isFinite(Number(v)) ? null : Number(v));
    const setCentre = (la, ln) => { $("#lat").value = la; $("#lng").value = ln; };
    // Polygon on the real map: the centre (saved with the site) is the middle of the corners.
    const middle = () => { if (!s.boundary.length) return;
      setCentre(+(s.boundary.reduce((a, p) => a + p[0], 0) / s.boundary.length).toFixed(6), +(s.boundary.reduce((a, p) => a + p[1], 0) / s.boundary.length).toFixed(6)); };
    const hint = () => (s.shape === "polygon" ? "" : t("tm_tap_centre")); // the polygon hint (with Undo) is under the map already
    const toDrawn = () => { // the real map failed: back to the drawn map and the number boxes
      real = false; live = null; $("#llRow").hidden = false; $("#noMap").hidden = false; drawMap();
    };
    const drawMap = (how) => {
      if (real) return drawReal(how);
      drawn();
    };
    const drawReal = (how) => {
      if (!live) {
        $("#emap").innerHTML = `<div class="tm-map-live" id="emapLive" role="application" aria-label="${t("tm_sites")}"></div>
          <div class="row tm-map-tools"><p class="tiny muted" id="mapHint"></p><button type="button" class="tm-map-chip" id="here">${t("tm_my_location")}</button></div>`;
        live = SaksiMap.editor("emapLive", { onFail: toDrawn, onTap: (la, ln) => {
          if (s.shape === "polygon") { s.boundary.push([la, ln]); middle(); } else setCentre(la, ln);
          drawMap("tap");
        } });
        if (!live) return toDrawn();
        $("#here").onclick = () => {
          const btn = $("#here");
          // Blocked or unsupported (often an app's built-in browser, or location turned off): say so, with what to do.
          const fail = (code) => { btn.disabled = false; btn.textContent = t("tm_my_location");
            S().toast(t(code === 1 ? "tm_loc_blocked" : !window.isSecureContext || !navigator.geolocation ? "tm_loc_unsupported" : "tm_no_location"), 6000); };
          if (!navigator.geolocation || !window.isSecureContext) return fail(0);
          btn.disabled = true; btn.textContent = t("tm_loc_finding");
          navigator.geolocation.getCurrentPosition((p) => {
            btn.disabled = false; btn.textContent = t("tm_my_location");
            const la = +p.coords.latitude.toFixed(6), ln = +p.coords.longitude.toFixed(6);
            if (s.shape === "polygon") { live.goTo(la, ln); S().toast(t("tm_loc_draw_here")); } // corners come from taps
            else { setCentre(la, ln); drawMap("fit"); live.goTo(la, ln); }
          }, (err) => fail(err.code), { enableHighAccuracy: true, timeout: 15000, maximumAge: 30000 });
        };
        how = "fit";
      }
      $("#mapHint").textContent = hint();
      live.draw({ lat: num($("#lat").value), lng: num($("#lng").value), radius_m: s.radius_m, shape: s.shape, boundary: s.boundary,
        name: esc($("#nm")?.value || s.name || "") }, how);
    };
    const drawn = () => {
      const r = s.radius_m / M_PER_PX, pts = s.boundary.map(([la, ln]) => toXY(la, ln));
      $("#emap").innerHTML = `<svg viewBox="0 0 300 220" id="esvg"><rect width="300" height="220" fill="#EEF0EE"/><path d="M0 170 C80 150 150 190 300 160" stroke="#BFD7E8" stroke-width="14" fill="none"/><path d="M0 40 L300 52 M90 0 L104 220" stroke="#fff" stroke-width="9"/>
        ${s.shape === "circle" ? `<circle cx="150" cy="110" r="${Math.min(r, 140)}" fill="rgba(255,106,43,.12)" stroke="#C2362B" stroke-width="1.6" stroke-dasharray="5 4"/>`
          : `<polygon points="${pts.map((p) => p.join(",")).join(" ")}" fill="rgba(255,106,43,.12)" stroke="#C2362B" stroke-width="1.6"/>${pts.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="4" fill="#C2362B"/>`).join("")}`}
        <circle cx="150" cy="110" r="5" fill="#C2362B" stroke="#fff" stroke-width="2"/>
        <text x="150" y="${Math.max(12, 110 - Math.min(r, 140) - 6)}" text-anchor="middle" font-size="9" fill="#B3541E">${esc($("#nm")?.value || s.name || "")}</text></svg>
        <p class="tiny muted">${t("map_drawn")}</p>`;
      $("#esvg").onclick = (e) => {
        if (s.shape !== "polygon") return;
        const b = e.currentTarget.getBoundingClientRect(), x = (e.clientX - b.left) * 300 / b.width, y = (e.clientY - b.top) * 220 / b.height;
        if (!centre()) return S().toast(t("tm_need_centre"));
        s.boundary.push(fromXY(x, y)); drawMap();
      };
    };
    const centre = () => { const la = Number($("#lat").value), ln = Number($("#lng").value); return la && ln ? { la, ln } : null; };
    const toXY = (la, ln) => { const c = centre() || { la: Number(s.lat), ln: Number(s.lng) }; return [150 + (ln - c.ln) * 111320 * Math.cos(c.la * Math.PI / 180) / M_PER_PX, 110 - (la - c.la) * 110540 / M_PER_PX]; };
    const fromXY = (x, y) => { const c = centre(); return [+(c.la - (y - 110) * M_PER_PX / 110540).toFixed(6), +(c.ln + (x - 150) * M_PER_PX / (111320 * Math.cos(c.la * Math.PI / 180))).toFixed(6)]; };
    const setShape = (sh) => {
      s.shape = sh; document.querySelectorAll("[data-sh]").forEach((b) => b.classList.toggle("on", b.dataset.sh === sh));
      $("#radRow").hidden = sh !== "circle"; $("#polyHint").hidden = sh !== "polygon"; drawMap();
    };
    document.querySelectorAll("[data-sh]").forEach((b) => b.onclick = () => setShape(b.dataset.sh));
    $("#rad").oninput = () => { s.radius_m = Number($("#rad").value); $("#radV").textContent = `${s.radius_m} m`; drawMap(); };
    $("#undo").onclick = () => { s.boundary.pop(); if (real) middle(); drawMap(); };
    $("#clr").onclick = () => { s.boundary = []; drawMap(); };
    $("#bHelp").onclick = boundaryHelp;
    $("#nm").oninput = drawMap;
    $("#useRef").onclick = () => { $("#lat").value = ref.lat; $("#lng").value = ref.lng; drawMap(); };
    ["#lat", "#lng"].forEach((k) => ($(k).oninput = () => drawMap()));
    $("#back").onclick = () => S().route();
    // Go / Return on the phone keyboard sent the form and reloaded the page, cutting off a save under way.
    $("#f").onsubmit = (e) => { e.preventDefault(); $("#save").click(); };
    $("#save").onclick = async () => {
      const name = $("#nm").value.trim(), c = centre();
      $("#nm").classList.toggle("bad", !name);
      const okLL = c && Math.abs(c.la - 1.35) < 0.3 && Math.abs(c.ln - 103.82) < 0.4; // inside Singapore
      $("#lat").classList.toggle("bad", !okLL); $("#lng").classList.toggle("bad", !okLL);
      if (!name || !okLL) return S().toast(t(!name ? "tm_need_name" : real ? "tm_need_tap" : "tm_need_sg"));
      if (s.shape === "polygon" && s.boundary.length < 3) return S().toast(t("tm_need_3"));
      const data = { name, address: $("#addr").value.trim() || null, lot: s.lot || null, area: s.area || null, lat: c.la, lng: c.ln, shape: s.shape, radius_m: s.radius_m, boundary: s.shape === "polygon" ? s.boundary : null };
      if ($("#save").disabled) return; // one save at a time (a second tap made a second site)
      $("#save").disabled = true; $("#save").innerHTML = `<div class="spinner"></div>`;
      try { await saveSiteSafely(site, data, W); S().toast(t("tm_site_saved", { site: name })); S().route(); }
      catch (e) { S().toast(S().errText(e)); $("#save").disabled = false; $("#save").textContent = t("tm_save_site"); }
    };
    setShape(s.shape);
  }
  // iPhone Safari sometimes loses the server's answer ("Load failed") after the site was already saved.
  // Then look before trying again: a new site that is now on the list was saved; otherwise send it once more.
  async function saveSiteSafely(site, data, W) {
    try { return await API.teamSaveSite(site?.id, data); }
    catch (e) {
      if (e.code !== "unreachable" && e.code !== "timeout") throw e;
      if (!site) {
        const before = new Set(W.sites.map((x) => x.id));
        const now = await API.teamSites().catch(() => null);
        if (!now) throw e; // still no answer: say so, and send nothing twice
        const made = now?.sites.find((x) => !before.has(x.id) && x.name === data.name);
        if (made) return made;
      }
      return API.teamSaveSite(site?.id, data); // editing a site is safe to send twice
    }
  }
  // The "i" on the site editor: a short moving demo of drawing a boundary, then removing corners.
  function boundaryHelp() {
    const P = [[62, 46], [228, 34], [250, 148], [86, 168]];
    const demo = (id, btn) => `<svg viewBox="0 0 300 200" class="tm-demo" id="${id}"><rect width="300" height="200" rx="10" fill="#EEF0EE"/>
      <path d="M0 150 C80 132 150 172 300 140" stroke="#BFD7E8" stroke-width="12" fill="none"/><path d="M0 92 L300 100 M150 0 L160 200" stroke="#fff" stroke-width="8"/>
      <g class="shape"></g>${btn ? `<g class="btn"><rect x="206" y="168" width="84" height="24" rx="12"/><text x="248" y="184" text-anchor="middle">${esc(btn)}</text></g>` : ""}
      <g class="finger"><circle r="13" class="ring"/><circle r="6" class="dot"/></g></svg>`;
    S().sheet(`<h2>${t("tm_bnd_help_title")}</h2>
      <h3 class="tm-help-h">1. ${t("tm_help_draw_h")}</h3>
      ${demo("hDraw")}
      <ol class="tm-help-steps small"><li>${t("tm_help_draw_1", { draw: `<b>${t("tm_draw")}</b>` })}</li><li>${t("tm_help_draw_2")}</li><li>${t("tm_help_draw_3", { save: `<b>${t("tm_save_site")}</b>` })}</li></ol>
      <h3 class="tm-help-h">2. ${t("tm_help_undo_h")}</h3>
      ${demo("hUndo", t("tm_undo"))}
      <ol class="tm-help-steps small"><li>${t("tm_help_undo_1", { undo: `<b>${t("tm_undo")}</b>` })}</li><li>${t("tm_help_undo_2", { clear: `<b>${t("tm_clear")}</b>` })}</li></ol>
      <button class="btn primary" id="hOk">${t("tm_help_ok")}</button>`, (el, close) => {
      $("#hOk", el).onclick = close;
      const paint = (svg, n, closed, finger, press) => {
        const pts = P.slice(0, n);
        svg.querySelector(".shape").innerHTML = (n >= 2 ? `<polyline points="${(closed ? [...pts, pts[0]] : pts).map((p) => p.join(",")).join(" ")}" fill="${closed ? "rgba(255,106,43,.16)" : "none"}" stroke="#C2362B" stroke-width="2"/>` : "")
          + pts.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="6" fill="#C2362B" stroke="#fff" stroke-width="2"/>`).join("");
        const f = svg.querySelector(".finger");
        f.style.opacity = finger ? 1 : 0;
        if (finger) { f.setAttribute("transform", `translate(${finger[0]} ${finger[1]})`); f.classList.remove("tap"); void f.getBBox(); f.classList.add("tap"); }
        svg.querySelector(".btn")?.classList.toggle("on", !!press);
      };
      // draw: tap each corner in turn, the shape closes after 3+; remove: Undo takes away the last corner each time
      const draw = [[0, 0, P[0]], [1, 0, P[1]], [2, 0, P[2]], [3, 1, P[3]], [4, 1, null], [4, 1, null], [0, 0, null]];
      const undo = [[4, 1, null], [4, 1, [248, 180], 1], [3, 1, null], [3, 1, [248, 180], 1], [2, 0, null], [2, 0, [248, 180], 1], [1, 0, null], [1, 0, null]];
      let i = 0;
      const tick = () => {
        if (!el.isConnected) return clearInterval(timer);
        const a = draw[i % draw.length];
        paint($("#hDraw", el), a[2] ? a[0] + 1 : a[0], a[2] ? a[0] + 1 >= 3 : a[1], a[2]);
        const b = undo[i % undo.length];
        paint($("#hUndo", el), b[0], b[1], b[2], b[3]);
        i++;
      };
      const timer = setInterval(tick, 900); tick();
    });
  }
  // Site Manager: deploy a Site Supervisor to a site; their whole group of workers goes with them.
  function deploySheet(W, siteId, supId) {
    const sups = (W.supervisors || []).filter((x) => x.grp);
    if (!sups.length) return S().toast(t("tm_no_sup_groups"));
    S().sheet(`<h2>${t("tm_deploy_title")}</h2>
      <label class="small"><b>${t("role_manager")}</b><select id="ds2" class="tm-in">${sups.map((x) => `<option value="${x.id}" ${x.id === supId ? "selected" : ""}>${esc(x.name)} · ${esc(x.grp)}</option>`).join("")}</select></label>
      <label class="small"><b>${t("tm_site")}</b><select id="dsite" class="tm-in">${W.sites.map((x) => `<option value="${x.id}" ${x.id === siteId ? "selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>
      <div class="tm-amber" id="dnote2"></div>
      <button class="btn primary" id="dGo">${t("tm_deploy_btn")}</button>`, (el, close) => {
      const cur = () => ({ sup: sups.find((x) => String(x.id) === $("#ds2", el).value), site: W.sites.find((x) => String(x.id) === $("#dsite", el).value) });
      const upd = () => { const c = cur(); $("#dnote2", el).innerHTML = t("tm_deploy_note", { name: esc(first(c.sup.name)), n: c.sup.workers, group: esc(c.sup.grp), site: esc(c.site.name) }); };
      $("#ds2", el).onchange = upd; $("#dsite", el).onchange = upd; upd();
      $("#dGo", el).onclick = async () => {
        const c = cur();
        $("#dGo", el).innerHTML = `<div class="spinner"></div>`;
        try { const r = await API.teamDeploy(c.sup.id, c.site.id); close(); S().toast(t("tm_deployed", { name: first(c.sup.name), n: r.workers_moved ?? c.sup.workers, site: c.site.name }), 4000); S().route(); }
        catch (e) { S().toast(S().errText(e)); $("#dGo", el).textContent = t("tm_deploy_btn"); }
      };
    });
  }
  function sendForDay(W, siteId) {
    const days = [0, 1, 2, 3].map((i) => { const x = d(W.today + "T12:00"); x.setDate(x.getDate() + i); return x.toISOString().slice(0, 10); });
    S().sheet(`<h2>${t("tm_day_title")}</h2>
      <label class="small"><b>${t("tm_worker")}</b><select id="dw" class="tm-in">${W.workers.map((w) => `<option value="${w.id}">${esc(w.name)}</option>`).join("")}</select></label>
      <label class="small"><b>${t("tm_site")}</b><select id="ds" class="tm-in">${W.sites.map((s) => `<option value="${s.id}" ${s.id === siteId ? "selected" : ""}>${esc(s.name)}</option>`).join("")}</select></label>
      <label class="small"><b>${t("tm_date")}</b><select id="dd" class="tm-in">${days.map((x, i) => `<option value="${x}">${esc(dayLbl(x))}${i ? "" : ` (${t("tm_today_lc")})`}</option>`).join("")}</select></label>
      <div class="tm-amber" id="dn"></div>
      <button class="btn primary" id="go"></button>`, (el, close) => {
      const upd = () => {
        const w = W.workers.find((x) => String(x.id) === $("#dw", el).value), s = W.sites.find((x) => String(x.id) === $("#ds", el).value), today = $("#dd", el).value === W.today;
        $("#dn", el).innerHTML = t(today ? "tm_day_note_today" : "tm_day_note", { name: esc(first(w.name)), site: esc(s.name), date: esc(dayLbl($("#dd", el).value)) });
        $("#go", el).textContent = today ? t("tm_send_today") : t("tm_send_on", { date: dayLbl($("#dd", el).value) });
      };
      ["#dw", "#ds", "#dd"].forEach((k) => ($(k, el).onchange = upd)); upd();
      $("#go", el).onclick = async () => {
        await API.teamDayPass({ worker_id: Number($("#dw", el).value), site_id: Number($("#ds", el).value), date: $("#dd", el).value });
        close(); S().toast(t("tm_day_sent")); S().route();
      };
    });
  }

  // ---------- Site Manager · Overview: every group, its Site Supervisor, site and this month's hours ----------
  const hrs = (h) => `${Math.round(h || 0).toLocaleString()}h`;
  async function team() {
    const h = await head(t("tm_overview"), "", "team");
    const [O, C] = await Promise.all([API.teamOverview(), API.claimsList().catch(() => [])]);
    const groups = O.groups || O.managers.map((m) => ({ ...m, name: m.group || m.name, supervisor: { id: m.id, name: m.name } }));
    paint(`${h}
      ${claimsCard(C)}
      <p class="small muted tm-sub">${t("tm_counts", { m: O.supervisors_total ?? groups.length, g: groups.length, w: O.workers_total })}</p>
      <div class="tm-tiles two">
        <div class="tm-tile"><span class="tiny">${t("tm_on_site_now")}</span><b class="green">${O.on_site} ${t("tm_of")} ${O.workers_total}</b></div>
        <div class="tm-tile"><span class="tiny">${t("tm_red_alerts")}</span><b class="red">${O.red}</b></div>
        <div class="tm-tile"><span class="tiny">${t("tm_open_disputes")}</span><b class="amber">${O.disputes}</b></div>
        <div class="tm-tile"><span class="tiny">${t("tm_hours_month")}</span><b>${hrs(O.hours_month)}</b><span class="tiny">${t("tm_ot_of", { h: hrs(O.ot_month) })}</span></div>
      </div>
      ${O.open_dispute ? `<div class="card tm-need row"><span class="tm-site-ic warm">⚠</span><div style="flex:1"><b>${t("tm_dispute_needs")}</b><div class="tiny">${esc(O.open_dispute.worker_name)} · ${esc(dayLbl(O.open_dispute.date))}</div></div>
        <button class="btn primary sm" data-go="#dispute?${O.open_dispute.id}">${t("tm_review")}</button></div>` : ""}
      ${O.ungrouped ? `<div class="card tm-need row"><span class="tm-site-ic warm">!</span><div style="flex:1"><b>${t("tm_ungrouped", { n: O.ungrouped })}</b></div><button class="btn white sm" data-go="#groups">${t("tm_tab_groups")}</button></div>` : ""}
      ${groups.map((m) => `<div class="card tm-mgr" data-g="${m.id}" data-gn="${esc(m.name)}"><div class="row">${avatar({ id: m.supervisor?.id || m.id, name: m.supervisor?.name || m.name })}<div style="flex:1"><b>${esc(m.name)} · ${esc(m.supervisor?.name || t("tm_no_supervisor"))}</b><div class="tiny">${esc(m.site || "—")} · ${t(m.workers === 1 ? "tm_n_workers_1" : "tm_n_workers", { n: m.workers })}</div></div><span class="muted">→</span></div>
        <div class="row" style="gap:6px;margin:8px 0">${m.red || m.amber ? `${m.red ? `<span class="tag red">${t("tm_n_red", { n: m.red })}</span>` : ""}${m.amber ? `<span class="tag amber">${t("tm_n_amber", { n: m.amber })}</span>` : ""}` : `<span class="tag green">${t("tm_no_alerts_tag")}</span>`}</div>
        <div class="tm-stats">${[["on_site", "tm_st_on_site"], ["to_confirm", "tm_to_confirm"], ["no_reply", "tm_no_reply"], ["disputes", "tm_disputes"]].map(([k, l]) => `<div><b class="${k === "on_site" ? "green" : k === "to_confirm" && m[k] ? "amber" : k === "disputes" && m[k] ? "red" : ""}">${m[k]}</b><span class="tiny">${t(l)}</span></div>`).join("")}</div>
        ${m.hours_month != null ? `<p class="tiny muted" style="margin-top:6px">${t("tm_month_line", { h: hrs(m.hours_month), ot: hrs(m.ot_month) })}</p>` : ""}
      </div>`).join("")}`);
    bindClaims(team);
    // A group card opens that group's Today's check-ins (the Site Supervisor's screens, for this group only).
    document.querySelectorAll(".tm-mgr").forEach((c) => c.onclick = () => {
      localStorage.setItem("saksi.teamView", "manager");
      localStorage.setItem("saksi.teamGroup", c.dataset.g); localStorage.setItem("saksi.teamGroupName", c.dataset.gn);
      location.hash = "#live";
    });
  }

  // ---------- Site Supervisor · My group (read only: only the Site Manager moves workers or changes sites) ----------
  async function group() {
    const h = await head(t("tm_my_group"), "", "group");
    const [G, SF] = await Promise.all([API.teamGroups(), API.teamSafety(S().lang).catch(() => null)]);
    const sf = new Map((SF?.workers || []).map((x) => [x.id, x]));
    const sfTag = (x) => x ? `<span class="tag ${x.count >= x.total ? "green" : "amber"}">🦺 ${x.count}/${x.total}</span>` : "";
    paint(`${h}${G.groups.length ? G.groups.map((g) => `
      <div class="card"><div class="row"><span class="tm-site-ic">${ICON.team}</span><div style="flex:1"><b>${esc(g.name)}</b><div class="tiny">${esc(g.site?.name || "—")}${g.site?.address ? ` · ${esc(g.site.address)}` : ""}</div></div><span class="tag green">${t(g.size === 1 ? "tm_n_workers_1" : "tm_n_workers", { n: g.size })}</span></div></div>
      <div class="card tm-gl">${g.workers.map((w) => `<button class="tm-gw sf-row" data-sf="${w.id}">${avatar(w)}<div style="flex:1;min-width:0"><b>${esc(w.name)}</b><div class="tiny">${esc(w.employee_no || "")}${w.trade ? ` · ${esc(w.trade)}` : ""}</div></div>${sfTag(sf.get(w.id))}</button>`).join("")}</div>`).join("")
      : `<div class="empty"><p class="muted">${t("tm_no_group")}</p></div>`}
      ${SF ? `<p class="tiny muted">🦺 ${t("tm_safety_note")}</p>` : ""}
      <p class="tiny muted">${t("tm_group_note")}</p>`);
    document.querySelectorAll("[data-sf]").forEach((b) => b.onclick = () => { const x = sf.get(Number(b.dataset.sf)); if (x) safetySheet(x, SF.lessons); });
  }

  // ---------- Site Manager · Groups: who is in which group, its Site Supervisor and site; move a worker ----------
  async function groups() {
    const h = await head(t("tm_groups"), t("tm_groups_sub"), "groups");
    const G = await API.teamGroups();
    const size = G.group_size || 10;
    const wcard = (w) => `<button class="tm-chip-w" data-mv="${w.id}">${esc(w.name)}</button>`;
    paint(`${h}
      ${G.unassigned.length ? `<div class="card tm-alert amber"><b>${t("tm_ungrouped", { n: G.unassigned.length })}</b><div class="tm-chips-w">${G.unassigned.map(wcard).join("")}</div></div>` : ""}
      ${G.groups.map((g) => `<div class="card tm-grp-card">
        <div class="row"><div style="flex:1"><b>${esc(g.name)}</b><div class="tiny">${t("role_manager")}: <b>${esc(g.supervisor?.name || t("tm_no_supervisor"))}</b>${g.supervisor?.employee_no ? ` (${esc(g.supervisor.employee_no)})` : ""}<br>${t("tm_site")}: ${esc(g.site?.name || "—")}</div></div>
          <span class="tag ${g.size === size ? "green" : "amber"}">${g.size}/${size}</span></div>
        <div class="tm-chips-w">${g.workers.map(wcard).join("") || `<span class="tiny muted">${t("tm_no_workers")}</span>`}</div>
        <div class="row" style="gap:8px;flex-wrap:wrap">${g.supervisor ? `<button class="btn primary sm" data-dep="${g.supervisor.id}" data-site="${g.site?.id || ""}">${t("tm_deploy_btn_short")}</button>` : ""}<button class="btn white sm" data-as="${g.id}">${t("tm_assign_sup_btn")}</button><button class="btn white sm tm-edit" data-eg="${g.id}">${t("tm_edit")}</button></div></div>`).join("")}
      <div class="tm-two"><button class="btn white sm" id="addGroup">+ ${t("tm_add_group")}</button><button class="btn white sm" id="addSup">+ ${t("tm_add_supervisor")}</button></div>
      <p class="tiny muted">${t("tm_move_hint")}</p>`);
    $("#tmAct").innerHTML = "";
    const all = [...G.unassigned, ...G.groups.flatMap((g) => g.workers.map((w) => ({ ...w, group: g })))];
    document.querySelectorAll("[data-mv]").forEach((b) => b.onclick = () => assignSheet(all.find((w) => String(w.id) === b.dataset.mv), G));
    document.querySelectorAll("[data-eg]").forEach((b) => b.onclick = () => groupSheet(G.groups.find((g) => String(g.id) === b.dataset.eg), G));
    document.querySelectorAll("[data-as]").forEach((b) => b.onclick = () => supAssignSheet(G.groups.find((g) => String(g.id) === b.dataset.as), G));
    $("#addGroup").onclick = () => groupSheet(null, G);
    document.querySelectorAll("[data-dep]").forEach((b) => b.onclick = async () => deploySheet(await API.teamSites(), Number(b.dataset.site) || null, Number(b.dataset.dep)));
    $("#addSup").onclick = () => supervisorSheet();
  }
  // Assign a worker: into a group, to a Site Supervisor (their group; the smallest if they run several),
  // or out of every group. The worker's past record stays as it is.
  function assignSheet(w, G, after) {
    if (!w) return;
    const size = G.group_size || 10;
    const others = G.groups.filter((g) => g.id !== w.group?.id);
    const sups = G.supervisors.filter((s) => s.groups.length && !(s.groups.length === 1 && s.groups[0] === w.group?.id));
    let mode = "group";
    S().sheet(`<h2>${t("tm_assign_title", { name: esc(first(w.name)) })}</h2>
      <p class="tiny">${esc(w.name)}${w.employee_no ? ` · ${esc(w.employee_no)}` : ""} · ${w.group ? t("tm_now_in", { group: esc(w.group.name) }) : t("tm_in_no_group")}</p>
      ${sups.length ? `<div class="tm-seg" id="am"><button data-m="group" class="on">${t("tm_assign_by_group")}</button><button data-m="sup">${t("tm_assign_by_sup")}</button></div>` : ""}
      <label class="small" id="amG"><b>${t("tm_move_to")}</b><select id="mg" class="tm-in">${others.map((g) => `<option value="${g.id}">${esc(g.name)} · ${esc(g.supervisor?.name || "—")} · ${esc(g.site?.name || "—")} (${g.size}/${size})</option>`).join("")}${w.group ? `<option value="none">${t("tm_no_group_opt")}</option>` : ""}</select></label>
      <label class="small" id="amS" hidden><b>${t("role_manager")}</b><select id="ms" class="tm-in">${sups.map((s) => `<option value="${s.id}">${esc(s.name)}${s.employee_no ? ` (${esc(s.employee_no)})` : ""}</option>`).join("")}</select></label>
      <div class="tm-amber" id="amNote"></div>
      <button class="btn primary" id="mvGo">${t("tm_move_btn")}</button>`, (el, close) => {
      const gSel = $("#mg", el), sSel = $("#ms", el), note = $("#amNote", el), go = $("#mvGo", el);
      const paint = () => {
        $("#amG", el).hidden = mode !== "group"; $("#amS", el).hidden = mode !== "sup";
        el.querySelectorAll("#am button").forEach((b) => b.classList.toggle("on", b.dataset.m === mode));
        const s = G.supervisors.find((x) => String(x.id) === sSel.value);
        note.textContent = mode === "sup" ? (s && s.groups.length > 1 ? t("tm_assign_sup_many", { name: s.name, n: s.groups.length }) : t("tm_assign_sup_note"))
          : gSel.value === "none" ? t("tm_assign_none_note") : t("tm_move_note");
        go.disabled = mode === "group" ? !gSel.value : !sSel.value;
      };
      $("#am", el)?.addEventListener("click", (e) => { const b = e.target.closest("[data-m]"); if (!b) return; mode = b.dataset.m; paint(); });
      gSel.onchange = paint; sSel.onchange = paint;
      paint();
      go.onclick = async () => {
        const data = mode === "sup" ? { supervisor_id: Number(sSel.value) } : gSel.value === "none" ? { group_id: null } : { group_id: Number(gSel.value) };
        go.innerHTML = `<div class="spinner"></div>`;
        try {
          const r = await API.teamAssignWorker(w.id, data);
          close();
          S().toast(r.group ? t("tm_moved", { name: first(w.name), group: r.group.name }) : t("tm_unassigned_done", { name: first(w.name) }));
          after ? after() : groups();
        } catch (e) { S().toast(S().errText(e)); go.textContent = t("tm_move_btn"); }
      };
    });
  }
  // Give a group its Site Supervisor (or none). Warns when the old one is left with no group, and when the new
  // one's other groups will move to this group's site (a Site Supervisor is at one site).
  function supAssignSheet(g, G) {
    if (!g) return;
    S().sheet(`<h2>${t("tm_assign_sup_title", { group: esc(g.name) })}</h2>
      <label class="small"><b>${t("role_manager")}</b><select id="ss" class="tm-in"><option value="">${t("tm_sup_none_opt")}</option>${G.supervisors.map((s) => `<option value="${s.id}" ${g.supervisor?.id === s.id ? "selected" : ""}>${esc(s.name)}${s.employee_no ? ` (${esc(s.employee_no)})` : ""}</option>`).join("")}</select></label>
      <div class="tm-amber" id="ssNote" hidden></div>
      <button class="btn primary" id="ssGo">${t("tm_save_group")}</button>`, (el, close) => {
      const sel = $("#ss", el), note = $("#ssNote", el), go = $("#ssGo", el);
      const warn = () => {
        const sid = sel.value ? Number(sel.value) : null, lines = [];
        const old = g.supervisor && g.supervisor.id !== sid ? G.supervisors.find((s) => s.id === g.supervisor.id) : null;
        if (old && !old.groups.some((id) => id !== g.id)) lines.push(t("tm_sup_left_alone", { name: esc(old.name) }));
        const nu = sid && sid !== g.supervisor?.id ? G.supervisors.find((s) => s.id === sid) : null;
        if (nu && g.site && nu.site && nu.site.id !== g.site.id && nu.groups.some((id) => id !== g.id)) lines.push(t("tm_sup_moves", { name: esc(nu.name), site: esc(g.site.name) }));
        note.innerHTML = lines.join("<br>"); note.hidden = !lines.length;
      };
      sel.onchange = warn; warn();
      go.onclick = async () => {
        go.innerHTML = `<div class="spinner"></div>`;
        try { await API.teamSaveGroup(g.id, { supervisor_id: sel.value ? Number(sel.value) : null }); close(); S().toast(t("tm_group_saved", { group: g.name })); groups(); }
        catch (e) { S().toast(S().errText(e)); go.textContent = t("tm_save_group"); }
      };
    });
  }
  function groupSheet(g, G) {
    S().sheet(`<h2>${t(g ? "tm_edit_group" : "tm_add_group")}</h2>
      <label class="small"><b>${t("tm_group_name")}</b><input id="gn" class="tm-in" maxlength="40" value="${esc(g?.name || "")}" placeholder="Group F"></label>
      <label class="small"><b>${t("role_manager")}</b><select id="gs" class="tm-in"><option value="">—</option>${G.supervisors.map((s) => `<option value="${s.id}" ${g?.supervisor?.id === s.id ? "selected" : ""}>${esc(s.name)}${s.employee_no ? ` (${esc(s.employee_no)})` : ""}${s.groups.length && !s.groups.includes(g?.id) ? ` · ${t("tm_has_group")}` : ""}</option>`).join("")}</select></label>
      <p class="tiny muted">${t("tm_site")}: <b>${esc(g?.site?.name || "—")}</b>. ${t("tm_group_site_note")}</p>
      <div><div class="small"><b>${t("tm_hours_title")}</b></div>
        <div class="row" style="gap:8px;flex-wrap:wrap">
          <label class="small" style="flex:1">${t("tm_hours_start")}<input type="time" id="hs" class="tm-in" value="${esc(g?.work_start || "")}"></label>
          <label class="small" style="flex:1">${t("tm_hours_end")}<input type="time" id="he" class="tm-in" value="${esc(g?.work_end || "")}"></label>
          <label class="small" style="flex:1">${t("tm_hours_end_sat")}<input type="time" id="hsat" class="tm-in" value="${esc(g?.work_end_sat || "")}"></label>
        </div>
        <p class="tiny muted">${t("tm_hours_default", { start: esc(G.defaults?.start || "08:00"), end: esc(G.defaults?.end || "17:00") })}<br>${t("tm_hours_help", { n: G.defaults?.buffer_min ?? 15 })}</p></div>
      <button class="btn primary" id="gGo">${t("tm_save_group")}</button>`, (el, close) => {
      $("#gGo", el).onclick = async () => {
        const name = $("#gn", el).value.trim();
        if (!name) { $("#gn", el).classList.add("bad"); return; }
        const data = { name, supervisor_id: $("#gs", el).value ? Number($("#gs", el).value) : null,
          work_start: $("#hs", el).value || null, work_end: $("#he", el).value || null, work_end_sat: $("#hsat", el).value || null };
        try { await API.teamSaveGroup(g?.id, data); close(); S().toast(t("tm_group_saved", { group: name })); groups(); }
        catch (e) { S().toast(S().errText(e)); }
      };
    });
  }
  function supervisorSheet() {
    S().sheet(`<h2>${t("tm_add_supervisor")}</h2>
      <label class="small"><b>${t("tm_full_name")}</b><input id="sn" class="tm-in" maxlength="60" autocomplete="off"></label>
      <label class="small"><b>${t("tm_phone")}</b><input id="sp" class="tm-in" inputmode="tel" placeholder="9876 5432" autocomplete="off"></label>
      <p class="tiny muted">${t("tm_sup_note")}</p>
      <button class="btn primary" id="sGo">${t("tm_create_account")}</button>`, (el, close) => {
      $("#sGo", el).onclick = async () => {
        const name = $("#sn", el).value.trim(), phone = $("#sp", el).value.trim();
        $("#sn", el).classList.toggle("bad", !name); $("#sp", el).classList.toggle("bad", !phone);
        if (!name || !phone) return;
        try {
          const r = await API.teamAddSupervisor({ name, phone });
          close();
          S().sheet(`<h2>${t("tm_sup_made", { name: esc(r.name) })}</h2>
            <div class="card sum"><div class="r"><span>${t("tm_company_code")}</span><b>${esc(r.company_code)}</b></div><div class="r"><span>${t("tm_employee_no")}</span><b>${esc(r.employee_no)}</b></div></div>
            <p class="small">${t("tm_sup_signin")}</p><button class="btn primary" id="sOk">${t("ok_got_it")}</button>`, (el2, close2) => { $("#sOk", el2).onclick = () => { close2(); groups(); }; });
        } catch (e) { S().toast(S().errText(e)); }
      };
    });
  }

  // ---------- Boss · Disputes list and review ----------
  async function disputes() {
    const h = await head(t("tm_disputes"), "", "disputes");
    const D = await API.teamDisputes();
    paint(`${h}${D.map((x) => `<div class="card tm-alert ${x.status === "open" ? "amber" : "grey"}" data-go="#dispute?${x.id}">
      <div class="row between"><b>${esc(x.worker_name)} · ${esc(dayLbl(x.date))}</b><span class="tag ${x.status === "open" ? "amber" : "green"}">${t(x.status === "open" ? "tm_open_days" : "tm_decided", { n: x.open_days })}</span></div>
      <p class="tiny">${t("tm_report_by", { name: esc(x.manager_name) })} · ${t("tm_worker_time", { time: x.worker_end })} / ${t("tm_manager_time", { time: x.manager_end })}</p></div>`).join("")
      || `<div class="empty"><p class="muted">${t("tm_no_disputes")}</p></div>`}`);
  }
  async function dispute() {
    const id = (location.hash.split("?")[1] || "").trim();
    const x = await API.teamDispute(id);
    if (!x) { location.hash = "#disputes"; return; }
    const h = await head(`${esc(x.worker_name)} · ${esc(dayLbl(x.date))}`, x.status === "open" ? t("tm_dispute_open", { n: x.open_days }) : t("tm_dispute_done"), "disputes");
    let side = x.decision?.side || null;
    paint(`${h}
      <div class="card tm-say"><div class="tiny cap">${t("tm_manager_lbl", { name: esc(x.manager_name) })}</div><p class="small">${esc(x.manager_report)}</p></div>
      <div class="card tm-say worker"><div class="tiny cap">${t("tm_worker_lbl", { name: esc(first(x.worker_name)) })}</div>${x.worker_reply ? `<p class="small">${esc(x.worker_reply)}</p>` : `<p class="small muted">${t("tm_no_reply")}</p>`}
        ${x.voice.map((v) => `<p class="tiny">${ICON.mic} “${esc(v)}”</p>`).join("")}</div>
      <div class="card sum"><div class="r head"><b>${t("tm_evidence")}</b></div>
        <div class="r"><span>${t("tm_ev_loc")}</span>${x.evidence.on_site === false ? `<span class="tag red">${t("tm_from_site", { km: (x.evidence.checkout_m / 1000).toFixed(1) })}</span>`
          : x.evidence.checkout_m !== "?" ? `<span class="tag green">${t("tm_on_site_m", { m: x.evidence.checkout_m })}</span>` : "—"}</div>
        <div class="r"><span>${t(x.evidence.end_proof === "voice" ? "tm_ev_voice" : "tm_ev_selfie")}</span><span class="row" style="gap:6px">${x.evidence.end_proof === "voice" ? `<span class="tm-voice sm">${ICON.mic}</span>` : x.evidence.end_proof === "selfie" ? `<span class="tm-selfie sm"></span>` : "—"}<b>${x.worker_end}</b></span></div>
        <div class="r"><span>${t("tm_ev_cw")}</span><span class="tag green">${t("tm_cw_confirm", { n: x.evidence.coworkers_yes, of: x.evidence.coworkers_of, time: x.worker_end })}</span></div>
      </div>
      ${x.status === "open" ? `
      <div class="tm-seg big" id="side"><button data-s="worker" class="${side === "worker" ? "on" : ""}">${t("tm_side_worker", { time: x.worker_end })}</button><button data-s="manager" class="${side === "manager" ? "on" : ""}">${t("tm_side_manager", { time: x.manager_end })}</button></div>
      <input class="tm-in" id="dnote" placeholder="${t("tm_note_both")}">
      <button class="btn primary" id="save" ${side ? "" : "disabled"}>${t("tm_save_decision")}</button>`
      : `<div class="tm-green">${t("tm_decision_was", { side: t(x.decision.side === "worker" ? "tm_side_worker" : "tm_side_manager", { time: x.decision.side === "worker" ? x.worker_end : x.manager_end }) })}${x.decision.note ? ` · “${esc(x.decision.note)}”` : ""}</div>`}`);
    $("#side")?.addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; side = b.dataset.s; document.querySelectorAll("#side button").forEach((o) => o.classList.toggle("on", o === b)); $("#save").disabled = false; });
    $("#save")?.addEventListener("click", async () => {
      $("#save").innerHTML = `<div class="spinner"></div>`;
      await API.teamDecide(x.id, { side, note: $("#dnote").value.trim() || null });
      S().toast(t("tm_decision_saved")); dispute();
    });
  }

  // ---------- Caseworker (not designed yet) ----------
  async function cw() {
    const h = await head(t("tm_view_caseworker"), "", null);
    paint(`${h}<div class="empty"><div class="ic">🛡</div><h2>${t("tm_cw_title")}</h2><p class="muted small">${t("tm_cw_body")}</p></div>`);
  }

  // Screens app.js routes to. A worker never sees these.
  const screens = { live, alerts: () => alerts(false), confirm, sites, group, groups, team, balerts: () => alerts(true), disputes, dispute, cw };
  function route(name) {
    if (!isTeam()) { restoreWorkerTabs(); return false; }
    const fn = screens[name] || null;
    const allowed = { manager: ["live", "alerts", "confirm", "group"], boss: ["team", "groups", "balerts", "disputes", "dispute", "sites"], caseworker: ["cw"] }[view()];
    if (!fn || !allowed.includes(name)) { if (location.hash === home()) screens[home().slice(1)](); else location.hash = home(); return true; }
    fn();
    return true;
  }
  return { route, restoreWorkerTabs, isTeam };
})();

// ---------- Mock data for the team screens (GUESS at what Yisan's API returns) ----------
// Times are relative to the demo "today" at 21:05, like the design (Wed 9 Dec · 21:05). Changes stay on this device.
window.TeamMock = (function () {
  const KEY = "saksi.teamMock";
  const addDays = (iso, n) => { const x = new Date(iso + "T12:00"); x.setDate(x.getDate() + n); return x.toISOString().slice(0, 10); };
  function fresh() {
    const D0 = API.today(), D1 = addDays(D0, -1), D2 = addDays(D0, -2), D3 = addDays(D0, -6);
    return {
      day: D0, now: `${D0}T21:05`,
      me: { manager: { name: "Tan Wei Ming", title: "" }, boss: { name: "Lim Hui Ling", title: "" } },
      site: { id: 1, name: "Tuas Block C", radius_m: 300 },
      workers: [
        { id: 4, name: "Karim Hossain", shift_id: 401, start: `${D0}T08:05`, end: null, state: "away", distance_km: 1.2, voice: "Sent to Punggol by supervisor", selfie: true, normal_end: `${D0}T17:05`, ot_month: 41 },
        { id: 3, name: "Rahim Uddin", shift_id: 301, start: `${D0}T08:02`, end: null, state: "on_site", distance_m: 40, voice: "Told to stay until 20:00", selfie: true, normal_end: `${D0}T17:02`, ot_month: 64 },
        { id: 5, name: "Suresh Kumar", shift_id: 501, start: `${D0}T07:58`, end: `${D0}T18:10`, state: "out", worked_min: 552, selfie: true, ot_month: 30 },
        { id: 6, name: "Hossain Mia", shift_id: null, start: null, end: null, state: "not_in", ot_month: 22 },
      ],
      confirm: [
        { shift_id: 402, worker_id: 4, name: "Karim Hossain", start: `${D2}T08:00`, end: `${D2}T19:30`, worked_min: 630, hours_left: 9 },
        { shift_id: 502, worker_id: 5, name: "Suresh Kumar", start: `${D1}T08:10`, end: `${D1}T19:40`, worked_min: 630, hours_left: 22, tag: "tm_tag_worker_added", reason: "battery" },
        { shift_id: 309, worker_id: 3, name: "Rahim Uddin", start: "2026-11-06T08:00", end: "2026-11-06T21:30", worked_min: 750, lapsed: true },
      ],
      alerts: [
        { id: "a1", level: "red", kind: "away", worker_id: 4, worker_name: "Karim Hossain", p: { km: 1.2, site: "Tuas Block C", date: D0, time: "08:05" }, title: "Karim checked in 1.2 km from Tuas Block C", sub: `${D0} 08:05`, action: "open_record" },
        { id: "a2", level: "red", kind: "over12", worker_id: 3, worker_name: "Rahim Uddin", p: { time: "08:02", min: 783 }, title: "Rahim has worked over 12 hours today", sub: "Open since 08:02 · 13h 03m", action: "help_out" },
        { id: "a3", level: "amber", kind: "forgot", worker_id: 3, worker_name: "Rahim Uddin", p: { time: "17:02", h: 4 }, title: "Rahim may have forgotten to check out", sub: "Normal end 17:02 · 4h past", action: "help_out" },
        { id: "a4", level: "amber", kind: "added", worker_id: 5, worker_name: "Suresh Kumar", shift_id: 502, p: { date: D1, time: "19:40", reason: "battery" }, title: "Suresh added his own finish time", sub: `${D1} · 19:40 · phone battery died`, action: "confirm" },
        { id: "a5", level: "amber", kind: "due", worker_id: 4, worker_name: "Karim Hossain", shift_id: 402, p: { date: D2, h: 9 }, title: `Confirm Karim's ${D2} hours`, sub: "9 hours left before 48 h", action: "confirm" },
        { id: "a6", level: "amber", kind: "ot72", worker_id: 3, worker_name: "Rahim Uddin", p: { h: 64 }, title: "Rahim's overtime near 72 h limit", sub: "64h this month", action: "open_worker" },
        { id: "a7", level: "grey", kind: "notin", worker_id: 6, worker_name: "Hossain Mia", p: {}, title: "Hossain hasn't checked in today", sub: "No check-in yet", action: null },
      ],
      sites: [
        { id: 1, name: "Tuas Block C", address: "Tuas South Ave 2", lat: 1.3204, lng: 103.6366, shape: "circle", radius_m: 300, boundary: null, workers: [3, 4, 5, 6], passes: [] },
        { id: 2, name: "Punggol grass cutting", address: "Punggol Way", lat: 1.4103, lng: 103.9026, shape: "circle", radius_m: 150, boundary: null, workers: [], passes: [] },
      ],
      managers: [
        { id: 12, name: "Tan Wei Ming", site: "Tuas Block C", workers: 4 },
        { id: 14, name: "Ahmad Faizal", site: "Jurong Port Road", workers: 1, red: 0, amber: 0, on_site: 1, to_confirm: 0, no_reply: 0, disputes: 0 },
      ],
      ngo_cases: 1,
      disputes: [
        { id: "d1", worker_id: 3, worker_name: "Rahim Uddin", manager_name: "Tan Wei Ming", date: "2026-12-03", opened: addDays(D0, -2), status: "open",
          worker_end: "21:30", manager_end: "18:00", manager_report: "Rahim left at 18:00. The time after was not work.",
          worker_reply: "We had to finish the concrete pour.", voice: ["Supervisor told us to stay until 21:30", "Lorry left at 21:40"],
          evidence: { checkout_m: 60, coworkers_yes: 2, coworkers_of: 3 }, decision: null },
      ],
    };
  }
  const get = () => { try { const s = JSON.parse(localStorage.getItem(KEY)); if (s && s.day === API.today()) return s; } catch { /* new */ } const s = fresh(); put(s); return s; };
  const put = (s) => localStorage.setItem(KEY, JSON.stringify(s));
  const reset = () => localStorage.removeItem(KEY);
  const label = (s, iso) => new Date(iso + "T12:00").toLocaleDateString("en-SG", { weekday: "short", day: "numeric", month: "short" }).replace(",", "");

  function live() {
    const s = get();
    return { now: s.now, site: s.site, workers: s.workers.map((w) => {
      const pass = s.sites.find((x) => x.passes.some((p) => p.worker_id === w.id && p.date === s.day) && !x.workers.includes(w.id));
      const at = w.state === "away" && pass ? { state: "on_site", distance_m: 30, day_pass: pass.name } : {};
      return { ...w, ...at, now: s.now, site: s.site.name };
    }) };
  }
  function alerts(who) {
    const s = get();
    const list = s.alerts.map((a) => ({ ...a, sub: a.sub.replace(/\d{4}-\d{2}-\d{2}/, (x) => x === s.day ? "Today" : label(s, x)), title: a.title.replace(/\d{4}-\d{2}-\d{2}/, (x) => label(s, x)) }));
    // a day pass clears the "away" alert
    const passOk = (a) => !(a.kind === "away" && live().workers.find((w) => w.id === a.worker_id)?.state === "on_site");
    const mine = list.filter(passOk);
    if (who !== "boss") return mine;
    const open = s.disputes.filter((x) => x.status === "open").map((x) => ({ id: "dsp-" + x.id, level: "red", kind: "dispute", worker_id: x.worker_id, worker_name: x.worker_name,
      title: `Open dispute: ${x.worker_name.split(" ")[0]}, ${label(s, x.date)}`, sub: `Report by ${x.manager_name} · worker replied · ${x.evidence.coworkers_yes} co-workers confirmed`, action: "review", dispute_id: x.id, p: { date: x.date, mgr: x.manager_name, n: x.evidence.coworkers_yes } }));
    return [...open, ...mine];
  }
  function summary(who) {
    const s = get();
    return { now: s.now, me: s.me[who === "boss" ? "boss" : "manager"], alert_count: alerts(who).length };
  }
  function toConfirm() { return get().confirm.filter((c) => !c.done); }
  function confirmShift(id) {
    const s = get(); const c = s.confirm.find((x) => String(x.shift_id) === String(id)); if (c) c.done = true;
    s.alerts = s.alerts.filter((a) => String(a.shift_id) !== String(id)); put(s); return { ok: true };
  }
  function report(id, data) {
    const s = get(); const c = s.confirm.find((x) => String(x.shift_id) === String(id));
    if (c) { c.reported = true; c.manager_end = data.manager_end; s.disputes.push({ id: "d" + id, worker_id: c.worker_id, worker_name: c.name, manager_name: s.me.manager.name, date: c.start.slice(0, 10), opened: s.day, status: "open",
      worker_end: c.end.slice(11, 16), manager_end: data.manager_end.slice(11, 16), manager_report: data.report, worker_reply: "(waiting for the worker's reply)", voice: [], evidence: { checkout_m: 0, coworkers_yes: 0, coworkers_of: 0 }, decision: null }); }
    s.alerts = s.alerts.filter((a) => String(a.shift_id) !== String(id)); put(s); return { ok: true };
  }
  function checkout(shiftId, data) {
    const s = get(); const w = s.workers.find((x) => x.shift_id === shiftId); if (!w) return { ok: false };
    w.end = data.end; w.state = "out"; w.worked_min = Math.round((new Date(data.end) - new Date(w.start)) / 60000) - 60; w.end_set_by = "manager"; w.reason = data.reason;
    s.alerts = s.alerts.filter((a) => !(a.worker_id === w.id && ["over12", "forgot", "away"].includes(a.kind)));
    s.confirm.unshift({ shift_id: shiftId, worker_id: w.id, name: w.name, start: w.start, end: data.end, worked_min: w.worked_min, hours_left: 47, tag: "tm_tag_mgr_ended", reason: data.reason });
    put(s); return { ok: true, status: "pending", end_set_by: "manager" };
  }
  function dismiss(id) {
    const s = get();
    if (String(id).startsWith("dsp-")) return { ok: true }; // disputes can't be dismissed, only decided
    s.alerts = s.alerts.filter((a) => a.id !== id); put(s); return { ok: true };
  }
  function sites() { const s = get(); return { today: s.day, sites: s.sites, workers: s.workers.map(({ id, name }) => ({ id, name })) }; }
  function saveSite(id, data) {
    const s = get();
    data = { ...data, address: data.address || `${data.lat.toFixed(4)}, ${data.lng.toFixed(4)}` }; // as the server does
    if (id) Object.assign(s.sites.find((x) => x.id === id), data);
    else s.sites.push({ id: Math.max(...s.sites.map((x) => x.id)) + 1, passes: [], ...data });
    put(s); return { ok: true };
  }
  function dayPass(p) {
    const s = get(); s.sites.forEach((x) => (x.passes = x.passes.filter((q) => !(q.worker_id === p.worker_id && q.date === p.date))));
    s.sites.find((x) => x.id === p.site_id).passes.push({ worker_id: p.worker_id, date: p.date }); put(s); return { ok: true };
  }
  function worker(id) {
    const s = get(); const w = s.workers.find((x) => x.id === id) || {};
    return { site: s.site.name, ot_month: w.ot_month ?? 0, to_confirm: s.confirm.filter((c) => c.worker_id === id && !c.done && !c.lapsed).length };
  }
  function overview() {
    const s = get(), L = live().workers, A = alerts("manager");
    const tan = { ...s.managers[0], red: A.filter((a) => a.level === "red").length, amber: A.filter((a) => a.level === "amber").length,
      on_site: L.filter((w) => w.state === "on_site").length, to_confirm: toConfirm().filter((c) => !c.lapsed).length, no_reply: s.confirm.filter((c) => c.lapsed).length,
      disputes: s.disputes.filter((x) => x.status === "open").length };
    const mgrs = [tan, s.managers[1]];
    const open = s.disputes.find((x) => x.status === "open");
    return { managers: mgrs, workers_total: mgrs.reduce((a, m) => a + m.workers, 0), on_site: mgrs.reduce((a, m) => a + m.on_site, 0),
      red: mgrs.reduce((a, m) => a + m.red, 0), disputes: s.disputes.filter((x) => x.status === "open").length, ngo_cases: s.ngo_cases,
      open_dispute: open ? { id: open.id, worker_name: open.worker_name, date: open.date } : null };
  }
  const daysOpen = (s, x) => Math.max(0, Math.round((new Date(s.day) - new Date(x.opened)) / 864e5));
  function disputes() { const s = get(); return s.disputes.map((x) => ({ ...x, open_days: daysOpen(s, x) })); }
  function disputeOne(id) { const s = get(); const x = s.disputes.find((y) => y.id === id) || s.disputes[0]; return x ? { ...x, open_days: daysOpen(s, x) } : null; }
  function decide(id, data) { const s = get(); const x = s.disputes.find((y) => y.id === id); x.status = "decided"; x.decision = data; put(s); return { ok: true }; }
  return { live, alerts, summary, toConfirm, confirmShift, report, checkout, dismiss, sites, saveSite, dayPass, worker, overview, disputes, dispute: disputeOne, decide, reset };
})();
