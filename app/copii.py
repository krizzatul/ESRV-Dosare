"""Copia de siguranță programată: administratorul alege dosarul, orele, zilele și câte copii se păstrează.

E în plus față de copia zilnică din data\\copii (store.daily_copy), care stă pe același disc cu baza de date. Fiecare
copie e un fișier dosare_backup_AAAA-LL-ZZ_OOMM.json.gz cu datele curente; se readuce din Administrare → Import date.
Dacă serverul era oprit la ora aleasă, copia se face la pornire. Starea ultimei copii e în data\\backup.json.
"""
import gzip
import json
import os
import re
import shutil
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import store
from .config import BASE_DIR, CONFIG, DATA_DIR, IS_WINDOWS, read_json, save_config, write_json

STATUS_FILE = DATA_DIR / "backup.json"
DEFAULTS = {"enabled": False, "dest": "", "times": ["20:00"], "days": list(range(7)), "keep": 60}
NAME_RE = re.compile(r"dosare_backup_\d{4}-\d{2}-\d{2}_\d{4}\.json\.gz")
RETRY = 900                    # după o eroare (disc scos, plin) se reîncearcă la 15 minute
_lock = threading.Lock()
_retry_at = 0.0


class BackupError(Exception):
    pass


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
    dest = str(d.get("dest") or "").strip()
    if enabled or dest:
        p = check_dest(dest)
        _test_write(p)
        dest = str(p)
    CONFIG["backup"] = {"enabled": enabled, "dest": dest, "times": sorted(set(times)), "days": sorted(set(days)), "keep": keep}
    save_config(CONFIG)
    _status(slot=datetime.now().isoformat(timespec="seconds"), error="")     # programul începe de acum, nu recuperează trecutul
    return settings()


# ============================================================ copia
def _status(**kw) -> dict:
    st = {**read_json(STATUS_FILE, {}), **kw}
    write_json(STATUS_FILE, st)
    return st


def _files(p: Path) -> list:
    return sorted((f for f in p.iterdir() if NAME_RE.fullmatch(f.name) and f.is_file()), key=lambda f: f.name, reverse=True)


def run() -> dict:
    """Face o copie acum, o recitește ca verificare, apoi șterge copiile peste numărul ales (doar fișierele ei)."""
    with _lock:
        now = datetime.now()
        try:
            c = settings()
            p = check_dest(c["dest"])
            _test_write(p)
            rev, state = store.current()
            if not rev:
                raise BackupError("Aplicația nu are încă date de copiat.")
            target = p / f"dosare_backup_{now:%Y-%m-%d_%H%M}.json.gz"
            tmp = target.with_suffix(".tmp")
            try:
                with open(tmp, "wb") as f:
                    f.write(gzip.compress(json.dumps({"rev": rev, "state": state}, ensure_ascii=False).encode()))
                    f.flush()
                    os.fsync(f.fileno())
                if json.loads(gzip.decompress(tmp.read_bytes())) != {"rev": rev, "state": state}:
                    raise BackupError("Copia scrisă nu se citește corect; verifică discul.")
                os.replace(tmp, target)
            finally:
                tmp.unlink(missing_ok=True)
            for old in _files(p)[c["keep"]:]:
                try:
                    old.unlink()
                except OSError:
                    pass
            return _status(ok=now.isoformat(timespec="seconds"), file=target.name, size=target.stat().st_size, rev=rev, error="")
        except (BackupError, OSError, ValueError) as e:
            msg = str(e) if isinstance(e, BackupError) else f"Copia nu a reușit: {getattr(e, 'strerror', None) or e}"
            _status(error=msg, error_at=now.isoformat(timespec="seconds"))
            raise BackupError(msg) from None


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
        run()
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


def start():
    threading.Thread(target=_loop, daemon=True, name="backup").start()


# ============================================================ pentru pagină
def alert() -> str:
    """Eroarea ultimei copii programate, pentru administratori; gol dacă e în regulă sau oprită."""
    return str(read_json(STATUS_FILE, {}).get("error") or "") if settings()["enabled"] else ""


def _drives() -> list:
    if not IS_WINDOWS:
        return []
    out = []
    for x in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        try:
            u = shutil.disk_usage(f"{x}:\\")
            out.append({"drive": f"{x}:\\", "free": u.free, "total": u.total})
        except OSError:
            pass
    return out


def browse(path: str) -> dict:
    """Subdosarele unui dosar de pe server, pentru butonul „Răsfoiește”. Doar nume de dosare, nu și fișiere."""
    s = (path or "").strip().strip('"')
    if not s:
        return {"path": "", "parent": None, "dirs": [d["drive"] for d in _drives()] if IS_WINDOWS else ["/"]}
    if s.startswith(("\\\\", "//")) or (IS_WINDOWS and not re.match(r"[A-Za-z]:[\\/]", s)) or not Path(s).is_absolute():
        raise BackupError("Alege un dosar de pe un disc al serverului.")
    p = Path(os.path.abspath(s))
    dirs = []
    try:
        with os.scandir(p) as it:
            for e in it:
                try:
                    hidden = e.name.startswith((".", "$")) or e.name == "System Volume Information" \
                        or bool(getattr(e.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x6)      # ascuns, de sistem
                    if not hidden and e.is_dir():
                        dirs.append(e.name)
                except OSError:
                    continue
    except PermissionError:
        raise BackupError(f"Aplicația nu are voie să deschidă {p}.") from None
    except OSError:
        raise BackupError(f"Dosarul {p} nu există sau nu poate fi citit.") from None
    return {"path": str(p), "parent": "" if p.parent == p else str(p.parent), "dirs": sorted(dirs, key=str.lower)[:1000]}


def overview() -> dict:
    c, st = settings(), read_json(STATUS_FILE, {})
    files, note = [], ""
    if c["dest"]:
        try:
            files = [{"name": f.name, "size": f.stat().st_size} for f in _files(Path(c["dest"]))]
        except OSError:
            note = "Dosarul copiilor nu poate fi citit acum (disc deconectat sau șters?)."
    nx = next_slot(datetime.now(), c) if c["enabled"] else None
    return {**c, "status": {k: st.get(k) for k in ("ok", "file", "size", "error", "error_at")}, "files": files, "note": note,
            "next": nx.isoformat(timespec="seconds") if nx else "", "drives": _drives(),
            "same_disk": bool(c["dest"]) and Path(c["dest"]).drive.lower() == Path(os.path.realpath(DATA_DIR)).drive.lower() and IS_WINDOWS}
