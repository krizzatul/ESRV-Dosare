document.getElementById("f").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target, err = document.getElementById("err"), btn = f.querySelector("button");
  err.textContent = "";
  btn.disabled = true;
  try {
    const r = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json", "x-dosare-request": "1" },
      body: JSON.stringify({ username: f.username.value, password: f.password.value, code: f.code.value }),
    });
    const d = await r.json().catch(() => ({}));
    if (r.ok && d.need_code) {       // parola e bună; contul are 2FA: al doilea pas
      f.code.hidden = false; f.code.required = true; f.password.readOnly = true; f.username.readOnly = true;
      document.getElementById("sub").textContent = "Introdu codul din aplicația de pe telefon";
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
