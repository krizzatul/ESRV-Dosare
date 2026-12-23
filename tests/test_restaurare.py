"""Restaurarea completă, cu date inventate: pe o instalare nouă, pe alt Windows, revenirea la eroare, drepturile."""
import base64
import json
import sqlite3
import threading

import pytest

from app import arhiva, auth, copii, secretbox, store
from app.config import AUDIT_FILE, CONFIG, CONFIG_FILE, DATA_DIR, DB_FILE, USERS_FILE

from .conftest import ADMIN_SECRET, PASSWORD, _client

PW = "parola copiilor 1"


def doc(n):
    return {"dosare": [{"id": f"d{i}", "client": f"Popescu {i}"} for i in range(n)], "programari": [{"id": "p1"}],
            "cp": [{"id": "c1", "cp": 7}], "registru": [{"id": "r1"}]}


def windows(monkeypatch, name):
    """Un Windows anume: ce criptează el nu poate citi altul (ca DPAPI)."""
    def call(protect, data):
        if protect:
            return name.encode() + b"|" + data[::-1]
        if not data.startswith(name.encode() + b"|"):
            raise OSError("altă mașină")
        return data[len(name) + 1:][::-1]
    monkeypatch.setattr(secretbox, "available", lambda: True)
    monkeypatch.setattr(secretbox, "_call", call)


def wipe():
    """Instalare nouă: niciun fișier din data."""
    import shutil
    auth._sessions.clear()
    for p in DATA_DIR.iterdir():
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    store._cache.update(rev=None, state=None)


@pytest.fixture
def app_(users, fresh_db, tmp_path, monkeypatch):
    u = auth.get_users()                     # citite înainte: pe Windows sunt criptate cu DPAPI-ul adevărat
    windows(monkeypatch, "VECHI")
    auth._save_users(u)
    for n in ("ca.crt", "ca.key", "cert.pem", "key.pem"):
        (DATA_DIR / n).write_text("vechi " + n)
    store.save(0, doc(1), "ana")
    store.save(1, doc(2), "ana")
    store.save(2, doc(3), "sef")
    auth.audit("ana", "salvare", "de pe serverul vechi")
    CONFIG["name"] = "dosare.test"
    dest = tmp_path / "Copii Ștefan"
    copii.configure({"enabled": True, "dest": str(dest), "times": ["20:00"], "days": [0, 1, 2, 3, 4, 5, 6], "keep": 5, "passphrase": PW})
    yield dest
    wipe()
    copii.STATUS_FILE.unlink(missing_ok=True)


def test_secretele_pe_disc(app_):
    raw = CONFIG_FILE.read_text(encoding="utf-8")
    assert PW not in raw and raw.isascii()                      # PowerShell 5.1 din instalare.ps1 nu strică diacriticele
    assert "Ștefan" in json.loads(raw)["backup"]["dest"]
    assert ADMIN_SECRET not in USERS_FILE.read_text(encoding="utf-8")


def test_windows_nou(app_, monkeypatch):
    r = copii.run()
    assert not r["warnings"]
    wipe()
    windows(monkeypatch, "NOU")
    CONFIG.clear(); CONFIG.update({**arhiva.CONFIG, "port": 8700, "host": "0.0.0.0", "tls": True, "name": "altul", "backup": {}})
    auth.set_user("temporar", PASSWORD, "", "admin", "")
    auth.audit("temporar", "login", "pe serverul nou")
    (DATA_DIR / "ca.crt").write_text("nou")
    (DATA_DIR / "public.json").write_text('{"domain": "x"}')

    info = copii.inspect(str(app_), r["file"], PW)
    assert info["revizii"] == 3 and info["counts"]["dosare"] == 3 and info["accounts"] == ["ana", "sef"]
    out = copii.restore(str(app_), r["file"], PW, "temporar")

    assert store.current()[1] == doc(3) and out["rev"] == 4
    assert [len(store.revision(i)["dosare"]) for i in (1, 2, 3)] == [1, 2, 3]            # tot istoricul
    u = auth.get_users()
    assert set(u) == {"ana", "sef"} and u["sef"]["totp"] == ADMIN_SECRET and auth.verify_password(PASSWORD, u["sef"]["password"])
    disk = json.loads(USERS_FILE.read_text(encoding="utf-8"))["sef"]["totp"]
    assert base64.b64decode(disk[len("dpapi:"):]).startswith(b"NOU|")                       # criptat pentru Windows-ul nou
    from app.config import load_config
    c = load_config()
    assert c["name"] == "dosare.test" and c["backup"]["passphrase"] == PW and c["backup"]["dest"] == str(app_)
    assert (DATA_DIR / "ca.crt").read_text() == "vechi ca.crt" and (DATA_DIR / "public.json").read_text() == '{"domain": "x"}'
    j = AUDIT_FILE.read_text(encoding="utf-8")
    assert "serverul vechi" in j and "serverul nou" in j
    assert (arhiva.ASIDE / out["aside"].replace("\\", "/").rsplit("/", 1)[1] / "users.json").exists()
    assert copii.run()["ok"]                                                              # copiile merg mai departe


def test_datele_de_dinainte_se_pastreaza(app_):
    r = copii.run()
    store.save(3, doc(9), "ana")
    out = copii.restore(str(app_), r["file"], PW, "sef")
    assert len(store.current()[1]["dosare"]) == 3 and out["rev"] == 5
    c = sqlite3.connect(out["aside"] + "/dosare.db")
    data = c.execute("SELECT data FROM revizii ORDER BY id DESC LIMIT 1").fetchone()[0]
    c.close()
    assert len(store._unpack(data)["dosare"]) == 9
    with pytest.raises(store.Conflict):                      # o pagină rămasă deschisă de dinainte nu amestecă datele
        store.save(4, doc(9), "ana")


def test_eroare_pe_parcurs_revine(app_, monkeypatch):
    r = copii.run()
    store.save(3, doc(9), "ana")
    auth.set_user("dan", PASSWORD, "", "utilizator", "Dan")
    before = dict(CONFIG)
    real = arhiva.save_config
    monkeypatch.setattr(arhiva, "save_config", lambda c: (_ for _ in ()).throw(OSError("disc plin")))
    with pytest.raises(copii.BackupError, match="am revenit"):
        copii.restore(str(app_), r["file"], PW, "sef")
    monkeypatch.setattr(arhiva, "save_config", real)
    assert len(store.current()[1]["dosare"]) == 9 and "dan" in auth.get_users() and dict(CONFIG) == before


def test_copie_nepotrivita_nu_atinge_nimic(app_, monkeypatch):
    r = copii.run()
    raw = (app_ / r["file"]).read_bytes()
    man, items = arhiva.open_archive(raw, PW)
    rev = store.current()[0]
    with pytest.raises(copii.BackupError, match="Parola"):
        copii.restore(str(app_), r["file"], "alta parola 123", "sef")
    auth.set_user("sef", PASSWORD, "", "utilizator", "")        # o copie fără administrator
    r2 = arhiva.build(PW)[0]
    with pytest.raises(arhiva.ArchiveError, match="administrator"):
        arhiva.restore(r2, PW, "x", "y")
    for bad in ("../x", "a:b", "copii/x", "/x", "x\\y"):
        assert not arhiva._safe(bad)
    assert store.current()[0] == rev and not arhiva.ASIDE.exists()


def test_secret_necitit_apare_ca_avertisment(app_, monkeypatch):
    windows(monkeypatch, "ALTUL")
    assert "ana" in copii.run()["warnings"][0] and "2FA" in copii.alert()


def test_copie_cat_se_salveaza(app_):
    """Copiile făcute în timp ce se salvează sunt mereu întregi."""
    stop, errs = threading.Event(), []

    def w():
        i = 10
        while not stop.is_set():
            i += 1
            try:
                store.save(store.current()[0], doc(i % 40 + 1), "ana")
            except Exception as e:  # noqa: BLE001
                errs.append(e)
    t = threading.Thread(target=w)
    t.start()
    try:
        for _ in range(5):
            blob, man = arhiva.build(PW)
            assert arhiva.open_archive(blob, PW)[0]["rev"] == man["rev"]
    finally:
        stop.set()
        t.join()
    assert not errs


def test_rute(app_, admin, user):
    auth._save_users({**auth.get_users()})
    r = copii.run()
    body = {"dir": str(app_), "name": r["file"], "passphrase": PW}
    for path in ("verifica", "restaurare", "sterge-vechi"):
        assert user.post(f"/api/admin/backup/{path}", json=body).status_code == 403
    d = admin.get("/api/admin/backup")
    assert PW not in d.text and d.json()["has_passphrase"] and "backup_error" in admin.get("/api/state/rev").json()
    assert "backup_error" not in user.get("/api/state/rev").json()
    assert {"name": r["file"], "size": r["size"]} in admin.post("/api/admin/backup/foldere", json={"path": str(app_)}).json()["files"]
    assert admin.post("/api/admin/backup/verifica", json=body).json()["counts"]["dosare"] == 3
    assert admin.post("/api/admin/backup/verifica", json={**body, "name": "../users.json"}).status_code == 400
    assert admin.post("/api/admin/backup/restaurare", json=body).status_code == 403          # fără cod 2FA
    x = admin.post("/api/admin/backup/restaurare", json={**body, "code": admin.code()})
    assert x.status_code == 200, x.text
    assert admin.get("/api/state").status_code == 401                                      # toți intră din nou
    assert DB_FILE.exists() and _client("sef", ADMIN_SECRET).get("/api/state").json()["rev"] == x.json()["rev"]
