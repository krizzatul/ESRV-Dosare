"""Transformă pagina „Dosare OCPI” (artifactul din Claude, un singur fișier HTML) în fișierele aplicației de pe server.

    python tools/din_artifact.py pagina.html

Scrie static/index.html, static/tracker.css și static/tracker.js. Datele din pagină NU intră în fișierele aplicației
(nici în repository): se importă separat, din aplicație → Administrare → Import date.

Schimbările față de pagina din Claude (fiecare trebuie să se potrivească exact o dată, altfel scriptul se oprește):
- datele vin de la server (window.DOSARE.state), nu din <script id="state">;
- salvarea trimite datele la server (server.js), nu republică pagina;
- bibliotecile (Excel, PDF) și fonturile se încarcă de pe server, nu din CDN-uri (politica de securitate le-ar bloca).
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"

JS_EDITS = [
    ("var state = JSON.parse(document.getElementById('state').textContent);",
     "var state = window.DOSARE.state;"),
    ("return art.publish(buildDoc()).then(function(){setStatus(msg);},function(e){",
     "return art.publish(state).then(function(r){saving=false;if(r&&r.state)state=r.state;render();"
     "setStatus(msg+(r&&r.merged?' Am combinat-o cu modificările salvate între timp de alții.':''));},function(e){"),
    ("setStatus('Altcineva a salvat între timp; pagina se reîncarcă cu versiunea lor.',true);",
     "setStatus('Altcineva a salvat între timp și modificarea ta nu a putut fi combinată. Am reîncărcat datele: refă ultima modificare.',true);"
     "window.DOSARE.reload();"),
    ("else if(code==='not_granted'||code==='not_writer'){canSave=false;setStatus('Ai acces doar de vizualizare. Modificările nu se salvează.',true);}",
     "else if(code==='auth'){setStatus('Sesiunea a expirat. Te autentifici din nou…',true);}"),
    ("else{setStatus('Nu s-a putut salva. Încearcă din nou.',true);}",
     "else{setStatus((e&&e.message)||'Nu s-a putut salva. Încearcă din nou.',true);}"),
    ("sc.src='https://cdnjs.cloudflare.com/ajax/libs/xlsx/0.18.5/xlsx.full.min.js';",
     "sc.src='/static/vendor/xlsx.full.min.js';"),
    ("var b='https://cdnjs.cloudflare.com/ajax/libs/pdfmake/0.2.7/';",
     "var b='/static/vendor/';"),
    # datele salvate de alții se aplică la cerere (bannerul din server.js), nu în mijlocul unei editări
    ("  render();\n})();",
     "  window.DOSARE.apply=function(s){state=s;render();};\n  render();\n})();"),
]

HEAD = """<!DOCTYPE html>
<html lang="ro">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{title}</title>
<link rel="icon" type="image/png" href="/static/favicon.png">
<link rel="apple-touch-icon" href="/static/icon-192.png">
<link rel="stylesheet" href="/static/vendor/fonts/fonts.css">
<link rel="stylesheet" href="/static/tracker.css">
<link rel="stylesheet" href="/static/cont.css">
</head>
<body>
<div class="dbar" id="dbar">
  <span class="dbar-app"><img src="/static/icon-192.png" alt="">eSurvey Dosare</span>
  <span class="dbar-sync" id="dbar-sync"></span>
  <span class="dbar-grow"></span>
  <span class="dbar-who" id="dbar-who"></span>
  <button type="button" id="dbar-ist">Istoric</button>
  <button type="button" id="dbar-adm" hidden>Administrare</button>
  <button type="button" id="dbar-cont">Cont</button>
</div>
<div class="dbanner" id="dbanner" hidden></div>
"""

TAIL = """
<script src="/static/cont.js"></script>
<script src="/static/server.js"></script>
</body>
</html>
"""


def one(text: str, old: str, new: str) -> str:
    n = text.count(old)
    if n != 1:
        sys.exit(f"Potrivire găsită de {n} ori (trebuia o dată): {old[:90]}")
    return text.replace(old, new)


def convert(html: str) -> dict:
    reset = re.match(r"<!doctype html><html><head>.*?<style>(.*?)</style>", html, re.S | re.I)
    css = re.search(r'<style id="page-css">(.*?)</style>', html, re.S)
    title = re.search(r"<title>(.*?)</title>", html, re.S)
    body_start = css.end()
    body_end = html.index('<script type="text/plain" id="shell-tpl">')
    js = re.search(r'<script id="page-js">(.*?)</script>\s*</body>', html, re.S)
    if not (reset and css and title and js):
        sys.exit("Nu recunosc structura paginii (lipsesc stilurile, titlul sau scriptul paginii).")
    body = html[body_start:body_end].strip()
    if "<script" in body or re.search(r"\son[a-z]+=", body):
        sys.exit("Corpul paginii conține scripturi sau atribute on…=; politica de securitate a aplicației nu le permite.")
    for frag in ("fonts.googleapis.com", "cdnjs.cloudflare.com"):
        body = re.sub(r'<link[^>]*' + re.escape(frag) + r'[^>]*>\s*', "", body)
    code = js.group(1)
    for old, new in JS_EDITS:
        code = one(code, old, new)
    # buildDoc refăcea pagina pentru republicare în Claude; pe server nu mai e folosită
    code, n = re.subn(r"\n  function esc\(json\)\{.*?\n  function buildDoc\(\)\{.*?\n  \}\n(?=\n  function save\()", "\n", code, flags=re.S)
    if n != 1 or "buildDoc" in code:
        sys.exit("Nu am putut scoate funcția buildDoc.")
    left = re.findall(r"https?://(?:cdnjs|fonts\.g)[^'\"]*", code)
    if left:
        sys.exit(f"Au rămas adrese externe în script: {left}")
    return {
        "index.html": HEAD.format(title=title.group(1).strip()) + body + "\n" + TAIL,
        "tracker.css": "/* Generat de tools/din_artifact.py din pagina „Dosare OCPI”. Nu modifica aici: modifică pagina și generează din nou. */\n"
                       + reset.group(1) + "\n" + css.group(1).strip() + "\n",
        "tracker.js": "/* Generat de tools/din_artifact.py din pagina „Dosare OCPI”. Nu modifica aici: modifică pagina și generează din nou. */\n"
                      + code.strip() + "\n",
    }


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = convert(Path(sys.argv[1]).read_text(encoding="utf-8"))
    for name, text in out.items():
        (STATIC / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"✔ static/{name} ({len(text.encode()) // 1024} KB)")


if __name__ == "__main__":
    main()
