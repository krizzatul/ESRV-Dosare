"""Copia de siguranță programată: administratorul alege dosarul, orele, zilele, parola și câte copii se păstrează.

Fiecare copie e un fișier dosare_backup_AAAA-LL-ZZ_OOMM.esdos: toată aplicația (datele cu istoricul lor, conturile,
setările), criptată cu parola aleasă (vezi arhiva.py). Se readuce din Administrare → Copii de siguranță → Restaurare.
Dacă serverul era oprit la ora aleasă, copia se face la pornire. Starea ultimei copii e în data\backup.json.

Copiile .json.gz sunt din versiunile 1.1–1.2: necriptate și doar cu datele curente. Se mai fac doar până se alege parola.
"""
import ctypes
import gzip
import json
import os
import re
import secrets
import shutil
import threading
import time
import zlib
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from . import arhiva, store
from .config import BASE_DIR, CONFIG, DATA_DIR, IS_WINDOWS, read_json, save_config, update_json, write_json

STATUS_FILE = DATA_DIR / "backup.json"
# Citit de Server Manager pentru alerte, ca la AI Hub (vezi README, „Pentru Server Manager”): nu schimba numele câmpurilor.
HISTORY_FILE = DATA_DIR / "backup_history.json"
HISTORY_MAX = 200
DEFAULTS = {"enabled": False, "dest": "", "times": ["20:00"], "days": list(range(7)), "keep": 60, "passphrase": "", "time": "20:00", "changed": 0}
NAME_RE = re.compile(r"dosare_backup_\d{4}-\d{2}-\d{2}_\d{4}\.esdos")
OLD_RE = re.compile(r"dosare_backup_\d{4}-\d{2}-\d{2}_\d{4}\.json\.gz")
RETRY = 900                    # după o eroare (disc scos, plin) se reîncearcă la 15 minute
LATE = 1800                    # după atâtea secunde de la ora programată, o copie nefăcută e „întârziată”
_lock = threading.Lock()
_retry_at = 0.0
_started_at = time.time()


class BackupError(Exception):
    pass


@contextmanager
def exclusive():
    """O singură copie sau restaurare odată; dacă una s-a blocat, cealaltă primește o eroare în loc să aștepte la nesfârșit."""
    if not _lock.acquire(timeout=10):
        raise BackupError("O altă copie sau restaurare e în curs și nu s-a terminat. Dacă ține de mult, repornește aplicația.")
    try:
        yield
    finally:
        _lock.release()


def settings() -> dict:
    return {**DEFAULTS, **(CONFIG.get("backup") or {})}


# ============================================================ validare
def _inside(p: Path, root: Path) -> bool:
    return p == root or root in p.parents


def check_dest(text: str) -> Path:
    s = (text or "").strip().strip('"')
    if s.startswith(("\\\\", "//")):
        raise BackupError("Dosarele din rețea (\\\\server\\...) nu merg de aici: aplicația rulează cu un cont Windows fără acces "
                          "la rețea. Alege un dosar de pe un disc al serverului.")
    if not s or (IS_WINDOWS and not re.match(r"[A-Za-z]:[\\/]", s)) or not Path(s).is_absolute():
        raise BackupError("Scrie calea completă a dosarului, de exemplu E:\\Backup Dosare.")
    p = Path(os.path.realpath(s))
    if _inside(p, Path(os.path.realpath(BASE_DIR))) or _inside(p, Path(os.path.realpath(DATA_DIR))):
        raise BackupError("Alege un dosar din afara aplicației, de preferat pe alt disc.")
    return p


def _test_write(p: Path):
    t = p / f".proba_{os.getpid()}"
    try:
        p.mkdir(parents=True, exist_ok=True)
        t.write_bytes(b"x")
        t.unlink()
    except PermissionError:
        raise BackupError(f"Aplicația nu are voie să scrie în {p}. Creează dosarul, apoi rulează pe server, în PowerShell ca "
                          f'Administrator: icacls "{p}" /grant "*S-1-5-19:(OI)(CI)M"') from None
    except OSError as e:
        raise BackupError(f"Nu pot folosi dosarul {p}: {e.strerror or e}") from None


def configure(d: dict) -> dict:
    enabled = d.get("enabled") is True
    times = d.get("times")
    if not isinstance(times, list) or not 1 <= len(times) <= 6 \
            or not all(isinstance(t, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) for t in times):
        raise BackupError("Alege între una și șase ore, în forma 20:00.")
    days = d.get("days")
    if not isinstance(days, list) or not days or not all(type(x) is int and 0 <= x <= 6 for x in days):
        raise BackupError("Alege cel puțin o zi.")
    keep = d.get("keep")
    if type(keep) is not int or not 1 <= keep <= 1000:
        raise BackupError("Numărul de copii păstrate trebuie să fie între 1 și 1000.")
    pw = str(d.get("passphrase") or "") or settings()["passphrase"]
    if d.get("passphrase") and (len(pw) < arhiva.MIN_PASS or pw != pw.strip()):
        raise BackupError(f"Parola copiilor trebuie să aibă minim {arhiva.MIN_PASS} caractere, fără spații la capete.")
    if enabled and not pw:
        raise BackupError("Alege o parolă pentru copii: arhiva se criptează cu ea.")
    dest = str(d.get("dest") or "").strip()
    if enabled or dest:
        p = check_dest(dest)
        _test_write(p)
        dest = str(p)
    old, times, days = settings(), sorted(set(times)), sorted(set(days))
    same = (old["enabled"], old["times"], old["days"]) == (enabled, times, days)
    CONFIG["backup"] = {"enabled": enabled, "dest": dest, "times": times, "days": days, "keep": keep, "passphrase": pw,
                        "time": times[0], "changed": old["changed"] if same and old["changed"] else int(time.time())}
    save_config(CONFIG)
    _status(slot=datetime.now().isoformat(timespec="seconds"), error="")     # programul începe de acum, nu recuperează trecutul
    return settings()


# ============================================================ copia
def _status(**kw) -> dict:
    st = {**read_json(STATUS_FILE, {}), **kw}
    write_json(STATUS_FILE, st)
    return st


def _hist(fn):
    """Istoricul e pentru afișare și alerte: dacă nu se poate scrie, copia merge mai departe."""
    try:
        update_json(HISTORY_FILE, [], lambda h: fn(h if isinstance(h, list) else [])[:HISTORY_MAX])
    except OSError as e:
        print(time.strftime("%Y-%m-%d %H:%M:%S"), "istoricul copiilor nu s-a putut scrie:", e)


@contextmanager
def _record(kind: str, slot: str = ""):
    """O linie în istoric: „running” la început, apoi „ok” sau „error”. Încercările reluate pentru aceeași oră programată
    țin o singură linie (cu numărul lor în tries), ca un disc scos o zi să nu umple istoricul."""
    now = time.time()
    e = {"id": secrets.token_hex(6), "kind": kind, "status": "running", "time": datetime.fromtimestamp(now).isoformat(timespec="seconds"),
         "ts": int(now), "error": "", "file": "", "size": 0, "trigger": "program" if slot else "manual", "slot": slot, "tries": 1}
    _hist(lambda h: [e] + h)
    try:
        yield e
        e["status"] = "ok"
    except BaseException as x:
        e.update(status="error", error=_message(x))
        raise
    finally:
        def close(h):
            rest = [x for x in h if x.get("id") != e["id"]]
            if slot:
                before = [x for x in rest if x.get("slot") == slot and x.get("status") == "error"]
                e["tries"] = 1 + sum(int(x.get("tries") or 1) for x in before)
                rest = [x for x in rest if x not in before]
            return [e] + rest
        _hist(close)


def _message(e: BaseException) -> str:
    if isinstance(e, (BackupError, arhiva.ArchiveError)):
        return str(e)
    return f"Copia nu a reușit: {getattr(e, 'strerror', None) or e}"


def _files(p: Path, pattern=NAME_RE) -> list:
    return sorted((f for f in p.iterdir() if pattern.fullmatch(f.name) and f.is_file()), key=lambda f: f.name, reverse=True)


def _put(target: Path, blob: bytes, verify):
    """Scrie întâi într-un fișier temporar, îl recitește de pe disc și îl verifică, abia apoi îi dă numele final."""
    tmp = target.with_suffix(".tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        try:
            verify(tmp.read_bytes())
        except (arhiva.ArchiveError, ValueError, EOFError, zlib.error) as e:
            raise BackupError(f"Copia scrisă nu se citește corect; verifică discul. {e}") from None
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def run(slot: str = "") -> dict:
    """Face o copie acum, o recitește ca verificare, apoi șterge copiile peste numărul ales (doar fișierele ei)."""
    now = datetime.now()
    try:
        with exclusive(), _record("copie", slot) as entry:
            c = settings()
            p = check_dest(c["dest"])
            _test_write(p)
            rev, state = store.current()
            if not rev:
                raise BackupError("Aplicația nu are încă date de copiat.")
            name, warn = f"dosare_backup_{now:%Y-%m-%d_%H%M}", []
            if c["passphrase"]:
                blob, man = arhiva.build(c["passphrase"])
                target, pattern, rev, warn = p / (name + ".esdos"), NAME_RE, man["rev"], man["warnings"]

                def verify(b):
                    if arhiva.open_archive(b, c["passphrase"])[0] != man:
                        raise ValueError("conținutul diferă")
            else:                              # programul din 1.1–1.2, până se alege parola: mai bine așa decât nimic
                doc = {"rev": rev, "state": state}
                blob = gzip.compress(json.dumps(doc, ensure_ascii=False).encode())
                target, pattern = p / (name + ".json.gz"), OLD_RE

                def verify(b):
                    if json.loads(gzip.decompress(b)) != doc:
                        raise ValueError("conținutul diferă")
            _put(target, blob, verify)
            for old in _files(p, pattern)[c["keep"]:]:
                try:
                    old.unlink()
                except OSError:
                    pass
            entry.update(file=target.name, size=target.stat().st_size)
            return _status(ok=now.isoformat(timespec="seconds"), file=target.name, size=target.stat().st_size, rev=rev, error="",
                           warnings=warn, encrypted=bool(c["passphrase"]))
    except Exception as e:  # noqa: BLE001 — orice eșec trebuie să se vadă în aplicație
        msg = _message(e)
        _status(error=msg, error_at=now.isoformat(timespec="seconds"))
        raise BackupError(msg) from None


def delete_old() -> int:
    """Șterge copiile necriptate din versiunile vechi, doar dacă în același dosar există deja o copie criptată care se deschide."""
    with exclusive():
        c = settings()
        p = check_dest(c["dest"])
        good = _files(p)
        if not c["passphrase"] or not good:
            raise BackupError("Fă întâi o copie criptată; abia apoi se șterg cele vechi.")
        try:
            arhiva.open_archive(good[0].read_bytes(), c["passphrase"])
        except arhiva.ArchiveError as e:
            raise BackupError(f"Ultima copie criptată nu se deschide, deci nu șterg nimic. {e}") from None
        n = 0
        for f in _files(p, OLD_RE):
            f.unlink()
            n += 1
        return n


# ============================================================ restaurare
def _archive_path(folder: str, name: str) -> Path:
    s = (folder or "").strip().strip('"')
    if s.startswith(("\\\\", "//")) or not s or (IS_WINDOWS and not re.match(r"[A-Za-z]:[\\/]", s)) or not Path(s).is_absolute():
        raise BackupError("Alege un dosar de pe un disc al serverului.")
    if not re.fullmatch(r"[^\\/:*?\"<>|]{1,200}\.esdos", name or ""):
        raise BackupError("Alege un fișier .esdos.")
    p = Path(s) / name
    try:
        if p.stat().st_size > arhiva.MAX_BYTES:
            raise BackupError("Fișierul e prea mare.")
    except OSError:
        raise BackupError(f"Nu pot citi {p}.") from None
    return p


def _read(p: Path) -> bytes:
    try:
        return p.read_bytes()
    except OSError as e:
        raise BackupError(f"Nu pot citi {p}: {e.strerror or e}") from None


def inspect(folder: str, name: str, passphrase: str) -> dict:
    try:
        return arhiva.summary(arhiva.open_archive(_read(_archive_path(folder, name)), passphrase)[0])
    except arhiva.ArchiveError as e:
        raise BackupError(str(e)) from None


def restore(folder: str, name: str, passphrase: str, user: str) -> dict:
    p = _archive_path(folder, name)
    with exclusive():
        try:
            with _record("restaurare") as entry:
                entry["file"] = name
                blob = _read(p)
                entry["size"] = len(blob)
                r = arhiva.restore(blob, passphrase, user, name)
        except arhiva.ArchiveError as e:
            raise BackupError(str(e)) from None
    _status(slot=datetime.now().isoformat(timespec="seconds"), error="")
    return r


# ============================================================ programul
def last_slot(now: datetime, c: dict) -> datetime | None:
    """Cel mai recent moment programat, până acum."""
    for back in range(8):
        day = now - timedelta(days=back)
        if day.weekday() not in c["days"]:
            continue
        for t in sorted(c["times"], reverse=True):
            s = day.replace(hour=int(t[:2]), minute=int(t[3:]), second=0, microsecond=0)
            if s <= now:
                return s
    return None


def next_slot(now: datetime, c: dict) -> datetime | None:
    for fwd in range(8):
        day = now + timedelta(days=fwd)
        if day.weekday() not in c["days"]:
            continue
        for t in sorted(c["times"]):
            s = day.replace(hour=int(t[:2]), minute=int(t[3:]), second=0, microsecond=0)
            if s > now:
                return s
    return None


def tick(now: datetime | None = None) -> bool:
    """Face copia dacă a trecut o oră programată pentru care nu s-a făcut încă. True = a făcut-o."""
    global _retry_at
    now, c = now or datetime.now(), settings()
    if not c["enabled"] or time.time() < _retry_at:
        return False
    due = last_slot(now, c)
    if not due or due.isoformat(timespec="seconds") <= str(read_json(STATUS_FILE, {}).get("slot") or ""):
        return False
    try:
        run(due.isoformat(timespec="seconds"))
    except BackupError:
        _retry_at = time.time() + RETRY
        raise
    _status(slot=due.isoformat(timespec="seconds"))
    return True


def _loop():
    last = ""
    while True:
        try:
            tick()
            last = ""
        except Exception as e:  # noqa: BLE001 — aplicația merge mai departe; eroarea apare la Administrare
            if str(e) != last:
                last = str(e)
                print(time.strftime("%Y-%m-%d %H:%M:%S"), "copia programată a eșuat:", e)
        time.sleep(30)


def prepare():
    """La pornire: o copie rămasă „running” a fost întreruptă, iar setările din versiunile vechi primesc câmpurile citite
    de Server Manager (time, changed)."""
    if any(x.get("status") == "running" for x in read_json(HISTORY_FILE, [])):
        _hist(lambda h: [{**x, "status": "error", "error": "Întreruptă: aplicația sau serverul s-a oprit între timp."}
                         if x.get("status") == "running" else x for x in h])
    c = settings()
    want = {**c, "time": min(c["times"]), "changed": c["changed"] or int(time.time())}
    if (CONFIG.get("backup") or {}) != want:
        CONFIG["backup"] = want
        save_config(CONFIG)


_started = False


def start():
    global _started
    if _started:
        return
    _started = True
    try:
        prepare()
    except Exception as e:  # noqa: BLE001
        print(time.strftime("%Y-%m-%d %H:%M:%S"), "pregătirea istoricului copiilor a eșuat:", e)
    threading.Thread(target=_loop, daemon=True, name="backup").start()


# ============================================================ pentru pagină
def late(now: datetime | None = None) -> str:
    """Ora programată pentru care copia încă nu s-a făcut, dacă au trecut mai mult de 30 de minute; altfel gol. Nu depinde
    de firul care face copiile, deci se vede și când acela s-a blocat."""
    c, now = settings(), now or datetime.now()
    due = last_slot(now, c) if c["enabled"] else None
    if not due or (now - due).total_seconds() < LATE or time.time() - _started_at < 600:
        return ""
    slot = str(read_json(STATUS_FILE, {}).get("slot") or "")
    return due.isoformat(timespec="seconds") if due.isoformat(timespec="seconds") > slot else ""


def alert() -> str:
    """Ce trebuie să știe un administrator despre copii; gol dacă totul e în regulă."""
    c, st = settings(), read_json(STATUS_FILE, {})
    if not c["enabled"]:
        return "Copiile automate sunt oprite."
    if st.get("error"):
        return "Ultima copie nu a reușit: " + str(st["error"])
    if at := late():
        return f"Copia programată pentru {at[8:10]}.{at[5:7]}, ora {at[11:16]}, nu s-a făcut."
    if not c["passphrase"]:
        return "Copiile nu sunt criptate și nu au conturile și istoricul: alege o parolă pentru ele."
    return "; ".join(st.get("warnings") or [])


def disk_number(letter: str) -> int | None:
    """Discul Windows pe care e partiția (C: și D: pot fi pe același). None dacă nu se poate afla. Discurile fizice din
    spatele unui controler RAID nu se văd de aici."""
    if not IS_WINDOWS or not re.fullmatch(r"[A-Za-z]", letter or ""):
        return None
    k = ctypes.windll.kernel32
    k.CreateFileW.restype = ctypes.c_void_p
    k.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    k.DeviceIoControl.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32,
                                  ctypes.c_void_p, ctypes.c_void_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.CreateFileW(f"\\\\.\\{letter}:", 0, 3, None, 3, 0, None)          # fără drept de citire: ajunge pentru întrebare
    if h is None or h == ctypes.c_void_p(-1).value:
        return None
    try:
        out, got = (ctypes.c_uint32 * 3)(), ctypes.c_uint32()
        ok = k.DeviceIoControl(h, 0x2D1080, None, 0, ctypes.byref(out), 12, ctypes.byref(got), None)    # STORAGE_GET_DEVICE_NUMBER
        return int(out[1]) if ok and out[0] == 7 else None                      # 7 = disc
    finally:
        k.CloseHandle(h)


def same_disk(path) -> bool:
    if not IS_WINDOWS or not path:
        return False
    a, b = Path(path).drive[:1].upper(), Path(os.path.realpath(DATA_DIR)).drive[:1].upper()
    if a == b:
        return True
    na, nb = disk_number(a), disk_number(b)
    return na is not None and na == nb


def _drives() -> list:
    if not IS_WINDOWS:
        return []
    out = []
    for x in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        try:
            u = shutil.disk_usage(f"{x}:\\")
            out.append({"drive": f"{x}:\\", "free": u.free, "total": u.total, "same": same_disk(f"{x}:\\")})
        except OSError:
            pass
    return out


def browse(path: str) -> dict:
    """Subdosarele unui dosar de pe server, pentru butonul „Răsfoiește”. Din fișiere arată doar copiile de siguranță."""
    s = (path or "").strip().strip('"')
    if not s:
        return {"path": "", "parent": None, "dirs": [d["drive"] for d in _drives()] if IS_WINDOWS else ["/"], "files": []}
    if s.startswith(("\\\\", "//")) or (IS_WINDOWS and not re.match(r"[A-Za-z]:[\\/]", s)) or not Path(s).is_absolute():
        raise BackupError("Alege un dosar de pe un disc al serverului.")
    p = Path(os.path.abspath(s))
    dirs, files = [], []
    try:
        with os.scandir(p) as it:
            for e in it:
                try:
                    hidden = e.name.startswith((".", "$")) or e.name == "System Volume Information" \
                        or bool(getattr(e.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x6)      # ascuns, de sistem
                    if not hidden and e.is_dir():
                        dirs.append(e.name)
                    elif e.name.lower().endswith(".esdos") and e.is_file():
                        files.append({"name": e.name, "size": e.stat().st_size})
                except OSError:
                    continue
    except PermissionError:
        raise BackupError(f"Aplicația nu are voie să deschidă {p}.") from None
    except OSError:
        raise BackupError(f"Dosarul {p} nu există sau nu poate fi citit.") from None
    return {"path": str(p), "parent": "" if p.parent == p else str(p.parent), "dirs": sorted(dirs, key=str.lower)[:1000],
            "files": sorted(files, key=lambda f: f["name"], reverse=True)[:1000]}


def overview() -> dict:
    c, st = settings(), read_json(STATUS_FILE, {})
    files, old, note = [], 0, ""
    if c["dest"]:
        try:
            files = [{"name": f.name, "size": f.stat().st_size} for f in _files(Path(c["dest"]))]
            old = len(_files(Path(c["dest"]), OLD_RE))
        except OSError:
            note = "Dosarul copiilor nu poate fi citit acum (disc deconectat sau șters?)."
    nx = next_slot(datetime.now(), c) if c["enabled"] else None
    return {**{k: v for k, v in c.items() if k != "passphrase"}, "has_passphrase": bool(c["passphrase"]), "alert": alert(),
            "status": {k: st.get(k) for k in ("ok", "file", "size", "error", "error_at", "warnings", "encrypted")},
            "files": files, "old_files": old, "note": note, "next": nx.isoformat(timespec="seconds") if nx else "",
            "drives": _drives(), "same_disk": same_disk(c["dest"])}
