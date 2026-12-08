/* One clock for every page: the clinic server's (system clock, internet-calibrated when it can be), so a wrong
   clock on this computer can't show an expired booking as upcoming. Falls back to this computer's clock. */
(() => {
  let skew = 0;
  async function sync() {
    const t0 = Date.now();
    try {
      const r = await fetch("/api/time", { cache: "no-store" });
      if (!r.ok) return;
      const j = await r.json(), t1 = Date.now();
      if (typeof j.now !== "number") return;
      skew = j.now * 1000 - (t0 + t1) / 2;
      window.dispatchEvent(new Event("cb-clock"));
    } catch {}
  }
  window.cbNow = () => Date.now() + skew;
  sync();
  setInterval(sync, 5 * 60 * 1000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) sync(); });
})();
