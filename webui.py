#!/usr/bin/env python3
"""
webui.py - Weboberflaeche fuer Doc2AudIO (Dokument hochladen, Hoerbuch herunterladen).

Liegt im selben Ordner wie doc2audio.py (beide Dateien muessen vom selben Stand sein).
Start:

    ~/piper-env/bin/python webui.py

Dann im Browser: http://<ip-des-pi>:8080

Optional mit Passwort (Benutzername egal):
    WEB_PASSWORD=geheim ~/piper-env/bin/python webui.py
"""
import hashlib
import io
import html
import fcntl
import json
import os
import queue
import re
import shutil
import subprocess
import socket
import tempfile
import traceback
import threading
import time
import uuid
import zipfile
from pathlib import Path
from urllib.parse import quote

from markupsafe import Markup
from flask import (Flask, abort, redirect, render_template_string, request,
                   send_file, jsonify, Response)
from werkzeug.exceptions import BadRequest, HTTPException
from werkzeug.utils import secure_filename

import doc2audio as core

# Alle Programmdateien muessen aus demselben ZIP stammen. Passen webui.py und doc2audio.py nicht
# zusammen (z. B. nur eine Datei aktualisiert), tauchen sonst schwer erklaerbare Fehler auf
# ("Internal Server Error", "no attribute ..."). Dann lieber eine klare Meldung.
WEBUI_VERSION = "0.0.17"
if getattr(core, "__version__", None) != WEBUI_VERSION:
    _problem = (f"Die Programmdateien passen nicht zusammen: webui.py hat Version {WEBUI_VERSION}, "
                f"doc2audio.py hat Version {getattr(core, '__version__', 'unbekannt')}. Bitte ALLE Dateien aus demselben "
                "ZIP in den Programmordner kopieren (am besten das Installationsskript erneut mit --update starten) "
                "und den Dienst neu starten.")
    if __name__ == "__main__":
        _port = int(os.environ.get("PORT", "8080"))
        _app = Flask(__name__)

        @_app.route("/", defaults={"p": ""})
        @_app.route("/<path:p>")
        def _problem_page(p):
            return ("<!doctype html><meta charset=utf-8><title>Programmdateien passen nicht zusammen</title>"
                    f"<h2>Programmdateien passen nicht zusammen</h2><p>{html.escape(_problem)}</p>"), 500
        print("FEHLER:", _problem, flush=True)
        _app.run(host="0.0.0.0", port=_port)
        raise SystemExit(1)
    raise RuntimeError(_problem)

_NEU, _ALT = Path.home() / "doc2audio-data", Path.home() / "pdf2mp3-data"
# Vorhandene Daten einer frueheren pdf2mp3-Installation werden weiterbenutzt, solange es noch keinen neuen Ordner gibt
DATA = Path(os.environ.get("DOC2AUDIO_DATA") or (_ALT if _ALT.is_dir() and not _NEU.exists() else _NEU))
UPLOADS = DATA / "uploads"
OUTPUTS = DATA / "outputs"
BG_DIR = DATA / "backgrounds"   # gespeicherte Hintergrundtoene
LEX_FILE = DATA / "aussprache.txt"   # Aussprache-Woerterbuch des Benutzers
SKIP_FILE = DATA / "nicht-vorlesen.txt"   # Texte, die nie vorgelesen werden (alle Buecher)
PROBE_DIR = DATA / "probes"          # fertige Hoerproben der Stimmen (zwischengespeichert)
FAV_FILE = DATA / "favoriten.json"   # mit Herz markierte Stimmen
TMP_DIR = DATA / "tmp"
for d in (UPLOADS, OUTPUTS, BG_DIR):
    d.mkdir(parents=True, exist_ok=True)

PASSWORD = os.environ.get("WEB_PASSWORD")
PORT = int(os.environ.get("PORT", "8080"))
INSTANCE = os.environ.get("DOC2AUDIO_INSTANCE", "").strip()   # Name einer parallelen Installation (leer = Hauptinstallation)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 600 * 1024 * 1024  # 600 MB (PDF + evtl. Hintergrundton)

jobs: dict[str, dict] = {}
# Zwei Warteschlangen: Auftraege mit lokaler Stimme (Piper usw.) belasten die CPU und laufen einer nach
# dem anderen. Auftraege mit Online-Stimme (Edge, Azure, Google) warten fast nur auf das Netz und duerfen
# deshalb gleichzeitig laufen (DOC2AUDIO_ONLINE_JOBS, Standard 2). Die OCR ist wieder CPU-lastig und
# laeuft immer nur einmal zur Zeit (ocr_lock).
MAX_FILES_PER_UPLOAD = 100

# ---- Schutz der CPU: Rechenintensive Arbeit soll den Rechner (Weboberflaeche, SSH, andere Dienste wie
# Home Assistant) nie lahmlegen. Arbeits-Threads laufen mit niedriger Prioritaet und lassen Kerne frei;
# ihre Unterprozesse (Piper, ffmpeg, ocrmypdf) erben das. Die Weboberflaeche selbst laeuft normal.
# Standard: AUS (Verhalten wie bis Version 1.9.4). Einschalten mit DOC2AUDIO_CPU_PROTECT=1 bzw. CPU_PROTECT=1 beim
# Installieren, sinnvoll vor allem, wenn auf dem Geraet noch andere Dienste laufen.
PROTECT = os.environ.get("DOC2AUDIO_CPU_PROTECT", "0") == "1"
NICE_LEVEL = int(os.environ.get("DOC2AUDIO_NICE") or 10)
_NCPU = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
RESERVED_CORES = int(os.environ.get("DOC2AUDIO_RESERVED_CORES") or (1 if _NCPU >= 2 else 0))
HEAVY_LOCK_PATH = Path(os.environ.get("DOC2AUDIO_LOCKDIR") or "/tmp") / "doc2audio-heavy.lock"


def worker_cores(cpus: list, reserved: int) -> list:
    """Welche Kerne duerfen die Arbeits-Threads benutzen? Die ersten `reserved` bleiben frei."""
    cpus = sorted(cpus)
    return cpus[reserved:] if reserved > 0 and len(cpus) > reserved else cpus


def tame_thread():
    """Den aktuellen (Arbeits-)Thread zuegeln: niedrige Prioritaet, reservierte Kerne bleiben frei."""
    if not PROTECT:
        return
    try:
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), NICE_LEVEL)
    except (OSError, AttributeError, ValueError):
        pass
    try:
        allowed = worker_cores(list(os.sched_getaffinity(0)), RESERVED_CORES)
        os.sched_setaffinity(0, set(allowed))
    except (OSError, AttributeError, ValueError):
        pass


PAUSE_ALL = threading.Event()

# ---- Speicherwaechter: Wird der Arbeitsspeicher knapp und der Rechner beginnt, stark auszulagern (Swap),
# nuetzt auch niedrige Prioritaet nichts mehr: alles ruckelt (besonders auf SD-Karten). Dann startet das
# Programm KEINE neuen Arbeitsschritte (naechster Abschnitt, Umwandlung), bis sich die Lage beruhigt hat.
MEM_GUARD = os.environ.get("DOC2AUDIO_MEM_GUARD", "1") != "0"


def _read_int(path: str, key: str):
    try:
        with open(path) as f:
            for line in f:
                if line.startswith(key):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def mem_available_mb() -> int:
    v = _read_int("/proc/meminfo", "MemAvailable:")
    return (v // 1024) if v is not None else 10 ** 6


def swap_counters() -> tuple:
    """(Seiten eingelagert, Seiten ausgelagert) seit dem Start des Rechners."""
    return (_read_int("/proc/vmstat", "pswpin ") or 0, _read_int("/proc/vmstat", "pswpout ") or 0)


_RAM_MB = (_read_int("/proc/meminfo", "MemTotal:") or 4 * 1024 * 1024) // 1024
MEM_LOW_MB = int(os.environ.get("DOC2AUDIO_MEM_LOW_MB") or 64)    # darunter: knapp (sehr wenig)
MEM_OK_MB = int(os.environ.get("DOC2AUDIO_MEM_OK_MB") or MEM_LOW_MB + 32)                    # darueber: wieder frei
SWAP_BUSY = int(os.environ.get("DOC2AUDIO_SWAP_BUSY") or 1500)   # Seiten pro Sekunde: so viel Auslagern = Zaeh
SWAP_CALM = int(os.environ.get("DOC2AUDIO_SWAP_CALM") or 200)
MEM_MAX_WAIT_S = int(os.environ.get("DOC2AUDIO_MEM_MAX_WAIT") or 60)    # laenger wartet ein Schritt hoechstens
MEM_GRACE_S = int(os.environ.get("DOC2AUDIO_MEM_GRACE") or 45)           # nach abgelaufener Wartezeit: so lange ohne neues Warten weiter
_mem_grace: dict = {}
_mem = {"tight": False, "t": 0.0, "in": None, "out": None, "rate": 0.0}
_mem_lock = threading.Lock()


def memory_tight() -> bool:
    """Ist der Rechner gerade am Auslagern oder fast ohne freien Speicher? (mit Hysterese, hoechstens alle 2 s neu gemessen)"""
    if not MEM_GUARD:
        return False
    with _mem_lock:
        now = time.time()
        if now - _mem["t"] >= 2.0:
            pin, pout = swap_counters()
            if _mem["out"] is not None:
                _mem["rate"] = ((pin - _mem["in"]) + (pout - _mem["out"])) / max(0.5, now - _mem["t"])
            _mem.update(t=now, **{"in": pin, "out": pout})
            avail = mem_available_mb()
            if _mem["tight"]:
                if _mem["rate"] < SWAP_CALM and avail >= MEM_OK_MB:
                    _mem["tight"] = False
            elif _mem["rate"] > SWAP_BUSY or avail < MEM_LOW_MB:
                _mem["tight"] = True
                app.logger.warning("Speicherwaechter: Rechner lagert stark aus (%.0f Seiten/s) bzw. nur %d MB frei - "
                                   "neue Arbeitsschritte warten.", _mem["rate"], avail)
        return _mem["tight"]


def memory_gate(job: dict):
    """Funktion fuer 'vor jedem neuen Schritt': wartet (abbrechbar, hoechstens MEM_MAX_WAIT_S), solange der
    Speicher knapp ist, und zeigt den Grund am Auftrag an."""
    def gate():
        key = job.get("id") or id(job)
        if time.time() < _mem_grace.get(key, 0):   # Schonfrist: es muss immer weitergehen
            return
        waited = 0
        while memory_tight() and waited < MEM_MAX_WAIT_S:
            job["throttle"] = f"wartet auf freien Arbeitsspeicher ({mem_available_mb()} MB frei, Rechner lagert aus)"
            if job.get("cancel"):
                raise Cancelled()
            time.sleep(2)
            waited += 2
        if waited >= MEM_MAX_WAIT_S:
            _mem_grace[key] = time.time() + MEM_GRACE_S
        job.pop("throttle", None)
    return gate


def is_paused(job: dict) -> bool:
    return bool(job.get("paused")) or PAUSE_ALL.is_set()
ONLINE_JOBS = max(1, min(8, int(os.environ.get("DOC2AUDIO_ONLINE_JOBS") or 2)))
todo: "queue.Queue[str]" = queue.Queue()            # lokal
todo_online: "queue.Queue[str]" = queue.Queue()     # Online-Stimmen


from contextlib import contextmanager  # noqa: E402


_heavy_inproc = threading.Lock()


@contextmanager
def heavy_section(job: dict):
    """Rechenintensive Schritte (Texterkennung, Sprachausgabe mit lokaler Stimme, Archiv) laufen immer nur
    einer zur Zeit. Mit DOC2AUDIO_CPU_PROTECT=1 gilt das auch zwischen mehreren Doc2AudIO-Installationen auf einem
    Geraet (Sperrdatei). Wer warten muss, zeigt den Status 'wartet' und ist dabei abbrechbar. Kann die
    Sperrdatei nicht benutzt werden (z. B. fehlende Rechte), gilt nur die Sperre innerhalb dieses Programms:
    das darf nie zu einem Fehler im Auftrag fuehren."""
    fd = None
    if PROTECT:
        try:
            fd = os.open(str(HEAVY_LOCK_PATH), os.O_CREAT | os.O_RDWR, 0o666)
        except OSError:
            fd = None
    have = flocked = False
    waited = False
    try:
        while True:
            if _heavy_inproc.acquire(blocking=False):
                have = True
                if fd is None:
                    break
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    flocked = True
                    break
                except OSError:
                    _heavy_inproc.release()
                    have = False
            if job.get("cancel"):
                raise Cancelled()
            if not waited:
                job["status"], waited = "wartet", True
            time.sleep(1)
        if waited:
            job["status"] = "läuft"
        yield
    finally:
        if flocked:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        if fd is not None:
            os.close(fd)
        if have:
            _heavy_inproc.release()


# ---- Einstellungen, die sich in der Weboberflaeche aendern lassen (bleiben ueber Neustarts erhalten)
SETTINGS_PATH = DATA / "settings.json"
_settings_lock = threading.Lock()


def _load_settings() -> dict:
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def parallel_enabled() -> bool:
    """Duerfen mehrere Auftraege gleichzeitig laufen (Online-Stimmen neben einem lokalen Auftrag)? Standard: NEIN.
    Das Parallelarbeiten braucht einen leistungsfaehigen Rechner mit viel Arbeitsspeicher; auf schwachen
    Geraeten (Raspberry Pi, aeltere Laptops) legt es sonst das ganze System lahm."""
    st = _load_settings()
    if "parallel" in st:
        return bool(st["parallel"])
    return os.environ.get("DOC2AUDIO_PARALLEL", "0") == "1"


def set_parallel(on: bool):
    with _settings_lock:
        st = _load_settings()
        st["parallel"] = bool(on)
        tmp = SETTINGS_PATH.with_name("settings.json.tmp")
        tmp.write_text(json.dumps(st), encoding="utf-8")
        os.replace(tmp, SETTINGS_PATH)


def enqueue(job_id: str):
    """Auftrag in die passende Warteschlange legen. Ohne Parallelbetrieb laufen ALLE Auftraege nacheinander."""
    job = jobs.get(job_id) or {}
    online = False
    if job.get("kind") != "archive" and job.get("voice"):
        try:
            online = bool(core.is_online(job["voice"]))
        except Exception:  # noqa: BLE001
            online = False
    (todo_online if (online and parallel_enabled()) else todo).put(job_id)
# Schutz fuer Geraete, auf denen noch andere Dienste laufen (z. B. Home Assistant): ein voller Speicher
# legt dort alles lahm. Neue Auftraege starten nur mit genug freiem Platz, laufende halten rechtzeitig an.
MIN_FREE_START_MB = int(os.environ.get("DOC2AUDIO_MIN_FREE_MB", "1000"))
MIN_FREE_STOP_MB = int(os.environ.get("DOC2AUDIO_STOP_FREE_MB", "300"))
FINAL = ("fertig", "Fehler", "abgebrochen", "unterbrochen")
RUNNING = ("läuft", "OCR läuft", "codiert")
# Auswahl "Schrift" -> Tesseract-Sprachmodell (Pakete: tesseract-ocr-deu, -frk, -script-frak)
OCR_LANGS = {"deu": "deu", "frk": "frk", "frak": "script/Fraktur", "frk+deu": "frk+deu",
             "frak2021": "frak2021"}  # frak2021: Modell der UB Mannheim, muss extra installiert werden
KBPS = (32, 48, 64, 96, 128)
SPLITS = ("none", "chapters", "15", "30", "60", "120")
Cancelled = core.JobCancelled
HOST = socket.gethostname()
PL_FILE = DATA / "playlists.json"   # gespeicherte Hintergrund-Playlists
PL_LOCK = threading.Lock()

SPLIT_LABELS = {"none": "eine Datei", "chapters": "nach Kapiteln"}
OCR_MODES = {"auto": "automatisch", "off": "aus", "force": "immer"}
OCR_SCRIPTS = {"deu": "Antiqua", "frk": "Fraktur (frk)", "frak": "Fraktur (Script)",
               "frk+deu": "Fraktur und Antiqua", "frak2021": "frak2021"}


def load_playlists() -> dict:
    try:
        d = json.loads(PL_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(d, dict):
        return {}
    return {str(k): [t for t in v if isinstance(t, str)] for k, v in d.items() if isinstance(v, list)}


LEX_LANGS = [("", "Alle Sprachen"), ("de", "Deutsch"), ("en", "Englisch"), ("fr", "Französisch"),
             ("es", "Spanisch"), ("ru", "Russisch"), ("ar", "Arabisch"), ("zh", "Chinesisch"),
             ("pt", "Portugiesisch"), ("it", "Italienisch"), ("nl", "Niederländisch")]


def lex_file(lang: str) -> Path:
    """Datei mit den eigenen Eintraegen: allgemein (alle Sprachen) oder je Sprache."""
    return LEX_FILE.with_name(f"aussprache-{lang}.txt") if lang else LEX_FILE


def _read_lex(path: Path) -> list:
    try:
        return core.parse_lexicon(path.read_text(encoding="utf-8"))
    except OSError:
        return []


def skip_entries(job: dict = None) -> list:
    """Alle Eintraege, die nicht vorgelesen werden: die allgemeine Liste plus die des einzelnen Auftrags."""
    try:
        general = SKIP_FILE.read_text(encoding="utf-8")
    except OSError:
        general = ""
    return core.parse_skiplist(general) + core.parse_skiplist((job or {}).get("skip", ""))


SKIP_HELP = """# Texte, die nie vorgelesen werden sollen (gilt für alle Bücher), ein Eintrag je Zeile.
# Zeilen mit # am Anfang sind Kommentare. Groß-/Kleinschreibung ist egal, Zeilenumbrüche im Buch stören nicht.
# Ein # mitten im Eintrag steht für eine beliebige Zahl, ein * für beliebigen Text innerhalb der Zeile.
# Beispiele (ohne # davor eintragen):
# Universitätsbibliothek Heidelberg
# Seite # von #
# Digitalisiert von *
"""

_SKIP_PAGE = """<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Nicht vorlesen</title>{{ brand_head }}
<style>body{font-family:system-ui,sans-serif;max-width:46rem;margin:1rem auto;padding:0 1rem;line-height:1.45}
textarea{width:100%;height:20rem;font:15px/1.4 ui-monospace,monospace;box-sizing:border-box}
button{font-size:1.05rem;padding:.5rem 1.2rem}.ok{background:#e6f4ea;border:1px solid #2e7d32;padding:.4rem .6rem;border-radius:6px}
small{color:#555}</style></head><body>
{{ brand_logo }}
<h1>Nicht vorlesen</h1>
<p><a href="/">← zurück zur Startseite</a> · <a href="/aussprache">Aussprache-Wörterbuch</a></p>
{% if saved %}<p class="ok">Gespeichert. Gilt für alle neu gestarteten Aufträge.</p>{% endif %}
<p>Hier stehen Texte, die auf vielen Buchseiten wiederkehren und nicht mit vorgelesen werden sollen, zum Beispiel der Stempel
einer Bibliothek oder eine Kopfzeile. Sie werden beim Einlesen aus dem Text entfernt. Die Original-Datei bleibt unverändert.
Zusätzlich gibt es beim Hochladen ein Feld nur für das jeweilige Buch.</p>
<form method="post" action="/nicht-vorlesen"><textarea name="text" spellcheck="false">{{ text }}</textarea>
<p><button type="submit">Speichern</button></p></form>
<p><small>So schreibst du einen Eintrag: Den Text einfach abtippen, wie er im Buch steht. Leerzeichen passen auch auf Zeilenumbrüche.
<code>#</code> steht für eine Zahl (<code>Seite # von #</code>), <code>*</code> für beliebigen Text in derselben Zeile
(<code>Digitalisiert von *</code>). Es werden ganze Wörter gesucht. Einträge unter 3 Zeichen werden ignoriert, damit nicht
versehentlich ganze Wörter verschwinden. Die Liste gilt für neu gestartete Aufträge, nicht rückwirkend für fertige Bücher.</small></p>
</body></html>"""


@app.get("/nicht-vorlesen")
def skip_page():
    try:
        text = SKIP_FILE.read_text(encoding="utf-8")
    except OSError:
        text = SKIP_HELP
    return render_template_string(_SKIP_PAGE, text=text, saved=request.args.get("ok") == "1")


@app.post("/nicht-vorlesen")
def skip_save():
    text = (request.form.get("text") or "").replace("\r\n", "\n")[:200_000]
    SKIP_FILE.parent.mkdir(parents=True, exist_ok=True)
    SKIP_FILE.write_text(text, encoding="utf-8")
    return redirect("/nicht-vorlesen?ok=1")


def load_lexicon(lang: str = "") -> list:
    """Eigene Eintraege fuer eine Sprache: erst die allgemeinen, darueber die der Sprache (spaeter = wichtiger).
    Die mitgelieferte Standardbibliothek der Sprache liegt darunter (core.default_library)."""
    return _read_lex(LEX_FILE) + (_read_lex(lex_file(lang)) if lang else [])


LEX_HELP = """# Aussprache-Wörterbuch: eine Zeile je Eintrag, links so wie im Buch, rechts so wie es gesprochen werden soll.
# Zeilen mit # sind Kommentare. Es zählen ganze Wörter, Groß-/Kleinschreibung wird beachtet.
# Eine leere rechte Seite entfernt den Text beim Vorlesen.
# Beispiele (ohne # davor eintragen):
# Goethe = Gö-te
# EU = E U
# 3D = drei D
# Hbf = Hauptbahnhof
"""

_LEX_PAGE = """<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Aussprache-Wörterbuch</title>{{ brand_head }}
<style>body{font-family:system-ui,sans-serif;max-width:46rem;margin:1rem auto;padding:0 1rem;line-height:1.45}
textarea{width:100%;height:22rem;font:15px/1.4 ui-monospace,monospace;box-sizing:border-box}
button,select{font-size:1.05rem;padding:.5rem 1.2rem}select{padding:.4rem}.ok{background:#e6f4ea;border:1px solid #2e7d32;padding:.4rem .6rem;border-radius:6px}
small{color:#555}</style></head><body>
{{ brand_logo }}
<h1>Aussprache-Wörterbuch</h1>
<p><a href="/">← zurück zur Startseite</a> · <a href="/stimmen">Stimmenstudio</a></p>
{% if saved %}<p class="ok">Gespeichert. Gilt für alle neu gestarteten oder fortgesetzten Aufträge.</p>{% endif %}
<p>Hier legst du fest, wie bestimmte Wörter vorgelesen werden. Die Ersetzung geschieht erst beim Vorlesen, die PDF und der
erkannte Text bleiben unverändert. Jede Sprache hat ihre eigene Liste, damit sie übersichtlich bleiben.</p>
<form method="get" action="/aussprache"><label for="l">Sprache:</label>
<select id="l" name="sprache" onchange="this.form.submit()">{% for code, name in langs %}<option value="{{ code }}"{{ ' selected' if code == lang }}>{{ name }}</option>{% endfor %}</select>
<noscript><button type="submit">Anzeigen</button></noscript></form>
<p><small>{% if lang %}Diese Einträge gelten nur für Stimmen dieser Sprache und stehen über den allgemeinen.{% else %}Diese Einträge gelten für alle Stimmen, unabhängig von der Sprache.{% endif %}
{% if libsize %} Darunter liegt die mitgelieferte <a href="/aussprache/standard?sprache={{ lang }}">Standardbibliothek</a> mit {{ libsize }} Einträgen (eigene Einträge haben Vorrang).{% elif lang %} Für diese Sprache gibt es noch keine mitgelieferte Standardbibliothek.{% endif %}</small></p>
<form method="post" action="/aussprache"><input type="hidden" name="sprache" value="{{ lang }}">
<textarea name="text" spellcheck="false">{{ text }}</textarea>
<p><button type="submit">Speichern</button></p></form>
<p><small>Zahlen, Jahreszahlen, Daten, Uhrzeiten und Euro-Beträge schreibt Pocket TTS automatisch aus. Ein eigener Eintrag
hier wird <em>vorher</em> angewendet und kann das übersteuern (z. B. „1848 = achtzehnhundertachtundvierzig“).</small></p>
</body></html>"""


def _lex_lang_arg(value) -> str:
    return value if value in {c for c, _ in LEX_LANGS} else ""


@app.get("/aussprache")
def lexicon_page():
    lang = _lex_lang_arg(request.args.get("sprache", ""))
    try:
        text = lex_file(lang).read_text(encoding="utf-8")
    except OSError:
        text = LEX_HELP
    return render_template_string(_LEX_PAGE, text=text, saved=request.args.get("ok") == "1", lang=lang,
                                  langs=LEX_LANGS, libsize=len(core.default_library(lang)))


@app.post("/aussprache")
def lexicon_save():
    lang = _lex_lang_arg(request.form.get("sprache", ""))
    text = (request.form.get("text") or "").replace("\r\n", "\n")[:200_000]
    path = lex_file(lang)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return redirect(f"/aussprache?ok=1&sprache={lang}")


@app.get("/aussprache/standard")
def lexicon_default():
    lang = _lex_lang_arg(request.args.get("sprache", ""))
    path = core.LEXIKA_DIR / f"{lang}.txt"
    if not lang or not path.is_file():
        return Response("Für diese Sprache gibt es noch keine Standardbibliothek.", 404, mimetype="text/plain")
    return Response(path.read_text(encoding="utf-8"), mimetype="text/plain; charset=utf-8")


# ---------------------------------------------------------------------------
#  Stimmenstudio: Hoerproben, Bewertung (1-5 Herzen) und Download
# ---------------------------------------------------------------------------
PROBE_TEXT = ("Guten Abend, liebe Hörerinnen und Hörer. "
              "Im Jahr 1989 fiel die Mauer, und es war ein kalter Novemberabend.")
PROBE_LOCK = threading.Lock()     # immer nur eine Hoerprobe gleichzeitig
FAV_LOCK = threading.Lock()
PROBE_KEEP = 200                  # so viele fertige Hoerproben bleiben gespeichert


def load_ratings() -> dict:
    """Bewertungen {Stimme: 1..5}. Die fruehere Favoritenliste (ohne Zahl) zaehlt als 3."""
    try:
        data = json.loads(FAV_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(data, list):
        return {v: 3 for v in data if isinstance(v, str)}
    if isinstance(data, dict):
        return {k: int(v) for k, v in data.items()
                if isinstance(k, str) and isinstance(v, (int, float)) and 1 <= int(v) <= 5}
    return {}


def save_ratings(ratings: dict):
    FAV_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FAV_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(ratings, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, FAV_FILE)


def _voice_names() -> dict:
    return {vid: name for _, items in _voice_groups_raw() for vid, name in items}


def _known_voice(vid: str) -> bool:
    return vid in _voice_names()


def _probe_key(vid: str, text: str) -> str:
    """Eine neue Probe entsteht, wenn sich Stimme, Text, Woerterbuch oder Programmversion aendert."""
    lex = "".join(f"{k}={v}\n" for k, v in load_lexicon(core.voice_language(vid)))
    return hashlib.sha1("\0".join((core.__version__, vid, text, lex)).encode("utf-8")).hexdigest()[:20]


def probe_path(vid: str, text: str) -> Path:
    return PROBE_DIR / f"{_probe_key(vid, text)}.mp3"


def _probe_text_arg() -> str:
    return (request.args.get("text") or PROBE_TEXT).strip()[:300] or PROBE_TEXT


def _clean_filename(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\r\n]+', "_", name).strip() or "Stimme"


class ProbeBusy(Exception):
    pass


def make_probe(vid: str, text: str) -> Path:
    """Hoerprobe als MP3 (64 kbit/s) erzeugen oder aus dem Zwischenspeicher holen."""
    out = probe_path(vid, text)
    if out.exists():
        os.utime(out)
        return out
    if any(j.get("status") == "läuft" for j in jobs.values()):
        raise ProbeBusy("Es läuft gerade ein Auftrag. Hörproben sind währenddessen gesperrt, "
                        "damit dem Rechner nicht der Arbeitsspeicher ausgeht.")
    if memory_tight():
        raise ProbeBusy(f"Zu wenig freier Arbeitsspeicher ({mem_available_mb()} MB). Bitte später noch einmal versuchen.")
    with PROBE_LOCK:
        if out.exists():
            return out
        PROBE_DIR.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="probe-work-"))
        outdir = Path(tempfile.mkdtemp(prefix="probe-out-"))
        model = core.open_voice(vid)
        try:
            files, _ = core.render_audio([(text, None)], model, work, outdir, "Hörprobe", fmt="mp3", kbps=64,
                                         voice_id=vid, lexicon=load_lexicon(core.voice_language(vid)))
            mp3 = next((f for f in files if str(f).lower().endswith(".mp3")), None)
            if mp3 is None:
                raise RuntimeError("Die Hörprobe konnte nicht erzeugt werden.")
            shutil.move(str(mp3), out)
        finally:
            getattr(model, "close", lambda: None)()
            shutil.rmtree(work, ignore_errors=True)
            shutil.rmtree(outdir, ignore_errors=True)
        old = sorted(PROBE_DIR.glob("*.mp3"), key=lambda p: p.stat().st_mtime, reverse=True)[PROBE_KEEP:]
        for p in old:
            p.unlink(missing_ok=True)
    return out


@app.get("/api/probe")
def api_probe():
    vid = request.args.get("voice", "")
    text = _probe_text_arg()
    names = _voice_names()
    if vid not in names:
        return jsonify(error="Unbekannte Stimme."), 400
    try:
        path = make_probe(vid, text)
    except ProbeBusy as e:
        return jsonify(error=str(e)), 409
    except Exception as e:  # Engine-Fehler verstaendlich zurueckgeben
        return jsonify(error=f"Hörprobe fehlgeschlagen: {e}"), 500
    if request.args.get("download") == "1":
        return send_file(path, mimetype="audio/mpeg", as_attachment=True,
                         download_name=_clean_filename(f"Hörprobe - {names[vid]}") + ".mp3")
    return send_file(path, mimetype="audio/mpeg", max_age=0)


@app.get("/api/probe-status")
def api_probe_status():
    text = _probe_text_arg()
    return jsonify(done=[v for v in _voice_names() if probe_path(v, text).exists()])


@app.get("/api/proben.zip")
def api_proben_zip():
    """Alle schon erzeugten Hoerproben zum aktuellen Text als ZIP (MP3-Dateien, benannt nach der Stimme)."""
    text = _probe_text_arg()
    buf, used, count = io.BytesIO(), set(), 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for vid, name in _voice_names().items():
            p = probe_path(vid, text)
            if not p.exists():
                continue
            fn, n = _clean_filename(f"Hörprobe - {name}"), 1
            while fn in used:
                n += 1
                fn = _clean_filename(f"Hörprobe - {name}") + f" ({n})"
            used.add(fn)
            z.write(p, fn + ".mp3")
            count += 1
    if not count:
        return jsonify(error="Es wurden noch keine Hörproben zu diesem Text erzeugt."), 404
    buf.seek(0)
    return send_file(buf, mimetype="application/zip", as_attachment=True, download_name="Hörproben.zip")


@app.post("/api/bewertung")
def api_bewertung():
    vid = request.form.get("voice", "")
    try:
        rating = int(request.form.get("rating", "0"))
    except ValueError:
        rating = -1
    if not _known_voice(vid) or not 0 <= rating <= 5:
        return jsonify(error="Unbekannte Stimme oder ungültige Bewertung."), 400
    with FAV_LOCK:
        ratings = load_ratings()
        if rating:
            ratings[vid] = rating
        else:
            ratings.pop(vid, None)
        save_ratings(ratings)
    return jsonify(ratings=ratings)


_STUDIO_PAGE = """<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Stimmenstudio</title>{{ brand_head }}
<style>body{font-family:system-ui,sans-serif;max-width:52rem;margin:1rem auto;padding:0 1rem;line-height:1.4}
h2{margin:1.4rem 0 .3rem;font-size:1.1rem}ul{list-style:none;padding:0;margin:0}
li{display:flex;flex-wrap:wrap;align-items:center;gap:.4rem;padding:.35rem .3rem;border-bottom:1px solid #ddd}
li.done{background:#f1f8f1}.name{flex:1 1 12rem;min-width:0;overflow-wrap:anywhere}
button{font-size:1.1rem;min-width:2.6rem;padding:.3rem .6rem;cursor:pointer}
.play.done{background:#2e7d32;color:#fff;border-color:#1b5e20}
.h{background:none;border:0;color:#bbb;font-size:1.25rem;min-width:1.7rem;padding:.2rem}.h.on{color:#d81b60}
.msg{font-size:.85rem;color:#a00;flex-basis:100%}textarea{width:100%;height:4.5rem;box-sizing:border-box}
small{color:#555}.bar{display:flex;gap:.6rem;flex-wrap:wrap;align-items:center;margin:.6rem 0}</style></head><body>
{{ brand_logo }}
<h1>Stimmenstudio</h1>
<p><a href="/">← zurück zur Startseite</a> · <a href="/aussprache">Aussprache-Wörterbuch</a></p>
<p>▶ spielt eine kurze Hörprobe (grün = schon erzeugt), ein zweiter Klick (⏹) stoppt sie, die Herzen bewerten die Stimme von 1 bis 5 (noch einmal auf
das gleiche Herz klicken nimmt die Bewertung zurück), ⬇ lädt die Probe als MP3 (64 kbit/s). Bewertete Stimmen stehen
in der Stimmenauswahl ganz oben.</p>
<label for="t">Probetext (leer lassen für den Standardtext):</label>
<textarea id="t" maxlength="300" placeholder="{{ probe }}"></textarea>
<div class="bar"><button type="button" id="sortbtn">Nach Bewertung sortieren</button>
<a id="zip" href="#">Alle erzeugten Hörproben als ZIP laden</a></div>
<p><small>Die erste Hörprobe einer Stimme kann dauern (das Modell muss geladen werden). Fertige Proben werden
gespeichert. Während ein Auftrag läuft, sind neue Hörproben gesperrt. Bei Online-Stimmen geht der Probetext ins Internet.</small></p>
{% for title, items in groups %}<h2>{{ title }}</h2><ul>
{% for vid, name in items %}{% set r = ratings.get(vid, 0) %}<li data-v="{{ vid }}" data-i="{{ loop.index }}" data-rating="{{ r }}" class="{{ 'done' if vid in done }}">
<button type="button" class="play{{ ' done' if vid in done }}" aria-label="Hörprobe abspielen oder stoppen" title="Hörprobe abspielen">▶</button>
<span class="name">{{ name }}</span>
<span class="hearts" role="group" aria-label="Bewertung">{% for n in range(1, 6) %}<button type="button" class="h{{ ' on' if n <= r }}" data-n="{{ n }}" aria-label="{{ n }} von 5">♥</button>{% endfor %}</span>
<button type="button" class="dl" aria-label="Als MP3 herunterladen" title="Als MP3 herunterladen">⬇</button>
<span class="msg"></span></li>
{% endfor %}</ul>{% endfor %}
<script>
const $t = document.getElementById("t");
const txt = () => $t.value.trim();
const q = (vid, extra) => "/api/probe?voice=" + encodeURIComponent(vid) + (txt() ? "&text=" + encodeURIComponent(txt()) : "") + (extra || "");
let cur = null;
function mark(li, on) { li.classList.toggle("done", on); li.querySelector(".play").classList.toggle("done", on); }
function setZip() { document.getElementById("zip").href = "/api/proben.zip" + (txt() ? "?text=" + encodeURIComponent(txt()) : ""); }
async function status() {
  setZip();
  try {
    const r = await fetch("/api/probe-status" + (txt() ? "?text=" + encodeURIComponent(txt()) : ""));
    const d = (await r.json()).done;
    document.querySelectorAll("li[data-v]").forEach(li => mark(li, d.includes(li.dataset.v)));
  } catch (e) {}
}
let tm = null; $t.addEventListener("input", () => { clearTimeout(tm); tm = setTimeout(status, 500); }); setZip();
async function generate(li, btn, signal) {   // Hörprobe erzeugen (oder aus dem Speicher holen); liefert die Antwort oder null
  const msg = li.querySelector(".msg"); msg.textContent = "";
  let old = null; if (btn) { old = btn.textContent; btn.disabled = true; btn.textContent = "…"; }
  try {
    const r = await fetch(q(li.dataset.v), {signal});
    if (!r.ok) { let m = "Fehler"; try { m = (await r.json()).error; } catch (e) {} msg.textContent = m; return null; }
    mark(li, true); return r;
  } catch (e) { if (e.name !== "AbortError") msg.textContent = "Keine Verbindung."; return null; }
  finally { if (btn) { btn.disabled = false; btn.textContent = old; } }
}
let curBtn = null, ctl = null;
function stopAll() {                          // Wiedergabe oder Erzeugung abbrechen, Knopf zurücksetzen
  if (ctl) { ctl.abort(); ctl = null; }
  if (cur) { cur.pause(); cur = null; }
  if (curBtn) { curBtn.textContent = "▶"; curBtn.title = "Hörprobe abspielen"; curBtn = null; }
}
document.addEventListener("click", async (ev) => {
  const li = ev.target.closest("li[data-v]");
  if (ev.target.id === "sortbtn") { sortRows(ev.target); return; }
  if (!li) return;
  const msg = li.querySelector(".msg");
  if (ev.target.classList.contains("h")) {
    const n = +ev.target.dataset.n, now = +li.dataset.rating, rating = (n === now) ? 0 : n;
    const r = await fetch("/api/bewertung", {method: "POST", body: new URLSearchParams({voice: li.dataset.v, rating})});
    if (!r.ok) { msg.textContent = "Konnte nicht gespeichert werden."; return; }
    document.querySelectorAll('li[data-v="' + CSS.escape(li.dataset.v) + '"]').forEach(x => {
      x.dataset.rating = rating; x.querySelectorAll(".h").forEach(h => h.classList.toggle("on", +h.dataset.n <= rating)); });
  } else if (ev.target.classList.contains("play")) {
    const b = ev.target;
    if (curBtn === b) { stopAll(); return; }   // zweiter Klick auf denselben Knopf = Stopp (auch beim Laden)
    stopAll();
    curBtn = b; ctl = new AbortController(); b.textContent = "⏳"; b.title = "Abbrechen";
    msg.textContent = "";
    const r = await generate(li, null, ctl.signal);
    if (curBtn !== b) return;                  // inzwischen gestoppt oder eine andere Probe gestartet
    ctl = null;
    if (!r) { b.textContent = "▶"; b.title = "Hörprobe abspielen"; curBtn = null; return; }
    cur = new Audio(URL.createObjectURL(await r.blob()));
    cur.onended = () => { if (curBtn === b) { b.textContent = "▶"; b.title = "Hörprobe abspielen"; curBtn = null; cur = null; } };
    b.textContent = "⏹"; b.title = "Stopp";
    cur.play().catch(() => { if (curBtn === b) stopAll(); });
  } else if (ev.target.classList.contains("dl")) {
    if (!li.classList.contains("done") && !(await generate(li, ev.target))) return;
    location.href = q(li.dataset.v, "&download=1");
  }
});
function sortRows(btn) {
  const on = btn.dataset.on !== "1"; btn.dataset.on = on ? "1" : "0";
  btn.textContent = on ? "Ursprüngliche Reihenfolge" : "Nach Bewertung sortieren";
  document.querySelectorAll("ul").forEach(ul => {
    const rows = [...ul.children];
    rows.sort((a, b) => on ? (b.dataset.rating - a.dataset.rating) || (a.dataset.i - b.dataset.i) : a.dataset.i - b.dataset.i);
    rows.forEach(r => ul.appendChild(r));
  });
}
</script></body></html>"""


@app.get("/stimmen")
def studio_page():
    names = _voice_names()
    done = {v for v in names if probe_path(v, PROBE_TEXT).exists()}
    return render_template_string(_STUDIO_PAGE, groups=_voice_groups_raw(), ratings=load_ratings(), done=done,
                                  probe=PROBE_TEXT)


def save_playlists(pl: dict):
    PL_FILE.write_text(json.dumps(pl, ensure_ascii=False, indent=1), encoding="utf-8")


def settings_text(job: dict) -> str:
    """Kurzbeschreibung der gewaehlten Einstellungen (damit man spaeter nachvollziehen kann, was eingestellt war)."""
    online = " [online, Text wurde ins Internet gesendet]" if core.is_online(job["voice"]) else ""
    parts = [f"Stimme: {core.voice_label(job['voice'])}{online}",
             "Tempo: " + f"{job['speed']:.2f}".replace(".", ",") + "×"]
    fmt = job["fmt"].upper()
    parts.append(fmt if job["fmt"] == "wav" else f"{fmt} {job['kbps']} kbit/s")
    sp = job["split"]
    parts.append("Aufteilung: " + SPLIT_LABELS.get(sp, f"alle {sp} Minuten"))
    if job.get("ext") == ".pdf" and not job.get("reread_of"):
        ocr = "OCR: " + OCR_MODES.get(job["ocr"], job["ocr"])
        if job["ocr"] != "off":
            ocr += ", Schrift " + OCR_SCRIPTS.get(job["lang"], job["lang"])
        parts.append(ocr)
        if job.get("pages"):
            parts.append("Seiten: " + job["pages"])
    if not job.get("reread_of"):
        parts.append("Textprüfung: " + ("an" if job.get("check", "on") == "on" else "aus"))
        n_skip = len(skip_entries(job))
        if n_skip:
            parts.append(f"Nicht vorlesen: {n_skip} " + ("Eintrag" if n_skip == 1 else "Einträge"))
    parts.append("Hintergrund: " + (f"{job['bgdesc']}, {job['bgvol']} % Lautstärke" if job.get("bg") else "keiner"))
    return " · ".join(parts)


# ------------------------------------------------------------- Dateien
def stem_of(name: str) -> str:
    return core.safe_name(Path(name).stem, 80) or "Hoerbuch"


def file_infos(job_id: str, names):
    infos = []
    for n in names:
        p = OUTPUTS / job_id / n
        if p.is_file():
            infos.append({"name": n, "size": p.stat().st_size})
    return infos


PARAM_KEYS = ("kind", "name", "ext", "voice", "speed", "fmt", "kbps", "split", "pages", "ocr", "lang",
              "bg", "bgvol", "bgdesc", "keep", "check", "settings")
RESUMABLE = ("Fehler", "abgebrochen", "unterbrochen")
_secrets: dict[str, str] = {}   # Archiv-Passwoerter: nur im Arbeitsspeicher, nie in Auftrag, Datei oder Liste


def write_meta(job_id: str, job: dict, state: str):
    """Auftrag auf Platte vermerken. So bleiben auch bei Abbruch, Fehler oder Absturz/Neustart
    die bis dahin fertigen Teile sichtbar und der Auftrag laesst sich fortsetzen
    (state: fertig, abgebrochen, Fehler, unterbrochen)."""
    d = OUTPUTS / job_id
    d.mkdir(parents=True, exist_ok=True)
    meta = {"name": job["name"], "files": [f["name"] for f in job.get("files", [])],
            "note": job.get("note", ""), "base_note": job.get("base_note", job.get("note", "")),
            "source": job.get("source", ""), "ocrfile": job.get("ocrfile", ""),
            "settings": job.get("settings", ""), "took": job.get("took_prev") if state != "fertig" else job.get("took"),
            "state": state, "error": job.get("error", ""), "resume": job.get("resume"), "auto_tries": job.get("auto_tries", 0),
            "params": {k: job[k] for k in PARAM_KEYS if k in job}}
    tmp = d / "meta.json.tmp"
    tmp.write_text(json.dumps(meta), encoding="utf-8")
    os.replace(tmp, d / "meta.json")


def can_resume(job_id: str, job: dict) -> bool:
    return (job.get("status") in RESUMABLE and bool(job.get("voice"))
            and (OUTPUTS / job_id / "work" / "chunks.json").is_file())


def dir_size(path: Path) -> int:
    """Belegter Platz eines Ordners/einer Datei in Bytes (harte Verweise nur einmal gezaehlt)."""
    total, seen = 0, set()
    try:
        if path.is_symlink():
            return 0
        if path.is_file():
            return path.stat().st_size
        for root, dirs, files in os.walk(path):
            for f in files:
                try:
                    st = os.lstat(os.path.join(root, f))
                except OSError:
                    continue
                key = (st.st_dev, st.st_ino)
                if key not in seen:
                    seen.add(key)
                    total += st.st_blocks * 512 if hasattr(st, "st_blocks") else st.st_size
    except OSError:
        pass
    return total


def rmtree_force(path: Path) -> list:
    """Ordner/Datei wirklich loeschen (auch bei gesperrten Rechten). Rueckgabe: Liste der Pfade,
    die sich nicht loeschen liessen (leer = alles weg). Fehler werden nicht mehr verschluckt."""
    failed = []

    def unlink(p):
        try:
            os.unlink(p)
        except OSError:
            try:
                os.chmod(os.path.dirname(p) or ".", 0o700)
                os.unlink(p)
            except OSError:
                failed.append(str(p))

    if not os.path.lexists(path):
        return failed
    if os.path.islink(path) or os.path.isfile(path):
        unlink(path)
        return failed
    for root, dirs, files in os.walk(path, topdown=False):
        for f in files:
            unlink(os.path.join(root, f))
        for d in dirs:
            dp = os.path.join(root, d)
            if os.path.islink(dp):
                unlink(dp)
            else:
                try:
                    os.rmdir(dp)
                except OSError:
                    try:
                        os.chmod(dp, 0o700)
                        os.rmdir(dp)
                    except OSError:
                        failed.append(dp)
    try:
        os.rmdir(path)
    except OSError:
        failed.append(str(path))
    return failed


def remove_files(job_id: str) -> list:
    """Alle Dateien eines Auftrags loeschen. Rueckgabe: nicht loeschbare Pfade (leer = alles weg)."""
    failed = rmtree_force(OUTPUTS / job_id)
    for f in list(UPLOADS.glob(f"{job_id}.*")) + [OUTPUTS / f"{job_id}.mp3", OUTPUTS / f"{job_id}.json"]:
        failed += rmtree_force(f)
    return failed


def human(n: float) -> str:
    return f"{n / 1e9:.1f} GB".replace(".", ",") if n >= 1e9 else f"{n / 1e6:.0f} MB"


def find_orphans() -> list:
    """Daten, die zu keinem Auftrag in der Liste gehoeren (z. B. Reste aelterer Versionen oder
    abgebrochener Laeufe): unsichtbar in der Oberflaeche, aber auf der Platte. Rueckgabe: Liste Pfade."""
    busy = any(j.get("status") in RUNNING or j.get("status") == "wartet" for j in list(jobs.values()))
    known = set(jobs)
    found = []
    try:
        for p in OUTPUTS.iterdir():
            base = p.name if p.is_dir() else p.name.split(".")[0]
            if base in known and not p.name.startswith(".tmp-"):
                continue
            if busy and p.name.startswith(".tmp-"):
                continue
            found.append(p)
        for p in UPLOADS.iterdir():
            if p.name.split(".")[0] not in known:
                found.append(p)
        if not busy:   # waehrend eines Laufs gehoert TMP_DIR dem laufenden Auftrag
            found += list(TMP_DIR.iterdir())
    except OSError:
        pass
    return found


_stat_cache = {"t": 0.0, "data": None}


def storage_stats(force=False) -> dict:
    now = time.time()
    if not force and _stat_cache["data"] and now - _stat_cache["t"] < 30:
        return _stat_cache["data"]
    orph = find_orphans()
    data = {"books": sum(dir_size(OUTPUTS / jid) for jid in list(jobs)),
            "bg": sum(dir_size(p) for p in BG_DIR.iterdir()) if BG_DIR.is_dir() else 0,
            "orphans": sum(dir_size(p) for p in orph), "orphan_count": len(orph)}
    _stat_cache.update(t=now, data=data)
    return data


_size_cache: dict = {}


def job_size(job_id: str) -> int:
    t, v = _size_cache.get(job_id, (0, 0))
    if time.time() - t > 60:
        v = dir_size(OUTPUTS / job_id)
        _size_cache[job_id] = (time.time(), v)
    return v


def restore():
    """Nach einem Neustart: fertige Hoerbuecher wieder in die Liste aufnehmen,
    Reste (halbe Uploads, Zwischendateien) aufraeumen. Alte Einzeldateien
    (<id>.mp3 aus aelteren Versionen) werden in das neue Ordnerformat uebernommen."""
    shutil.rmtree(TMP_DIR, ignore_errors=True)
    for f in OUTPUTS.rglob(".tmp-*"):  # halb geschriebene Teile eines unterbrochenen Auftrags
        f.unlink(missing_ok=True)
    for f in UPLOADS.glob("*"):
        f.unlink(missing_ok=True)
    for mp3 in list(OUTPUTS.glob("*.mp3")):
        job_id = mp3.stem
        name = job_id + ".pdf"
        try:
            name = json.loads((OUTPUTS / f"{job_id}.json").read_text())["name"]
        except Exception:  # noqa: BLE001
            pass
        d = OUTPUTS / job_id
        d.mkdir(exist_ok=True)
        target = d / (stem_of(name) + ".mp3")
        mp3.replace(target)
        (OUTPUTS / f"{job_id}.json").unlink(missing_ok=True)
        (d / "meta.json").write_text(
            json.dumps({"name": name, "files": [target.name]}), encoding="utf-8")
    dirs = [d for d in OUTPUTS.iterdir() if d.is_dir() and (d / "meta.json").exists()]
    for d in sorted(dirs, key=lambda p: p.stat().st_mtime):
        try:
            meta = json.loads((d / "meta.json").read_text())
        except Exception:  # noqa: BLE001
            continue
        state = meta.get("state", "fertig")
        note = meta.get("note", "")
        if state == "unterbrochen":
            note = (note + " " if note else "") + ("Der Auftrag wurde unterbrochen (z. B. Neustart oder "
                    "Stromausfall). Die bis dahin fertigen Teile sind erhalten.")
        jobs[d.name] = {"id": d.name, "name": meta.get("name", d.name), "voice": "", "pages": "",
                        "status": state, "done": 0, "total": 0, "error": meta.get("error", ""),
                        "note": note, "base_note": meta.get("base_note", meta.get("note", "")),
                        "files": file_infos(d.name, meta.get("files", [])),
                        "settings": meta.get("settings", ""), "took": meta.get("took") if state == "fertig" else None,
                        "took_prev": meta.get("took") if state != "fertig" else None,
                        "source": meta.get("source", ""), "ocrfile": meta.get("ocrfile", ""),
                        "resume": meta.get("resume"), "auto_tries": meta.get("auto_tries", 0)}
        jobs[d.name].update(meta.get("params") or {})


restore()

# Temporaere Dateien auf die SD-Karte statt ins RAM (/tmp ist oft ein RAM-Laufwerk)
TMP_DIR.mkdir(exist_ok=True)
tempfile.tempdir = str(TMP_DIR)


# ---------------------------------------------------------------------------
#  Logo, Symbole und Manifest (Browser-Symbol, Symbol fuer iPhone/Android beim Speichern des Links)
# ---------------------------------------------------------------------------
ASSET_DIR = Path(__file__).resolve().parent / "assets"
BRAND_FILES = {
    "logo.svg": "image/svg+xml", "logo-dark.svg": "image/svg+xml", "logo-horizontal.svg": "image/svg+xml",
    "logo-horizontal-dark.svg": "image/svg+xml", "icon.svg": "image/svg+xml",
    "icon-192.png": "image/png", "icon-512.png": "image/png", "icon-maskable-512.png": "image/png",
    "apple-touch-icon.png": "image/png", "favicon-16.png": "image/png", "favicon-32.png": "image/png",
    "favicon.ico": "image/x-icon", "manifest.webmanifest": "application/manifest+json",
}
BRAND_PUBLIC = {"/manifest.webmanifest", "/apple-touch-icon.png", "/apple-touch-icon-precomposed.png", "/favicon.ico"}
BRAND_NAME = "Doc2AudIO"
BRAND_HEAD = Markup(
    '<link rel="icon" type="image/svg+xml" href="/brand/icon.svg">'
    '<link rel="icon" type="image/png" sizes="32x32" href="/brand/favicon-32.png">'
    '<link rel="shortcut icon" href="/favicon.ico">'
    '<link rel="apple-touch-icon" href="/apple-touch-icon.png">'
    '<link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials">'
    '<meta name="theme-color" content="#239B56">'
    f'<meta name="application-name" content="{BRAND_NAME}">'
    f'<meta name="apple-mobile-web-app-title" content="{BRAND_NAME}">')
BRAND_LOGO = Markup(
    f'<a href="/" class="brandlogo" style="display:inline-block"><img src="/brand/logo-horizontal.svg" alt="{BRAND_NAME}" '
    'height="44" style="height:44px;width:auto;display:block"></a>')


def _brand_file(name: str):
    if name not in BRAND_FILES or not (ASSET_DIR / name).is_file():
        abort(404)
    return send_file(ASSET_DIR / name, mimetype=BRAND_FILES[name], max_age=86400)


@app.get("/brand/<name>")
def brand_file(name):
    return _brand_file(name)


@app.get("/manifest.webmanifest")
def brand_manifest():
    return _brand_file("manifest.webmanifest")


@app.get("/apple-touch-icon.png")
@app.get("/apple-touch-icon-precomposed.png")
def brand_apple_icon():
    return _brand_file("apple-touch-icon.png")


@app.get("/favicon.ico")
def brand_favicon():
    return _brand_file("favicon.ico")


@app.context_processor
def _brand_context():
    return {"brand_head": BRAND_HEAD, "brand_logo": BRAND_LOGO, "brand_name": BRAND_NAME}



@app.before_request
def check_auth():
    if not PASSWORD:
        return None
    if request.method == "GET" and (request.path in BRAND_PUBLIC or request.path.startswith("/brand/")):
        return None            # Logo, Symbole und Manifest: Browser holen sie oft ohne Passwort, sie enthalten nichts Geheimes
    auth = request.authorization
    if auth and auth.password == PASSWORD:
        return None
    return Response("Passwort erforderlich", 401,
                    {"WWW-Authenticate": 'Basic realm="Doc2AudIO"'})


LANG_NAMES = {"de": "Deutsch", "en": "Englisch", "fr": "Französisch", "es": "Spanisch", "it": "Italienisch",
              "nl": "Niederländisch", "pl": "Polnisch", "pt": "Portugiesisch", "ru": "Russisch",
              "tr": "Türkisch", "cs": "Tschechisch", "da": "Dänisch", "sv": "Schwedisch", "no": "Norwegisch",
              "fi": "Finnisch", "uk": "Ukrainisch", "el": "Griechisch", "hu": "Ungarisch", "ro": "Rumänisch",
              "zh": "Chinesisch", "ar": "Arabisch", "ja": "Japanisch", "ko": "Koreanisch", "bg": "Bulgarisch",
              "ca": "Katalanisch", "cy": "Walisisch", "fa": "Persisch", "hi": "Hindi", "id": "Indonesisch",
              "is": "Isländisch", "ka": "Georgisch", "kk": "Kasachisch", "lb": "Luxemburgisch", "lt": "Litauisch",
              "lv": "Lettisch", "ml": "Malayalam", "ne": "Nepalesisch", "sk": "Slowakisch", "sl": "Slowenisch",
              "sr": "Serbisch", "sw": "Suaheli", "te": "Telugu", "th": "Thailändisch", "vi": "Vietnamesisch",
              "et": "Estnisch", "eu": "Baskisch", "he": "Hebräisch", "hy": "Armenisch", "sq": "Albanisch",
              "bn": "Bengalisch", "ta": "Tamil", "ur": "Urdu", "mr": "Marathi", "kn": "Kannada", "si": "Singhalesisch",
              "ms": "Malaiisch", "af": "Afrikaans", "ha": "Haussa", "ku": "Kurdisch", "ny": "Nyanja"}
# Piper-Sprachfamilie -> Tesseract-Sprachmodell (Debian-Paket: tesseract-ocr-<code>, "_" wird "-")
TESS_CODES = {"de": "deu", "en": "eng", "fr": "fra", "es": "spa", "it": "ita", "nl": "nld", "pt": "por", "ru": "rus",
              "pl": "pol", "cs": "ces", "sv": "swe", "da": "dan", "no": "nor", "fi": "fin", "uk": "ukr", "el": "ell",
              "hu": "hun", "ro": "ron", "tr": "tur", "ca": "cat", "ar": "ara", "fa": "fas", "zh": "chi_sim",
              "ja": "jpn", "ko": "kor", "hi": "hin", "vi": "vie", "bg": "bul", "sk": "slk", "sl": "slv", "sr": "srp",
              "is": "isl", "kk": "kaz", "ka": "kat", "lt": "lit", "lv": "lav", "ml": "mal", "ne": "nep", "sw": "swa",
              "te": "tel", "th": "tha", "id": "ind", "cy": "cym", "lb": "ltz", "et": "est", "eu": "eus", "he": "heb",
              "hy": "hye", "sq": "sqi", "bn": "ben", "ta": "tam", "ur": "urd", "mr": "mar", "kn": "kan", "si": "sin",
              "ms": "msa", "af": "afr"}
VOICE_PREF = ("de_DE-thorsten-high", "de_DE-thorsten-medium")


def voices():
    return sorted(core.find_voices()) + sorted(core.backend_voices())


def voice_groups():
    """Auswahlliste; bewertete Stimmen (Herzen) stehen ganz oben, die besten zuerst."""
    groups = _voice_groups_raw()
    names = {vid: name for _, items in groups for vid, name in items}
    rated = sorted(((v, r) for v, r in load_ratings().items() if v in names),
                   key=lambda x: (-x[1], names[x[0]].lower()))
    if rated:
        groups = [("❤️ Bewertete Stimmen", [(v, "♥" * r + " " + names[v]) for v, r in rated])] + groups
    return groups


def _voice_groups_raw():
    """Fuer die Auswahl: [(Sprachname, [(ID, Anzeigename), ...]), ...]; Deutsch zuerst."""
    groups = {}
    for vid in core.find_voices():
        code = core.voice_language(vid)
        qual = vid.rsplit("-", 1)[-1] if vid.count("-") >= 2 else ""
        groups.setdefault(code, []).append((vid, f"{core.voice_label(vid)} ({qual}) – {vid}" if qual else vid))
    def order(code):
        fam = code.split("_")[0]
        return (fam != "de", code != "de_DE", LANG_NAMES.get(fam, fam), code)
    out = []
    for code in sorted(groups, key=order):
        fam = code.split("_")[0]
        label = f"Piper (offline) · {LANG_NAMES.get(fam, fam)} ({code})" if code else "Piper (offline)"
        out.append((label, sorted(groups[code], key=lambda x: x[1].lower())))
    # Weitere Engines (nur wenn eingerichtet); Online-Dienste senden den Text ins Internet
    titles = {"edge": "Microsoft Edge (ONLINE – Text geht ins Internet)",
              "azure": "Microsoft Azure (ONLINE – Text geht ins Internet)",
              "gtts": "Google (ONLINE – Text geht ins Internet)",
              "coqui": "Coqui (offline, rechenintensiv)", "hf": "Hugging Face (offline, rechenintensiv)",
              "pocket": "Pocket TTS (offline, KI-Stimmen; Lizenz je Stimme: Jean nur nicht-kommerziell)"}
    extra = {}
    for vid, name in core.backend_voices().items():
        extra.setdefault(core.split_voice(vid)[0], []).append((vid, name))
    for be in ("edge", "azure", "gtts", "coqui", "hf", "pocket"):
        if be in extra:
            items = extra[be]
            if be in ("edge", "azure"):  # deutsche Stimmen zuerst
                items = sorted(items, key=lambda x: (not x[1].startswith("de-"), x[1]))
            out.append((titles[be], items))
    return out


def default_voice():
    have = core.find_voices()
    return next((v for v in VOICE_PREF if v in have), None)


def bg_list():
    return sorted(p.name for p in BG_DIR.iterdir() if p.is_file())


# ----------------------------------------------------------------- OCR
_tess_cache = {"t": 0.0, "langs": []}


def tess_langs() -> list:
    """Installierte Tesseract-Sprachmodelle (z. B. deu, eng, fra); kurz zwischengespeichert."""
    if time.time() - _tess_cache["t"] > 60:
        langs = []
        try:
            out = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=15).stdout
            langs = [x.strip() for x in out.splitlines()[1:] if x.strip() and not x.startswith(("osd", "equ", "script/"))]
        except (OSError, subprocess.SubprocessError):
            pass
        _tess_cache.update(t=time.time(), langs=langs)
    return _tess_cache["langs"]


def ocr_lang_ok(key) -> bool:
    return key in OCR_LANGS or (isinstance(key, str) and key in tess_langs())


def ocr_extra_langs() -> list:
    """Weitere installierte OCR-Sprachen ausser den deutschen Schriften: [(Code, Anzeigename)]."""
    names = {v: LANG_NAMES.get(k, k) for k, v in TESS_CODES.items()}
    skip = set(OCR_LANGS) | {"frk", "deu"}
    return sorted(((c, names.get(c, c)) for c in tess_langs() if c not in skip), key=lambda x: x[1])


def run_ocr(job: dict, src: Path, dst: Path, force: bool):
    """Texterkennung mit ocrmypdf (Anzahl Prozesse ueber OCR_JOBS, Standard 1). Abbrechbar."""
    if not shutil.which("ocrmypdf"):
        raise RuntimeError("ocrmypdf fehlt. Auf dem Pi installieren: "
                           "sudo apt install ocrmypdf tesseract-ocr-deu")
    cmd = ["ocrmypdf", "--jobs", os.environ.get("OCR_JOBS", "1"),
           "-l", OCR_LANGS.get(job.get("lang")) or (job.get("lang") if job.get("lang") in tess_langs() else "deu"),
           "--optimize", "0",
           "--output-type", "pdf", "--force-ocr" if force else "--skip-text"]
    pages = job["pages"]
    if pages:
        first, sep, last = pages.partition("-")
        if sep and not last:
            info = core._pdfinfo(src)[1]
            last = next((ln.split()[1] for ln in info.splitlines() if ln.startswith("Pages:")), "")
        elif not sep:
            last = first
        if last:
            cmd += ["--pages", f"{first}-{last}"]
    cmd += [str(src), str(dst)]
    # ocrmypdf legt grosse Zwischendateien an: auf die SD-Karte, nicht nach /tmp (RAM)
    env = {**os.environ, "TMPDIR": str(dst.parent)}
    core.run_cancellable(cmd, lambda: job.get("cancel"), what="OCR", env=env, should_pause=lambda: is_paused(job))


# -------------------------------------------------------------- Auftrag
def process(job_id: str, job: dict):
    if job.get("reread_of"):
        return process_reread(job_id, job)
    ext = job["ext"]
    is_pdf = ext == ".pdf"
    src = UPLOADS / f"{job_id}{ext}"
    pages = (job["pages"] or None) if is_pdf else None
    mode = job["ocr"] if is_pdf else "off"
    detect = job["split"] == "chapters"
    check = job.get("check", "on") == "on"
    TMP_DIR.mkdir(exist_ok=True)
    cancel = lambda: job.get("cancel")  # noqa: E731

    def get_text(path, path_ext):
        raw = core.read_document(path, path_ext, pages, cancel)
        raw = core.strip_unwanted(raw, skip_entries(job))   # Stempel, Kopfzeilen ... entfernen
        return core.clean_text(core.mark_headings(raw))  # Marken immer setzen: spaeter ggf. Kapitelteilung

    def garbled_message(text):
        share = core.text_quality(text)
        hint = ("Bei Fraktur-Büchern: OCR auf „Immer“ stellen und die Schrift „Fraktur“ wählen. "
                if is_pdf else "")
        return (f"Der Text ergibt kaum zusammenhängende deutsche Wörter (Anteil häufiger Wörter: "
                f"{share:.0%}, bei normalem Text über 20 %). Eine Sprachausgabe würde nur "
                f"Kauderwelsch ergeben. {hint}Bei schlechten Scans hilft ein neuer Scan mit höherer "
                f"Auflösung. Die Prüfung lässt sich im Formular unter „Textprüfung“ abschalten.")

    notes = []
    with tempfile.TemporaryDirectory(dir=TMP_DIR) as tmp:
        tmp = Path(tmp)
        text = "" if (is_pdf and mode == "force") else get_text(src, ext)
        need_ocr, force_flag, ocr_pdf = False, mode == "force", None
        if is_pdf and mode == "force":
            need_ocr = True
        elif is_pdf and mode == "auto":
            if len(text) < 50:
                need_ocr = True
            elif check and core.looks_garbled(text):
                need_ocr, force_flag = True, True  # unbrauchbare Textebene im PDF: neu erkennen
                notes.append("Der Text im PDF war unbrauchbar und wurde neu erkannt.")
        if need_ocr:
            free = shutil.disk_usage(DATA).free
            need = src.stat().st_size * 3 + 300 * 1024 * 1024
            if free < need:
                raise RuntimeError(
                    f"Zu wenig freier Speicherplatz für die Texterkennung "
                    f"(frei: {free // 2**20} MB, nötig: ca. {need // 2**20} MB). "
                    f"Fertige Aufträge löschen oder einen Seitenbereich wählen.")
            memory_gate(job)()
            with heavy_section(job):
                if job.get("cancel"):
                    raise Cancelled()
                job["status"] = "OCR läuft"
                job["since"] = time.time()
                ocr_pdf = tmp / "ocr.pdf"
                run_ocr(job, src, ocr_pdf, force=force_flag)
            job["status"] = "läuft"
            text = get_text(ocr_pdf, ".pdf")
            if job.get("keep", True):  # sofort sichern: die OCR ist der langsamste Schritt
                (OUTPUTS / job_id / "source").mkdir(parents=True, exist_ok=True)
                job["ocrfile"] = stem_of(job["name"]) + " (OCR).pdf"
                shutil.copy2(ocr_pdf, OUTPUTS / job_id / "source" / job["ocrfile"])
                job["source"] = stem_of(job["name"]) + ext
                shutil.copy2(src, OUTPUTS / job_id / "source" / job["source"])
                write_meta(job_id, job, "unterbrochen")
        if len(text) < 50:
            raise RuntimeError(
                "Kaum Text gefunden – vermutlich ein eingescanntes PDF. "
                "Bei der Auswahl „OCR“ auf „Automatisch“ stellen." if is_pdf else
                "In der Datei wurde kaum Text gefunden.")
        if check and core.looks_garbled(text):
            raise RuntimeError(garbled_message(text))

        job["note"] = " ".join(x for x in (job.get("note", ""), *notes) if x)
        chunks = persist_chunks(job_id, job, text, detect, src, ocr_pdf)
    render_job(job_id, job, chunks)


def persist_chunks(job_id: str, job: dict, text: str, detect: bool, src=None, ocr_pdf=None):
    """Text in Abschnitte teilen und alles sichern, was zum Fortsetzen und zum erneuten Vorlesen
    noetig ist (Text, Abschnitte, ggf. Original und OCR-PDF)."""
    chunks = core.make_chapter_chunks(text, detect)
    if core.is_online(job["voice"]):   # Online-Dienste rechnen nach Zeichen ab / haben Kontingente
        n = len(text.replace("\x01", ""))
        info = f"Online-Stimme: etwa {n:,} Zeichen werden an den Dienst gesendet.".replace(",", ".")
        if core.split_voice(job["voice"])[0] == "azure":
            info += " Azure zählt nach Zeichen; im Gratis-Tarif sind 500.000 Zeichen pro Monat frei."
        job["note"] = (job.get("note", "") + " " + info).strip()
    outdir = OUTPUTS / job_id
    work = outdir / "work"
    work.mkdir(parents=True, exist_ok=True)
    tmp_json = work / "chunks.json.tmp"
    tmp_json.write_text(json.dumps(chunks), encoding="utf-8")
    os.replace(tmp_json, work / "chunks.json")
    tmp_txt = outdir / "text.txt.tmp"   # bleibt nach dem Fertigwerden: Grundlage fuer "Erneut vorlesen"
    tmp_txt.write_text(text, encoding="utf-8")
    os.replace(tmp_txt, outdir / "text.txt")
    if job.get("keep", True):
        (outdir / "source").mkdir(exist_ok=True)
        if src is not None and src.is_file():
            job["source"] = stem_of(job["name"]) + job["ext"]
            shutil.copy2(src, outdir / "source" / job["source"])
        if ocr_pdf is not None and ocr_pdf.is_file():
            job["ocrfile"] = stem_of(job["name"]) + " (OCR).pdf"
            shutil.copy2(ocr_pdf, outdir / "source" / job["ocrfile"])
    job["base_note"] = job["note"]
    write_meta(job_id, job, "unterbrochen")
    return chunks


def can_reread(job_id: str, job: dict) -> bool:
    """Gibt es zu diesem fertigen Hoerbuch noch den Text (oder Original/OCR-PDF) zum erneuten Vorlesen?"""
    if job.get("status") != "fertig" or job.get("kind") == "archive" or not job.get("files"):
        return False
    d = OUTPUTS / job_id
    return (d / "text.txt").is_file() or any(
        job.get(k) and (d / "source" / job[k]).is_file() for k in ("ocrfile", "source"))


def load_reread_text(job: dict) -> str:
    sid = job["reread_of"]
    d = OUTPUTS / sid
    if (d / "text.txt").is_file():
        return (d / "text.txt").read_text(encoding="utf-8")
    sj = jobs.get(sid) or {}   # aeltere Hoerbuecher: Text aus gespeichertem OCR-PDF/Original neu lesen
    cancel = lambda: job.get("cancel")  # noqa: E731
    for key in ("ocrfile", "source"):
        name = sj.get(key)
        if name and (d / "source" / name).is_file():
            ext = Path(name).suffix.lower()
            raw = core.read_document(d / "source" / name, ext, (sj.get("pages") or None) if ext == ".pdf" else None, cancel)
            return core.clean_text(core.mark_headings(raw))
    raise RuntimeError("Der Text dieses Hörbuchs ist nicht mehr vorhanden. Bitte die Datei neu hochladen.")


def process_reread(job_id: str, job: dict):
    """Vorhandenes Buch mit anderer Stimme/anderen Einstellungen noch einmal vorlesen (ohne Upload, ohne OCR)."""
    text = load_reread_text(job)
    chunks = persist_chunks(job_id, job, text, job["split"] == "chapters")
    render_job(job_id, job, chunks)


def process_archive(job_id: str, job: dict):
    """Ausgewaehlte fertige Hoerbuecher in ein verschluesseltes 7z-Archiv packen."""
    password = _secrets.pop(job_id, "")
    cancel = lambda: job.get("cancel")  # noqa: E731
    books, total = {}, 0
    for src_id in job["archive_ids"]:
        sj = jobs.get(src_id)
        if not sj or sj.get("status") != "fertig" or not sj.get("files"):
            raise RuntimeError("Ein ausgewähltes Hörbuch ist nicht mehr vorhanden.")
        files = [OUTPUTS / src_id / f["name"] for f in sj["files"]]
        files = [f for f in files if f.is_file()]
        total += sum(f.stat().st_size for f in files)
        title, k = stem_of(sj["name"]), 2
        while title in books:
            title, k = f"{stem_of(sj['name'])} ({k})", k + 1
        books[title] = files
    free = shutil.disk_usage(DATA).free
    if free < total * 1.1 + 50 * 1024 * 1024:
        raise RuntimeError(f"Zu wenig freier Speicherplatz für das Archiv (frei: {free // 2**20} MB, "
                           f"nötig: ca. {int(total * 1.1) // 2**20} MB). Das Archiv ist so groß wie die Hörbücher.")
    archive = OUTPUTS / job_id / job["name"]
    with heavy_section(job):
        core.make_encrypted_7z(archive, books, password, cancel, TMP_DIR)
    job["files"] = file_infos(job_id, [archive.name])
    job["took"] = round(time.time() - job.get("started", time.time()))
    write_meta(job_id, job, "fertig")
    job["status"] = "fertig"


def process_resume(job_id: str, job: dict):
    """Abgebrochenen oder unterbrochenen Auftrag dort fortsetzen, wo er stehen geblieben ist."""
    work = OUTPUTS / job_id / "work"
    chunks = [tuple(c) for c in json.loads((work / "chunks.json").read_text(encoding="utf-8"))]
    render_job(job_id, job, chunks)


def render_job(job_id: str, job: dict, chunks):
    """Sprachausgabe und Codierung (neu oder fortgesetzt). Mit lokaler Stimme (Piper usw.) laeuft immer nur
    ein Auftrag zur Zeit pro Geraet; Online-Stimmen brauchen kaum CPU und laufen ohne Sperre."""
    if _is_online_job(job):
        return _render_job(job_id, job, chunks)
    with heavy_section(job):
        return _render_job(job_id, job, chunks)


def _render_job(job_id: str, job: dict, chunks):
    outdir = OUTPUTS / job_id
    work = outdir / "work"
    work.mkdir(parents=True, exist_ok=True)
    cancel = lambda: job.get("cancel")  # noqa: E731
    prev = job.get("resume") or {}
    job["total"], job["done"] = len(chunks), int(prev.get("next", 0))

    bgs = []
    for name in job.get("bg") or []:
        f = BG_DIR / name
        if not f.is_file():
            raise RuntimeError(f"Die Hintergrunddatei „{name}“ ist nicht mehr vorhanden.")
        bgs.append(f)

    def progress(stage, done, total):
        free_mb = shutil.disk_usage(DATA).free / 1e6
        if free_mb < MIN_FREE_STOP_MB:
            raise RuntimeError(f"Der Speicher ist fast voll (nur noch {human(free_mb * 1e6)} frei). Der Auftrag wurde "
                               "angehalten, damit andere Dienste auf diesem Gerät nicht ausfallen. Erst Platz schaffen.")
        job["done"], job["total"] = done, total
        job["status"] = "läuft" if stage == "sprechen" else "codiert"

    def on_file(paths, st):
        """Ein Teil ist fertig: sofort in der Oberfläche anzeigen und auf Platte vermerken."""
        job["files"] = file_infos(job_id, [p.name for p in paths])
        job["resume"] = {"next": st["next"], "n": st["n"], "info": st["info"], "bg_origin": st.get("bg_origin", 0),
                         "files": [p.name for p in paths if p.suffix.lower() != ".m3u"]}
        write_meta(job_id, job, "unterbrochen")

    res = None
    if prev:
        res = {"next": prev["next"], "n": prev["n"], "info": prev["info"], "bg_origin": prev.get("bg_origin", 0),
               "files": [outdir / n for n in prev["files"]]}
    split = job["split"] if job["split"] in ("none", "chapters") else int(job["split"])
    files, note = core.render_audio(
        chunks, core.open_voice(job["voice"]), work, outdir, stem_of(job["name"]),
        speed=job["speed"], fmt=job["fmt"], kbps=job["kbps"], split=split,
        bg=bgs or None, bgvol=job["bgvol"], album=stem_of(job["name"]),
        voice_id=job["voice"], progress=progress, should_cancel=cancel, on_file=on_file,
        cache=True, resume=res, should_pause=lambda: is_paused(job), before_step=memory_gate(job),
        lexicon=load_lexicon(core.voice_language(job["voice"])))

    names = [p.name for p in files]
    note = " ".join(x for x in (job.get("base_note", ""), note) if x)
    took = round(time.time() - job.get("started", time.time())) + int(job.get("took_prev") or 0)
    job["files"] = file_infos(job_id, names)
    job["note"], job["base_note"], job["took"] = note, note, took
    job["resume"], job["error"] = None, ""
    shutil.rmtree(work, ignore_errors=True)  # Zwischenstand wird nicht mehr gebraucht
    write_meta(job_id, job, "fertig")
    job["status"] = "fertig"


def keep_partial(job_id: str, job: dict) -> bool:
    """Gibt es etwas, das erhalten bleiben soll (fertige Teile, OCR-PDF oder fortsetzbarer Stand)?"""
    return bool(job.get("files") or job.get("ocrfile") or (OUTPUTS / job_id / "work" / "chunks.json").is_file())


AUTO_RESUME_MAX = int(os.environ.get("DOC2AUDIO_AUTO_RESUME") or 3)          # 0 = aus
AUTO_RESUME_DELAY = int(os.environ.get("DOC2AUDIO_AUTO_RESUME_DELAY") or 60)   # Sekunden, verdoppelt sich je Versuch
_TRANSIENT = ("sigkill", "died with", "killed", "code -9", "exit status -9", "137", "cannot allocate",
              "out of memory", "nicht genug speicher", "resource temporarily", "temporarily unavailable",
              "keine stabile verbindung", "name or service not known", "timed out", "connection reset")


def transient_error(msg: str) -> bool:
    """Fehler, die sich meist von selbst erledigen (Prozess wegen Speichermangel beendet, Netzaussetzer)."""
    m = (msg or "").lower()
    return any(x in m for x in _TRANSIENT) or core.is_network_error(m)


def schedule_auto_resume(job_id: str, job: dict, why: str) -> bool:
    """Fortsetzbaren Auftrag nach kurzer Pause automatisch wieder starten (hoechstens AUTO_RESUME_MAX mal)."""
    tries = int(job.get("auto_tries") or 0)
    if AUTO_RESUME_MAX <= 0 or tries >= AUTO_RESUME_MAX or not can_resume(job_id, job):
        return False
    delay = AUTO_RESUME_DELAY * (2 ** tries)
    job["auto_tries"] = tries + 1
    job["auto_retry_at"] = time.time() + delay
    job["auto_why"] = why
    job["status"] = "wartet"
    job["note"] = (job.get("base_note", "") + f" Automatischer Neustart {tries + 1} von {AUTO_RESUME_MAX} ({why}).").strip()
    write_meta(job_id, job, "unterbrochen")

    def go():
        j = jobs.get(job_id)
        if j is not None and j.get("status") == "wartet" and not j.get("cancel") and j.get("auto_retry_at"):
            j.pop("auto_retry_at", None)
            j.pop("started", None)
            j.update(error="", resume_run=True)
            enqueue(job_id)
    t = threading.Timer(delay, go)
    t.daemon = True
    t.start()
    return True


def autoresume_after_restart():
    """Nach einem Neustart des Dienstes (Absturz, Speichermangel, Stromausfall) unterbrochene Auftraege selbst
    wieder aufnehmen. Der Zaehler steht in der Auftragsdatei, damit ein Dauerabsturz nicht endlos weiterlaeuft."""
    for jid, j in list(jobs.items()):
        if j.get("status") == "unterbrochen" and j.get("voice"):
            schedule_auto_resume(jid, j, "Dienst wurde neu gestartet")


def worker(q):
    tame_thread()   # niedrige Prioritaet, reservierte Kerne frei
    while True:
        job_id = q.get()
        job = jobs.get(job_id)
        if job is None or job.get("cancel"):  # wartend geloescht
            _secrets.pop(job_id, None)
            jobs.pop(job_id, None)
            remove_files(job_id)
            q.task_done()
            continue
        resumed = bool(job.pop("resume_run", False))
        try:
            job["status"] = "läuft"
            job["started"] = time.time()
            if job.get("kind") == "archive":
                process_archive(job_id, job)
            elif resumed:
                process_resume(job_id, job)
            else:
                process(job_id, job)
        except Cancelled:
            job["took_prev"] = int(job.get("took_prev") or 0) + round(time.time() - job["started"])
            if keep_partial(job_id, job):  # fertige Teile bleiben erhalten
                job["status"] = "abgebrochen"
                job["note"] = (job.get("base_note", "") + " Abgebrochen. Die bis dahin fertigen Teile "
                               "bleiben erhalten.").strip()
                write_meta(job_id, job, "abgebrochen")
            else:
                jobs.pop(job_id, None)
                remove_files(job_id)
        except Exception as e:  # noqa: BLE001
            job["took_prev"] = int(job.get("took_prev") or 0) + round(time.time() - job.get("started", time.time()))
            err = getattr(e, "stderr", None)
            if isinstance(err, bytes):
                err = err.decode(errors="replace")
            extra = (" | " + err.strip()) if isinstance(err, str) and err.strip() else ""
            job["error"] = (str(e) + extra)[:700]
            job["status"] = "Fehler"
            if keep_partial(job_id, job):  # fertige Teile bleiben erhalten
                kept = "Die bis dahin fertigen Teile sind erhalten." if job.get("files") else "Der Zwischenstand ist gespeichert."
                job["note"] = (job.get("base_note", "") + " " + kept).strip()
                if can_resume(job_id, job):
                    job["error"] += " Mit „Fortsetzen“ geht es später genau dort weiter."
                write_meta(job_id, job, "Fehler")
                if transient_error(str(e) + extra):
                    schedule_auto_resume(job_id, job, "Auftrag war wegen Speichermangel oder Netzproblem abgebrochen")
            else:
                shutil.rmtree(OUTPUTS / job_id, ignore_errors=True)  # halbfertige Dateien entfernen
        finally:
            _secrets.pop(job_id, None)
            # Das hochgeladene PDF wird nicht mehr gebraucht -> Platz sparen
            for f in UPLOADS.glob(f"{job_id}.*"):
                f.unlink(missing_ok=True)
            q.task_done()


threading.Thread(target=worker, args=(todo,), daemon=True).start()
for _i in range(ONLINE_JOBS):
    threading.Thread(target=worker, args=(todo_online,), daemon=True).start()
autoresume_after_restart()   # unterbrochene Auftraege nach einem Neustart selbst wieder aufnehmen

# ------------------------------------------------ Stimmen nach Bedarf laden (offizielle Piper-Sammlung)
VOICE_CACHE = DATA / "voices-catalog.json"
_vdl: dict = {}                 # Stimmen-ID -> {"state", "done", "total", "error"}
_vq: "queue.Queue[str]" = queue.Queue()


def voice_worker():
    while True:
        vid = _vq.get()
        st = _vdl.setdefault(vid, {})
        try:
            st.update(state="lädt", done=0, total=0, error="")
            core.download_voice(vid, core.load_voice_catalog(VOICE_CACHE), core.VOICE_DIR,
                                base_url=core.VOICES_BASE_URL, progress=lambda d, t: st.update(done=d, total=t))
            st["state"] = "fertig"
        except Exception as e:  # noqa: BLE001
            st.update(state="Fehler", error=str(e)[:300])
        finally:
            _vq.task_done()


threading.Thread(target=voice_worker, daemon=True).start()


@app.get("/voices/list")
def voices_list():
    try:
        entries = core.catalog_entries(core.load_voice_catalog(VOICE_CACHE))
    except RuntimeError as e:
        return jsonify(error=str(e)), 502
    have = core.find_voices()
    base = core.VOICE_DIR if core.VOICE_DIR.exists() else core.VOICE_DIR.parent
    for e in entries:
        e["installed"] = e["id"] in have
        e["name_de"] = LANG_NAMES.get(e["family"], e["english"] or e["family"])
    return jsonify(voices=entries, free=shutil.disk_usage(base).free)


@app.get("/voices/status")
def voices_status():
    return jsonify({k: dict(v) for k, v in _vdl.items()})


@app.post("/voices/install")
def voices_install():
    vid = (request.get_json(silent=True) or {}).get("id", "")
    try:
        cat = core.load_voice_catalog(VOICE_CACHE)
    except RuntimeError as e:
        return jsonify(error=str(e)), 502
    if not isinstance(vid, str) or vid not in cat:
        return jsonify(error="Unbekannte Stimme."), 400
    if vid in core.find_voices():
        return jsonify(ok=True)
    if _vdl.get(vid, {}).get("state") in ("wartet", "lädt"):
        return jsonify(ok=True)
    size = next((e["size"] for e in core.catalog_entries({vid: cat[vid]})), 0)
    base = core.VOICE_DIR if core.VOICE_DIR.exists() else core.VOICE_DIR.parent
    free = shutil.disk_usage(base).free
    if free < size * 1.1 + MIN_FREE_STOP_MB * 1e6:
        return jsonify(error=f"Zu wenig freier Speicher: die Stimme braucht ca. {human(size)}, frei sind {human(free)}."), 400
    _vdl[vid] = {"state": "wartet", "done": 0, "total": size, "error": ""}
    _vq.put(vid)
    return jsonify(ok=True)


@app.post("/voices/remove")
def voices_remove():
    vid = (request.get_json(silent=True) or {}).get("id", "")
    if not isinstance(vid, str) or not re.fullmatch(r"[A-Za-z0-9_]+-[A-Za-z0-9_]+-[A-Za-z0-9_]+", vid):
        return jsonify(error="Ungültige Stimme."), 400
    if any(j.get("voice") == vid and (j.get("status") in RUNNING or j.get("status") == "wartet") for j in jobs.values()):
        return jsonify(error="Die Stimme wird gerade von einem Auftrag benutzt."), 409
    freed = core.remove_voice(vid)
    _vdl.pop(vid, None)
    if not freed:
        return jsonify(error="Die Stimme ließ sich nicht entfernen (nicht gefunden oder keine Berechtigung)."), 400
    return jsonify(ok=True, freed=human(freed))

PAGE = """
<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Doc2AudIO – {{ host }}{% if instance %} – {{ instance }} ({{ port }}){% endif %}</title>{{ brand_head }}
<style>
 body{font-family:system-ui,sans-serif;max-width:720px;margin:2rem auto;padding:0 1rem;color:#222}
 h1{font-size:1.5rem} form,.job{border:1px solid #ccc;border-radius:8px;padding:1rem;margin:1rem 0}
 label{display:block;margin:.6rem 0 .2rem;font-weight:600}
 input,select,button{font:inherit;padding:.4rem;max-width:100%}
 button{background:#2a6;color:#fff;border:0;border-radius:6px;padding:.5rem 1rem;cursor:pointer}
 progress{width:100%} .err{color:#b00} small{color:#666}
 .del{background:#c33;padding:.2rem .6rem;margin-left:.6rem;font-size:.85rem}
 .bulk{background:#777;font-size:.9rem}
 fieldset{border:1px solid #ccc;border-radius:6px;margin-top:1rem}
 .file{margin:.6rem 0 0;padding-top:.4rem;border-top:1px solid #eee}
 audio{width:100%}
 .set{color:#666;font-size:.85rem;margin-top:.2rem}
 ol#pltracks li{margin:.2rem 0}
 ol#pltracks button{padding:.1rem .5rem;margin-left:.3rem;background:#777}
</style></head><body>
{{ brand_logo }}
<h1>Dokument zu Hörbuch <small style="font-weight:normal;color:#666">{{ host }}</small></h1>
{% if instance %}<p style="background:#fff3cd;border:1px solid #d9a400;border-radius:6px;padding:.4rem .6rem"><strong>Instanz „{{ instance }}“</strong> · Version {{ version }} · Port {{ port }} · Daten: {{ data_dir }}<br><small>Das ist eine parallele Installation neben einer anderen. Aufträge und Einstellungen sind getrennt von der anderen Seite.</small></p>{% endif %}
{% if not voices %}
<p class="err">Keine Stimme gefunden in {{ voice_dir }}. Stimmen installieren: <code>bash install-doc2audio.sh --voices-only</code></p>
{% endif %}
<form method="post" action="/upload" enctype="multipart/form-data">
 <input type="hidden" name="reread_id" value="">
 <input type="hidden" name="resume_id" value="">
 <div id="rrbanner" hidden style="background:#e8f5ee;border:1px solid #2a6;border-radius:6px;padding:.6rem;margin:.5rem 0">
  <strong id="rrtitle">Erneut vorlesen:</strong> <span id="rrname"></span><br>
  <small id="rrhelp">Der gespeicherte Text wird verwendet: keine Datei, kein Passwort, keine Seitenauswahl und keine OCR nötig. Stimme, Tempo, Format, Aufteilung und Hintergrund frei wählen und „Umwandeln“ drücken.</small><br>
  <button type="button" class="bulk" onclick="cancelReread()">Abbrechen (stattdessen neue Datei hochladen)</button>
 </div>
 <label id="rrfilelabel">Buch-Datei(en) <small>(PDF, EPUB, DOCX, ODT, TXT, HTML, FB2, Markdown; MOBI/AZW3/RTF mit Calibre). <b>Mehrere Dateien auf einmal möglich:</b> jede wird ein eigener Auftrag, alle mit den Einstellungen unten.</small></label>
 <input type="file" name="pdf" id="rrfile" required multiple
        accept=".pdf,.epub,.txt,.md,.markdown,.html,.htm,.xhtml,.docx,.odt,.fb2,.rtf,.mobi,.azw,.azw3,.lit,.pdb">
 <label>Passwort des PDFs <small>(nur bei passwortgeschützten PDFs)</small></label>
 <input type="password" name="pdfpw" autocomplete="off">
 <label>Seiten <small>(optional, z. B. 5-20; nur bei PDFs)</small></label>
 <input name="pages" pattern="[0-9]+(-[0-9]*)?" placeholder="alle">
 <label>Stimme</label>
 <select name="voice" onchange="voiceChanged(this.value)">
  {% for label, items in voice_groups %}<optgroup label="{{ label }}">
   {% for vid, name in items %}<option value="{{ vid }}"{% if vid == default_voice %} selected{% endif %}>{{ name }}</option>{% endfor %}
  </optgroup>{% endfor %}
 </select>

 <fieldset>
  <legend>Ausgabe</legend>
  <label>Sprechgeschwindigkeit: <span id="spv">1,00×</span></label>
  <input type="range" name="speed" min="0.7" max="1.6" step="0.05" value="1.0" style="width:100%"
         oninput="document.getElementById('spv').textContent=Number(this.value).toFixed(2).replace('.',',')+'×'">
  <small>Ändert das Tempo, nicht die Tonhöhe. Bis etwa 1,3× klingt es noch natürlich.</small>
  <label>Dateiformat</label>
  <select name="fmt" id="fmt" onchange="document.getElementById('kbps').disabled=(this.value==='wav')">
   {% for k, label in formats %}<option value="{{ k }}">{{ label }}</option>{% endfor %}
  </select>
  <label>Qualität / Dateigröße</label>
  <select name="kbps" id="kbps">
   <option value="32">Sehr klein – 32 kbit/s (ca. 14 MB pro Stunde)</option>
   <option value="48">Klein – 48 kbit/s (ca. 22 MB pro Stunde)</option>
   <option value="64" selected>Mittel – 64 kbit/s (ca. 29 MB pro Stunde)</option>
   <option value="96">Gut – 96 kbit/s (ca. 43 MB pro Stunde)</option>
   <option value="128">Hoch – 128 kbit/s (ca. 58 MB pro Stunde)</option>
  </select>
  <label>Aufteilen in mehrere Dateien</label>
  <select name="split">
   <option value="none">Nicht teilen (eine Datei)</option>
   <option value="chapters">Nach Kapitelüberschriften (wenn erkannt)</option>
   <option value="15">Alle 15 Minuten</option>
   <option value="30">Alle 30 Minuten</option>
   <option value="60">Alle 60 Minuten</option>
   <option value="120">Alle 120 Minuten</option>
  </select>
 </fieldset>

 <label>Texterkennung (OCR) <small>für eingescannte PDFs, sehr langsam</small></label>
 <select name="ocr">
  <option value="auto">Automatisch (nur wenn das PDF keinen Text hat)</option>
  <option value="off">Aus</option>
  <option value="force">Immer (vorhandenen Text ersetzen)</option>
 </select>
 <label>Schrift für die Texterkennung <small>nur wenn OCR läuft</small></label>
 <select name="lang">
  <option value="deu">Normale Schrift (Antiqua)</option>
  <option value="frk">Fraktur / Altdeutsch gedruckt (frk)</option>
  <option value="frak">Fraktur – anderes Modell (zum Vergleichen)</option>
  <option value="frk+deu">Fraktur und normale Schrift gemischt</option>
  <option value="frak2021">Fraktur – frak2021 (beste Qualität, muss extra installiert werden)</option>
  {% if ocr_extra %}<optgroup label="Weitere installierte Sprachen">
   {% for code, name in ocr_extra %}<option value="{{ code }}">{{ name }} ({{ code }})</option>{% endfor %}
  </optgroup>{% endif %}
 </select>
 <label><input type="checkbox" name="keep" value="1" checked style="width:auto">
  Original und texterkanntes PDF im ZIP mitliefern <small>(braucht Speicherplatz, z. B. bei einem 150-MB-Scan)</small></label>
 <label>Textprüfung <small>stoppt, wenn der Text nur Kauderwelsch ergibt</small></label>
 <select name="check">
  <option value="on">An (empfohlen)</option>
  <option value="off">Aus (trotzdem vorlesen)</option>
 </select>
 <label>Nicht vorlesen (optional) <small>Texte, die sich auf den Seiten wiederholen, z. B. Stempel. Je Zeile ein Eintrag;
  <code>#</code> = Zahl, <code>*</code> = beliebiger Text. Gilt nur für dieses Buch, die Liste für alle Bücher steht
  unter <a href="/nicht-vorlesen">Nicht vorlesen</a>.</small></label>
 <textarea name="skip" rows="3" maxlength="5000" placeholder="Universitätsbibliothek Heidelberg&#10;Seite # von #" style="width:100%;box-sizing:border-box"></textarea>

 <fieldset>
  <legend>Hintergrundton (optional)</legend>
  <small>Wird als Endlosschleife leise unter die Stimme gemischt, z. B. Regen, Wellen oder Musik.
   Mehrere Stücke laufen nacheinander und wiederholen sich dann.</small>
  <label>Hintergrund</label>
  <select name="bgmode" id="bgmode" onchange="bgModeChange()">
   <option value="none">Keiner</option>
   <option value="list">Gespeicherte Playlist</option>
   <option value="pick">Einzelne Stücke auswählen (ein Stück = Endlosschleife)</option>
  </select>
  <div id="bglist" hidden>
   <label>Playlist</label>
   <select name="bgplaylist" id="bgplaylist"></select>
  </div>
  <div id="bgpick" hidden>
   <label>Stücke <small>(mehrere mit Strg- oder Umschalt-Taste; Reihenfolge wie in der Liste)</small></label>
   <select name="bg" multiple size="4" style="width:100%">
    {% for b in bgs %}<option>{{ b }}</option>{% endfor %}
   </select>
  </div>
  <label>Neue Dateien hochladen <small>(mp3, wav, mp4 …, mehrere möglich, werden gespeichert und hinten angehängt)</small></label>
  <input type="file" name="bgfile" multiple accept="audio/*,video/mp4,video/webm">
  <label>Lautstärke des Hintergrunds: <span id="bgv">5 %</span></label>
  <input type="range" name="bgvol" min="5" max="100" step="5" value="5" style="width:100%"
         oninput="document.getElementById('bgv').textContent=this.value+' %'">
  <small>Die Stimme bleibt bei 100 %. Standard 5 %: die Musik läuft ganz leise im Hintergrund.</small>
  {% if bgs %}
  <p><small>Gespeichert:
   {% for b in bgs %}{{ b }} <a href="#" data-name="{{ b }}" onclick="delBg(this.dataset.name);return false">löschen</a>{% if not loop.last %} · {% endif %}{% endfor %}
  </small></p>
  {% endif %}
  <details style="margin-top:.8rem">
   <summary><strong>Playlists anlegen und bearbeiten</strong></summary>
   <label>Bestehende Playlist laden</label>
   <select id="plload" onchange="plLoad()"></select>
   <label>Name der Playlist</label>
   <input id="plname" maxlength="60" placeholder="z. B. Regen und Wellen"
          onkeydown="if(event.key==='Enter'){event.preventDefault();plSave();}">
   <label>Stück hinzufügen</label>
   <select id="pladd">{% for b in bgs %}<option>{{ b }}</option>{% endfor %}</select>
   <button type="button" class="bulk" onclick="plAdd()">Hinzufügen</button>
   <ol id="pltracks"></ol>
   <button type="button" onclick="plSave()">Playlist speichern</button>
   <button type="button" class="del" onclick="plDelete()">Playlist löschen</button>
   <small id="plmsg"></small>
  </details>
 </fieldset>
 <p><button>Umwandeln</button></p>
</form>
<details id="vm" style="margin:1rem 0" ontoggle="if(this.open) loadVoices()"><summary><strong>Stimmen und Sprachen (weitere laden)</strong></summary>
 <p><small>Hier lassen sich Stimmen der offiziellen Piper-Sammlung in vielen Sprachen nach Bedarf laden und wieder entfernen. Eine Stimme belegt etwa 20 bis 120 MB. Jede Stimme hat ihre eigene Lizenz (teils nur für nicht kommerzielle Nutzung), siehe <a href="https://huggingface.co/rhasspy/piper-voices" target="_blank" rel="noopener">huggingface.co/rhasspy/piper-voices</a>. Für Scans in anderen Sprachen muss auch das Tesseract-Sprachpaket installiert sein (<code>sudo apt install tesseract-ocr-eng</code>).</small></p>
 <p><label>Sprache <select id="vlang" onchange="renderVoices()"></select></label>
  <small id="vfree"></small> <small id="vmsg"></small></p>
 <div id="vlist"></div>
 <p><button type="button" class="bulk" id="vreload" hidden onclick="location.reload()">Stimmenauswahl oben aktualisieren (Seite neu laden)</button></p>
</details>
<details id="arch" style="margin:1rem 0"><summary><strong>Verschlüsseltes Archiv (7-Zip)</strong></summary>
{% if sevenzip %}
 <p><small>Fertige Hörbücher in der Liste unten mit „Für Archiv auswählen“ ankreuzen, Passwort vergeben und das Archiv erstellen. Format: .7z mit AES-256, auch die Dateinamen sind verschlüsselt. Das Passwort wird nirgends gespeichert; ohne Passwort lässt sich das Archiv nicht öffnen, und es gibt keine Wiederherstellung.</small></p>
 <p><span id="selcount">Noch nichts ausgewählt.</span> <button type="button" class="bulk" onclick="selAll()">Alle fertigen auswählen</button>
  <button type="button" class="bulk" onclick="selNone()">Auswahl aufheben</button></p>
 <p><label>Passwort (mindestens 8 Zeichen)<br><input type="password" id="apw" autocomplete="new-password"></label></p>
 <p><label>Passwort wiederholen<br><input type="password" id="apw2" autocomplete="new-password"></label></p>
 <p><label>Name des Archivs (optional)<br><input type="text" id="aname" placeholder="Hörbücher"></label></p>
 <p><button type="button" onclick="makeArchive()">Archiv erstellen</button> <small id="amsg"></small></p>
 <p><small>Hinweis: Die Seite läuft ohne Verschlüsselung (http). Das Passwort geht deshalb unverschlüsselt durchs Heimnetz; nur in einem Netz benutzen, dem du vertraust, oder per VPN/HTTPS. Während des Packens ist das Passwort auf diesem Gerät kurz in der Prozessliste sichtbar.</small></p>
{% else %}
 <p><small>Dafür muss 7-Zip installiert sein: <code>sudo apt install 7zip</code> (oder <code>p7zip-full</code>), danach <code>sudo systemctl restart doc2audio</code>.</small></p>
{% endif %}
</details>
<h2>Aufträge</h2>
<p><small id="info"></small> <label class="bulk" title="Mehrere Aufträge gleichzeitig bearbeiten (Online-Stimmen neben einem lokalen Auftrag). Nur für schnelle Rechner mit viel Arbeitsspeicher; auf schwachen Geräten kann der Rechner dadurch sehr zäh werden."><input type="checkbox" id="parallelbox" onchange="setParallel(this.checked)" style="width:auto"> Parallel arbeiten (nur für schnelle Rechner)</label> <button class="bulk" id="pauseallbtn" onclick="pauseAll()" title="Alle laufenden Aufträge anhalten, damit die CPU frei wird">Alle pausieren (Notbremse)</button> <button class="bulk" id="orphbtn" hidden onclick="cleanOrphans()" title="Daten ohne zugehörigen Auftrag in der Liste">Verwaiste Reste löschen</button> <button class="bulk" onclick="delAll()">Alle fertigen löschen (fortsetzbare bleiben)</button></p>
<div id="jobs"></div>
<hr><p><small><a href="/stimmen">Stimmenstudio</a> · <a href="/nicht-vorlesen">Nicht vorlesen</a> · <a href="/aussprache">Aussprache-Wörterbuch</a> · <a href="/alt">Klassische Ansicht für alte Geräte</a> (ohne JavaScript) · Doc2AudIO {{ version }} · freie Software (MIT-Lizenz) · entwickelt mit KI-Unterstützung (Claude, Anthropic) · Sprachausgabe mit Piper</small></p>
<script>
function el(tag, cls, text){
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
let srvOff = 0;
function nowSrv(){ return Date.now()/1000 + srvOff; }
function fmtDur(sec){
  sec = Math.max(0, Math.round(sec));
  const h = Math.floor(sec/3600), m = Math.floor(sec%3600/60), s = sec%60;
  const p = n => String(n).padStart(2, '0');
  return h ? h + ':' + p(m) + ':' + p(s) : m + ':' + p(s);
}
setInterval(() => {
  document.querySelectorAll('.tick').forEach(t => {
    t.textContent = ' – Laufzeit ' + fmtDur(nowSrv() - Number(t.dataset.start));
  });
}, 1000);
function mb(b){ return (b/1048576).toFixed(1).replace('.', ',') + ' MB'; }
const SEVENZ = {{ 'true' if sevenzip else 'false' }};
const sel = new Set(); let finished = [];
function updSel(){
  const e = document.getElementById('selcount'); if (!e) return;
  e.textContent = sel.size ? sel.size + (sel.size > 1 ? ' Hörbücher ausgewählt.' : ' Hörbuch ausgewählt.') : 'Noch nichts ausgewählt.';
}
function selAll(){ finished.forEach(id => sel.add(id)); updSel(); refresh(true); }
function selNone(){ sel.clear(); updSel(); refresh(true); }
async function makeArchive(){
  const m = document.getElementById('amsg'), pw = document.getElementById('apw'), pw2 = document.getElementById('apw2');
  if (!sel.size){ m.textContent = 'Bitte zuerst Hörbücher auswählen.'; return; }
  if (pw.value.length < 8){ m.textContent = 'Das Passwort muss mindestens 8 Zeichen lang sein.'; return; }
  if (pw.value !== pw2.value){ m.textContent = 'Die beiden Passwörter sind nicht gleich.'; return; }
  m.textContent = 'Wird gestartet …';
  try {
    const r = await fetch('/archive', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({ids: [...sel], password: pw.value, name: document.getElementById('aname').value})});
    const j = await r.json();
    if (!r.ok){ m.textContent = j.error || 'Fehler.'; return; }
    pw.value = ''; pw2.value = ''; sel.clear(); updSel();
    m.textContent = 'Das Archiv wird erstellt, siehe Liste unten.'; refresh(true);
  } catch(e){ m.textContent = 'Fehler: ' + e; }
}
const TESS = {{ tess_codes|tojson }};
function voiceChanged(vid){
  const code = TESS[(vid || '').split('_')[0]];
  const f = document.querySelector('form[action="/upload"]').elements['lang'];
  if (code && f && [...f.options].some(o => o.value === code)) f.value = code;   // OCR-Sprache passend zur Stimme
}
let vdata = [], vtimer = null;
function fmtMB(n){ return n >= 1e9 ? (n / 1e9).toFixed(1).replace('.', ',') + ' GB' : Math.round(n / 1e6) + ' MB'; }
async function loadVoices(){
  const m = document.getElementById('vmsg'); m.textContent = 'Stimmenliste wird geladen …';
  try {
    const r = await fetch('/voices/list'); const j = await r.json();
    if (!r.ok){ m.textContent = j.error || 'Fehler.'; return; }
    vdata = j.voices; m.textContent = '';
    document.getElementById('vfree').textContent = ' · Frei: ' + fmtMB(j.free);
    const sel = document.getElementById('vlang'); const keep = sel.value;
    const langs = {}; vdata.forEach(v => { langs[v.family] = v.name_de; });
    sel.innerHTML = '<option value="_inst">Nur installierte</option>' +
      Object.keys(langs).sort((a, b) => (a === 'de' ? -1 : b === 'de' ? 1 : langs[a].localeCompare(langs[b], 'de')))
        .map(k => '<option value="' + k + '">' + langs[k] + ' (' + k + ')</option>').join('');
    sel.value = keep && [...sel.options].some(o => o.value === keep) ? keep : 'de';
    renderVoices(); pollVoices();
  } catch(e){ m.textContent = 'Fehler: ' + e; }
}
async function pollVoices(){
  clearTimeout(vtimer);
  const st = await (await fetch('/voices/status')).json();
  let active = false;
  for (const [id, s] of Object.entries(st)){
    const v = vdata.find(x => x.id === id); if (!v) continue;
    if (s.state === 'fertig' && !v.installed){ v.installed = true; document.getElementById('vreload').hidden = false; }
    v.dl = s; if (s.state === 'wartet' || s.state === 'lädt') active = true;
  }
  renderVoices();
  if (active) vtimer = setTimeout(pollVoices, 1500);
}
function renderVoices(){
  const k = document.getElementById('vlang').value, box = document.getElementById('vlist');
  const list = vdata.filter(v => k === '_inst' ? v.installed : v.family === k)
    .sort((a, b) => a.id.localeCompare(b.id));
  box.innerHTML = '';
  if (!list.length){ box.textContent = k === '_inst' ? 'Noch keine Stimme installiert.' : 'Keine Stimmen.'; return; }
  for (const v of list){
    const row = el('div', 'file');
    const nm = (v.id.split('-')[1] || v.id).replace(/_/g, ' ');
    row.appendChild(el('span', '', nm + ' (' + v.quality.replace('_', '-') + ') · ' + v.code + (v.speakers > 1 ? ' · ' + v.speakers + ' Sprecher' : '') + ' · ' + fmtMB(v.size) + ' '));
    const s = v.dl || {};
    if (s.state === 'wartet' || s.state === 'lädt'){
      row.appendChild(el('small', '', s.state === 'lädt' && s.total ? 'lädt … ' + Math.round(100 * s.done / s.total) + ' %' : 'wartet …'));
    } else if (v.installed){
      const b = el('button', 'del', 'Entfernen'); b.onclick = () => voiceAct('remove', v); row.appendChild(b);
    } else {
      const b = el('button', '', 'Laden'); b.onclick = () => voiceAct('install', v); row.appendChild(b);
      if (s.state === 'Fehler') row.appendChild(el('small', '', ' Fehler: ' + s.error));
    }
    box.appendChild(row);
  }
}
async function voiceAct(what, v){
  if (what === 'remove' && !confirm('Stimme ' + v.id + ' entfernen?')) return;
  const r = await fetch('/voices/' + what, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id: v.id})});
  const j = await r.json();
  if (!r.ok){ document.getElementById('vmsg').textContent = j.error || 'Fehler.'; return; }
  document.getElementById('vmsg').textContent = '';
  if (what === 'remove'){ v.installed = false; v.dl = null; document.getElementById('vreload').hidden = false; renderVoices(); info(); }
  else { v.dl = {state: 'wartet'}; renderVoices(); pollVoices(); }
}
function setField(name, val){
  const f = document.querySelector('form[action="/upload"]').elements[name];
  if (!f || val === undefined || val === null || val === '') return;
  if (f.tagName === 'SELECT' && ![...f.options].some(o => o.value === String(val))) return;  // Wert nicht mehr vorhanden
  f.value = String(val); f.dispatchEvent(new Event('input')); f.dispatchEvent(new Event('change'));
}
function startReread(j){
  const form = document.querySelector('form[action="/upload"]');
  form.elements['reread_id'].value = j.id; form.elements['resume_id'].value = '';
  document.getElementById('rrtitle').textContent = 'Erneut vorlesen:';
  document.getElementById('rrhelp').textContent = 'Der gespeicherte Text wird verwendet: keine Datei, kein Passwort, keine Seitenauswahl und keine OCR nötig. Stimme, Tempo, Format, Aufteilung und Hintergrund frei wählen und „Umwandeln“ drücken.';
  document.getElementById('rrname').textContent = '„' + j.name + '“';
  document.getElementById('rrbanner').hidden = false;
  const fi = document.getElementById('rrfile'); fi.required = false; fi.value = '';
  fi.hidden = true; document.getElementById('rrfilelabel').hidden = true;
  setField('voice', j.voice); setField('speed', j.speed); setField('fmt', j.fmt);
  setField('kbps', j.kbps); setField('split', j.split);
  form.scrollIntoView({behavior: 'smooth'});
}
function startResumeEdit(j){
  const form = document.querySelector('form[action="/upload"]');
  form.elements['resume_id'].value = j.id; form.elements['reread_id'].value = '';
  const parts = (j.files || []).filter(f => !f.name.toLowerCase().endsWith('.m3u')).length;
  document.getElementById('rrtitle').textContent = 'Fortsetzen mit geänderten Einstellungen:';
  document.getElementById('rrname').textContent = '„' + j.name + '“' + (parts ? ' (' + parts + (parts > 1 ? ' Teile' : ' Teil') + ' fertig)' : '');
  document.getElementById('rrhelp').textContent = 'Fertige Teile bleiben unverändert und werden nicht neu berechnet. Alles, was noch fehlt, wird mit den Einstellungen unten erstellt. Datei, Passwort, Seiten und OCR gelten nicht mehr. Dann „Umwandeln“ drücken.';
  document.getElementById('rrbanner').hidden = false;
  const fi = document.getElementById('rrfile'); fi.required = false; fi.value = '';
  fi.hidden = true; document.getElementById('rrfilelabel').hidden = true;
  setField('voice', j.voice); setField('speed', j.speed); setField('fmt', j.fmt);
  setField('kbps', j.kbps); setField('split', j.split); setField('bgvol', j.bgvol);
  const bg = j.bg || [];
  setField('bgmode', bg.length ? 'pick' : 'none');
  const sel = form.elements['bg'];
  if (sel && sel.options) for (const o of sel.options) o.selected = bg.includes(o.value);
  if (typeof bgModeChange === 'function') bgModeChange();
  form.scrollIntoView({behavior: 'smooth'});
}
function cancelReread(){
  const form = document.querySelector('form[action="/upload"]');
  form.elements['reread_id'].value = ''; form.elements['resume_id'].value = '';
  document.getElementById('rrtitle').textContent = 'Erneut vorlesen:';
  document.getElementById('rrbanner').hidden = true;
  const fi = document.getElementById('rrfile'); fi.required = true; fi.hidden = false;
  document.getElementById('rrfilelabel').hidden = false;
}
const cards = {};
function jobLabel(j){
  const parts = (j.files || []).filter(f => !f.name.toLowerCase().endsWith('.m3u'));
  const running = ['läuft', 'OCR läuft', 'codiert', 'wartet'].includes(j.status);
  let label = j.status;
  if (j.kind === 'archive' && running){
    label = 'Verschlüsseltes Archiv wird erstellt …';
  } else if (j.status === 'abgebrochen'){
    label = 'Abgebrochen' + (parts.length ? ' – ' + parts.length + (parts.length > 1 ? ' fertige Teile' : ' fertiger Teil') + ' bleiben erhalten' : '');
  } else if (j.status === 'unterbrochen'){
    label = 'Unterbrochen' + (parts.length ? ' – ' + parts.length + (parts.length > 1 ? ' fertige Teile' : ' fertiger Teil') + ' vorhanden' : '');
  } else if (j.status === 'Fehler' && parts.length){
    label = 'Fehler nach ' + parts.length + (parts.length > 1 ? ' fertigen Teilen' : ' fertigem Teil');
  } else if (j.status === 'läuft' && j.total){
    label = 'Sprachausgabe läuft (' + j.done + '/' + j.total + ')' + (parts.length ? ' – ' + parts.length + (parts.length > 1 ? ' Teile' : ' Teil') + ' schon fertig' : '');
  } else if (j.status === 'codiert'){
    label = 'Audiodatei wird erstellt' + (j.total > 1 ? ' (' + j.done + '/' + j.total + ')' : ' …');
  } else if (j.status === 'wartet' && j.wait_reason){
    label = 'wartet – ' + j.wait_reason;
  }
  if (j.paused_view) label += ' – PAUSIERT (CPU frei)';
  if (j.throttle) label += ' – ' + j.throttle;
  return label;
}

// Laufende Wiedergabe darf nie durch das regelmäßige Aktualisieren unterbrochen werden.
function isPlaying(card){
  return [...card.querySelectorAll('audio')].some(a => !a.paused && !a.ended);
}
function saveAudio(card){
  return [...card.querySelectorAll('audio')].filter(a => a.currentTime > 0 && !a.ended)
    .map(a => ({src: a.getAttribute('src'), t: a.currentTime, v: a.volume, r: a.playbackRate}));
}
function restoreAudio(node, saved){
  for (const sv of saved){
    const a = [...node.querySelectorAll('audio')].find(x => x.getAttribute('src') === sv.src);
    if (!a) continue;
    a.preload = 'metadata'; a.volume = sv.v; a.playbackRate = sv.r;
    a.addEventListener('loadedmetadata', () => { try { a.currentTime = sv.t; } catch(e){} }, {once: true});
  }
}
// Nur Fortschritt und Statuszeile auffrischen, den Rest der Karte (Player) unangetastet lassen
function patchLive(card, j){
  const p = card.querySelector('progress');
  if (p && j.total){ p.max = j.total; p.value = j.done; }
  const lab = card.querySelector('.jlab');
  if (lab && lab.firstChild && lab.firstChild.nodeType === 3 && ['läuft', 'codiert'].includes(j.status)){
    lab.firstChild.nodeValue = jobLabel(j);
  }
}

function buildCard(j){
  const d = el('div', 'job');
  d.appendChild(el('strong', '', j.name));
  d.appendChild(document.createElement('br'));
  const parts = (j.files || []).filter(f => !f.name.toLowerCase().endsWith('.m3u'));
  const running = ['läuft', 'OCR läuft', 'codiert', 'wartet'].includes(j.status);
  const label = jobLabel(j);
  const lab = el('span', 'jlab', label); d.appendChild(lab);
  if (j.size) d.appendChild(el('span', 'set', ' · belegt ' + (j.size >= 1e9 ? (j.size / 1e9).toFixed(1).replace('.', ',') + ' GB' : Math.round(j.size / 1e6) + ' MB')));
  if (j.started && ['läuft', 'OCR läuft', 'codiert'].includes(j.status)){
    const t = el('span', 'tick'); t.dataset.start = j.started;
    t.textContent = ' – Laufzeit ' + fmtDur(nowSrv() - j.started); lab.appendChild(t);
  } else if (j.status === 'fertig' && j.took != null){
    lab.textContent = 'fertig – Dauer ' + fmtDur(j.took);
  }
  if ((j.status === 'läuft' || j.status === 'codiert') && j.total){
    const p = el('progress'); p.max = j.total; p.value = j.done; d.appendChild(p);
  }
  if (j.settings){ d.appendChild(el('div', 'set', 'Einstellungen: ' + j.settings)); }
  if (j.note){ const n = el('div', '', j.note); n.style.color = '#666'; n.style.fontSize = '.9rem'; d.appendChild(n); }
  if (j.error){ d.appendChild(el('div', 'err', j.error)); }
  if ((j.files && j.files.length) || j.source || j.ocrfile){
    if (running && parts.length){ d.appendChild(el('div', 'set', 'Bereits fertige Teile (der Auftrag läuft weiter):')); }
    if (j.files && j.files.length && (j.files.length > 1 || j.source || j.ocrfile)){
      const z = el('a', '', 'Alles als ZIP herunterladen (' + j.files.length + (j.files.length > 1 ? ' Dateien' : ' Datei')
        + (j.source ? ', mit Original' + (j.ocrfile ? ', texterkanntem PDF' : '') + ' und Einstellungen' : '') + ')');
      z.href = '/download/' + j.id + '?zip=1'; d.appendChild(el('div')).appendChild(z);
    }
    if (j.ocrfile){
      const q = el('a', '', 'Texterkanntes PDF herunterladen (' + j.ocrfile + ') – für erneutes Vorlesen ohne OCR');
      q.href = '/source/' + j.id + '?ocr=1'; d.appendChild(el('div')).appendChild(q);
    }
    if (j.source){
      const o = el('a', '', 'Original herunterladen (' + j.source + ')');
      o.href = '/source/' + j.id; d.appendChild(el('div')).appendChild(o);
    }
    for (const f of (j.files || [])){
      const row = el('div', 'file');
      row.appendChild(el('span', '', f.name + ' (' + mb(f.size) + ') – '));
      const a = el('a', '', 'Herunterladen');
      const url = '/download/' + j.id + '/' + encodeURIComponent(f.name);
      a.href = url; row.appendChild(a);
      if (!['m3u', '7z', 'zip'].some(x => f.name.toLowerCase().endsWith('.' + x))){
        const au = el('audio'); au.controls = true; au.preload = 'none'; au.src = url + '?inline=1';
        const why = el('small', '', ''); let stall = null;
        au.addEventListener('error', () => {
          const e = au.error, code = e ? e.code : 0;
          why.textContent = ' ⚠ Wiedergabe abgebrochen: ' + ({1: 'vom Browser abgebrochen', 2: 'Netzwerkfehler (Verbindung zum Gerät unterbrochen)',
            3: 'Datei nicht lesbar (Decodierfehler)', 4: 'Quelle/Format nicht unterstützt'}[code] || 'unbekannter Fehler') + ' (Code ' + code + ')';
        });
        au.addEventListener('waiting', () => { clearTimeout(stall); stall = setTimeout(() => { why.textContent = ' … wartet auf Daten vom Gerät (Netzwerk langsam oder Gerät ausgelastet?)'; }, 3000); });
        for (const ev of ['playing', 'pause', 'ended']) au.addEventListener(ev, () => { clearTimeout(stall); if (!why.textContent.includes('⚠')) why.textContent = ''; });
        row.appendChild(au); row.appendChild(why);
      }
      d.appendChild(row);
    }
  }
  if (SEVENZ && j.status === 'fertig' && j.kind !== 'archive' && j.files && j.files.length){
    const lb = el('label', 'set'); const cb = document.createElement('input');
    cb.type = 'checkbox'; cb.style.width = 'auto'; cb.checked = sel.has(j.id);
    cb.onchange = () => { if (cb.checked) sel.add(j.id); else sel.delete(j.id); updSel(); };
    lb.appendChild(cb); lb.appendChild(document.createTextNode(' Für Archiv auswählen'));
    d.appendChild(lb); d.appendChild(document.createElement('br'));
  }
  if (j.rereadable){
    const rr = el('button', '', 'Erneut vorlesen …');
    rr.title = 'Mit anderer Stimme oder anderen Einstellungen noch einmal vorlesen, ohne die Datei neu hochzuladen';
    rr.onclick = () => startReread(j);
    d.appendChild(rr); d.appendChild(document.createTextNode(' '));
  }
  if (j.resumable){
    const re = el('button', '', 'Einstellungen ändern …');
    re.title = 'Fortsetzen, aber den Rest mit anderer Stimme, anderem Tempo, Format usw. erstellen; fertige Teile bleiben';
    re.onclick = () => startResumeEdit(j);
    d.appendChild(re); d.appendChild(document.createTextNode(' '));
    const r = el('button', '', 'Fortsetzen');
    r.title = 'Dort weitermachen, wo der Auftrag stehen geblieben ist';
    r.onclick = async () => { await fetch('/resume/' + j.id, {method:'POST'}); refresh(); };
    d.appendChild(r); d.appendChild(document.createTextNode(' '));
  }
  if (['läuft', 'OCR läuft', 'codiert'].includes(j.status)){
    const pb = el('button', '', j.paused ? 'Weiter' : 'Pause');
    pb.title = 'Auftrag anhalten, damit die CPU frei wird (fertige Teile bleiben); „Weiter“ setzt ihn fort';
    pb.onclick = async () => { await fetch('/pause/' + j.id, {method: 'POST'}); refresh(); };
    d.appendChild(pb); d.appendChild(document.createTextNode(' '));
  }
  const b = el('button', 'del', running ? 'Abbrechen' : 'Löschen');
  b.onclick = () => del(j.id, j.name, running);
  d.appendChild(b);
  return d;
}
// Karten werden nur neu gebaut, wenn sich der Auftrag geaendert hat. So wird ein laufender
// Audio-Player nicht alle paar Sekunden zerstoert (frueher: Wiedergabe brach staendig ab).
async function refresh(force){
  const r = await fetch('/jobs'); const list = await r.json();
  finished = list.filter(j => j.status === 'fertig' && j.kind !== 'archive' && j.files && j.files.length).map(j => j.id);
  for (const id of [...sel]) if (!finished.includes(id)) sel.delete(id);
  updSel();
  const st = Number(r.headers.get('X-Server-Time')); if (st) srvOff = st - Date.now()/1000;
  const box = document.getElementById('jobs');
  if (!list.length){
    box.innerHTML = '<p><small>Noch nichts.</small></p>';
    for (const k in cards) delete cards[k];
    return;
  }
  if (!box.querySelector('.job')) box.innerHTML = '';
  const seen = new Set();
  list.forEach((j, i) => {
    seen.add(j.id);
    const sig = JSON.stringify(j);
    let c = cards[j.id];
    if (c && c.sig !== sig && force !== true && isPlaying(c.el)){
      patchLive(c.el, j);   // Wiedergabe läuft: Karte bleibt, wird nach dem Anhalten aktualisiert
    } else if (!c || c.sig !== sig || force === true){
      const saved = c ? saveAudio(c.el) : [];
      const node = buildCard(j);
      restoreAudio(node, saved);
      if (c) c.el.replaceWith(node);
      c = cards[j.id] = {el: node, sig: sig};
    }
    const cur = box.children[i];
    if (cur !== c.el) box.insertBefore(c.el, cur || null);
  });
  for (const id in cards){
    if (!seen.has(id)){ cards[id].el.remove(); delete cards[id]; }
  }
}
async function del(id, name, running){
  const q = running ? '„' + name + '“ abbrechen? Bereits fertige Teile bleiben erhalten und lassen sich danach löschen oder herunterladen.'
                    : '„' + name + '“ wirklich löschen?';
  if (!confirm(q)) return;
  const r = await fetch('/delete/' + id, {method:'POST'});
  if (!r.ok){ try { alert((await r.json()).error || 'Löschen fehlgeschlagen.'); } catch(e){ alert('Löschen fehlgeschlagen.'); } }
  refresh(); info();
}
async function delAll(){
  if (!confirm('Alle beendeten Aufträge samt Audiodateien löschen? Fortsetzbare (abgebrochene, unterbrochene) bleiben erhalten.')) return;
  const r = await fetch('/delete-finished', {method:'POST'});
  if (!r.ok){ try { alert((await r.json()).error || 'Löschen fehlgeschlagen.'); } catch(e){ alert('Löschen fehlgeschlagen.'); } }
  refresh(); info();
}
async function setParallel(on){
  await fetch('/settings/parallel', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({on: on})});
  info();
}
async function pauseAll(){
  await fetch('/pause-all', {method: 'POST'}); info(); refresh(true);
}
async function cleanOrphans(){
  if (!confirm('Daten löschen, die zu keinem Auftrag in der Liste gehören (Reste älterer Versionen oder abgebrochener Läufe)? Hörbücher in der Liste bleiben unberührt.')) return;
  const r = await fetch('/storage/cleanup', {method:'POST'}); const j = await r.json();
  alert(j.ok ? 'Aufgeräumt: ' + j.freed_text + ' freigegeben.' : (j.error || 'Aufräumen teilweise fehlgeschlagen.'));
  info();
}
async function info(){
  try { const r = await fetch('/info'); const i = await r.json();
        const e = document.getElementById('info');
        e.textContent = 'Freier Speicher: ' + i.free_gb + ' GB von ' + i.total_gb + ' GB · Hörbücher: ' + i.books + ' · Hintergrundtöne: ' + i.bg + (i.parallel ? ' · parallel: 1 lokaler + bis zu ' + i.online_jobs + ' Online-Aufträge' : ' · Aufträge laufen nacheinander');
        document.getElementById('parallelbox').checked = !!i.parallel;
        const pa = document.getElementById('pauseallbtn');
        pa.textContent = i.paused_all ? 'Alle fortsetzen' : 'Alle pausieren (Notbremse)';
        e.textContent += ' · CPU-Last ' + i.load + ' bei ' + i.cpus + ' Kern(en) · RAM frei ' + i.mem_free_mb + ' MB' + (i.mem_tight ? ' · ⚠ Speicher knapp, neue Schritte warten' : '');
        const b = document.getElementById('orphbtn');
        if (i.orphan_bytes > 20e6){ b.hidden = false; b.textContent = 'Verwaiste Reste löschen (' + i.orphans + ')'; } else { b.hidden = true; }
        } catch(e){}
}
async function delBg(name){
  if (!confirm('Hintergrundton „' + name + '“ löschen?')) return;
  await fetch('/bg-delete/' + encodeURIComponent(name), {method:'POST'}); location.reload();
}
let PL = {{ playlists|tojson }};
let plCur = [];
function bgModeChange(){
  const m = document.getElementById('bgmode').value;
  document.getElementById('bglist').hidden = (m !== 'list');
  document.getElementById('bgpick').hidden = (m !== 'pick');
}
function plSelects(selectName){
  const names = Object.keys(PL).sort();
  const a = document.getElementById('bgplaylist'), l = document.getElementById('plload');
  const keepA = selectName || a.value;
  a.innerHTML = ''; l.innerHTML = '';
  const neu = el('option', '', '– neue Playlist –'); neu.value = ''; l.appendChild(neu);
  if (!names.length){ const o = el('option', '', 'Noch keine Playlist – unten anlegen'); o.value = ''; a.appendChild(o); }
  for (const n of names){
    const o1 = el('option', '', n + ' (' + PL[n].length + ' Stücke)'); o1.value = n; a.appendChild(o1);
    const o2 = el('option', '', n); o2.value = n; l.appendChild(o2);
  }
  if (keepA && PL[keepA]){ a.value = keepA; l.value = keepA; }
}
function plRender(){
  const ol = document.getElementById('pltracks'); ol.innerHTML = '';
  plCur.forEach((t, i) => {
    const li = el('li', '', t);
    for (const [txt, fn] of [['↑', () => { if (i > 0){ [plCur[i-1], plCur[i]] = [plCur[i], plCur[i-1]]; plRender(); } }],
                             ['↓', () => { if (i < plCur.length-1){ [plCur[i+1], plCur[i]] = [plCur[i], plCur[i+1]]; plRender(); } }],
                             ['✕', () => { plCur.splice(i, 1); plRender(); }]]){
      const b = el('button', '', txt); b.type = 'button'; b.onclick = fn; li.appendChild(b);
    }
    ol.appendChild(li);
  });
}
function plLoad(){
  const n = document.getElementById('plload').value;
  document.getElementById('plname').value = n;
  plCur = n ? PL[n].slice() : [];
  plRender();
}
function plAdd(){
  const v = document.getElementById('pladd').value;
  if (v){ plCur.push(v); plRender(); }
}
function plMsg(t){ document.getElementById('plmsg').textContent = ' ' + t; }
async function plSave(){
  const name = document.getElementById('plname').value.trim();
  if (!name || !plCur.length){ plMsg('Bitte einen Namen eingeben und mindestens ein Stück hinzufügen.'); return; }
  const r = await fetch('/playlist', {method:'POST', headers:{'Content-Type':'application/json'},
                                      body: JSON.stringify({name: name, tracks: plCur})});
  if (!r.ok){ plMsg('Speichern fehlgeschlagen.'); return; }
  PL = (await r.json()).playlists; plSelects(name); plMsg('Gespeichert.');
}
async function plDelete(){
  const name = document.getElementById('plload').value;
  if (!name){ plMsg('Zuerst oben eine bestehende Playlist laden.'); return; }
  if (!confirm('Playlist „' + name + '“ löschen? (Die Tondateien bleiben erhalten.)')) return;
  const r = await fetch('/playlist-delete', {method:'POST', headers:{'Content-Type':'application/json'},
                                             body: JSON.stringify({name: name})});
  if (r.ok){ PL = (await r.json()).playlists; plSelects(''); plCur = []; plRender();
             document.getElementById('plname').value = ''; plMsg('Gelöscht.'); }
}
plSelects(''); plRender(); bgModeChange();
refresh(); info(); setInterval(refresh, 4000); setInterval(info, 30000);
</script></body></html>
"""

FORMAT_LABELS = {
    "mp3": "MP3 (läuft überall)",
    "m4a": "M4A / AAC (Hörbuch-Apps, iPhone)",
    "opus": "Opus (sehr klein, moderne Player)",
    "wav": "WAV (unkomprimiert, sehr groß)",
}


@app.errorhandler(Exception)
def unexpected_error(e):
    """Unerwarteter Programmfehler: im Log festhalten und die Ursache lesbar anzeigen, damit sich
    ein Fehler ohne Terminal melden laesst (statt nur 'Internal Server Error')."""
    if isinstance(e, HTTPException):
        return e
    app.logger.exception("Unerwarteter Fehler bei %s %s", request.method, request.path)
    detail = "\n".join(traceback.format_exc().strip().splitlines()[-14:])
    short = f"{type(e).__name__}: {str(e)[:300]}"
    json_routes = ("/jobs", "/info", "/voices", "/storage", "/archive", "/resume", "/delete")
    if request.method == "POST" or request.path.startswith(json_routes):
        return jsonify(error=f"Interner Fehler: {short}. Einzelheiten stehen im Protokoll des Dienstes.", detail=detail), 500
    return (f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Fehler</title><h2>Das hat nicht geklappt (interner Fehler)</h2>"
            f"<p><strong>{html.escape(short)}</strong></p>"
            f"<p>Bitte den folgenden Text kopieren und mitschicken:</p>"
            f"<pre style='white-space:pre-wrap;background:#f4f4f4;padding:.6rem;border-radius:6px'>"
            f"{html.escape(request.method + ' ' + request.path + chr(10) + detail)}</pre>"
            f"<p><a href='/'>Zurück zur Seite</a></p>"), 500


@app.errorhandler(400)
def bad_request(e):
    msg = html.escape(getattr(e, "description", "") or "Ungültige Anfrage.")
    return (f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Fehler</title><p><strong>Das hat nicht geklappt:</strong> {msg}</p>"
            f"<p><a href='/'>Zurück zur Seite</a></p>"), 400


@app.get("/")
def index():
    if _legacy_browser() and not request.args.get("full"):
        return redirect("/alt")  # alte Geraete/Browser bekommen die klassische Ansicht
    formats = [(k, FORMAT_LABELS[k]) for k in core.available_formats()]
    return render_template_string(PAGE, voices=voices(), voice_groups=voice_groups(), default_voice=default_voice(),
                                  voice_dir=core.VOICE_DIR,
                                  bgs=bg_list(), formats=formats, host=HOST,
                                  playlists=load_playlists(), version=core.__version__,
                                  sevenzip=bool(core.find_7z()), ocr_extra=ocr_extra_langs(), tess_codes=TESS_CODES,
                                  instance=INSTANCE, port=PORT, data_dir=str(DATA))


# ------------------------------------------------------------------ Klassische Ansicht (ohne JavaScript)
# Fuer alte Geraete und Browser (z. B. iPod touch 2. Generation mit iOS 4, iPad 1, alte Android-Geraete,
# Internet Explorer): nur HTML 4 und Formulare, kein JavaScript, keine modernen CSS-Funktionen. Alles ausser
# der Dateiauswahl zum Hochladen funktioniert dort; Mobile Safari kann Dateien erst ab iOS 6 auswaehlen.
OLD_IOS = re.compile(r"(iPhone|iPod|iPad).*? OS (\d+)_")
OLD_OTHER = re.compile(r"MSIE |Trident/|Android [1-4]\.")


def _legacy_browser() -> bool:
    """Braucht dieses Geraet die klassische Ansicht? (iOS bis 10, Internet Explorer, Android bis 4)"""
    ua = request.headers.get("User-Agent", "")
    m = OLD_IOS.search(ua)
    return bool((m and int(m.group(2)) <= 10) or OLD_OTHER.search(ua))


_ALT_CSS = (
    "body{font-family:Helvetica,Arial,sans-serif;margin:8px;font-size:17px;background:#fff;color:#000}"
    "h1{font-size:22px;margin:4px 0}h2{font-size:19px}a{color:#06c}"
    ".nav a{display:inline-block;margin:2px 10px 6px 0}"
    ".job{border:1px solid #999;padding:8px;margin:10px 0}.set{font-size:12px;color:#555}"
    ".err{color:#b00}.note{font-size:13px;color:#555}.f{margin-top:10px}"
    ".btn{display:block;padding:12px;margin:6px 0;border:1px solid #06c;text-align:center;text-decoration:none;"
    "background:#f4f8fc;font-size:17px;width:100%;color:#06c;-webkit-box-sizing:border-box;box-sizing:border-box}"
    ".danger{border-color:#b00;color:#b00;background:#fff4f4}"
    "audio{width:100%}select,input,textarea{font-size:17px;width:100%;margin:2px 0 8px 0;"
    "-webkit-box-sizing:border-box;box-sizing:border-box}"
    "input.chk{width:auto}.box{background:#fff3cd;border:1px solid #d9a400;padding:6px;margin:8px 0}"
    ".bar{height:10px;background:#ddd;margin:4px 0}.bar div{height:10px;background:#2a6}"
)


def _alt_page(title: str, body: list, refresh: int = 0) -> Response:
    e = html.escape
    out = ['<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">',
           '<html><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1.0">']
    if refresh:
        out.append(f'<meta http-equiv="refresh" content="{int(refresh)}">')
    out += [f"<title>{e(HOST)} {e(title)}</title>{BRAND_HEAD}<style>{_ALT_CSS}</style></head><body>",
            f'<a href="/alt"><img src="/brand/logo-horizontal.svg" alt="{BRAND_NAME}" height="40"></a>',
            f"<h1>{e(HOST)} Hörbücher{(' – Instanz ' + e(INSTANCE)) if INSTANCE else ''}</h1>",
            '<div class="nav"><a href="/alt">Liste</a> <a href="/alt/neu">Neues Buch</a> '
            '<a href="/alt/archiv">Archiv (7z)</a> <a href="/?full=1">Vollständige Ansicht</a></div>']
    out += body
    out.append(f'<p class="set">Klassische Ansicht · Version {e(core.__version__)}</p></body></html>')
    return Response("\n".join(out), mimetype="text/html")


def _alt_msg(title: str, text: str, back: str = "/alt") -> Response:
    return _alt_page(title, [f"<h2>{html.escape(title)}</h2>", f"<p>{html.escape(text)}</p>",
                             f'<a class="btn" href="{back}">Zurück</a>'])


def _job_label_py(j: dict) -> str:
    """Statuszeile (wie in der JavaScript-Ansicht)."""
    parts = [f for f in (j.get("files") or []) if not f["name"].lower().endswith(".m3u")]
    st, n = j.get("status", ""), len(parts)
    if st in RUNNING and is_paused(j):
        return "PAUSIERT (CPU frei)"
    if j.get("throttle"):
        return "Läuft – " + j["throttle"]
    if j.get("kind") == "archive" and st in RUNNING + ("wartet",):
        return "Verschlüsseltes Archiv wird erstellt …"
    if st == "abgebrochen":
        return "Abgebrochen" + (f" – {n} fertige Teile bleiben erhalten" if n > 1 else " – 1 fertiger Teil bleibt erhalten" if n else "")
    if st == "unterbrochen":
        return "Unterbrochen" + (f" – {n} fertige Teile vorhanden" if n > 1 else " – 1 fertiger Teil vorhanden" if n else "")
    if st == "Fehler":
        return "Fehler" + (f" nach {n} fertigen Teilen" if n > 1 else " nach 1 fertigem Teil" if n else "")
    if st == "läuft" and j.get("total"):
        return f"Sprachausgabe läuft ({j.get('done', 0)}/{j['total']})" + (f" – {n} Teil(e) schon fertig" if n else "")
    if st == "codiert":
        return "Audiodatei wird erstellt"
    if st == "wartet":
        r = wait_reason(j.get("id", ""), j)
        return "wartet – " + r if r else "wartet"
    if st == "fertig" and j.get("took") is not None:
        return f"fertig – Dauer {int(j['took']) // 60} min {int(j['took']) % 60} s"
    return st


def _opts(pairs, selected) -> str:
    e = html.escape
    return "".join(f'<option value="{e(str(v))}"{" selected" if str(v) == str(selected) else ""}>{e(str(t))}</option>'
                   for v, t in pairs)


def _alt_settings_fields(job: dict = None) -> str:
    """Auswahlfelder fuer Stimme, Tempo, Format, Qualitaet und Aufteilung (vorbelegt aus dem Auftrag)."""
    e = html.escape
    job = job or {}
    cur_voice = job.get("voice") if job.get("voice") in voices() else default_voice()
    groups = []
    for label, items in voice_groups():
        groups.append(f'<optgroup label="{e(label)}">' + _opts(items, cur_voice) + "</optgroup>")
    speeds = sorted({round(x / 20, 2) for x in range(14, 33, 2)} | {round(float(job.get("speed") or 1.0), 2)})
    speed_opts = _opts([(f"{s:.2f}", f"{s:.2f}".replace(".", ",") + "×" + (" (normal)" if abs(s - 1) < 1e-9 else "")) for s in speeds],
                       f"{float(job.get('speed') or 1.0):.2f}")
    fmts = _opts([(k, FORMAT_LABELS.get(k, k)) for k in core.available_formats()], job.get("fmt") or "mp3")
    kb = _opts([(k, f"{k} kbit/s") for k in KBPS], job.get("kbps") or 64)
    sp_labels = {"none": "Nicht teilen (eine Datei)", "chapters": "Nach Kapitelüberschriften", "15": "Alle 15 Minuten",
                 "30": "Alle 30 Minuten", "60": "Alle 60 Minuten", "120": "Alle 120 Minuten"}
    sp = _opts([(k, sp_labels[k]) for k in SPLITS], job.get("split") or "none")
    return (f'<label>Stimme</label><select name="voice">{"".join(groups)}</select>'
            f'<label>Tempo</label><select name="speed">{speed_opts}</select>'
            f'<label>Format</label><select name="fmt">{fmts}</select>'
            f'<label>Qualität</label><select name="kbps">{kb}</select>'
            f'<label>Aufteilung</label><select name="split">{sp}</select>')


def _alt_bg_hidden(job: dict) -> str:
    """Hintergrundton des Auftrags unveraendert mitgeben (die klassische Ansicht aendert ihn nicht)."""
    e = html.escape
    bg = [b for b in (job.get("bg") or []) if b in bg_list()]
    if not bg:
        return '<input type="hidden" name="bgmode" value="none">'
    return ('<input type="hidden" name="bgmode" value="pick">'
            + "".join(f'<input type="hidden" name="bg" value="{e(b)}">' for b in bg)
            + f'<input type="hidden" name="bgvol" value="{int(job.get("bgvol") or 5)}">')


@app.get("/alt")
def alt_page():
    """Liste aller Auftraege fuer alte Geraete: ansehen, anhoeren, herunterladen und bedienen."""
    e = html.escape
    body = []
    auto = request.args.get("auto") == "1"
    active = [j for j in jobs.values() if j.get("status") not in FINAL]
    free = shutil.disk_usage(DATA).free
    body.append('<form method="post" action="/alt/parallel"><input class="btn" type="submit" value="' + ('Parallel arbeiten: AN – ausschalten' if parallel_enabled() else 'Parallel arbeiten: aus (Aufträge nacheinander) – einschalten') + '"></form>')
    body.append('<form method="post" action="/alt/pause-all"><input class="btn danger" type="submit" value="' + ('Alle fortsetzen' if PAUSE_ALL.is_set() else 'Alle pausieren (Notbremse)') + '"></form>')
    body.append(f'<p class="set">Freier Speicher: {e(human(free))} · {len(active)} Auftrag/Aufträge in Arbeit · '
                + ('<a href="/alt">automatisch aktualisieren: an (stoppt die Wiedergabe) – ausschalten</a>' if auto else
                   '<a href="/alt?auto=1">automatisch aktualisieren</a> (stoppt die Wiedergabe)')
                + ' · <a href="/alt">jetzt aktualisieren</a></p>')
    if not jobs:
        body.append("<p>Noch nichts. Mit „Neues Buch“ ein Buch hochladen, oder von einem anderen Gerät aus.</p>")
    for jid, j in reversed(list(jobs.items())):
        st = j.get("status", "")
        body.append(f'<div class="job"><b>{e(j.get("name", ""))}</b>')
        if j.get("settings"):
            body.append(f'<div class="set">{e(j["settings"])}</div>')
        body.append(f"<div>Status: {e(_job_label_py(j))}</div>")
        if st in RUNNING and j.get("total"):
            pct = max(0, min(100, int(100 * j.get("done", 0) / j["total"])))
            body.append(f'<div class="bar"><div style="width:{pct}%"></div></div>')
        if j.get("error"):
            body.append(f'<div class="err">{e(j["error"])}</div>')
        if j.get("note"):
            body.append(f'<div class="note">{e(j["note"])}</div>')
        for f in j.get("files") or []:
            name = f["name"]
            if name.lower().endswith(".m3u"):
                continue
            url = f"/download/{jid}/{quote(name)}?inline=1"
            size = f"{f['size'] / 1048576:.1f} MB".replace(".", ",")
            body.append(f'<div class="f">{e(name)} ({size})')
            if name.lower().endswith((".7z", ".zip")):
                pass
            elif name.lower().endswith(".opus"):
                body.append("<br>Dieses Format kann ein altes Gerät nicht abspielen (nur MP3, M4A oder WAV).")
            else:
                body.append(f'<audio controls preload="none" src="{url}"></audio>')
            body.append(f'<a class="btn" href="{url}">Abspielen / Öffnen</a></div>')
        acts = []
        if can_resume(jid, j):
            acts.append(f'<form method="post" action="/alt/resume/{jid}"><input class="btn" type="submit" value="Fortsetzen"></form>')
            acts.append(f'<a class="btn" href="/alt/job/{jid}/fortsetzen">Einstellungen ändern und fortsetzen</a>')
        if can_reread(jid, j):
            acts.append(f'<a class="btn" href="/alt/job/{jid}/neu">Erneut vorlesen (andere Stimme/Einstellungen)</a>')
        if st in ("läuft", "OCR läuft", "codiert"):
            acts.append(f'<form method="post" action="/alt/pause/{jid}"><input class="btn" type="submit" value="{"Weiter" if j.get("paused") else "Pause"}"></form>')
        acts.append(f'<a class="btn danger" href="/alt/delete/{jid}">{"Abbrechen" if st in RUNNING or st == "wartet" else "Löschen"}</a>')
        body.append("".join(acts) + "</div>")
    if any(j.get("status") in FINAL and not can_resume(i, j) for i, j in jobs.items()):
        body.append('<a class="btn danger" href="/alt/delete-finished">Alle fertigen Aufträge löschen</a>')
    return _alt_page("Hörbücher", body, refresh=20 if auto and active else 0)


@app.get("/alt/neu")
def alt_new():
    body = ["<h2>Neues Buch</h2>",
            '<form method="post" action="/upload" enctype="multipart/form-data">',
            '<input type="hidden" name="next" value="/alt"><input type="hidden" name="keep" value="1">'
            '<input type="hidden" name="check" value="on"><input type="hidden" name="bgmode" value="none">',
            '<label>Buch-Datei (PDF, EPUB, DOCX, TXT …)</label><input type="file" name="pdf">',
            '<div class="box">Hinweis: Auf iPhone, iPod und iPad mit iOS bis 5 lässt sich im Browser <b>keine Datei auswählen</b>. '
            'Dort ein Buch bitte von einem anderen Gerät hochladen; alles andere (anhören, fortsetzen, '
            '„Erneut vorlesen“) geht auch dort.</div>',
            '<label>Seiten (nur PDF, z. B. 5-20, leer = alle)</label><input type="text" name="pages">',
            '<label>Texterkennung (bei Scans)</label><select name="ocr"><option value="auto">Automatisch</option>'
            '<option value="off">Aus</option><option value="force">Immer</option></select>',
            _alt_settings_fields(),
            '<input class="btn" type="submit" value="Umwandeln"></form>']
    return _alt_page("Neues Buch", body)


@app.get("/alt/job/<job_id>/<mode>")
def alt_job_form(job_id, mode):
    job = jobs.get(job_id)
    if not job or mode not in ("fortsetzen", "neu"):
        abort(404)
    if mode == "fortsetzen" and not can_resume(job_id, job):
        return _alt_msg("Nicht möglich", "Dieser Auftrag lässt sich nicht fortsetzen.")
    if mode == "neu" and not can_reread(job_id, job):
        return _alt_msg("Nicht möglich", "Zu diesem Hörbuch ist kein Text mehr gespeichert; bitte die Datei neu hochladen.")
    e = html.escape
    if mode == "fortsetzen":
        n = len([f for f in (job.get("files") or []) if not f["name"].lower().endswith(".m3u")])
        head = [f"<h2>Fortsetzen mit geänderten Einstellungen</h2><p><b>{e(job['name'])}</b>"
                + (f" ({n} Teil(e) fertig)" if n else "") + "</p>",
                "<p class=\"note\">Fertige Teile bleiben unverändert und werden nicht neu berechnet. Alles, was noch fehlt, "
                "wird mit den Einstellungen unten erstellt.</p>"]
        hidden = f'<input type="hidden" name="resume_id" value="{e(job_id)}">'
    else:
        head = [f"<h2>Erneut vorlesen</h2><p><b>{e(job['name'])}</b></p>",
                '<p class="note">Der gespeicherte Text wird noch einmal mit den Einstellungen unten vorgelesen; '
                "das ursprüngliche Hörbuch bleibt erhalten.</p>"]
        hidden = f'<input type="hidden" name="reread_id" value="{e(job_id)}">'
    body = head + ['<form method="post" action="/upload" enctype="multipart/form-data">',
                   hidden + '<input type="hidden" name="next" value="/alt">' + _alt_bg_hidden(job),
                   _alt_settings_fields(job), '<input class="btn" type="submit" value="Starten"></form>',
                   '<a class="btn" href="/alt">Abbrechen</a>']
    return _alt_page("Einstellungen", body)


@app.post("/alt/parallel")
def alt_parallel():
    set_parallel(not parallel_enabled())
    return redirect("/alt")


@app.post("/alt/pause/<job_id>")
def alt_pause(job_id):
    pause_job(job_id)
    return redirect("/alt")


@app.post("/alt/pause-all")
def alt_pause_all():
    pause_all()
    return redirect("/alt")


@app.post("/alt/resume/<job_id>")
def alt_resume(job_id):
    resume(job_id)
    return redirect("/alt")


@app.get("/alt/delete/<job_id>")
def alt_delete_confirm(job_id):
    job = jobs.get(job_id)
    if not job:
        return redirect("/alt")
    running = job.get("status") in RUNNING or job.get("status") == "wartet"
    q = "abbrechen? Bereits fertige Teile bleiben erhalten." if running else "löschen? Das lässt sich nicht rückgängig machen."
    return _alt_page("Löschen", [f"<h2>{html.escape(job['name'])}</h2><p>Wirklich {q}</p>",
                                 f'<form method="post" action="/alt/delete/{html.escape(job_id)}">'
                                 f'<input class="btn danger" type="submit" value="Ja, {"abbrechen" if running else "löschen"}"></form>',
                                 '<a class="btn" href="/alt">Nein, zurück</a>'])


@app.post("/alt/delete/<job_id>")
def alt_delete(job_id):
    resp = delete(job_id)
    if isinstance(resp, tuple) and resp[1] >= 400:
        return _alt_msg("Löschen fehlgeschlagen", (resp[0].get_json() or {}).get("error", "Unbekannter Fehler."))
    return redirect("/alt")


@app.get("/alt/delete-finished")
def alt_delete_finished_confirm():
    return _alt_page("Alle löschen", ["<h2>Alle fertigen Aufträge löschen?</h2>",
                                      "<p>Fortsetzbare (abgebrochene) Aufträge bleiben erhalten. Das lässt sich nicht rückgängig machen.</p>",
                                      '<form method="post" action="/alt/delete-finished"><input class="btn danger" type="submit" value="Ja, löschen"></form>',
                                      '<a class="btn" href="/alt">Nein, zurück</a>'])


@app.post("/alt/delete-finished")
def alt_delete_finished():
    resp = delete_finished()
    if isinstance(resp, tuple) and resp[1] >= 400:
        return _alt_msg("Löschen fehlgeschlagen", (resp[0].get_json() or {}).get("error", "Unbekannter Fehler."))
    return redirect("/alt")


@app.get("/alt/archiv")
def alt_archive_form():
    if not core.find_7z():
        return _alt_msg("Archiv nicht möglich", "7-Zip ist auf dem Gerät nicht installiert (sudo apt install 7zip).")
    e = html.escape
    done = [(i, j) for i, j in reversed(list(jobs.items())) if j.get("status") == "fertig" and j.get("kind") != "archive" and j.get("files")]
    if not done:
        return _alt_msg("Archiv", "Es gibt noch keine fertigen Hörbücher, die sich archivieren ließen.")
    body = ["<h2>Verschlüsseltes Archiv (7-Zip)</h2>",
            "<p class=\"note\">Format .7z mit AES-256, auch die Dateinamen sind verschlüsselt. Das Passwort wird nirgends gespeichert; "
            "ohne Passwort gibt es keine Wiederherstellung. Die Seite läuft ohne Verschlüsselung (http): nur im vertrauenswürdigen Netz benutzen.</p>",
            '<form method="post" action="/alt/archiv">']
    for i, j in done:
        body.append(f'<div><input class="chk" type="checkbox" name="ids" value="{e(i)}" id="c{e(i)}"> '
                    f'<label for="c{e(i)}" style="display:inline">{e(j["name"])}</label></div>')
    body += ['<label>Passwort (mindestens 8 Zeichen)</label><input type="password" name="pw">',
             '<label>Passwort wiederholen</label><input type="password" name="pw2">',
             '<label>Name des Archivs (optional)</label><input type="text" name="name">',
             '<input class="btn" type="submit" value="Archiv erstellen"></form>']
    return _alt_page("Archiv", body)


@app.post("/alt/archiv")
def alt_archive():
    pw, pw2 = request.form.get("pw", ""), request.form.get("pw2", "")
    if pw != pw2:
        return _alt_msg("Archiv", "Die beiden Passwörter sind nicht gleich.", "/alt/archiv")
    _jid, err = create_archive_job(request.form.getlist("ids"), pw, request.form.get("name", ""))
    if err:
        return _alt_msg("Archiv", err, "/alt/archiv")
    return redirect("/alt")


def _choice(value, allowed, default):
    return value if value in allowed else default


def _next() -> str:
    """Wohin nach einer Aktion zurueck (nur die eigenen Seiten erlaubt)."""
    nxt = request.form.get("next", "")
    return nxt if nxt in ("/", "/alt") else "/"


def _split_label(v) -> str:
    return "keine" if v in ("none", None, "") else "nach Kapiteln" if v == "chapters" else f"alle {v} Minuten"


def describe_changes(old: dict, new: dict) -> list:
    """Was hat sich bei den Einstellungen geaendert? (fuer Hinweis am Auftrag)"""
    out = []
    if old.get("voice") != new["voice"]:
        out.append(f"Stimme: {core.voice_label(old.get('voice', '')) or old.get('voice') or '?'} → "
                   f"{core.voice_label(new['voice']) or new['voice']}")
    fmt_num = lambda x: f"{float(x):.2f}".replace(".", ",") + "×"  # noqa: E731
    if abs(float(old.get("speed") or 1.0) - float(new["speed"])) > 1e-9:
        out.append(f"Tempo: {fmt_num(old.get('speed') or 1.0)} → {fmt_num(new['speed'])}")
    if old.get("fmt") != new["fmt"]:
        out.append(f"Format: {str(old.get('fmt', '?')).upper()} → {new['fmt'].upper()}")
    if old.get("kbps") != new["kbps"]:
        out.append(f"Qualität: {old.get('kbps', '?')} → {new['kbps']} kbit/s")
    if old.get("split") != new["split"]:
        out.append(f"Aufteilung: {_split_label(old.get('split'))} → {_split_label(new['split'])}")
    if list(old.get("bg") or []) != list(new["bg"]) or (new["bg"] and old.get("bgvol") != new["bgvol"]):
        out.append(f"Hintergrund: {old.get('bgdesc') or 'keiner'} → {new.get('bgdesc') or 'keiner'}")
    return out


def apply_resume_edit(job_id: str, old: dict, new: dict):
    """Abgebrochenen/unterbrochenen Auftrag mit geaenderten Einstellungen fortsetzen. Fertige Teile bleiben
    unveraendert; alles, was noch fehlt, wird mit den neuen Einstellungen erstellt."""
    changes = describe_changes(old, new)
    work = OUTPUTS / job_id / "work"
    voice_or_speed = (old.get("voice") != new["voice"]
                      or abs(float(old.get("speed") or 1.0) - float(new["speed"])) > 1e-9)
    if voice_or_speed and work.is_dir():
        # schon gesprochene, aber noch nicht zu einem Teil verarbeitete Abschnitte stammen von der alten
        # Stimme/dem alten Tempo und muessen neu gesprochen werden
        for p in work.iterdir():
            if p.is_file() and p.name not in ("chunks.json", "bgseq.flac"):
                p.unlink(missing_ok=True)
    if list(old.get("bg") or []) != list(new["bg"]):
        for name in ("bgseq.flac", "bgseq.part.flac", "bgrot.flac"):
            (work / name).unlink(missing_ok=True)
        res = dict(old.get("resume") or {})
        res["bg_origin"] = sum(float(x[0]) for x in res.get("info", []))   # neue Musik beginnt hier bei 0
        old["resume"] = res
    for k in ("voice", "speed", "fmt", "kbps", "split", "bg", "bgvol", "bgdesc"):
        old[k] = new[k]
    done = (old.get("resume") or {}).get("n", 0)
    if changes:
        line = (f"Ab Teil {done + 1} gelten geänderte Einstellungen ({'; '.join(changes)})." if done
                else f"Mit geänderten Einstellungen fortgesetzt ({'; '.join(changes)}).")
        old["base_note"] = (old.get("base_note", "") + " " + line).strip()
    old["settings"] = settings_text(old)
    old.pop("cancel", None)
    old.pop("started", None)
    old.update(status="wartet", error="", note=old.get("base_note", ""), resume_run=True)
    write_meta(job_id, old, "unterbrochen")
    enqueue(job_id)


@app.post("/upload")
def upload():
    try:
        files = [x for x in request.files.getlist("pdf") if x is not None and x.filename]
        voice = request.form.get("voice", "")
        reread_id = request.form.get("reread_id", "").strip()
        resume_id = request.form.get("resume_id", "").strip()
    except BadRequest:
        abort(400, "Der Upload ist nicht vollständig angekommen (Verbindung abgebrochen oder Datei zu groß "
                   "für das Netz/den Proxy?). Bitte noch einmal versuchen.")
    if len(files) > MAX_FILES_PER_UPLOAD:
        abort(400, f"Zu viele Dateien auf einmal ({len(files)}). Erlaubt sind höchstens {MAX_FILES_PER_UPLOAD}; bitte in mehreren Schritten hochladen.")
    if files:
        reread_id = resume_id = ""   # hochgeladene Dateien haben Vorrang vor „Erneut vorlesen“/„Fortsetzen“
    src_job = resume_src = None
    if resume_id:   # abgebrochenen Auftrag mit geaenderten Einstellungen fortsetzen
        resume_src = jobs.get(resume_id)
        if not resume_src or not can_resume(resume_id, resume_src):
            abort(400, "Dieser Auftrag lässt sich nicht mehr fortsetzen (Zwischenstand fehlt oder Auftrag läuft schon).")
        reread_id = ""
    if reread_id:   # erneut vorlesen: kein Upload noetig
        src_job = jobs.get(reread_id)
        if not src_job or not can_reread(reread_id, src_job):
            abort(400, "Zu diesem Hörbuch ist kein Text mehr gespeichert. Bitte die Datei neu hochladen.")
    elif not files and resume_src is None:
        abort(400, "Es wurde keine Datei empfangen. Bitte eine Datei auswählen und noch einmal starten.")
    free_mb = shutil.disk_usage(DATA).free / 1e6
    if free_mb < MIN_FREE_START_MB:
        abort(400, f"Zu wenig freier Speicher: nur noch {human(free_mb * 1e6)} frei, für einen neuen Auftrag werden "
                   f"mindestens {MIN_FREE_START_MB} MB verlangt. Bitte zuerst Platz schaffen (nicht mehr gebrauchte "
                   "Hörbücher löschen, ggf. „Verwaiste Reste löschen“) oder die Daten auf einen größeren Datenträger legen.")
    if voice not in voices():
        abort(400, "Die gewählte Stimme ist nicht (mehr) vorhanden"
                   + (f" („{voice}“)" if voice else " (es wurde keine Stimme übermittelt)")
                   + ". Bitte die Seite neu laden (Strg+F5) und eine Stimme auswählen.")

    # Hintergrund: Playlist ODER Einzelauswahl, dazu ggf. neu hochgeladene Dateien (hinten angehaengt)
    mode = _choice(request.form.get("bgmode"), ("none", "list", "pick"), "none")
    existing = bg_list()
    bg_names, bgdesc, new_up = [], "", []
    if mode == "list":
        pname = request.form.get("bgplaylist", "")
        bg_names = [t for t in load_playlists().get(pname, []) if t in existing]
        if bg_names:
            bgdesc = f"Playlist „{pname}“ ({len(bg_names)} Stück{'e' if len(bg_names) != 1 else ''}, nacheinander im Loop)"
    elif mode == "pick":
        bg_names = [b for b in request.form.getlist("bg") if b in existing]
    for bgf in request.files.getlist("bgfile"):
        if bgf and bgf.filename:
            name = secure_filename(bgf.filename)[-80:] or "hintergrund"
            target = BG_DIR / name
            bgf.save(target)
            if not core.has_audio(target):
                target.unlink(missing_ok=True)
                abort(400, f"Die Hintergrunddatei „{bgf.filename}“ enthält keine Tonspur.")
            if name not in bg_names:
                bg_names.append(name)
                new_up.append(name)
    if bg_names and not bgdesc:
        bgdesc = (f"„{bg_names[0]}“ im Loop" if len(bg_names) == 1 else
                  f"{len(bg_names)} Stücke nacheinander im Loop ({', '.join(bg_names)})")
    try:
        bgvol = max(1, min(100, int(request.form.get("bgvol", "5"))))
    except ValueError:
        bgvol = 5

    # Ausgabe-Einstellungen (nur erlaubte Werte)
    fmt = _choice(request.form.get("fmt"), core.available_formats(), "mp3")
    try:
        kbps = int(request.form.get("kbps", "64"))
    except ValueError:
        kbps = 64
    kbps = kbps if kbps in KBPS else 64
    try:
        speed = round(float(request.form.get("speed", "1.0")) * 20) / 20
    except ValueError:
        speed = 1.0
    speed = max(0.7, min(1.6, speed))
    split = _choice(request.form.get("split"), SPLITS, "none")
    pages = request.form.get("pages", "").strip()
    common = {
        "voice": voice, "bg": bg_names, "bgvol": bgvol, "fmt": fmt, "kbps": kbps, "speed": speed, "split": split,
        "lang": (request.form.get("lang") if ocr_lang_ok(request.form.get("lang")) else "deu"),
        "ocr": _choice(request.form.get("ocr"), ("auto", "off", "force"), "auto"),
        "check": _choice(request.form.get("check"), ("on", "off"), "on"),
        "skip": (request.form.get("skip") or "").replace("\r\n", "\n")[:5000],
        "bgdesc": bgdesc, "keep": request.form.get("keep") == "1",
        "status": "wartet", "done": 0, "total": 0, "error": "", "note": "",
    }

    def mk_job(name: str, ext_: str, pages_: str) -> dict:
        j = dict(common, bg=list(bg_names), id=uuid.uuid4().hex[:12], name=name, ext=ext_, pages=pages_)
        return j

    if resume_src is not None:
        job = mk_job(resume_src["name"], resume_src.get("ext") or "", "")
        apply_resume_edit(resume_id, resume_src, job)
        return redirect(_next())
    if src_job is not None:
        job = mk_job(src_job["name"], src_job.get("ext") or Path(src_job["name"]).suffix.lower(), "")
        job.update(reread_of=reread_id, keep=False, ocr="off", check="off",
                   note=f"Erneut vorgelesen aus „{src_job['name']}“, ohne neuen Upload.")
        job["settings"] = settings_text(job)
        jobs[job["id"]] = job
        enqueue(job["id"])
        return redirect(_next())

    pages = request.form.get("pages", "").strip()
    pdfpw = request.form.get("pdfpw", "")

    def add_file_job(fobj):
        """Fuer eine hochgeladene Datei einen Auftrag anlegen (bei Problemen als Fehler-Auftrag sichtbar)."""
        ext_f = Path(fobj.filename or "").suffix.lower()
        job = mk_job(fobj.filename or "Dokument.pdf", ext_f, pages)
        job["settings"] = settings_text(job)
        jid = job["id"]
        if ext_f not in core.DOC_EXTS:
            job["status"] = "Fehler"
            job["error"] = ("Dieses Dateiformat wird nicht unterstützt. Möglich sind: "
                            + ", ".join(e.lstrip(".").upper() for e in core.DOC_EXTS) + ".")
            jobs[jid] = job
            return
        if shutil.disk_usage(DATA).free / 1e6 < MIN_FREE_START_MB:
            job["status"] = "Fehler"
            job["error"] = (f"Zu wenig freier Speicher (weniger als {MIN_FREE_START_MB} MB frei). Bitte Platz schaffen "
                            "und diese Datei noch einmal hochladen.")
            jobs[jid] = job
            return
        doc = UPLOADS / f"{jid}{ext_f}"
        fobj.save(doc)
        # Datei pruefen: passwortgeschuetzt? beschaedigt? kopiergeschuetzt? Seitenbereich passend?
        try:
            if ext_f == ".pdf":
                if pages and not re.fullmatch(r"[0-9]+(-[0-9]*)?", pages):
                    raise core.PdfProblem(f"Ungültiger Seitenbereich „{pages}“ (erlaubt: z. B. 5 oder 5-20).")
                n_pages, note = core.check_pdf(doc, pdfpw)
                core.check_pages(pages, n_pages)
            else:
                note = core.check_document(doc, ext_f)
                if pages:
                    note = (note + " Der Seitenbereich gilt nur für PDFs und wird hier ignoriert.").strip()
            job["note"] = note
        except core.PdfProblem as e:
            doc.unlink(missing_ok=True)
            job["status"], job["error"] = "Fehler", str(e)
            jobs[jid] = job
            return
        jobs[jid] = job
        enqueue(jid)

    for fobj in files:     # eine oder mehrere Dateien: jede wird ein eigener Auftrag mit denselben Einstellungen
        add_file_job(fobj)
    return redirect(_next())


def _is_online_job(j: dict) -> bool:
    try:
        return j.get("kind") != "archive" and bool(j.get("voice")) and bool(core.is_online(j["voice"]))
    except Exception:  # noqa: BLE001
        return False


def wait_reason(job_id: str, job: dict) -> str:
    """Warum wartet dieser Auftrag? (damit klar ist, dass lokale Aufträge einzeln und Online-Aufträge
    parallel laufen)"""
    if job.get("auto_retry_at"):
        left = max(0, int(job["auto_retry_at"] - time.time()))
        return f"automatischer Neustart ({job.get('auto_tries', 1)}. von {AUTO_RESUME_MAX}) in {left} s"
    if not parallel_enabled() and not job.get("started"):
        return "ein anderer Auftrag läuft gerade; die Aufträge laufen nacheinander (Schalter „Parallel arbeiten“ ist aus)"
    if job.get("started"):
        return ("ein anderer rechenintensiver Schritt läuft gerade (Texterkennung oder Sprachausgabe mit lokaler Stimme, "
                "auch von einer anderen Installation); sie laufen einzeln, damit der Rechner bedienbar bleibt")
    working = [j for i, j in jobs.items() if i != job_id and j.get("started") and j.get("status") in RUNNING + ("wartet",)]
    if _is_online_job(job):
        n = min(ONLINE_JOBS, sum(1 for j in working if _is_online_job(j)))
        return f"{n} von {ONLINE_JOBS} gleichzeitigen Online-Aufträgen laufen schon"
    return "ein Auftrag mit lokaler Stimme läuft gerade (lokale Stimmen laufen einzeln)"


@app.get("/jobs")
def job_list():
    for jid, j in jobs.items():
        j["resumable"] = can_resume(jid, j)
        j["rereadable"] = can_reread(jid, j)
        j["size"] = job_size(jid) if j.get("status") in FINAL else None
        j["wait_reason"] = wait_reason(jid, j) if j.get("status") == "wartet" else None
        j["paused_view"] = is_paused(j) and j.get("status") in RUNNING
    resp = jsonify(list(reversed(list(jobs.values()))))
    resp.headers["X-Server-Time"] = str(time.time())
    return resp


@app.post("/settings/parallel")
def settings_parallel():
    """Parallelbetrieb ein-/ausschalten (gilt fuer neu gestartete Auftraege)."""
    on = (request.get_json(silent=True) or {}).get("on")
    if not isinstance(on, bool):
        return jsonify(error="Erwartet wird {\"on\": true|false}."), 400
    set_parallel(on)
    return jsonify(ok=True, parallel=parallel_enabled())


@app.post("/pause/<job_id>")
def pause_job(job_id):
    """Einen laufenden Auftrag anhalten bzw. fortsetzen. Die CPU wird dabei frei: zwischen den Abschnitten
    bleibt die Sprachausgabe stehen, Texterkennung und Umwandlung werden mit SIGSTOP angehalten."""
    job = jobs.get(job_id)
    if not job:
        abort(404)
    want = (request.get_json(silent=True) or {}).get("paused")
    job["paused"] = (not job.get("paused", False)) if want is None else bool(want)
    return jsonify(ok=True, paused=job["paused"])


@app.post("/pause-all")
def pause_all():
    """Notbremse: alle Auftraege anhalten (oder wieder freigeben)."""
    want = (request.get_json(silent=True) or {}).get("paused")
    on = (not PAUSE_ALL.is_set()) if want is None else bool(want)
    (PAUSE_ALL.set if on else PAUSE_ALL.clear)()
    return jsonify(ok=True, paused=PAUSE_ALL.is_set())


@app.post("/delete/<job_id>")
def delete(job_id):
    job = jobs.get(job_id)
    if not job:
        abort(404)
    if job["status"] in RUNNING:
        job["cancel"] = True  # Worker bricht ab und raeumt auf
        job["status"] = "wird abgebrochen"
    elif job["status"] == "wartet":
        job["cancel"] = True
        _secrets.pop(job_id, None)
        jobs.pop(job_id, None)
        remove_files(job_id)
    elif job["status"] in FINAL:
        failed = remove_files(job_id)
        if failed:   # nicht aus der Liste nehmen: sonst bleiben unsichtbare Reste auf der Platte
            return jsonify(ok=False, error=cleanup_error(failed)), 500
        jobs.pop(job_id, None)
        _stat_cache["t"] = 0
    return jsonify(ok=True)


def create_archive_job(ids, password, raw_name):
    """Archiv-Auftrag anlegen. Rueckgabe: (job_id, None) oder (None, Fehlermeldung)."""
    if not core.find_7z():
        return None, "7-Zip ist nicht installiert (sudo apt install 7zip)."
    uniq = []
    for i in ids or []:
        if isinstance(i, str) and i not in uniq:
            uniq.append(i)
    ids = uniq
    if not ids:
        return None, "Bitte mindestens ein fertiges Hörbuch auswählen."
    for i in ids:
        sj = jobs.get(i)
        if not sj or sj.get("status") != "fertig" or sj.get("kind") == "archive" or not sj.get("files"):
            return None, "Nur fertige Hörbücher lassen sich archivieren."
    if (not isinstance(password, str) or len(password) < core.MIN_ARCHIVE_PASSWORD
            or len(password) > 256 or any(ord(c) < 32 for c in password)):
        return None, f"Das Passwort muss mindestens {core.MIN_ARCHIVE_PASSWORD} Zeichen lang sein."
    raw = raw_name if isinstance(raw_name, str) else ""
    base = core.safe_name(Path(raw.strip()).stem if raw.strip() else "Hörbücher " + time.strftime("%Y-%m-%d"), 80)
    job_id = uuid.uuid4().hex[:12]
    n = len(ids)
    job = {"id": job_id, "kind": "archive", "name": base + ".7z", "archive_ids": ids, "voice": "",
           "status": "wartet", "done": 0, "total": 0, "error": "", "note": "",
           "settings": f"7-Zip (.7z) · AES-256 · Dateinamen verschlüsselt · {n} {'Hörbuch' if n == 1 else 'Hörbücher'}"}
    _secrets[job_id] = password
    jobs[job_id] = job
    enqueue(job_id)
    return job_id, None


@app.post("/archive")
def archive_create():
    """Ausgewaehlte fertige Hoerbuecher als verschluesseltes 7z-Archiv (AES-256, Dateinamen
    verschluesselt) zusammenstellen. Das Passwort wird nur im Arbeitsspeicher gehalten."""
    data = request.get_json(silent=True) or {}
    job_id, err = create_archive_job(data.get("ids"), data.get("password"), data.get("name"))
    if err:
        return jsonify(error=err), 400
    return jsonify(ok=True, id=job_id)


@app.post("/resume/<job_id>")
def resume(job_id):
    """Abgebrochenen/unterbrochenen Auftrag fortsetzen (Text und fertige Teile sind gespeichert)."""
    job = jobs.get(job_id)
    if not job or not can_resume(job_id, job):
        abort(404)
    job.pop("cancel", None)
    job.pop("started", None)   # wieder ganz hinten anstellen
    job.update(status="wartet", error="", note=job.get("base_note", ""), resume_run=True)
    enqueue(job_id)
    return jsonify(ok=True)


@app.post("/delete-finished")
def delete_finished():
    failed_all = []
    for job_id, job in list(jobs.items()):
        if job["status"] in FINAL and not can_resume(job_id, job):  # fortsetzbare bleiben
            failed = remove_files(job_id)
            if failed:
                failed_all += failed
            else:
                jobs.pop(job_id, None)
    _stat_cache["t"] = 0
    if failed_all:
        return jsonify(ok=False, error=cleanup_error(failed_all)), 500
    return jsonify(ok=True)


def cleanup_error(failed: list) -> str:
    return (f"{len(failed)} Datei(en) ließen sich nicht löschen, z. B. {failed[0]}. Meist gehören sie einem anderen "
            f"Benutzer (etwa root). Abhilfe im Terminal: sudo chown -R $USER {DATA} — danach noch einmal löschen.")


@app.post("/storage/cleanup")
def storage_cleanup():
    """Verwaiste Daten (zu keinem Auftrag in der Liste gehoerig) loeschen."""
    orph = find_orphans()
    before = sum(dir_size(p) for p in orph)
    failed = []
    for p in orph:
        failed += rmtree_force(p)
    _stat_cache["t"] = 0
    after = sum(dir_size(Path(f)) for f in failed)
    resp = {"ok": not failed, "freed": max(0, before - after), "freed_text": human(max(0, before - after))}
    if failed:
        resp["error"] = cleanup_error(failed)
    return jsonify(resp), (200 if not failed else 500)


@app.post("/bg-delete/<name>")
def bg_delete(name):
    if name not in bg_list():
        abort(404)
    (BG_DIR / name).unlink(missing_ok=True)
    with PL_LOCK:
        pl = {k: [t for t in v if t != name] for k, v in load_playlists().items()}
        save_playlists({k: v for k, v in pl.items() if v})
    return jsonify(ok=True)


@app.post("/playlist")
def playlist_save():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()[:60]
    existing = bg_list()
    tracks = [t for t in data.get("tracks", []) if isinstance(t, str) and t in existing]
    if not name or not tracks:
        abort(400)
    with PL_LOCK:
        pl = load_playlists()
        pl[name] = tracks
        save_playlists(pl)
    return jsonify(playlists=pl)


@app.post("/playlist-delete")
def playlist_delete():
    name = str((request.get_json(silent=True) or {}).get("name", ""))
    with PL_LOCK:
        pl = load_playlists()
        pl.pop(name, None)
        save_playlists(pl)
    return jsonify(playlists=pl)


@app.get("/info")
def info():
    du = shutil.disk_usage(DATA)
    st = storage_stats()
    return jsonify(free_gb=round(du.free / 1e9, 1), total_gb=round(du.total / 1e9, 1),
                   books=human(st["books"]), bg=human(st["bg"]),
                   orphans=human(st["orphans"]), orphan_bytes=st["orphans"], orphan_count=st["orphan_count"],
                   online_jobs=ONLINE_JOBS, parallel=parallel_enabled(), paused_all=PAUSE_ALL.is_set(),
                   load=round(os.getloadavg()[0], 2), cpus=_NCPU, mem_tight=memory_tight(),
                   mem_free_mb=mem_available_mb())


def _finished(job_id: str):
    job = jobs.get(job_id)
    if not job or not job.get("files"):
        abort(404)
    return job


@app.get("/download/<job_id>/<path:fname>")
def download_file(job_id, fname):
    job = _finished(job_id)
    if fname not in [x["name"] for x in job["files"]]:
        abort(404)
    p = OUTPUTS / job_id / fname
    if not p.is_file():
        abort(404)
    mime = next((v["mime"] for v in core.FORMATS.values() if v["ext"] == p.suffix[1:]),
                "audio/x-mpegurl" if p.suffix == ".m3u" else "application/octet-stream")
    return send_file(p, mimetype=mime, as_attachment=not request.args.get("inline"),
                     download_name=p.name, conditional=True)


class _Sink:
    """Nimmt ZIP-Daten entgegen und gibt sie stueckweise wieder her (kein Zwischenspeicher noetig)."""

    def __init__(self):
        self.buf = bytearray()

    def write(self, data):
        self.buf += data
        return len(data)

    def flush(self):
        pass

    def drain(self) -> bytes:
        data = bytes(self.buf)
        self.buf.clear()
        return data


def zip_stream(job_id: str, job: dict):
    """ZIP ohne Kompression (Audio ist schon komprimiert), direkt waehrend des Downloads erzeugt.
    Enthaelt die Audiodateien, die Einstellungen und - falls aufbewahrt - die Original-Datei."""
    sink = _Sink()
    now = time.localtime()[:6]
    entries = [(x["name"], OUTPUTS / job_id / x["name"]) for x in job["files"]]
    if job.get("source"):
        entries.append(("Original/" + job["source"], OUTPUTS / job_id / "source" / job["source"]))
    if job.get("ocrfile"):
        entries.append(("Texterkannt/" + job["ocrfile"], OUTPUTS / job_id / "source" / job["ocrfile"]))
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED) as z:
        for arc, path in entries:
            if not path.is_file():
                continue
            info = zipfile.ZipInfo(arc, now)
            info.compress_type = zipfile.ZIP_STORED
            with open(path, "rb") as src, z.open(info, "w", force_zip64=True) as dst:
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    dst.write(chunk)
                    yield sink.drain()
        if job.get("settings"):
            txt = (f"{job['name']}\n\nEinstellungen:\n" + job["settings"].replace(" · ", "\n") + "\n")
            z.writestr(zipfile.ZipInfo("Einstellungen.txt", now), txt.encode("utf-8"))
    yield sink.drain()


@app.get("/source/<job_id>")
def download_source(job_id):
    job = jobs.get(job_id)
    if not job:
        abort(404)
    name = job.get("ocrfile") if request.args.get("ocr") else job.get("source")
    p = OUTPUTS / job_id / "source" / name if name else None
    if not p or not p.is_file():
        abort(404)
    return send_file(p, as_attachment=True, download_name=name)


@app.get("/download/<job_id>")
def download_job(job_id):
    """Eine Datei: direkt. Mehrere Dateien: als ZIP."""
    job = _finished(job_id)
    files = job["files"]
    if len(files) == 1 and not request.args.get("zip"):
        return download_file(job_id, files[0]["name"])
    stem = stem_of(job["name"])
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "_", stem.encode("ascii", "ignore").decode()) or "hoerbuch"
    disp = f"attachment; filename=\"{ascii_name}.zip\"; filename*=UTF-8''{quote(stem + '.zip')}"
    return Response(zip_stream(job_id, job), mimetype="application/zip",
                    headers={"Content-Disposition": disp})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, threaded=True)
