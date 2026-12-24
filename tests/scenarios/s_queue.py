"""Warteschlange: Parallelbetrieb (Schalter, Standard aus) und automatisches Fortsetzen."""
import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import book, check, fake_engine, finish, upload, wait_final, wait_until  # noqa: E402

common.setup(DOC2AUDIO_ONLINE_JOBS="2", DOC2AUDIO_PARALLEL=None, DOC2AUDIO_AUTO_RESUME="3", DOC2AUDIO_AUTO_RESUME_DELAY="1")
import webui as w  # noqa: E402

ONLINE, LOCAL = "azure:de-DE-KatjaNeural", "de_DE-thorsten-medium"
st = fake_engine(w, voices=(ONLINE, LOCAL), seconds=5.0, delay=0.25)
c = w.app.test_client()

# Gleichzeitigkeit messen
lock, active, peak = threading.Lock(), [0], [0]
_orig = w.core.synth_chunk


def tracked(*a, **k):
    with lock:
        active[0] += 1
        peak[0] = max(peak[0], active[0])
    try:
        return _orig(*a, **k)
    finally:
        with lock:
            active[0] -= 1


w.core.synth_chunk = tracked

# --- Parallelbetrieb: Standard AUS, alle Auftraege nacheinander
check(c.get("/info").get_json()["parallel"] is False, "Standard: Parallelbetrieb ist aus")
for i in range(3):
    upload(c, [("O%d.txt" % i, book(5))], voice=ONLINE)
upload(c, [("L.txt", book(5))], voice=LOCAL)
time.sleep(1.0)
reasons = [j.get("wait_reason") for j in c.get("/jobs").get_json() if j["status"] == "wartet"]
check(wait_final(w, 120), "vier Auftraege (3 online, 1 lokal) werden fertig")
check(peak[0] == 1, "ohne Schalter nie mehr als ein Auftrag gleichzeitig (Spitze %d)" % peak[0])
check(reasons and "nacheinander" in reasons[0] and "Parallel" in reasons[0], "wartender Auftrag nennt den Grund und den Schalter")

# --- einschalten (bleibt gespeichert), dann laufen Online-Auftraege parallel
r = c.post("/settings/parallel", json={"on": True})
check(r.get_json() == {"ok": True, "parallel": True} and json.loads(w.SETTINGS_PATH.read_text())["parallel"] is True, "Schalter an, in settings.json gespeichert")
check(c.post("/settings/parallel", json={"on": "ja"}).status_code == 400, "ungueltige Anfrage wird abgewiesen")
w.jobs.clear()
peak[0] = 0
for i in range(3):
    upload(c, [("P%d.txt" % i, book(5))], voice=ONLINE)
upload(c, [("PL.txt", book(5))], voice=LOCAL)
check(wait_final(w, 120), "Auftraege mit Parallelbetrieb werden fertig")
check(peak[0] >= 2, "mit Schalter laufen Auftraege gleichzeitig (Spitze %d)" % peak[0])
c.post("/settings/parallel", json={"on": False})
check("Parallel arbeiten: aus" in c.get("/alt", headers={"User-Agent": "iPod OS 4_2"}).get_data(as_text=True), "klassische Ansicht zeigt den Schalter")

# --- automatisches Fortsetzen
w.core.synth_chunk = _orig
SIGKILL = "Command died with <Signals.SIGKILL: 9>."
w.jobs.clear()
st.update(calls=0, fail_at=8, fail_times=1, fail_msg=SIGKILL)
upload(c, [("A.txt", book(8))], voice=LOCAL, split="15")
jid = list(w.jobs)[0]
check(wait_until(lambda: w.jobs[jid].get("auto_tries") == 1, 30), "vom System beendet (SIGKILL): automatischer Neustart wird geplant")
check(wait_until(lambda: w.jobs[jid]["status"] == "fertig", 60), "nach dem automatischen Neustart wird der Auftrag fertig")
check(len([f for f in w.jobs[jid]["files"] if f["name"].endswith(".mp3")]) >= 1 and not (w.OUTPUTS / jid / "work").exists(), "Hoerbuch ist vollstaendig, Zwischenstand aufgeraeumt")

w.jobs.clear()
st.update(calls=0, fail_at=3, fail_times=1, fail_msg="Absturz im Test")
upload(c, [("B.txt", book(8))], voice=LOCAL, split="15")
jid = list(w.jobs)[0]
wait_final(w)
time.sleep(2.5)
check(w.jobs[jid]["status"] == "Fehler" and not w.jobs[jid].get("auto_tries"), "dauerhafter Fehler: kein automatischer Neustart")

w.jobs.clear()
st.update(calls=0, fail_at=0, always_fail=SIGKILL)
upload(c, [("C.txt", book(8))], voice=LOCAL, split="15")
jid = list(w.jobs)[0]
check(wait_until(lambda: w.jobs[jid].get("auto_tries", 0) >= 3 and w.jobs[jid]["status"] == "Fehler" and not w.jobs[jid].get("auto_retry_at"), 60),
      "bei Dauerfehler hoechstens 3 Versuche, danach bleibt der Fehler")
time.sleep(1.5)
check(w.jobs[jid].get("auto_tries") == 3 and w.jobs[jid]["status"] == "Fehler", "kein vierter Versuch")

w.jobs.clear()
st.update(calls=0, fail_at=0, always_fail=None)
st.update(fail_at=8, fail_times=1, fail_msg=SIGKILL)
w.AUTO_RESUME_DELAY = 5
upload(c, [("D.txt", book(8))], voice=LOCAL, split="15")
jid = list(w.jobs)[0]
check(wait_until(lambda: w.jobs[jid].get("auto_retry_at"), 30), "Auftrag wartet auf den Neustart")
reason = [j["wait_reason"] for j in c.get("/jobs").get_json() if j["id"] == jid][0]
check("automatischer Neustart" in reason, "Anzeige: %s" % reason)
c.post("/delete/%s" % jid)
time.sleep(6.5)
check(jid not in w.jobs, "Abbrechen beim Warten: der Auftrag bleibt weg")

# --- nach Neustart des Dienstes: unterbrochene Auftraege werden wieder aufgenommen
w.jobs.clear()
w.AUTO_RESUME_DELAY = 1
st.update(calls=0, fail_at=8, fail_times=1, fail_msg="Absturz im Test")
upload(c, [("E.txt", book(8))], voice=LOCAL, split="15")
jid = list(w.jobs)[0]
wait_final(w)
meta = json.loads((w.OUTPUTS / jid / "meta.json").read_text())
meta["state"], meta["auto_tries"] = "unterbrochen", 0
(w.OUTPUTS / jid / "meta.json").write_text(json.dumps(meta))
w.jobs.clear()
w.restore()
w.TMP_DIR.mkdir(exist_ok=True)
check(w.jobs[jid]["status"] == "unterbrochen", "nach 'Neustart' steht der Auftrag auf unterbrochen")
st.update(calls=0, fail_at=0)
w.autoresume_after_restart()
check(wait_until(lambda: w.jobs[jid]["status"] == "fertig", 60), "unterbrochener Auftrag wird nach dem Neustart selbst fortgesetzt")
finish()
