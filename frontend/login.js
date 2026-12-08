/* Sign in: the username decides where you land (front desk -> /staff, admin -> /admin). */
const $ = (id) => document.getElementById(id);
const next = new URLSearchParams(location.search).get("next") || "";
if (next === "/admin") $("lede").textContent = "Sign in to the admin console";

// already signed in? go straight on
fetch("/api/me").then((r) => r.json()).then(({ role }) => {
  if (role === "admin") location.replace(next || "/admin");
  else if (role === "staff" && next !== "/admin") location.replace("/staff");
}).catch(() => {});

$("peek").addEventListener("click", () => {
  const shown = $("pass").type === "text";
  $("pass").type = shown ? "password" : "text";
  $("peek").textContent = shown ? "Show" : "Hide";
  $("peek").setAttribute("aria-pressed", String(!shown));
});

$("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const username = $("user").value.trim(), password = $("pass").value;
  if (!username || !password) { $("error").textContent = "Enter your username and password."; return; }
  $("go").setAttribute("aria-busy", "true");
  $("error").textContent = "";
  try {
    const r = await fetch("/api/login", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ username, password }),
    });
    if (!r.ok) throw new Error("Wrong username or password.");
    const { role, home } = await r.json();
    location.replace(role === "admin" ? (next || home) : (next === "/admin" ? "/staff" : home));
  } catch (err) {
    $("error").textContent = err.message === "Failed to fetch" ? "Can't reach the server." : err.message;
    const card = document.querySelector(".card");
    card.classList.remove("shake"); void card.offsetWidth; card.classList.add("shake");
    $("pass").select();
  } finally {
    $("go").removeAttribute("aria-busy");
  }
});
$("user").focus();
