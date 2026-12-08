/* Light / dark switch: any button with [data-theme-toggle]. Remembered on this device (same key as the caller page). */
(() => {
  const root = document.documentElement;
  try { const t = localStorage.getItem("cb-theme"); if (t) root.dataset.theme = t; } catch {}
  const BTN = `<svg viewBox="0 0 24 24" aria-hidden="true" class="sun"><circle cx="12" cy="12" r="4.5"/><path d="M12 1.5v3M12 19.5v3M1.5 12h3M19.5 12h3M4.6 4.6l2.1 2.1M17.3 17.3l2.1 2.1M4.6 19.4l2.1-2.1M17.3 6.7l2.1-2.1"/></svg><svg viewBox="0 0 24 24" aria-hidden="true" class="moon"><path d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5a8.5 8.5 0 1 0 11 11z"/></svg>`;
  const isDark = () => (root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches);
  const label = (b) => b.setAttribute("aria-label", isDark() ? "Switch to light theme" : "Switch to dark theme");
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-theme-toggle]").forEach((b) => {
      b.classList.add("theme"); b.type = "button"; b.innerHTML = BTN; b.title = "Light / dark"; label(b);
      b.addEventListener("click", () => {
        root.dataset.theme = isDark() ? "light" : "dark";
        try { localStorage.setItem("cb-theme", root.dataset.theme); } catch {}
        document.querySelectorAll("[data-theme-toggle]").forEach(label);
      });
    });
  });
})();
