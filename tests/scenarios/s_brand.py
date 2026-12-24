"""Logo, Symbole und Manifest: ohne Passwort erreichbar, richtige Dateien/Groessen, eingebunden in allen Seiten."""
import base64
import json
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import check, finish  # noqa: E402

common.setup()
import webui as w  # noqa: E402

c = w.app.test_client()
AUTH = {"Authorization": "Basic " + base64.b64encode(b"x:geheim").decode()}
w.PASSWORD = "geheim"


def png_info(path: Path):
    d = path.read_bytes()
    assert d[:8] == b"\x89PNG\r\n\x1a\n"
    width, height, depth, ctype = struct.unpack(">IIBB", d[16:26])
    return width, height, ctype


# --- ohne Passwort: nur Logo/Symbole/Manifest
for p in ("/", "/stimmen", "/aussprache", "/nicht-vorlesen"):
    check(c.get(p).status_code == 401, f"{p} verlangt weiterhin das Passwort")
for p, mt in (("/brand/logo.svg", "image/svg+xml"), ("/brand/logo-horizontal.svg", "image/svg+xml"),
              ("/brand/icon-192.png", "image/png"), ("/manifest.webmanifest", "application/manifest+json"),
              ("/apple-touch-icon.png", "image/png"), ("/apple-touch-icon-precomposed.png", "image/png"),
              ("/favicon.ico", "image/x-icon")):
    r = c.get(p)
    check(r.status_code == 200 and r.mimetype == mt and len(r.data) > 100, f"{p} ohne Passwort erreichbar ({r.mimetype})")
    r.close()
for p in ("/brand/webui.py", "/brand/nicht-da.png", "/brand/..%2Fwebui.py", "/brand/manifest.json"):
    check(c.get(p).status_code in (404, 400), f"{p} liefert nichts")
check(c.post("/brand/logo.svg").status_code in (405, 401), "nur Lesen erlaubt")

# --- Dateien: Groessen, deckendes iPhone-Symbol, Umrisse statt Text
A = w.ASSET_DIR
for name, size in (("apple-touch-icon.png", 180), ("icon-192.png", 192), ("icon-512.png", 512), ("icon-maskable-512.png", 512)):
    wd, ht, ct = png_info(A / name)
    check((wd, ht) == (size, size) and ct == 2, f"{name}: {wd}x{ht}, deckend (Farbtyp {ct})")
wd, ht, _ = png_info(A / "social-preview.png")
check((wd, ht) == (1280, 640), "Vorschaubild fuer GitHub: 1280 x 640")
for name in [n for n in w.BRAND_FILES if n.endswith(".svg")]:
    root = ET.parse(A / name).getroot()
    tags = {e.tag.split("}")[-1] for e in root.iter()}
    check("text" not in tags and "path" in tags and root.get("viewBox"), f"{name}: Umrisse statt Text, viewBox vorhanden")
check("Doc2AudIO" in (A / "logo.svg").read_text(encoding="utf-8"), "Logo traegt den Titel Doc2AudIO")

# --- Manifest
m = json.loads(c.get("/manifest.webmanifest").data)
check(m["name"] == "Doc2AudIO" and m["short_name"] == "Doc2AudIO" and m["start_url"] == "/" and m["display"] == "standalone",
      "Manifest: Name, Startseite, Anzeige")
for ic in m["icons"]:
    fn = ic["src"].replace("/brand/", "")
    ok = fn in w.BRAND_FILES and (A / fn).is_file()
    if ok and fn.endswith(".png"):
        wd, ht, _ = png_info(A / fn)
        ok = ic["sizes"] == f"{wd}x{ht}"
    check(ok, f"Manifest-Symbol {ic['src']} ({ic['sizes']}, {ic.get('purpose')}) passt zur Datei")
check(any(i.get("purpose") == "maskable" for i in m["icons"]) and any(i["sizes"] == "512x512" for i in m["icons"]),
      "Manifest hat ein 512er und ein maskierbares Symbol")

# --- in allen Seiten eingebunden
for p in ("/", "/stimmen", "/aussprache", "/nicht-vorlesen", "/alt"):
    html = c.get(p, headers=AUTH).get_data(as_text=True)
    check('rel="manifest"' in html and 'rel="apple-touch-icon"' in html and 'name="theme-color"' in html
          and "/brand/logo-horizontal.svg" in html and 'content="Doc2AudIO"' in html,
          f"{p}: Manifest, Symbole und Logo eingebunden")
w.PASSWORD = None
finish()
