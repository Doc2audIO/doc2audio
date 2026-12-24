"""tools/pocket-benchmark.py: laeuft mit einer Attrappe fuer pocket_tts, rechnet Echtzeitfaktor usw. richtig aus."""
import importlib.util
import json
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
script = root / "tools" / "pocket-benchmark.py"
fake = Path(tempfile.mkdtemp(prefix="fake-bench-"))
(fake / "pocket_tts.py").write_text('''
import time
import numpy as np
class TTSModel:
    sample_rate = 24000
    @classmethod
    def load_model(cls, language=None, **kw):
        return cls()
    def get_state_for_audio_prompt(self, voice, **kw):
        return {}
    def generate_audio(self, state, text, **kw):
        time.sleep(0.02)
        return np.zeros(int(24000 * len(text) / 15.0), dtype="float32")
''', encoding="utf-8")
env = {**os.environ, "PYTHONPATH": str(fake)}
out = Path(tempfile.mkdtemp()) / "erg.json"

spec = importlib.util.spec_from_file_location("bench", script)
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)
sents, n = bench.sentences(60)
check(n >= 60 and len(sents) >= 3, f"Beispieltext: {n} Woerter in {len(sents)} Saetzen")

r = subprocess.run([sys.executable, str(script), "--words", "60", "--json", str(out)], capture_output=True, text=True, env=env, timeout=120)
check(r.returncode == 0, f"Benchmark laeuft durch (exit {r.returncode}) {r.stderr[-200:]}")
check("Echtzeitfaktor" in r.stdout and "Min./1000 Wörter" in r.stdout and "Spitzen-RAM" in r.stdout, "Tabelle mit allen Spalten")
res = json.loads(out.read_text(encoding="utf-8"))
check(len(res) == 1 and res[0]["words"] == n, "ein Ergebnis fuer die Einstellung 'auto'")
want_audio = sum(len(s) / 15.0 for s in sents)
check(abs(res[0]["audio_s"] - want_audio) < 0.05, f"Hoerbuchlaenge stimmt ({res[0]['audio_s']} s, erwartet {want_audio:.2f} s)")
check(abs(res[0]["rtf"] - res[0]["wall_s"] / res[0]["audio_s"]) < 0.01, "Echtzeitfaktor = Rechenzeit / Hoerbuchlaenge")
check(abs(res[0]["min_per_1000_words"] - res[0]["wall_s"] / n * 1000 / 60) < 0.02, "Minuten je 1000 Woerter stimmen")
check(res[0]["peak_ram_mb"] > 10 and 0 <= res[0]["cores_used"] <= (os.cpu_count() or 1) + 1, "RAM und Kernnutzung sind plausibel")

r2 = subprocess.run([sys.executable, str(script), "--words", "30", "--threads", "1,2"], capture_output=True, text=True, env=env, timeout=120)
check(r2.returncode == 0 and ("PyTorch fehlt" in r2.stdout or r2.stdout.count("\n") > 5), "Thread-Liste ohne PyTorch: Hinweis statt Absturz")

r3 = subprocess.run([sys.executable, str(script), "--words", "30"], capture_output=True, text=True,
                    env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"}, timeout=60, cwd=tempfile.mkdtemp())
check(r3.returncode != 0 and "pocket_tts nicht gefunden" in (r3.stdout + r3.stderr), "ohne Pocket-Umgebung: klare Meldung")
finish()
