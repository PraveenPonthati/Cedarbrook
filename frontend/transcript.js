/* After a call: open the conversation as chat bubbles and offer it as a .json or .txt download. */
(() => {
  const main = document.getElementById("main");
  const box = document.getElementById("historyBox");
  const list = document.getElementById("history");

  const bar = document.createElement("div");
  bar.className = "save-bar";
  bar.innerHTML = '<span>Save this conversation</span><button type="button" data-fmt="json">JSON</button><button type="button" data-fmt="txt">Text</button>';
  box.append(bar);

  function lines() {
    return [...list.children].map((li) => ({
      role: li.classList.contains("agent") ? "assistant" : "caller",
      text: [...li.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join("").trim(),
    }));
  }

  function save(fmt) {
    const conv = lines();
    const when = new Date();
    const outcome = document.getElementById("outcome");
    const meta = {
      call_id: (typeof callId !== "undefined" && callId) || null, saved_at: when.toISOString(),
      outcome: outcome.querySelector("h2")?.textContent || null, detail: outcome.querySelector("p")?.textContent || null,
    };
    const stamp = when.toISOString().slice(0, 16).replace(/[:T]/g, "-");
    const body = fmt === "json"
      ? JSON.stringify({ ...meta, conversation: conv }, null, 2)
      : [`Cedarbrook Hospital appointment call · ${when.toLocaleString()}`, meta.outcome ? `Result: ${meta.outcome}${meta.detail ? " - " + meta.detail : ""}` : "", "",
         ...conv.map((l) => `${l.role === "assistant" ? "Assistant" : "You"}: ${l.text}`)].join("\n");
    const blob = new Blob([body], { type: fmt === "json" ? "application/json" : "text/plain" });
    const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: `cedarbrook-call-${stamp}.${fmt}` });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    window.toast?.("Conversation saved", a.download, "good", 2500);
  }
  bar.addEventListener("click", (e) => { const f = e.target.dataset?.fmt; if (f) save(f); });

  // smooth open / close: animate the panel's height instead of the default jump
  const summary = box.querySelector("summary");
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let anim = null;
  function toggle(open) {
    if (reduce) { box.open = open; return; }
    anim?.cancel();
    const start = box.offsetHeight;
    if (open) {
      box.open = true;
      [...list.children].forEach((li, i) => li.style.setProperty("--i", Math.min(i, 12)));
      box.classList.remove("opening"); void box.offsetWidth; box.classList.add("opening");
    }
    const end = open ? box.scrollHeight : summary.offsetHeight + parseFloat(getComputedStyle(box).paddingTop) * 2;
    box.style.overflow = "hidden";
    anim = box.animate({ height: [start + "px", end + "px"] }, { duration: 420, easing: "cubic-bezier(.2,.8,.2,1)" });
    anim.onfinish = () => {
      if (!open) box.open = false;
      box.style.overflow = "";
      if (open) list.scrollTo({ top: list.scrollHeight, behavior: "smooth" });
    };
  }
  summary.addEventListener("click", (e) => { e.preventDefault(); toggle(!box.open); });

  // when the call ends, show the conversation straight away
  new MutationObserver(() => {
    if (main.dataset.phase === "ended" && list.children.length) { box.hidden = false; if (!box.open) requestAnimationFrame(() => toggle(true)); }
  }).observe(main, { attributes: true, attributeFilter: ["data-phase"] });
})();

// light / dark switch in the top bar (remembered on this device)
(() => {
  const btn = document.getElementById("themeBtn");
  if (!btn) return;
  btn.addEventListener("click", () => {
    const root = document.documentElement;
    const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
    root.dataset.theme = dark ? "light" : "dark";
    try { localStorage.setItem("cb-theme", root.dataset.theme); } catch {}
  });
})();
