/* Admin: system diagnostics from /api/admin/system, refreshed every 15 s. */
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const num = (n, d = 0) => (n == null ? "–" : Number(n).toLocaleString("en-IN", { maximumFractionDigits: d }));
  const ms = (v) => (v == null ? "–" : v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v)} ms`);
  const dur = (s) => (s == null ? "–" : s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} m` : `${Math.floor(s / 60)} m ${Math.round(s % 60)} s`);
  const OUT = { booked: "Booked", rescheduled: "Moved", cancelled: "Cancelled", transferred: "Transferred",
                no_action: "No change", abandoned: "Hung up", live: "Live", unknown: "Unknown" };
  let period = "today", data = null;

  const kv = (rows) => rows.map(([k, v, cls]) => `<dt>${esc(k)}</dt><dd class="${cls || ""}">${v}</dd>`).join("");
  const yes = (b) => (b ? "on" : "off");
  function bars(obj, tone = () => "") {
    const entries = Object.entries(obj || {}).sort((a, b) => b[1] - a[1]);
    const max = Math.max(1, ...entries.map(([, v]) => v));
    return entries.length ? entries.map(([k, v]) => `<div class="bar ${tone(k)}"><span class="lbl" title="${esc(k)}">${esc(OUT[k] || k.replace(/_/g, " "))}</span>
      <i style="width:${(v / max) * 100}%"></i><b>${num(v)}</b></div>`).join("") : `<p class="sub">Nothing yet.</p>`;
  }

  function render() {
    if (!data) return;
    const p = data.pipeline, t = data[period];
    const lat = (window.__adminLatency || {});
    const booked = (t.outcomes.booked || 0) + (t.outcomes.rescheduled || 0) + (t.outcomes.cancelled || 0);
    const done = Object.entries(t.outcomes).filter(([k]) => k !== "live").reduce((a, [, v]) => a + v, 0);
    const toolCalls = t.tools.reduce((a, x) => a + x.calls, 0), toolFails = t.tools.reduce((a, x) => a + x.failed, 0);
    const kpis = [
      ["Calls", num(t.calls), done ? `${Math.round((booked / done) * 100)}% changed an appointment` : "", ""],
      ["Tokens per call", num(t.tokens_per_call), `${num(t.usage.llm_input_tokens)} in · ${num(t.usage.llm_output_tokens)} out`, ""],
      ["Cost", `₹${num(t.cost_inr.total, 2)}`, t.cost_inr.per_call != null ? `₹${num(t.cost_inr.per_call, 2)} per call` : "", ""],
      ["Avg call", dur(t.avg_duration_s), t.avg_turns != null ? `${t.avg_turns} caller turns` : "", ""],
      ["Tool failures", `${num(toolFails)}/${num(toolCalls)}`, toolCalls ? `${Math.round((toolFails / toolCalls) * 100)}% of tool calls` : "", toolFails ? "warn" : "ok"],
      ["LLM unavailable", num(t.llm_busy_messages), "busy / technical messages spoken", t.llm_busy_messages ? "bad" : "ok"],
      ["Interruptions", num(t.barge_ins), "barge-ins", ""],
      ["Live holds", num(t.live_holds), "slots held right now", ""],
    ];
    $("kpis").innerHTML = kpis.map(([k, v, s, cls]) => `<div class="kpi ${cls}"><span>${esc(k)}</span><b>${v}</b><small>${esc(s)}</small></div>`).join("");
    $("pipeline").innerHTML = kv([
      ["Transport", `${esc(p.transport.provider)} · ${esc(p.transport.host || "not set")}`],
      ["Speech to text", `${esc(p.stt.provider)} ${esc(p.stt.model)} (${esc(p.stt.language)})${p.stt.keyterms ? " + key terms" : ""}`, yes(p.stt.key_set)],
      ["LLM", `${esc(p.llm.provider)} · ${esc(p.llm.model)}`, yes(p.llm.key_set)],
      ["Fallbacks", esc(p.llm.fallbacks.join(" → ") || "none")],
      ["Reasoning / history", `${esc(p.llm.reasoning_effort)} · last ${esc(p.llm.history_items)} items`],
      ["Text to speech", `${esc(p.tts.provider)} ${esc(p.tts.model)}`, yes(p.tts.key_set)],
      ["Voice", `<code>${esc(p.tts.voice_id || "not set")}</code>`],
      ["Turn taking", `end of turn ${p.turns.min_endpoint_s}–${p.turns.max_endpoint_s} s · interrupt after ${p.turns.min_interrupt_s} s · early reply ${p.turns.preemptive ? "on" : "off"}`],
      ["Silence / max call", `${p.turns.silence_s} s · ${dur(p.turns.max_call_s)}`],
      ["Tracing", p.tracing.langfuse ? `Langfuse · ${esc(p.tracing.host)}` : "off", yes(p.tracing.langfuse)],
      ["Limits", `${data.limits.calls_per_ip_per_hour}/h per IP · ${data.limits.max_live_calls} live calls · Google sign-in ${data.limits.google_signin ? "on" : "off"}`],
    ]);
    $("usage").innerHTML = kv([
      ["LLM input tokens", num(t.usage.llm_input_tokens)], ["LLM output tokens", num(t.usage.llm_output_tokens)],
      ["Speech heard", `${num(t.usage.stt_audio_seconds, 1)} s`], ["Characters spoken", num(t.usage.tts_characters)],
      ["Estimated cost", `₹${num(t.cost_inr.total, 2)}`], ["Per call", t.cost_inr.per_call != null ? `₹${num(t.cost_inr.per_call, 2)}` : "–"],
      ["Languages", esc(Object.entries(t.languages).map(([k, v]) => `${k} ${v}`).join(" · ") || "–")],
    ]);
    $("outcomes").innerHTML = bars(t.outcomes, (k) => (k === "transferred" ? "warn" : k === "abandoned" ? "bad" : ""));
    $("ends").innerHTML = bars(t.end_reasons);
    const rb = t.readbacks;
    $("gates").innerHTML = kv([
      ["Read-backs issued", num(Object.values(rb).reduce((a, v) => a + v, 0))],
      ["Confirmed and used", num(rb.used || 0)], ["Confirmed, not yet used", num(rb.confirmed || 0)],
      ["Rejected / corrected", num(rb.rejected || 0)], ["Superseded", num(rb.superseded || 0)],
      ["Waiting for a yes", num(rb.issued || 0)],
      ["Transfers", esc(Object.entries(t.transfers).map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`).join(" · ") || "none")],
      ["Today's reply time", lat.total ? `p50 ${ms(lat.total.p50)} · p95 ${ms(lat.total.p95)} (target 1.2 / 2.0 s)` : "–"],
    ]);
    $("tools").innerHTML = t.tools.length ? t.tools.map((x) => `<tr><td><code>${esc(x.tool)}</code></td><td class="num">${num(x.calls)}</td>
      <td class="num">${x.failed ? `<b style="color:var(--amber)">${num(x.failed)}</b>` : "0"}</td><td class="num">${ms(x.p50_ms)}</td><td class="num">${ms(x.p95_ms)}</td></tr>`).join("")
      : `<tr><td colspan="5" class="sub">No tool calls yet.</td></tr>`;
    $("errors").innerHTML = bars(t.tool_errors, () => "warn");
    $("server").innerHTML = kv([
      ["Uptime", dur(data.server.uptime_s)], ["Today (IST)", `${esc(data.server.today_ist)}${data.server.clinic_today_pinned ? " (pinned)" : ""}`],
      ["Clock", data.server.clock ? `${esc(data.server.clock.source)}${data.server.clock.offset_s ? ` (${esc(data.server.clock.offset_s)}s)` : ""} · ${esc(data.server.clock.note)}` : "system"],
      ["Python", esc(data.server.python)], ["Platform", esc(data.server.platform)],
      ...Object.entries(data.server.packages).map(([k, v]) => [k, esc(v || "–")]),
      ["Database", `${esc(data.database.path)} · ${num(data.database.size_kb)} KB`],
      ...Object.entries(t.table_rows).map(([k, v]) => [`rows: ${k}`, num(v)]),
    ]);
    $("sysUpdated").textContent = `Updated ${new Date().toLocaleTimeString("en-IN")}`;
  }

  async function load() {
    try {
      const r = await fetch("/api/admin/system", { cache: "no-store" });
      if (r.status === 401 || r.status === 403) return;
      data = await r.json();
      try { window.__adminLatency = (await (await fetch("/api/dashboard", { cache: "no-store" })).json()).latency; } catch {}
      render();
    } catch {}
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-period]");
    if (!b) return;
    period = b.dataset.period;
    document.querySelectorAll("[data-period]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    render();
  });
  load();
  setInterval(load, 15000);
})();
