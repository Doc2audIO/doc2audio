"""Umbenennung in Doc2AudIO: Name ueberall, alte Variablen und alter Datenordner funktionieren noch, Verweis auf das Original."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import check, finish  # noqa: E402

common.setup()
root = Path(__file__).resolve().parent.parent.parent
import webui as w  # noqa: E402

core = w.core


def py(code, **env):
    e = {k: v for k, v in os.environ.items() if not k.startswith(("PDF2MP3_", "DOC2AUDIO_"))}
    e.update(env)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=e, cwd=str(root), timeout=60)
    return r.stdout.strip(), r.stderr.strip()


# --- alte Umgebungsvariablen gelten weiter, neue haben Vorrang
out, err = py("import os, doc2audio; print(os.environ.get('DOC2AUDIO_NICE'), os.environ.get('DOC2AUDIO_X'))",
              PDF2MP3_NICE="7", PDF2MP3_X="alt", DOC2AUDIO_X="neu")
check(out == "7 neu", f"PDF2MP3_NICE wird als DOC2AUDIO_NICE uebernommen, DOC2AUDIO_X hat Vorrang ({out!r} {err[-80:]})")

# --- Datenordner: alter Ordner wird weiterbenutzt, solange es keinen neuen gibt
def data_dir(dirs=(), **env):
    """Datenordner, den webui in einem frischen Home mit den angegebenen vorhandenen Ordnern waehlt."""
    with tempfile.TemporaryDirectory() as h:
        for d in dirs:
            Path(h, d).mkdir()
        out, err = py("import webui; print(webui.DATA)", HOME=h, **env)
        return out.replace(h, "~")


check(data_dir() == "~/doc2audio-data", "nichts vorhanden: neuer Ordner doc2audio-data")
check(data_dir(["pdf2mp3-data"]) == "~/pdf2mp3-data", "nur alter Ordner da: wird weiterbenutzt")
check(data_dir(["pdf2mp3-data", "doc2audio-data"]) == "~/doc2audio-data", "beide da: der neue gilt")
check(data_dir(["pdf2mp3-data"], DOC2AUDIO_DATA="/tmp/xyz") == "/tmp/xyz", "DOC2AUDIO_DATA hat Vorrang")
check(data_dir(PDF2MP3_DATA="/tmp/alt") == "/tmp/alt", "auch die alte Variable PDF2MP3_DATA wirkt noch")

# --- sichtbarer Name
html = w.app.test_client().get("/").get_data(as_text=True)
check("<title>Doc2AudIO" in html and "PDF zu Hörbuch" not in html, "Startseite heisst Doc2AudIO")
w.PASSWORD = "x"
r = w.app.test_client().get("/")
check('realm="Doc2AudIO"' in r.headers.get("WWW-Authenticate", ""), "Anmeldefenster des Browsers nennt Doc2AudIO")
w.PASSWORD = None
out, _ = py("import doc2audio; print(doc2audio.__author__)")
check("Doc2AudIO" in out and "pdf2mp3" in out and "Vielfaltwald" in out, "Autorenangabe nennt Doc2AudIO und das Original")
r = subprocess.run([sys.executable, str(root / "doc2audio.py"), "--version"], capture_output=True, text=True, timeout=60)
check(r.stdout.startswith("Doc2AudIO "), f"--version: {r.stdout.strip()[:60]}")

# --- Dateien
for f in ("doc2audio.py", "install-doc2audio.sh", "uninstall-doc2audio.sh", "tools/doc2audio-monitor.sh"):
    check((root / f).is_file(), f"{f} vorhanden")
alt = [str(p.relative_to(root)) for p in root.rglob("*pdf2mp3*") if ".git" not in p.parts and "docs" not in p.parts]
check(alt == [], f"keine Dateien mit dem alten Namen ausser dem Archiv unter docs/ ({alt})")

# --- Verweis auf das Original bleibt erhalten
lic = (root / "LICENSE").read_text(encoding="utf-8")
check("pdf2mp3 contributors" in lic, "LICENSE behaelt den Hinweis des Originals")
for f in ("README.md", "README.de.md", "THIRD_PARTY.md"):
    t = (root / f).read_text(encoding="utf-8")
    check("Vielfaltwald" in t and "pdf2mp3" in t, f"{f} nennt das Original")
finish()
