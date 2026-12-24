"""Speicherplatz: robustes Loeschen, verwaiste Daten, Groessenanzeige."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import check, fake_engine, finish  # noqa: E402

common.setup()
import webui as w  # noqa: E402

fake_engine(w)
c = w.app.test_client()


def mkjob(jid, name, size_mb):
    d = w.OUTPUTS / jid
    d.mkdir()
    (d / "a.mp3").write_bytes(b"x" * size_mb * 1024 * 1024)
    (d / "meta.json").write_text(json.dumps({"name": name, "files": ["a.mp3"], "state": "fertig"}))
    w.jobs[jid] = {"id": jid, "name": name, "status": "fertig", "files": w.file_infos(jid, ["a.mp3"]), "voice": "",
                   "done": 0, "total": 0, "error": "", "note": "", "settings": ""}


mkjob("keep1", "Buch A.pdf", 30)
mkjob("del1", "Buch B.pdf", 20)
# verwaiste Reste: Ordner ohne Auftrag, lose Datei, alter Upload, Tmp-Rest
(w.OUTPUTS / "dead0001").mkdir()
(w.OUTPUTS / "dead0001" / "x.mp3").write_bytes(b"y" * 50 * 1024 * 1024)
(w.OUTPUTS / "lost.mp3").write_bytes(b"z" * 10 * 1024 * 1024)
(w.UPLOADS / "stale99.pdf").write_bytes(b"p" * 5 * 1024 * 1024)
(w.TMP_DIR / "ocr-rest").mkdir()
(w.TMP_DIR / "ocr-rest" / "t.pdf").write_bytes(b"t" * 5 * 1024 * 1024)

info = c.get("/info").get_json()
check(info["orphan_count"] == 4 and info["orphan_bytes"] > 60e6, "verwaiste Daten werden erkannt (%d, %s)" % (info["orphan_count"], info["orphans"]))
sizes = {j["id"]: j["size"] for j in c.get("/jobs").get_json()}
check(sizes["keep1"] > 30e6 and sizes["del1"] > 20e6, "Groesse je Auftrag wird angezeigt")
r = c.post("/storage/cleanup")
check(r.status_code == 200 and r.get_json()["freed"] > 60e6, "Aufraeumen gibt Platz frei: %s" % r.get_json()["freed_text"])
left = sorted(p.name for p in w.OUTPUTS.iterdir())
check(left == ["del1", "keep1"] and not list(w.UPLOADS.iterdir()) and not list(w.TMP_DIR.iterdir()), "nur Verwaistes ist weg: %s" % left)
check((w.OUTPUTS / "keep1" / "a.mp3").is_file(), "Auftraege bleiben unberuehrt")

before = w.dir_size(w.OUTPUTS)
check(c.post("/delete/del1").status_code == 200 and not (w.OUTPUTS / "del1").exists() and "del1" not in w.jobs, "Loeschen entfernt den Ordner wirklich")
check(before - w.dir_size(w.OUTPUTS) > 19e6, "Platz wird frei")

# Loeschen scheitert (z. B. falscher Eigentuemer): Auftrag bleibt sichtbar, Meldung mit Hilfe
mkjob("bad1", "Buch C.pdf", 5)
real = os.unlink


def failing(p, *a, **k):
    if str(p).endswith("bad1/a.mp3"):
        raise PermissionError("kein Zugriff")
    return real(p, *a, **k)


os.unlink = failing
r = c.post("/delete/bad1")
os.unlink = real
check(r.status_code == 500 and "chown" in r.get_json()["error"] and "bad1" in w.jobs, "Fehler beim Loeschen: Auftrag bleibt in der Liste, Meldung nennt die Abhilfe")
check(c.post("/delete/bad1").status_code == 200 and "bad1" not in w.jobs, "nach Behebung klappt das Loeschen")

# waehrend ein Auftrag laeuft, bleiben dessen Arbeitsdateien tabu
w.jobs["run1"] = {"id": "run1", "name": "L.pdf", "status": "läuft", "files": [], "voice": "", "done": 0, "total": 0, "error": "", "note": "", "settings": ""}
(w.TMP_DIR / "live").mkdir()
(w.UPLOADS / "run1.pdf").write_bytes(b"u")
names = [p.name for p in w.find_orphans()]
check("live" not in names and "run1.pdf" not in names, "Dateien eines laufenden Auftrags werden nie als verwaist behandelt")
finish()
