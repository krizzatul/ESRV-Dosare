"""Datele tracker-ului: un singur document JSON (dosare, programări, numere CP, registru), păstrat în SQLite cu toate
versiunile lui.

Fiecare salvare din pagină trimite documentul întreg împreună cu versiunea de la care a pornit. Dacă între timp a salvat
altcineva, cele două modificări se combină pe înregistrări (după „id”): ce a schimbat fiecare rămâne, iar o înregistrare
schimbată de amândoi o ia pe cea salvată ultima. Nu se pierde nimic: toate versiunile rămân în baza de date
(cele mai vechi de 14 zile se răresc la una pe zi) și se pot restaura de un administrator.
"""
import gzip
import io
import json
import re
import sqlite3
import threading
import time
import zlib
from contextlib import contextmanager
from datetime import datetime, timedelta

from .config import DB_FILE

MAX_STATE = 30 * 1024 * 1024          # documentul întreg, ca JSON
KEEP_ALL_DAYS = 14
NAMES = {"dosare": "dosare OCPI", "programari": "programări", "cp": "evidență lucrări", "registru": "RGI"}

_lock = threading.Lock()
_cache = {"rev": None, "state": None}


class StoreError(Exception):
    pass


class Conflict(StoreError):
    pass


# ============================================================ baza de date
@contextmanager
def _db():
    """O conexiune pentru o operație: confirmă la final (sau anulează la eroare) și se închide. Pe Windows, o conexiune
    lăsată deschisă ține fișierul blocat (restaurarea din Server Manager nu l-ar mai putea înlocui)."""
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_FILE, timeout=30)
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=FULL")
        c.execute("""CREATE TABLE IF NOT EXISTS revizii (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, user TEXT NOT NULL, nota TEXT NOT NULL DEFAULT '',
            schimbari TEXT NOT NULL DEFAULT '', size INTEGER NOT NULL, data BLOB NOT NULL)""")
        with c:
            yield c
    finally:
        c.close()


def _pack(state: dict) -> bytes:
    return zlib.compress(json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode(), 6)


def _unpack(blob: bytes) -> dict:
    return json.loads(zlib.decompress(blob))


def _load(rev: int):
    with _db() as c:
        row = c.execute("SELECT data FROM revizii WHERE id=?", (rev,)).fetchone()
    return _unpack(row[0]) if row else None


def current() -> tuple[int, dict]:
    """(versiunea, documentul) — 0 și un document gol dacă nu s-a importat încă nimic."""
    with _lock:
        if _cache["rev"] is None:
            with _db() as c:
                row = c.execute("SELECT id, data FROM revizii ORDER BY id DESC LIMIT 1").fetchone()
            _cache.update(rev=row[0], state=_unpack(row[1])) if row else _cache.update(rev=0, state={})
        return _cache["rev"], _cache["state"]


def info() -> dict:
    with _db() as c:
        row = c.execute("SELECT id, ts, user FROM revizii ORDER BY id DESC LIMIT 1").fetchone()
    return {"rev": row[0], "ts": row[1], "user": row[2]} if row else {"rev": 0, "ts": "", "user": ""}


# ============================================================ verificare și combinare
def _records(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, dict) and isinstance(x.get("id"), str) and x["id"] for x in v)


def validate(state) -> dict:
    if not isinstance(state, dict):
        raise StoreError("Date invalide: se aștepta un obiect JSON.")
    if not _records(state.get("dosare", [])):
        raise StoreError("Date invalide: lista de dosare lipsește sau are înregistrări fără „id”.")
    for k, v in state.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,40}", k):
            raise StoreError(f"Cheie invalidă în date: {k[:40]}")
        if isinstance(v, list) and v and isinstance(v[0], dict) and len({x.get("id") for x in v}) != len(v):
            raise StoreError(f"Date invalide: în „{k}” se repetă un id.")
    if len(json.dumps(state, ensure_ascii=False).encode()) > MAX_STATE:
        raise StoreError(f"Datele depășesc {MAX_STATE // 1024 // 1024} MB.")
    return state


def merge(base: dict, mine: dict, theirs: dict) -> dict:
    """Combină modificările mele (base → mine) peste versiunea salvată între timp de altcineva (theirs)."""
    out = {}
    for k in list(theirs) + [k for k in mine if k not in theirs]:
        b, m, t = base.get(k), mine.get(k), theirs.get(k)
        if _records(m) and _records(t) and (b is None or _records(b)):
            bi = {x["id"]: x for x in b or []}
            mi = {x["id"]: x for x in m}
            res = []
            for x in t:
                i = x["id"]
                if i in mi:
                    res.append(mi[i] if mi[i] != bi.get(i) else x)
                elif i in bi and bi[i] == x:
                    continue                    # am șters-o eu, iar celălalt nu a modificat-o
                else:
                    res.append(x)               # nouă la ei, sau ștearsă de mine dar modificată de ei: o păstrăm
            have = {x["id"] for x in res}
            res += [x for x in m if x["id"] not in have and x["id"] not in bi]     # adăugate de mine
            out[k] = res
        else:
            out[k] = m if (k in mine and m != b) else t
        if k not in mine and k in base and k in theirs and theirs[k] == base[k]:
            out.pop(k)                          # cheie scoasă de mine
    return out


def changes(old: dict, new: dict) -> str:
    """Rezumat scurt: „dosare OCPI +1 ~2 −1; RGI +1”."""
    parts = []
    for k in list(new) + [k for k in old if k not in new]:
        a, b = old.get(k), new.get(k)
        if a == b:
            continue
        if _records(a or []) and _records(b or []):
            ai, bi = {x["id"]: x for x in a or []}, {x["id"]: x for x in b or []}
            add = sum(1 for i in bi if i not in ai)
            rem = sum(1 for i in ai if i not in bi)
            mod = sum(1 for i in bi if i in ai and ai[i] != bi[i])
            s = " ".join(f"{sym}{n}" for sym, n in (("+", add), ("~", mod), ("−", rem)) if n)
            if s:
                parts.append(f"{NAMES.get(k, k)} {s}")
        elif k != "actualizat":
            parts.append(NAMES.get(k, k))
    return "; ".join(parts)


# ============================================================ salvare
def save(base_rev: int, state, user: str, nota: str = "") -> dict:
    """Salvează documentul pornit de la base_rev. {rev, merged, schimbari}; „merged” = s-a combinat cu altă salvare."""
    state = validate(state)
    cur_rev, cur = current()
    with _lock:
        if _cache["rev"] != cur_rev:            # a salvat altcineva între current() și lacăt
            cur_rev, cur = _cache["rev"], _cache["state"]
        merged = False
        if base_rev != cur_rev:
            base = _load(base_rev) if base_rev else {}
            if base is None:
                raise Conflict("Versiunea de la care ai pornit nu mai există. Reîncarcă pagina.")
            state = validate(merge(base, state, cur))
            merged = True
        diff = changes(cur, state)
        if not diff and state == cur:
            return {"rev": cur_rev, "merged": merged, "schimbari": ""}
        blob = _pack(state)
        with _db() as c:
            rev = c.execute("INSERT INTO revizii (ts, user, nota, schimbari, size, data) VALUES (?,?,?,?,?,?)",
                            (datetime.now().isoformat(timespec="seconds"), user, nota[:200], diff[:500], len(blob), blob)).lastrowid
        _cache.update(rev=rev, state=state)
        return {"rev": rev, "merged": merged, "schimbari": diff}


def history(limit: int = 300) -> list:
    with _db() as c:
        rows = c.execute("SELECT id, ts, user, nota, schimbari, size FROM revizii ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [{"rev": r[0], "ts": r[1], "user": r[2], "nota": r[3], "schimbari": r[4], "size": r[5]} for r in rows]


def revision(rev: int) -> dict:
    s = _load(rev)
    if s is None:
        raise StoreError("Versiunea nu există (a fost rărită sau ștearsă).")
    return s


def restore(rev: int, user: str) -> dict:
    old = revision(rev)
    cur_rev, _ = current()
    return save(cur_rev, old, user, f"restaurare la versiunea {rev}")


# ============================================================ import din pagina veche
def parse_import(raw: bytes) -> dict:
    """Pagina „Dosare OCPI” salvată din Claude (HTML, cu datele în <script id="state">) sau un export JSON."""
    if raw[:2] == b"\x1f\x8b":                # copie de siguranță (.json.gz)
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
                raw = f.read(2 * MAX_STATE + 1)
        except (OSError, EOFError, zlib.error):
            raise StoreError("Copia de siguranță e deteriorată și nu poate fi citită.")
        if len(raw) > 2 * MAX_STATE:
            raise StoreError("Fișierul e prea mare după dezarhivare.")
    text = raw.decode("utf-8-sig", errors="replace").strip()
    if text.startswith("{"):
        try:
            d = json.loads(text)
        except ValueError:
            raise StoreError("Fișierul JSON nu poate fi citit.")
        return validate(d.get("state", d) if isinstance(d.get("state"), dict) else d)
    m = re.search(r'<script[^>]*\bid="state"[^>]*>(.*?)</script>', text, re.S)
    if not m:
        raise StoreError("În fișier nu am găsit datele tracker-ului. Încarcă pagina „Dosare OCPI” salvată (HTML) sau un export JSON.")
    try:
        return validate(json.loads(m.group(1)))
    except ValueError:
        raise StoreError("Datele din pagină nu pot fi citite.")


# ============================================================ copie și înlocuire (folosite de arhiva.py)
def backup_to(dst) -> None:
    """Copia bazei prin funcția de backup a SQLite: corectă și dacă se salvează chiar atunci."""
    with _db() as src:
        out = sqlite3.connect(dst)
        try:
            src.backup(out)
            out.execute("PRAGMA journal_mode=DELETE")        # un singur fișier, fără -wal lângă el
        finally:
            out.close()


def replace_from(src_path, user: str, nota: str) -> int:
    """Pune în locul bazei actuale conținutul lui src_path (tot prin SQLite, într-o singură tranzacție). Ultima versiune
    se salvează încă o dată, cu un număr mai mare decât oricare de până acum: o pagină rămasă deschisă cu date de dinainte
    nu poate confunda versiunile."""
    with _lock:
        with _db() as c:
            old_max = c.execute("SELECT COALESCE(MAX(seq), 0) FROM sqlite_sequence").fetchone()[0] or 0
        src, dst = sqlite3.connect(src_path), sqlite3.connect(DB_FILE, timeout=30)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        with _db() as c:
            row = c.execute("SELECT id, size, data FROM revizii ORDER BY id DESC LIMIT 1").fetchone()
            seq = c.execute("SELECT COALESCE(MAX(seq), 0) FROM sqlite_sequence").fetchone()[0] or 0
            rev, state = 0, {}
            if row:
                rev, state = max(old_max, seq, row[0]) + 1, _unpack(row[2])
                c.execute("INSERT INTO revizii (id, ts, user, nota, schimbari, size, data) VALUES (?,?,?,?,?,?,?)",
                          (rev, datetime.now().isoformat(timespec="seconds"), user, nota[:200], "", row[1], row[2]))
        _cache.update(rev=rev, state=state)
        return rev


# ============================================================ rărirea versiunilor vechi
def thin(now: datetime | None = None) -> int:
    """Versiunile mai vechi de 14 zile: rămâne doar ultima din fiecare zi. Cea mai nouă versiune nu se șterge niciodată."""
    limit = ((now or datetime.now()) - timedelta(days=KEEP_ALL_DAYS)).isoformat(timespec="seconds")
    with _lock, _db() as c:
        last = c.execute("SELECT MAX(id) FROM revizii").fetchone()[0] or 0
        n = c.execute("""DELETE FROM revizii WHERE ts < ? AND id < ? AND id NOT IN
                         (SELECT MAX(id) FROM revizii GROUP BY substr(ts, 1, 10))""", (limit, last)).rowcount
    if n:
        with _db() as c:
            c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return n


def _loop():
    while True:
        try:
            thin()
        except Exception as e:  # noqa: BLE001 — nu oprim aplicația pentru atât
            print(time.strftime("%Y-%m-%d %H:%M:%S"), "rărirea versiunilor a eșuat:", e)
        time.sleep(1800)


_started = False


def start():
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="rarire").start()
