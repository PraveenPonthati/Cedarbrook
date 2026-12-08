/* Patient sign-in: name + mobile (or Google, then mobile), plus the looping call scene on the right. */
const $ = (id) => document.getElementById(id);
let googleCredential = null;

// ---------------- the call scene: ring -> answer -> caller asks -> assistant offers -> yes -> booked -> repeat
(() => {
  const phone = $("callCard"), status = $("callStatus"), clock = $("clock");
  const items = [...document.querySelectorAll("#chat [data-at]")];
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
    phone.dataset.step = "5"; status.textContent = "Booked"; clock.textContent = "00:42"; return;
  }
  // [step, speaker, status text, how long to stay (ms)]
  const STEPS = [
    [0, "", "Incoming call…", 2200],
    [1, "", "Connected", 900],
    [2, "you", "Listening", 2600],
    [3, "bot", "Speaking", 3600],
    [4, "you", "Listening", 1900],
    [5, "bot", "Booked", 3800],
  ];
  let i = 0, started = 0, timer = 0;
  const tick = () => {
    if (!started) { clock.textContent = "00:00"; return; }
    const s = Math.floor((Date.now() - started) / 1000) + 12;
    clock.textContent = `00:${String(s).padStart(2, "0")}`;
  };
  setInterval(tick, 500);
  function run() {
    const [step, speaker, text, ms] = STEPS[i];
    phone.dataset.step = String(step);
    phone.dataset.speaking = speaker;
    status.textContent = text;
    if (step === 0) { started = 0; items.forEach((el) => el.classList.remove("show")); }
    if (step === 1) started = Date.now();
    items.forEach((el) => { if (+el.dataset.at <= step) el.classList.add("show"); });
    i = (i + 1) % STEPS.length;
    timer = setTimeout(run, ms);
  }
  document.addEventListener("visibilitychange", () => {
    clearTimeout(timer);
    if (!document.hidden) run();
  });
  run();
})();

// ---------------- Google: greyed out on a local machine or when not set up
const LOCAL = ["localhost", "127.0.0.1", "::1", "[::1]"].includes(location.hostname) || location.hostname.endsWith(".local");
fetch("/api/patient/config").then((r) => r.json()).then(({ google_client_id }) => {
  if (LOCAL || !google_client_id) {
    $("googleNote").textContent = LOCAL ? "Google sign-in is available on the hosted site." : "Google sign-in is not set up yet.";
    return;
  }
  const s = document.createElement("script");
  s.src = "https://accounts.google.com/gsi/client";
  s.async = true;
  s.onload = () => {
    google.accounts.id.initialize({ client_id: google_client_id, callback: onGoogle });
    $("google").hidden = true;
    $("gsi").hidden = false;
    google.accounts.id.renderButton($("gsi"), { theme: "outline", size: "large", width: $("googleWrap").clientWidth, text: "continue_with" });
    $("googleNote").hidden = true;
  };
  document.head.append(s);
}).catch(() => {});

function onGoogle({ credential }) {
  googleCredential = credential;
  try {
    const p = JSON.parse(atob(credential.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
    if (p.name && !$("name").value) $("name").value = p.name;
  } catch {}
  $("googleNote").hidden = false;
  $("googleNote").textContent = "Signed in with Google. Add your mobile number to finish.";
  $("goText").textContent = "Finish";
  setVia("phone");
  $("phone").focus();
}

// ---------------- name + mobile, or name + email
let via = "phone";
try { if (localStorage.getItem("cb-signin-via") === "email") via = "email"; } catch {}
function setVia(v) {
  via = v;
  document.querySelector(".seg").dataset.via = v;
  document.querySelectorAll("[data-via]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.via === v)));
  document.querySelectorAll(".field").forEach((f) => { f.hidden = f.dataset.for !== v; });
  $("error").textContent = "";
  try { localStorage.setItem("cb-signin-via", v); } catch {}
}
document.querySelectorAll("[data-via]").forEach((b) => b.addEventListener("click", () => { setVia(b.dataset.via); $(b.dataset.via).focus(); }));
setVia(via);

$("phone").addEventListener("input", (e) => {
  const d = e.target.value.replace(/\D/g, "").slice(0, 10);
  e.target.value = d.length > 5 ? `${d.slice(0, 5)} ${d.slice(5)}` : d;
});

$("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = $("name").value.trim(), phone = $("phone").value.replace(/\D/g, ""), email = $("email").value.trim();
  if (!name && !googleCredential) return fail("Please enter your full name.", "name");
  if (via === "phone" && (phone.length !== 10 || !/^[6-9]/.test(phone))) return fail("Please enter a 10-digit mobile number.", "phone");
  if (via === "email" && !googleCredential && !/^[^@\s]+@[^@\s]+\.[a-z]{2,}$/i.test(email)) return fail("Please enter a valid email address.", "email");
  $("go").setAttribute("aria-busy", "true");
  try {
    const r = await fetch("/api/patient/signin", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, phone: via === "phone" ? phone : null, email: via === "email" ? email : null,
                             google_credential: googleCredential }),
    });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.detail || "Couldn't sign you in. Please try again.");
    location.replace("/");
  } catch (err) {
    fail(err.message === "Failed to fetch" ? "Can't reach the server." : err.message);
  } finally {
    $("go").removeAttribute("aria-busy");
  }
});

function fail(msg, field) {
  $("error").textContent = msg;
  if (field) $(field).focus();
}
$("name").focus();
