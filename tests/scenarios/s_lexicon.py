"""Aussprache-Woerterbuch: Datei lesen, ersetzen, eingebaute deutsche Abkuerzungen, Weboberflaeche, Sprachausgabe."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import check, finish  # noqa: E402

common.setup()
import webui as w  # noqa: E402

core = w.core

# --- Datei lesen
entries = core.parse_lexicon("# Kommentar\n\nGoethe = Gö-te\nEU=E U\nHbf =Hauptbahnhof\nx = a = b\nWeg =\nohne gleich\n= nur rechts\n")
check(entries == [("Goethe", "Gö-te"), ("EU", "E U"), ("Hbf", "Hauptbahnhof"), ("x", "a = b"), ("Weg", "")],
      "Zeilen werden gelesen (Kommentare, leere und kaputte Zeilen werden uebergangen)")

# --- ersetzen
rep = core.lexicon_replacer(entries)
check(rep("Goethe und die EU.") == "Gö-te und die E U.", "Woerter werden ersetzt")
check(rep("Goethes Haus") == "Goethes Haus", "nur ganze Woerter (Goethes bleibt)")
check(rep("EUROPA und eu") == "EUROPA und eu", "Gross-/Kleinschreibung zaehlt, Teilwoerter bleiben")
check(rep("am Hbf, dem Hbf.") == "am Hauptbahnhof, dem Hauptbahnhof.", "mehrfach und vor Satzzeichen")
check(rep("Der Weg ist weit") == "Der  ist weit", "leere Aussprache entfernt den Text")
check(core.lexicon_replacer([])("unveraendert") == "unveraendert", "leeres Woerterbuch aendert nichts")
long_first = core.lexicon_replacer([("Dr.", "Doktor"), ("Dr. Müller", "Doktor Mühler")])
check(long_first("bei Dr. Müller und Dr. Meier") == "bei Doktor Mühler und Doktor Meier", "laengster Eintrag zuerst")
check(core.lexicon_replacer([("a.b", "X")])("a.b und aXb") == "X und aXb", "Sonderzeichen werden woertlich genommen")
check(core.lexicon_replacer([("A", "\\1")])("A") == "\\1", "Rueckwaertsstriche in der Aussprache bleiben unveraendert")

# --- deutsche Stimmen erkennen
for vid, want in (("de_DE-thorsten-medium", True), ("edge:de-DE-KatjaNeural", True), ("pocket:german/jane", True),
                  ("gtts:de", True), ("edge:en-US-JennyNeural", False), ("en_US-lessac-medium", False),
                  ("pocket:french/jane", False), ("", False)):
    check(core.voice_is_german(vid) is want, f"voice_is_german({vid!r}) = {want}")

# --- Sprachausgabe bekommt den ersetzten Text
spoken = []


def fake_synth(text, model, tmp, name, speed=1.0):
    spoken.append(text)
    p = Path(tmp) / ("s%s.flac" % name)
    common.silence(p, 1.0)
    return [(p, 1.0)]


core.synth_chunk = fake_synth


def run(voice, lexicon):
    spoken.clear()
    work, out = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
    core.render_audio([("Siehe z. B. Goethe usw. in der EU.", None)], object(), work, out, "T", fmt="wav",
                      voice_id=voice, lexicon=lexicon)
    return spoken[0]


check(run("de_DE-thorsten-medium", None) == "Siehe zum Beispiel Gö-te und so weiter in der E U.",
      "deutsche Stimme: eingebaute Abkuerzungen und mitgelieferte Standardbibliothek")
check(run("en_US-lessac-medium", None) == "Siehe z. B. Goethe usw. in der EU.",
      "andere Sprache: Abkuerzungen bleiben unberuehrt")
check(run("de_DE-thorsten-medium", [("Goethe", "Gothe"), ("z. B.", "zum Bleistift"), ("EU", "Europa")])
      == "Siehe zum Bleistift Gothe und so weiter in der Europa.",
      "eigene Eintraege gelten und schlagen eingebaute und die Standardbibliothek")

# --- Weboberflaeche
c = w.app.test_client()
r = c.get("/aussprache")
check(r.status_code == 200 and "Goethe = Gö-te" in r.get_data(as_text=True), "Seite zeigt Beispiele, wenn noch nichts gespeichert ist")
check(c.get("/").status_code == 200 and "/aussprache" in c.get("/").get_data(as_text=True), "Link auf der Startseite")
r = c.post("/aussprache", data={"text": "Goethe = Gö-te\r\nBoese </textarea><b>x</b> = y\r\n"})
check(r.status_code == 302 and "/aussprache?ok=1" in r.headers["Location"], "Speichern leitet zurueck")
check(w.LEX_FILE.read_text(encoding="utf-8") == "Goethe = Gö-te\nBoese </textarea><b>x</b> = y\n", "Datei gespeichert (Zeilenenden vereinheitlicht)")
html = c.get("/aussprache?ok=1").get_data(as_text=True)
check("Gespeichert" in html and "&lt;/textarea&gt;" in html and "</textarea><b>" not in html, "Anzeige ist gegen HTML-Einschleusung geschuetzt")
check(w.load_lexicon()[0] == ("Goethe", "Gö-te"), "load_lexicon liest die gespeicherte Datei")
w.LEX_FILE.unlink()
check(w.load_lexicon() == [], "ohne Datei: leeres Woerterbuch")
# --- Standardbibliothek und Sprachen
import re as _re
lib = core.default_library("de")
check(len(lib) > 300 and ("Goethe", "Gö-te") in lib, f"mitgelieferte deutsche Standardbibliothek wird geladen ({len(lib)} Eintraege)")
check(not any(_re.fullmatch(r"[\d.,:%\s]+", k) for k, _ in lib), "keine reinen Zahlen in der Standardbibliothek (die rechnet das Programm im Zusammenhang)")
check(not any(k in ("Post", "So.", "Fr.") for k, _ in lib), "Post/So./Fr. sind nicht in der Standardbibliothek")
check(core.default_library("fr") == [] and core.default_library("") == [], "andere Sprachen: noch keine Standardbibliothek")
same = core.lexicon_replacer(lib)("Am 15.03.2024 um 14:30 Uhr, 3,14 und 10 % im Jahr 1989.")
check(same == "Am 15.03.2024 um 14:30 Uhr, 3,14 und 10 % im Jahr 1989.", "Standardbibliothek zerstoert die Zahlen-Erkennung nicht")
for vid, lang in (("edge:ru-RU-SvetlanaNeural", "ru"), ("zh_CN-huayan-medium", "zh"), ("pocket:french/jane", "fr"),
                  ("hf:facebook/mms-tts-deu", "de"), ("coqui:tts_models/de/thorsten/tacotron2-DCA", "de"), ("", "")):
    check(core.voice_language(vid) == lang, f"voice_language({vid!r}) = {lang!r}")

w.LEX_FILE.write_text("X = allgemein\nNur = allgemein\n", encoding="utf-8")
c.post("/aussprache", data={"sprache": "de", "text": "X = deutsch\n"})
check(w.lex_file("de").name == "aussprache-de.txt" and w.lex_file("de").exists(), "Datei je Sprache wird gespeichert")
d = dict(w.load_lexicon("de"))
check(d["X"] == "deutsch" and d["Nur"] == "allgemein", "Spracheintraege schlagen die allgemeinen")
check(dict(w.load_lexicon("en"))["X"] == "allgemein" and dict(w.load_lexicon(""))["X"] == "allgemein", "andere Sprachen sehen nur die allgemeinen")
html = c.get("/aussprache?sprache=de").get_data(as_text=True)
check('<option value="de" selected>' in html and "Russisch" in html, "Seite zeigt die Sprachliste mit der gewaehlten Sprache")
check("X = deutsch" in html and "mitgelieferte" in html, "Seite der Sprache zeigt den eigenen Text und die Bibliothek")
check("allgemein" in c.get("/aussprache?sprache=unsinn").get_data(as_text=True), "ungueltige Sprache faellt auf 'alle' zurueck")
std = c.get("/aussprache/standard?sprache=de")
check(std.status_code == 200 and "Goethe = Gö-te" in std.get_data(as_text=True) and std.mimetype == "text/plain", "Standardbibliothek ist einsehbar")
check(c.get("/aussprache/standard?sprache=fr").status_code == 404, "Sprache ohne Bibliothek: 404")
w.lex_file("de").unlink()
w.LEX_FILE.unlink()
# --- Lokale deutsche Stimmen bekommen ausgeschriebene Zahlen, Online-Stimmen und andere Sprachen nicht
def run2(voice):
    spoken.clear()
    core.render_audio([("Im Jahr 1989, am 15.03.2024 um 14:30 Uhr.", None)], object(), Path(tempfile.mkdtemp()),
                      Path(tempfile.mkdtemp()), "T", fmt="wav", voice_id=voice, lexicon=[])
    return spoken[0]


WANT = "Im Jahr neunzehnhundertneunundachtzig, am fünfzehnten März zweitausendvierundzwanzig um vierzehn Uhr dreißig."
check(run2("de_DE-thorsten-medium") == WANT, "Piper (deutsch): Jahreszahl, Datum und Uhrzeit werden ausgeschrieben")
check(run2("hf:facebook/mms-tts-deu") == WANT, "Hugging Face (deutsch): ebenso")
check("1989" in run2("edge:de-DE-KatjaNeural"), "Edge (online): Ziffern bleiben, die Stimme liest sie selbst")
check("1989" in run2("en_US-lessac-medium"), "englische Piper-Stimme: Ziffern bleiben")
check("1989" in run2("pocket:german/jane"), "Pocket: wird in der Engine ausgeschrieben, nicht doppelt")
finish()
