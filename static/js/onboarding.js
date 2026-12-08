// Saksi sign-up (Figma 1-6, 3b, 5b) and the PIN lock shown when the app opens.
// Uses the helpers app.js puts on window.Saksi.
window.Onboarding = (function () {
  const S = () => window.Saksi;
  const PIN_TRIES = 5; // GUESS: wrong PINs on the lock screen before it asks for an SMS reset

  // Sign-up answers so far. Kept in sessionStorage so a reload does not lose them.
  const draft = {
    get() { try { return JSON.parse(sessionStorage.getItem("saksi.signup")) || {}; } catch { return {}; } },
    set(v) { sessionStorage.setItem("saksi.signup", JSON.stringify({ ...draft.get(), ...v })); },
    clear() { sessionStorage.removeItem("saksi.signup"); },
  };

  const LANGS = [
    ["bn", "বাংলা", "Bengali"], ["ta", "தமிழ்", "Tamil"], ["my", "မြန်မာ", "Burmese"],
    ["zh", "中文", "Chinese"], ["en", "English", "English"],
  ];

  // ---------- small building blocks ----------
  // English text with the worker's language underneath.
  const bi = (key, vars) => { const { t, l2 } = S(); const b = l2(key, vars); return `${t(key, vars)}${b ? `<span class="bi">${b}</span>` : ""}`; };
  // Button label: "Continue · এগিয়ে যান"
  const btnLabel = (key) => { const { t, l2 } = S(); const b = l2(key); return b ? `${t(key)} · ${b}` : t(key); };
  // Show (or clear) an error right under a field's box, above its hint. key = i18n key, or null to clear.
  function fieldErr(input, key, vars) {
    const box = input.closest(".prefix-input") || input;
    let el = box.nextElementSibling;
    if (!el || !el.classList.contains("field-error")) el = null;
    input.classList.toggle("bad", !!key);
    input.setAttribute("aria-invalid", key ? "true" : "false");
    if (!key) { el?.remove(); return; }
    if (!el) { el = document.createElement("span"); el.className = "field-error"; el.setAttribute("role", "alert"); box.after(el); }
    const { t, l2 } = S(); const b = l2(key, vars);
    el.innerHTML = `${t(key, vars)}${b ? `<span class="bi">${b}</span>` : ""}`;
  }
  const fmtPhone = (p) => `+65 ${p.slice(0, 4)} ${p.slice(4)}`;

  function frame(html, { back, title, titleKey } = {}) {
    const { main, setTab, $ } = S();
    $("#topbar").hidden = true; setTab(null);
    main.innerHTML = `
      ${back !== undefined ? `<div class="ob-head">
        ${back ? `<button class="ob-back" id="obBack" aria-label="${S().t("back")}">‹</button>` : ""}
        <div><h2>${title ?? S().t(titleKey)}</h2>${titleKey && S().l2(titleKey) ? `<div class="bi">${S().l2(titleKey)}</div>` : ""}</div>
      </div>` : ""}
      ${html}`;
    if (back) $("#obBack").onclick = back;
    window.scrollTo(0, 0);
  }

  // Number pad for the SMS code and the PIN. onKey(digit) or onKey("del").
  let keyHandler = null;
  function keypad(onKey) {
    const keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "", "0", "del"];
    const el = document.createElement("div");
    el.className = "keypad";
    el.innerHTML = keys.map((k) => k === "" ? "<span></span>"
      : `<button type="button" data-k="${k}" aria-label="${k === "del" ? "Delete" : k}">${k === "del" ? "⌫" : k}</button>`).join("");
    el.addEventListener("click", (e) => { const b = e.target.closest("button"); if (b && !el.classList.contains("off")) onKey(b.dataset.k); });
    // Typing on a computer keyboard works too.
    if (keyHandler) document.removeEventListener("keydown", keyHandler);
    keyHandler = (e) => {
      if (!document.body.contains(el) || el.classList.contains("off")) return;
      if (/^[0-9]$/.test(e.key)) onKey(e.key);
      else if (e.key === "Backspace") onKey("del");
    };
    document.addEventListener("keydown", keyHandler);
    S().main.appendChild(el);
    return el;
  }

  // Hash a PIN on the phone so it is never stored as plain numbers.
  async function hashPin(phone, pin) {
    const text = `saksi:${phone}:${pin}`;
    if (crypto?.subtle) {
      const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
      return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
    }
    let h = 5381; for (const c of text) h = ((h << 5) + h + c.charCodeAt(0)) >>> 0; // plain-http fallback
    return "d" + h.toString(16);
  }

  // ---------- 1 · Choose language ----------
  function language() {
    const { t, lang, setLang } = S();
    let pick = draft.get().language || (lang !== "en" ? lang : "bn");
    const render = () => {
      frame(`
        <div class="ob-brand"><span class="ob-logo">✓</span> Saksi</div>
        <div>
          <h1>${t("ob_tagline")}</h1>
          ${S().l2("ob_tagline") ? `<div class="bi big">${S().l2("ob_tagline")}</div>` : ""}
          <p class="muted small" style="margin-top:8px">${t("ob_intro")}</p>
        </div>
        <div class="stack" style="gap:8px">
          <div class="tiny"><b>${bi("ob_choose_lang")}</b></div>
          ${LANGS.map(([code, native, en]) => `
            <button type="button" class="lang-opt ${pick === code ? "on" : ""}" data-code="${code}" lang="${code}">
              <span class="native">${native}</span><span class="tiny">${en}</span><span class="radio"></span>
            </button>`).join("")}
        </div>
        <div class="ob-foot">
          <button class="btn primary" id="go">${btnLabel("continue")}</button>
          <p class="tiny" style="text-align:center">${t("ob_voice_any")}</p>
        </div>`);
      document.querySelectorAll(".lang-opt").forEach((b) => b.onclick = async () => {
        pick = b.dataset.code; await setLang(pick); render();
      });
      S().$("#go").onclick = () => { draft.set({ language: pick }); details(); };
    };
    setLang(pick).then(render);
  }

  // ---------- 2 · Your details ----------
  function details() {
    const { t, $, money } = S();
    const d = { hours_per_day: 8, pay_day: 7, days_per_week: 6, ...draft.get() };
    const ord = (n) => n + (n % 10 === 1 && n !== 11 ? "st" : n % 10 === 2 && n !== 12 ? "nd" : n % 10 === 3 && n !== 13 ? "rd" : "th");
    frame(`
      <p class="muted small">${t("ob_details_intro")}</p>
      <form class="card stack ob-form" id="f" novalidate>
        <label>${bi("ob_name")}<input id="name" autocomplete="name" value="${S().esc(d.name || "")}"></label>
        <label>${bi("ob_phone")}
          <div class="prefix-input"><span>🇸🇬 +65</span><input id="phone" inputmode="numeric" autocomplete="tel-national" maxlength="9" placeholder="8123 4567" value="${d.phone ? d.phone.slice(0, 4) + " " + d.phone.slice(4) : ""}"></div>
          <span class="hint">${t("ob_phone_hint")}</span></label>
        <label>${bi("ob_basic")}
          <div class="prefix-input"><span>S$</span><input id="basic" inputmode="decimal" placeholder="1,000" value="${d.basic_monthly ?? ""}"></div>
          <span class="hint">${t("ob_basic_hint")}</span></label>
        <div class="row" style="gap:12px;align-items:flex-start">
          <div style="flex:1"><div class="lbl">${bi("ob_hours")}</div>
            <div class="stepper"><button type="button" id="hMinus" aria-label="Fewer hours">−</button><span id="hVal">${d.hours_per_day} ${t("hours_unit")}</span><button type="button" id="hPlus" aria-label="More hours">+</button></div></div>
          <label style="flex:1">${bi("ob_payday")}
            <select id="payday">${Array.from({ length: 31 }, (_, i) => `<option value="${i + 1}" ${d.pay_day === i + 1 ? "selected" : ""}>${ord(i + 1)}</option>`).join("")}</select>
            <span class="hint">${t("ob_payday_hint")}</span></label>
        </div>
        <div><div class="lbl">${bi("ob_days")}</div>
          <div class="segmented" id="days">${[5, 5.5, 6].map((v) => `<button type="button" data-v="${v}" class="${d.days_per_week === v ? "on" : ""}">${v === 5.5 ? "5½" : v}</button>`).join("")}</div></div>
        <div class="rate-preview" id="rate"></div>
      </form>
      <div class="ob-foot"><button class="btn primary" id="go">${btnLabel("send_code")}</button></div>`,
      { back: language, titleKey: "ob_details_title" });

    const showRate = () => {
      const basic = Number($("#basic").value.replace(/[,$\s]/g, ""));
      // Employment Act: hourly basic rate = 12 x monthly basic / (52 x 44); overtime = 1.5 x hourly.
      // Matches the rules engine in the handover ($1,000 -> $5.24, OT $7.87).
      if (basic > 0) {
        const hourly = (12 * basic) / (52 * 44);
        $("#rate").innerHTML = `ⓘ ${t("ob_rate", { rate: money(hourly), ot: money(hourly * 1.5) })}`;
        $("#rate").hidden = false;
      } else $("#rate").hidden = true;
    };
    $("#basic").addEventListener("input", showRate); showRate();
    $("#f").addEventListener("input", (e) => { if (e.target.matches("input")) fieldErr(e.target, null); });
    // Pay: digits, commas and one dot only, so a minus sign or letters can't be typed.
    $("#basic").addEventListener("input", (e) => {
      let v = e.target.value.replace(/[^\d.,]/g, "");
      const dot = v.indexOf(".");
      if (dot >= 0) v = v.slice(0, dot + 1) + v.slice(dot + 1).replace(/[.,]/g, "").slice(0, 2);
      if (v !== e.target.value) e.target.value = v;
      showRate();
    });
    $("#phone").addEventListener("input", (e) => {
      const digits = e.target.value.replace(/\D/g, "").slice(0, 8);
      e.target.value = digits.length > 4 ? digits.slice(0, 4) + " " + digits.slice(4) : digits;
    });
    const setHours = (n) => { d.hours_per_day = Math.min(12, Math.max(1, n)); $("#hVal").textContent = `${d.hours_per_day} ${t("hours_unit")}`; };
    $("#hMinus").onclick = () => setHours(d.hours_per_day - 1);
    $("#hPlus").onclick = () => setHours(d.hours_per_day + 1);
    $("#days").addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      d.days_per_week = Number(b.dataset.v);
      document.querySelectorAll("#days button").forEach((x) => x.classList.toggle("on", x === b));
    });
    $("#go").onclick = async () => {
      const name = $("#name").value.trim();
      const phone = $("#phone").value.replace(/\D/g, "");
      const basic = Number($("#basic").value.replace(/[,$\s]/g, ""));
      const rawBasic = $("#basic").value.replace(/[,$\s]/g, "");
      const errs = {
        name: !name ? "ob_err_name" : null,
        phone: !phone ? "ob_err_phone_empty" : phone.length !== 8 ? "ob_err_phone_len" : !/^[3689]/.test(phone) ? "ob_err_phone_start" : null,
        basic: !rawBasic ? "ob_err_basic" : /^-/.test(rawBasic) ? "ob_err_basic_neg" : !/^\d+(\.\d{0,2})?$/.test(rawBasic) ? "ob_err_basic_nan"
          : basic <= 0 ? "ob_err_basic_zero" : basic > 20000 ? "ob_err_basic_high" : null, // GUESS: over $20,000/month is almost surely a typo
      };
      Object.entries(errs).forEach(([id, key]) => fieldErr($("#" + id), key));
      const first = Object.keys(errs).find((id) => errs[id]);
      if (first) { $("#" + first).focus(); $("#" + first).scrollIntoView({ block: "center", behavior: "smooth" }); return; }
      draft.set({ name, phone, basic_monthly: basic, hours_per_day: d.hours_per_day, pay_day: Number($("#payday").value), days_per_week: d.days_per_week });
      await sendAndEnterCode("signup");
    };
  }

  // ---------- 3 · SMS code (and 3b · wrong code) ----------
  // mode "signup" goes on to Set PIN; mode "reset" (forgot PIN) goes to Set PIN, then back to the app.
  async function sendAndEnterCode(mode) {
    const { t, toast, errText, $ } = S();
    const phone = draft.get().phone;
    const btn = $("#go"); if (btn) btn.innerHTML = `<div class="spinner"></div>`;
    let sent;
    try { sent = await API.smsSend(phone); }
    catch (e) { if (btn) btn.innerHTML = btnLabel("send_code"); toast(e.code === "offline" ? t("ob_need_internet") : errText(e)); return; }
    code(mode, sent.resend_in ?? 60, sent.tries ?? 3);
  }

  function code(mode, resendIn, triesStart) {
    const { t, toast, errText, $ } = S();
    const phone = draft.get().phone;
    let digits = "", busy = false, timer = null, left = resendIn, tries = triesStart;
    frame(`
      <p class="muted">${t("ob_code_sent", { phone: `<b>${fmtPhone(phone)}</b>` })}</p>
      <div class="code-boxes" id="boxes">${"<span></span>".repeat(6)}</div>
      <div id="msg"></div>
      <div class="row between small" id="links"></div>
      ${API.MOCK ? `<p class="tiny">${t("ob_mock_code", { code: API.MOCK_CODE })}</p>` : ""}`,
      { back: () => { clearInterval(timer); mode === "reset" ? lock() : details(); }, titleKey: "ob_code_title" });
    const pad = keypad(onKey);

    function paint(state) {
      const boxes = $("#boxes").children;
      for (let i = 0; i < 6; i++) {
        boxes[i].textContent = digits[i] || "";
        boxes[i].className = state === "bad" ? "bad" : i === digits.length ? "cur" : digits[i] ? "full" : "";
      }
    }
    function links(wrong) {
      $("#links").innerHTML = wrong
        ? `<button class="link-btn" id="resend" ${left > 0 ? "disabled" : ""}>💬 ${left > 0 ? t("ob_resend_in", { time: fmtTime(left) }) : t("ob_send_new")}</button>
           <button class="link-btn u" id="change">${t("ob_wrong_number")}</button>`
        : `<div class="stack" style="gap:6px"><span class="muted" id="resendWrap">💬 ${left > 0 ? `${t("ob_didnt_get")} ${t("ob_resend_in", { time: `<b>${fmtTime(left)}</b>` })}`
            : `<button class="link-btn" id="resend">${t("ob_didnt_get")} ${t("ob_send_new")}</button>`}</span>
           <button class="link-btn u" id="callMe">${t("ob_call_me")}</button></div>`;
      $("#resend")?.addEventListener("click", resend);
      $("#change")?.addEventListener("click", () => { clearInterval(timer); mode === "reset" ? lock() : details(); });
      $("#callMe")?.addEventListener("click", async () => {
        try { await API.smsCall(phone); toast(t("ob_calling", { phone: fmtPhone(phone) }), 4000); } catch (e) { toast(errText(e)); }
      });
    }
    const fmtTime = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    let wrongShown = false;
    function startTimer() {
      clearInterval(timer);
      timer = setInterval(() => {
        if (!document.body.contains(pad)) return clearInterval(timer);
        left = Math.max(0, left - 1); links(wrongShown);
        if (!left) clearInterval(timer);
      }, 1000);
    }
    async function resend() {
      try {
        const r = await API.smsSend(phone);
        left = r.resend_in ?? 60; tries = r.tries ?? 3; digits = ""; wrongShown = false;
        $("#msg").innerHTML = ""; pad.classList.remove("off"); paint(); links(false); startTimer();
        toast(t("ob_code_resent"));
      } catch (e) { toast(errText(e)); }
    }
    function onKey(k) {
      if (busy) return;
      if (wrongShown && $("#boxes .bad")) { digits = ""; } // typing again clears the red code
      if (k === "del") digits = digits.slice(0, -1);
      else if (digits.length < 6) digits += k;
      paint();
      if (digits.length === 6) verify();
    }
    async function verify() {
      busy = true;
      $("#msg").innerHTML = `<div class="row small muted"><div class="spinner dark"></div>${t("ob_checking")}</div>`;
      try {
        const r = await API.smsVerify(phone, digits);
        clearInterval(timer);
        draft.set({ verify_token: r.verify_token });
        setPin(mode);
      } catch (e) {
        paint("bad"); wrongShown = true;
        if (e.code === "wrong_code") {
          tries = e.data?.tries_left ?? tries - 1;
          $("#msg").innerHTML = alertBox("ob_wrong_code", { n: tries }, tries === 1 ? "ob_try_left" : "ob_tries_left");
        } else if (e.code === "too_many_tries" || e.code === "code_expired") {
          $("#msg").innerHTML = alertBox(e.code === "code_expired" ? "ob_code_expired" : "ob_too_many");
          pad.classList.add("off");
        } else {
          digits = ""; paint(); $("#msg").innerHTML = ""; toast(errText(e));
        }
        links(true);
      }
      busy = false;
    }
    paint(); links(false); startTimer();
  }

  // Red alert box with the English text and the worker's language under it.
  function alertBox(key, vars = {}, extraKey) {
    const { t, l2 } = S();
    const b = l2(key, vars);
    return `<div class="ob-alert"><span>⚠</span><div><b>${t(key, vars)}</b>${extraKey ? " " + t(extraKey, vars) : ""}${b ? `<span class="bi">${b}</span>` : ""}</div></div>`;
  }

  // ---------- 4 · Set PIN · 5 · Confirm PIN (and 5b · don't match) ----------
  function setPin(mode) {
    const { t, $ } = S();
    let pin = "";
    frame(`
      <p class="muted">${t("ob_pin_intro")}</p>
      ${S().l2("ob_pin_intro") ? `<div class="bi">${S().l2("ob_pin_intro")}</div>` : ""}
      <div class="pin-dots" id="dots">${"<span></span>".repeat(4)}</div>`,
      { back: () => (mode === "reset" ? lock() : details()), titleKey: "ob_pin_title" });
    keypad((k) => {
      if (k === "del") pin = pin.slice(0, -1); else if (pin.length < 4) pin += k;
      [...$("#dots").children].forEach((d, i) => d.classList.toggle("full", i < pin.length));
      if (pin.length === 4) setTimeout(() => confirmPin(mode, pin), 150);
    });
  }

  function confirmPin(mode, first) {
    const { t, $ } = S();
    let pin = "", matched = false;
    frame(`
      <p class="muted">${t("ob_confirm_intro")}</p>
      ${S().l2("ob_confirm_intro") ? `<div class="bi">${S().l2("ob_confirm_intro")}</div>` : ""}
      <div class="pin-dots" id="dots">${"<span></span>".repeat(4)}</div>
      <div id="msg"></div>`,
      { back: () => setPin(mode), titleKey: "ob_confirm_title" });
    const pad = keypad(onKey);
    function dots(state) { [...$("#dots").children].forEach((d, i) => { d.className = state || (i < pin.length ? "full" : ""); }); }
    function onKey(k) {
      if (matched) return;
      if ($("#dots .bad")) { pin = ""; $("#msg").innerHTML = ""; }
      if (k === "del") pin = pin.slice(0, -1); else if (pin.length < 4) pin += k;
      dots();
      if (pin.length === 4) {
        if (pin === first) {
          matched = true; dots("ok"); pad.remove();
          $("#msg").innerHTML = `
            <p class="pin-ok">✓ ${t("ob_pin_match")}${S().l2("ob_pin_match") ? ` · ${S().l2("ob_pin_match")}` : ""}</p>
            <div class="card row small" style="align-items:flex-start"><span>🔒</span><span>${t("ob_pin_secret")}</span></div>
            <div class="ob-foot"><button class="btn primary" id="go">${btnLabel("continue")}</button></div>`;
          $("#go").onclick = () => pinDone(mode, pin);
        } else {
          dots("bad");
          $("#msg").innerHTML = alertBox("ob_pin_mismatch") + `<button class="link-btn u center" id="over">${t("ob_start_over_pin")}</button>`;
          $("#over").onclick = () => setPin(mode);
        }
      }
    }
  }

  async function pinDone(mode, pin) {
    const { store, toast, errText, $ } = S();
    const d = draft.get();
    if (mode === "reset") {
      $("#go").innerHTML = `<div class="spinner"></div>`;
      try { await API.pinReset(d.verify_token, pin); }
      catch (e) { toast(errText(e)); $("#go").innerHTML = btnLabel("continue"); return; }
      const p = store.get("profile");
      store.set("profile", { ...p, pin_hash: await hashPin(p.phone, pin) });
      draft.clear(); store.set("pinFails", 0);
      sessionStorage.setItem("saksi.unlocked", "1");
      S().toast(S().t("ob_pin_changed")); S().route();
      return;
    }
    draft.set({ pin_hash: await hashPin(d.phone, pin) });
    before(pin);
  }

  // ---------- 6 · Before you start ----------
  function before(pin) {
    const { t, $, store, toast, errText } = S();
    let company = draft.get().uses_company ?? null;
    frame(`
      <h2 style="font-size:22px">${t("ob_belongs")}</h2>
      ${S().l2("ob_belongs") ? `<div class="bi" style="margin-top:-8px">${S().l2("ob_belongs")}</div>` : ""}
      <div class="card who">
        ${[["🔒", "ob_who_you", "ob_who_you_sub"], ["👷", "ob_who_manager", "ob_who_manager_sub"], ["🛡", "ob_who_case", "ob_who_case_sub"], ["📍", "ob_who_loc", "ob_who_loc_sub"]]
          .map(([ic, k, sub]) => `<div class="who-row"><span class="ic">${ic}</span><div><b>${t(k)}</b><div class="tiny">${t(sub)}</div></div></div>`).join("")}
      </div>
      <div>
        <div class="tiny" style="margin-bottom:6px"><b>${bi("ob_company_q")}</b></div>
        <div class="row" style="gap:10px;align-items:stretch">
          <button type="button" class="co-opt ${company === true ? "on" : ""}" data-v="yes"><b>${t("ob_yes")}</b><span class="tiny">${t("ob_yes_sub")}</span></button>
          <button type="button" class="co-opt ${company === false ? "on" : ""}" data-v="no"><b>${t("ob_no")}</b><span class="tiny">${t("ob_no_sub")}</span></button>
        </div>
        <label class="ob-form co-code" id="codeWrap" ${company === true ? "" : "hidden"}>${t("ob_company_code")}
          <input id="ccode" autocapitalize="characters" placeholder="e.g. TUAS-4821" value="${S().esc(draft.get().company_code || "")}"></label>
      </div>
      <div class="ob-foot"><button class="btn primary" id="go" ${company === null ? "disabled" : ""}>${btnLabel("ob_agree")}</button></div>`,
      { back: () => setPin("signup"), titleKey: "ob_before_title" });
    document.querySelectorAll(".co-opt").forEach((b) => b.onclick = () => {
      company = b.dataset.v === "yes";
      document.querySelectorAll(".co-opt").forEach((x) => x.classList.toggle("on", x === b));
      $("#codeWrap").hidden = !company; $("#go").disabled = false;
      if (!company) fieldErr($("#ccode"), null);
      if (company) $("#ccode").focus();
    });
    $("#ccode").addEventListener("input", (e) => fieldErr(e.target, null));
    $("#go").onclick = async () => {
      const company_code = company ? $("#ccode").value.trim().toUpperCase() : null;
      if (company && !company_code) { fieldErr($("#ccode"), "ob_err_company"); $("#ccode").focus(); return; }
      draft.set({ uses_company: company, company_code });
      const d = draft.get();
      $("#go").innerHTML = `<div class="spinner"></div>`;
      try {
        const r = await API.register({
          verify_token: d.verify_token, name: d.name, phone: "+65" + d.phone, basic_monthly: d.basic_monthly,
          hours_per_day: d.hours_per_day, pay_day: d.pay_day, days_per_week: d.days_per_week,
          language: d.language || "en", pin, company_code, consent: true,
        });
        const profile = {
          worker_id: r.worker.id, name: d.name, phone: d.phone, basic_monthly: d.basic_monthly,
          hours_per_day: d.hours_per_day, pay_day: d.pay_day, days_per_week: d.days_per_week,
          language: d.language || "en", company_code, consent_at: API.nowLocal(), pin_hash: d.pin_hash,
        };
        store.set("profile", profile);
        if (r.token) store.set("token", r.token);
        draft.clear();
        sessionStorage.setItem("saksi.unlocked", "1");
        await S().signedUp(profile);
      } catch (e) {
        toast(e.code === "offline" ? t("ob_need_internet") : errText(e));
        $("#go").innerHTML = btnLabel("ob_agree");
      }
    };
  }

  // ---------- PIN lock when the app opens ----------
  function lock() {
    const { t, $, store } = S();
    const p = store.get("profile");
    let pin = "";
    frame(`
      <div class="ob-brand" style="margin-top:24px"><span class="ob-logo">✓</span> Saksi</div>
      <div><h1>${t("ob_hello", { name: S().esc(p.name.split(" ")[0]) })}</h1><p class="muted">${bi("ob_unlock")}</p></div>
      <div class="pin-dots" id="dots">${"<span></span>".repeat(4)}</div>
      <div id="msg"></div>
      <button class="link-btn u center" id="forgot">${t("ob_forgot_pin")}</button>`);
    const pad = keypad(async (k) => {
      if ($("#dots .bad")) { pin = ""; $("#msg").innerHTML = ""; }
      if (k === "del") pin = pin.slice(0, -1); else if (pin.length < 4) pin += k;
      [...$("#dots").children].forEach((d, i) => { d.className = i < pin.length ? "full" : ""; });
      if (pin.length < 4) return;
      if ((await hashPin(p.phone, pin)) === p.pin_hash) {
        store.set("pinFails", 0);
        sessionStorage.setItem("saksi.unlocked", "1");
        S().route();
        return;
      }
      const fails = store.get("pinFails", 0) + 1; store.set("pinFails", fails);
      [...$("#dots").children].forEach((d) => (d.className = "bad"));
      if (fails >= PIN_TRIES) {
        pad.classList.add("off");
        $("#msg").innerHTML = alertBox("ob_pin_locked");
      } else {
        $("#msg").innerHTML = alertBox("ob_wrong_pin", { n: PIN_TRIES - fails }, PIN_TRIES - fails === 1 ? "ob_pin_try_left" : "ob_pin_tries_left");
      }
    });
    if (store.get("pinFails", 0) >= PIN_TRIES) { pad.classList.add("off"); $("#msg").innerHTML = alertBox("ob_pin_locked"); }
    $("#forgot").onclick = () => { draft.set({ phone: p.phone }); sendAndEnterCode("reset"); };
  }

  function start() {
    // Resume where the worker was if the page reloaded mid sign-up.
    const d = draft.get();
    if (d.verify_token) return setPin("signup"); // the PIN itself is never saved, so ask for it again
    if (d.name && d.phone) return details();
    language();
  }

  return { start, lock };
})();
