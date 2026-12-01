// Shows why the last login failed (the server redirects to /login?e=1 or ?e=locked).
const e = new URLSearchParams(location.search).get("e");
if (e) {
  const p = document.getElementById("err");
  p.textContent = e === "locked" ? "Too many failed logins from this address. Wait 5 minutes."
                                 : "Wrong user or password.";
  p.hidden = false;
}
