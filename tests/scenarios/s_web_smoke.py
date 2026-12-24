"""Weboberflaeche: Seiten, alte Browser, Fehlermeldungen, alte/kaputte Daten, Instanz-Hinweis."""
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import check, finish, upload  # noqa: E402

common.setup(DOC2AUDIO_INSTANCE="testinstanz", PORT="8791")
import webui as w  # noqa: E402

common.fake_engine(w)
c = w.app.test_client()

# --- alle Seiten antworten
for path in ("/", "/jobs", "/info", "/alt", "/alt/neu", "/alt/archiv", "/voices/status"):
    check(c.get(path).status_code == 200, "GET %s -> 200" % path)
check(c.get("/gibt-es-nicht").status_code == 404, "unbekannte Seite -> 404")

# --- Instanz-Hinweis und Version
html = c.get("/").get_data(as_text=True)
check("Instanz „testinstanz“" in html and "Port 8791" in html, "parallele Instanz ist auf der Seite gekennzeichnet")
check(w.core.__version__ in html, "Versionsnummer steht auf der Seite")

# --- alte Browser bekommen die klassische Ansicht
UA = {
    "iPod 2G (iOS 4)": "Mozilla/5.0 (iPod; U; CPU iPhone OS 4_2_1 like Mac OS X; de-de) AppleWebKit/533.17.9 Mobile/8C148 Safari/6533.18.5",
    "iPhone iOS 9": "Mozilla/5.0 (iPhone; CPU iPhone OS 9_3_5 like Mac OS X) AppleWebKit/601.1.46 Mobile/13G36",
    "IE 8": "Mozilla/4.0 (compatible; MSIE 8.0; Windows NT 6.1; Trident/4.0)",
    "Android 4": "Mozilla/5.0 (Linux; U; Android 4.1.2; de-de) AppleWebKit/534.30 Mobile Safari/534.30",
}
for name, ua in UA.items():
    r = c.get("/", headers={"User-Agent": ua})
    check(r.status_code == 302 and r.headers["Location"].endswith("/alt"), "%s -> klassische Ansicht" % name)
for name, ua in {"iPhone iOS 16": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_4 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1",
                 "Firefox": "Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0"}.items():
    check(c.get("/", headers={"User-Agent": ua}).status_code == 200, "%s bleibt auf der normalen Seite" % name)
check(c.get("/?full=1", headers={"User-Agent": UA["iPod 2G (iOS 4)"]}).status_code == 200, "?full=1 erzwingt die normale Seite")


# --- klassische Seiten ohne JavaScript und mit sauberem HTML
class Chk(HTMLParser):
    def __init__(s):
        super().__init__()
        s.stack, s.bad, s.script = [], [], 0

    def handle_starttag(s, t, a):
        if t == "script":
            s.script += 1
        if t not in ("meta", "input", "br", "link", "img", "option"):
            s.stack.append(t)

    def handle_endtag(s, t):
        if t in ("meta", "input", "br", "link", "img", "option"):
            return
        if s.stack and s.stack[-1] == t:
            s.stack.pop()
        else:
            s.bad.append(t)


for path in ("/alt", "/alt/neu", "/alt/archiv"):
    p = Chk()
    p.feed(c.get(path).get_data(as_text=True))
    check(p.script == 0 and not p.bad, "%s: kein JavaScript, HTML gueltig verschachtelt %r" % (path, p.bad[:2]))

# --- verstaendliche Fehlermeldungen beim Hochladen
r = c.post("/upload", data={"voice": "de_DE-thorsten-medium"}, content_type="multipart/form-data")
check(r.status_code == 400 and "keine Datei" in r.get_data(as_text=True), "ohne Datei: 400 mit Erklaerung")
r = upload(c, [("a.txt", b"x" * 100)], voice="gibt-es-nicht")
check(r.status_code == 400 and "Stimme" in r.get_data(as_text=True), "falsche Stimme: 400 mit Erklaerung")
r = upload(c, [("%d.txt" % i, b"x") for i in range(101)])
check(r.status_code == 400 and "Zu viele" in r.get_data(as_text=True), "mehr als 100 Dateien: 400")

# --- unerwarteter Fehler: lesbare Seite statt "Internal Server Error"
orig = w.ocr_extra_langs
w.ocr_extra_langs = lambda: 1 / 0
w.app.config["PROPAGATE_EXCEPTIONS"] = False
r = c.get("/")
w.ocr_extra_langs = orig
body = r.get_data(as_text=True)
check(r.status_code == 500 and "ZeroDivisionError" in body and "Traceback" in body, "interner Fehler zeigt Art und Stelle")

# --- alte und kaputte Auftragsdaten fuehren nicht zu Abstuerzen
out = w.OUTPUTS


def mk(jid, meta, files=()):
    d = out / jid
    d.mkdir()
    for f in files:
        (d / f).write_bytes(b"x" * 1000)
    if meta is not None:
        (d / "meta.json").write_text(meta if isinstance(meta, str) else json.dumps(meta))


mk("old13aa", {"name": "Altes Buch.pdf", "files": ["a.mp3"], "settings": "Stimme: X", "took": 120}, ["a.mp3"])
mk("old12bb", {"name": "Noch aelter.pdf", "files": ["b.mp3"]}, ["b.mp3"])
mk("broken1", "{das ist kein json", ["c.mp3"])
mk("nometa1", None, ["d.mp3"])
(out / "legacy77.mp3").write_bytes(b"y" * 500)
w.jobs.clear()
w.restore()
w.TMP_DIR.mkdir(exist_ok=True)
check({"old13aa", "old12bb"} <= set(w.jobs) and "broken1" not in w.jobs, "alte Auftragsdaten werden geladen, kaputte uebersprungen: %s" % sorted(w.jobs))
bad = [p for p in ("/", "/jobs", "/info", "/alt", "/alt/archiv") if c.get(p).status_code >= 500]
check(not bad, "alle Seiten funktionieren mit alten Daten %r" % bad)
check(c.get("/download/old13aa/a.mp3").status_code == 200, "Download aus altem Auftrag")
check(c.get("/download/old13aa/..%2F..%2Fetc%2Fpasswd").status_code in (400, 404), "Pfad-Tricks beim Download werden abgewiesen")
finish()
