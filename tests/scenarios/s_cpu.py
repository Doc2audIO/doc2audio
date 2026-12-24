"""CPU-Schutz: Standard unveraendert; mit CPU_PROTECT niedrige Prioritaet, Sperre, Pause per SIGSTOP."""
import os
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import check, finish  # noqa: E402

# ---------- Teil 1: Standard (Schutz aus) verhaelt sich wie frueher
common.setup(DOC2AUDIO_CPU_PROTECT=None, DOC2AUDIO_PARALLEL=None)
import webui as w  # noqa: E402

core = w.core
check(w.PROTECT is False and w.parallel_enabled() is False, "Standard: CPU-Schutz und Parallelbetrieb sind aus")
res = {}


def worker_thread():
    before = (os.getpriority(os.PRIO_PROCESS, threading.get_native_id()), sorted(os.sched_getaffinity(0)))
    w.tame_thread()
    res["same"] = before == (os.getpriority(os.PRIO_PROCESS, threading.get_native_id()), sorted(os.sched_getaffinity(0)))


t = threading.Thread(target=worker_thread)
t.start()
t.join()
check(res["same"], "Arbeits-Thread bleibt unveraendert (Prioritaet und Kerne)")
check(w.worker_cores([0, 1, 2, 3], 1) == [1, 2, 3] and w.worker_cores([0], 1) == [0], "Kern-Auswahl: erster Kern bleibt frei, ein einzelner Kern bleibt nutzbar")

# Sperrdatei nicht benutzbar -> nie ein Fehler im Auftrag
w.PROTECT = True
w.HEAVY_LOCK_PATH = Path("/proc/gibt/es/nicht/doc2audio.lock")
job = {"status": "läuft"}
try:
    with w.heavy_section(job):
        ok = True
except Exception as e:  # noqa: BLE001
    ok = "Fehler: %s" % e
check(ok is True, "unbenutzbare Sperrdatei fuehrt nicht zum Fehler")
w.PROTECT = False
w.HEAVY_LOCK_PATH = Path(tempfile.mkdtemp()) / "l"
j1, j2 = {"status": "läuft"}, {"status": "läuft"}


def hold():
    with w.heavy_section(j1):
        time.sleep(2.0)


th = threading.Thread(target=hold)
th.start()
time.sleep(0.4)
seen = []
threading.Thread(target=lambda: [seen.append(j2["status"]) or time.sleep(0.1) for _ in range(25)], daemon=True).start()
t0 = time.time()
with w.heavy_section(j2):
    waited = time.time() - t0
th.join()
check(1.0 < waited < 3.5 and "wartet" in seen and j2["status"] == "läuft", "zweiter schwerer Schritt wartet (%.1f s) und zeigt 'wartet'" % waited)

# ---------- Teil 2: mit CPU_PROTECT=1 (eigener Prozess, weil beim Import gelesen)
child = textwrap.dedent('''
    import os, sys, tempfile, threading, subprocess, time
    os.environ["DOC2AUDIO_DATA"] = tempfile.mkdtemp(); os.environ["DOC2AUDIO_CPU_PROTECT"] = "1"
    os.environ["DOC2AUDIO_LOCKDIR"] = sys.argv[2]
    sys.path.insert(0, sys.argv[1])
    import webui as w
    assert w.PROTECT
    res = {}
    def in_worker():
        w.tame_thread()
        res["thread"] = os.getpriority(os.PRIO_PROCESS, threading.get_native_id())
        res["child"] = int(subprocess.check_output([sys.executable, "-c", "import os;print(os.getpriority(os.PRIO_PROCESS,0))"]).strip())
    t = threading.Thread(target=in_worker); t.start(); t.join()
    main = os.getpriority(os.PRIO_PROCESS, threading.get_native_id())
    print("PRIO", res["thread"], res["child"], main)
    if len(sys.argv) > 3:
        job = {"status": "laeuft"}
        with w.heavy_section(job):
            print("A hat die Sperre", flush=True); time.sleep(float(sys.argv[3]))
''')
lockdir = tempfile.mkdtemp()
out = subprocess.run([sys.executable, "-c", child, str(common.ROOT), lockdir], capture_output=True, text=True).stdout
prio = [ln for ln in out.splitlines() if ln.startswith("PRIO")][0].split()[1:]
check(prio == ["10", "10", "0"], "CPU_PROTECT: Arbeits-Thread und Unterprozess nice 10, Web-Thread normal (%s)" % " ".join(prio))
holder = subprocess.Popen([sys.executable, "-c", child, str(common.ROOT), lockdir, "2.5"], stdout=subprocess.PIPE, text=True)
while "A hat die Sperre" not in holder.stdout.readline():
    pass
w.PROTECT = True
w.HEAVY_LOCK_PATH = Path(lockdir) / "doc2audio-heavy.lock"
t0 = time.time()
job = {"status": "läuft"}
with w.heavy_section(job):
    waited = time.time() - t0
holder.wait()
check(waited > 1.0, "Sperre gilt auch zwischen zwei Prozessen/Installationen (%.1f s gewartet)" % waited)
j = {"status": "läuft"}
threading.Timer(1.0, lambda: j.update(cancel=True)).start()
holder = subprocess.Popen([sys.executable, "-c", child, str(common.ROOT), lockdir, "3"], stdout=subprocess.PIPE, text=True)
while "A hat die Sperre" not in holder.stdout.readline():
    pass
try:
    with w.heavy_section(j):
        ok = False
except core.JobCancelled:
    ok = True
holder.wait()
check(ok, "Abbrechen beim Warten auf die Sperre funktioniert")

# ---------- Pause eines Unterprozesses (SIGSTOP/SIGCONT)
busy = [sys.executable, "-c", "import time\nt=time.process_time()\nwhile time.process_time()-t<4.0: pass"]
flag = {"p": False}
runner = threading.Thread(target=lambda: core.run_cancellable(busy, should_pause=lambda: flag["p"], what="Test"))
t0 = time.time()
runner.start()
time.sleep(0.6)
flag["p"] = True
time.sleep(2.8)
stat = subprocess.run(["ps", "-o", "stat=", "--ppid", str(os.getpid())], capture_output=True, text=True).stdout.split()
flag["p"] = False
runner.join()
check(any(s.startswith("T") for s in stat), "pausierter Unterprozess ist angehalten (Status T: %s)" % stat)
check(time.time() - t0 > 5.0, "nach der Pause laeuft er weiter und wird fertig (%.1f s)" % (time.time() - t0))
finish()
