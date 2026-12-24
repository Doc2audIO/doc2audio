"""Von der Datei zum Hoerbuch: Upload, Teile, Mehrfach-Upload, Fortsetzen, Einstellungen aendern, Erneut vorlesen."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import book, check, fake_engine, finish, upload, wait_final, wait_until  # noqa: E402

common.setup(DOC2AUDIO_AUTO_RESUME="0")
import webui as w  # noqa: E402

st = fake_engine(w, voices=("de_DE-thorsten-medium", "de_DE-kerstin-low"), seconds=400.0)
c = w.app.test_client()
V1, V2 = "de_DE-thorsten-medium", "de_DE-kerstin-low"
mp3s = lambda j: sorted(f["name"] for f in j["files"] if f["name"].endswith(".mp3"))  # noqa: E731

# --- 1) einfacher Auftrag
r = upload(c, [("Buch Eins.txt", book(4))])
check(r.status_code == 302, "Upload wird angenommen (302)")
check(wait_final(w), "Auftrag wird fertig")
j = list(w.jobs.values())[0]
jid = j["id"]
check(j["status"] == "fertig" and len(mp3s(j)) == 1, "eine MP3-Datei entsteht: %s" % mp3s(j))
check((w.OUTPUTS / jid / "text.txt").is_file() and not (w.OUTPUTS / jid / "work").exists(),
      "Text bleibt gespeichert, Arbeitsordner wird aufgeraeumt")
check(j["rereadable"] if "rereadable" in j else w.can_reread(jid, j), "Auftrag laesst sich erneut vorlesen")

# --- 2) mehrere Dateien in einem Upload, eine davon unbrauchbar
w.jobs.clear()
r = upload(c, [("A.txt", book(3)), ("B.txt", book(3)), ("kaputt.xyz", b"x"), ("C.txt", book(3))], fmt="m4a", kbps="48", speed="1.2")
check(r.status_code == 302, "Mehrfach-Upload wird angenommen")
check(wait_final(w), "alle Auftraege werden fertig")
by = {j["name"]: j for j in w.jobs.values()}
check([by[n]["status"] for n in ("A.txt", "B.txt", "C.txt")] == ["fertig"] * 3, "drei Buecher fertig")
check(by["kaputt.xyz"]["status"] == "Fehler" and "nicht unterstützt" in by["kaputt.xyz"]["error"], "unbrauchbare Datei: Fehler-Auftrag mit Erklaerung")
check(len({by[n]["settings"] for n in ("A.txt", "B.txt", "C.txt")}) == 1 and "1,20×" in by["A.txt"]["settings"], "alle bekommen dieselben Einstellungen")

# --- 3) Aufteilung in Teile mit Wiedergabeliste
w.jobs.clear()
upload(c, [("Teile.txt", book(8))], split="15")
check(wait_final(w), "geteilter Auftrag wird fertig")
j = list(w.jobs.values())[0]
names = mp3s(j)
m3u = [f for f in j["files"] if f["name"].endswith(".m3u")]
n_chunks = None
check(len(names) >= 3 and all(" - 0" in n for n in names), "mehrere nummerierte Teile: %d" % len(names))
check(len(m3u) == 1 and (w.OUTPUTS / j["id"] / m3u[0]["name"]).read_text().count("#EXTINF") == len(names), "Wiedergabeliste nennt alle Teile")

# --- 4) Absturz mitten im Buch, danach Fortsetzen ohne alles neu zu rechnen
w.jobs.clear()
st.update(calls=0, fail_at=8, fail_times=1, fail_msg="Absturz im Test")
upload(c, [("Absturz.txt", book(8))], split="15")
check(wait_final(w), "Auftrag endet mit Fehler")
j = list(w.jobs.values())[0]
jid = j["id"]
parts_before = mp3s(j)
mtimes = {n: (w.OUTPUTS / jid / n).stat().st_mtime_ns for n in parts_before}
n_chunks = len(json.loads((w.OUTPUTS / jid / "work" / "chunks.json").read_text()))
check(j["status"] == "Fehler" and len(parts_before) == 2 and w.can_resume(jid, j), "nach dem Absturz: Fehler, 2 fertige Teile, fortsetzbar")
check(c.get("/jobs").get_json()[0]["resumable"] is True, "Oberflaeche bietet 'Fortsetzen' an")
st["calls"] = 0
check(c.post("/resume/%s" % jid).status_code == 200, "Fortsetzen wird angenommen")
check(wait_final(w) and w.jobs[jid]["status"] == "fertig", "fortgesetzter Auftrag wird fertig")
check(st["calls"] == n_chunks - 7, "nur Fehlendes wird gesprochen (%d statt %d Abschnitte)" % (st["calls"], n_chunks))
check(all((w.OUTPUTS / jid / n).stat().st_mtime_ns == t for n, t in mtimes.items()), "fertige Teile bleiben unveraendert")
check(not (w.OUTPUTS / jid / "work").exists(), "Zwischenstand wird nach dem Fertigwerden entfernt")

# --- 5) Fortsetzen mit geaenderten Einstellungen
w.jobs.clear()
st.update(calls=0, fail_at=8, fail_times=1)
upload(c, [("Aendern.txt", book(8))], split="15")
wait_final(w)
j = list(w.jobs.values())[0]
jid = j["id"]
before = mp3s(j)
mt = {n: (w.OUTPUTS / jid / n).stat().st_mtime_ns for n in before}
st["calls"] = 0
r = c.post("/upload", data={"resume_id": jid, "voice": V2, "speed": "1.20", "fmt": "m4a", "kbps": "48", "split": "15", "bgmode": "none"},
           content_type="multipart/form-data")
check(r.status_code == 302, "Fortsetzen mit geaenderten Einstellungen wird angenommen")
check(wait_final(w) and w.jobs[jid]["status"] == "fertig", "Auftrag wird fertig")
j = w.jobs[jid]
check("geänderte Einstellungen" in j["note"] and "Kerstin" in j["note"], "Hinweis nennt die Aenderung: %s" % j["note"][-90:])
check(any(f["name"].endswith(".m4a") for f in j["files"]) and mp3s(j)[:2] == before, "neue Teile als M4A, alte MP3-Teile bleiben")
check(all((w.OUTPUTS / jid / n).stat().st_mtime_ns == t for n, t in mt.items()), "alte Teile unveraendert")
check(V2 in set(st["models"][-5:]) and "Kerstin" in " ".join(f["name"] for f in j["files"]), "neue Stimme wird benutzt")

# --- 6) Erneut vorlesen ohne Upload, mit anderer Aufteilung
orig_files = mp3s(w.jobs[jid])
n_jobs = len(w.jobs)
r = c.post("/upload", data={"reread_id": jid, "voice": V1, "fmt": "mp3", "kbps": "64", "speed": "1.0", "split": "chapters"}, content_type="multipart/form-data")
check(r.status_code == 302 and len(w.jobs) == n_jobs + 1, "Erneut vorlesen legt einen neuen Auftrag an")
check(wait_final(w), "neuer Auftrag wird fertig")
check(mp3s(w.jobs[jid]) == orig_files, "das ursprüngliche Hoerbuch bleibt unveraendert")
r = c.post("/upload", data={"reread_id": "gibt-es-nicht", "voice": V1}, content_type="multipart/form-data")
check(r.status_code == 400, "unbekannter Auftrag: 400")
finish()
