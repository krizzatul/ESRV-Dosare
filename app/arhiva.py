"""Arhiva completă a aplicației, criptată cu parola aleasă de administrator: ce cuprinde, cum se scrie, cum se readuce.

Conține tot dosarul data, mai puțin ce se reface singur (vezi _skip): baza cu toate versiunile (copiată cu funcția de backup
a SQLite, deci corectă și în timp ce se salvează), conturile, setările, jurnalul și certificatele. Un fișier nou apărut în
data intră automat. Secretele legate de Windows-ul curent (DPAPI: 2FA, parola copiilor, tokenul) sunt puse decriptate în
arhivă și criptate din nou la restaurare, ca arhiva să meargă și pe un Windows reinstalat.

Fișierul: MAGIC + sare (16) + nonce (12) + AES-256-GCM(zip), cheia din parolă prin scrypt.
"""
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sqlite3
import time
import zipfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from . import auth, secretbox, store
from .config import AUDIT_FILE, CONFIG, DATA_DIR, USERS_FILE, VERSION, read_bytes, read_json, save_config

MAGIC = b"ESDOSARE"
FORMAT = 1
MIN_PASS = 12
MAX_BYTES = 1500 * 1024 * 1024
ASIDE = DATA_DIR / "inainte_de_restaurare"      # Server Manager știe numele acesta și nu îl copiază
KEEP_ASIDE = 3
# ce rămâne al serverului pe care se restaurează, nu din arhivă
KEEP_LOCAL = ["host", "port", "tls", "cert_file", "key_file"]


class ArchiveError(Exception):
    pass


# ============================================================ criptare
def _key(passphrase: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2 ** 16, r=8, p=1).derive(passphrase.encode("utf-8"))


def encrypt(data: bytes, passphrase: str) -> bytes:
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    return MAGIC + salt + nonce + AESGCM(_key(passphrase, salt)).encrypt(nonce, data, MAGIC + salt)


def decrypt(blob: bytes, passphrase: str) -> bytes:
    if len(blob) < 60 or not blob.startswith(MAGIC):
        raise ArchiveError("Fișierul nu e o copie de siguranță eSurvey Dosare.")
    salt, nonce = blob[8:24], blob[24:36]
    try:
        return AESGCM(_key(passphrase, salt)).decrypt(nonce, blob[36:], MAGIC + salt)
    except InvalidTag:
        raise ArchiveError("Parola e greșită sau fișierul e deteriorat.") from None


# ============================================================ facerea arhivei
def _skip(rel: Path) -> bool:
    n = rel.name
    return (rel.parts[0] in ("inainte_de_restaurare", "copii")                         # copii vechi ale acelorași date
            or n in ("public.json", "backup.json", "backup_history.json")              # scrise de Server Manager / starea copiilor
            or n.endswith((".tmp", "-wal", "-shm", "-journal", ".log.1"))
            or (n.endswith(".log") and n != "audit.log"))


def _dump(o) -> bytes:
    return json.dumps(o, ensure_ascii=False, indent=1).encode("utf-8")


def _tmp(suffix: str) -> Path:
    return DATA_DIR / f"arhiva_{secrets.token_hex(6)}{suffix}.tmp"


def _drop(p: Path):
    for s in ("", "-wal", "-shm", "-journal"):
        try:
            p.with_name(p.name + s).unlink(missing_ok=True)
        except OSError:
            pass


def check_db(p: Path) -> dict:
    """Baza se deschide, e întreagă, iar ultima versiune se poate citi. {rev, revizii, counts}"""
    try:
        with closing(sqlite3.connect(p)) as c:
            if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ArchiveError("Baza de date din copie e deteriorată.")
            n = c.execute("SELECT COUNT(*) FROM revizii").fetchone()[0]
            row = c.execute("SELECT id, data FROM revizii ORDER BY id DESC LIMIT 1").fetchone()
        state = store.validate(store._unpack(row[1])) if row else {}
    except (sqlite3.Error, store.StoreError, ValueError) as e:
        raise ArchiveError(f"Baza de date din copie nu poate fi citită: {e}") from None
    return {"rev": row[0] if row else 0, "revizii": n, "counts": {k: len(v) for k, v in state.items() if isinstance(v, list)}}


def build(passphrase: str) -> tuple[bytes, dict]:
    """(arhiva criptată, manifestul). Manifestul are și avertismentele, de exemplu un 2FA care nu s-a putut decripta."""
    items, warn = {}, []
    tmp = _tmp(".db")
    try:
        store.backup_to(tmp)
        info = check_db(tmp)
        items["dosare.db"] = tmp.read_bytes()
    finally:
        _drop(tmp)
    raw_users, users = read_json(USERS_FILE, {}), auth.get_users()
    lost = sorted(u for u, v in raw_users.items() if isinstance(v, dict) and v.get("totp") and not (users.get(u) or {}).get("totp"))
    if lost:
        warn.append("2FA nu a putut fi citit pentru: " + ", ".join(lost))
    items["users.json"], items["config.json"] = _dump(users), _dump(dict(CONFIG))
    total = len(items["dosare.db"])
    for p in sorted(DATA_DIR.rglob("*")):
        rel = p.relative_to(DATA_DIR)
        if rel.as_posix() in items or _skip(rel) or p.is_symlink() or not p.is_file():
            continue
        items[rel.as_posix()] = b = read_bytes(p)
        total += len(b)
        if total > MAX_BYTES:
            raise ArchiveError("Datele depășesc 1,5 GB, prea mult pentru o singură arhivă.")
    man = {"app": "eSurvey Dosare", "format": FORMAT, "version": VERSION, "created": datetime.now().isoformat(timespec="seconds"),
           **info, "accounts": sorted(users), "warnings": warn,
           "files": {n: hashlib.sha256(b).hexdigest() for n, b in items.items()}}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr("manifest.json", _dump(man))
        for n, b in items.items():
            z.writestr(n, b)
    return encrypt(buf.getvalue(), passphrase), man


# ============================================================ citire și verificare
def _safe(name: str) -> bool:
    return bool(re.fullmatch(r"[^\\:*?\"<>|\x00-\x1f]{1,300}", name)) and not name.startswith("/") \
        and all(x not in ("", ".", "..") for x in name.split("/")) and not _skip(Path(name))


def open_archive(blob: bytes, passphrase: str) -> tuple[dict, dict]:
    """(manifest, fișiere), după ce s-a verificat totul: parola, sumele de control, baza, conturile și setările."""
    try:
        with zipfile.ZipFile(io.BytesIO(decrypt(blob, passphrase))) as z:
            if sum(i.file_size for i in z.infolist()) > 2 * MAX_BYTES:
                raise ArchiveError("Arhiva e prea mare după dezarhivare.")
            man = json.loads(z.read("manifest.json"))
            items = {n: z.read(n) for n in z.namelist() if n != "manifest.json"}
        if man.get("app") != "eSurvey Dosare" or not isinstance(man.get("format"), int):
            raise ArchiveError("Fișierul nu e o copie de siguranță eSurvey Dosare.")
        if man["format"] > FORMAT:
            raise ArchiveError(f"Copia e făcută cu o versiune mai nouă ({man.get('version')}). Actualizează întâi aplicația.")
        if {n: hashlib.sha256(b).hexdigest() for n, b in items.items()} != man.get("files") or not all(_safe(n) for n in items):
            raise ArchiveError("Conținutul copiei nu se potrivește cu lista ei; fișierul e deteriorat.")
        conf, users = json.loads(items["config.json"]), json.loads(items["users.json"])
        if not isinstance(conf, dict) or not isinstance(users, dict):
            raise ArchiveError("Setările sau conturile din copie nu sunt valide.")
    except (zipfile.BadZipFile, KeyError, ValueError) as e:
        raise ArchiveError(f"Copia nu poate fi citită: {e}") from None
    tmp = _tmp(".db")
    try:
        tmp.write_bytes(items["dosare.db"])
        if check_db(tmp)["rev"] != man.get("rev"):
            raise ArchiveError("Baza de date din copie nu e cea din lista ei.")
    finally:
        _drop(tmp)
    return man, items


def summary(man: dict) -> dict:
    return {k: man.get(k) for k in ("version", "created", "rev", "revizii", "counts", "accounts", "warnings")}


# ============================================================ restaurare
def _write(p: Path, b: bytes):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_bytes(b)
    os.replace(tmp, p)


def _merge_audit(old: bytes) -> bytes:
    """Jurnalul din copie plus ce s-a întâmplat pe serverul acesta, în ordinea timpului."""
    try:
        now = AUDIT_FILE.read_bytes()
    except OSError:
        now = b""
    lines = dict.fromkeys(x for x in (old + b"\n" + now).splitlines() if x.strip())

    def ts(x):
        try:
            return str(json.loads(x).get("time", ""))
        except (ValueError, AttributeError):
            return ""
    return b"".join(x + b"\n" for x in sorted(lines, key=ts))


def _set_aside(names: list) -> Path:
    d = ASIDE / datetime.now().strftime("%Y-%m-%d_%H%M%S")
    d.mkdir(parents=True)
    store.backup_to(d / "dosare.db")
    check_db(d / "dosare.db")
    for n in names:
        src = DATA_DIR / n
        if n != "dosare.db" and src.is_file():
            (d / n).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, d / n)
    return d


def restore(blob: bytes, passphrase: str, user: str, source: str) -> dict:
    """Pune datele din copie în locul celor de acum. Cele de acum rămân în data\\inainte_de_restaurare; dacă ceva nu
    reușește pe parcurs, se revine la ele."""
    man, items = open_archive(blob, passphrase)
    conf, users = json.loads(items["config.json"]), json.loads(items["users.json"])
    if not any(isinstance(v, dict) and v.get("role") == "admin" and v.get("password") for v in users.values()):
        raise ArchiveError("Copia nu conține niciun cont de administrator; după restaurare nu ai mai putea intra.")
    aside = _set_aside(list(items))
    before = dict(CONFIG)
    new_db = _tmp(".db")
    try:
        new_db.write_bytes(items["dosare.db"])
        rev = store.replace_from(new_db, user, f"restaurare din {source}")
        for n, b in items.items():
            if n == "audit.log":
                _write(AUDIT_FILE, _merge_audit(b))
            elif n not in ("dosare.db", "config.json", "users.json"):
                _write(DATA_DIR / n, b)
        auth._save_users(users)                                  # criptează din nou 2FA pentru Windows-ul acesta
        CONFIG.clear()
        CONFIG.update({**before, **{k: v for k, v in conf.items() if k not in KEEP_LOCAL}})
        CONFIG["backup"] = {**(CONFIG.get("backup") or {}), "passphrase": passphrase, "changed": int(time.time())}
        save_config(CONFIG)
        got = auth.get_users()
        if secretbox.available() and any(v.get("totp") and got.get(u, {}).get("totp") != v["totp"] for u, v in users.items()):
            raise ArchiveError("Secretele 2FA nu au putut fi criptate pe acest Windows.")
    except Exception as e:  # noqa: BLE001 — orice ar fi, revenim la datele de dinainte
        CONFIG.clear()
        CONFIG.update(before)
        for n in items:
            if n != "dosare.db" and (aside / n).is_file():
                _write(DATA_DIR / n, (aside / n).read_bytes())
        store.replace_from(aside / "dosare.db", user, "restaurare anulată: au rămas datele de dinainte")
        raise ArchiveError(f"Restaurarea nu a reușit și am revenit la datele de dinainte: {e}") from None
    finally:
        _drop(new_db)
    for old in sorted((x for x in ASIDE.iterdir() if x.is_dir()), reverse=True)[KEEP_ASIDE:]:
        shutil.rmtree(old, ignore_errors=True)
    auth.revoke_all()
    return {**summary(man), "rev": rev, "aside": str(aside)}


