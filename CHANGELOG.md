# Noutăți eSurvey Dosare

## 1.7.0 — „Vizualizare” la Programare lucrări
- Fiecare lucrare programată are butonul **Vizualizare**: datele lucrării, banii, actele necesare și legăturile cu Evidență lucrări, RGI și Dosare OCPI, cu butoane care le deschid.

## 1.6.3 — exemple inventate în formulare
- Exemplele din câmpurile „Nr. cerere” și adresă sunt inventate. Modul de lucru nu se schimbă.
- Reguli noi pentru repository-ul public: fără date reale și fără instrucțiuni primite de la alte conturi.

## 1.6.2 — codul versiunii
- De la această versiune, fiecare actualizare are un cod, primit în conversația cu Claude, pe care îl scrii în Server Manager la „Actualizează”. Panoul instalează doar dacă fișierele se potrivesc cu el.
- În aplicație nu se schimbă nimic. Testele de pe GitHub rulează mai rar, ca să ajungă minutele gratuite.

## 1.6.1 — redepunerea trece prin Programare lucrări
- **Redepune** pune lucrarea în **Programare lucrări**, la „Neprogramate”, cu datele dosarului respins și fără nr. CP și FOLDER; acestea se atribuie când te apuci de ea. Prețul și avansul rămân de completat.
- Dosarul vechi trece la Finalizate, marcat **Respins**. Lucrarea nouă, apoi dosarul ei, arată după ce cerere a fost redepusă.

## 1.6.0 — redepunerea dosarelor respinse
- La dosarele soluționate, butonul **Redepune** creează un dosar nou cu datele celui respins (client, UAT, obiect, adresă) și îi alocă următorul nr. CP și următorul nr. FOLDER. Numerele se văd înainte de confirmare.
- Dosarul nou așteaptă numărul cererii la **Înregistrează** sau îl primește la importul din eTerra. Cel vechi trece la Finalizate, marcat **Respins**.
- Pentru un dosar respins mutat deja la Finalizate, redepunerea e în **Vizualizare**.

## 1.5.1 — statistici pe stare
- În **Statistici**, la Programare lucrări, apeși pe o stare (Active, De preluat, Restante, În lucru, În așteptare acte client, Urgente, Finalizate), iar sumele și graficele se calculează doar pentru lucrările ei. **Toate** revine la tot.

## 1.5.0 — Programare lucrări: statistici, bifa „Încasat integral” și ordinea listei
- Butonul **Statistici**, pentru lucrările programate: câte sunt și în ce stare, valoarea, suma încasată și cea de încasat, plus grafice pe luni, tip, UAT și clienți. Anul e cel al primirii.
- La lucrările finalizate care au un rest de plată, bifa **Încasat integral** arată că ai primit toată suma. Totalurile țin cont de ea. Lucrările finalizate înainte apar ca neîncasate până le bifezi.
- Lucrările **În așteptare acte client** sunt ultimele, după cele neprogramate, iar în calendar apar separat.
- Butonul **Resetează** golește formularul „Adaugă lucrare de preluat”.

## 1.4.7 — culorile noi la autentificare
- Pagina de autentificare e albastru-închis, cu butonul și conturul câmpului activ albastre, ca în celelalte aplicații. Verificarea parolei și a codului nu s-a schimbat.

## 1.4.6 — autentificarea nu spune ce e greșit nici în birou
- Când 2FA e pornit și în birou, câmpul pentru cod se vede de la început, iar un cod lipsă dă același mesaj ca o parolă greșită. Conturile fără 2FA îl lasă gol.
- Când 2FA e oprit în birou, mesajul e „Utilizator sau parolă greșită.”
- Jurnalul arată separat „cod 2FA greșit sau lipsă, după o parolă corectă”: cineva știe parola acelui cont.

## 1.4.5 — pagina de autentificare în stilul comun
- Pagina de autentificare arată ca în celelalte aplicații: doar pictograma, numele și câmpurile, cu buton care arată parola.
- Utilizatorul, parola și codul 2FA rămân pe aceeași pagină. Din internet, codul se cere tot de la început, ca nimeni să nu afle de afară că a nimerit parola.
- Linkul către certificatul firmei s-a mutat la **Cont** (apare doar în birou).

## 1.4.4 — pictogramă nouă
- Pictograma are stilul comun al aplicațiilor eSurvey: în browser, în bara de sus, la autentificare și pe desktop.
- Instalată din Chrome, aplicația se numește **eSurvey Dosare**. O scurtătură creată înainte își poate păstra numele și pictograma vechi; se șterge și se creează din nou.

## 1.4.3 — adresa publică fără port
- La **Cont**, adresa din internet se arată fără `:443` când Server Manager (de la 1.55.0) publică aplicația pe portul obișnuit: `https://ocpi.esurvey.ro`. Pentru alt port rămâne ca înainte.

## 1.4.2 — ștergerea unui răspuns la referat
- În formularul **Răspuns referat**, un răspuns salvat din greșeală se poate șterge, cu confirmare. Dosarul și celelalte răspunsuri rămân.

## 1.4.1 — lucrări și în alte județe
- **Răspuns referat** are acum și oficiul: județul se ia din lucrarea legată sau după UAT (de obicei Constanța) și se poate schimba. Birourile se aleg din lista județului; dacă unul lipsește, se poate scrie.
- **Verifică online** și Vizualizare arată județul dosarului, nu mereu Constanța.

## 1.4.0 — răspunsul la referatul de completare
- **Răspuns referat**, în Dosare OCPI: butonul apare la dosarele cu „Necesită completări”; la celelalte e în Vizualizare. Scrii data referatului și actele cerute, cu numărul de pagini, iar aplicația face PDF-ul după șablonul firmei: oficiul, biroul, numărul și data cererii se completează singure.
- O listă lipită din referat se împarte singură pe rânduri. Documentele folosite apar apoi ca sugestii.
- Răspunsurile rămân la dosar și se pot reface; un dosar poate avea mai multe referate.

## 1.3.2 — butoane de aceeași culoare
- În Dosare OCPI, butoanele **Soluționat** și **Mută la finalizate** au aceeași culoare cu celelalte.

## 1.3.1 — starea copiilor pentru Server Manager
- Istoricul copiilor și al restaurărilor (ultimele 200) se scrie în `data\backup_history.json`, iar programul are în `config.json` și câmpurile `time` și `changed`, ca la AI Hub. Server Manager le citește pentru alerte. Copiile se fac la fel ca înainte.

## 1.3.0 — copia de siguranță cuprinde toată aplicația
- **Conținut complet:** fiecare copie (`.esdos`) are datele cu tot istoricul lor, conturile cu 2FA, setările, jurnalul și certificatele.
- **Criptată cu parola ta**, aleasă la Administrare → Copii de siguranță. Fără parolă, copia nu se poate deschide.
- **Restaurare din aplicație**, și pe un Windows reinstalat: Administrare → Copii de siguranță → Restaurează dintr-o copie. Vezi întâi ce conține. Datele de acum se păstrează în `data\inainte_de_restaurare` (ultimele 3 restaurări), iar dacă ceva nu reușește, se revine la ele.
- **Avertismente** pentru administratori când o copie nu reușește, întârzie peste 30 de minute, copiile sunt oprite sau nu au parolă. Avertismentul „același disc” vede acum și două partiții ale aceluiași disc.
- Până alegi parola, programul vechi continuă cu copii necriptate, cu avertisment. După prima copie criptată, cele vechi se pot șterge dintr-un buton.
- Un dosar de copii cu diacritice în nume nu se mai strică la actualizarea aplicației.

## 1.2.0 — cereri depuse pe alt nume decât al clientului
- **Înregistrează:** dacă dosarul a venit deja din eTerra pe alt nume (de exemplu firma proprietară), îl alegi din listă și cele două se unesc. Rămâne clientul tău, cu programarea, adresa și nr. CP legate, iar sub el apare „Cerere pe numele: …”. La fel se întâmplă dacă scrii un număr care există deja în listă.
- **Import eTerra:** pentru dosarele noi din același UAT și de același tip cu o lucrare depusă și neînregistrată, importul întreabă dacă e acea lucrare, chiar dacă numele diferă.
- Căutarea, Vizualizare și Export Excel includ titularul cererii.

## 1.1.3 — un singur loc pentru backup
- Copiile zilnice din `data\copii`, aflate pe același disc cu datele, nu se mai fac. Backup-ul se setează doar din Administrare → Copii de siguranță; Istoricul păstrează în continuare toate versiunile. Copiile deja făcute rămân pe disc și pot fi șterse.

## 1.1.2 — Răsfoiește la copiile de siguranță
- Administrare → Copii de siguranță: butonul **Răsfoiește…** arată discurile și dosarele serverului, ca să alegi dosarul fără să-i scrii calea. Poți da și numele unui dosar nou.

## 1.1.1 — Istoricul la Administrare
- **Istoric** s-a mutat din bara de sus în Administrare. Lista versiunilor și descărcarea tuturor datelor sunt acum doar pentru administratori.

## 1.1.0 — alegi unde și când se face copia de siguranță
- **Administrare → Copii de siguranță**: alegi dosarul de pe server (de preferat pe alt disc), una sau mai multe ore, zilele și câte copii se păstrează. Există și butonul „Fă o copie acum”.
- Fiecare copie e verificată după scriere. Dacă serverul era oprit la ora aleasă, copia se face la pornire.
- Dacă o copie nu reușește (disc scos sau plin), administratorii văd un avertisment, iar aplicația reîncearcă la 15 minute.
- **Import date** acceptă și copiile de siguranță (.json.gz), inclusiv pe cele zilnice din `data\copii`.

## 1.0.0 — tracker-ul pe serverul BLADE
- Pagina **Dosare OCPI** din Claude devine aplicație pe serverul firmei, cu toate cele patru taburi: Dosare OCPI, Programare lucrări, Evidență Lucrări și Numere CP, RGI. Funcționează la fel ca înainte: import din eTerra, Export Excel, PDF cu actele necesare, Verifică online.
- **Conturi** pentru fiecare om din birou, cu parolă. Din afara biroului se intră cu parolă și cod 2FA.
- **Lucrul în paralel:** dacă doi oameni salvează în același timp, modificările se combină pe înregistrări și nu se pierde nimic. Când altcineva salvează, apare un anunț cu buton de actualizare.
- **Istoric:** fiecare salvare devine o versiune, cu cine a salvat și ce s-a schimbat. Administratorii pot descărca sau restaura orice versiune.
- **Copii zilnice** în `data\copii` (ultimele 60 de zile), incluse și în copia de siguranță din Server Manager.
- **Import** al paginii vechi salvate din Claude: Administrare → Import date.
