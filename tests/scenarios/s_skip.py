"""Nicht vorlesen: Eintraege lesen, Stempel/Kopfzeilen entfernen, allgemeine Liste und Feld je Buch, Ablauf bis zum Text."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import check, fake_engine, finish, upload, wait_final  # noqa: E402

common.setup(DOC2AUDIO_AUTO_RESUME="0")
import webui as w  # noqa: E402

core = w.core

# --- Eintraege lesen
e = core.parse_skiplist("# Kommentar\n\nUniversitätsbibliothek   Heidelberg\nab\n*\n# #\n  Seite # von #  \nDigitalisiert von *\n")
check(e == ["Universitätsbibliothek Heidelberg", "Seite # von #", "Digitalisiert von *"],
      "Eintraege: Kommentare, Leerzeilen und zu kurze Eintraege fallen weg")
check(len(core.parse_skiplist("\n".join(f"Eintrag Nummer {i}" for i in range(900)))) == core.SKIP_MAX_ENTRIES, "hoechstens 500 Eintraege")
check(max(len(x) for x in core.parse_skiplist("x" * 1000)) == core.SKIP_MAX_LEN, "Eintraege werden auf 200 Zeichen gekuerzt")

# --- entfernen
S = core.strip_unwanted
t = "Das ist der erste Satz.\nUniversitätsbibliothek\nHeidelberg\nDas ist der zweite Satz."
check(S(t, ["Universitätsbibliothek Heidelberg"]) == "Das ist der erste Satz.\n\nDas ist der zweite Satz.",
      "Stempel ueber zwei Zeilen wird entfernt, Absatzgrenze bleibt")
check(S("A UNIVERSITÄTSBIBLIOTHEK HEIDELBERG B", ["Universitätsbibliothek Heidelberg"]) == "A B", "Gross-/Kleinschreibung egal, kein doppeltes Leerzeichen")
check(S("Text Seite 5 von 120 weiter", ["Seite # von #"]) == "Text weiter", "# steht fuer Zahlen")
check(S("Text Seite fünf von 120 weiter", ["Seite # von #"]) == "Text Seite fünf von 120 weiter", "# steht nur fuer Ziffern")
check(S("Eins\nDigitalisiert von Google Books 2012\nZwei", ["Digitalisiert von *"]) == "Eins\n\nZwei", "* steht fuer beliebigen Text bis zum Zeilenende")
check(S("Beiseite 5 von 12 und Heidelberger", ["Seite # von #", "Heidelberg"]) == "Beiseite 5 von 12 und Heidelberger", "nur ganze Woerter")
check(S("Preis (c) 2020 Verlag Meier.", ["(c) 2020 Verlag"]) == "Preis Meier.", "Sonderzeichen werden woertlich genommen")
check(S("Nichts zu tun hier.", ["Stempel"]) == "Nichts zu tun hier." and S("Text", []) == "Text" and S("Text", None) == "Text",
      "ohne Treffer oder ohne Liste bleibt der Text gleich")

# --- Weboberflaeche und Auftrag
c = w.app.test_client()
check("Universitätsbibliothek Heidelberg" in c.get("/nicht-vorlesen").get_data(as_text=True), "Seite zeigt Beispiele, wenn noch nichts gespeichert ist")
check("/nicht-vorlesen" in c.get("/").get_data(as_text=True) and 'name="skip"' in c.get("/").get_data(as_text=True),
      "Link und Feld je Buch auf der Startseite")
r = c.post("/nicht-vorlesen", data={"text": "Bibliothek der Muster-Universität\r\n"})
check(r.status_code == 302 and w.SKIP_FILE.read_text(encoding="utf-8") == "Bibliothek der Muster-Universität\n", "allgemeine Liste wird gespeichert")
check(w.skip_entries({"skip": "Nur fuer dieses Buch"}) == ["Bibliothek der Muster-Universität", "Nur fuer dieses Buch"],
      "allgemeine Liste und Eintraege des Buchs werden zusammengefuehrt")

fake_engine(w, voices=("de_DE-thorsten-medium",), seconds=5.0)
body = ("Es war einmal ein kleines Dorf am Rande eines grossen Waldes. Die Menschen dort lebten einfach und zufrieden.\n"
        "Bibliothek der Muster-Universität\n"
        "Jeden Morgen gingen die Kinder zur Schule und lernten Lesen und Schreiben.\n"
        "Digitalisiert von Google 2012\n"
        "Am Abend sassen alle zusammen am Feuer und erzählten sich Geschichten.\n"
        "Seite 17 von 230\n").encode("utf-8")
upload(c, [("Stempelbuch.txt", body)], skip="Digitalisiert von *\nSeite # von #")
check(wait_final(w), "Auftrag wird fertig")
j = list(w.jobs.values())[0]
text = (w.OUTPUTS / j["id"] / "text.txt").read_text(encoding="utf-8")
check(j["status"] == "fertig" and "Es war einmal" in text and "Am Abend sassen" in text, "Buchtext bleibt erhalten")
check("Muster-Universität" not in text and "Digitalisiert" not in text and "Google" not in text and "Seite 17" not in text,
      "Stempel (allgemeine Liste), Digitalisiert-Vermerk und Seitenzaehler (Liste des Buchs) sind entfernt")
check("Nicht vorlesen: 3 Einträge" in j["settings"], f"Einstellungen nennen die Eintraege: {j['settings']}")
finish()
