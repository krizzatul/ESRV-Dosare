import os
import sys
import tempfile

import pyotp
import pytest

# datele testelor stau într-un dosar temporar, niciodată în data/ al instalării
os.environ["DOSARE_DATA_DIR"] = tempfile.mkdtemp(prefix="dosare-test-")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient  # noqa: E402

from app import auth, main, store  # noqa: E402
from app.config import CONFIG, CONFIG_FILE, USERS_FILE  # noqa: E402

ADMIN_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
USER_SECRET = "KRSXG5CTMVRXEZLUKRSXG5CTMVRXEZLU"
PASSWORD = "Parola-Test-12345"


@pytest.fixture(autouse=True)
def _twofa_pornit():
    """Testele de securitate verifică 2FA pornit; testele pentru 2FA oprit îl opresc explicit."""
    old = CONFIG.get("twofa")
    CONFIG["twofa"] = True
    yield
    CONFIG["twofa"] = old


def _reset():
    auth._sessions.clear(); auth._failures.clear(); auth._user_failures.clear()
    auth._code_fails.clear(); auth._used_codes.clear()
    USERS_FILE.unlink(missing_ok=True)


@pytest.fixture
def users():
    saved = dict(CONFIG)
    _reset()
    auth.set_user("sef", PASSWORD, ADMIN_SECRET, "admin", "Șef birou")
    auth.set_user("ana", PASSWORD, USER_SECRET, "utilizator", "Ana")
    yield
    _reset()
    CONFIG.clear(); CONFIG.update(saved)
    CONFIG_FILE.unlink(missing_ok=True)


def _client(user: str, secret: str):
    token = auth.create_session(user, "127.0.0.1", "pytest")
    c = TestClient(main.app, base_url="https://127.0.0.1", client=("192.168.50.20", 50000), raise_server_exceptions=False,
                   headers={"X-Dosare-Request": "1"}, cookies={auth.SESSION_COOKIE: token})
    c.token = token
    c.code = lambda: pyotp.TOTP(secret).now()
    return c


@pytest.fixture
def admin(users):
    return _client("sef", ADMIN_SECRET)


@pytest.fixture
def user(users):
    return _client("ana", USER_SECRET)


@pytest.fixture
def anon():
    return TestClient(main.app, base_url="https://127.0.0.1", client=("192.168.50.20", 50000), raise_server_exceptions=False)


@pytest.fixture
def fresh_db():
    """Bază de date goală pentru fiecare test care o folosește."""
    from app.config import DB_FILE
    for suf in ("", "-wal", "-shm"):
        DB_FILE.with_name(DB_FILE.name + suf).unlink(missing_ok=True)
    store._cache.update(rev=None, state=None)
    yield
    store._cache.update(rev=None, state=None)
