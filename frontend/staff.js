/* Front desk page: refreshes every 3 s from /api/frontdesk and only redraws what changed. */
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const REASON = {
  emergency: "Emergency: call back now",
  caller_request: "Asked to speak to a person",
  complaint: "Complaint, billing or reports",
  agent_stuck: "Assistant couldn't finish: please help",
};
const OUTCOME = {
  booked: "Booked", rescheduled: "Moved", cancelled: "Cancelled", transferred: "Sent to you",
  no_action: "Only asked", abandoned: "Hung up",
};
const LANG = { en: "English", hi: "हिन्दी", mr: "मराठी" };
const DAY = new Intl.DateTimeFormat("en-IN", { weekday: "short", day: "numeric", month: "short" });
const CLOCK = new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit" });

let data = null;
let skew = 0; // server clock - browser clock, so waiting timers are right
const last = {};

function phone(p) {
  const d = String(p || "").replace(/\D/g, "");
  if (d.length !== 10) return esc(p || "");
  return `<a class="tel" href="tel:+91${d}">${d.slice(0, 5)} ${d.slice(5)}</a>`;
}
function ago(ts) {
  const s = Math.max(0, Math.floor(Date.now() / 1000 + skew - ts));
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")}s`;
}
function when(date, time) {
  const d = new Date(`${date}T${time}:00+05:30`);
  return `${DAY.format(d)}<span class="sub">${CLOCK.format(d)}</span>`;
}
function person(x, unknown = "Name not given yet") {
  return x.name ? `${esc(x.name)}${x.patient_id ? `<span class="pid">${esc(x.patient_id)}</span>` : ""}` : `<span class="sub">${unknown}</span>`;
}
function setIfChanged(key, value, render) {
  const sig = JSON.stringify(value);
  if (last[key] === sig) return;
  last[key] = sig;
  render(value);
}

// ---------------- right now ----------------
function renderWaiting(list) {
  $("nWaiting").textContent = list.length;
  $("nWaiting").toggleAttribute("data-zero", !list.length);
  $("waiting").innerHTML = list.length ? list.map((w) => `
    <li class="card ${w.reason === "emergency" ? "urgent" : ""}">
      <div class="row"><span class="reason">${esc(REASON[w.reason] || w.reason)}</span>
        <span class="timer" data-since="${w.since}">waiting ${ago(w.since)}</span></div>
      <div class="row"><span class="person">${person(w, "Caller didn't give a name")}</span>
        ${w.phone ? phone(w.phone) : ""}</div>
      ${w.said && w.said.length ? `<p class="said">They said: <q>${esc(w.said.join(" … "))}</q></p>` : ""}
      <div class="row"><span class="lang">${esc(LANG[w.language] || "English")}</span>
        <button class="done" data-done="${esc(w.transfer_id)}">Done, I've handled it</button></div>
    </li>`).join("") : `<li class="empty-note">Nobody is waiting.</li>`;
}

function renderLive(list) {
  $("live").innerHTML = list.length ? list.map((c) => `
    <li class="card live">
      <div class="row"><span class="person">${person(c)}</span><span class="timer" data-since="${c.since}">${ago(c.since)}</span></div>
      <div class="row"><span class="step"><span class="dot"></span>${esc(c.step)}</span>
        <span class="lang">${esc(LANG[c.language] || "English")}</span></div>
      ${c.slot ? `<p class="said">Holding ${esc(c.slot.doctor)}, ${esc(c.slot.spoken)}</p>` : ""}
      ${c.phone ? `<div class="row">${phone(c.phone)}</div>` : ""}
    </li>`).join("") : `<li class="empty-note">No calls right now.</li>`;
}

// ---------------- appointments ----------------
let apptWhen = "upcoming";
function renderAppts() {
  if (!data) return;
  const q = $("qAppts").value.trim().toLowerCase();
  const today = data.today;
  const rows = data.appointments.filter((a) =>
    (apptWhen === "all" || a.status === "active") && (apptWhen !== "today" || a.date === today) &&
    (!q || [a.name, a.phone, a.patient_id, a.doctor, a.department, a.appointment_id].join(" ").toLowerCase().includes(q)));
  $("nAppts").textContent = data.appointments.filter((a) => a.status === "active").length;
  $("appts").innerHTML = rows.length ? rows.map((a) => `
    <tr><td class="num">${when(a.date, a.time)}</td>
      <td>${esc(a.name)}<span class="sub">${esc(a.patient_id || "")}${a.age != null ? ` · age ${a.age}` : ""}</span></td>
      <td class="num">${phone(a.phone)}</td>
      <td>${esc(a.doctor)}<span class="sub">${esc(a.department)}</span></td>
      <td><span class="status ${esc(a.status)}">${a.status === "active" ? "Booked" : "Cancelled"}</span>
        <span class="sub">${esc(a.booked_by)}</span></td></tr>`).join("")
    : `<tr class="none"><td colspan="5">No appointments match.</td></tr>`;
}

// ---------------- patients ----------------
function renderPatients() {
  if (!data) return;
  const q = $("qPatients").value.trim().toLowerCase();
  const rows = data.patients.filter((p) => !q || [p.name, p.phone, p.patient_id].join(" ").toLowerCase().includes(q));
  $("nPatients").textContent = data.patients.length;
  $("patients").innerHTML = rows.length ? rows.map((p) => {
    const [nd, nt] = (p.next_visit || "").split(" ");
    return `<tr><td><b>${esc(p.patient_id)}</b></td><td>${esc(p.name)}</td><td class="num">${phone(p.phone)}</td>
      <td class="num">${p.age ?? "–"}</td><td class="num">${p.active}</td>
      <td class="num">${p.next_visit ? when(nd, nt) : "–"}</td></tr>`;
  }).join("") : `<tr class="none"><td colspan="6">No patients match.</td></tr>`;
}

// ---------------- today's calls ----------------
function renderCalls(list) {
  $("nCalls").textContent = list.length;
  $("calls").innerHTML = list.length ? list.map((c) => `
    <li><time>${CLOCK.format(new Date(c.at * 1000))}</time>
      <span>${c.name ? `${person(c)} · ` : ""}${esc((c.summary || "").replace(/^Caller\s+/, "").replace(/^./, (x) => x.toUpperCase()))}</span>
      <span class="outcome ${esc(c.outcome)}">${esc(OUTCOME[c.outcome] || c.outcome || "")}</span></li>`).join("")
    : `<li class="empty-note">No calls yet today.</li>`;
}

// ---------------- doctors: live availability ----------------
let board = null, docsFilter = "all";
const prevFree = {};
const WD = new Intl.DateTimeFormat("en-IN", { weekday: "short", timeZone: "Asia/Kolkata" });
const REASON_SHORT = { doctor_not_in_opd_this_day: "–", opd_closed_sunday: "Sun", doctor_on_leave: "Leave",
                       opd_closed_holiday: "Hol", same_day_walk_in: "–", beyond_14_days: "–", past_date: "–" };
function shade(free, total) {
  if (!total) return "off";
  const r = free / total;
  return free === 0 ? "s0" : free <= 2 ? "s1" : r < 0.4 ? "s2" : "s3";
}
// ---------------- doctors: calendar of the next 14 days ----------------
let view = "cal", selDay = null;
const prevDay = {};
const FULLDATE = new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long", timeZone: "Asia/Kolkata" });
const MONTH = new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric", timeZone: "Asia/Kolkata" });
const OFF_LABEL = { doctor_not_in_opd_this_day: "Not in OPD this day", opd_closed_sunday: "OPD closed (Sunday)",
                    doctor_on_leave: "On leave", opd_closed_holiday: "Hospital holiday" };
const isoAdd = (iso, n) => { const t = new Date(`${iso}T12:00:00Z`); t.setUTCDate(t.getUTCDate() + n); return t.toISOString().slice(0, 10); };
const dow = (iso) => (new Date(`${iso}T12:00:00Z`).getUTCDay() + 6) % 7; // Mon = 0
const shownDoctors = () => {
  const q = $("qDocs").value.trim().toLowerCase();
  return board.doctors.filter((doc) => !q || `${doc.name} ${doc.department}`.toLowerCase().includes(q));
};
function dayStats(date, docs) {
  const st = { date, free: [], few: [], full: [], off: [], today: date === board.today };
  for (const doc of docs) {
    if (st.today) {  // today: no phone bookings, show who is at the OPD
      const s = doc.today.state;
      (["now", "later"].includes(s) ? st.free : st.off).push({ doc, label: doc.today.label });
      continue;
    }
    const x = doc.days.find((y) => y.date === date);
    if (!x) continue;
    if (x.reason) st.off.push({ doc, label: OFF_LABEL[x.reason] || x.reason.replace(/_/g, " ") });
    else if (x.free === 0) st.full.push({ doc, label: `All ${x.total} slots booked`, x });
    else if (x.free <= 2) st.few.push({ doc, label: `${x.free} of ${x.total} slots left`, x });
    else st.free.push({ doc, label: `${x.free} of ${x.total} slots free`, x });
  }
  st.working = st.free.length + st.few.length + st.full.length;
  st.closed = !st.today && st.working === 0;
  return st;
}
function renderCalendar() {
  if (!board) return;
  const docs = shownDoctors();
  const first = board.today, last = board.doctors[0]?.days.at(-1)?.date || first;
  if (!selDay || selDay < first || selDay > last) selDay = isoAdd(first, 1);
  const start = isoAdd(first, -dow(first)), end = isoAdd(last, 6 - dow(last));
  const m1 = MONTH.format(new Date(`${first}T12:00:00+05:30`)), m2 = MONTH.format(new Date(`${last}T12:00:00+05:30`));
  $("calMonth").textContent = m1 === m2 ? m1 : `${m1.split(" ")[0]} – ${m2}`;
  let html = "";
  for (let iso = start; iso <= end; iso = isoAdd(iso, 1)) {
    const inRange = iso >= first && iso <= last;
    const n = Number(iso.slice(8));
    if (!inRange) { html += `<div class="cday out" aria-hidden="true"><span class="cd-n">${n}</span></div>`; continue; }
    const st = dayStats(iso, docs);
    const sig = `${st.free.length}/${st.few.length}/${st.full.length}`;
    const changed = prevDay[iso] !== undefined && prevDay[iso] !== sig;
    prevDay[iso] = sig;
    const total = Math.max(1, st.working + st.off.length);
    const bar = st.closed ? "" : `<span class="cd-bar">${[["g", st.free.length], ["a", st.few.length], ["r", st.full.length], ["o", st.off.length]]
      .filter(([, k]) => k).map(([c, k]) => `<i class="${c}" style="flex:${k / total}"></i>`).join("")}</span>`;
    let txt;
    if (st.today) txt = `<b>Walk-ins</b> ${st.free.length} working`;
    else if (st.closed) txt = `<b>OPD closed</b>`;
    else txt = `<b>${st.free.length + st.few.length}</b> free${st.full.length ? ` · <b class="r">${st.full.length}</b> full` : ""}`;
    const cls = [st.today ? "today" : "", st.closed ? "closed" : "", !st.closed && !st.today && !st.free.length && !st.few.length ? "allfull" : "",
                 iso === selDay ? "sel" : "", changed ? "flash" : "", dow(iso) === 6 ? "sun" : ""].join(" ");
    html += `<button type="button" class="cday ${cls}" data-day="${iso}" aria-pressed="${iso === selDay}"
      aria-label="${esc(FULLDATE.format(new Date(`${iso}T12:00:00+05:30`)))}: ${st.closed ? "OPD closed" : `${st.free.length + st.few.length} doctors free, ${st.full.length} fully booked`}">
      <span class="cd-n">${n}${st.today ? `<em>Today</em>` : ""}</span>${bar}<span class="cd-txt">${txt}</span></button>`;
  }
  $("calendar").innerHTML = html;
  renderDay(dayStats(selDay, docs));
}
function renderDay(st) {
  const group = (title, cls, list) => list.length ? `<section class="dv-group ${cls}"><h3>${title} <b>${list.length}</b></h3><ul>${
    list.map(({ doc, label, x }) => `<li><span class="dv-doc"><b>${esc(doc.name)}</b><span>${esc(doc.department)} · ${esc(doc.hours)}</span></span>
      <span class="dv-state">${x && x.total ? `<span class="meter"><i style="width:${Math.round(100 * x.free / x.total)}%"></i></span>` : ""}${esc(label)}</span></li>`).join("")}</ul></section>` : "";
  const when = FULLDATE.format(new Date(`${st.date}T12:00:00+05:30`));
  $("dayView").innerHTML = `<header class="dv-head"><span class="eyebrow">${st.today ? "Today · walk-ins only" : "Phone bookings"}</span>
      <h3>${esc(when)}</h3>
      <p>${st.closed ? "OPD is closed. No doctor is seeing patients this day." : st.today ? `${st.free.length} doctors working today (walk-ins at the OPD counter).`
        : `${st.free.length + st.few.length} doctors free · ${st.full.length} fully booked · ${st.off.length} not in OPD`}</p></header>
    ${st.today ? group("Working today", "g", st.free) : group("Free", "g", st.free) + group("Few slots left", "a", st.few) + group("Fully booked", "r", st.full)}
    ${group(st.today ? "Not in OPD today" : "Not in OPD / on leave", "o", st.off)}`;
}
function renderDoctors() { if (view === "cal") renderCalendar(); else renderBoard(); if (board) $("nNow").textContent = board.doctors.filter((x) => x.today.state === "now").length; }

function renderBoard() {
  if (!board) return;
  const q = $("qDocs").value.trim().toLowerCase();
  const days = board.doctors[0]?.days || [];
  $("boardHead").innerHTML = `<tr><th>Doctor</th><th>Today</th>${days.map((x) => {
    const dt = new Date(`${x.date}T12:00:00+05:30`);
    return `<th class="day ${WD.format(dt) === "Sun" ? "sun" : ""}">${WD.format(dt)}<b>${Number(x.date.slice(8))}</b></th>`;
  }).join("")}<th>Next free</th></tr>`;
  const rows = board.doctors.filter((doc) =>
    (docsFilter === "all" || (docsFilter === "now" ? doc.today.state === "now" : ["now", "later", "done"].includes(doc.today.state))) &&
    (!q || `${doc.name} ${doc.department}`.toLowerCase().includes(q)));
  $("nNow").textContent = board.doctors.filter((x) => x.today.state === "now").length;
  $("board").innerHTML = rows.length ? rows.map((doc) => `<tr>
      <td class="docname"><b>${esc(doc.name)}</b><span>${esc(doc.department)} · ${esc(doc.hours)}</span></td>
      <td><span class="st ${esc(doc.today.state)}">${esc(doc.today.label)}</span></td>
      ${doc.days.map((x) => {
        const key = `${doc.id}:${x.date}`, changed = prevFree[key] !== undefined && prevFree[key] !== x.free;
        prevFree[key] = x.free;
        const label = x.reason ? (REASON_SHORT[x.reason] || "–") : x.free;
        const title = x.reason ? x.reason.replace(/_/g, " ") : `${x.free} of ${x.total} slots free`;
        return `<td class="c"><span class="cell ${x.reason ? "off" : shade(x.free, x.total)}${changed ? " flash" : ""}" title="${esc(title)}">${esc(label)}</span></td>`;
      }).join("")}
      <td class="nextfree">${doc.next_free ? `${esc(DAY.format(new Date(`${doc.next_free.date}T${doc.next_free.time}:00+05:30`)))}, ${esc(CLOCK.format(new Date(`${doc.next_free.date}T${doc.next_free.time}:00+05:30`)))}` : "None in 14 days"}</td></tr>`).join("")
    : `<tr class="none"><td colspan="17">No doctors match.</td></tr>`;
}
async function refreshBoard() {
  try {
    const r = await fetch("/api/availability", { cache: "no-store" });
    if (r.status === 401) { location.href = "/login?next=/staff"; return; }
    if (!r.ok) return;
    board = await r.json();
    renderDoctors();
  } catch {}
}
function tickClock() {
  $("liveClock").textContent = new Date(Date.now() + skew * 1000).toLocaleTimeString("en-IN",
    { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit", second: "2-digit" });
}
$("qDocs").addEventListener("input", renderDoctors);
document.addEventListener("click", (e) => {
  const day = e.target.closest("[data-day]");
  if (day) {
    selDay = day.dataset.day;
    document.querySelectorAll(".cday[data-day]").forEach((c) => { c.classList.toggle("sel", c === day); c.setAttribute("aria-pressed", String(c === day)); });
    renderDay(dayStats(selDay, shownDoctors()));
    return;
  }
  const v = e.target.closest("[data-view]");
  if (v) {
    view = v.dataset.view;
    document.querySelectorAll("[data-view]").forEach((x) => x.setAttribute("aria-pressed", String(x === v)));
    $("calWrap").hidden = view !== "cal"; $("tableWrap").hidden = view !== "table"; $("docsSeg").hidden = view !== "table";
    try { sessionStorage.setItem("fd-docview", view); } catch {}
    renderDoctors();
    return;
  }
  const b = e.target.closest("[data-docs]");
  if (!b) return;
  docsFilter = b.dataset.docs;
  document.querySelectorAll("[data-docs]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
  renderBoard();
});
setInterval(tickClock, 1000); tickClock();
refreshBoard();
setInterval(refreshBoard, 10000);
// also re-read right on each quarter hour, so OPD states flip exactly on time
setInterval(() => { const n = new Date(Date.now() + skew * 1000); if (n.getMinutes() % 15 === 0 && n.getSeconds() < 1) refreshBoard(); }, 1000);
try { const v = sessionStorage.getItem("fd-docview"); if (v && v !== "cal") document.querySelector(`[data-view="${v}"]`)?.click(); } catch {}

// ---------------- data ----------------
async function refresh() {
  let res;
  try { res = await fetch("/api/frontdesk", { cache: "no-store" }); } catch { return; }
  if (res.status === 401) { location.href = "/login?next=/staff"; return; }
  if (!res.ok) return;
  data = await res.json();
  skew = data.now - Date.now() / 1000;
  $("today").textContent = new Date(`${data.today}T00:00:00`).toLocaleDateString("en-IN",
    { weekday: "long", day: "numeric", month: "long", year: "numeric" });
  setIfChanged("waiting", data.waiting, renderWaiting);
  setIfChanged("live", data.live, renderLive);
  setIfChanged("recent", data.recent, renderCalls);
  setIfChanged("appts", data.appointments, renderAppts);
  setIfChanged("patients", data.patients, renderPatients);
}

document.addEventListener("click", async (e) => {
  const done = e.target.closest("[data-done]");
  if (done) {
    done.disabled = true;
    await fetch(`/api/transfers/${encodeURIComponent(done.dataset.done)}/handled`, { method: "POST" });
    refresh();
  }
  const tab = e.target.closest("[data-tab]");
  if (tab) {
    document.querySelectorAll("[data-tab]").forEach((b) => b.setAttribute("aria-selected", String(b === tab)));
    document.querySelectorAll("[data-panel]").forEach((p) => { p.hidden = p.dataset.panel !== tab.dataset.tab; });
    try { sessionStorage.setItem("fd-tab", tab.dataset.tab); } catch {}
  }
  const w = e.target.closest("[data-when]");
  if (w) {
    apptWhen = w.dataset.when;
    document.querySelectorAll("[data-when]").forEach((b) => b.setAttribute("aria-pressed", String(b === w)));
    renderAppts();
  }
});
$("qAppts").addEventListener("input", renderAppts);
$("qPatients").addEventListener("input", renderPatients);
$("logout").addEventListener("click", async () => {
  await fetch("/api/logout", { method: "POST" });
  location.href = "/login";
});

try { const t = sessionStorage.getItem("fd-tab"); if (t) document.querySelector(`[data-tab="${t}"]`)?.click(); } catch {}
fetch("/api/me").then((r) => r.json()).then(({ role }) => { $("adminLink").hidden = role !== "admin"; }).catch(() => {});
setInterval(() => document.querySelectorAll(".timer[data-since]").forEach((t) => {
  t.textContent = (t.closest(".live") ? "" : "waiting ") + ago(+t.dataset.since);
}), 1000);
refresh();
setInterval(refresh, 3000);
