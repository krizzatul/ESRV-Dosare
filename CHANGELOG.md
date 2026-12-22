# Noutăți eSurvey Dosare

## 1.0.0 — tracker-ul pe serverul BLADE
- Pagina **Dosare OCPI** din Claude devine aplicație pe serverul firmei, cu toate cele patru taburi: Dosare OCPI, Programare lucrări, Evidență Lucrări și Numere CP, RGI. Funcționează la fel ca înainte: import din eTerra, Export Excel, PDF cu actele necesare, Verifică online.
- **Conturi** pentru fiecare om din birou, cu parolă. Din afara biroului se intră cu parolă și cod 2FA.
- **Lucrul în paralel:** dacă doi oameni salvează în același timp, modificările se combină pe înregistrări și nu se pierde nimic. Când altcineva salvează, apare un anunț cu buton de actualizare.
- **Istoric:** fiecare salvare devine o versiune, cu cine a salvat și ce s-a schimbat. Administratorii pot descărca sau restaura orice versiune.
- **Copii zilnice** în `data\copii` (ultimele 60 de zile), incluse și în copia de siguranță din Server Manager.
- **Import** al paginii vechi salvate din Claude: Administrare → Import date.
