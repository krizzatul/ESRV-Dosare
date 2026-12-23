"""Configurare și stocare date pentru eSurvey Dosare."""
import json
import os
import threading
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
# DOSARE_DATA_DIR: doar pentru teste (date într-un dosar temporar)
DATA_DIR = Path(os.environ.get("DOSARE_DATA_DIR") or BASE_DIR / "data")
STATIC_DIR = BASE_DIR / "static"
DATA_DIR.mkdir(parents=True, exist_ok=True)

CONFIG_FILE = DATA_DIR / "config.json"
USERS_FILE = DATA_DIR / "users.json"
AUDIT_FILE = DATA_DIR / "audit.log"
DB_FILE = DATA_DIR / "dosare.db"

IS_WINDOWS = os.name == "nt"
VERSION = (BASE_DIR / "VERSION").read_text(encoding="utf-8").strip() if (BASE_DIR / "VERSION").exists() else "0.0.0"

DEFAULT_CONFIG = {
    # Aplicația e gândită pentru rețeaua locală: firewall-ul (regula eSurveyDosare) o deschide doar pentru LocalSubnet;
    # din internet se ajunge doar prin Server Manager (Caddy), cu parolă și cod 2FA.
    "host": "0.0.0.0",
    "port": 8700,
    # a doua barieră după firewall: orice altă adresă primește 403 înainte de orice altceva
    "allowed_networks": ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fe80::/10"],
    "name": "dosare.esurvey.ro",      # numele din rețeaua locală (înregistrare A în ClouDNS → IP-ul serverului)
    "tls": True,
    "cert_file": "data/cert.pem",
    "key_file": "data/key.pem",
    "secure_cookies": True,
    "session_minutes": 120,
    "session_max_hours": 12,
    # În birou ajunge parola; din internet se cer mereu parola și codul 2FA (vezi auth.check_login_external).
    # Cu True, cei care au 2FA activat îl folosesc și în birou, iar administratorii sunt obligați să-l activeze.
    "twofa": False,
    "max_login_failures": 5,
    "lockout_minutes": 15,
    "account_max_failures": 10,
    "account_window_minutes": 30,
    "account_lock_minutes": 30,
}

_lock = threading.Lock()


def _read_json(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def read_bytes(path: Path) -> bytes:
    """Citire sub același lacăt ca scrierile, ca să nu prindă (și pe Windows să nu încurce) o înlocuire de fișier."""
    with _lock:
        return path.read_bytes()


def _write_json(path: Path, data, ascii_only: bool = False):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=ascii_only, indent=2)
    for i in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:          # pe Windows, cât timp altcineva (Server Manager) citește fișierul
            if i == 9:
                raise
            time.sleep(0.1)


def load_config() -> dict:
    from . import secretbox
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(secretbox.config_from_disk(_read_json(CONFIG_FILE, {})))
    return cfg


def save_config(cfg: dict):
    from . import secretbox
    with _lock:
        # doar ASCII (\u0219): instalare.ps1 citește fișierul cu PowerShell 5.1, care ar strica diacriticele la actualizare
        _write_json(CONFIG_FILE, secretbox.config_for_disk(cfg), ascii_only=True)


def read_json(path: Path, default):
    with _lock:
        return _read_json(path, default)


def write_json(path: Path, data):
    with _lock:
        _write_json(path, data)


def update_json(path: Path, default, fn):
    """Citește, modifică și scrie un fișier JSON sub același lacăt."""
    with _lock:
        data = _read_json(path, default)
        res = fn(data)
        out = data if res is None else res
        _write_json(path, out)
        return out


CONFIG = load_config()


def resolve_path(p: str) -> Path:
    path = Path(p)
    if path.is_absolute():
        return path
    if path.parts and path.parts[0] == "data":      # „data/...” = dosarul de date (care poate fi mutat)
        return DATA_DIR.joinpath(*path.parts[1:])
    return BASE_DIR / path
