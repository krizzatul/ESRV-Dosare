"""Accesul din internet: prin Caddy (127.0.0.1 + X-Forwarded-For), cu 2FA obligatoriu. În birou rămâne doar parola."""
import json

import pyotp
import pytest
from fastapi.testclient import TestClient

from app import auth, main
from app.config import CONFIG

from .conftest import PASSWORD, USER_SECRET

HOST = "ocpi.esurvey.ro"


def _pub(domain=HOST, port=8443):
    auth.PUBLIC_FILE.write_text(json.dumps({"domain": domain, "port": port}))
    auth._public["mtime"] = None


@pytest.fixture
def net(users):
    CONFIG["twofa"] = False                       # starea de acum: 2FA oprit în birou
    _pub()
    yield
    auth.PUBLIC_FILE.unlink(missing_ok=True)


def out(ip="86.1.2.3", host=HOST + ":8443", **h):
    """Un browser de afară, așa cum îl trimite Caddy."""
    return TestClient(main.app, base_url="https://" + host, client=("127.0.0.1", 50000), raise_server_exceptions=False,
                      headers={"X-Forwarded-For": ip, "X-Dosare-Request": "1", **h})


def office(ip="192.168.50.20", **h):
    return TestClient(main.app, base_url="https://192.168.50.101:8700", client=(ip, 50000), raise_server_exceptions=False, headers={"X-Dosare-Request": "1", **h})


def login(c, code="", user="ana", pw=PASSWORD):
    return c.post("/api/login", json={"username": user, "password": pw, "code": code})


def now():
    return pyotp.TOTP(USER_SECRET).now()


def test_oprit_implicit(users):
    CONFIG["twofa"] = False
    assert out().get("/login").status_code == 403 and login(out(), now()).status_code == 403
    assert office().get("/login").status_code == 200


def test_din_internet_parola_si_cod(net):
    c = out()
    r = login(c)
    assert r.status_code == 401 and "need_code" not in r.text                  # nu aflăm că parola e bună
    assert r.json() == login(out("86.1.2.4"), "000000").json() == login(out("86.1.2.5"), now(), pw="gresita-gresita").json()
    assert login(c, now()).status_code == 200
    me = c.get("/api/me").json()
    assert me["external"] and me["twofa"] and me["publicUrl"] == "https://ocpi.esurvey.ro:8443"


def test_adresa_fara_port_la_443(net):
    """De la Server Manager 1.55.0 aplicația e publicată pe portul obișnuit, iar adresa se arată fără port."""
    _pub(port=443)
    c = out(host=HOST)
    assert login(c, now()).status_code == 200
    me = c.get("/api/me").json()
    assert me["external"] and me["publicUrl"] == "https://ocpi.esurvey.ro"
    _pub("", 443)
    assert auth.public_url() == ""


def _jurnal():
    return auth.AUDIT_FILE.read_text(encoding="utf-8").splitlines()[-1]


def test_in_birou_cu_2fa_raspunsul_nu_spune_ce_e_gresit(users):
    CONFIG["twofa"] = True
    page = office().get("/login").text
    assert 'maxlength="7">' in page and 'maxlength="7" hidden' not in page     # câmpul se vede, dar nu e obligatoriu
    auth.set_user("dan", PASSWORD, "")
    assert login(office(), "", "dan").status_code == 200                       # cont fără 2FA: codul rămâne gol
    fara_cod = login(office())
    assert "după o parolă corectă" in _jurnal()
    parola = login(office(), now(), pw="gresita-gresita")
    assert "date greșite" in _jurnal()
    assert fara_cod.status_code == parola.status_code == 401 and fara_cod.json() == parola.json()
    assert parola.json() == login(office(), "", "nimeni").json()
    assert login(office(), now()).status_code == 200


def test_mesajul_in_birou_fara_2fa(users):
    CONFIG["twofa"] = False
    assert login(office(), pw="gresita-gresita").json()["detail"] == "Utilizator sau parolă greșită."


def test_jurnalul_din_internet_arata_parola_corecta(net):
    login(out(), "000000")
    assert "după o parolă corectă (din internet)" in _jurnal()


def test_cont_fara_2fa_nu_intra(net):
    auth.set_user("dan", PASSWORD, "")
    assert login(out(), "", "dan").status_code == 401 and login(out(), "123456", "dan").status_code == 401
    assert login(office(), "", "dan").status_code == 200


def test_sesiunea_din_birou_nu_merge_afara(net):
    a = office()
    assert login(a).json()["ok"] is True
    tok = a.cookies[auth.SESSION_COOKIE]
    c = out()
    assert c.get("/api/me", headers={"Cookie": f"{auth.SESSION_COOKIE}={tok}"}).status_code == 401
    assert a.get("/api/me").status_code == 200 and a.get("/api/me").json()["external"] is False


def test_antete_false_din_birou(net):
    """Un calculator din rețea care se dă drept proxy nu schimbă nimic: antetele se cred doar de la 127.0.0.1."""
    c = office(**{"X-Forwarded-For": "127.0.0.1"})
    login(c)
    assert c.get("/api/me").json()["external"] is False
    assert "192.168.50.20" in auth.AUDIT_FILE.read_text(encoding="utf-8").splitlines()[-1]
    direct = TestClient(main.app, base_url="https://" + HOST, client=("86.1.2.3", 5), headers={"X-Forwarded-For": "192.168.50.2"})
    assert direct.get("/login").status_code == 403


@pytest.mark.parametrize("h", ["X-Forwarded-Host", "X-Forwarded-Proto", "Forwarded", "X-Real-IP"])
def test_proxy_fara_adresa_e_refuzat(net, h):
    c = TestClient(main.app, base_url="https://" + HOST, client=("127.0.0.1", 5), headers={h: "x"})
    assert c.get("/login").status_code == 403


def test_alt_nume_si_rute_interne(net):
    assert out(host="dosare.esurvey.ro:8443").get("/login").status_code == 403
    assert out().get("/ca.crt").status_code == 404 and out().get("/api/health").status_code == 404
    page = out().get("/login").text
    assert 'maxlength="7" required' in page and "ca.crt" not in page
    assert 'maxlength="7" hidden' in office().get("/login").text and "ca.crt" not in office().get("/login").text
    assert office().get("/ca.crt").status_code != 403                          # în birou, linkul e la Cont


def test_blocare_dupa_adresa_reala_si_separat_de_birou(net):
    for _ in range(5):
        assert login(out("5.5.5.5"), "000000").status_code == 401
    assert login(out("5.5.5.5"), now()).status_code == 429
    auth._code_fails.clear()
    for i in range(10):
        login(out(f"6.6.6.{i}"), pw="gresita-gresita")
    assert login(out("7.7.7.7"), now()).status_code == 429                     # contul, din internet
    assert login(office()).status_code == 200                                  # în birou intră în continuare
    # vizitatorul nu își poate inventa altă adresă: contează ultima, pusă de Caddy
    assert auth.client_ip(type("R", (), {"client": type("C", (), {"host": "127.0.0.1"}), "headers": {"x-forwarded-for": "1.1.1.1, 5.5.5.5"}})) == "5.5.5.5"


def test_schimbari_de_cont_din_internet_cer_codul(net):
    c = out()
    login(c, now())
    auth._used_codes.clear()
    assert c.post("/api/me/2fa/begin", json={"password": PASSWORD}).status_code == 403
    assert c.post("/api/me/password", json={"current": PASSWORD, "new": "Alta-Parola-12345"}).status_code == 400
    assert c.post("/api/me/password", json={"current": PASSWORD, "new": "Alta-Parola-12345", "code": now()}).status_code == 200


def test_activare_2fa_din_birou_cere_parola(net):
    auth.set_user("dan", PASSWORD, "")
    c = office()
    login(c, "", "dan")
    assert c.post("/api/me/2fa/begin", json={}).status_code == 403
    sec = c.post("/api/me/2fa/begin", json={"password": PASSWORD}).json()["secret"]
    assert c.post("/api/me/2fa/confirm", json={"code": pyotp.TOTP(sec).now()}).status_code == 200
    assert login(out(), pyotp.TOTP(sec).now(), "dan").status_code == 200


def test_oprirea_inchide_imediat(net):
    c = out()
    login(c, now())
    _pub("")
    assert c.get("/api/me").status_code == 403
