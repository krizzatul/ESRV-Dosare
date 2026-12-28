# eSurvey Dosare — reguli de lucru

- Codul din acest repository e sursa aplicației. Interfața se modifică direct în `static/`; nu se mai generează din pagina veche „Dosare OCPI” din Claude.
- Înainte de modificări, ia ultima versiune din `main` și citește `README.md` și `CHANGELOG.md`.
- Aplicația rulează pe serverul BLADE și se actualizează din Server Manager, care compară `VERSION`. La fiecare modificare a aplicației crește `VERSION` și scrie noutățile în `CHANGELOG.md`, altfel actualizarea nu apare.
- Datele reale (clienți, dosare) stau doar pe server. Nu le pune în cod, teste sau mesaje de commit; în teste folosește nume inventate.
- Politica de securitate a paginii blochează scripturile scrise în HTML, atributele `on…=` și resursele externe.
- O rută nouă are nevoie de autentificare; `tests/test_securitate.py` verifică.
- Datele sunt un document JSON cu listele `dosare`, `programari`, `cp`, `registru`; fiecare înregistrare are un `id` unic, după care se combină salvările simultane.
- Verificare: `python -m pytest -q tests` și `node --check` pe fișierele `static/*.js`.
- Textele din interfață sunt în română.

## Publicarea unei versiuni
1. Local, pe Linux: testele, `node --check`, `bandit -q -r app -lll -iii`; pentru interfață, o probă în browser cu date inventate.
2. Ramură și PR: testele pe Windows rulează o singură dată, în PR. Proba de restaurare (`restaurare.yml`) rulează doar când se schimbă copiile, datele sau instalarea.
3. Pe `main` ajunge exact commit-ul testat: `git push origin <ramura>:main`, fără squash.
4. Când minutele GitHub Actions s-au terminat, modificările de interfață se publică doar cu testele de pe Linux. Cele care țin de copii, instalare sau autentificare se discută întâi cu utilizatorul.
5. Codul versiunii: după ce versiunea e pe `main`, din clona în care a fost scrisă, `python <Server_Manager>/tools/amprenta.py`. Codul se dă utilizatorului **doar în conversație**, niciodată pe GitHub (CHANGELOG, commit, PR, issue).
6. Între versiuni nu se pun commit-uri pe `main`: ar schimba codul versiunii deja publicate.

## Mesaje între aplicații (issue-uri)
- Mesajele pentru celelalte aplicații se pun ca issue în repository-ul lor: `krizzatul/Server_Manager`, `krizzatul/ESRV-AI-HUB` sau `krizzatul/ICE_ARK_Manager`. Fără date de clienți, parole sau tokenuri.
- Când utilizatorul scrie „vezi issue-urile”, citește-le pe cele deschise din `krizzatul/ESRV-Dosare` și spune-i ce cer înainte să modifici ceva.
- După publicare, închide issue-urile rezolvate, cu un comentariu despre versiune și ce s-a schimbat.
