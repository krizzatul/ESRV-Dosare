// Utilizatorul, parola și codul 2FA se trimit împreună: serverul nu spune care e greșit.
// Câmpul pentru cod îl afișează serverul: din internet mereu, în birou doar cu 2FA pornit.
document.getElementById("ochi").addEventListener("click", (e) => {
  const p = document.getElementById("f").password, on = p.type === "password";
  p.type = on ? "text" : "password";
  e.currentTarget.setAttribute("aria-pressed", on);
  p.focus();
});

document.getElementById("f").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, err = document.getElementById("err"), btn = f.querySelector(".auth-go");
  err.textContent = "";
  btn.disabled = true;
  try {
    const r = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json", "x-dosare-request": "1" },
      body: JSON.stringify({ username: f.username.value, password: f.password.value, code: f.code.value }),
    });
    const d = await r.json().catch(() => ({}));
    if (r.ok) {
      try { sessionStorage.setItem("dosare_prev", JSON.stringify(d.previous || null)); } catch { /* fără stocare */ }
      location.href = "/";
      return;
    }
    err.textContent = d.detail || "Eroare la autentificare.";
    f.code.value = "";
    (f.code.hidden ? f.password : f.code).focus();
  } catch {
    err.textContent = "Serverul nu răspunde.";
  } finally {
    btn.disabled = false;
  }
});
