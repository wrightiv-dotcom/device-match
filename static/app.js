// Device Match storefront, assistant, results, and compare.
// All text from data or the server is inserted with textContent or esc().
{
  const $ = s => document.querySelector(s);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const money = v => "$" + Number(v).toLocaleString("en-US", { maximumFractionDigits: 0 });
  const day = s => { const [y, m, d] = String(s).split("-").map(Number); return new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }); };
  const STORE = "devicematch.form.v1";
  let lastAsk = null;

  let CAT = null, RULES = null, SIM = null, PRODUCTS = {}, useServer = false;
  const st = { shop: "laptops", compare: [] };

  const ICONS = {
    laptops: '<svg viewBox="0 0 64 40" width="76" height="48" aria-hidden="true"><rect x="10" y="4" width="44" height="28" rx="3" fill="#1d2b44"/><rect x="13" y="7" width="38" height="22" rx="1.5" fill="#5fc4b8"/><path d="M4 32h56l-4 5H8z" fill="#b9c4cf"/></svg>',
    tablets: '<svg viewBox="0 0 64 40" width="76" height="48" aria-hidden="true"><rect x="18" y="2" width="28" height="37" rx="4" fill="#1d2b44"/><rect x="21" y="5" width="22" height="31" rx="1.5" fill="#fff"/><path d="M24 28c4-6 8-1 11-7s6-2 7-4" stroke="#0e6c6b" stroke-width="1.6" fill="none"/><rect x="48" y="6" width="3" height="30" rx="1.5" fill="#ffcf4a" transform="rotate(12 49 21)"/></svg>',
    headphones: '<svg viewBox="0 0 64 40" width="76" height="48" aria-hidden="true"><path d="M17 26a15 15 0 0 1 30 0" stroke="#1d2b44" stroke-width="4" fill="none" stroke-linecap="round"/><rect x="12" y="22" width="10" height="16" rx="4.5" fill="#ffcf4a"/><rect x="42" y="22" width="10" height="16" rx="4.5" fill="#ffcf4a"/></svg>'
  };

  function specText(field, v) {
    if (v === null || v === undefined) return "Not listed";
    if (v === true) return "Yes";
    if (v === false) return "No";
    const unit = (RULES.fields[field] || {}).unit;
    if (field === "storage_gb" && v >= 1024) return (v / 1024) + " TB";
    if (field === "style") return v[0].toUpperCase() + v.slice(1);
    return unit ? `${v} ${unit}` : String(v);
  }
  const label = f => (RULES.fields[f] || { label: f }).label;

  // ---------- boot ----------
  async function boot() {
    const [c, r] = await Promise.all([fetch("data/catalog.json").then(x => x.json()), fetch("data/rules.json").then(x => x.json())]);
    CAT = c; RULES = r; PRODUCTS = Object.fromEntries(c.products.map(p => [p.id, p]));
    SIM = window.DeviceMatchSim.make(CAT, RULES);
    buildForm(); restoreForm(); renderTabs(); renderShop(); renderCompare();
    $("#catalog-line").textContent = `Catalog ${CAT.version}: ${CAT.products.length} devices. Prices are dated snapshots, not live inventory. Device Match does not sell devices: product links go to the retailer, where you make your own purchase.`;
    detectServer();
  }

  async function detectServer() {
    const ctl = new AbortController(); const t = setTimeout(() => ctl.abort(), 4000);
    try {
      const res = await fetch("api/health", { signal: ctl.signal });
      const j = await res.json();
      useServer = !!j.ok;
      $("#mode-label").textContent = j.mode === "live" ? "Live AI helpers (Gemini) on the server" : "Simulated agents on the server (no API key set)";
    } catch {
      useServer = false;
      $("#mode-label").textContent = "Simulated agent demo, running in your browser";
    } finally { clearTimeout(t); }
  }

  // ---------- form ----------
  function selectedCat() { return (document.querySelector('input[name="category"]:checked') || {}).value || "laptops"; }

  function buildForm() {
    $("#f-cat").innerHTML = Object.entries(RULES.categories).map(([k, c], i) =>
      `<label><input type="radio" name="category" id="f-cat-${k}" value="${k}"${i === 0 ? " checked" : ""}><span>${esc(c.label)}</span></label>`).join("");
    $("#f-cat").addEventListener("change", () => { fillCategory(); saveForm(); });
    fillCategory();
  }

  function fillCategory(keepUse, keepMust) {
    const c = RULES.categories[selectedCat()];
    $("#f-use").innerHTML = Object.entries(c.uses).map(([k, u]) => `<option value="${k}">${esc(u.label)}</option>`).join("");
    if (keepUse && c.uses[keepUse]) $("#f-use").value = keepUse;
    $("#f-must").innerHTML = Object.entries(c.features).map(([k, f]) =>
      `<label><input type="checkbox" id="f-must-${k}" value="${k}"${keepMust && keepMust.includes(k) ? " checked" : ""}> ${esc(f.label)}</label>`).join("");
  }

  function readForm() {
    return {
      category: selectedCat(),
      budget: Number($("#f-budget").value),
      use: $("#f-use").value,
      must_haves: [...document.querySelectorAll("#f-must input:checked")].map(i => i.value)
    };
  }

  // ---------- read aloud (browser text-to-speech, no API needed) ----------
  const SPEAK_KEY = "devicematch.speak.v1";
  const TTS = "speechSynthesis" in window && "SpeechSynthesisUtterance" in window ? window.speechSynthesis : null;
  let speakingBtn = null;
  function pickVoice() {
    const vs = TTS.getVoices().filter(v => /^en(-|_|$)/i.test(v.lang));
    const prefs = [/natural/i, /google us english/i, /aria|jenny|guy/i, /samantha|ava|allison/i, /en-us/i];
    for (const p of prefs) { const v = vs.find(v => p.test(v.name) || p.test(v.lang)); if (v) return v; }
    return vs[0] || null;
  }
  function markSpeaking(btn) {
    document.querySelectorAll(".speak[aria-pressed=true]").forEach(b => { b.textContent = "Read aloud"; b.setAttribute("aria-pressed", "false"); b.closest(".msg").classList.remove("speaking"); });
    speakingBtn = btn || null;
    if (btn) { btn.textContent = "Stop"; btn.setAttribute("aria-pressed", "true"); btn.closest(".msg").classList.add("speaking"); }
  }
  function speak(text, btn) {
    if (!TTS || !text) return;
    TTS.cancel();
    // Speak sentence by sentence: long single utterances can stall in some browsers.
    const parts = text.split(/(?<=[.!?])\s+/).filter(Boolean);
    const voice = pickVoice();
    parts.forEach((p, i) => {
      const u = new SpeechSynthesisUtterance(p.trim().replace(/\$(\d[\d,]*)/g, "$1 dollars"));
      if (voice) { u.voice = voice; u.lang = voice.lang; }
      if (i === 0) u.onstart = () => markSpeaking(btn);
      if (i === parts.length - 1) { u.onend = () => markSpeaking(null); u.onerror = () => markSpeaking(null); }
      TTS.speak(u);
    });
  }
  function stopSpeaking() { if (TTS) TTS.cancel(); markSpeaking(null); }
  if (TTS) {
    $("#speak-opt").hidden = false;
    try { const v = localStorage.getItem(SPEAK_KEY); if (v !== null) $("#f-speak").checked = v === "1"; } catch { }
    $("#f-speak").addEventListener("change", e => {
      try { localStorage.setItem(SPEAK_KEY, e.target.checked ? "1" : "0"); } catch { }
      if (!e.target.checked) stopSpeaking();
    });
    TTS.getVoices();
    if ("onvoiceschanged" in TTS) TTS.onvoiceschanged = () => TTS.getVoices();
    window.addEventListener("pagehide", () => TTS.cancel());
  }
  document.addEventListener("click", e => {
    const b = e.target.closest(".speak"); if (!b) return;
    if (speakingBtn === b) stopSpeaking(); else speak(b.closest(".msg").querySelector("p").textContent, b);
  });

  // ---------- conversation ----------
  const convo = [];                       // [{role, text}] sent to the server for context
  const ctx = { needs: null, pick_ids: [], cards: [] };
  function chipsHTML(products) {
    if (!products || !products.length) return "";
    return `<ul class="chips prodchips">${products.map(p => `<li><a href="${esc(p.retailer_url)}" target="_blank" rel="noopener noreferrer">${esc(p.name)}</a> · ${money(p.price_usd)} <span class="muted">(${esc(day(p.price_date))})</span></li>`).join("")}</ul>`;
  }
  function addMsg(role, text, opt = {}) {
    const t = $("#thread");
    const el = document.createElement("div");
    el.className = "msg " + (role === "user" ? "me" : "bot");
    if (role === "user") el.innerHTML = `<p>${esc(text)}</p>`;
    else el.innerHTML = `<span class="avatar" aria-hidden="true">DM</span><div><b>${esc(opt.who || "Device Match assistant")}</b><p>${esc(text)}</p>${chipsHTML(opt.products)}${TTS ? '<button type="button" class="speak" aria-pressed="false">Read aloud</button>' : ""}</div>`;
    t.appendChild(el);
    if (!opt.noHistory) convo.push({ role, text });
    if (role !== "user" && opt.say && TTS && $("#f-speak").checked) speak(text, el.querySelector(".speak"));
    t.scrollTop = t.scrollHeight;
    return el;
  }
  function typing(on) {
    const old = $("#thread .typing"); if (old) old.remove();
    if (on) { $("#thread").insertAdjacentHTML("beforeend", '<div class="msg bot typing"><span class="avatar" aria-hidden="true">DM</span><div><span class="dots" aria-label="The assistant is typing"><i></i><i></i><i></i></span></div></div>'); $("#thread").scrollTop = 1e9; }
  }

  $("#composer").addEventListener("submit", async e => {
    e.preventDefault();
    const box = $("#c-text"), text = box.value.trim();
    if (!text) { box.focus(); return; }
    stopSpeaking(); box.value = "";
    addMsg("user", text);
    $("#c-send").disabled = true; typing(true);
    let out = null;
    try {
      if (useServer) {
        const res = await fetch("api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ messages: convo.slice(-12), needs: ctx.needs, pick_ids: ctx.pick_ids }) });
        const j = await res.json().catch(() => ({}));
        if (j.simulated) out = localReply(text);
        else if (!res.ok) out = { reply: j.error || "Sorry, I couldn't answer just now. Please try again.", products: [], error: true };
        else out = j;
      } else out = localReply(text);
    } catch { out = localReply(text); }
    typing(false); $("#c-send").disabled = false;
    addMsg("assistant", out.reply, { products: out.products, say: true, noHistory: !!out.error,
      who: out.mode === "live" ? "Device Match assistant" : "Device Match assistant (simulated)" });
    box.focus();
  });

  // Voice input where the browser supports it (Chrome, Edge, Safari).
  const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (Rec) {
    const mic = $("#c-mic"); mic.hidden = false;
    let rec = null;
    mic.addEventListener("click", () => {
      if (rec) { rec.stop(); return; }
      stopSpeaking();
      rec = new Rec(); rec.lang = "en-US"; rec.interimResults = true; rec.maxAlternatives = 1;
      let finalText = "";
      rec.onresult = ev => {
        let interim = "";
        for (const r of ev.results) (r.isFinal ? (finalText = r[0].transcript) : (interim += r[0].transcript));
        $("#c-text").value = finalText || interim;
      };
      rec.onerror = ev => {
        const n = $("#c-note"); n.hidden = false;
        n.textContent = ev.error === "not-allowed" ? "Microphone access was blocked. Allow it in your browser's address bar to talk to the assistant." : "I didn't catch that. Try again, or type your question.";
      };
      rec.onend = () => {
        mic.textContent = "Speak"; mic.setAttribute("aria-pressed", "false"); mic.classList.remove("on"); rec = null;
        if (finalText.trim()) $("#composer").requestSubmit();
      };
      $("#c-note").hidden = true;
      mic.textContent = "Listening… tap to stop"; mic.setAttribute("aria-pressed", "true"); mic.classList.add("on");
      rec.start();
    });
  }

  // Built-in answers for the simulated demo (no model): catalog facts only.
  function localReply(q) {
    const t = q.toLowerCase();
    const catWord = /laptop|notebook|chromebook|macbook/.test(t) ? "laptops" : /tablet|ipad/.test(t) ? "tablets" : /headphone|earbud|airpod|buds/.test(t) ? "headphones" : null;
    const picks = ctx.pick_ids.map(i => PRODUCTS[i]);
    const useCat = catWord && (!picks.length || picks[0].category !== catWord);
    const pool = useCat ? CAT.products.filter(p => p.category === catWord && (!/under|below|budget/.test(t) || p.price_usd <= (Number((t.match(/\$?(\d{2,5})/) || [])[1]) || 1e9))) : picks;
    const scope = useCat ? `the ${RULES.categories[catWord].label.toLowerCase()} in our catalog` : "your matches";
    const chips = ps => ps.map(p => ({ id: p.id, name: p.name, price_usd: p.price_usd, price_date: p.price_date, retailer_url: p.retailer_url }));
    if (/^\s*(hi|hello|hey|yo|good (morning|afternoon|evening))\b/.test(t)) return { reply: "Hi! Tell me what you're shopping for in the form above, or ask me about price, weight, battery, screen, storage, or memory.", products: [] };
    const asks = [
      [/cheap|price|cost|afford|budget|less money|lower/, "price_usd", "lower", "lowest price"],
      [/light|weigh|carry|portable|heavy/, "weight", "lower", "lightest weight"],
      [/battery|charge|last/, "battery_hr", "higher", "longest battery life"],
      [/screen|display|bigger|large/, "screen_in", "higher", "biggest screen"],
      [/storage|space|gb of storage|files/, "storage_gb", "higher", "most storage"],
      [/ram|memory|multitask/, "ram_gb", "higher", "most memory"],
      [/noise|anc|quiet/, "anc", "true", "noise cancelling"],
    ];
    const hit = asks.find(a => a[0].test(t));
    if (hit && pool.length) {
      let [, field, better, what] = hit;
      if (field === "weight") field = pool[0].category === "headphones" ? "weight_g" : "weight_lb";
      const val = p => field === "price_usd" ? p.price_usd : p.specs[field];
      const known = pool.filter(p => val(p) !== null && val(p) !== undefined);
      if (!known.length) return { reply: `The catalog doesn't list that for ${scope}.`, products: [] };
      if (better === "true") {
        const yes = known.filter(p => val(p) === true);
        return yes.length ? { reply: `Of ${scope}, these have ${what}: ${yes.map(p => p.name).join(", ")}.`, products: chips(yes.slice(0, 4)) }
                          : { reply: `None of ${scope} have ${what}.`, products: [] };
      }
      const best = known.reduce((a, b) => (better === "lower" ? val(b) < val(a) : val(b) > val(a)) ? b : a);
      const shown = field === "price_usd" ? money(best.price_usd) : specText(field, val(best));
      return { reply: `Of ${scope}, the ${best.name} has the ${what} at ${shown}. It costs ${money(best.price_usd)}, recorded ${day(best.price_date)}.`, products: chips([best]) };
    }
    if (/why|top pick|recommend|best|which one|should i/.test(t) && ctx.cards.length) {
      const c = ctx.cards[0];
      return { reply: `My top pick is the ${c.name} at ${money(c.price_usd)}. ${c.reason} The trade-off: ${c.tradeoff}`, products: chips([PRODUCTS[c.id]]) };
    }
    if (!picks.length && !catWord) return { reply: "Fill in the form above and I'll find matches, then ask me about them here. You can also ask things like \"Which laptop has the longest battery?\"", products: [] };
    return { reply: "In this simulated demo I can answer questions about price, weight, battery, screen size, storage, memory, noise cancelling, or why I chose my top pick. The live version can handle any question.", products: [] };
  }

  function saveForm() { try { localStorage.setItem(STORE, JSON.stringify(readForm())); } catch { } }
  function restoreForm() {
    let s = null;
    try { s = JSON.parse(localStorage.getItem(STORE) || "null"); } catch { }
    if (!s || !RULES.categories[s.category]) return;
    const r = document.getElementById(`f-cat-${s.category}`); if (r) r.checked = true;
    if (s.budget) $("#f-budget").value = s.budget;
    fillCategory(s.use, s.must_haves || []);
  }
  $("#needs").addEventListener("change", e => { if (e.target.name !== "category") saveForm(); });

  $("#needs").addEventListener("submit", async e => {
    e.preventDefault();
    stopSpeaking();
    const n = readForm(), err = $("#f-error");
    err.hidden = true;
    if (!Number.isFinite(n.budget) || n.budget < 1 || n.budget > 10000) {
      err.textContent = "Enter a maximum budget between $1 and $10,000."; err.hidden = false; $("#f-budget").focus(); return;
    }
    saveForm();
    const opts = { seed_fault: $("#f-fault").value || null, one_pass: $("#f-onepass").checked };
    const btn = $("#f-go");
    btn.disabled = true; btn.innerHTML = '<span class="spin" aria-hidden="true"></span>Finder, Recommender, and Reviewer are working…';
    let result = null;
    try {
      result = useServer ? await askServer(n, opts) : SIM.run(n, opts);
    } catch (ex) {
      if (ex && ex.userMessage) { err.textContent = ex.userMessage; err.hidden = false; }
      else { result = SIM.run(n, opts); result.notice = (result.notice ? result.notice + " " : "") + "The server could not be reached, so this answer comes from the simulated agent demo."; }
    } finally {
      btn.disabled = false; btn.textContent = "Find devices";
    }
    if (result) { renderResults(result); $("#talk").scrollIntoView({ block: "start" }); $("#res-title").focus({ preventScroll: true }); }
  });

  async function askServer(n, opts) {
    const body = { ...n };
    if (opts.seed_fault) body.seed_fault = opts.seed_fault;
    if (opts.one_pass) body.one_pass = true;
    const ctl = new AbortController(); const t = setTimeout(() => ctl.abort(), 40000);
    try {
      const res = await fetch("api/recommend", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: ctl.signal });
      const j = await res.json().catch(() => ({}));
      if (!res.ok) { const e = new Error(j.error || "Request failed"); e.userMessage = j.error || "Something went wrong. Please try again."; throw e; }
      return j;
    } finally { clearTimeout(t); }
  }

  $("#edit-needs").addEventListener("click", () => { $("#assistant").scrollIntoView(); $("#f-budget").focus({ preventScroll: true }); });

  // ---------- results ----------
  function renderResults(r) {
    $("#results").hidden = false;
    $("#res-title").tabIndex = -1;
    const modeName = { live: "Live AI helpers", simulated: "Simulated agent demo", one_pass: "One-pass baseline" }[r.mode] || r.mode;
    const review = { approved: "Approved", "approved after revision": "Approved after revision", "approved with notes": "Approved with reviewer notes", fallback: "Fallback: not approved", "not run": "Not needed", "server checks only": "Server checks passed", "server checks failed": "Server checks failed" }[r.review_status] || r.review_status;
    const rows = [["Mode", modeName], ["Rounds", `${r.rounds} of 2`], ["Review", review], ["AI calls", `${r.calls} of 6`], ["Time", `${(r.elapsed_ms / 1000).toFixed(1)} s`], ["Eligible devices", r.eligible_count]];
    if (r.seeded_fault) rows.push(["Seeded failure", r.seeded_fault.replace(/_/g, " ")]);
    $("#checklist").innerHTML = rows.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("");

    const note = $("#res-notice");
    note.hidden = !r.notice; note.textContent = r.notice || "";

    const body = $("#res-body");
    const cat = RULES.categories[r.needs.category];
    lastAsk = renderChat(r, cat);
    if (r.status === "no_match") {
      $("#res-title").textContent = "No devices match yet";
      body.innerHTML = `<div class="empty"><p><b>Nothing in our ${esc(cat.label.toLowerCase())} catalog meets all of your needs.</b> The assistant stopped before calling the AI helpers. Here is what limited the search:</p>
        <ul>${(r.no_match_reasons || []).map(x => `<li>${esc(x)}</li>`).join("")}</ul>
        <button class="primary" type="button" id="empty-edit" style="width:auto">Edit needs</button></div>`;
      $("#empty-edit").addEventListener("click", () => $("#edit-needs").click());
    } else {
      const n = r.results.length;
      $("#res-title").textContent = r.status === "fallback" ? "Basic matches from the catalog" : `Your ${n === 1 ? "match" : "top " + n + " matches"}`;
      const few = r.eligible_count < 3 ? `<p class="muted">Only ${r.eligible_count} device${r.eligible_count === 1 ? "" : "s"} in the catalog meet${r.eligible_count === 1 ? "s" : ""} all of your needs, so we show ${r.eligible_count === 1 ? "just that one" : "only those"}.</p>` : "";
      body.innerHTML = few + `<div class="cards n${n}">${r.results.map(c => resultCard(c, r)).join("")}</div>`;
    }

    $("#trace").innerHTML = (r.trace || []).map(t => {
      const ids = t.candidate_ids || t.draft_ids;
      const idsLine = ids ? `<div class="muted small">${t.candidate_ids ? "Candidates" : "Draft"}: ${ids.map(i => esc(PRODUCTS[i] ? PRODUCTS[i].name : i + " (not in catalog)")).join(", ")}</div>` : "";
      const vText = { approve: "Approved", approve_notes: "Approved with notes", revise: "Sent back" }[t.verdict];
      const verdict = t.verdict ? ` <span class="v-${t.verdict === "revise" ? "revise" : "approve"}">${vText}</span>` : "";
      const seeded = t.seeded_fault ? `<div class="small">Seeded test failure: <span class="code">${esc(t.seeded_fault)}</span></div>` : "";
      const issues = (t.issues || []).length ? `<ul>${t.issues.map(i => `<li><span class="code">${esc(i.code)}</span> ${esc(i.message)}${i.suggestion ? ` <span class="muted">Fix: ${esc(i.suggestion)}</span>` : ""}</li>`).join("")}</ul>` : "";
      return `<li><div class="who">${esc(t.agent)}<small>${t.round ? "Round " + esc(t.round) : "Before AI"}</small></div><div>${esc(t.summary)}${verdict}${idsLine}${seeded}${issues}</div></li>`;
    }).join("");
    $("#trace-box").open = r.rounds > 1 || !!r.seeded_fault;
    bindCompareButtons($("#res-body"));
  }

  function askText(n, cat) {
    const must = n.must_haves.map(k => cat.features[k].label);
    return `I'm looking for ${cat.label.toLowerCase()} for ${cat.uses[n.use].label.toLowerCase()}, up to ${money(n.budget)}` +
      (must.length ? `. Must-haves: ${must.join(", ")}.` : ".");
  }
  function renderChat(r, cat) {
    const who = { live: "Device Match assistant", simulated: "Device Match assistant (simulated)", one_pass: "Device Match assistant (one-pass)" }[r.mode] || "Device Match assistant";
    ctx.needs = r.needs; ctx.pick_ids = r.results.map(c => c.id); ctx.cards = r.results;
    const me = addMsg("user", askText(r.needs, cat));
    if (r.assistant_message) addMsg("assistant", r.assistant_message, { who, say: true });
    return me;
  }

  function resultCard(c, r) {
    const top = c.id === r.top_pick_id && r.status !== "fallback";
    const order = RULES.categories[c.category].spec_order.filter(f => c.specs[f] !== null && c.specs[f] !== undefined && f !== "os");
    const cited = new Set(c.evidence || []);
    const chips = order.slice(0, 5).map(f => `<li class="${cited.has(f) ? "cited" : ""}" title="${cited.has(f) ? "Cited by the AI helpers" : ""}">${esc(label(f))}: ${esc(specText(f, c.specs[f]))}</li>`).join("");
    return `<article class="pick${top ? " top" : ""}">
      ${top ? '<span class="badge">Top pick for you</span>' : `<span class="rankno">#${esc(c.rank)}</span>`}
      <h3>${esc(c.name)}</h3>
      <div><span class="price">${money(c.price_usd)}</span> <span class="date">recorded ${esc(day(c.price_date))}</span></div>
      <p class="why">${esc(c.reason)}</p>
      <p class="trade"><b>Trade-off:</b> ${esc(c.tradeoff)}</p>
      <ul class="chips" aria-label="Key specs">${chips}</ul>
      <div class="acts">
        <a href="${esc(c.retailer_url)}" target="_blank" rel="noopener noreferrer">View source</a>
        <a href="${esc(c.manufacturer_url)}" target="_blank" rel="noopener noreferrer">Specs</a>
        ${cmpButton(c.id)}
      </div>
    </article>`;
  }

  // ---------- shop ----------
  function renderTabs() {
    $("#tabs").innerHTML = Object.entries(RULES.categories).map(([k, c]) =>
      `<button type="button" role="tab" id="tab-${k}" aria-selected="${k === st.shop}" data-cat="${k}">${esc(c.label)}</button>`).join("");
    $("#tabs").onclick = e => { const b = e.target.closest("button"); if (b) { st.shop = b.dataset.cat; renderTabs(); renderShop(); } };
    $("#tabs").onkeydown = e => {
      if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
      const keys = Object.keys(RULES.categories); let i = keys.indexOf(st.shop);
      i = (i + (e.key === "ArrowRight" ? 1 : keys.length - 1)) % keys.length;
      st.shop = keys[i]; renderTabs(); renderShop(); $(`#tab-${st.shop}`).focus();
    };
  }

  function renderShop() {
    const items = CAT.products.filter(p => p.category === st.shop).sort((a, b) => a.price_usd - b.price_usd);
    $("#cat-note").textContent = `${items.length} ${RULES.categories[st.shop].label.toLowerCase()}, lowest price first. Prices recorded ${day(items[0].price_date)}.`;
    $("#grid").setAttribute("aria-labelledby", `tab-${st.shop}`);
    $("#grid").innerHTML = items.map(p => {
      const order = RULES.categories[p.category].spec_order.filter(f => f !== "os").slice(0, 3);
      return `<article class="prod">
        <div class="art">${ICONS[p.category]}</div>
        <h3>${esc(p.name)}</h3>
        <div class="price">${money(p.price_usd)}</div>
        <ul class="chips">${order.map(f => `<li>${esc(label(f))}: ${esc(specText(f, p.specs[f]))}</li>`).join("")}</ul>
        <div class="acts"><button type="button" data-detail="${esc(p.id)}">Details</button>${cmpButton(p.id)}</div>
      </article>`;
    }).join("");
    bindCompareButtons($("#grid"));
  }

  document.addEventListener("click", e => {
    const b = e.target.closest("[data-detail]");
    if (b) openDetail(b.dataset.detail);
  });

  function openDetail(id) {
    const p = PRODUCTS[id]; if (!p) return;
    const rows = RULES.categories[p.category].spec_order.map(f => `<tr><th scope="row">${esc(label(f))}</th><td>${esc(specText(f, p.specs[f]))}</td></tr>`).join("");
    $("#d-body").innerHTML = `<h2 id="d-name">${esc(p.name)}</h2>
      <p><span class="price">${money(p.price_usd)}</span> <span class="date">price recorded ${esc(day(p.price_date))}</span></p>
      <table><tbody>${rows}</tbody></table>
      <div class="acts"><a href="${esc(p.retailer_url)}" target="_blank" rel="noopener noreferrer">Retailer listing</a>
      <a href="${esc(p.manufacturer_url)}" target="_blank" rel="noopener noreferrer">Manufacturer specs</a>${cmpButton(p.id)}</div>
      <p class="muted small">"Not listed" means the catalog has no verified value, so this device never qualifies for that must-have.</p>`;
    bindCompareButtons($("#d-body"));
    $("#detail").showModal();
  }

  // ---------- compare ----------
  function cmpButton(id) {
    const on = st.compare.includes(id);
    return `<button type="button" class="${on ? "on" : ""}" data-cmp="${esc(id)}" aria-pressed="${on}">${on ? "In compare" : "Compare"}</button>`;
  }
  function bindCompareButtons(root) {
    root.querySelectorAll("[data-cmp]").forEach(b => b.onclick = () => toggleCompare(b.dataset.cmp));
  }
  function refreshCompareButtons() {
    document.querySelectorAll("[data-cmp]").forEach(b => {
      if (b.closest("#cmp-table")) return;
      const on = st.compare.includes(b.dataset.cmp);
      b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); b.textContent = on ? "In compare" : "Compare";
    });
  }

  let cmpNote = "";
  function toggleCompare(id) {
    const p = PRODUCTS[id];
    cmpNote = "";
    if (st.compare.includes(id)) st.compare = st.compare.filter(x => x !== id);
    else {
      if (st.compare.length && PRODUCTS[st.compare[0]].category !== p.category) {
        st.compare = []; cmpNote = `Started a new comparison for ${RULES.categories[p.category].label.toLowerCase()}. `;
      }
      if (st.compare.length >= 3) { cmpNote = `Compare holds three devices, so ${PRODUCTS[st.compare[0]].name} was removed. `; st.compare.shift(); }
      st.compare.push(id);
    }
    renderCompare(); refreshCompareButtons();
  }

  function renderCompare() {
    $("#cmp-count").textContent = st.compare.length;
    const t = $("#cmp-table"), msg = $("#cmp-msg");
    if (!st.compare.length) { t.hidden = true; msg.textContent = cmpNote + "Add up to three devices from the same category with the Compare buttons."; return; }
    const ps = st.compare.map(i => PRODUCTS[i]);
    const order = RULES.categories[ps[0].category].spec_order;
    msg.textContent = cmpNote + (ps.length < 3 ? `${ps.length} of 3 added. ` : "") + "The best value in each row is highlighted.";
    const best = f => {
      const better = f === "price_usd" ? "lower" : RULES.fields[f].better;
      const vals = ps.map(p => f === "price_usd" ? p.price_usd : p.specs[f]).filter(v => v !== null && v !== undefined);
      if (ps.length < 2 || !vals.length || better === "none") return null;
      if (better === "true") return vals.includes(true) && vals.includes(false) ? true : null;
      const b = better === "lower" ? Math.min(...vals) : Math.max(...vals);
      return vals.every(v => v === b) ? null : b;
    };
    const cell = (f, v, txt) => { const b = best(f); return `<td class="${b !== null && v === b ? "best" : ""}">${esc(txt)}</td>`; };
    t.innerHTML = `<thead><tr><th scope="col">Device</th>${ps.map(p => `<th scope="col">${esc(p.name)}</th>`).join("")}</tr></thead><tbody>
      <tr><th scope="row">Price</th>${ps.map(p => cell("price_usd", p.price_usd, money(p.price_usd))).join("")}</tr>
      <tr><th scope="row">Price date</th>${ps.map(p => `<td>${esc(day(p.price_date))}</td>`).join("")}</tr>
      ${order.map(f => `<tr><th scope="row">${esc(label(f))}</th>${ps.map(p => cell(f, p.specs[f], specText(f, p.specs[f]))).join("")}</tr>`).join("")}
      <tr><th scope="row">Sources</th>${ps.map(p => `<td><a href="${esc(p.retailer_url)}" target="_blank" rel="noopener noreferrer">Retailer</a> · <a href="${esc(p.manufacturer_url)}" target="_blank" rel="noopener noreferrer">Specs</a></td>`).join("")}</tr>
      <tr><th scope="row"></th>${ps.map(p => `<td><button type="button" data-cmp="${esc(p.id)}" class="on" aria-pressed="true">Remove</button></td>`).join("")}</tr>
    </tbody>`;
    t.hidden = false;
    t.querySelectorAll("[data-cmp]").forEach(b => b.onclick = () => toggleCompare(b.dataset.cmp));
  }

  boot().catch(() => {
    document.querySelector("#grid").textContent = "The catalog could not be loaded. Refresh the page to try again.";
  });
}
