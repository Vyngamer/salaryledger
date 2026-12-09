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
  const initials = (n) => String(n || "").split(" ").map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  // PINs are hashed with the phone number, or the company code + employee number for staff-list sign-ups.
  const pinSalt = (p) => p.phone || `${p.company_code}:${p.employee_no}`;
  // ----- fingerprint / face unlock (WebAuthn, the phone's own screen lock). Only unlocks this phone, like the PIN. -----
  const b64 = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf)));
  const unb64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
  // Whether the phone can unlock with its own fingerprint or face: WebAuthn's platform authenticator, which needs
  // HTTPS and a screen lock with a fingerprint, face or passcode set up on the phone. False on a plain-HTTP link,
  // in most in-app browsers and on phones without one.
  async function bioAvailable() {
    try { return !!window.PublicKeyCredential && window.isSecureContext && await PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable(); } catch { return false; }
  }
  // Which one the phone has. WebAuthn says only THAT the phone can check its owner, never HOW, so the name comes from
  // the device: iPhones with a Home button (SE, 8 and older: screens up to 736 points tall, also with Display Zoom)
  // have Touch ID and later iPhones Face ID; an iPad or Mac may have either (Touch ID on Macs); Android lets the
  // owner use whichever they set up (fingerprint, face or both), so it is named as "fingerprint or face unlock".
  function bioKind() {
    const ua = navigator.userAgent || "";
    if (/iPhone|iPod/.test(ua)) return Math.max(screen.width, screen.height) <= 736 ? "touch" : "face";
    if (/iPad/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return "apple";
    if (/Macintosh/.test(ua)) return "touch";
    if (/Windows/.test(ua)) return "hello";
    return "any";
  }
  function bioName() {
    const k = bioKind();
    return k === "hello" ? "Windows Hello" : S().t("bio_" + k);
  }
  const bioIcon = () => (bioKind() === "face" ? "🙂" : "👆");
  async function bioEnrol(name) {
    try {
      const cred = await navigator.credentials.create({ publicKey: {
        challenge: crypto.getRandomValues(new Uint8Array(32)), rp: { name: "Saksi" },
        user: { id: crypto.getRandomValues(new Uint8Array(16)), name, displayName: name },
        pubKeyCredParams: [{ type: "public-key", alg: -7 }, { type: "public-key", alg: -257 }],
        authenticatorSelection: { authenticatorAttachment: "platform", userVerification: "required", residentKey: "discouraged" }, timeout: 60000 } });
      return cred ? b64(cred.rawId) : null;
    } catch { return null; }
  }
  async function bioCheck(id) {
    try {
      const a = await navigator.credentials.get({ publicKey: { challenge: crypto.getRandomValues(new Uint8Array(32)),
        allowCredentials: [{ type: "public-key", id: unb64(id) }], userVerification: "required", timeout: 60000 } });
      return !!a;
    } catch { return false; }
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

  // ---------- 0 · Choose your language: the first thing anyone sees ----------
  // Shown once on a new phone, before "What's your job?". Tapping a language shows this screen in it straight
  // away, so a worker who can't read English sees their own script; Continue makes it the language of the whole
  // app (sign-up, check-in and out, payslip, the manager screens). It can be changed later from the menu.
  const TEXTS = {}; // code -> that language's strings, for this screen only
  async function loadTexts() {
    await Promise.all(LANGS.map(async ([code]) => {
      if (!TEXTS[code]) TEXTS[code] = await fetch(`/static/i18n/${code}.json`).then((r) => (r.ok ? r.json() : {})).catch(() => ({}));
    }));
  }
  const tIn = (code, key) => (TEXTS[code] || {})[key] || (TEXTS.en || {})[key] || S().t(key);
  // The phone's own language, if it is one of ours (a Bengali phone starts on Bengali). Otherwise nothing is
  // picked, and the label above the list is shown in all five languages.
  const phoneLang = () => (navigator.languages || [navigator.language || ""]).map((l) => String(l).slice(0, 2).toLowerCase())
    .find((c) => LANGS.some(([code]) => code === c && code !== "en")) || null;

  async function chooseLang() {
    const { $, store, setLang } = S();
    frame(`<div class="ob-brand"><span class="ob-logo">✓</span> Saksi</div><div class="spinner" id="langWait" style="margin:40px auto"></div>`);
    await loadTexts();
    if (!$("#langWait")) return; // another screen took over while the texts loaded
    let pick = store.get("langChosen", false) ? S().lang : phoneLang();
    frame(`
      <div class="ob-brand"><span class="ob-logo">✓</span> Saksi</div>
      <div class="ob-hero lang-hero"><h1 id="lhTitle"></h1><p class="lh-en" id="lhEn"></p><p class="muted small" id="lhSub"></p></div>
      <p class="lang-lbl" id="lhChoose"></p>
      <div class="stack lang-list" role="radiogroup">
        ${LANGS.map(([code, native, en]) => `<button type="button" class="lang-opt" role="radio" data-code="${code}" lang="${code}">
          <span class="native">${native}</span><span class="tiny">${en}</span><span class="radio"></span></button>`).join("")}
      </div>
      <div class="ob-foot"><button class="btn primary" id="langGo"></button><p class="tiny" style="text-align:center" id="lhVoice"></p></div>`);
    const paint = () => {
      const c = pick || "en";
      $("#lhTitle").textContent = tIn(c, "lang_hero"); $("#lhTitle").lang = c;
      $("#lhEn").textContent = c === "en" ? "" : tIn("en", "lang_hero"); $("#lhEn").hidden = c === "en";
      $("#lhSub").textContent = tIn(c, "lang_hero_sub"); $("#lhSub").lang = c;
      $("#lhChoose").innerHTML = pick ? S().esc(tIn(pick, "ob_choose_lang"))
        : LANGS.map(([code]) => `<span lang="${code}">${S().esc(tIn(code, "ob_choose_lang"))}</span>`).join(" · ");
      $("#lhVoice").textContent = tIn(c, "ob_voice_any");
      const go = $("#langGo"); go.disabled = !pick;
      go.textContent = c === "en" ? tIn("en", "continue") : `${tIn(c, "continue")} · ${tIn("en", "continue")}`;
      document.querySelectorAll(".lang-list .lang-opt").forEach((b) => {
        b.classList.toggle("on", b.dataset.code === pick); b.setAttribute("aria-checked", String(b.dataset.code === pick));
      });
    };
    document.querySelectorAll(".lang-list .lang-opt").forEach((b) => b.onclick = () => { pick = b.dataset.code; paint(); });
    $("#langGo").onclick = async () => {
      if (!pick) return;
      await setLang(pick); store.set("showL2", true); store.set("langChosen", true);
      welcome();
    };
    paint();
  }

  // ---------- 1 · What's your job? I'm a worker / I'm a manager ----------
  // Sign-up is by company code + employee number from the company's staff list; the role comes from that list.
  function welcome() {
    const { t, lang, $ } = S();
    const cur = LANGS.find(([c]) => c === lang) || LANGS[4];
    frame(`
      <div class="row between ob-top"><div class="row ob-top-l">
          <button class="ob-back" id="obBack" aria-label="${t("back")}">‹</button>
          <div class="ob-brand"><span class="ob-logo">✓</span> Saksi</div></div>
        <button class="lang-pick" id="lp" lang="${cur[0]}" aria-label="${t("ob_choose_lang")}">${cur[0] === "en" ? "EN" : cur[1]} ▾</button></div>
      <div class="ob-hero"><h1>${t("ob_job_title")}</h1><p class="muted small">${t("ob_job_sub")}</p></div>
      <button class="role-card dark" id="asWorker"><span class="ri">👷</span><span><b>${t("ob_im_worker")}</b><span class="tiny">${t("ob_im_worker_sub")}</span></span></button>
      <button class="role-card" id="asManager"><span class="ri">✓</span><span><b>${t("ob_im_manager")}</b><span class="tiny">${t("ob_im_manager_sub")}</span></span></button>
      <div class="ob-foot">
        <div class="card tight row tiny" style="align-items:flex-start"><span>🔒</span><span>${t("ob_staff_only")}</span></div>
        <p class="tiny" style="text-align:center">${t("ob_already")} <button class="link-btn u" id="login">${t("ob_login")}</button></p>
      </div>`);
    $("#lp").onclick = () => langSheet(welcome);
    // ‹ back to "Choose your language": someone who picked a language they can't read finds the way back without
    // reading anything (the language button stays as a shortcut).
    $("#obBack").onclick = () => chooseLang();
    $("#asWorker").onclick = () => { draft.clear(); draft.set({ language: S().lang, role: "worker" }); staff("worker"); };
    $("#asManager").onclick = () => { draft.clear(); draft.set({ language: S().lang, role: "manager" }); staff("manager"); };
    $("#login").onclick = () => { draft.clear(); draft.set({ language: S().lang, role: "worker", login: true }); staff("worker"); };
  }
  // Change the language later: the EN ▾ button on "What's your job?" and Language in the app menu.
  // then() redraws the screen underneath in the new language.
  function langSheet(then) {
    const { t, sheet, setLang, lang, store } = S();
    sheet(`<h2>${t("ob_choose_lang")}</h2><div class="stack" style="gap:8px">
      ${LANGS.map(([code, native, en]) => `<button type="button" class="lang-opt ${lang === code ? "on" : ""}" data-code="${code}" lang="${code}">
        <span class="native">${native}</span><span class="tiny">${en}</span><span class="radio"></span></button>`).join("")}</div>
      <p class="tiny" style="text-align:center">${t("ob_voice_any")}</p>`, (el, close) => {
      el.querySelectorAll(".lang-opt").forEach((b) => b.onclick = async () => {
        await setLang(b.dataset.code); store.set("showL2", true); store.set("langChosen", true); close(); then?.();
      });
    });
  }

  // ---------- W1 / M1 · Company code + employee number ----------
  function staff(role) {
    const { t, $, esc, toast, errText } = S();
    const d = draft.get();
    let found = null, seq = 0;
    frame(`
      <p class="muted small">${t("ob_find_both")}</p>
      <form class="card stack ob-form" id="f" novalidate>
        <label>${t("ob_company_code")}<input id="cc" autocapitalize="characters" autocomplete="off" maxlength="4" placeholder="ABCD" value="${esc(d.company_code || "")}">
          <span class="hint">${t("ob_4_letters")}</span></label>
        <label>${t("ob_employee_no")}<input id="eno" autocapitalize="characters" autocomplete="off" maxlength="10" placeholder="${role === "manager" ? "M12345" : "E12345"}" value="${esc(d.employee_no || "")}"></label>
      </form>
      <div id="found"></div>
      <div class="ob-foot"><p class="tiny" style="text-align:center">${t("ob_text_on_file")}</p>
        <button class="btn primary" id="go" disabled>${t("send_code")}</button></div>`,
      { back: welcome, titleKey: d.login ? "ob_login_title" : role === "manager" ? "ob_mgr_signup" : "ob_worker_signup" });
    const paint = () => {
      const box = $("#found"); if (!box) return;
      const ok = found?.found && (role === "manager" ? found.role !== "worker" : found.role === "worker");
      $("#go").disabled = !ok;
      if (!found) { box.innerHTML = ""; return; }
      if (found.checking) { box.innerHTML = `<div class="row small muted"><div class="spinner dark"></div>${t("ob_looking")}</div>`; return; }
      if (found.found && ok) {
        box.innerHTML = `<div class="staff-found"><span class="ok">✓</span><div><div class="tiny cap">${t("ob_found_list")}</div>
          <b>${esc(found.name_masked)}</b><div class="tiny">${t("role_" + found.role)} · ${esc(found.company)} · ${esc(found.site || "")}</div></div></div>`;
        return;
      }
      if (found.found) { // right number, wrong door
        box.innerHTML = `<div class="ob-alert"><span>⚠</span><div>${t(found.role === "worker" ? "ob_is_worker" : "ob_is_manager")}
          <button class="link-btn u" id="swap">${t(found.role === "worker" ? "ob_im_worker" : "ob_im_manager")} →</button></div></div>`;
        $("#swap").onclick = () => { draft.set({ role: found.role === "worker" ? "worker" : "manager" }); staff(found.role === "worker" ? "worker" : "manager"); };
        return;
      }
      box.innerHTML = role === "worker" && !d.login
        ? `<p class="tiny">${t(found.code === "company_not_found" ? "ob_no_company" : "ob_not_on_list")} <button class="link-btn u" id="anyway">${t("ob_register_anyway")}</button></p>
           <p class="tiny muted">${t("ob_anyway_note")}</p>`
        : `<p class="tiny">${t(found.code === "company_not_found" ? "ob_no_company" : role === "manager" ? "ob_mgr_not_on_list" : "ob_not_on_list_login")}</p>`;
      $("#anyway")?.addEventListener("click", () => { draft.set({ staff: null, verified: false }); details(); });
    };
    const look = async () => {
      const cc = $("#cc").value.trim().toUpperCase(), eno = $("#eno").value.trim().toUpperCase();
      if (cc.length < 4 || eno.length < 4) { found = null; return paint(); }
      const my = ++seq; found = { checking: true }; paint();
      try { const r = await API.staffLookup(cc, eno); if (my === seq) { found = r; draft.set({ company_code: cc, employee_no: eno }); paint(); } }
      catch (e) { if (my !== seq) return; found = e.code === "not_found" || e.code === "company_not_found" ? { found: false, code: e.code } : null; paint(); if (!found) toast(e.code === "offline" ? t("ob_need_internet") : errText(e)); }
    };
    let tm = null;
    $("#f").addEventListener("input", (e) => { e.target.value = e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ""); clearTimeout(tm); tm = setTimeout(look, 350); });
    $("#f").addEventListener("submit", (e) => e.preventDefault());
    $("#go").onclick = async () => {
      if (!found?.found) return;
      draft.set({ staff: found, verified: true, role: found.role, phone: null });
      $("#go").innerHTML = `<div class="spinner"></div>`;
      try { const sent = await API.smsSend({ company_code: draft.get().company_code, employee_no: draft.get().employee_no }); code(role === "manager" ? "manager" : d.login ? "login" : "staff", sent.resend_in ?? 60, sent.tries ?? 3); }
      catch (e) { $("#go").textContent = t("send_code"); toast(e.code === "offline" ? t("ob_need_internet") : errText(e)); }
    };
    if (d.company_code && d.employee_no) look();
  }

  // ---------- 2 · Your details ----------
  function details() {
    const { t, $, esc } = S();
    const d = { hours_per_day: 8, pay_day: 7, days_per_week: 6, ...draft.get() };
    const v = d.verified && d.me; // W3: name, employee number and site come from the staff list
    // Someone already on Saksi (signing up again on a new phone): start from the pay details the server has.
    if (v) ["basic_monthly", "hours_per_day", "pay_day", "days_per_week"].forEach((k) => { if (draft.get()[k] == null && v[k] != null) d[k] = v[k]; });
    const ord = (n) => S().lang !== "en" ? String(n) : n + (n % 10 === 1 && n !== 11 ? "st" : n % 10 === 2 && n !== 12 ? "nd" : n % 10 === 3 && n !== 13 ? "rd" : "th");
    frame(`
      ${v ? `<div class="staff-found"><span class="av">${esc(initials(v.name))}</span><div><b>${esc(v.name)}</b> <span class="tiny">· ${esc(v.employee_no)}</span>
        <div class="tiny">${esc(v.company)} · ${esc(v.site || "")}</div></div><span class="ok sm">✓</span></div>` : ""}
      <p class="muted small">${t(v ? "ob_pay_intro" : "ob_details_intro")}</p>
      <form class="card stack ob-form" id="f" novalidate>
        ${v ? "" : `<label>${bi("ob_name")}<input id="name" autocomplete="name" value="${S().esc(d.name || "")}"></label>
        <label>${bi("ob_phone")}
          <div class="prefix-input"><span>🇸🇬 +65</span><input id="phone" inputmode="numeric" autocomplete="tel-national" maxlength="9" placeholder="9876 5432" value="${d.phone ? d.phone.slice(0, 4) + " " + d.phone.slice(4) : ""}"></div>
          <span class="hint">${t("ob_phone_hint")}</span></label>`}
        <label>${bi("ob_basic")}
          <div class="prefix-input"><span>S$</span><input id="basic" inputmode="decimal" placeholder="1,000" value="${d.basic_monthly ?? ""}"></div>
          <span class="hint">${t("ob_basic_hint")}</span></label>
        <div class="row" style="gap:12px;align-items:flex-start">
          <div style="flex:1"><div class="lbl">${bi("ob_hours")}</div>
            <div class="stepper"><button type="button" id="hMinus" aria-label="${t("ob_fewer_hours")}">−</button><span id="hVal">${d.hours_per_day} ${t("hours_unit")}</span><button type="button" id="hPlus" aria-label="${t("ob_more_hours")}">+</button></div></div>
          <label style="flex:1">${bi("ob_payday")}
            <select id="payday">${Array.from({ length: 31 }, (_, i) => `<option value="${i + 1}" ${d.pay_day === i + 1 ? "selected" : ""}>${ord(i + 1)}</option>`).join("")}</select>
            <span class="hint">${t("ob_payday_hint")}</span></label>
        </div>
        <div><div class="lbl">${bi("ob_days")}</div>
          <div class="segmented" id="days">${[5, 5.5, 6].map((v) => `<button type="button" data-v="${v}" class="${d.days_per_week === v ? "on" : ""}">${v === 5.5 ? "5½" : v}</button>`).join("")}</div></div>
      </form>
      <div class="ob-foot"><button class="btn primary" id="go">${v ? t("ob_next_pin") : btnLabel("send_code")}</button></div>`,
      { back: () => staff("worker"), titleKey: v ? "ob_pay_title" : "ob_details_title" });

    $("#f").addEventListener("input", (e) => { if (e.target.matches("input")) fieldErr(e.target, null); });
    // Pay: digits, commas and one dot only, so a minus sign or letters can't be typed.
    $("#basic").addEventListener("input", (e) => {
      let v = e.target.value.replace(/[^\d.,]/g, "");
      const dot = v.indexOf(".");
      if (dot >= 0) v = v.slice(0, dot + 1) + v.slice(dot + 1).replace(/[.,]/g, "").slice(0, 2);
      if (v !== e.target.value) e.target.value = v;
    });
    $("#phone")?.addEventListener("input", (e) => {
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
      const name = v ? v.name : $("#name").value.trim();
      const phone = v ? null : $("#phone").value.replace(/\D/g, "");
      const basic = Number($("#basic").value.replace(/[,$\s]/g, ""));
      const rawBasic = $("#basic").value.replace(/[,$\s]/g, "");
      const errs = {
        name: v ? null : !name ? "ob_err_name" : null,
        phone: v ? null : !phone ? "ob_err_phone_empty" : phone.length !== 8 ? "ob_err_phone_len" : !/^[3689]/.test(phone) ? "ob_err_phone_start" : null,
        basic: !rawBasic ? "ob_err_basic" : /^-/.test(rawBasic) ? "ob_err_basic_neg" : !/^\d+(\.\d{0,2})?$/.test(rawBasic) ? "ob_err_basic_nan"
          : basic <= 0 ? "ob_err_basic_zero" : basic > 20000 ? "ob_err_basic_high" : null, // GUESS: over $20,000/month is almost surely a typo
      };
      Object.entries(errs).forEach(([id, key]) => $("#" + id) && fieldErr($("#" + id), key));
      const first = Object.keys(errs).find((id) => errs[id]);
      if (first) { $("#" + first).focus(); $("#" + first).scrollIntoView({ block: "center", behavior: "smooth" }); return; }
      draft.set({ name, phone: v ? null : phone, basic_monthly: basic, hours_per_day: d.hours_per_day, pay_day: Number($("#payday").value), days_per_week: d.days_per_week });
      if (v) return setPin("signup");
      await sendAndEnterCode("signup");
    };
  }

  // ---------- 3 · SMS code (and 3b · wrong code) ----------
  // mode "signup" goes on to Set PIN; mode "reset" (forgot PIN) goes to Set PIN, then back to the app.
  async function sendAndEnterCode(mode) {
    const { t, toast, errText, $ } = S();
    const dr = draft.get();
    const phone = dr.phone || { company_code: dr.company_code, employee_no: dr.employee_no };
    const btn = $("#go"); if (btn) btn.innerHTML = `<div class="spinner"></div>`;
    let sent;
    try { sent = await API.smsSend(phone); }
    catch (e) { if (btn) btn.innerHTML = btnLabel("send_code"); toast(e.code === "offline" ? t("ob_need_internet") : errText(e)); return; }
    code(mode, sent.resend_in ?? 60, sent.tries ?? 3);
  }

  // mode: "signup" / "reset" (phone typed by the worker), "staff" / "manager" / "login" (number on the staff list).
  function code(mode, resendIn, triesStart) {
    const { t, toast, errText, $, esc } = S();
    const dr = draft.get(), onFile = ["staff", "manager", "login"].includes(mode) || (mode === "reset" && !dr.phone);
    const phone = onFile ? { company_code: dr.company_code, employee_no: dr.employee_no } : dr.phone;
    let digits = "", busy = false, timer = null, left = resendIn, tries = triesStart;
    frame(`
      <p class="muted">${onFile ? t("ob_code_sent_file", { last4: `<b>•••• ${esc(dr.staff?.phone_last4 || "")}</b>`, company: esc(dr.staff?.company_short || dr.staff?.company || "") })
        : t("ob_code_sent", { phone: `<b>${fmtPhone(phone)}</b>` })}</p>
      <div class="code-boxes" id="boxes">${"<span></span>".repeat(6)}</div>
      <div id="msg"></div>
      <div class="row between small" id="links"></div>
      ${API.MOCK ? `<p class="tiny">${t("ob_mock_code", { code: API.MOCK_CODE })}</p>` : ""}`,
      { back: () => { clearInterval(timer); mode === "reset" ? lock() : onFile ? staff(mode === "manager" ? "manager" : "worker") : details(); }, titleKey: "ob_code_title6" });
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
           ${onFile ? `<span class="tiny">${t("ob_not_your_number")}</span>` : `<button class="link-btn u" id="change">${t("ob_wrong_number")}</button>`}`
        : `<div class="stack" style="gap:6px"><span class="muted" id="resendWrap">💬 ${left > 0 ? `${t("ob_didnt_get")} ${t("ob_resend_in", { time: `<b>${fmtTime(left)}</b>` })}`
            : `<button class="link-btn" id="resend">${t("ob_didnt_get")} ${t("ob_send_new")}</button>`}</span>
           ${onFile ? `<span class="tiny">${t("ob_not_your_number")}</span>` : `<button class="link-btn u" id="callMe">${t("ob_call_me")}</button>`}</div>`;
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
        // A Site Supervisor / Site Manager also gets a staff sign-in (r.token): kept until their PIN is set.
        draft.set({ verify_token: r.verify_token, me: r.me || null, team_r: r.token ? r : null });
        if (mode === "manager") return setPin("team"); // staff set a PIN (and fingerprint / face) like workers
        if (mode === "staff") return details(); // W3 pay and work, then the PIN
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
      <div class="pin-dots" id="dots">${"<span></span>".repeat(4)}</div>
      ${mode !== "reset" ? `<label class="card tight bio-row" id="bioRow"><span class="bi-ic">✓</span><span style="flex:1"><b>${t("ob_bio", { m: bioName() })}</b><span class="tiny" id="bioSub">${t("ob_bio_sub")}</span></span>
        <input type="checkbox" id="bio" class="switch" ${draft.get().bio !== false ? "checked" : ""}></label>` : ""}`,
      { back: () => (mode === "reset" ? lock() : mode === "team" ? staff("manager") : details()), titleKey: "ob_pin_title" });
    // Fingerprint / face unlock uses the phone's own lock (WebAuthn). Off where the phone or browser has none.
    if ($("#bio")) {
      $("#bio").onchange = () => draft.set({ bio: $("#bio").checked });
      bioAvailable().then((ok) => { if (!ok && $("#bio")) { $("#bio").checked = false; $("#bio").disabled = true; draft.set({ bio: false }); $("#bioSub").textContent = t("ob_bio_none"); } });
    }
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

  // One run at a time: nothing shows on screen until Face ID / Touch ID asks, so a second tap on Continue
  // started a second passkey prompt, and the one that lost reported "didn't work" (and wiped the first).
  let pinBusy = false;
  async function pinDone(mode, pin) {
    if (pinBusy) return;
    pinBusy = true;
    try { await pinDoneOnce(mode, pin); } finally { pinBusy = false; }
  }
  async function pinDoneOnce(mode, pin) {
    const { store, toast, errText, $ } = S();
    const d = draft.get();
    if ($("#go")) $("#go").innerHTML = `<div class="spinner"></div>`;
    if (mode === "reset") {
      const p = store.get("profile");
      const isStaff = p.role && p.role !== "worker";
      $("#go").innerHTML = `<div class="spinner"></div>`;
      // A worker's PIN is also on the server; a Site Supervisor's / Site Manager's only unlocks this phone,
      // and the SMS code gave them a fresh staff sign-in.
      if (isStaff) { if (d.team_r?.token) store.set("token", d.team_r.token); }
      else {
        try { await API.pinReset(d.verify_token, pin); }
        catch (e) { toast(errText(e)); $("#go").innerHTML = btnLabel("continue"); return; }
      }
      store.set("profile", { ...p, pin_hash: await hashPin(pinSalt(p), pin) });
      draft.clear(); store.set("pinFails", 0);
      sessionStorage.setItem("saksi.unlocked", "1");
      S().toast(S().t("ob_pin_changed")); S().route();
      return;
    }
    draft.set({ pin_hash: await hashPin(pinSalt(d), pin) });
    if (d.bio !== false && await bioAvailable()) {
      const id = await bioEnrol(d.me?.name || d.name || "Saksi");
      if (id) draft.set({ bio_id: id });
      else toast(S().t("ob_bio_failed", { m: bioName() }), 3500);
    }
    if (mode === "login") return finish(pin);
    if (mode === "team") return teamDone(d.team_r || {});
    before(pin);
  }

  // ---------- W6 · Before you start: your record belongs to you ----------
  function before(pin) {
    const { t, $ } = S();
    frame(`
      <h2 style="font-size:22px">${t("ob_belongs")}</h2>
      <div class="card who">
        ${[["🔒", "ob_who_you", "ob_who_you_sub"], ["👷", "ob_who_manager", "ob_who_manager_sub"], ["🛡", "ob_who_case", "ob_who_case_sub"], ["📍", "ob_who_loc", "ob_who_loc_sub"]]
          .map(([ic, k, sub]) => `<div class="who-row"><span class="ic">${ic}</span><div><b>${t(k)}</b><div class="tiny">${t(sub)}</div></div></div>`).join("")}
      </div>
      ${draft.get().verified ? "" : `<p class="tiny muted">${t("ob_anyway_note")}</p>`}
      <div class="ob-foot"><button class="btn primary" id="go">${btnLabel("ob_agree")}</button></div>`,
      { back: () => setPin("signup"), titleKey: "ob_before_title" });
    $("#go").onclick = () => finish(pin);
  }

  // Register (or log in again) and open the app.
  async function finish(pin) {
    const { t, $, store, toast, errText } = S();
    const d = draft.get(), me = d.me || {};
    const btn = $("#go"); if (btn) btn.innerHTML = `<div class="spinner"></div>`;
    try {
      const r = d.login ? await API.login({ verify_token: d.verify_token, pin })
        : await API.register({
          verify_token: d.verify_token, company_code: d.verified ? d.company_code : null, employee_no: d.verified ? d.employee_no : null,
          name: d.verified ? me.name : d.name, phone: d.verified ? null : "+65" + d.phone, basic_monthly: d.basic_monthly,
          hours_per_day: d.hours_per_day, pay_day: d.pay_day, days_per_week: d.days_per_week,
          language: d.language || "en", pin, consent: true,
        });
      const w = r.worker || {};
      const profile = {
        role: "worker", worker_id: w.id ?? me.worker_id ?? 3, name: w.name || me.name || d.name, phone: d.phone || null,
        company_code: d.verified ? d.company_code : null, employee_no: d.verified ? d.employee_no : null, verified: !!d.verified,
        company: me.company || null, site: me.site || null,
        basic_monthly: w.basic_monthly ?? d.basic_monthly, hours_per_day: w.hours_per_day ?? d.hours_per_day, pay_day: w.pay_day ?? d.pay_day,
        days_per_week: w.days_per_week ?? d.days_per_week, language: d.language || "en", consent_at: API.nowLocal(),
        pin_hash: d.pin_hash, bio_id: d.bio_id || null,
      };
      store.set("profile", profile);
      if (r.token) store.set("token", r.token);
      draft.clear();
      sessionStorage.setItem("saksi.unlocked", "1");
      await S().signedUp(profile);
    } catch (e) {
      toast(e.code === "offline" ? t("ob_need_internet") : errText(e));
      if (btn) btn.innerHTML = btnLabel("ob_agree");
    }
  }

  // M3: a Site Supervisor or Site Manager: SMS code, then their PIN (and fingerprint / face), then the team screens.
  // The PIN only unlocks this phone, as a worker's does at the lock screen.
  async function teamDone(r) {
    const { store } = S();
    const d = draft.get(), me = r.me || d.me || {};
    const profile = { role: me.role || d.staff?.role || "manager", staff_id: me.id ?? 12, name: me.name || "Tan Wei Ming", company_code: d.company_code,
      employee_no: d.employee_no, company: me.company || d.staff?.company, site: me.site || d.staff?.site, language: d.language || "en", consent_at: API.nowLocal(),
      pin_hash: d.pin_hash || null, bio_id: d.bio_id || null };
    store.set("profile", profile);
    if (r.token) store.set("token", r.token);
    draft.clear();
    sessionStorage.setItem("saksi.unlocked", "1");
    location.hash = profile.role === "boss" ? "#team" : "#live";
    S().route();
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
      ${p.bio_id ? `<button class="btn white" id="bioGo">${bioIcon()} ${t("ob_bio_unlock", { m: bioName() })}</button>` : ""}
      <button class="link-btn u center" id="forgot">${t("ob_forgot_pin")}</button>`);
    const unlock = () => { store.set("pinFails", 0); sessionStorage.setItem("saksi.unlocked", "1"); S().route(); };
    let bioBusy = false; // a second tap while Face ID is open made a second check that failed after the first unlocked
    $("#bioGo")?.addEventListener("click", async () => {
      if (bioBusy) return;
      bioBusy = true;
      const ok = await bioCheck(p.bio_id);
      bioBusy = false;
      if (sessionStorage.getItem("saksi.unlocked")) return; // already open (PIN typed meanwhile)
      if (ok) unlock(); else S().toast(t("ob_bio_failed", { m: bioName() }), 3000);
    });
    const pad = keypad(async (k) => {
      if ($("#dots .bad")) { pin = ""; $("#msg").innerHTML = ""; }
      if (k === "del") pin = pin.slice(0, -1); else if (pin.length < 4) pin += k;
      [...$("#dots").children].forEach((d, i) => { d.className = i < pin.length ? "full" : ""; });
      if (pin.length < 4) return;
      if ((await hashPin(pinSalt(p), pin)) === p.pin_hash) {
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
    $("#forgot").onclick = () => {
      if (p.verified || (p.role && p.role !== "worker")) { draft.set({ company_code: p.company_code, employee_no: p.employee_no, staff: { phone_last4: "", company: p.company } }); }
      else draft.set({ phone: p.phone });
      sendAndEnterCode("reset");
    };
  }

  function start() {
    // Resume where the worker was if the page reloaded mid sign-up.
    const d = draft.get();
    if (d.verify_token && d.team_r) return setPin("team"); // a Site Supervisor / Site Manager setting their PIN
    if (d.verify_token && d.verified && !d.basic_monthly) return details();
    if (d.verify_token) return setPin(d.login ? "login" : "signup"); // the PIN itself is never saved, so ask for it again
    if (d.name && d.phone) return details();
    if (d.role && d.company_code) return staff(d.role === "worker" ? "worker" : "manager");
    if (!S().store.get("langChosen", false)) return chooseLang();
    welcome();
  }

  // Turn on fingerprint / face unlock later, from the menu (skipped at sign-up, or a new phone).
  async function bioTurnOn() {
    const { store, toast, t } = S();
    const p = store.get("profile");
    if (!p?.pin_hash || !(await bioAvailable())) return false;
    const id = await bioEnrol(p.name || "Saksi");
    if (!id) { toast(t("ob_bio_failed", { m: bioName() }), 3500); return false; }
    store.set("profile", { ...store.get("profile"), bio_id: id });
    toast(t("ob_bio_done", { m: bioName() }), 3500);
    return true;
  }

  return { start, lock, langSheet, bio: { available: bioAvailable, kind: bioKind, name: bioName, turnOn: bioTurnOn } };
})();
