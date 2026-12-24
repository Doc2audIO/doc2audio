"""Kernfunktionen ohne Weboberflaeche: Ueberschriften, Fehlererklaerungen, Wiederholen, Hintergrundton-Liste."""
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import check, finish  # noqa: E402

common.setup()
import doc2audio as core  # noqa: E402

# --- Kapitelueberschriften in vielen Sprachen
yes = ["Kapitel 4", "Chapter 3", "CHAPTER IV", "Chapitre 12", "Capítulo 2", "Capitolo 5", "Hoofdstuk 1", "Глава 5",
       "Rozdział 7", "Prologue", "Table of contents", "Préface", "Prólogo", "Оглавление", "Vorwort", "5. Kapitel"]
no = ["Part of the plan", "The chapter ended.", "Das ist ein ganz normaler Satz im Text.", "Ein Kapitel ist lang."]
check(all(core.is_heading(t) for t in yes), "Ueberschriften in 10+ Sprachen werden erkannt")
check(not any(core.is_heading(t) for t in no), "normale Saetze sind keine Ueberschriften")

# --- Kapitel-Chunks tragen die Titel
text = "Kapitel 1\n\n" + ("Erster Absatz. " * 30 + "\n\n") * 3 + "Kapitel 2\n\n" + ("Zweiter Absatz. " * 30 + "\n\n") * 3
marked = core.clean_text(core.mark_headings(text))
chunks = core.make_chapter_chunks(marked, True)
titles = [t for _, t in chunks if t]
check(titles[:2] == ["Kapitel 1", "Kapitel 2"], "Kapitel werden als Abschnittstitel uebernommen: %r" % titles[:3])
check(all(t is None for _, t in core.make_chapter_chunks(marked, False)), "ohne Kapitelteilung keine Titel")

# --- Fehlererklaerungen fuer Online-Stimmen
h, perm = core.explain_online_error("azure", "HTTP Error 429: Too Many Requests")
check("500.000" in h and not perm, "Azure 429: Kontingent erklaert, wiederholbar")
h, perm = core.explain_online_error("azure", "HTTP Error 401: Access Denied")
check(perm and "Schluessel" in h, "Azure 401: dauerhafter Fehler (Schluessel)")
h, perm = core.explain_online_error("edge", "403, message='Invalid response status'")
check("timedatectl" in h and not perm, "Edge 403: Hinweis auf Uhrzeit/Update")
h, perm = core.explain_online_error("edge", "Cannot connect to host speech.platform.bing.com:443 [Name or service not known]")
check("DNS" in h and core.is_network_error("Name or service not known"), "DNS-Fehler wird als Netzwerkproblem erklaert")
check(core.explain_online_error("edge", "irgendwas")[0] == "", "unbekannte Fehler bleiben unveraendert")

# --- _retry: wiederholt vorlaeufige Fehler, meldet dauerhafte sofort
sleeps = []
real_sleep = time.sleep
time.sleep = lambda s: sleeps.append(s)
n = {"c": 0}


def flaky():
    n["c"] += 1
    if n["c"] < 3:
        raise RuntimeError("HTTP Error 429: Too Many Requests")
    return "ok"


check(core._retry(flaky, "azure") == "ok" and sleeps == [5, 15], "429 wird mit wachsender Pause wiederholt %r" % sleeps)
sleeps.clear()
try:
    core._retry(lambda: (_ for _ in ()).throw(RuntimeError("HTTP Error 401: Access Denied")), "azure")
    ok = False
except RuntimeError:
    ok = True
check(ok and sleeps == [], "dauerhafter Fehler (401) wird sofort gemeldet, ohne Warten")
sleeps.clear()
try:
    core._retry(lambda: (_ for _ in ()).throw(RuntimeError("Name or service not known")), "edge")
except RuntimeError as e:
    msg = str(e)
check(sleeps == list(core.NET_WAITS) and "Technische Meldung" in msg, "Netzaussetzer: %d Wiederholungen, Erklaerung mit technischer Meldung" % len(sleeps))
time.sleep = real_sleep

# --- Hintergrundton-Liste (kein ffmpeg-Filter mit Zwischenspeicher)
tmp = Path(tempfile.mkdtemp())
bg = tmp / "Musik 'Test'.flac"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=440:d=10", "-c:a", "flac", str(bg)], check=True)
lst = core.bg_concat_list(bg, 3.0, 35.0, tmp / "l.txt").read_text().splitlines()
files = [x for x in lst if x.startswith("file ")]
check(lst[0].startswith("file ") and lst[1] == "inpoint 3.000", "Startpunkt (Versatz 3 s) steht als inpoint in der Liste")
check(len(files) >= 4, "Liste reicht fuer die Laenge des Teils (%d Eintraege fuer 35 s bei 10 s Hintergrund)" % len(files))
check("'\\''" in files[0], "Apostroph im Dateinamen wird fuer ffmpeg maskiert")
lst0 = core.bg_concat_list(bg, 0.0, 12.0, tmp / "l0.txt").read_text().splitlines()
check(not any(x.startswith("inpoint") for x in lst0), "Versatz 0: kein inpoint")

# --- Audiodauer, Hilfsfunktionen
check(abs(core.audio_duration(bg) - 10.0) < 0.2, "audio_duration misst die Laenge")
check(core.safe_name("a/b:c*d?e", 50) == "abcde" or "/" not in core.safe_name("a/b:c*d?e", 50), "safe_name entfernt unzulaessige Zeichen")
finish()
