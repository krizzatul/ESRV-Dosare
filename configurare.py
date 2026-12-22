"""Configurare inițială eSurvey Dosare: primul administrator + 2FA, certificat HTTPS, fișier de configurare.

Rulează:  python configurare.py               (prima dată sau pentru a adăuga / reseta un administrator)
          python configurare.py --cert        (doar regenerează certificatul)
          python configurare.py --fara-cont   (la reinstalare: nu cere cont nou dacă există deja unul)
          python configurare.py --admin NUME  (fără întrebări, din instalarea pornită din Server Manager: parola vine
                                               din variabila DOSARE_ADMIN_PASSWORD; 2FA se configurează la prima autentificare)
"""
import getpass
import os
import sys

import pyotp

from app.auth import MIN_PASSWORD, check_new_password, check_username, get_users, new_totp, set_user
from app.config import CONFIG, CONFIG_FILE, save_config


def make_cert():
    """Certificatul HTTPS: CA-ul intern al firmei + certificatul serverului pentru numele aplicației."""
    from app import tlscert
    crt, _ = tlscert.ensure()
    print(f"✔ Certificat HTTPS pentru {CONFIG['name']} emis de CA-ul firmei ({crt}).")
    print(f"  Instalează o dată pe fiecare calculator certificatul firmei: {tlscert.CA_CRT} (sau /ca.crt din pagina de autentificare).")


def make_user():
    users = get_users()
    if users:
        print("Conturi existente:", ", ".join(f"{u} ({v.get('role', 'utilizator')})" for u, v in users.items()))
        print("Contul creat aici va fi administrator; restul conturilor le adaugi din Dosare → Administrare.")
    while True:
        try:
            username = check_username(input("Nume utilizator administrator [admin]: ").strip() or "admin")
            break
        except ValueError as e:
            print(" ", e)
    name = input("Nume afișat (opțional): ").strip()
    while True:
        pw = getpass.getpass(f"Parolă (minim {MIN_PASSWORD} caractere): ")
        if len(pw) < MIN_PASSWORD:
            print("  Prea scurtă.")
            continue
        if pw != getpass.getpass("Repetă parola: "):
            print("  Parolele nu coincid.")
            continue
        break
    secret, uri = new_totp(username)
    print("\nScanează codul QR cu Google Authenticator / Microsoft Authenticator:\n")
    try:
        import qrcode
        qr = qrcode.QRCode(border=1)
        qr.add_data(uri)
        qr.print_ascii(invert=True)
    except Exception:
        pass
    print(f"Sau introdu manual cheia: {secret}\n")
    while True:
        code = input("Introdu codul de 6 cifre din aplicație pentru verificare: ").strip().replace(" ", "")
        if pyotp.TOTP(secret).verify(code, valid_window=1):
            break
        print("  Cod greșit, mai încearcă.")
    set_user(username, pw, secret, "admin", name)
    print(f"✔ Administratorul '{username}' a fost salvat.")


def make_user_unattended(username: str):
    """Primul administrator, fără întrebări. Fără 2FA încă: aplicația îl obligă să-l configureze la prima autentificare
    (până atunci contul nu poate face nimic altceva)."""
    pw = os.environ.pop("DOSARE_ADMIN_PASSWORD", "")
    username = check_username(username)
    check_new_password(pw)
    if username.lower() in pw.lower():
        raise ValueError("Parola nu poate conține numele de utilizator.")
    if any(u.lower() == username.lower() for u in get_users()):
        print(f"✔ Administratorul '{username}' există deja; nu l-am modificat.")
        return
    set_user(username, pw, "", "admin", os.environ.pop("DOSARE_ADMIN_NAME", ""))
    print(f"✔ Administratorul '{username}' a fost creat; 2FA se configurează la prima autentificare.")


def main():
    if not CONFIG_FILE.exists():
        save_config(CONFIG)
        print(f"✔ Configurare creată: {CONFIG_FILE}")
    if "--cert" in sys.argv:
        make_cert()
        return
    if CONFIG["tls"]:
        make_cert()
    if "--admin" in sys.argv:
        try:
            make_user_unattended(sys.argv[sys.argv.index("--admin") + 1])
        except (IndexError, ValueError) as e:
            print(f"Eroare: {e}")
            sys.exit(1)
        return
    if "--fara-cont" in sys.argv and get_users():
        return
    make_user()
    print("\nGata. Pornește aplicația cu:  python -m app.main")


if __name__ == "__main__":
    main()
