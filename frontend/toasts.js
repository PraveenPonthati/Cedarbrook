/* Status pop-ups: short messages that slide in with a soft chime, stay a few seconds and leave.
   Also the typing examples on the landing view. Loaded after caller.js. */
(() => {
  const box = document.createElement("div");
  box.className = "toasts"; box.setAttribute("aria-live", "polite");
  document.body.append(box);

  let actx = null;
  function chime(kind) {
    try {
      actx ??= new (window.AudioContext || window.webkitAudioContext)();
      if (actx.state === "suspended") actx.resume();
      const notes = kind === "urgent" ? [660, 440] : kind === "good" ? [660, 880] : [740];
      notes.forEach((f, i) => {
        const o = actx.createOscillator(), g = actx.createGain(), t = actx.currentTime + i * 0.09;
        o.type = "sine"; o.frequency.value = f;
        g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.08, t + 0.015);
        g.gain.exponentialRampToValueAtTime(0.0001, t + 0.18);
        o.connect(g).connect(actx.destination); o.start(t); o.stop(t + 0.2);
      });
    } catch {}
  }

  window.toast = function (title, body = "", kind = "info", ms = 3500) {
    const t = document.createElement("div");
    t.className = "toast " + kind; t.setAttribute("role", "status");
    const h = document.createElement("b"); h.textContent = title; t.append(h);
    if (body) { const p = document.createElement("span"); p.textContent = body; t.append(p); }
    box.append(t);
    while (box.children.length > 3) box.firstElementChild.remove();
    chime(kind);
    setTimeout(() => { t.classList.add("out"); setTimeout(() => t.remove(), 350); }, ms);
  };

  // status line -> pop-ups (not for the constant listening / speaking flips; the ring shows those)
  const quiet = new Set([STATUS.idle, STATUS.listening, STATUS.thinking, STATUS.speaking]);
  const st = document.getElementById("statusText");
  let lastStatus = st.textContent;
  new MutationObserver(() => {
    const s = st.textContent.trim();
    if (!s || s === lastStatus) return;
    lastStatus = s;
    if (quiet.has(s)) return;
    const bad = /not set up|busy|denied|microphone|couldn|failed|error/i.test(s) && !/allow the microphone/.test(s);
    toast(s, "", bad ? "urgent" : /Connected/.test(s) ? "good" : "info");
  }).observe(st, { childList: true, characterData: true, subtree: true });

  // end-of-call outcome -> a longer pop-up
  const out = document.getElementById("outcome");
  new MutationObserver(() => {
    if (out.hidden || !out.firstChild) return;
    const kind = out.classList.contains("urgent") ? "urgent" : /booked|moved|cancelled/i.test(out.textContent) ? "good" : "info";
    toast(out.querySelector("h2")?.textContent || "", out.querySelector("p")?.textContent || "", kind, 8000);
  }).observe(out, { childList: true, attributes: true, attributeFilter: ["hidden"] });

  // language change -> pop-up
  const lang = document.getElementById("lang");
  new MutationObserver(() => {
    if (!lang.hidden && lang.dataset.code) toast("Speaking " + document.getElementById("langName").textContent, "", "info", 2500);
  }).observe(lang, { attributes: true, attributeFilter: ["data-code"] });

  // landing: examples type themselves, in the many ways people ask
  const ex = [
    "I need a skin doctor on Friday evening",
    "Dr. Mehta ke saath appointment chahiye",
    "Can I see a heart specialist tomorrow morning?",
    "Mala udya doctor la dakhvaycha aahe",
    "Mere bete ke liye bachchon ka doctor chahiye",
    "I'd like to move my appointment to next week",
    "Ghutnon mein dard hai, kisi doctor se milna hai",
    "Please cancel my appointment",
    "मुझे कल सुबह का अपॉइंटमेंट चाहिए",
  ];
  const typer = document.getElementById("typer");
  if (!typer) return;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let i = 0;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  (async function loop() {
    for (;;) {
      const s = ex[i++ % ex.length];
      if (reduce) { typer.textContent = s; await sleep(3000); continue; }
      for (let k = 1; k <= s.length; k++) { typer.textContent = s.slice(0, k); await sleep(45 + Math.random() * 45); }
      await sleep(1600);
      for (let k = s.length; k >= 0; k--) { typer.textContent = s.slice(0, k); await sleep(18); }
      await sleep(300);
    }
  })();
})();
