"""Verschluesseltes Archiv (mit Attrappe fuer 7-Zip) und Stimmenverwaltung (mit lokalem Testserver)."""
import functools
import hashlib
import http.server
import json
import os
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import check, fake_engine, finish, wait_final, wait_until  # noqa: E402

common.setup()
# ---- 7-Zip-Attrappe: protokolliert den Aufruf und legt ein "Archiv" an
bindir = Path(tempfile.mkdtemp())
log = bindir / "calls.log"
stub = bindir / "7zz"
stub.write_text('''#!/bin/bash
echo "ARGS: $*" >> "%s"
cmd="$1"; shift; pw=""; arc=""; files=()
for a in "$@"; do case "$a" in -p*) pw="${a#-p}";; -*) ;; *) if [ -z "$arc" ]; then arc="$a"; else files+=("$a"); fi;; esac; done
[ -n "${FAKE7Z_FAIL:-}" ] && { echo "Fehler bei Passwort $pw" >&2; exit 2; }
if [ "$cmd" = a ]; then { echo "FAKE7Z pw=$pw"; for f in "${files[@]}"; do find "$f" -type f; done; } > "$arc"; exit 0; fi
if [ "$cmd" = l ]; then [ "$pw" = "-" ] && exit 2; grep -q "pw=$pw" "$arc" && exit 0 || exit 2; fi
exit 7
''' % log)
stub.chmod(0o755)
real_path = os.environ["PATH"]
os.environ["PATH"] = "%s:%s" % (bindir, real_path)

import webui as w  # noqa: E402

core = w.core
fake_engine(w)
c = w.app.test_client()


def mkjob(jid, name, files, status="fertig"):
    d = w.OUTPUTS / jid
    d.mkdir()
    for f in files:
        (d / f).write_bytes(b"AUDIO" * 1000)
    w.jobs[jid] = {"id": jid, "name": name, "status": status, "files": w.file_infos(jid, files), "voice": "v", "done": 0,
                   "total": 0, "error": "", "note": "", "settings": ""}


mkjob("b1", "Buch Eins.pdf", ["Buch Eins - 01.mp3", "Buch Eins - 02.mp3", "Buch Eins.m3u"])
mkjob("b2", "-Buch Zwei.epub", ["Zwei.mp3"])
mkjob("b3", "Laeuft.txt", ["x.mp3"], status="läuft")


def post(**kw):
    r = c.post("/archive", json=kw)
    return r.status_code, r.get_json()


PW = "Geheim#Pass-Wort-äöü-123"
check(post(ids=["b1"], password="kurz")[0] == 400, "zu kurzes Passwort wird abgelehnt")
check(post(ids=[], password=PW)[0] == 400, "ohne Auswahl wird abgelehnt")
check(post(ids=["zzz"], password=PW)[0] == 400 and post(ids=["b3"], password=PW)[0] == 400, "unbekannte oder nicht fertige Auftraege werden abgelehnt")
st, res = post(ids=["b1", "b2"], password=PW, name="Mein/Archiv.zip")
check(st == 200, "Archiv-Auftrag wird angenommen")
jid = res["id"]
check(wait_final(w, 60, {jid}) and w.jobs[jid]["status"] == "fertig", "Archiv wird fertig")
j = w.jobs[jid]
check(j["name"] == "Archiv.7z" and [f["name"] for f in j["files"]] == ["Archiv.7z"], "Name wird bereinigt und endet auf .7z: %s" % j["name"])
calls = log.read_text()
check("-t7z" in calls and "-mhe=on" in calls and "-mx=0" in calls, "7-Zip wird mit AES-Format, verschluesselten Dateinamen und ohne Kompression aufgerufen")
content = (w.OUTPUTS / jid / "Archiv.7z").read_text()
check("Buch Zwei" in content and "Buch Eins" in content, "jedes Buch wird ein Ordner im Archiv")
leaks = [p.name for p in (w.OUTPUTS / jid).rglob("*") if p.is_file() and p.suffix != ".7z" and PW.encode() in p.read_bytes()]
check(not leaks and PW not in c.get("/jobs").get_data(as_text=True) and jid not in w._secrets, "Passwort steht nirgends (Datei, Liste, Speicher)")
check(c.get("/download/%s/Archiv.7z" % jid).status_code == 200, "Archiv laesst sich herunterladen")

# 7-Zip scheitert: Passwort darf nicht in der Fehlermeldung stehen
os.environ["FAKE7Z_FAIL"] = "1"
st, res = post(ids=["b1"], password=PW)
wait_final(w, 60, {res["id"]})
err = w.jobs[res["id"]]["error"]
check(w.jobs[res["id"]]["status"] == "Fehler" and PW not in err and "***" in err, "Fehler: Passwort wird in der Meldung geschwaerzt")
del os.environ["FAKE7Z_FAIL"]
os.environ["PATH"] = tempfile.mkdtemp()            # leeres PATH: auch ein vorinstalliertes 7z wird nicht gefunden
check(post(ids=["b1"], password=PW)[0] == 400, "ohne 7-Zip auf dem System: verstaendliche Ablehnung")
os.environ["PATH"] = "%s:%s" % (bindir, real_path)

# ====================== Stimmenverwaltung mit lokalem Testserver
srv = Path(tempfile.mkdtemp())


def mkvoice(vid, lang, fam, name, q, mb, corrupt=False):
    rel = "%s/%s/%s/%s" % (fam, lang, name, q)
    d = srv / rel
    d.mkdir(parents=True)
    onnx = os.urandom(mb * 1024 * 1024)
    (d / (vid + ".onnx")).write_bytes(onnx)
    js = json.dumps({"audio": {"sample_rate": 22050}}).encode()
    (d / (vid + ".onnx.json")).write_bytes(js)
    md = lambda b: hashlib.md5(b).hexdigest()  # noqa: E731
    return {"key": vid, "name": name, "language": {"code": lang, "family": fam, "name_native": fam, "name_english": fam, "country_english": "X"},
            "quality": q, "num_speakers": 1,
            "files": {"%s/%s.onnx" % (rel, vid): {"size_bytes": len(onnx), "md5_digest": "0" * 32 if corrupt else md(onnx)},
                      "%s/%s.onnx.json" % (rel, vid): {"size_bytes": len(js), "md5_digest": md(js)}}, "aliases": []}


catalog = {"en_US-amy-medium": mkvoice("en_US-amy-medium", "en_US", "en", "amy", "medium", 2),
           "de_DE-kaputt-medium": mkvoice("de_DE-kaputt-medium", "de_DE", "de", "kaputt", "medium", 1, corrupt=True)}
(srv / "voices.json").write_text(json.dumps(catalog))
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(srv))
handler.log_message = lambda *a, **k: None
httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
core.VOICES_BASE_URL = "http://127.0.0.1:%d/" % httpd.server_address[1]
core.VOICE_DIR = Path(tempfile.mkdtemp())
core.EXTRA_VOICE_DIRS = []
w.VOICE_CACHE.write_text(json.dumps(catalog))


def wait_voice(vid):
    wait_until(lambda: c.get("/voices/status").get_json().get(vid, {}).get("state") in ("fertig", "Fehler"), 30)
    return c.get("/voices/status").get_json().get(vid, {})


lst = c.get("/voices/list").get_json()
check({v["id"] for v in lst["voices"]} == set(catalog) and lst["voices"][0]["size"] > 0, "Stimmenliste mit Groessen")
check(c.post("/voices/install", json={"id": "en_US-amy-medium"}).status_code == 200 and wait_voice("en_US-amy-medium")["state"] == "fertig", "Stimme wird geladen")
check("en_US-amy-medium" in core.find_voices() and not list(core.VOICE_DIR.glob("*.part")), "Stimme ist installiert, nichts Halbes uebrig")
check(c.post("/voices/install", json={"id": "de_DE-kaputt-medium"}).status_code == 200 and wait_voice("de_DE-kaputt-medium")["state"] == "Fehler", "falsche Pruefsumme wird erkannt")
check(sorted(p.name for p in core.VOICE_DIR.iterdir()) == ["en_US-amy-medium.onnx", "en_US-amy-medium.onnx.json"], "beschaedigte Stimme hinterlaesst keine Dateien")
check(c.post("/voices/install", json={"id": "../../etc/passwd"}).status_code == 400 and c.post("/voices/remove", json={"id": "../../x"}).status_code == 400, "Pfad-Tricks werden abgewiesen")
w.jobs["j1"] = {"id": "j1", "voice": "en_US-amy-medium", "status": "läuft", "name": "x", "files": []}
check(c.post("/voices/remove", json={"id": "en_US-amy-medium"}).status_code == 409, "Stimme eines laufenden Auftrags bleibt")
w.jobs.pop("j1")
check(c.post("/voices/remove", json={"id": "en_US-amy-medium"}).status_code == 200 and "en_US-amy-medium" not in core.find_voices(), "Stimme wird entfernt")
httpd.shutdown()
finish()
