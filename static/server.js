// eSurvey Dosare — legătura paginii tracker-ului cu serverul.
// Pagina tracker-ului (tracker.js) a fost scrisă pentru Claude, unde se salva republicându-se. Aici îi dăm aceleași
// două servicii pe care le folosea acolo — „artifact” (salvarea) și „downloads” (fișiere Excel/PDF) — dar prin server.
(function () {
  "use strict";
  var D = window.DOSARE = { state: null, rev: 0, me: null, saving: 0, apply: null };
  var EMPTY = { dosare: [], programari: [], cp: [], registru: [] };

  function api(path, opts) {
    opts = opts || {};
    var h = { "x-dosare-request": "1" };
    if (opts.body !== undefined && typeof opts.body === "string") h["Content-Type"] = "application/json";
    return fetch(path, { method: opts.method || "GET", body: opts.body, headers: Object.assign(h, opts.headers || {}) })
      .then(function (r) {
        if (r.status === 401) { setTimeout(function () { location.href = "/login"; }, 1200); var e = new Error("Sesiunea a expirat."); e.code = "auth"; throw e; }
        return r.json().catch(function () { return {}; }).then(function (d) {
          if (!r.ok) { var err = new Error(d.detail || ("Eroare " + r.status)); err.status = r.status; throw err; }
          return d;
        });
      });
  }
  D.api = api;

  function hhmm(ts) { return ts ? new Date(ts).toLocaleTimeString("ro-RO", { hour: "2-digit", minute: "2-digit" }) : ""; }
  function sync(text) { var el = document.getElementById("dbar-sync"); if (el) el.textContent = text; }

  function fill(state) {        // colecțiile lipsă (date încă neimportate) ca liste goale
    var s = state || {};
    Object.keys(EMPTY).forEach(function (k) { if (!Array.isArray(s[k])) s[k] = []; });
    return s;
  }

  // ---------------------------------------------------------------- salvarea
  var artifact = {
    publish: function (state) {
      D.saving++;
      sync("Se salvează…");
      return api("/api/state", { method: "PUT", body: JSON.stringify({ base: D.rev, state: state }) })
        .then(function (r) {
          D.rev = r.rev;
          if (r.state) D.state = fill(r.state);
          sync("Salvat " + hhmm(new Date().toISOString()) + " · v" + r.rev);
          hideBanner();
          return r;
        }, function (e) {
          if (e.status === 409) { e.code = "conflict"; sync("Neschimbat"); }
          else sync("Nesalvat");
          throw e;
        })
        .finally(function () { D.saving--; });
    }
  };

  // ---------------------------------------------------------------- fișierele descărcate (Excel, PDF)
  var downloads = {
    save: function (o) {
      var blob = o.data instanceof Blob ? o.data : new Blob([o.data]);
      var url = URL.createObjectURL(blob), a = document.createElement("a");
      a.href = url; a.download = o.filename || "fisier";
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
      return Promise.resolve();
    }
  };

  window.claude = { use: function (name) { return Promise.resolve(name === "artifact" ? artifact : name === "downloads" ? downloads : null); } };

  // ---------------------------------------------------------------- date noi salvate de alții
  var banner = document.getElementById("dbanner");
  function hideBanner() { banner.hidden = true; banner.textContent = ""; }
  D.reload = function () {
    return api("/api/state").then(function (d) {
      D.rev = d.rev; D.state = fill(d.state);
      if (D.apply) D.apply(D.state);
      sync("Actualizat " + hhmm(new Date().toISOString()) + " · v" + d.rev);
      hideBanner();
    }).catch(function (e) { sync(e.message); });
  };
  function poll() {
    if (document.hidden || D.saving || !D.me) return;
    api("/api/state/rev").then(function (r) {
      if (r.backup_error !== undefined && window.DOSARE_CONT) window.DOSARE_CONT.backup(r.backup_error);
      if (r.rev <= D.rev || D.saving) return;
      banner.innerHTML = "";
      var t = document.createElement("span");
      t.textContent = (r.user && r.user !== D.me.user ? r.user : "Altcineva") + " a salvat modificări noi la " + hhmm(r.ts) + ".";
      var b = document.createElement("button");
      b.type = "button"; b.textContent = "Actualizează lista"; b.className = "primary";
      b.addEventListener("click", function () { D.reload(); });
      banner.append(t, b);
      banner.hidden = false;
    }).catch(function () { /* fără rețea: încercăm din nou la următorul pas */ });
  }

  // ---------------------------------------------------------------- pornire
  function start() {
    api("/api/me").then(function (me) {
      D.me = me;
      if (window.DOSARE_CONT) window.DOSARE_CONT.start(me);
      if (me.needs_2fa_setup) return null;          // cont.js cere întâi configurarea 2FA
      return api("/api/state");
    }).then(function (d) {
      if (!d) return;
      D.rev = d.rev; D.state = fill(d.state);
      sync(d.rev ? "Date v" + d.rev : "Fără date");
      var sc = document.createElement("script");
      sc.src = "/static/tracker.js";
      sc.onload = function () { if (!d.rev && window.DOSARE_CONT) window.DOSARE_CONT.noData(); };
      document.body.appendChild(sc);
      setInterval(poll, 20000);
      document.addEventListener("visibilitychange", poll);
    }).catch(function (e) { if (e.code !== "auth") sync("Serverul nu răspunde: " + e.message); });
  }
  start();
})();
