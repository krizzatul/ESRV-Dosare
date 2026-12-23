"""Proba „Windows nou”, cu date inventate (GitHub Actions, două calculatoare Windows diferite):

    python tools/proba_windows.py vechi DOSAR     pe primul: date, conturi, 2FA, copie programată; pune copia în DOSAR
    python tools/proba_windows.py nou DOSAR       pe al doilea, instalat de la zero: restaurează și verifică tot

Aplicația e instalată cu instalare.ps1 și rulează sub LOCAL SERVICE; scriptul vorbește cu ea doar prin HTTPS, ca pagina.
"""
import http.cookiejar
import json
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import pyotp

URL = "https://127.0.0.1:8700"
DATA = Path("C:\\eSurveyDosare\\data")
PW, PASS = "Parola-Test-12345", "parola copiilor de proba"
DEST = "D:\\Copii Ștefan" if Path("D:\\").exists() else "C:\\Copii Ștefan"
ctx = ssl.create_default_context()
ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE


class Client:
    def __init__(self):
        self.o = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx),
                                             urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def __call__(self, path, body=None, method=None, raw=False):
        r = urllib.request.Request(URL + path, None if body is None else json.dumps(body).encode(),
                                   {"x-dosare-request": "1", "Content-Type": "application/json"}, method=method)
        try:
            with self.o.open(r, timeout=120) as x:
                b = x.read()
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{path}: {e.code} {e.read().decode()}") from None
        return b if raw else json.loads(b)


def wait():
    for _ in range(90):
        try:
            return Client()("/api/health")
        except Exception:  # noqa: BLE001
            time.sleep(1)
    raise SystemExit("aplicația nu răspunde")


def login(user):
    c = Client()
    c("/api/login", {"username": user, "password": PW})
    return c


def doc(n):
    return {"dosare": [{"id": f"d{i}", "client": f"Țăranu Ștefan {i}"} for i in range(n)], "programari": [{"id": "p1"}],
            "cp": [{"id": "c1", "cp": 7}], "registru": [{"id": "r1"}]}


def ok(cond, text):
    print(("✔ " if cond else "✘ ") + text, flush=True)
    if not cond:
        raise SystemExit(1)


def refused(fn, text):
    try:
        fn()
    except RuntimeError:
        return ok(True, text)
    ok(False, text)


def vechi(out: Path):
    print(wait())
    c = login("sef")
    c("/api/admin/users", {"action": "create", "user": "ana", "name": "Ana", "password": PW, "role": "utilizator"})
    secret = c("/api/me/2fa/begin", {"password": PW})["secret"]
    c("/api/me/2fa/confirm", {"code": pyotp.TOTP(secret).now()})
    for i in range(3):
        c("/api/state", {"base": i, "state": doc(i + 1)}, "PUT")
    at = datetime.now() + timedelta(seconds=75)
    c("/api/admin/backup", {"enabled": True, "dest": DEST, "times": [f"{at:%H:%M}"], "days": list(range(7)), "keep": 5, "passphrase": PASS})
    d = c("/api/admin/backup")
    print("discuri:", json.dumps(d["drives"]))
    ok(any(x["drive"] == "C:\\" and x["same"] for x in d["drives"]), "discul aplicației e recunoscut")
    for _ in range(40):
        if c("/api/admin/backup")["files"]:
            break
        time.sleep(5)
    d = c("/api/admin/backup")
    ok(len(d["files"]) == 1, f"copia programată la {at:%H:%M} s-a făcut singură, sub LOCAL SERVICE, în {DEST}")
    ok(d["alert"] == "", "niciun avertisment")
    h = json.loads((DATA / "backup_history.json").read_text(encoding="utf-8"))
    b = json.loads((DATA / "config.json").read_text(encoding="utf-8-sig"))["backup"]
    ok(h[0]["status"] == "ok" and h[0]["trigger"] == "program" and b["time"] == f"{at:%H:%M}" and b["changed"] > 0, "istoricul și programul pentru Server Manager")

    subprocess.run(["powershell", "-ExecutionPolicy", "Bypass", "-File", "C:\\eSurveyDosare\\instalare.ps1", "-Python", sys.executable],
                   check=True, stdout=subprocess.DEVNULL)
    time.sleep(3)
    wait()
    c = login("sef")
    d = c("/api/admin/backup")
    ok(d["dest"] == DEST and d["has_passphrase"], "după o actualizare, dosarul cu diacritice și parola copiilor au rămas")
    time.sleep(61 - datetime.now().second)               # alt minut, alt nume de fișier
    name = c("/api/admin/backup/run", {})["file"]
    disk = (DATA / "config.json").read_text(encoding="utf-8-sig") + (DATA / "users.json").read_text(encoding="utf-8")
    ok(PASS not in disk and secret not in disk and disk.count('"dpapi:') == 2, "parola copiilor și 2FA sunt criptate pe disc (DPAPI)")
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy(Path(DEST) / name, out)
    (out / "asteptat.json").write_text(json.dumps({"totp": secret, "ca": c("/ca.crt", raw=True).decode()}))


def nou(src: Path):
    print(wait())
    exp = json.loads((src / "asteptat.json").read_text())
    c = login("temporar")
    ok(c("/api/state")["rev"] == 0, "instalare nouă, fără date")
    ok(c("/ca.crt", raw=True).decode() != exp["ca"], "alt certificat decât pe primul calculator")
    body = {"dir": str(src), "name": next(src.glob("*.esdos")).name, "passphrase": PASS}
    refused(lambda: c("/api/admin/backup/verifica", {**body, "passphrase": "alta parola 123"}), "parola greșită e refuzată")
    print(c("/api/admin/backup/verifica", body))
    r = c("/api/admin/backup/restaurare", body)
    ok(Path(r["aside"], "users.json").exists(), "datele de dinainte sunt păstrate în " + r["aside"])
    time.sleep(6)
    ok(wait()["app"] == "eSurvey Dosare", "aplicația a pornit din nou singură")
    refused(lambda: login("temporar"), "contul temporar a dispărut")
    c = login("sef")
    ok(c("/api/state")["state"] == doc(3), "datele curente")
    h = c("/api/istoric")["versiuni"]
    ok([len(c(f"/api/istoric/{i}")["state"]["dosare"]) for i in (1, 2, 3)] == [1, 2, 3] and len(h) == 4, "toate versiunile din istoric")
    ok({u["user"]: u["role"] for u in c("/api/admin/users")} == {"sef": "admin", "ana": "utilizator"}, "conturile și rolurile")
    login("ana")
    ok(any(x["action"] == "cont nou" for x in c("/api/admin/audit")), "jurnalul de pe serverul vechi")
    ok(c("/ca.crt", raw=True).decode() == exp["ca"], "certificatul firmei e cel vechi: calculatoarele din birou îl recunosc")
    served = "".join(ssl.get_server_certificate(("127.0.0.1", 8700)).split())
    ok(served in "".join((DATA / "cert.pem").read_text().split()), "serverul web folosește certificatul de acum din data")
    d = c("/api/admin/backup")
    ok(d["enabled"] and d["dest"] == DEST and d["has_passphrase"], "setările copiilor")
    h = json.loads((DATA / "backup_history.json").read_text(encoding="utf-8"))
    ok([(x["kind"], x["status"]) for x in h] == [("restaurare", "ok")], "restaurarea apare în istoricul pentru Server Manager")
    c("/api/admin/backup/run", {})
    ok(c("/api/admin/backup")["alert"] == "", "copiile merg mai departe pe serverul nou")
    c("/api/me/2fa/disable", {"code": pyotp.TOTP(exp["totp"]).now()})
    ok(True, "codul 2FA de pe telefonul vechi e acceptat pe Windows-ul nou")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    {"vechi": vechi, "nou": nou}[sys.argv[1]](Path(sys.argv[2]))
