"""Pocket TTS: Stimmenliste, Engine-Start, Sprechen, Fehlerfall - mit Attrappe fuer das Paket pocket_tts
(kein Modell, kein Internet noetig)."""
import os
import sys
import tempfile
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import check, finish  # noqa: E402

common.setup()
root = Path(tempfile.mkdtemp(prefix="tts-root-"))
os.environ["TTS_ROOT"] = str(root)

# Attrappe des Pakets pocket_tts (liefert eine kurze Schwingung; Stimme "kaputt" loest einen Fehler aus)
fake = Path(tempfile.mkdtemp(prefix="fake-pocket-"))
(fake / "pocket_tts.py").write_text('''
import os
import numpy as np
class _A:
    def __init__(self, a): self.a = a
    def numpy(self): return self.a
class TTSModel:
    sample_rate = 24000
    @classmethod
    def load_model(cls, language=None, **kw):
        if language == "unbekannt":
            raise RuntimeError("Sprache nicht bekannt")
        offline = os.environ.get("HF_HUB_OFFLINE") == "1"
        if os.environ.get("FAKE_ENV_LOG"):
            open(os.environ["FAKE_ENV_LOG"], "a").write(("offline" if offline else "online") + "\\n")
        if os.environ.get("FAKE_MISS") and offline:
            raise RuntimeError("Cannot find the requested files in the local cache and outgoing traffic has been disabled.")
        m = cls(); m.language = language; m.temp = 1.0; return m
    def get_state_for_audio_prompt(self, voice, **kw):
        if voice == "kaputt":
            raise RuntimeError("Stimme nicht gefunden")
        return {"voice": voice, "lang": self.language}
    def generate_audio(self, state, text, **kw):
        import os
        if os.environ.get("FAKE_LOG"):
            open(os.environ["FAKE_LOG"], "a", encoding="utf-8").write(text + "\\n")
        if "FEHLER" in text:
            raise RuntimeError("Absturz im Test")
        dur = max(0.5, len(text) / 15.0)
        if "ZUSTOTTERN" in text and self.temp >= 0.99:      # nur bei normaler Temperatur zu lang
            dur *= 6
        if "HARTNAECKIG" in text:                           # immer zu lang
            dur *= 6
        t = np.arange(int(24000 * dur)) / 24000
        return _A((0.2 * np.sin(2 * np.pi * 220 * t)).astype("float32"))
''', encoding="utf-8")
(fake / "torch.py").write_text("""
_n = 4
def get_num_threads(): return _n
def set_num_threads(n):
    global _n
    _n = n
""", encoding="utf-8")
os.environ["PYTHONPATH"] = str(fake) + os.pathsep + os.environ.get("PYTHONPATH", "")

import doc2audio as core  # noqa: E402

# 1) ohne Umgebung: keine Pocket-Stimmen, Engine meldet sich verstaendlich
check(not any(k.startswith("pocket:") for k in core.backend_voices()), "ohne venv-pocket keine Pocket-Stimmen")
try:
    core.open_voice("pocket:german/jane")
    check(False, "ohne venv-pocket muss ein Fehler kommen")
except RuntimeError as e:
    check("--with-pocket" in str(e), "Fehlermeldung nennt --with-pocket")

# 2a) halb fertige Umgebung (Python da, aber torch/pocket_tts fehlen, z. B. Download abgebrochen): keine Stimmen
(root / "venv-pocket" / "bin").mkdir(parents=True)
(root / "venv-pocket" / "bin" / "python").symlink_to(sys.executable)
check(not any(k.startswith("pocket:") for k in core.backend_voices()), "halb fertige Umgebung bietet keine Stimmen an")
try:
    core.open_voice("pocket:german/jane")
    check(False, "halb fertige Umgebung muss einen Fehler melden")
except RuntimeError as e:
    check("nicht (vollstaendig) installiert" in str(e), "Fehler nennt unvollstaendige Installation")
# 2b) vollstaendige Umgebung (torch und pocket_tts vorhanden)
sp = root / "venv-pocket" / "lib" / "python3.12" / "site-packages"
(sp / "torch").mkdir(parents=True)
(sp / "pocket_tts").mkdir(parents=True)
v = core.backend_voices()
pv = {k: n for k, n in v.items() if k.startswith("pocket:")}
check(len(pv) == len(core.POCKET_VOICES) == 24, f"24 Pocket-Stimmen in der Liste ({len(pv)})")
check("pocket:german/jane" in pv and "pocket:german/juergen" in pv, "Jane und Juergen sind dabei")
check(pv["pocket:german/bill_boerst"].startswith("Bill Boerst"), "Anzeigename schoen formatiert")
check(core.engine_name("pocket:german/jane") == "Pocket TTS" and not core.is_online("pocket:german/jane"),
      "Engine heisst Pocket TTS und arbeitet offline")
check(core.split_voice("pocket:german/jane") == ("pocket", "german/jane"), "Stimmen-ID wird richtig zerlegt")

# 3) weitere Sprache ueber voices.conf
(root / "config").mkdir()
(root / "config" / "voices.conf").write_text("POCKET_LANGS=(german french)\n", encoding="utf-8")
v = core.backend_voices()
check("pocket:french/jane" in v and "pocket:german/jane" in v, "weitere Sprache aus voices.conf erscheint")

# 4) Sprechen
eng = core.open_voice("pocket:german/jane")
try:
    out = Path(tempfile.mkdtemp()) / "t.wav"
    eng.speak("Guten Abend, liebe Hoererinnen und Hoerer.", out)
    with wave.open(str(out)) as w:
        secs = w.getnframes() / w.getframerate()
    check(out.exists() and 2.0 < secs < 4.0, f"WAV erzeugt ({secs:.2f} s)")
    # 5) Fehler im Modell wird als verstaendlicher Fehler weitergegeben, Engine lebt weiter
    try:
        eng.speak("FEHLER", Path(tempfile.mkdtemp()) / "x.wav")
        check(False, "Fehler im Modell muss gemeldet werden")
    except RuntimeError as e:
        check("Absturz im Test" in str(e), "Modellfehler kommt als Meldung an")
    out2 = Path(tempfile.mkdtemp()) / "t2.wav"
    eng.speak("Und weiter geht es.", out2)
    check(out2.exists(), "nach einem Fehler spricht die Engine weiter")
finally:
    eng.close()

# 6) falsche Stimme / Sprache: Laden scheitert mit Meldung
for vid, wort in (("pocket:german/kaputt", "Stimme nicht gefunden"), ("pocket:unbekannt/jane", "Sprache nicht bekannt")):
    try:
        core.open_voice(vid).close()
        check(False, f"{vid}: Laden muss scheitern")
    except RuntimeError as e:
        check(wort in str(e), f"{vid}: Meldung enthaelt '{wort}'")

# 7) Bezeichnung in Listen
check("Jane" in core.voice_label("pocket:german/jane"), "voice_label zeigt den Namen") if hasattr(core, "voice_label") else None

# 8) Weboberflaeche: eigene Gruppe "Pocket TTS" mit allen Stimmen
import webui as w  # noqa: E402
groups = dict(w.voice_groups())
pg = [g for g in groups if g.startswith("Pocket TTS")]
check(len(pg) == 1, "Weboberflaeche zeigt eine Pocket-Gruppe")
if pg:
    ids = [vid for vid, _ in groups[pg[0]]]
    check("pocket:german/jane" in ids and "pocket:french/jane" in ids, "Stimmen in der Gruppe (deutsch und franzoesisch)")
    check("offline" in pg[0] and "ONLINE" not in pg[0], "Gruppe ist als offline gekennzeichnet")

# 9) Installer laedt alle Stimmen vorab (Liste muss zu doc2audio.py passen)
inst = (Path(__file__).resolve().parent.parent.parent / "install-doc2audio.sh").read_text(encoding="utf-8")
check(all(f'"{v}"' in inst for v in core.POCKET_VOICES), "Installer laedt alle 24 Stimmen vorab")
check('chown -R "$run_user"' in inst and "TTS_RUN_USER" in inst, "Installer uebergibt den Stimmen-Cache an den Dienstbenutzer")

# 10) Fehlermeldungen nennen die wirkliche Ursache statt pauschal Speichermangel
m1 = core._worker_death_message(1, "ModuleNotFoundError: No module named 'numpy'")
check("Python-Modul" in m1 and "numpy" in m1 and "Arbeitsspeicher" not in m1, "fehlendes Modul wird als solches gemeldet")
m2 = core._worker_death_message(1, "PermissionError: [Errno 13] Permission denied: '/opt/tts'")
check("Schreibrechte" in m2, "fehlende Schreibrechte werden gemeldet")
m3 = core._worker_death_message(-9, "")
check("Arbeitsspeicher" in m3, "Abbruch durch Signal 9 wird als Speichermangel gemeldet")
check("Arbeitsspeicher" not in core._worker_death_message(1, "RuntimeError: kaputt"), "anderer Fehler ohne falschen Speicher-Hinweis")

# 11) Zahlen werden fuer Pocket TTS ausgeschrieben
N = core.normalize_de
cases = {
    "Im Jahr 1989 fiel die Mauer.": "Im Jahr neunzehnhundertneunundachtzig fiel die Mauer.",
    "Am 15.03.2024 um 14:30 Uhr.": "Am fünfzehnten März zweitausendvierundzwanzig um vierzehn Uhr dreißig.",
    "Es kostet 3,50 € oder 12 %.": "Es kostet drei Euro fünfzig oder zwölf Prozent.",
    "Die Zahl 1.234.567": "Die Zahl eine Million zweihundertvierunddreißigtausendfünfhundertsiebenundsechzig",
    "1001 und 105 und 21": "eintausendeins und einhundertfünf und einundzwanzig",
    "Von 1939 bis 1945 gab es 1500 Euro": "Von neunzehnhundertneununddreißig bis neunzehnhundertfünfundvierzig gab es eintausendfünfhundert Euro",
    "5 km, 3,14 und 21 °C": "fünf Kilometer, drei Komma eins vier und einundzwanzig Grad Celsius",
    "B12, A4 und 3D bleiben": "B12, A4 und 3D bleiben",
    "Kein Zahlentext hier.": "Kein Zahlentext hier.",
    "1989 fiel die Mauer.": "neunzehnhundertneunundachtzig fiel die Mauer.",
    "Das Buch erschien 1925.": "Das Buch erschien neunzehnhundertfünfundzwanzig.",
    "Etwa 1500 Menschen und 1200 Teilnehmer": "Etwa eintausendfünfhundert Menschen und eintausendzweihundert Teilnehmer",
}
for src, want in cases.items():
    check(N(src) == want, f"normalize_de: {src!r}")
check(core.number_to_german(0) == "null" and core.number_to_german(2000000) == "zwei Millionen",
      "number_to_german: null, zwei Millionen")

import tempfile as _tf
log = Path(_tf.mkdtemp()) / "gesprochen.txt"
os.environ["FAKE_LOG"] = str(log)
eng = core.open_voice("pocket:german/jane")
try:
    eng.speak("Im Jahr 1989 waren es 21 Personen.", Path(_tf.mkdtemp()) / "n.wav")
finally:
    eng.close()
spoken = log.read_text(encoding="utf-8")
check("neunzehnhundertneunundachtzig" in spoken and "einundzwanzig" in spoken and "1989" not in spoken,
      "Pocket-Engine uebergibt ausgeschriebene Zahlen")
check("pip_retry torch --index-url https://download.pytorch.org/whl/cpu" in inst,
      "Installer nimmt den CPU-Index fuer PyTorch auch auf ARM")
cons = (Path(__file__).resolve().parent.parent.parent / "constraints-pocket.txt").read_text(encoding="utf-8")
check(cons in inst, "constraints-pocket.txt steht unveraendert im Installer")
check("tokenizers==0.23.3" in cons and "pocket-tts==4.0.1" in cons, "tokenizers und pocket-tts sind festgelegt")
check('pip_retry -c "$cons" pocket-tts' in inst, "Installer nutzt die festgelegten Versionen")
check("--uninstall" in inst and "ZUERST entfernen" in inst, "Installer weist auf das Entfernen der alten Version hin")

# 12) Namensnennung und Hinweis in den Metadaten, Musik-Standard 5 %
import inspect
c1 = core.voice_credit("pocket:german/jane")
check("Jane" in c1 and "VCTK" in c1 and "CC BY 4.0" in c1 and "privaten Gebrauch" in c1, "Jane: Quelle, Lizenz und Hinweis")
check("nicht-kommerzielle" in core.voice_credit("pocket:german/jean"), "Jean: nur nicht-kommerziell")
check("nicht geklaert" in core.voice_credit("pocket:german/juergen"), "Juergen: Lizenz ungeklaert wird so gesagt")
check("privaten Gebrauch" in core.voice_credit("edge:de-DE-KatjaNeural"), "andere Engines: allgemeiner Hinweis")
check(inspect.signature(core.encode_group).parameters["bgvol"].default == 5, "Musik-Standard im Kern: 5 %")
check('value="5"' in (Path(__file__).resolve().parent.parent.parent / "webui.py").read_text(encoding="utf-8"),
      "Musik-Standard im Formular: 5 %")
# 13) Qualitaetspruefung: zu lange Abschnitte werden neu gesprochen
def gesprochen(text):
    log2 = Path(tempfile.mkdtemp()) / "q.txt"
    os.environ["FAKE_LOG"] = str(log2)
    e = core.open_voice("pocket:german/jane")
    try:
        o = Path(tempfile.mkdtemp()) / "q.wav"
        e.speak(text, o)
        with wave.open(str(o)) as w2:
            secs2 = w2.getnframes() / w2.getframerate()
        n = len(log2.read_text(encoding="utf-8").splitlines()) if log2.exists() else 0
        return e, secs2, n
    finally:
        e.close()

e1, s1, n1 = gesprochen("Ein ganz normaler Satz ohne jede Besonderheit.")
check(n1 == 1 and e1.qc_retried == 0 and not e1.quality_notes, "normaler Satz: ein Versuch, kein Hinweis")
e2, s2, n2 = gesprochen("ZUSTOTTERN: dieser Satz klingt zuerst viel zu lang.")
check(n2 == 2 and e2.qc_retried == 1 and not e2.quality_notes and s2 < 6, f"zu lang: ein neuer Versuch genuegt ({n2} Versuche, {s2:.1f} s)")
e3, s3, n3 = gesprochen("HARTNAECKIG: dieser Satz bleibt immer viel zu lang.")
check(n3 == 3 and e3.qc_retried == 1 and len(e3.quality_notes) == 1, f"bleibt zu lang: 3 Versuche, dann Hinweis ({n3})")
e4, s4, n4 = gesprochen("HARTNAECKIG")
check(n4 == 1 and not e4.quality_notes, "sehr kurzer Text wird nicht geprueft")
os.environ["DOC2AUDIO_POCKET_QC"] = "0"
e5, s5, n5 = gesprochen("HARTNAECKIG: Pruefung ist hier ausgeschaltet worden.")
check(n5 == 1 and not e5.quality_notes, "Pruefung laesst sich mit DOC2AUDIO_POCKET_QC=0 abschalten")
del os.environ["DOC2AUDIO_POCKET_QC"]
check(core.speech_ratio("x" * 150, 10.0) == 1.0, "speech_ratio: 150 Zeichen in 10 s = erwartet")

# Hinweis am Ende der Produktion
os.environ["FAKE_LOG"] = str(Path(tempfile.mkdtemp()) / "r.txt")
eng = core.open_voice("pocket:german/jane")
work, outd = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
files, note = core.render_audio([("ZUSTOTTERN: erster Abschnitt, der sich verhaspelt.", None),
                                 ("HARTNAECKIG: zweiter Abschnitt, der immer zu lang bleibt.", None),
                                 ("Dritter Abschnitt ist ganz normal und unauffaellig.", None)],
                                eng, work, outd, "T", fmt="wav", voice_id="pocket:german/jane")
check("neu gesprochen" in note and "anhören" in note and "HARTNAECKIG" in note, f"Hinweis nennt Wiederholungen und auffaellige Abschnitte: {note!r}")
# 14) Speicher-Rechte: zuerst offline lesen, nur bei Bedarf und beschreibbarem Ordner online nachladen
cache_dir = root / "voices" / "pocket"
cache_dir.mkdir(parents=True, exist_ok=True)
envlog = Path(_tf.mkdtemp()) / "env.txt"
os.environ["FAKE_ENV_LOG"] = str(envlog)
os.environ.pop("FAKE_MISS", None)
core.open_voice("pocket:german/jane").close()
check(envlog.read_text().split() == ["offline"], "normal: das Modell wird nur aus dem lokalen Speicher geladen (offline)")
envlog.unlink()
os.environ["FAKE_MISS"] = "1"
core.open_voice("pocket:german/mary").close()
check(envlog.read_text().split() == ["offline", "online"], "fehlt etwas und der Ordner ist beschreibbar: einmal online nachladen")
envlog.unlink()
_real_access = os.access
os.access = lambda p, m: False if str(p).endswith("voices/pocket") else _real_access(p, m)
try:
    core.open_voice("pocket:german/mary")
    check(False, "nicht beschreibbarer Ordner: Fehler erwartet")
except RuntimeError as e:
    check("Installationsskript" in str(e) and envlog.read_text().split() == ["offline"],
          "fehlt etwas und der Ordner ist nicht beschreibbar: kein Nachladen, klare Meldung")
finally:
    os.access = _real_access
os.environ.pop("FAKE_MISS", None)
pe = core._worker_death_message(1, "PermissionError: [Errno 13] Permission denied: '/opt/tts/voices/pocket/hub/tmpabc'")
check("sudo chown -R" in pe and "/opt/tts/voices/pocket " in pe and "tmpabc" in pe, "Schreibrechte-Fehler nennt den Reparaturbefehl")
# 15) Rechen-Threads und Messwerte
e0 = core.open_voice("pocket:german/jane")
check(e0.threads == 4, f"Standard: die Engine meldet die Threads des Modells ({e0.threads})")
e0.close()
os.environ["DOC2AUDIO_POCKET_THREADS"] = "3"
e3 = core.open_voice("pocket:german/jane")
check(e3.threads == 3, f"DOC2AUDIO_POCKET_THREADS=3 begrenzt die Rechen-Threads ({e3.threads})")
e3.close()
os.environ["DOC2AUDIO_POCKET_THREADS"] = "abc"
e4 = core.open_voice("pocket:german/jane")
check(e4.threads == 4, "ungueltiger Wert wird ignoriert")
e4.close()
del os.environ["DOC2AUDIO_POCKET_THREADS"]
os.environ["FAKE_LOG"] = str(Path(_tf.mkdtemp()) / "m.txt")
em = core.open_voice("pocket:german/jane")
files, note = core.render_audio([("Das ist der erste Abschnitt mit einigen Woertern darin.", None),
                                 ("Und hier kommt noch ein zweiter ganz normaler Abschnitt.", None)],
                                em, Path(_tf.mkdtemp()), Path(_tf.mkdtemp()), "T", fmt="wav", voice_id="pocket:german/jane")
check(em.stat_words == 18 and em.stat_audio > 2 and em.stat_compute > 0, f"Zaehler: {em.stat_words} Woerter, {em.stat_audio:.1f} s Hoerbuch")
check("Pocket TTS Messwerte" in note and "Echtzeitfaktor" in note and "18 Wörter" in note and "Rechen-Threads: 4" in note,
      f"Hinweis nennt Echtzeitfaktor, Woerter und Threads: {note!r}")
check("Echtzeitfaktor 0,0" in note and "0.0" not in note.split("Echtzeitfaktor")[1][:6], "Zahlen im Hinweis mit Komma")
check("POCKET_THREADS:DOC2AUDIO_POCKET_THREADS" in inst, "Installer reicht POCKET_THREADS an den Dienst weiter")
check(core._dur(37) == "37 s" and core._dur(245) == "4 min 05 s" and core._dur(11520) == "3 h 12 min", "_dur: Sekunden lesbar")
finish()
