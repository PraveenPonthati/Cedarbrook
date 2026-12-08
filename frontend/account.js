/* Caller page, signed-in extras: the appointment slip after a booking, and "My history" (bookings + calls). */
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const DATE = new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  const SHORT = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric" });
  const CLOCK = new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit" });
  const at = (iso, hhmm) => new Date(`${iso}T${hhmm}:00+05:30`);
  const fmtTime = (hhmm) => CLOCK.format(at("2026-01-01", hhmm));

  // "Conversation" button shows how many lines there are
  const list = $("history");
  new MutationObserver(() => { $("histCount").textContent = list.children.length; }).observe(list, { childList: true });

  /* ------------------------------------------------------------ the appointment slip */
  const STAMP = {
    book: ["Confirmed", "good"], reschedule: ["Rescheduled", "good"], cancel: ["Cancelled", "void"],
  };
  function barcode(seed) {
    let h = 0; for (const ch of seed) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
    let bars = "", x = 0;
    for (let i = 0; i < 46; i++) { h = (h * 1103515245 + 12345) >>> 0; const w = 1 + (h % 3); if (i % 2 === 0) bars += `<rect x="${x}" y="0" width="${w}" height="34"/>`; x += w + 1; }
    return `<svg class="barcode" viewBox="0 0 ${x} 34" preserveAspectRatio="none" aria-hidden="true">${bars}</svg>`;
  }
  function slipHTML(r) {
    const action = r.action || (r.status === "cancelled" ? "cancel" : "book");
    const [stamp, tone] = STAMP[action] || STAMP.book;
    const when = at(r.date, r.time);
    const booked = new Date((r.updated_at || r.booked_at) * 1000);
    return `
      <article class="slip ${tone === "void" ? "void" : ""}" aria-label="Appointment slip">
        <header class="slip-head">
          <span class="slip-logo"><svg viewBox="0 0 24 24"><path d="M10 3h4v7h7v4h-7v7h-4v-7H3v-4h7z"/></svg></span>
          <div><b>Cedarbrook Hospital</b><span>OPD appointment slip · Pune</span></div>
          <div class="slip-no"><span>Slip no.</span><b>${esc(r.appointment_id)}</b></div>
        </header>
        <div class="slip-when">
          <div><span>Date</span><b>${esc(DATE.format(when))}</b></div>
          <div><span>Time</span><b>${esc(fmtTime(r.time))}</b></div>
        </div>
        <dl class="slip-grid">
          <div><dt>Patient</dt><dd>${esc(r.patient_name)}${r.age != null ? `, ${esc(r.age)} yrs` : ""}</dd></div>
          <div><dt>Patient ID</dt><dd>${esc(r.patient_id || "-")}</dd></div>
          <div><dt>Doctor</dt><dd>${esc(r.doctor)}</dd></div>
          <div><dt>Department</dt><dd>${esc(r.department)}</dd></div>
          <div><dt>Consultation fee</dt><dd>₹${esc(r.fee_inr)} · pay at the hospital</dd></div>
          <div><dt>Mobile</dt><dd>•••••• ${esc(r.phone_last4 || "")}</dd></div>
        </dl>
        <div class="slip-tear" aria-hidden="true"></div>
        <section class="slip-notes">
          <b>Before your visit</b>
          <ol>
            <li>Arrive <strong>15 minutes early</strong> at the OPD reception, ground floor.</li>
            <li>Bring this slip or your patient ID, a photo ID, and any previous prescriptions or reports.</li>
            <li>Pay the fee at the hospital counter (cash, UPI or card). We never take payment on the phone.</li>
            <li>To move or cancel, call this line again. The OPD is closed on Sundays.</li>
            <li>Feeling very unwell? Don't wait for your slot: call <strong>108</strong> or come to Emergency.</li>
          </ol>
        </section>
        <footer class="slip-foot">
          ${barcode(r.appointment_id)}
          <span>Issued ${esc(SHORT.format(booked))}, ${esc(CLOCK.format(booked))} · Booked by the Cedarbrook phone assistant</span>
        </footer>
        <div class="stamp ${tone}" aria-label="${esc(stamp)}"><span>${esc(stamp)}</span><small>Cedarbrook OPD</small></div>
      </article>`;
  }

  const modal = document.createElement("div");
  modal.className = "slip-modal"; modal.hidden = true;
  modal.innerHTML = `<div class="slip-backdrop" data-close></div>
    <div class="slip-wrap" role="dialog" aria-modal="true" aria-label="Your appointment slip">
      <div class="slip-slot" aria-hidden="true"></div>
      <div class="slip-stage" id="slipStage"></div>
      <div class="slip-actions"><button type="button" data-print>Print or save as PDF</button><button type="button" class="ghost" data-close>Close</button></div>
    </div>`;
  document.body.append(modal);
  modal.addEventListener("click", (e) => {
    if (e.target.closest("[data-close]")) closeSlip();
    if (e.target.closest("[data-print]")) window.print();
  });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !modal.hidden) closeSlip(); });
  let lastFocus = null;
  function openSlip(r) {
    lastFocus = document.activeElement;
    $("slipStage").innerHTML = slipHTML(r);
    modal.hidden = false;
    document.body.classList.add("slip-open");
    requestAnimationFrame(() => modal.classList.add("show"));
    modal.querySelector("[data-print]").focus();
  }
  function closeSlip() {
    modal.classList.remove("show");
    document.body.classList.remove("slip-open");
    setTimeout(() => { modal.hidden = true; lastFocus?.focus?.(); }, 250);
  }
  window.openSlip = openSlip;

  // after a call: open the slip for what that call booked / moved / cancelled
  window.showSlipForCall = async (id, outcomeBox) => {
    for (let i = 0; i < 6; i++) {
      try {
        const r = await fetch(`/api/patient/calls/${encodeURIComponent(id)}`);
        if (r.ok) {
          const d = await r.json();
          const last = (d.receipts || []).at(-1);
          if (last) {
            openSlip(last);
            if (outcomeBox && !outcomeBox.querySelector(".view-slip")) {
              const b = document.createElement("button");
              b.type = "button"; b.className = "view-slip"; b.textContent = "View appointment slip";
              b.addEventListener("click", () => openSlip(last));
              outcomeBox.append(b);
            }
            loadHistory(id);
            return;
          }
        }
      } catch {}
      await new Promise((res) => setTimeout(res, 700));
    }
  };

  /* ------------------------------------------------------------ My history */
  const TAG = {
    booked: ["Booked", "good"], rescheduled: ["Moved", "good"], cancelled: ["Cancelled", "warn"],
    transferred: ["Sent to staff", "alert"], no_action: ["No booking", "muted"], abandoned: ["Hung up", "muted"],
    live: ["In progress", "muted"],
  };
  const drawer = document.createElement("aside");
  drawer.className = "hist-drawer"; drawer.hidden = true;
  drawer.setAttribute("aria-label", "My history");
  drawer.innerHTML = `
    <div class="hist-backdrop" data-hclose></div>
    <div class="hist-panel" role="dialog" aria-modal="true" aria-labelledby="histTitle">
      <header class="hist-head">
        <div><h2 id="histTitle">My history</h2><p id="histSub">Loading…</p></div>
        <button type="button" class="x" data-hclose aria-label="Close">×</button>
      </header>
      <div class="hist-tabs" role="tablist">
        <button role="tab" aria-selected="true" data-htab="appts">Appointments <b id="nA">0</b></button>
        <button role="tab" aria-selected="false" data-htab="calls">Calls <b id="nC">0</b></button>
      </div>
      <div class="hist-filters">
        <input type="search" id="hq" placeholder="Search doctor, department, words said…" aria-label="Search history">
        <label>From <input type="date" id="hfrom"></label>
        <label>To <input type="date" id="hto"></label>
      </div>
      <div class="hist-tags" id="htags"></div>
      <ol class="hist-list" id="hlist"></ol>
    </div>`;
  document.body.append(drawer);

  let data = { calls: [], appointments: [] }, tab = "appts", tagFilter = "all";
  const callText = {}; // call_id -> conversation text, for search
  const NOW = () => (window.cbNow ? window.cbNow() : Date.now());
  // the card follows the clock: re-check every 30 s and whenever the clock re-syncs
  const recheck = () => { if (latest && at(latest.date, latest.time).getTime() <= NOW()) renderLatest(); };
  setInterval(recheck, 30000);
  window.addEventListener("cb-clock", recheck);

  /* ------------------------------------------------------------ latest booking card on the home page */
  const DAYS = (iso) => {
    const today = new Date(new Date(NOW()).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }) + "T00:00:00+05:30");
    return Math.round((new Date(`${iso}T00:00:00+05:30`) - today) / 86400000);
  };
  const untilLabel = (iso) => { const n = DAYS(iso); return n < 0 ? "Past" : n === 0 ? "Today" : n === 1 ? "Tomorrow" : `In ${n} days`; };
  let latest = null;
  // only bookings still ahead: once the appointment time has passed it leaves the home page (it stays in My history)
  const upcoming = () => data.appointments.filter((a) => a.status !== "cancelled" && at(a.date, a.time).getTime() > NOW());
  function renderLatest(freshCall) {
    const box = $("latest");
    if (!box) return;
    latest = upcoming().sort((a, b) => Math.max(b.updated_at || 0, b.booked_at || 0) - Math.max(a.updated_at || 0, a.booked_at || 0))[0] || null;
    const fresh = !!(latest && freshCall && latest.call_id === freshCall);
    $("lbEyebrow").textContent = fresh ? "Just booked" : "Your latest booking";
    const tag = $("lbTag");
    if (!latest) {
      tag.hidden = true;
      $("lbBody").innerHTML = data.appointments.length
        ? `<p class="lb-empty"><b>No upcoming bookings</b>Past and cancelled visits are in My history. Start a call to book the next one.</p>`
        : `<p class="lb-empty"><b>No bookings yet</b>Start a call and your appointment will show up here, with its slip.</p>`;
      box.classList.remove("fresh");
      return;
    }
    const when = at(latest.date, latest.time);
    tag.hidden = false; tag.className = "tag good"; tag.textContent = "Upcoming";
    const calls = data.calls.length, appts = data.appointments.length;
    $("lbBody").innerHTML = `
      <div class="lb-main">
        <div class="lb-cal" aria-hidden="true"><span>${esc(when.toLocaleString("en-IN", { month: "short", timeZone: "Asia/Kolkata" }))}</span>
          <b>${esc(Number(latest.date.slice(8)))}</b><small>${esc(when.toLocaleString("en-IN", { weekday: "short", timeZone: "Asia/Kolkata" }))}</small></div>
        <div><b class="lb-doc">${esc(latest.doctor)}</b><span class="lb-sub">${esc(latest.department)}</span>
          <span class="lb-when">${esc(fmtTime(latest.time))}<i>${esc(untilLabel(latest.date))}</i></span></div>
      </div>
      <dl class="lb-meta">
        <div><dt>Slip no.</dt><dd>${esc(latest.appointment_id)}</dd></div>
        <div><dt>Patient</dt><dd>${esc(latest.patient_name)} · ${esc(latest.patient_id || "-")}</dd></div>
      </dl>
      <div class="lb-btns"><button type="button" id="lbSlip">View slip</button><button type="button" class="ghost" id="lbAll">All history</button></div>
      <p class="lb-foot">${appts} appointment${appts === 1 ? "" : "s"} · ${calls} call${calls === 1 ? "" : "s"} on this account</p>`;
    $("lbSlip").addEventListener("click", () => openSlip(latest));
    $("lbAll").addEventListener("click", () => openHistory());
    if (fresh && box.dataset.fresh !== freshCall) {  // animate once per call
      box.dataset.fresh = freshCall;
      box.classList.remove("fresh"); void box.offsetWidth; box.classList.add("fresh");
    }
  }

  // after a call: the record and booking land a moment after hang-up, so look a few times
  window.refreshLatest = async (callId) => {
    for (let i = 0; i < 6; i++) {
      await loadHistory(callId);
      if (latest && latest.call_id === callId) return;
      if (data.calls.some((c) => c.call_id === callId && c.outcome && c.outcome !== "live")) return;
      await new Promise((res) => setTimeout(res, 900));
    }
  };

  async function loadHistory(freshCall) {
    try {
      const r = await fetch("/api/patient/history", { cache: "no-store" });
      if (!r.ok) return;
      data = await r.json();
      renderLatest(freshCall);
      const booked = data.calls.filter((c) => ["booked", "rescheduled"].includes(c.outcome)).length;
      $("histSub").textContent = `${data.appointments.length} appointment${data.appointments.length === 1 ? "" : "s"} · ${data.calls.length} call${data.calls.length === 1 ? "" : "s"} · ${booked} successful`;
      $("nA").textContent = data.appointments.length; $("nC").textContent = data.calls.length;
      render();
    } catch {}
  }
  const dayOf = (ts) => new Date(ts * 1000).toISOString().slice(0, 10);
  function inRange(iso) {
    const f = $("hfrom").value, t = $("hto").value;
    return (!f || iso >= f) && (!t || iso <= t);
  }
  function apptState(a) {
    if (a.status === "cancelled") return ["Cancelled", "warn"];
    return at(a.date, a.time).getTime() < NOW() ? ["Visited / past", "muted"] : ["Upcoming", "good"];
  }
  function tagsFor() {
    const items = tab === "appts"
      ? [["all", "All"], ["Upcoming", "Upcoming"], ["Visited / past", "Past"], ["Cancelled", "Cancelled"]]
      : [["all", "All"], ...Object.entries(TAG).filter(([k]) => k !== "live").map(([k, v]) => [k, v[0]])];
    $("htags").innerHTML = items.map(([k, label]) =>
      `<button type="button" data-tag="${k}" aria-pressed="${k === tagFilter}">${esc(label)}</button>`).join("");
  }
  function render() {
    tagsFor();
    const q = $("hq").value.trim().toLowerCase();
    let html = "";
    if (tab === "appts") {
      const rows = data.appointments.filter((a) => {
        const [state] = apptState(a);
        return (tagFilter === "all" || state === tagFilter) && inRange(a.date) &&
          (!q || [a.doctor, a.department, a.appointment_id, a.patient_name, a.date].join(" ").toLowerCase().includes(q));
      });
      html = rows.map((a, i) => {
        const [state, tone] = apptState(a);
        const when = at(a.date, a.time);
        return `<li style="--i:${Math.min(i, 10)}"><div class="hrow">
            <div class="cal"><b>${when.getDate()}</b><span>${when.toLocaleString("en-IN", { month: "short" })}</span></div>
            <div class="hmain"><b>${esc(a.doctor)}</b><span>${esc(a.department)} · ${esc(DATE.format(when))}, ${esc(fmtTime(a.time))}</span>
              <span class="small">${esc(a.patient_name)} · ${esc(a.appointment_id)}</span></div>
            <span class="tag ${tone}">${esc(state)}</span></div>
          <div class="hbtns"><button type="button" data-slip="${esc(a.appointment_id)}">View slip</button></div></li>`;
      }).join("");
    } else {
      const rows = data.calls.filter((c) => (tagFilter === "all" || c.outcome === tagFilter) && inRange(dayOf(c.started_at)) &&
        (!q || [c.summary, c.outcome, callText[c.call_id] || ""].join(" ").toLowerCase().includes(q)));
      html = rows.map((c, i) => {
        const [label, tone] = TAG[c.outcome] || [c.outcome, "muted"];
        const t = new Date(c.started_at * 1000);
        const dur = c.duration_s ? `${Math.floor(c.duration_s / 60)}m ${Math.round(c.duration_s % 60)}s` : "";
        const hasSlip = c.actions && c.actions.length;
        return `<li style="--i:${Math.min(i, 10)}"><div class="hrow">
            <div class="cal"><b>${t.getDate()}</b><span>${t.toLocaleString("en-IN", { month: "short" })}</span></div>
            <div class="hmain"><b>${esc(CLOCK.format(t))}${dur ? ` · ${esc(dur)}` : ""}</b>
              <span>${esc((c.summary || "No details").replace(/^Caller\s+/, "").replace(/^./, (x) => x.toUpperCase()))}</span>
              <span class="small">${(c.language || []).map((l) => ({ en: "English", hi: "हिन्दी", mr: "मराठी" }[l] || l)).join(" · ")}</span></div>
            <span class="tag ${tone}">${esc(label)}</span></div>
          <div class="hbtns"><button type="button" class="fold-btn" aria-expanded="false" aria-controls="fold-${esc(c.call_id)}" data-conv="${esc(c.call_id)}">Conversation <b>${c.lines}</b><i class="chev" aria-hidden="true"></i></button>
            ${hasSlip ? `<button type="button" data-cslip="${esc(c.call_id)}">Slip</button>` : ""}</div>
          <div class="fold" id="fold-${esc(c.call_id)}"><div class="fold-in"><ol class="conv" id="conv-${esc(c.call_id)}"></ol></div></div></li>`;
      }).join("");
    }
    $("hlist").innerHTML = html || `<li class="empty">Nothing here yet${tab === "appts" ? ". Book your first appointment with a call." : "."}</li>`;
  }

  async function showConversation(id, btn) {
    const box = document.getElementById(`conv-${id}`), fold = document.getElementById(`fold-${id}`);
    if (!box || !fold) return;
    if (fold.classList.contains("open")) { fold.classList.remove("open"); btn.setAttribute("aria-expanded", "false"); return; }
    if (!box.children.length) {
      btn.disabled = true;
      try {
        const d = await (await fetch(`/api/patient/calls/${encodeURIComponent(id)}`)).json();
        callText[id] = d.transcript.map((t) => t.text).join(" ");
        box.innerHTML = d.transcript.map((t) => `<li class="${t.role === "agent" ? "bot" : "you"}">
          <span>${t.role === "agent" ? "Assistant" : "You"} · ${esc(CLOCK.format(new Date(t.ts * 1000)))}</span>${esc(t.text)}</li>`).join("")
          || `<li class="bot">No conversation was recorded.</li>`;
      } finally { btn.disabled = false; }
    }
    void fold.offsetWidth; // so the first open animates too
    fold.classList.add("open"); btn.setAttribute("aria-expanded", "true");
  }

  drawer.addEventListener("click", async (e) => {
    if (e.target.closest("[data-hclose]")) return closeHistory();
    const t = e.target.closest("[data-htab]");
    if (t) {
      tab = t.dataset.htab; tagFilter = "all";
      drawer.querySelectorAll("[data-htab]").forEach((b) => b.setAttribute("aria-selected", String(b === t)));
      return render();
    }
    const tag = e.target.closest("[data-tag]");
    if (tag) { tagFilter = tag.dataset.tag; return render(); }
    const slip = e.target.closest("[data-slip]");
    if (slip) { const a = data.appointments.find((x) => x.appointment_id === slip.dataset.slip); if (a) openSlip(a); return; }
    const cslip = e.target.closest("[data-cslip]");
    if (cslip) {
      const d = await (await fetch(`/api/patient/calls/${encodeURIComponent(cslip.dataset.cslip)}`)).json();
      const last = (d.receipts || []).at(-1); if (last) openSlip(last); return;
    }
    const conv = e.target.closest("[data-conv]");
    if (conv) showConversation(conv.dataset.conv, conv);
  });
  ["hq", "hfrom", "hto"].forEach((id) => $(id).addEventListener("input", render));

  function openHistory() {
    drawer.hidden = false;
    requestAnimationFrame(() => drawer.classList.add("show"));
    loadHistory();
    $("hq").focus();
  }
  function closeHistory() {
    drawer.classList.remove("show");
    setTimeout(() => { drawer.hidden = true; $("historyBtn")?.focus(); }, 300);
  }
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !drawer.hidden && modal.hidden) closeHistory(); });
  $("historyBtn")?.addEventListener("click", openHistory);
  loadHistory();
})();
