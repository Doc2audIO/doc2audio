"""Schutzmechanismen: Speicherwaechter, Pause/Notbremse, Plattenplatz-Waechter."""
import sys
import time
from collections import namedtuple
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import book, check, fake_engine, finish, upload, wait_final, wait_until  # noqa: E402

common.setup(DOC2AUDIO_AUTO_RESUME="0")
import webui as w  # noqa: E402

st = fake_engine(w, seconds=5.0, delay=0.15)
c = w.app.test_client()
V = "de_DE-thorsten-medium"

# ====================== Speicherwaechter (simulierter Rechnerzustand)
sim = {"in": 1000, "out": 5000, "avail": 800, "thrash": False}


def counters():
    if sim["thrash"]:
        sim["in"] += 4000
        sim["out"] += 12000
    return sim["in"], sim["out"]


w.swap_counters = counters
w.mem_available_mb = lambda: sim["avail"]


def reset_guard():
    w._mem.update(tight=False, t=0.0, **{"in": None, "out": None, "rate": 0.0})
    w._mem_grace.clear()


upload(c, [("G.txt", book(12))])
jid = list(w.jobs)[0]
check(wait_until(lambda: st["calls"] >= 3, 20), "Auftrag laeuft")
sim["thrash"] = True
time.sleep(4.0)                                  # Erkennung dauert bis zu 2 s
n1 = st["calls"]
time.sleep(2.5)
check(st["calls"] == n1, "starkes Auslagern: keine neuen Abschnitte mehr gestartet")
check("Arbeitsspeicher" in (w.jobs[jid].get("throttle") or ""), "Hinweis am Auftrag: %s" % w.jobs[jid].get("throttle"))
info = c.get("/info").get_json()
check(info["mem_tight"] is True and "mem_free_mb" in info, "Infozeile meldet knappen Speicher")
check("Läuft –" in c.get("/alt", headers={"User-Agent": "iPod OS 4_2"}).get_data(as_text=True), "klassische Ansicht zeigt den Grund")
sim["thrash"] = False
check(wait_until(lambda: st["calls"] > n1, 15) and "throttle" not in w.jobs[jid], "nach Beruhigung geht es weiter, Hinweis verschwindet")
check(wait_final(w, 90), "Auftrag wird fertig")

# Abbrechen waehrend des Wartens
w.jobs.clear()
reset_guard()
st["calls"] = 0
upload(c, [("H.txt", book(12))])
jid = list(w.jobs)[0]
wait_until(lambda: st["calls"] >= 2, 20)
sim["thrash"] = True
check(wait_until(lambda: w.jobs[jid].get("throttle"), 12), "Auftrag wartet auf Speicher")
c.post("/delete/%s" % jid)
check(wait_until(lambda: w.jobs.get(jid, {}).get("status", "weg") in ("abgebrochen", "weg"), 10), "Abbrechen beim Warten funktioniert")
sim["thrash"] = False
wait_until(lambda: all(j["status"] in w.FINAL for j in w.jobs.values()), 10)

# Hysterese, hoechste Wartezeit und Schonfrist, abschaltbar
reset_guard()
sim.update(avail=40, thrash=False)
w._mem["t"] = 0.0
check(w.memory_tight(), "sehr wenig freier Speicher (40 MB) gilt als knapp")
sim["avail"] = 900
time.sleep(2.2)
w.memory_tight()
time.sleep(2.2)
check(not w.memory_tight(), "bei genug freiem Speicher wieder frei")
w._mem.update(tight=True, t=time.time() + 1000)
w.MEM_MAX_WAIT_S = 3
job = {"id": "gx"}
t0 = time.time()
w.memory_gate(job)()
t1 = time.time() - t0
t0 = time.time()
w.memory_gate(job)()
t2 = time.time() - t0
check(2.5 < t1 < 6 and t2 < 0.5, "Wartezeit ist begrenzt (%.1f s), danach Schonfrist (%.1f s)" % (t1, t2))
w.MEM_GUARD = False
check(not w.memory_tight(), "Waechter laesst sich abschalten")
w.MEM_GUARD = True

# ====================== Pause und Notbremse
w.jobs.clear()
reset_guard()
sim.update(avail=800, thrash=False)
st["calls"] = 0
upload(c, [("P.txt", book(12))])
jid = list(w.jobs)[0]
wait_until(lambda: st["calls"] >= 2, 20)
check(c.post("/pause/%s" % jid).get_json()["paused"] is True, "Pause")
time.sleep(1.0)
a = st["calls"]
time.sleep(2.0)
check(st["calls"] == a, "waehrend der Pause werden keine Abschnitte gesprochen")
jv = [j for j in c.get("/jobs").get_json() if j["id"] == jid][0]
check(jv["paused_view"] is True, "Auftrag ist als pausiert markiert")
check("PAUSIERT" in c.get("/alt", headers={"User-Agent": "iPod OS 4_2"}).get_data(as_text=True), "klassische Ansicht zeigt PAUSIERT")
c.post("/pause/%s" % jid)
check(wait_until(lambda: st["calls"] > a, 10), "'Weiter' setzt den Auftrag fort")
check(c.post("/pause-all").get_json()["paused"] is True and c.get("/info").get_json()["paused_all"] is True, "Notbremse haelt alle an")
time.sleep(1.0)
a = st["calls"]
time.sleep(1.5)
check(st["calls"] == a, "bei Notbremse keine neuen Abschnitte")
c.post("/pause-all")
check(wait_final(w, 90), "nach Freigabe wird der Auftrag fertig")

# ====================== Plattenplatz-Waechter
DU = namedtuple("usage", "total used free")
real = w.shutil.disk_usage
w.shutil.disk_usage = lambda p: DU(15e9, 14.5e9, 477e6)
r = upload(c, [("D.txt", book(4))])
w.shutil.disk_usage = real
check(r.status_code == 400 and "Zu wenig freier Speicher" in r.get_data(as_text=True), "neuer Auftrag bei zu wenig Platz wird abgelehnt (verstaendliche Meldung)")
w.jobs.clear()
calls = {"i": 0}


def shrinking(p):
    calls["i"] += 1
    return DU(15e9, 14e9, 5e9 if calls["i"] < 8 else 250e6)


w.shutil.disk_usage = shrinking
upload(c, [("E.txt", book(12))])
wait_final(w, 90)
w.shutil.disk_usage = real
j = list(w.jobs.values())[0]
check(j["status"] == "Fehler" and "fast voll" in j["error"] and w.can_resume(j["id"], j),
      "laufender Auftrag haelt bei zu wenig Platz an und bleibt fortsetzbar")
finish()
