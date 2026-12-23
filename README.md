# eSurvey Dosare

Tracker-ul firmei **eSurvey GeoControl SRL** pentru dosarele OCPI, programarea lucrărilor, evidența lucrărilor și
numerele CP, și registrul de intrări-ieșiri (RGI). Rulează pe serverul BLADE, alături de Server Manager și eSurvey AI Hub.

| Aplicație | Rol |
|---|---|
| **Server Manager** (portul 8443) | Infrastructura: instalează, actualizează, supraveghează și pune online aplicațiile; backup |
| **eSurvey AI Hub** (portul 8600) | Asistentul AI al firmei |
| **eSurvey Dosare** (portul 8700) | Dosare OCPI · Programare lucrări · Evidență lucrări și numere CP · RGI |

## Instalare pe BLADE

Cel mai simplu: **Server Manager → Aplicații → eSurvey Dosare → Instalează**. Panoul descarcă codul din acest repository,
rulează `instalare.ps1` și creează primul administrator.

Manual:

1. Pune codul pe server în `C:\eSurveyDosare`:
   ```powershell
   git clone https://github.com/krizzatul/ESRV-DOSARE.git C:\eSurveyDosare
   ```
2. Din **PowerShell ca Administrator**, în acel dosar:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\instalare.ps1
   ```
   Scriptul instalează pachetele Python (versiuni fixe, verificate după hash), creează contul de administrator, face
   certificatul HTTPS (preia CA-ul firmei de la eSurvey AI Hub, dacă există), deschide portul 8700 **doar pentru rețeaua
   locală** și setează pornirea automată la boot (sarcina Windows `eSurveyDosare`, sub contul LOCAL SERVICE).
3. În ClouDNS: înregistrare `A` `dosare` → IP-ul local al serverului (192.168.50.101). Apoi
   `https://dosare.esurvey.ro:8700` din birou.
4. **Datele:** în aplicație, **Administrare → Import date** și alegi pagina *Dosare OCPI* salvată din Claude (fișierul
   .html). Toate dosarele, programările, evidența lucrărilor și RGI-ul trec pe server.

**Din afara biroului:** Server Manager → Aplicații → eSurvey Dosare → Acces din internet (prin Caddy, pe portul public
al panoului, cu certificat Let's Encrypt). Din internet intră doar conturile cu 2FA activat. Portul 8700 nu se
redirecționează în router.

## Date

- `data\dosare.db` (SQLite): toate versiunile datelor. Fiecare salvare din pagină e o versiune nouă; după 14 zile
  rămâne câte una pe zi. Se restaurează din Administrare → **Istoric**.
- **Copii de siguranță** (Administrare → Copii de siguranță, `app/copii.py` și `app/arhiva.py`): dosarul, orele, zilele,
  parola și numărul de copii le alege administratorul. Un fișier `.esdos` are tot dosarul `data` (baza copiată cu funcția
  de backup a SQLite, conturile, setările, jurnalul, certificatele), criptat cu parola (scrypt + AES-256-GCM). Secretele
  DPAPI sunt decriptate în arhivă și criptate din nou la restaurare. Aplicația rulează ca LOCAL SERVICE: dosarul trebuie
  să fie pe un disc al serverului, nu în rețea.
- **Pentru Server Manager** (doar citire): `data\backup_history.json` e o listă, cea mai nouă prima, cu `id`, `kind`
  (`copie`/`restaurare`), `status` (`running`/`ok`/`error`), `time` (ISO, ora locală), `ts` (secunde Unix), `error`, `file`,
  `size` (octeți), `trigger` (`program`/`manual`), `slot` (ora programată) și `tries`. Programul e în `data\config.json` →
  `backup`: `enabled`, `time` (prima oră), `times`, `days` (0 = luni), `dest`, `keep`, `changed` (secunde Unix).
  Un eșec se reia la 15 minute până reușește.
- **După reinstalarea Windows-ului:** instalezi aplicația, creezi un administrator temporar, apoi Administrare → Copii de
  siguranță → Restaurează dintr-o copie. Portul rămâne cel al instalării noi; accesul din internet îl reactivează Server
  Manager. Proba rulează la fiecare modificare, pe două calculatoare Windows (`tools/proba_windows.py`).
- Server Manager include datele aplicației în copia de siguranță criptată (Backup → Copia setărilor).
- Salvările simultane se combină pe înregistrări (după `id`): fiecare păstrează ce a schimbat; aceeași înregistrare
  schimbată de doi oameni o ia pe cea salvată ultima; o înregistrare ștearsă de unul și modificată de altul rămâne.

## Pagina

Codul din acest repository e sursa aplicației; interfața se modifică direct în fișierele din `static`:

| Fișier | Rol |
|---|---|
| `index.html`, `tracker.js`, `tracker.css` | cele patru taburi |
| `server.js` | citirea și salvarea datelor pe server, anunțul „a salvat altcineva” |
| `cont.js`, `cont.css` | contul, 2FA, istoricul, administrarea |
| `vendor/` | bibliotecile Excel/PDF și fonturile (nimic din CDN-uri) |

Pagina veche „Dosare OCPI” din Claude a fost punctul de plecare al versiunii 1.0.0 și nu mai e folosită la
dezvoltare. Datele din ea se pot încă importa: Administrare → Import date.

## Securitate

- Acces doar din rețeaua locală: firewall `LocalSubnet` **și** verificarea adresei în aplicație, la fiecare cerere.
  Din internet doar prin Caddy (127.0.0.1), pe numele ales în Server Manager, cu parolă și cod 2FA.
- Conturi proprii: parolă scrypt (minim 12 caractere), roluri *administrator* și *utilizator*, blocare IP după 5
  încercări greșite și blocare de cont după 10. Acțiunile asupra conturilor, importul și restaurarea cer confirmare
  (cod 2FA când 2FA e pornit sau din internet).
- Cookie HttpOnly / Secure / SameSite=Strict, protecție CSRF, antete stricte (CSP fără scripturi externe sau în pagină).
- Secretele 2FA sunt criptate pe disc cu DPAPI; dosarul `data` e accesibil doar pentru serviciu, SYSTEM și Administratori.
- `tests/test_securitate.py` pică dacă apare o rută nouă fără autentificare.

## Dezvoltare

```powershell
python -m pytest -q tests      # testele folosesc un dosar de date temporar
python -m app.main             # pornire manuală
```

Bibliotecile din `static/vendor`: SheetJS (xlsx 0.18.5, Apache-2.0), pdfmake 0.2.7 (MIT), fonturile IBM Plex și Liberation Serif (OFL).
