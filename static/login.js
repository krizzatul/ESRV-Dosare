// Utilizatorul, parola și codul stau pe aceeași pagină. Din internet codul se cere de la început (serverul îl afișează),
// ca nimeni să nu afle de afară că a nimerit parola. În birou, câmpul apare doar dacă 2FA e pornit și contul îl are.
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
    if (r.ok && d.need_code) {       // doar în birou: parola e bună, contul are 2FA
      f.code.hidden = false; f.code.required = true; f.password.readOnly = true; f.username.readOnly = true;
      f.code.focus();
      return;
    }
    if (r.ok) {
      try { sessionStorage.setItem("dosare_prev", JSON.stringify(d.previous || null)); } catch { /* fără stocare */ }
      location.href = "/";
      return;
    }
    err.textContent = d.detail || "Eroare la autentificare.";
    f.code.value = "";
  } catch {
    err.textContent = "Serverul nu răspunde.";
  } finally {
    btn.disabled = false;
  }
});
