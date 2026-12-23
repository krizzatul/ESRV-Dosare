"""Copia de siguranță programată: setări, program, păstrare, erori și readucerea datelor."""
import json
from datetime import datetime

import pytest

from app import arhiva, copii, store
from app.config import CONFIG, DATA_DIR

DOC = {"dosare": [{"id": "d1", "client": "Popescu Ion"}], "programari": [], "cp": [], "registru": []}
PW = "parola copiilor 1"
OK = {"passphrase": PW, "enabled": True, "times": ["20:00", "13:00"], "days": [0, 1, 2, 3, 4], "keep": 2}


@pytest.fixture
def dest(fresh_db, tmp_path, monkeypatch):
    monkeypatch.setitem(CONFIG, "backup", {})
    monkeypatch.setattr(copii, "save_config", lambda c: None)
    monkeypatch.setattr(copii, "_retry_at", 0.0)
    copii.STATUS_FILE.unlink(missing_ok=True)
    copii.HISTORY_FILE.unlink(missing_ok=True)
    yield tmp_path / "Backup Dosare"
    copii.STATUS_FILE.unlink(missing_ok=True)
    copii.HISTORY_FILE.unlink(missing_ok=True)


def conf(dest, **kw):
    return copii.configure({**OK, "dest": str(dest), **kw})


def test_validare(dest):
    for bad in ({"times": []}, {"times": ["25:00"]}, {"days": []}, {"days": [7]}, {"keep": 0}, {"keep": "5"}, {"dest": ""}, {"dest": "Backup"},
                {"dest": "\\\\nas\\backup"}, {"dest": str(DATA_DIR / "x")}, {"passphrase": ""}, {"passphrase": "scurta"}):
        with pytest.raises(copii.BackupError):
            copii.configure({**OK, "dest": str(dest), **bad})
    assert not copii.settings()["enabled"]
    c = conf(dest)
    assert c["times"] == ["13:00", "20:00"] and dest.is_dir() and not list(dest.iterdir())


def test_copie_si_readucere(dest):
    store.save(0, DOC, "ana")
    conf(dest)
    r = copii.run()
    raw = (dest / r["file"]).read_bytes()
    assert r["file"].endswith(".esdos") and b"Popescu" not in raw
    man, items = arhiva.open_archive(raw, PW)
    assert man["counts"]["dosare"] == 1 and "dosare.db" in items
    for bad, pw in ((raw[:-20], PW), (raw, "alta parola 123"), (b"x" * 100, PW)):
        with pytest.raises(arhiva.ArchiveError):
            arhiva.open_archive(bad, pw)


def test_pastreaza_doar_cate_am_cerut(dest):
    store.save(0, DOC, "ana")
    conf(dest)
    for n in ("dosare_backup_2026-01-01_2000.esdos", "dosare_backup_2026-01-02_2000.esdos", "alt fisier.txt"):
        (dest / n).write_bytes(b"x")
    copii.run()
    names = sorted(p.name for p in dest.iterdir())
    assert len(names) == 3 and "alt fisier.txt" in names and "dosare_backup_2026-01-02_2000.esdos" in names


def test_program(dest):
    c = {**OK}
    vineri, sambata = datetime(2026, 12, 25, 14, 0), datetime(2026, 12, 26, 9, 0)
    assert copii.last_slot(vineri, c) == datetime(2026, 12, 25, 13, 0)
    assert copii.next_slot(vineri, c) == datetime(2026, 12, 25, 20, 0)
    assert copii.last_slot(sambata, c) == datetime(2026, 12, 25, 20, 0)
    assert copii.next_slot(sambata, c) == datetime(2026, 12, 28, 13, 0)


def test_o_singura_copie_pe_ora_si_recuperare(dest):
    store.save(0, DOC, "ana")
    conf(dest)
    copii._status(slot="2026-12-25T13:00:00")
    assert not copii.tick(datetime(2026, 12, 25, 19, 59))
    assert copii.tick(datetime(2026, 12, 26, 9, 0))            # serverul era oprit vineri la 20:00
    assert not copii.tick(datetime(2026, 12, 26, 9, 1))


def test_eroare_vizibila_si_reincercare(dest):
    store.save(0, DOC, "ana")
    conf(dest)
    copii._status(slot="2026-12-25T13:00:00")
    dest.rmdir()
    dest.write_text("x")                                     # dosarul nu mai poate fi folosit
    with pytest.raises(copii.BackupError):
        copii.tick(datetime(2026, 12, 25, 20, 1))
    assert copii.alert()
    assert not copii.tick(datetime(2026, 12, 25, 20, 2))       # așteaptă înainte să reîncerce
    dest.unlink()
    copii._retry_at = 0
    assert copii.tick(datetime(2026, 12, 25, 20, 20)) and not copii.alert()


def test_rute(user, admin, dest):
    store.save(0, DOC, "ana")
    assert user.get("/api/admin/backup").status_code == 403
    assert user.post("/api/admin/backup/run").status_code == 403
    assert admin.post("/api/admin/backup", json={**OK, "dest": str(dest)}).status_code == 403      # fără cod 2FA
    r = admin.post("/api/admin/backup", json={**OK, "dest": str(dest), "code": admin.code()})
    assert r.status_code == 200, r.text
    assert admin.post("/api/admin/backup/run").status_code == 200
    d = admin.get("/api/admin/backup").json()
    assert d["enabled"] and len(d["files"]) == 1 and d["next"] and json.dumps(d)
    assert "backup_error" in admin.get("/api/me").json()


def test_rasfoire(user, admin, dest):
    for n in ("B", "a", "$RECYCLE.BIN"):
        (dest / n).mkdir(parents=True)
    (dest / "client.txt").write_text("x")
    r = admin.post("/api/admin/backup/foldere", json={"path": str(dest)}).json()
    assert r["dirs"] == ["a", "B"] and r["parent"] == str(dest.parent)
    assert admin.post("/api/admin/backup/foldere", json={"path": ""}).json()["dirs"]
    for bad in ("\\\\nas\\x", "x", str(dest / "lipsa")):
        assert admin.post("/api/admin/backup/foldere", json={"path": bad}).status_code == 400
    assert user.post("/api/admin/backup/foldere", json={"path": str(dest)}).status_code == 403


def test_setarile_vechi_merg_pana_se_alege_parola(dest, monkeypatch):
    """După actualizarea de la 1.2: programul are dosar, dar nu parolă. Copiile continuă, cu avertisment."""
    store.save(0, DOC, "ana")
    dest.mkdir()
    monkeypatch.setitem(CONFIG, "backup", {"enabled": True, "dest": str(dest), "times": ["20:00"], "days": [0, 1, 2, 3, 4, 5, 6], "keep": 5})
    copii._status(slot="2999-01-01T00:00:00")
    r = copii.run()
    assert r["file"].endswith(".json.gz") and store.parse_import((dest / r["file"]).read_bytes()) == DOC
    assert "parolă" in copii.alert()
    with pytest.raises(copii.BackupError, match="criptată"):
        copii.delete_old()
    conf(dest)
    copii.run()
    (dest / "alt fisier.json.gz").write_bytes(b"x")
    assert copii.delete_old() == 1 and copii.alert() == ""
    assert sorted(p.suffix for p in dest.iterdir()) == [".esdos", ".gz"]


def test_copie_intarziata_si_oprita(dest, monkeypatch):
    assert "oprite" in copii.alert()
    conf(dest, times=["13:00"])
    copii._status(slot="2026-12-24T13:00:00")
    vineri = datetime(2026, 12, 25, 13, 10)
    monkeypatch.setattr(copii, "_started_at", 0)
    assert not copii.late(vineri)
    assert copii.late(vineri.replace(minute=45)) == "2026-12-25T13:00:00"
    monkeypatch.setattr(copii, "_started_at", copii.time.time())
    assert not copii.late(vineri.replace(minute=45))            # tocmai a pornit: întâi recuperează


def test_copie_blocata_nu_blocheaza_si_restul(dest, monkeypatch):
    store.save(0, DOC, "ana")
    conf(dest)
    monkeypatch.setattr(copii, "_lock", type("L", (), {"acquire": lambda self, timeout: False, "release": lambda self: None})())
    with pytest.raises(copii.BackupError, match="în curs"):
        copii.run()


def test_eroare_neasteptata_se_vede(dest, monkeypatch):
    store.save(0, DOC, "ana")
    conf(dest)
    monkeypatch.setattr(arhiva, "build", lambda pw: 1 / 0)
    with pytest.raises(copii.BackupError):
        copii.run()
    assert "nu a reușit" in copii.alert()
    assert not list(dest.iterdir())


FIELDS = {"id", "kind", "status", "time", "ts", "error", "file", "size", "trigger", "slot", "tries"}


def hist():
    return json.loads(copii.HISTORY_FILE.read_text(encoding="utf-8"))


def test_istoric_pentru_server_manager(dest, monkeypatch):
    store.save(0, DOC, "ana")
    conf(dest)
    copii.run()
    h = hist()
    assert set(h[0]) == FIELDS and h[0]["kind"] == "copie" and h[0]["status"] == "ok" and h[0]["trigger"] == "manual"
    assert h[0]["size"] == (dest / h[0]["file"]).stat().st_size and datetime.fromisoformat(h[0]["time"]).timestamp() == h[0]["ts"]
    # trei încercări eșuate la aceeași oră: o singură linie, apoi reușita
    copii._status(slot="2026-12-25T13:00:00")
    real = arhiva.build

    def build(pw):
        assert hist()[0]["status"] == "running"
        raise OSError(28, "Disc plin")
    monkeypatch.setattr(arhiva, "build", build)
    for _ in range(3):
        copii._retry_at = 0
        with pytest.raises(copii.BackupError):
            copii.tick(datetime(2026, 12, 25, 20, 1))
    h = hist()
    assert len(h) == 2 and h[0]["status"] == "error" and h[0]["tries"] == 3 and "Disc plin" in h[0]["error"]
    assert h[0]["slot"] == "2026-12-25T20:00:00" and h[0]["trigger"] == "program"
    monkeypatch.setattr(arhiva, "build", real)
    copii._retry_at = 0
    assert copii.tick(datetime(2026, 12, 25, 20, 20))
    assert [(x["status"], x["tries"]) for x in hist()] == [("ok", 4), ("ok", 1)]
    assert PW not in copii.HISTORY_FILE.read_text(encoding="utf-8")


def test_istoricul_nu_opreste_copia(dest, monkeypatch):
    store.save(0, DOC, "ana")
    conf(dest)
    monkeypatch.setattr(copii, "update_json", lambda *a: (_ for _ in ()).throw(PermissionError("citit de altcineva")))
    assert copii.run()["file"]


def test_pornire(dest, monkeypatch):
    c = conf(dest)
    assert c["time"] == "13:00" and c["changed"] > 0
    assert conf(dest, keep=9)["changed"] == c["changed"]                  # doar programul schimbat contează
    monkeypatch.setitem(CONFIG, "backup", {k: v for k, v in c.items() if k not in ("time", "changed")})      # din 1.3.0
    copii.write_json(copii.HISTORY_FILE, [{"id": "x", "kind": "copie", "status": "running"}])
    copii.prepare()
    assert CONFIG["backup"]["time"] == "13:00" and CONFIG["backup"]["changed"] > 0 and CONFIG["backup"]["dest"] == str(dest)
    assert hist()[0]["status"] == "error" and "Întreruptă" in hist()[0]["error"]
