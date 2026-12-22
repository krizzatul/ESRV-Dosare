"""Datele tracker-ului: salvare, combinarea salvărilor simultane, istoric, restaurare, import, copii zilnice."""
import gzip
import json
from datetime import date, datetime, timedelta

import pytest

from app import store
from app.config import COPII_DIR

D1 = {"id": "d1", "client": "Barzoi Catalin", "nr": "56612", "stare": "lucru"}
D2 = {"id": "d2", "client": "Draghici Lucian", "nr": "55135", "stare": "lucru"}


def doc(dosare=None, **extra):
    return {"dosare": dosare if dosare is not None else [dict(D1), dict(D2)], "programari": [], "cp": [], "registru": [], **extra}


@pytest.fixture
def db(fresh_db):
    return store


# ------------------------------------------------------------ store
def test_salvare_si_citire(db):
    assert db.current() == (0, {})
    r = db.save(0, doc(), "ana")
    assert r["rev"] == 1 and not r["merged"] and "dosare OCPI +2" in r["schimbari"]
    assert db.current()[1]["dosare"][0]["client"] == "Barzoi Catalin"
    assert db.save(1, doc(), "ana")["rev"] == 1          # nimic schimbat: nicio versiune nouă


def test_salvari_simultane_se_combina(db):
    base = db.save(0, doc(), "sef")["rev"]
    # Ana schimbă d1 și adaugă d3; între timp Șeful a schimbat d2 și a șters nimic
    a = doc()
    a["dosare"][0]["stare"] = "final"
    a["dosare"].append({"id": "d3", "client": "Popa Cosmin"})
    b = doc()
    b["dosare"][1]["nota"] = "referat"
    db.save(base, b, "sef")
    r = db.save(base, a, "ana")
    assert r["merged"]
    got = {x["id"]: x for x in db.current()[1]["dosare"]}
    assert got["d1"]["stare"] == "final" and got["d2"]["nota"] == "referat" and "d3" in got


def test_stergere_si_modificare_simultana_pastreaza_datele(db):
    base = db.save(0, doc(), "sef")["rev"]
    sters = doc([dict(D2)])                                  # Ana șterge d1
    modif = doc()
    modif["dosare"][0]["nota"] = "important"                  # Șeful îl modifică între timp
    db.save(base, modif, "sef")
    db.save(base, sters, "ana")
    ids = [x["id"] for x in db.current()[1]["dosare"]]
    assert ids == ["d1", "d2"]                               # modificarea nu se pierde

    base = db.current()[0]
    db.save(base, doc([dict(D2)]), "ana")                    # ștergere fără conflict
    assert [x["id"] for x in db.current()[1]["dosare"]] == ["d2"]


def test_aceeasi_inregistrare_castiga_ultima_salvare(db):
    base = db.save(0, doc(), "sef")["rev"]
    a, b = doc(), doc()
    a["dosare"][0]["nota"] = "Ana"
    b["dosare"][0]["nota"] = "Sef"
    db.save(base, a, "ana")
    db.save(base, b, "sef")
    assert db.current()[1]["dosare"][0]["nota"] == "Sef"


def test_campuri_simple(db):
    base = db.save(0, doc(actualizat="01.12.2026"), "sef")["rev"]
    db.save(base, doc(actualizat="02.12.2026"), "ana")
    db.save(base, doc(actualizat="01.12.2026"), "sef")       # neschimbat de el: rămâne valoarea Anei
    assert db.current()[1]["actualizat"] == "02.12.2026"


def test_validare(db):
    for bad in ([], {"dosare": [{"nr": 1}]}, {"dosare": [{"id": "a"}, {"id": "a"}]}, {"dosare": [], "x y": 1}):
        with pytest.raises(store.StoreError):
            db.save(0, bad, "ana")


def test_versiune_inexistenta(db):
    db.save(0, doc(), "ana")
    with pytest.raises(store.Conflict):
        db.save(99, doc([]), "ana")


def test_istoric_si_restaurare(db):
    db.save(0, doc(), "ana")
    db.save(1, doc([dict(D1)]), "ana")
    h = db.history()
    assert [v["rev"] for v in h] == [2, 1] and "−1" in h[0]["schimbari"]
    r = db.restore(1, "sef")
    assert r["rev"] == 3 and len(db.current()[1]["dosare"]) == 2
    assert db.history()[0]["nota"] == "restaurare la versiunea 1"


def test_rarire(db):
    db.save(0, doc(), "ana")
    with store._db() as c:
        old = (datetime.now() - timedelta(days=30)).isoformat(timespec="seconds")
        for i in range(3):
            c.execute("INSERT INTO revizii (ts, user, size, data) VALUES (?, 'x', 1, ?)", (old, store._pack(doc([]))))
        db._cache.update(rev=None)
    assert db.thin() == 2                                    # din aceeași zi veche rămâne una
    assert db.current()[0] == 4                              # cea mai nouă nu se atinge


def test_copie_zilnica(db, monkeypatch):
    db.save(0, doc(), "ana")
    zi = date(2026, 12, 22)
    assert db.daily_copy(zi) == "dosare_2026-12-22.json.gz"
    d = json.loads(gzip.decompress((COPII_DIR / "dosare_2026-12-22.json.gz").read_bytes()))
    assert d["rev"] == 1 and len(d["state"]["dosare"]) == 2
    monkeypatch.setitem(store.CONFIG, "copii_zile", 10)
    db.daily_copy(zi + timedelta(days=10))
    assert not (COPII_DIR / "dosare_2026-12-22.json.gz").exists()


def test_import_din_pagina_html(db):
    page = ('<!doctype html><html><body><div>x</div><script type="application/json" id="state">'
            + json.dumps(doc()).replace("<", "\\u003c") + '</script><script id="page-js">1</script></body></html>')
    assert len(store.parse_import(page.encode())["dosare"]) == 2
    assert len(store.parse_import(json.dumps({"rev": 3, "state": doc()}).encode())["dosare"]) == 2
    with pytest.raises(store.StoreError):
        store.parse_import(b"<html>nimic</html>")


# ------------------------------------------------------------ API
def test_api_salvare(user, fresh_db):
    assert user.get("/api/state").json() == {"rev": 0, "state": {}}
    r = user.put("/api/state", json={"base": 0, "state": doc()})
    assert r.status_code == 200 and r.json()["rev"] == 1 and "state" not in r.json()
    assert user.get("/api/state/rev").json()["user"] == "ana"
    assert user.put("/api/state", json={"state": doc()}).status_code == 400
    assert user.put("/api/state", json={"base": 1, "state": {"dosare": "x"}}).status_code == 400


def test_api_combinare_intoarce_datele(user, admin, fresh_db):
    user.put("/api/state", json={"base": 0, "state": doc()})
    admin.put("/api/state", json={"base": 1, "state": doc([dict(D1), dict(D2), {"id": "d9"}])})
    r = user.put("/api/state", json={"base": 1, "state": doc([dict(D1)])}).json()
    assert r["merged"] and [x["id"] for x in r["state"]["dosare"]] == ["d1", "d9"]


def test_api_import_si_restaurare(admin, fresh_db):
    page = '<script type="application/json" id="state">' + json.dumps(doc()) + "</script>"
    assert admin.post("/api/import", content=page.encode()).status_code == 403              # fără cod 2FA
    r = admin.post("/api/import", content=page.encode(), headers={"X-Dosare-Code": admin.code()})
    assert r.status_code == 200 and r.json()["counts"]["dosare"] == 2
    admin.put("/api/state", json={"base": 1, "state": doc([])})
    assert admin.get("/api/istoric").json()["versiuni"][0]["rev"] == 2
    assert admin.get("/api/istoric/1").json()["state"]["dosare"][0]["id"] == "d1"
    assert admin.post("/api/istoric/1/restaurare", json={"code": "000000"}).status_code == 403
    import app.auth as auth
    auth._used_codes.clear()
    assert admin.post("/api/istoric/1/restaurare", json={"code": admin.code()}).json()["rev"] == 3
    assert len(admin.get("/api/state").json()["state"]["dosare"]) == 2
    assert admin.get("/api/export").json()["rev"] == 3


def test_pagina_fara_scripturi_inline():
    """Politica de securitate (script-src 'self') blochează scripturile scrise în pagină."""
    from pathlib import Path
    import re
    for name in ("index.html", "login.html"):
        html = (Path(__file__).resolve().parents[1] / "static" / name).read_text(encoding="utf-8")
        assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), name
        assert not re.search(r"\son[a-z]+=", html), name
        assert "https://" not in html, name
