// eSurvey Dosare — contul meu, 2FA, istoricul versiunilor și administrarea (conturi, jurnal, import).
(function () {
  "use strict";
  var $ = function (s, el) { return (el || document).querySelector(s); };
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function api(p, o) { return window.DOSARE.api(p, o); }
  function post(p, body) { return api(p, { method: "POST", body: JSON.stringify(body || {}) }); }
  function when(ts) { return ts ? new Date(ts).toLocaleString("ro-RO", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "—"; }
  var me = null;

  function toast(text, bad) {
    var t = document.createElement("div");
    t.className = "dtoast" + (bad ? " bad" : "");
    t.textContent = text;
    document.body.appendChild(t);
    setTimeout(function () { t.remove(); }, bad ? 7000 : 3500);
  }

  function modal(title, body, buttons, cls, sticky) {
    var bg = document.createElement("div");
    bg.className = "dmodal-bg";
    bg.innerHTML = '<div class="dmodal ' + (cls || "") + '" role="dialog" aria-modal="true"><h3>' + esc(title) + '</h3><div class="mb">' + body +
      '</div><div class="buttons">' + buttons + "</div></div>";
    if (!sticky) {
      bg.addEventListener("mousedown", function (e) { if (e.target === bg) bg.remove(); });
      bg.addEventListener("keydown", function (e) { if (e.key === "Escape") bg.remove(); });
    }
    document.body.appendChild(bg);
    return bg;
  }

  // Confirmare pentru acțiunile importante: cu 2FA oprit în birou ajunge un clic, altfel codul de pe telefon.
  function askCode(text) {
    return new Promise(function (res) {
      var need = !me || me.twofa !== false;
      var m = modal(need ? "Confirmă cu codul 2FA" : "Confirmare", '<p style="margin-top:0">' + text + "</p>" +
        (need ? '<label class="frow">Codul tău 2FA<input id="cc" inputmode="numeric" maxlength="7" autocomplete="one-time-code"></label>' : ""),
        '<button type="button" data-x="no">Anulează</button><button type="button" class="primary" data-x="yes">Confirmă</button>');
      var inp = $("#cc", m);
      if (inp) inp.focus();
      function done(ok) { var v = inp ? inp.value.trim() : ""; m.remove(); res(ok ? v : null); }
      if (inp) inp.addEventListener("keydown", function (e) { if (e.key === "Enter") done(true); });
      m.addEventListener("click", function (e) { var x = e.target.dataset.x; if (x) done(x === "yes"); });
    });
  }

  // ---------------------------------------------------------------- 2FA
  function setup2fa(forced, creds) {
    post("/api/me/2fa/begin", creds || {}).then(function (r) {
      var m = modal(forced ? "Activează autentificarea în doi pași" : "Autentificare în doi pași",
        (forced ? '<p class="dnote">Pentru administratori, 2FA e obligatoriu. Configurează-l ca să poți folosi aplicația.</p>' : "") +
        '<p style="margin-top:0">Scanează codul cu Google Authenticator, Microsoft Authenticator sau altă aplicație de autentificare, apoi scrie codul de 6 cifre afișat.</p>' +
        '<div class="qr">' + r.qr + "<br><code>" + esc(r.secret) + "</code></div>" +
        '<label class="frow">Cod din aplicație<input id="c2" inputmode="numeric" maxlength="7" autocomplete="one-time-code"></label>',
        (forced ? '<button type="button" data-x="out" class="danger" style="margin-right:auto">Ieșire din cont</button>' : '<button type="button" data-x="no">Anulează</button>') +
        '<button type="button" class="primary" data-x="ok">Activează</button>', "", forced);
      $("#c2", m).focus();
      m.addEventListener("click", function (e) {
        var x = e.target.dataset.x;
        if (x === "no") m.remove();
        if (x === "out") post("/api/logout").finally(function () { location.href = "/login"; });
        if (x === "ok") post("/api/me/2fa/confirm", { code: $("#c2", m).value }).then(function () {
          m.remove(); toast("Autentificarea în doi pași e activă."); if (forced) location.reload(); else me.totp = true;
        }, function (err) { toast(err.message, true); });
      });
    }, function (e) { toast(e.message, true); });
  }

  // ---------------------------------------------------------------- contul meu
  function openAccount() {
    var admin = me.role === "admin";
    var twoTxt = me.public
      ? (me.totp ? "Activă: poți intra și din afara biroului, la <b>" + esc(me.publicUrl) + "</b>, cu parola și codul de pe telefon."
        : "Inactivă. Activeaz-o ca să poți intra din afara biroului, la <b>" + esc(me.publicUrl) + "</b>, cu parola și codul de pe telefon.") +
        (me.external ? "" : " În birou ajunge parola.")
      : (me.totp ? "Activă." : "Inactivă. Din afara biroului se poate intra doar cu 2FA activat.");
    var m = modal("Contul meu",
      '<p class="muted" style="margin-top:0">Conectat ca <b>' + esc(me.name || me.user) + "</b> (" + esc(me.user) + ", " + (admin ? "administrator" : "utilizator") + ")" +
      " · versiunea " + esc(me.version) + "</p>" +
      "<h4>Schimbă parola</h4>" +
      '<label class="frow">Parola actuală<input type="password" id="pc" autocomplete="current-password"></label>' +
      '<label class="frow">Parola nouă (minim 12 caractere)<input type="password" id="pn" autocomplete="new-password"></label>' +
      (me.totp && me.twofa ? '<label class="frow">Cod 2FA<input id="pk" inputmode="numeric" maxlength="7" autocomplete="one-time-code"></label>' : "") +
      '<p><button type="button" class="primary" data-x="pw">Schimbă parola</button></p>' +
      "<h4>Autentificare în doi pași (2FA)</h4><p class=\"muted\">" + twoTxt + "</p>" +
      '<p><button type="button" data-x="2fa">' + (me.totp ? "Mută pe alt telefon" : "Activează 2FA") + "</button>" +
      (me.totp ? ' <button type="button" data-x="2off" class="danger">Dezactivează</button>' : "") + "</p>",
      '<button type="button" data-x="out" class="danger" style="margin-right:auto">Ieșire din cont</button><button type="button" data-x="no">Închide</button>');
    m.addEventListener("click", function (e) {
      var x = e.target.dataset.x;
      if (x === "no") m.remove();
      if (x === "out") post("/api/logout").finally(function () { location.href = "/login"; });
      if (x === "pw") post("/api/me/password", { current: $("#pc", m).value, new: $("#pn", m).value, code: ($("#pk", m) || {}).value || "" })
        .then(function () { m.remove(); toast("Parola a fost schimbată. Celelalte sesiuni au fost închise."); }, function (err) { toast(err.message, true); });
      if (x === "2fa") {
        if (!me.totp && !me.public) { m.remove(); setup2fa(false); return; }
        var q = modal(me.totp ? "Mută 2FA pe alt telefon" : "Activează 2FA",
          '<label class="frow">Parola ta<input type="password" id="qp" autocomplete="current-password"></label>' +
          (me.totp && me.twofa ? '<label class="frow">Codul de pe telefonul actual<input id="qc" inputmode="numeric" maxlength="7"></label>' : ""),
          '<button type="button" data-x="no">Anulează</button><button type="button" class="primary" data-x="ok">Continuă</button>');
        q.addEventListener("click", function (ev) {
          var y = ev.target.dataset.x; if (!y) return;
          var v = { password: $("#qp", q).value, code: ($("#qc", q) || {}).value || "" };
          q.remove(); if (y === "ok") { m.remove(); setup2fa(false, v); }
        });
      }
      if (x === "2off") {
        var q2 = modal("Dezactivează 2FA", '<p style="margin-top:0">Fără 2FA nu mai poți intra din afara biroului.</p><label class="frow">Codul de pe telefon<input id="qd" inputmode="numeric" maxlength="7"></label>',
          '<button type="button" data-x="no">Anulează</button><button type="button" class="danger" data-x="ok">Dezactivează</button>');
        q2.addEventListener("click", function (ev) {
          var y = ev.target.dataset.x; if (!y) return;
          var code = $("#qd", q2).value; q2.remove();
          if (y === "ok") post("/api/me/2fa/disable", { code: code }).then(function () { me.totp = false; m.remove(); toast("2FA dezactivat."); }, function (err) { toast(err.message, true); });
        });
      }
    });
  }

  // ---------------------------------------------------------------- administrare
  function openAdmin(tab) {
    var m = modal("Administrare", '<div class="dtabs"><a data-t="users">Utilizatori</a><a data-t="istoric">Istoric</a><a data-t="backup">Copii de siguranță</a><a data-t="import">Import date</a><a data-t="audit">Jurnal</a></div><div id="adm"></div>',
      '<button type="button" data-x="no">Închide</button>', "wide");
    function show(t) {
      m.querySelectorAll("[data-t]").forEach(function (a) { a.classList.toggle("on", a.dataset.t === t); });
      ({ users: admUsers, istoric: admHistory, backup: admBackup, import: admImport, audit: admAudit })[t]($("#adm", m));
    }
    m.addEventListener("click", function (e) {
      if (e.target.dataset.x === "no") m.remove();
      var t = e.target.closest("[data-t]"); if (t) show(t.dataset.t);
    });
    show(tab || "users");
  }

  function admHistory(el) {
    el.innerHTML = '<p class="muted">Se încarcă…</p>';
    api("/api/istoric").then(function (d) {
      var cur = window.DOSARE.rev;
      el.innerHTML = '<p class="muted" style="margin-top:0">Fiecare salvare devine o versiune nouă. Versiunile mai vechi de 14 zile se păstrează câte una pe zi. ' +
        "Poți descărca sau restaura orice versiune; restaurarea face o versiune nouă, nu șterge nimic.</p>" +
        '<table class="dlist"><thead><tr><th>Versiune</th><th>Data</th><th>Cine</th><th>Ce s-a schimbat</th><th></th></tr></thead><tbody>' +
        d.versiuni.map(function (v) {
          return "<tr><td>v" + v.rev + (v.rev === cur ? ' <span class="pill">curentă</span>' : "") + "</td><td>" + esc(when(v.ts)) + "</td><td>" + esc(v.user) + "</td><td>" +
            esc([v.nota, v.schimbari].filter(Boolean).join(" · ") || "—") + '</td><td class="act"><a href="/api/istoric/' + v.rev + '" download>Descarcă</a>' +
            (v.rev === cur ? "" : ' <button type="button" data-rev="' + v.rev + '">Restaurează</button>') + "</td></tr>";
        }).join("") + "</tbody></table>" +
        '<p class="muted">Copii zilnice pe server (data\\copii): ' + (d.copii.length ? d.copii.length + ", ultima " + esc(d.copii[0].name) : "încă niciuna") +
        '. <a href="/api/export" download>Descarcă datele de acum (JSON)</a></p>';
      $("table", el).addEventListener("click", function (e) {
        var b = e.target.closest("[data-rev]"); if (!b) return;
        var rev = +b.dataset.rev;
        askCode("Readuci datele la versiunea <b>v" + rev + "</b>. Ce s-a salvat după ea rămâne în istoric și poate fi readus.").then(function (code) {
          if (code === null) return;
          post("/api/istoric/" + rev + "/restaurare", { code: code }).then(function (r) {
            toast("Datele au fost readuse la v" + rev + " (versiune nouă: v" + r.rev + ").");
            window.DOSARE.reload().then(function () { if (el.isConnected) admHistory(el); });
          }, function (err) { toast(err.message, true); });
        });
      });
    }, function (e) { el.innerHTML = '<p class="dnote">' + esc(e.message) + "</p>"; });
  }

  function admUsers(el) {
    el.innerHTML = '<p class="muted">Se încarcă…</p>';
    api("/api/admin/users").then(function (users) {
      el.innerHTML = '<table class="dlist"><thead><tr><th>Utilizator</th><th>Nume</th><th>Rol</th><th>2FA</th><th>Ultima conectare</th><th></th></tr></thead><tbody>' +
        users.map(function (u) {
          return "<tr><td><b>" + esc(u.user) + "</b></td><td>" + esc(u.name) + '</td><td><span class="pill">' + (u.role === "admin" ? "administrator" : "utilizator") + "</span></td>" +
            "<td>" + (u.totp ? "da" : '<span class="muted">nu</span>') + "</td><td>" + esc(when(u.last_login)) + '</td><td class="act">' +
            (u.user === me.user ? "" : '<button type="button" data-role="' + esc(u.user) + '" data-v="' + (u.role === "admin" ? "utilizator" : "admin") + '">' + (u.role === "admin" ? "Fă utilizator" : "Fă admin") + "</button> " +
              '<button type="button" data-2fa="' + esc(u.user) + '"' + (u.totp ? "" : " disabled") + ">Resetează 2FA</button> " +
              '<button type="button" class="danger" data-del="' + esc(u.user) + '">Șterge</button>') + "</td></tr>";
        }).join("") + "</tbody></table>" +
        "<h4>Cont nou</h4><div class=\"grid2\">" +
        '<label class="frow">Utilizator (pentru autentificare)<input id="nu" autocomplete="off"></label>' +
        '<label class="frow">Nume afișat<input id="nn" autocomplete="off"></label>' +
        '<label class="frow">Parolă inițială (minim 12 caractere)<input id="np" type="password" autocomplete="new-password"></label>' +
        '<label class="frow">Rol<select id="nr"><option value="utilizator">Utilizator</option><option value="admin">Administrator</option></select></label></div>' +
        '<p><button type="button" class="primary" id="ncreate">Creează contul</button></p>' +
        '<p class="muted">Utilizatorii pot face tot ce ține de dosare. Administratorii pot în plus să gestioneze conturile, să importe date și să restaureze versiuni.</p>';
      $("#ncreate", el).addEventListener("click", function () {
        var user = $("#nu", el).value.trim();
        askCode("Creezi contul <b>" + esc(user) + "</b>.").then(function (code) {
          if (code === null) return;
          post("/api/admin/users", { action: "create", user: user, name: $("#nn", el).value, password: $("#np", el).value, role: $("#nr", el).value, code: code })
            .then(function () { toast("Contul " + user + " a fost creat. Comunică-i parola inițială."); admUsers(el); }, function (e) { toast(e.message, true); });
        });
      });
      el.querySelector("tbody").addEventListener("click", function (e) {
        var b = e.target.closest("button"); if (!b) return;
        var action, user, text, extra = {};
        if (b.dataset.del) { action = "delete"; user = b.dataset.del; text = "Ștergi contul <b>" + esc(user) + "</b>. Ce a salvat rămâne în date și în istoric."; }
        else if (b.dataset["2fa"]) { action = "reset2fa"; user = b.dataset["2fa"]; text = "Scoți 2FA pentru <b>" + esc(user) + "</b> (telefon pierdut). Și-l poate activa din nou din „Cont”, din birou."; }
        else if (b.dataset.role) { action = "role"; user = b.dataset.role; extra.role = b.dataset.v; text = "<b>" + esc(user) + "</b> devine " + (b.dataset.v === "admin" ? "administrator" : "utilizator") + "."; }
        else return;
        askCode(text).then(function (code) {
          if (code === null) return;
          post("/api/admin/users", Object.assign({ action: action, user: user, code: code }, extra)).then(function () { toast("Gata."); admUsers(el); }, function (err) { toast(err.message, true); });
        });
      });
    }, function (e) { el.innerHTML = '<p class="dnote">' + esc(e.message) + "</p>"; });
  }

  var ZILE = ["Lu", "Ma", "Mi", "Jo", "Vi", "Sâ", "Du"];
  function size(n) { return n >= 1e12 ? (n / 1e12).toFixed(1) + " TB" : n >= 1e9 ? Math.round(n / 1e9) + " GB" : n >= 1e6 ? (n / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1e3)) + " KB"; }
  function admBackup(el) {
    el.innerHTML = '<p class="muted">Se încarcă…</p>';
    api("/api/admin/backup").then(function (d) {
      var st = d.status || {};
      el.innerHTML = '<p style="margin-top:0">Alegi unde și când se salvează o copie a tuturor datelor (dosare, programări, evidența lucrărilor, RGI). ' +
        "Cel mai sigur e pe alt disc decât cel al aplicației.</p>" +
        (st.error ? '<p class="dnote">Ultima încercare (' + esc(when(st.error_at)) + ") nu a reușit: " + esc(st.error) + "</p>" : "") +
        (d.note ? '<p class="dnote">' + esc(d.note) + "</p>" : "") +
        (d.same_disk ? '<p class="dnote">Dosarul ales e pe același disc cu datele: dacă se strică discul, se pierd și copiile.</p>' : "") +
        '<label class="bkon"><input type="checkbox" id="bk-on"' + (d.enabled ? " checked" : "") + "> Fă copii automat</label>" +
        '<div class="frow"><label for="bk-dest">Dosarul de pe server</label><div class="bkdest"><input id="bk-dest" value="' + esc(d.dest) + '" placeholder="ex: E:\\Backup Dosare" autocomplete="off" spellcheck="false"><button type="button" id="bk-browse">Răsfoiește…</button></div></div>' +
        (d.drives.length ? '<p class="bkdrv"><span class="muted">Discuri:</span> ' + d.drives.map(function (x) {
          return '<button type="button" data-drv="' + esc(x.drive) + '">' + esc(x.drive) + ' <span class="muted">' + size(x.free) + " liber</span></button>"; }).join(" ") + "</p>" : "") +
        '<div class="frow">Orele<div id="bk-times"></div></div>' +
        '<div class="frow">Zilele<div class="bkdays">' + ZILE.map(function (z, i) {
          return '<label><input type="checkbox" data-day="' + i + '"' + (d.days.indexOf(i) >= 0 ? " checked" : "") + "> " + z + "</label>"; }).join("") + "</div></div>" +
        '<label class="frow">Câte copii se păstrează (cele mai vechi se șterg singure)<input id="bk-keep" type="number" min="1" max="1000" value="' + d.keep + '" style="width:110px"></label>' +
        '<p><button type="button" class="primary" id="bk-save">Salvează</button> <button type="button" id="bk-run"' + (d.dest ? "" : " disabled") + ">Fă o copie acum</button></p>" +
        '<p class="muted">Ultima copie: ' + (st.ok ? esc(when(st.ok)) + " · " + esc(st.file) + " (" + size(st.size || 0) + ")" : "încă niciuna") +
        (d.next ? "<br>Următoarea: " + esc(when(d.next)) : "") + (d.dest ? "<br>Copii în dosar: " + d.files.length : "") + "</p>" +
        '<p class="muted">O copie se readuce din <b>Import date</b>. Fișierele nu sunt criptate și conțin datele clienților, deci nu alege un dosar partajat. ' +
        "Conturile aplicației nu intră aici; ele sunt în copia setărilor din Server Manager.</p>";
      var times = d.times.slice(), box = $("#bk-times", el);
      function read() { times = Array.prototype.map.call(box.querySelectorAll("input"), function (i) { return i.value; }); }
      function draw() {
        box.innerHTML = times.map(function (t, i) {
          return '<span class="bkt"><input type="time" value="' + esc(t) + '" aria-label="Ora ' + (i + 1) + '">' +
            (times.length > 1 ? '<button type="button" data-rm="' + i + '" aria-label="Scoate ora">×</button>' : "") + "</span>"; }).join("") +
          (times.length < 6 ? '<button type="button" data-add="1">+ oră</button>' : "");
      }
      draw();
      box.addEventListener("click", function (e) {
        var b = e.target.closest("button"); if (!b) return;
        read();
        if (b.dataset.add) times.push("13:00"); else times.splice(+b.dataset.rm, 1);
        draw();
      });
      el.querySelectorAll("[data-drv]").forEach(function (b) {
        b.addEventListener("click", function () { $("#bk-dest", el).value = b.dataset.drv + "Backup Dosare"; });
      });
      $("#bk-browse", el).addEventListener("click", function () {
        pickFolder($("#bk-dest", el).value, function (p) { $("#bk-dest", el).value = p; });
      });
      $("#bk-save", el).addEventListener("click", function () {
        read();
        var body = { enabled: $("#bk-on", el).checked, dest: $("#bk-dest", el).value, times: times, keep: +$("#bk-keep", el).value,
          days: Array.prototype.map.call(el.querySelectorAll("[data-day]:checked"), function (x) { return +x.dataset.day; }) };
        askCode(body.enabled ? "Copiile se vor face automat în <b>" + esc(body.dest) + "</b>." : "Copiile automate vor fi oprite.").then(function (code) {
          if (code === null) return;
          body.code = code;
          post("/api/admin/backup", body).then(function () { backupMark(""); toast("Salvat."); admBackup(el); }, function (e) { toast(e.message, true); });
        });
      });
      $("#bk-run", el).addEventListener("click", function () {
        this.disabled = true;
        post("/api/admin/backup/run").then(function (r) { backupMark(""); toast("Copie făcută: " + r.file); admBackup(el); }, function (e) { toast(e.message, true); admBackup(el); });
      });
    }, function (e) { el.innerHTML = '<p class="dnote">' + esc(e.message) + "</p>"; });
  }
  // Alege un dosar de pe server (nu de pe calculatorul de pe care te uiți).
  function pickFolder(start, done) {
    var m = modal("Alege dosarul de pe server", '<div class="fpath" id="fp-path"></div><div class="flist" id="fp-list"></div>' +
      '<div class="frow"><label for="fp-new">Dosar nou aici (opțional; se creează la salvare)</label><input id="fp-new" placeholder="ex: Backup Dosare" autocomplete="off"></div>',
      '<button type="button" data-x="no">Anulează</button><button type="button" class="primary" data-x="ok" disabled>Alege acest dosar</button>');
    var cur = "";
    function join(a, b) { return !a ? b : a + (/[\\/]$/.test(a) ? "" : a.charAt(0) === "/" ? "/" : "\\") + b; }
    function go(path, first) {
      post("/api/admin/backup/foldere", { path: path }).then(function (r) {
        cur = r.path;
        $("#fp-path", m).textContent = cur || "Discurile serverului";
        $('[data-x="ok"]', m).disabled = !cur;
        var list = $("#fp-list", m);
        list.textContent = "";
        function row(text, target, up) {
          var b = document.createElement("button");
          b.type = "button"; b.className = up ? "up" : ""; b.textContent = text;
          b.addEventListener("click", function () { go(target); });
          list.appendChild(b);
        }
        if (r.parent !== null) row("↑ Înapoi", r.parent, true);
        r.dirs.forEach(function (n) { row(n, join(cur, n)); });
        if (!r.dirs.length) { var e = document.createElement("p"); e.className = "muted"; e.textContent = "Niciun subdosar."; list.appendChild(e); }
        list.scrollTop = 0;
      }, function (e) { if (first) go(""); else toast(e.message, true); });      // dosarul scris nu există încă: pornim de la discuri
    }
    m.addEventListener("click", function (e) {
      var x = e.target.dataset.x; if (!x) return;
      var n = $("#fp-new", m).value.trim();
      if (x === "ok" && /[\\/:*?"<>|]/.test(n)) return toast('Numele dosarului nu poate conține \\ / : * ? " < > |', true);
      m.remove();
      if (x === "ok") done(n ? join(cur, n) : cur);
    });
    go(start.trim(), true);
  }

  function backupMark(err) {
    var b = $("#dbar-adm");
    b.classList.toggle("alert", !!err);
    b.title = err ? "Copia de siguranță nu a reușit" : "";
  }

  function admImport(el) {
    el.innerHTML = '<p style="margin-top:0">Încarcă pagina <b>Dosare OCPI</b> salvată din Claude (fișierul .html, cu toate datele în ea), un export JSON sau o copie de siguranță (.json.gz) din această aplicație. ' +
      "Datele încărcate devin versiunea curentă; cele de acum rămân în <b>Istoric</b> și pot fi readuse oricând.</p>" +
      '<p><input type="file" id="impf" accept=".html,.htm,.json,.gz"></p><p><button type="button" class="primary" id="impgo" disabled>Importă</button></p><div id="impres"></div>';
    var f = $("#impf", el), go = $("#impgo", el);
    f.addEventListener("change", function () { go.disabled = !f.files.length; });
    go.addEventListener("click", function () {
      var file = f.files[0]; if (!file) return;
      askCode("Înlocuiești datele de acum cu cele din <b>" + esc(file.name) + "</b>.").then(function (code) {
        if (code === null) return;
        go.disabled = true;
        file.arrayBuffer().then(function (buf) {
          return api("/api/import", { method: "POST", body: buf, headers: { "Content-Type": "application/octet-stream", "x-dosare-code": code } });
        }).then(function (r) {
          var c = r.counts || {};
          $("#impres", el).innerHTML = '<p class="dok">Import reușit: versiunea v' + r.rev + " · " + (c.dosare || 0) + " dosare OCPI, " + (c.programari || 0) + " programări, " +
            (c.cp || 0) + " înregistrări în evidența lucrărilor, " + (c.registru || 0) + " în RGI.</p>";
          window.DOSARE.reload();
        }, function (e) { $("#impres", el).innerHTML = '<p class="dnote">' + esc(e.message) + "</p>"; })
          .finally(function () { go.disabled = false; });
      });
    });
  }

  function admAudit(el) {
    el.innerHTML = '<p class="muted">Se încarcă…</p>';
    api("/api/admin/audit").then(function (rows) {
      el.innerHTML = '<table class="dlist"><thead><tr><th>Ora</th><th>Utilizator</th><th>Acțiune</th><th>Detalii</th><th>IP</th></tr></thead><tbody>' +
        (rows.map(function (r) {
          return '<tr class="' + (r.ok ? "" : "bad") + '"><td>' + esc(when(r.time)) + "</td><td>" + esc(r.user || "") + "</td><td>" + esc(r.action) + "</td><td>" + esc(r.detail || "") + "</td><td>" + esc(r.ip || "") + "</td></tr>";
        }).join("") || '<tr><td colspan="5" class="muted">Nimic încă.</td></tr>') + "</tbody></table>";
    }, function (e) { el.innerHTML = '<p class="dnote">' + esc(e.message) + "</p>"; });
  }

  // ---------------------------------------------------------------- pornire (apelat de server.js)
  window.DOSARE_CONT = {
    start: function (m) {
      me = m;
      $("#dbar-who").textContent = me.name || me.user;
      $("#dbar-adm").hidden = me.role !== "admin";
      $("#dbar-cont").addEventListener("click", openAccount);
      $("#dbar-adm").addEventListener("click", function () { openAdmin(this.classList.contains("alert") ? "backup" : "users"); });
      backupMark(me.backup_error);
      if (me.backup_error) toast("Copia de siguranță nu a reușit. Vezi Administrare → Copii de siguranță.", true);
      if (me.needs_2fa_setup) setup2fa(true);
      else if (me.public && !me.totp && !me.external) {
        var b = $("#dbanner");
        b.innerHTML = '<span>Poți intra și din afara biroului, la <b>' + esc(me.publicUrl) + "</b>, după ce activezi 2FA pentru contul tău.</span>";
        var x = document.createElement("button"); x.type = "button"; x.textContent = "Activează 2FA";
        x.addEventListener("click", function () { b.hidden = true; openAccount(); });
        b.appendChild(x); b.hidden = false;
      }
    },
    noData: function () {
      if (me.role === "admin") {
        var m = modal("Bun venit în eSurvey Dosare", '<p style="margin-top:0">Aplicația nu are încă date. Importă pagina <b>Dosare OCPI</b> salvată din Claude: toate dosarele, programările, evidența lucrărilor și RGI-ul trec aici.</p>',
          '<button type="button" data-x="no">Mai târziu</button><button type="button" class="primary" data-x="imp">Importă date</button>');
        m.addEventListener("click", function (e) { var x = e.target.dataset.x; if (x) m.remove(); if (x === "imp") openAdmin("import"); });
      } else toast("Aplicația nu are încă date: un administrator trebuie să le importe.", true);
    },
    toast: toast
  };
})();
