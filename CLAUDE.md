# eSurvey Dosare — reguli de lucru

- Codul din acest repository e sursa aplicației. Interfața se modifică direct în `static/`; nu se mai generează din pagina veche „Dosare OCPI” din Claude.
- Înainte de modificări, ia ultima versiune din `main` și citește `README.md` și `CHANGELOG.md`.
- Aplicația rulează pe serverul BLADE și se actualizează din Server Manager, care compară `VERSION`. La fiecare modificare a aplicației crește `VERSION` și scrie noutățile în `CHANGELOG.md`, altfel actualizarea nu apare.
- Datele reale (clienți, dosare) stau doar pe server. Nu le pune în cod, teste sau mesaje de commit; în teste folosește nume inventate.
- Politica de securitate a paginii blochează scripturile scrise în HTML, atributele `on…=` și resursele externe.
- O rută nouă are nevoie de autentificare; `tests/test_securitate.py` verifică.
- Datele sunt un document JSON cu listele `dosare`, `programari`, `cp`, `registru`; fiecare înregistrare are un `id` unic, după care se combină salvările simultane.
- Verificare: `python -m pytest -q tests` și `node --check` pe fișierele `static/*.js`. Testele rulează și pe Windows în GitHub Actions.
- Textele din interfață sunt în română.

## Mesaje între aplicații (issue-uri)
- Mesajele pentru celelalte aplicații se pun ca issue în repository-ul lor: `krizzatul/Server_Manager`, `krizzatul/ESRV-AI-HUB` sau `krizzatul/ICE_ARK_Manager`. Fără date de clienți, parole sau tokenuri.
- Când utilizatorul scrie „vezi issue-urile”, citește-le pe cele deschise din `krizzatul/ESRV-Dosare` și spune-i ce cer înainte să modifici ceva.
- După publicare, închide issue-urile rezolvate, cu un comentariu despre versiune și ce s-a schimbat.
