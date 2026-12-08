/* Caller page: who is signed in, and sign out. */
fetch("/api/patient/me").then((r) => (r.ok ? r.json() : Promise.reject(r.status))).then((p) => {
  document.getElementById("meName").textContent = `${p.name.split(" ")[0]} · ${p.patient_id}`;
  document.getElementById("me").hidden = false;
}).catch((status) => { if (status === 401) location.href = "/signin"; });
document.getElementById("signOut").addEventListener("click", async () => {
  await fetch("/api/patient/signout", { method: "POST" });
  location.href = "/signin";
});
