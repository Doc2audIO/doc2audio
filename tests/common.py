"""Gemeinsame Hilfen fuer die Szenario-Tests.

Jedes Szenario (tests/scenarios/s_*.py) laeuft in einem eigenen Prozess, weil die Weboberflaeche einige
Einstellungen beim Import liest. Es braucht keine Stimmen und kein Internet: die Sprachausgabe wird durch eine
Attrappe ersetzt, die per ffmpeg Stille erzeugt (ffmpeg und poppler-utils muessen installiert sein).
"""
import io
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_failures = []


def setup(**env):
    """Test-Umgebung vorbereiten (vor 'import webui' aufrufen). env-Werte None = Variable entfernen."""
    os.environ["DOC2AUDIO_DATA"] = tempfile.mkdtemp(prefix="doc2audio-test-")
    os.environ["DOC2AUDIO_LOCKDIR"] = tempfile.mkdtemp(prefix="doc2audio-lock-")
    # Temporaere Ordner nach dem Test wieder entfernen (sonst sammeln sich viele hundert MB an und das Programm
    # meldet irgendwann selbst "zu wenig Speicherplatz")
    import atexit
    import shutil
    for key in ("DOC2AUDIO_DATA", "DOC2AUDIO_LOCKDIR"):
        atexit.register(shutil.rmtree, os.environ[key], True)
    for k, v in env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = str(v)
    sys.path.insert(0, str(ROOT))


def check(cond, msg):
    print(("PASS  " if cond else "FAIL  ") + msg, flush=True)
    if not cond:
        _failures.append(msg)


def finish():
    print("\n%s: %d Pruefung(en) fehlgeschlagen" % (Path(sys.argv[0]).name, len(_failures)) if _failures
          else "\n%s: alles in Ordnung" % Path(sys.argv[0]).name)
    sys.exit(1 if _failures else 0)


def silence(path, seconds):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=22050:cl=mono",
                    "-t", str(seconds), "-c:a", "flac", str(path)], check=True)


def fake_engine(w, voices=("de_DE-thorsten-medium",), seconds=5.0, delay=0.0):
    """Sprachausgabe durch eine Attrappe ersetzen. Rueckgabe: Zaehler/Steuerung (dict)."""
    core = w.core
    w.voices = lambda: {v: 1 for v in voices}
    w.voice_groups = lambda: [("Test", [(v, v) for v in voices])]
    w.default_voice = lambda: voices[0]
    core.open_voice = lambda v: v
    st = {"calls": 0, "models": [], "fail_at": 0, "fail_times": 0, "fail_msg": "Absturz im Test", "always_fail": None}

    def synth(text, model, tmp, name, speed=1.0):
        st["calls"] += 1
        st["models"].append(model)
        if st["always_fail"]:
            raise RuntimeError(st["always_fail"])
        if delay:
            time.sleep(delay)
        if st["fail_at"] and st["calls"] == st["fail_at"] and st["fail_times"] > 0:
            st["fail_times"] -= 1
            raise RuntimeError(st["fail_msg"])
        p = Path(tmp) / ("s%s.flac" % name)
        silence(p, seconds)
        return [(p, float(seconds))]
    core.synth_chunk = synth
    return st


def wait_final(w, timeout=90, ids=None):
    end = time.time() + timeout
    while time.time() < end:
        jobs = [j for i, j in w.jobs.items() if ids is None or i in ids]
        if jobs and all(j["status"] in w.FINAL for j in jobs):
            return True
        time.sleep(0.1)
    return False


def wait_until(cond, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


def book(paragraphs=8, words=60):
    return ((("Das ist ein Satz. " * words) + "\n\n") * paragraphs).encode()


def upload(client, files, voice="de_DE-thorsten-medium", **extra):
    """files: Liste aus (Dateiname, Bytes). Weitere Formularfelder per extra."""
    form = {"voice": voice, "fmt": "mp3", "kbps": "64", "speed": "1.0", "split": "none", "ocr": "off", "check": "off"}
    form.update(extra)
    form["pdf"] = [(io.BytesIO(d), n) for n, d in files]
    return client.post("/upload", data=form, content_type="multipart/form-data")
