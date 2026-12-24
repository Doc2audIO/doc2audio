"""Stimmenstudio: Seite, Hoerproben (Zwischenspeicher, gruener Status, Sperre), Bewertung 1-5, Download, ZIP."""
import io
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import check, finish  # noqa: E402

common.setup()
import webui as w  # noqa: E402

core = w.core
core.find_voices = lambda *a, **k: ["de_DE-test-low"]
core.backend_voices = lambda *a, **k: {"pocket:german/jane": "Jane (german)", "pocket:german/mary": "Mary (german)"}

calls = []


def fake_render(chunks, model, work, outdir, title, **kw):
    calls.append((chunks[0][0], kw.get("voice_id"), kw.get("lexicon"), kw.get("fmt"), kw.get("kbps")))
    out = Path(outdir) / "probe.mp3"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=22050:cl=mono",
                    "-t", "0.3", str(out)], check=True)
    return [out], ""


core.render_audio = fake_render
core.open_voice = lambda vid, *a, **k: object()
w.jobs.clear()
c = w.app.test_client()
JANE, MARY = "pocket:german/jane", "pocket:german/mary"

# --- Seite, Link, noch nichts erzeugt
html = c.get("/stimmen").get_data(as_text=True)
check("Jane" in html and "Mary" in html and "/api/probe" in html and "/api/proben.zip" in html, "Studio-Seite zeigt Stimmen, Download und ZIP")
check('class="play done"' not in html and 'class="done"' not in html, "anfangs ist nichts gruen")
check("/stimmen" in c.get("/").get_data(as_text=True), "Link auf der Startseite")
check(c.get("/api/proben.zip").status_code == 404, "ZIP ohne erzeugte Proben: 404")
check(c.get("/api/probe-status").get_json()["done"] == [], "Status: noch nichts erzeugt")

# --- Hoerprobe erzeugen, Zwischenspeicher, 64 kbit/s MP3
check(c.get("/api/probe?voice=gibtesnicht").status_code == 400, "unbekannte Stimme wird abgelehnt")
r = c.get(f"/api/probe?voice={JANE}")
check(r.status_code == 200 and r.mimetype == "audio/mpeg" and len(r.data) > 100, "Hoerprobe liefert eine MP3")
r.close()
check(len(calls) == 1 and calls[0][0] == w.PROBE_TEXT and calls[0][1] == JANE and calls[0][3:] == ("mp3", 64),
      "Standardtext, Stimme, MP3 mit 64 kbit/s")
c.get(f"/api/probe?voice={JANE}").close()
check(len(calls) == 1, "zweiter Abruf kommt aus dem Zwischenspeicher")
check(c.get("/api/probe-status").get_json()["done"] == [JANE], "Status nennt die erzeugte Stimme")
html = c.get("/stimmen").get_data(as_text=True)
check(html.count('class="play done"') == 1 and 'class="done"' in html, "erzeugte Probe ist gruen markiert (genau eine)")
check(c.get("/api/probe-status?text=Anderer Text").get_json()["done"] == [], "anderer Probetext: Status zeigt wieder nichts")
c.get(f"/api/probe?voice={JANE}&text=Anderer Text zum Probieren").close()
check(len(calls) == 2 and calls[1][0] == "Anderer Text zum Probieren", "eigener Probetext erzeugt eine neue Probe")
c.get(f"/api/probe?voice={JANE}&text=" + "x" * 500).close()
check(len(calls[2][0]) == 300, "Probetext wird auf 300 Zeichen begrenzt")

# --- Download und ZIP
r = c.get(f"/api/probe?voice={JANE}&download=1")
cd = r.headers.get("Content-Disposition", "")
check(r.status_code == 200 and "attachment" in cd and ".mp3" in cd and len(calls) == 3, f"Einzel-Download als MP3 ({cd})")
r.close()
c.get(f"/api/probe?voice={MARY}").close()
z = c.get("/api/proben.zip")
names = zipfile.ZipFile(io.BytesIO(z.data)).namelist()
check(z.status_code == 200 and z.mimetype == "application/zip" and len(names) == 2 and all(n.endswith(".mp3") for n in names)
      and any("Jane" in n for n in names) and any("Mary" in n for n in names), f"ZIP enthaelt beide erzeugten Proben: {names}")
check(len(zipfile.ZipFile(io.BytesIO(c.get("/api/proben.zip?text=Anderer Text zum Probieren").data)).namelist()) == 1,
      "ZIP gilt fuer den gewaehlten Probetext")

# --- Woerterbuch aendert die Probe
w.LEX_FILE.write_text("Mauer = Wand\n", encoding="utf-8")
n = len(calls)
c.get(f"/api/probe?voice={JANE}").close()
check(len(calls) == n + 1 and calls[-1][2] == [("Mauer", "Wand")], "geaendertes Woerterbuch erzeugt neue Probe")
w.LEX_FILE.unlink()

# --- gesperrt waehrend eines Auftrags
w.PROBE_DIR  # noqa: B018
for p in w.PROBE_DIR.glob("*.mp3"):
    p.unlink()
n = len(calls)
w.jobs["x"] = {"status": "läuft"}
r = c.get(f"/api/probe?voice={MARY}")
check(r.status_code == 409 and "Auftrag" in r.get_json()["error"] and len(calls) == n, "waehrend eines Auftrags gesperrt")
w.jobs.clear()
c.get(f"/api/probe?voice={MARY}").close()
w.jobs["x"] = {"status": "läuft"}
r = c.get(f"/api/probe?voice={MARY}")
check(r.status_code == 200, "bereits gespeicherte Proben bleiben abspielbar")
r.close()
w.jobs.clear()

# --- Fehler der Engine
def broken(*a, **k):
    raise RuntimeError("Modell kaputt")


core.render_audio = broken
r = c.get(f"/api/probe?voice={JANE}&text=frischer Text")
check(r.status_code == 500 and "Modell kaputt" in r.get_json()["error"], "Engine-Fehler kommt als Meldung an")
core.render_audio = fake_render

# --- Bewertung 1 bis 5
check(not w.FAV_FILE.exists() and not w.voice_groups()[0][0].startswith("❤"), "anfangs keine Gruppe 'Bewertete Stimmen'")
r = c.post("/api/bewertung", data={"voice": MARY, "rating": "2"})
check(r.status_code == 200 and r.get_json()["ratings"] == {MARY: 2}, "Bewertung 2 speichern")
c.post("/api/bewertung", data={"voice": JANE, "rating": "5"})
c.post("/api/bewertung", data={"voice": "de_DE-test-low", "rating": "4"})
g = w.voice_groups()
check(g[0][0].startswith("❤") and [v for v, _ in g[0][1]] == [JANE, "de_DE-test-low", MARY], "Auswahl: beste Bewertung zuerst")
check(g[0][1][0][1].startswith("♥♥♥♥♥ ") and g[0][1][2][1].startswith("♥♥ "), "Auswahl zeigt die Herzen vor dem Namen")
html = c.get("/stimmen").get_data(as_text=True)
check('data-rating="5"' in html and 'data-rating="4"' in html and 'data-rating="2"' in html, "Studio kennt die Bewertungen")
check(html.count('class="h on"') == 11, f"Herzen sind gefuellt (5+4+2 = 11): {html.count('class=' + chr(34) + 'h on' + chr(34))}")
c.post("/api/bewertung", data={"voice": MARY, "rating": "0"})
check(MARY not in w.load_ratings(), "Bewertung 0 nimmt sie zurueck")
for bad in ("6", "-1", "x", ""):
    check(c.post("/api/bewertung", data={"voice": JANE, "rating": bad}).status_code == 400 and w.load_ratings()[JANE] == 5,
          f"ungueltige Bewertung {bad!r} abgelehnt")
check(c.post("/api/bewertung", data={"voice": "unbekannt", "rating": "3"}).status_code == 400, "unbekannte Stimme abgelehnt")
w.FAV_FILE.write_text('["pocket:german/jane"]', encoding="utf-8")
check(w.load_ratings() == {JANE: 3}, "alte Favoritenliste zaehlt als 3 Herzen")
w.FAV_FILE.write_text("kaputt{", encoding="utf-8")
check(w.load_ratings() == {}, "kaputte Datei wird ignoriert")
w.FAV_FILE.write_text('{"pocket:german/entfernt": 5}', encoding="utf-8")
check(not w.voice_groups()[0][0].startswith("❤"), "nicht mehr vorhandene bewertete Stimmen werden nicht angezeigt")
finish()
