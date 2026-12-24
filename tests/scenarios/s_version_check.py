"""Schutz vor vermischten Dateien: webui.py meldet nicht zusammenpassende Versionen verstaendlich."""
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import ROOT, check, finish  # noqa: E402

tmp = Path(tempfile.mkdtemp())
for f in ("doc2audio.py", "webui.py"):
    shutil.copy(ROOT / f, tmp / f)
(tmp / "doc2audio.py").write_text(re.sub(r'__version__ = "[^"]+"', '__version__ = "0.0.1"', (tmp / "doc2audio.py").read_text(), count=1))
s = socket.socket()
s.bind(("127.0.0.1", 0))
port = s.getsockname()[1]
s.close()
env = dict(os.environ, DOC2AUDIO_DATA=tempfile.mkdtemp(), PORT=str(port))
p = subprocess.Popen([sys.executable, "webui.py"], cwd=tmp, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
body, code = "", None
for _ in range(40):
    time.sleep(0.25)
    try:
        urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=2)
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read().decode()
        break
    except Exception:  # noqa: BLE001
        continue
p.terminate()
check(code == 500 and "passen nicht zusammen" in body and "0.0.1" in body, "Seite meldet verstaendlich, welche Versionen nicht passen (HTTP %s)" % code)

# Installationsskript: gleiche Pruefung fuer Skript und Programmdateien
inst = tmp / "inst"
inst.mkdir()
for f in ("doc2audio.py", "webui.py", "install-doc2audio.sh", "uninstall-doc2audio.sh"):
    shutil.copy(ROOT / f, inst / f)
(inst / "doc2audio.py").write_text(re.sub(r'__version__ = "[^"]+"', '__version__ = "0.0.1"', (inst / "doc2audio.py").read_text(), count=1))
out = subprocess.run(["bash", "install-doc2audio.sh", "--help"], cwd=inst, capture_output=True, text=True)
check(out.returncode != 0 and "passen nicht zusammen" in out.stderr, "Installationsskript bricht bei vermischten Dateien mit Erklaerung ab")
(inst / "webui.py").unlink()
out = subprocess.run(["bash", "install-doc2audio.sh", "--help"], cwd=inst, capture_output=True, text=True)
check(out.returncode != 0 and "webui.py fehlt" in out.stderr, "fehlende Datei wird benannt")
finish()
