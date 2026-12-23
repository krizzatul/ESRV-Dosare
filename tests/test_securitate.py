import pyotp

from app import auth, main
from app.config import CONFIG

from .conftest import ADMIN_SECRET, PASSWORD


def test_toate_rutele_cer_autentificare():
    assert main.route_audit()["unprotected"] == []


def test_fara_sesiune(anon):
    assert anon.get("/api/me").status_code == 401
    assert anon.get("/api/state").status_code == 401
    assert anon.put("/api/state", json={}).status_code == 401
    r = anon.get("/", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/login"


def test_health_nu_da_detalii(anon):
    assert set(anon.get("/api/health").json()) == {"app", "version"}


def test_login_complet(anon, users):
    r = anon.post("/api/login", json={"username": "sef", "password": PASSWORD, "code": pyotp.TOTP(ADMIN_SECRET).now()})
    assert r.status_code == 200
    ck = r.headers["set-cookie"].lower()
    assert "httponly" in ck and "secure" in ck and "samesite=strict" in ck
    assert anon.get("/api/me", headers={"X-Dosare-Request": "1"}).json()["role"] == "admin"


def test_login_cod_refolosit_refuzat(anon, users):
    code = pyotp.TOTP(ADMIN_SECRET).now()
    assert anon.post("/api/login", json={"username": "sef", "password": PASSWORD, "code": code}).status_code == 200
    assert anon.post("/api/login", json={"username": "sef", "password": PASSWORD, "code": code}).status_code == 401


def test_login_gresit_si_blocare_ip(anon, users):
    for _ in range(CONFIG["max_login_failures"]):
        assert anon.post("/api/login", json={"username": "sef", "password": "gresit", "code": "000000"}).status_code == 401
    r = anon.post("/api/login", json={"username": "sef", "password": PASSWORD, "code": pyotp.TOTP(ADMIN_SECRET).now()})
    assert r.status_code == 429


def test_csrf(user):
    r = user.put("/api/state", json={"base": 0, "state": {"dosare": []}}, headers={"X-Dosare-Request": ""})
    assert r.status_code == 403


def test_utilizatorul_nu_vede_administrarea(user):
    assert user.get("/api/admin/users").status_code == 403
    assert user.post("/api/admin/users", json={"action": "delete", "user": "sef", "code": user.code()}).status_code == 403
    assert user.get("/api/admin/audit").status_code == 403
    assert user.post("/api/import", content=b"{}").status_code == 403
    assert user.post("/api/istoric/1/restaurare", json={}).status_code == 403
    assert user.get("/api/istoric/1").status_code == 403
    assert user.get("/api/istoric").status_code == 403
    assert user.get("/api/export").status_code == 403


def test_antete_de_securitate(anon):
    h = anon.get("/login").headers
    assert h["x-frame-options"] == "DENY"
    assert "script-src 'self'" in h["content-security-policy"]


def test_cont_sters_pierde_sesiunea(user, users):
    assert user.get("/api/me").status_code == 200
    auth.delete_user("ana")
    assert user.get("/api/me").status_code == 401


def test_login_fara_diferenta_litere_mari(anon, users):
    r = anon.post("/api/login", json={"username": "SEF", "password": PASSWORD, "code": pyotp.TOTP(ADMIN_SECRET).now()})
    assert r.status_code == 200
    assert anon.get("/api/me", headers={"X-Dosare-Request": "1"}).json()["user"] == "sef"


def test_2fa_oprit_doar_parola(anon, users):
    CONFIG["twofa"] = False
    r = anon.post("/api/login", json={"username": "sef", "password": PASSWORD})
    assert r.status_code == 200
    me = anon.get("/api/me", headers={"X-Dosare-Request": "1"}).json()
    assert me["twofa"] is False and me["needs_2fa_setup"] is False
    assert anon.post("/api/login", json={"username": "sef", "password": "gresita-1234567"}).status_code == 401


def test_2fa_oprit_admin_nou_fara_setup(anon, users):
    CONFIG["twofa"] = False
    auth.set_user("nou", PASSWORD, "", "admin")
    assert anon.post("/api/login", json={"username": "nou", "password": PASSWORD}).status_code == 200
    assert anon.get("/api/state/rev", headers={"X-Dosare-Request": "1"}).status_code == 200



def test_pictograme_si_manifest_fara_autentificare(anon):
    """Chrome ia numele și pictograma aplicației din manifest, înainte de autentificare."""
    page = anon.get("/login").text
    assert '<link rel="manifest" href="/static/manifest.json">' in page
    m = anon.get("/static/manifest.json").json()
    assert m["name"] == m["short_name"] == "eSurvey Dosare" and m["start_url"] == "/" and m["display"] == "standalone"
    assert {i["sizes"] for i in m["icons"]} == {"192x192", "512x512"}
    for src in [i["src"] for i in m["icons"]] + ["/static/icon-32.png", "/static/icon-64.png", "/static/apple-touch-icon.png"]:
        r = anon.get(src)
        assert r.status_code == 200 and r.content.startswith(b"\x89PNG"), src
    ico = anon.get("/favicon.ico")
    assert ico.status_code == 200 and ico.headers["content-type"] == "image/x-icon"
