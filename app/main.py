"""eSurvey Dosare — tracker-ul firmei eSurvey GeoControl pentru dosarele OCPI, programarea lucrărilor, evidența lucrărilor
și numerele CP, și registrul de intrări-ieșiri (RGI).

Rulează pe serverul BLADE, alături de Server Manager și eSurvey AI Hub. Are conturi proprii (parolă; din internet
parolă și cod 2FA). Datele stau în data\\dosare.db, cu toate versiunile lor;
copiile de siguranță se fac în dosarul ales de administrator (copii.py).
"""

import ipaddress
import json
import threading
import time

import pyotp
from fastapi import Depends, FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import auth, copii, store
from .auth import SESSION_COOKIE, audit, client_ip, external, get_session, require_admin, require_user
from .config import CONFIG, STATIC_DIR, VERSION, resolve_path
from .web import _body, _err

app = FastAPI(title="eSurvey Dosare", docs_url=None, redoc_url=None, openapi_url=None)

_MB = 1024 * 1024
BODY_LIMIT = 40 * _MB          # documentul întreg se trimite la fiecare salvare (acum ~0,3 MB)


def lan_ok(ip: str) -> bool:
    """Doar rețelele locale (a doua barieră, după firewall). Se verifică adresa conexiunii, nu antetele de proxy."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    nets = []
    for n in CONFIG.get("allowed_networks") or []:
        try:
            nets.append(ipaddress.ip_network(n, strict=False))
        except ValueError:
            pass
    return any(a in n for n in nets)


def refused(request: Request) -> JSONResponse | None:
    if not lan_ok(auth._peer(request)):
        return JSONResponse({"detail": "eSurvey Dosare e accesibil doar din rețeaua locală a biroului."}, status_code=403)
    if external(request):
        dom, host = auth.public_domain(), request.headers.get("host", "").rsplit(":", 1)[0].lower()
        if not dom or host != dom or client_ip(request) == "?":
            return JSONResponse({"detail": "Accesul din internet la eSurvey Dosare e oprit."}, status_code=403)
        if request.url.path in ("/ca.crt", "/api/health"):       # utile doar în birou și panoului
            return JSONResponse({"detail": "Not Found"}, status_code=404)
    return None


@app.middleware("http")
async def security_headers(request: Request, call_next):
    cl = request.headers.get("content-length")
    if (no := refused(request)) is not None:
        return no
    if request.method not in ("GET", "HEAD", "OPTIONS") and cl and cl.isdigit() and int(cl) > BODY_LIMIT:
        resp = JSONResponse({"detail": f"Cererea depășește limita de {BODY_LIMIT // _MB} MB."}, status_code=413)
    else:
        resp = await call_next(request)
    h = resp.headers
    h["X-Frame-Options"] = "DENY"
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "no-referrer"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    h["Cross-Origin-Resource-Policy"] = "same-origin"
    # blob: pentru fișierele descărcate (Excel, PDF) generate în pagină
    h["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                                    "font-src 'self' data:; script-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
                                    "form-action 'self'; object-src 'none'")
    if CONFIG["secure_cookies"]:
        h["Strict-Transport-Security"] = "max-age=31536000"
    if request.url.path.startswith("/api/"):
        h["Cache-Control"] = "no-store"
    elif request.url.path.startswith("/static/") or request.url.path in ("/", "/login"):
        h.setdefault("Cache-Control", "no-cache")
    return resp


# Singurele rute care răspund fără autentificare; testul tests/test_securitate.py pică dacă apare una nouă.
PUBLIC_ROUTES = {("GET", "/"), ("GET", "/login"), ("GET", "/favicon.ico"), ("POST", "/api/login"),
                 ("GET", "/api/health"), ("GET", "/ca.crt")}


def route_audit() -> dict:
    from fastapi.routing import APIRoute
    from starlette.routing import Mount
    guards = {auth.require_user, auth.require_admin}
    unprotected = []
    for r in app.routes:
        if isinstance(r, Mount) and r.path == "/static":
            continue
        if not isinstance(r, APIRoute):        # ce nu știm verifica apare ca neprotejat, nu ca „OK”
            unprotected.append(f"? {type(r).__name__} {getattr(r, 'path', '')}")
            continue
        calls = {d.call for d in r.dependant.dependencies}
        for meth in r.methods:
            if not (calls & guards) and (meth, r.path) not in PUBLIC_ROUTES:
                unprotected.append(f"{meth} {r.path}")
    return {"unprotected": sorted(unprotected)}


# ============================ PAGINI ============================
@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    if not get_session(request):
        return RedirectResponse("/login", status_code=302)
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    """Câmpul pentru cod: din internet, obligatoriu; în birou, doar cu 2FA pornit și opțional (conturile fără 2FA îl lasă gol)."""
    ext = external(request)
    if not ext and not auth.twofa_on():
        return FileResponse(STATIC_DIR / "login.html")
    h = (STATIC_DIR / "login.html").read_text(encoding="utf-8")
    return HTMLResponse(h.replace('maxlength="7" hidden>', 'maxlength="7" required>' if ext else 'maxlength="7">'))


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(STATIC_DIR / "favicon.ico", media_type="image/x-icon")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ============================ PUBLIC ============================
@app.get("/api/health")
def api_health():
    """Pentru Server Manager: aplicația răspunde și ce versiune are. Nu dă alte informații."""
    return {"app": "eSurvey Dosare", "version": VERSION}


@app.get("/ca.crt")
def ca_cert():
    """Certificatul public al autorității interne a firmei (fără cheia privată), de instalat o dată pe fiecare
    calculator din birou; după aceea browserele acceptă aplicația fără avertisment."""
    from . import tlscert
    if not tlscert.CA_CRT.exists():
        _err(ValueError("Aplicația nu folosește certificatul intern al firmei."), 404)
    return FileResponse(tlscert.CA_CRT, media_type="application/x-x509-ca-cert", filename="eSurvey-CA.crt")


@app.post("/api/login")
async def api_login(request: Request):
    d = await _body(request)
    ip = client_ip(request)
    username, ext = auth.canonical(str(d.get("username", ""))), external(request)
    # conturile se blochează separat din internet: cine le ghicește parola de afară nu le poate închide în birou
    acc = f"internet:{username}" if ext else username
    if auth.is_locked(ip):
        audit(username, "login", "IP blocat temporar", ip, ok=False)
        _err(ValueError(f"Prea multe încercări greșite. Încearcă din nou peste {CONFIG['lockout_minutes']} minute."), 429)
    if auth.account_locked(acc):
        audit(username, "login", "cont blocat temporar", ip, ok=False)
        _err(ValueError("Contul e blocat temporar după prea multe încercări greșite."), 429)
    if ext:
        res = await run_in_threadpool(auth.check_login_external, username, str(d.get("password", "")), str(d.get("code", "")))
    else:
        res = await run_in_threadpool(auth.check_login, username, str(d.get("password", "")), str(d.get("code", "")))
    if res != "ok":
        auth.register_failure(ip)
        if username in auth.get_users():
            auth.register_user_failure(acc)
        audit(username, "login", ("cod 2FA greșit sau lipsă, după o parolă corectă" if res == "bad_code" else "date greșite") + (" (din internet)" if ext else ""), ip, ok=False)
        _err(ValueError(("Utilizator, parolă sau cod 2FA greșit." if ext or auth.twofa_on() else "Utilizator sau parolă greșită.") + (" Un cont fără 2FA nu poate intra din afara biroului: activează-l din birou, la Cont."
                                                                    if ext else "")), 401)
    auth.clear_failures(ip)
    mfa = ext or (auth.twofa_on() and auth.has_totp(username))
    token = auth.create_session(username, ip, request.headers.get("user-agent", ""), mfa=mfa)
    prev = auth.record_login(username, ip)
    audit(username, "login", "din internet" if ext else "", ip)
    resp = JSONResponse({"ok": True, "previous": prev})
    resp.set_cookie(SESSION_COOKIE, token, httponly=True, secure=CONFIG["secure_cookies"], samesite="strict",
                    max_age=CONFIG.get("session_max_hours", 12) * 3600, path="/")
    return resp


# ============================ CONT ============================
@app.post("/api/logout")
def api_logout(s=Depends(require_user)):
    auth.destroy_session(s["token"])
    audit(s["user"], "logout", "", s["ip_now"])
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


@app.get("/api/me")
def api_me(s=Depends(require_user)):
    u = auth.get_users().get(s["user"], {})
    return {"user": s["user"], "name": u.get("name", ""), "role": s["role"], "version": VERSION,
            "totp": bool(u.get("totp")), "needs_2fa_setup": s["needs_2fa_setup"],
            "twofa": auth.twofa_on() or s["external"], "public": bool(auth.public_domain()), "publicUrl": auth.public_url(), "external": s["external"],
            "backup_error": copii.alert() if s["role"] == "admin" else ""}


_pending_2fa: dict = {}


@app.post("/api/me/2fa/begin")
async def api_me_2fa_begin(request: Request, s=Depends(require_user)):
    """Activare sau mutare pe alt telefon. La mutare: parola și codul de pe telefonul actual."""
    d = await _body(request)
    u = auth.get_users().get(s["user"], {})
    if u.get("totp"):
        ok = await run_in_threadpool(auth.verify_password, str(d.get("password", "")), u.get("password", ""))
        if not ok or not auth.verify_code(s["user"], str(d.get("code", "")), force=s["external"]):     # telefon pierdut: din birou ajunge parola
            audit(s["user"], "2FA", "parolă sau cod greșit la mutare", s["ip_now"], ok=False)
            _err(ValueError("Parola sau codul 2FA e greșit."), 403)
    elif auth.public_domain() and not s["needs_2fa_setup"]:      # 2FA deschide accesul din internet: nu ajunge un calculator lăsat pornit
        if not await run_in_threadpool(auth.verify_password, str(d.get("password", "")), u.get("password", "")):
            audit(s["user"], "2FA", "parolă greșită la activare", s["ip_now"], ok=False)
            _err(ValueError("Parola e greșită."), 403)
    secret, uri = auth.new_totp(s["user"])
    _pending_2fa[s["token"]] = (secret, time.time())
    return {"secret": secret, "qr": auth.qr_svg(uri)}


@app.post("/api/me/2fa/confirm")
async def api_me_2fa_confirm(request: Request, s=Depends(require_user)):
    d = await _body(request)
    secret, t0 = _pending_2fa.get(s["token"], (None, 0))
    if not secret or time.time() - t0 > 600:
        _err(ValueError("Configurarea a expirat. Începe din nou."))
    if not pyotp.TOTP(secret).verify(str(d.get("code", "")).replace(" ", ""), valid_window=1):
        _err(ValueError("Codul nu se potrivește. Verifică ora telefonului și încearcă din nou."), 403)
    auth.set_totp(s["user"], secret)
    _pending_2fa.pop(s["token"], None)
    auth.revoke_sessions(s["user"], keep_token=s["token"])
    audit(s["user"], "2FA", "activat", s["ip_now"])
    return {"ok": True}


@app.post("/api/me/2fa/disable")
async def api_me_2fa_disable(request: Request, s=Depends(require_user)):
    d = await _body(request)
    if s["role"] == "admin" and auth.twofa_on():
        _err(ValueError("Pentru administratori, 2FA e obligatoriu."), 403)
    if not auth.verify_code(s["user"], str(d.get("code", "")), force=True):
        _err(ValueError("Cod 2FA greșit."), 403)
    auth.set_totp(s["user"], None)
    auth.revoke_sessions(s["user"], keep_token=None if s["external"] else s["token"])
    audit(s["user"], "2FA", "dezactivat", s["ip_now"])
    return {"ok": True}


@app.post("/api/me/password")
async def api_me_password(request: Request, s=Depends(require_user)):
    d = await _body(request)
    try:
        await run_in_threadpool(auth.change_password, s["user"], str(d.get("current", "")), str(d.get("new", "")),
                                str(d.get("code", "")), s["external"])
    except ValueError as e:
        audit(s["user"], "schimbare parolă", str(e), s["ip_now"], ok=False)
        _err(e)
    auth.revoke_sessions(s["user"], keep_token=s["token"])
    audit(s["user"], "schimbare parolă", "", s["ip_now"])
    return {"ok": True}


# ============================ DATELE TRACKER-ULUI ============================
@app.get("/api/state")
async def api_state(s=Depends(require_user)):
    rev, state = await run_in_threadpool(store.current)
    body = json.dumps({"rev": rev, "state": state}, ensure_ascii=False, separators=(",", ":"))
    return Response(body, media_type="application/json")


@app.get("/api/state/rev")
def api_state_rev(s=Depends(require_user)):
    return {**store.info(), **({"backup_error": copii.alert()} if s["role"] == "admin" else {})}


@app.put("/api/state")
async def api_state_save(request: Request, s=Depends(require_user)):
    d = await _body(request)
    base = d.get("base")
    if not isinstance(base, int) or base < 0:
        _err(ValueError("Lipsește versiunea de la care ai pornit."))
    try:
        r = await run_in_threadpool(store.save, base, d.get("state"), s["user"], str(d.get("nota", ""))[:200])
    except store.Conflict as e:
        _err(e, 409)
    except store.StoreError as e:
        _err(e)
    if r["schimbari"]:
        audit(s["user"], "salvare", f"v{r['rev']}: {r['schimbari']}" + (" (combinată cu altă salvare)" if r["merged"] else ""), s["ip_now"])
    if r["merged"]:                  # pagina primește rezultatul combinat, ca să vadă și ce au salvat ceilalți
        _, state = store.current()
        r["state"] = state
    body = json.dumps(r, ensure_ascii=False, separators=(",", ":"))
    return Response(body, media_type="application/json")


@app.get("/api/istoric")
def api_history(s=Depends(require_admin)):
    return {"versiuni": store.history(300)}


@app.get("/api/istoric/{rev}")
def api_history_get(rev: int, s=Depends(require_admin)):
    try:
        state = store.revision(rev)
    except store.StoreError as e:
        _err(e, 404)
    audit(s["user"], "descărcare versiune", f"v{rev}", s["ip_now"])
    return Response(json.dumps({"rev": rev, "state": state}, ensure_ascii=False), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="dosare_v{rev}.json"'})


@app.post("/api/istoric/{rev}/restaurare")
async def api_history_restore(rev: int, request: Request, s=Depends(require_admin)):
    d = await _body(request)
    _need_code(s, d, "restaurare versiune")
    try:
        r = await run_in_threadpool(store.restore, rev, s["user"])
    except store.StoreError as e:
        _err(e)
    audit(s["user"], "restaurare versiune", f"v{rev} → v{r['rev']}: {r['schimbari']}", s["ip_now"])
    return {"ok": True, "rev": r["rev"]}


@app.get("/api/export")
def api_export(s=Depends(require_admin)):
    rev, state = store.current()
    audit(s["user"], "export date", f"v{rev}", s["ip_now"])
    return Response(json.dumps({"rev": rev, "state": state}, ensure_ascii=False), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="dosare_v{rev}.json"'})


@app.post("/api/import")
async def api_import(request: Request, s=Depends(require_admin)):
    """Datele din pagina veche „Dosare OCPI” (HTML salvat din Claude) sau dintr-un export JSON. Devin o versiune nouă;
    cea de dinainte rămâne în istoric."""
    raw = await request.body()
    if len(raw) > BODY_LIMIT:
        _err(ValueError("Fișierul e prea mare."), 413)
    code = request.headers.get("x-dosare-code", "")
    _need_code(s, {"code": code}, "import date")
    try:
        state = store.parse_import(raw)
        rev, _ = store.current()
        r = await run_in_threadpool(store.save, rev, state, s["user"], "import")
    except store.StoreError as e:
        _err(e)
    audit(s["user"], "import date", f"v{r['rev']}: {r['schimbari']}", s["ip_now"])
    return {"ok": True, "rev": r["rev"], "schimbari": r["schimbari"],
            "counts": {k: len(v) for k, v in state.items() if isinstance(v, list)}}


# ============================ ADMINISTRARE ============================
def _need_code(s: dict, d: dict, what: str):
    """Acțiunile importante cer codul 2FA al administratorului; cu 2FA oprit în birou ajunge confirmarea."""
    if not auth.verify_code(s["user"], str(d.get("code", "")), force=s["external"]):
        audit(s["user"], what, "cod 2FA greșit", s["ip_now"], ok=False)
        _err(ValueError("Cod 2FA greșit."), 403)


@app.get("/api/admin/users")
def api_users(s=Depends(require_admin)):
    last = auth.read_json(auth.LAST_LOGIN_FILE, {})
    return [{"user": u, "name": v.get("name", ""), "role": v.get("role", "utilizator"), "created": v.get("created", ""),
             "totp": bool(v.get("totp")),
             "last_login": (last.get(u) or {}).get("time", "")} for u, v in sorted(auth.get_users().items())]


@app.post("/api/admin/users")
async def api_users_action(request: Request, s=Depends(require_admin)):
    d = await _body(request)
    action = d.get("action")
    try:
        username = auth.check_username(str(d.get("user", "")))
    except ValueError as e:
        _err(e)
    users = auth.get_users()
    if action == "create":
        if any(u.lower() == username.lower() for u in users):
            _err(ValueError("Există deja un cont cu acest nume."))
        role = d.get("role", "utilizator")
        if role not in auth.ROLES:
            _err(ValueError("Rol invalid."))
        try:
            auth.check_new_password(str(d.get("password", "")))
        except ValueError as e:
            _err(e)
        _need_code(s, d, "cont nou")
        # cu 2FA pornit, administratorii îl primesc de la început; ceilalți și-l activează singuri din „Cont”
        secret, uri = auth.new_totp(username) if role == "admin" and auth.twofa_on() else ("", "")
        await run_in_threadpool(auth.set_user, username, str(d["password"]), secret, role, str(d.get("name", "")))
        audit(s["user"], "cont nou", f"{username} ({role})", s["ip_now"])
        return {"ok": True, **({"secret": secret, "qr": auth.qr_svg(uri)} if secret else {})}
    if username not in users:
        _err(ValueError("Contul nu există."), 404)
    if action == "delete":
        if username == s["user"]:
            _err(ValueError("Nu îți poți șterge propriul cont."))
        _need_code(s, d, "ștergere cont")
        auth.delete_user(username)
        audit(s["user"], "ștergere cont", username, s["ip_now"])
        return {"ok": True}
    if action == "reset2fa":
        _need_code(s, d, "2FA resetat")
        auth.revoke_sessions(username)
        auth.set_totp(username, None)          # și-l activează din nou din „Cont”, din birou
        audit(s["user"], "2FA resetat", username, s["ip_now"])
        return {"ok": True}
    if action == "role":
        role = d.get("role")
        if role not in auth.ROLES:
            _err(ValueError("Rol invalid."))
        if username == s["user"] and role != "admin":
            _err(ValueError("Nu îți poți lua singur rolul de administrator."))
        _need_code(s, d, "schimbare rol")
        users[username]["role"] = role
        auth._save_users(users)
        audit(s["user"], "schimbare rol", f"{username} → {role}", s["ip_now"])
        auth.revoke_sessions(username)
        return {"ok": True}
    _err(ValueError("Acțiune necunoscută."))


@app.get("/api/admin/backup")
def api_backup(s=Depends(require_admin)):
    return copii.overview()


@app.post("/api/admin/backup")
async def api_backup_set(request: Request, s=Depends(require_admin)):
    d = await _body(request)
    _need_code(s, d, "copii de siguranță")
    try:
        c = await run_in_threadpool(copii.configure, d)
    except copii.BackupError as e:
        _err(e)
    audit(s["user"], "copii de siguranță", f"{'pornite' if c['enabled'] else 'oprite'}: {c['dest']} la {', '.join(c['times'])}, "
                                           f"{len(c['days'])} zile/săptămână, păstrez {c['keep']}", s["ip_now"])
    return {"ok": True}


@app.post("/api/admin/backup/foldere")
async def api_backup_browse(request: Request, s=Depends(require_admin)):
    d = await _body(request)
    try:
        return await run_in_threadpool(copii.browse, str(d.get("path", "")))
    except copii.BackupError as e:
        _err(e)


@app.post("/api/admin/backup/sterge-vechi")
async def api_backup_delete_old(request: Request, s=Depends(require_admin)):
    d = await _body(request)
    _need_code(s, d, "ștergere copii necriptate")
    try:
        n = await run_in_threadpool(copii.delete_old)
    except (copii.BackupError, OSError) as e:
        _err(e)
    audit(s["user"], "ștergere copii necriptate", f"{n} fișiere", s["ip_now"])
    return {"ok": True, "n": n}


@app.post("/api/admin/backup/verifica")
async def api_backup_inspect(request: Request, s=Depends(require_admin)):
    d = await _body(request)
    try:
        return await run_in_threadpool(copii.inspect, str(d.get("dir", "")), str(d.get("name", "")), str(d.get("passphrase", "")))
    except copii.BackupError as e:
        _err(e)


@app.post("/api/admin/backup/restaurare")
async def api_backup_restore(request: Request, s=Depends(require_admin)):
    """Înlocuiește tot (date, istoric, conturi, setări) cu ce e în copie. Toți se autentifică din nou."""
    d = await _body(request)
    _need_code(s, d, "restaurare copie")
    name = str(d.get("name", ""))
    try:
        r = await run_in_threadpool(copii.restore, str(d.get("dir", "")), name, str(d.get("passphrase", "")), s["user"])
    except copii.BackupError as e:
        audit(s["user"], "restaurare copie", f"{name[:80]}: {e}", s["ip_now"], ok=False)
        _err(e)
    audit(s["user"], "restaurare copie", f"{name}: v{r['rev']}; datele de dinainte: {r['aside']}", s["ip_now"])
    restart_web()
    return {"ok": True, **r}


@app.post("/api/admin/backup/run")
async def api_backup_run(s=Depends(require_admin)):
    try:
        st = await run_in_threadpool(copii.run)
    except copii.BackupError as e:
        audit(s["user"], "copie de siguranță", str(e), s["ip_now"], ok=False)
        _err(e)
    audit(s["user"], "copie de siguranță", st["file"], s["ip_now"])
    return {"ok": True, "file": st["file"], "encrypted": st["encrypted"]}


@app.get("/api/admin/audit")
def api_audit(s=Depends(require_admin)):
    return auth.read_audit(500)


# ============================ PORNIRE ============================
class _Tee:
    """Scrie în fișier și, dacă există, și în consola originală."""
    def __init__(self, f, orig):
        self.f, self.orig = f, orig

    def write(self, s):
        try:
            self.f.write(s)
        except Exception:  # noqa: BLE001
            pass
        if self.orig is not None:
            try:
                self.orig.write(s)
            except Exception:  # noqa: BLE001
                pass
        return len(s)

    def flush(self):
        for x in (self.f, self.orig):
            try:
                x and x.flush()
            except Exception:  # noqa: BLE001
                pass

    def isatty(self):
        return False


def _log_to_file():
    """Tot ce scrie aplicația (inclusiv erorile de la pornire) merge și în data\\dosare.log. Pornită ca sarcină
    programată, aplicația are o consolă ascunsă, deci nu ne bazăm pe ea."""
    import sys
    p = resolve_path("data/dosare.log")
    try:
        if p.exists() and p.stat().st_size > 5 * 1024 * 1024:
            p.replace(p.with_suffix(".log.1"))
    except OSError:
        pass
    f = open(p, "a", encoding="utf-8", buffering=1)   # noqa: SIM115 — rămâne deschis cât rulează
    sys.stdout = _Tee(f, sys.stdout)
    sys.stderr = _Tee(f, sys.stderr)
    return f


_server = None
_again = False


def restart_web():
    """După restaurare: serverul web se oprește și pornește din nou în același proces, ca să folosească certificatul readus."""
    global _again
    if _server is None:
        return
    _again = True

    def stop():
        time.sleep(1.5)                  # răspunsul la cerere pleacă întâi
        _server.should_exit = True
    threading.Thread(target=stop, daemon=True).start()


def run():
    global _again
    import faulthandler
    import sys
    import traceback

    _log_to_file()
    print(time.strftime("%Y-%m-%d %H:%M:%S"), f"eSurvey Dosare {VERSION} pornește")
    _fh = open(resolve_path("data/crash.log"), "a", encoding="utf-8")   # noqa: SIM115 — rămâne deschis cât rulează
    faulthandler.enable(file=_fh, all_threads=True)
    # la pornirea serverului rețeaua sau discurile pot să nu fie gata: reîncercăm înainte să renunțăm
    for i in range(20):
        try:
            _serve()
            while _again:
                _again = False
                print(time.strftime("%Y-%m-%d %H:%M:%S"), "date restaurate; serverul web pornește din nou")
                _serve()
            return
        except SystemExit as e:
            print(time.strftime("%Y-%m-%d %H:%M:%S"), f"serverul web s-a oprit (cod {e.code}); reîncerc în 15 s ({i + 1}/20)")
        except Exception:  # noqa: BLE001
            print(time.strftime("%Y-%m-%d %H:%M:%S"), "eroare la pornire; reîncerc în 15 s")
            traceback.print_exc()
        time.sleep(15)
    sys.exit(1)


def _serve():
    global _server
    import uvicorn
    from . import secretbox
    try:
        secretbox.migrate()
    except Exception as e:  # noqa: BLE001
        print("Criptarea secretelor a eșuat:", e)
    store.current()                      # baza se deschide (și se creează) înainte de prima cerere
    store.start()
    copii.start()
    kwargs = {"host": CONFIG["host"], "port": CONFIG["port"], "log_level": "warning", "proxy_headers": False,
              "timeout_graceful_shutdown": 3}
    if CONFIG["tls"]:
        from . import tlscert
        cert, key = tlscert.ensure()     # CA-ul firmei + certificatul serverului (reînnoit singur)
        kwargs.update(ssl_certfile=str(cert), ssl_keyfile=str(key))
    print(f"eSurvey Dosare {VERSION} pornit pe {'https' if CONFIG['tls'] else 'http'}://{CONFIG['host']}:{CONFIG['port']}")
    _server = uvicorn.Server(uvicorn.Config(app, **kwargs))
    try:
        _server.run()
        if not _server.started:
            raise SystemExit(3)
    finally:
        _server = None


if __name__ == "__main__":
    run()
