# Doc2AudIO – Dokumente als Hörbuch – Version 0.0.17

[English](README.md) · **Deutsch** · [Änderungsprotokoll](CHANGELOG.de.md) · [Mitmachen](CONTRIBUTING.md) · [Sicherheit](SECURITY.md)

Ein kleines, selbst gehostetes Programm, das **Bücher in Hörbücher verwandelt**: Datei hochladen, Stimme wählen, fertige MP3-/M4A-Dateien herunterladen. Standardmäßig läuft alles **offline auf dem eigenen Gerät** (Raspberry Pi oder Linux-PC), es wird kein Text an einen Cloud-Dienst geschickt. Nur wenn du ausdrücklich eine Online-Stimme (Edge, Azure, Google) wählst, geht der Text ins Internet; solche Stimmen sind deutlich markiert. Bedient wird es im Browser, auch vom Handy aus.

- Entwickelt **mit KI-Unterstützung** (Claude, Anthropic) nach den Anforderungen, Tests und Rückmeldungen des Projektbetreuers und weiterer Nutzer
- Lizenz: **MIT** (siehe `LICENSE`) – kostenlos, frei nutzbar, veränderbar und weitergebbar
- Sprachausgabe: [Piper](https://github.com/OHF-Voice/piper1-gpl) (offline, gute Stimmen in vielen Sprachen); optional zusätzlich Microsoft Edge, Azure, Google, Coqui und Hugging Face (siehe Abschnitt 5)

---

**Herkunft:** Doc2AudIO ist eine eigenständige Weiterentwicklung (Fork) von [pdf2mp3](https://github.com/Vielfaltwald/pdf2mp3) von Vielfaltwald (MIT-Lizenz). Der Urheberrechts- und Lizenzhinweis des Originals bleibt erhalten, siehe `LICENSE` und `THIRD_PARTY.md`. Bis Version 0.0.16 hieß dieser Zweig „PDF2MP3 Pocket“.

## 1. Was das Programm kann

**Eingabe**
- **PDF** (mit Text), **eingescannte PDFs** per eingebauter Texterkennung (OCR)
- **EPUB, DOCX, ODT, FB2, HTML, Markdown, TXT**; MOBI/AZW3/RTF/LIT, wenn zusätzlich Calibre und Pandoc installiert sind
- Passwortgeschützte PDFs (Passwort-Feld); beschädigte PDFs werden erkannt und leicht repariert oder mit klarer Meldung abgelehnt
- Seitenbereich wählbar (nur PDFs)
- E-Books mit Kopierschutz (DRM) werden **abgelehnt**, es gibt keine Umgehung

**Texterkennung (OCR) für Scans**
- Modus: automatisch (nur wenn kein Text vorhanden) / aus / immer
- Schriftarten: Antiqua, **Fraktur / Altdeutsch** (mehrere Modelle zum Vergleichen), Mischtexte
- Eine **Textprüfung** erkennt Kauderwelsch (z. B. schlechte Fraktur-Erkennung) und bricht ab, statt sinnlose Laute vorzulesen. Ist die vorhandene Textebene eines PDFs unbrauchbar, wird die OCR automatisch neu durchgeführt.
- Das texterkannte PDF wird mitgespeichert: beim nächsten Vorlesen mit anderen Einstellungen entfällt der langsamste Schritt.

**Stimmen und Ausgabe**
- **Alle guten Piper-Stimmen** der gewünschten Sprachen (Standard: alle deutschen in den Stufen low, medium und high, z. B. Thorsten, Ramona, Kerstin …), auswählbar nach Sprache sortiert; weitere Sprachen jederzeit nachinstallierbar
- **Weitere Engines wählbar:** Microsoft Edge (online, kostenlos), Microsoft Azure (online, Schlüssel nötig), Google (online), Coqui und Hugging Face (offline, schwer). Sie erscheinen in der Stimmenauswahl, sobald sie eingerichtet sind; Online-Engines sind deutlich markiert.
- Findet auch Stimmen aus anderen Ordnern (z. B. `/opt/tts/voices`), siehe Abschnitt 5
- Der Befehl `tts` (z. B. `tts test "Hallo, Welt!"`) macht dieselben Stimmen systemweit auf der Kommandozeile nutzbar
- Sprechgeschwindigkeit 0,7× bis 1,6× (Tonhöhe bleibt gleich)
- Formate: **MP3, M4A/AAC, Opus, WAV**; Qualität 32 bis 128 kbit/s (steuert die Dateigröße)
- Aufteilen: in eine Datei, **nach Kapiteln** (aus Inhaltsverzeichnis/Überschriften erkannt) oder alle 15/30/60/120 Minuten. **Bei Aufteilung ist jeder Teil sofort abrufbar**, sobald er fertig gesprochen ist; man muss nicht auf das ganze Buch warten (wichtig auf dem Pi, wo große Bücher Tage brauchen können)
- **Nichts geht verloren:** Bei Abbruch, Fehler, defekter Datei, Stromausfall oder Neustart bleiben alle bis dahin fertigen Teile erhalten und lassen sich anhören und herunterladen
- **Fortsetzen:** Ein abgebrochener oder unterbrochener Auftrag hat einen Knopf **Fortsetzen** und macht dort weiter, wo er stehen geblieben ist. Bereits gesprochene Abschnitte werden nicht noch einmal berechnet, auch wenn ihr Teil noch nicht fertig codiert war
- Dateinamen und ID-Tags enthalten **Buchtitel, Kapitel, laufende Nummer und Stimme**; bei mehreren Teilen wird eine **.m3u-Playlist** für ältere Player angelegt
- **Hintergrundton** leise unterlegt: einzelne Datei als Endlosschleife oder mehrere Stücke nacheinander (auch als gespeicherte, sortierbare **Playlists**), Lautstärke einstellbar (mp3, wav, mp4 …)

**Weboberfläche**
- Warteschlange mit Fortschritt (Abschnitt x von y) und **Laufzeitanzeige**
- Abspielen direkt im Browser, Download einzeln oder als **ZIP** (mit Original, texterkanntem PDF und `Einstellungen.txt`)
- Jeder Auftrag zeigt die **gewählten Einstellungen** an
- **Erneut vorlesen ohne neuen Upload:** Bei jedem fertigen Hörbuch gibt es den Knopf „Erneut vorlesen …“. Der gespeicherte Text wird mit anderer Stimme, anderem Tempo, Format, Aufteilung oder Hintergrund noch einmal vorgelesen; das Hochladen und die langsame Texterkennung entfallen (Abschnitt 4)
- **Verschlüsseltes Archiv (7-Zip):** fertige Hörbücher per Mausklick auswählen, Passwort vergeben, und das Programm erstellt daraus ein **.7z-Archiv mit AES-256 und verschlüsselten Dateinamen** zum Herunterladen (Abschnitt 4a)
- Löschen und Abbrechen (fertige Teile bleiben beim Abbrechen erhalten), Anzeige des freien Speichers, Passwortschutz, Rechnername im Seitentitel (praktisch bei mehreren Geräten)
- **Klassische Ansicht für alte Geräte** unter `/alt` (z. B. iPod touch 2. Generation, iPad 1, alte Android-Geräte, Internet Explorer): ohne JavaScript, mit Liste, Status, Anhören, Herunterladen, Fortsetzen (auch mit geänderten Einstellungen), „Erneut vorlesen“, Löschen und Archiv; alte Geräte werden automatisch dorthin geleitet (siehe Abschnitt 4c)
- **Fortsetzen mit geänderten Einstellungen:** Ein abgebrochener Auftrag lässt sich mit anderer Stimme, anderem Tempo, Format, Qualität, Aufteilung oder Hintergrund fortsetzen; fertige Teile bleiben unverändert (Abschnitt 4)
- Läuft als Systemdienst und startet nach einem Neustart von selbst

**Kommandozeile** (ohne Weboberfläche): `~/piper-env/bin/python doc2audio.py buch.epub --voice de_DE-thorsten-medium --speed 1.1 --format m4a --split chapters` (alle Optionen: `--help`).

**Hinweis zu Sprachen:** Eine Stimme liest in ihrer eigenen Sprache. Ein deutsches Buch braucht also eine deutsche Stimme, ein englisches eine englische. Die Sprache wird nicht automatisch erkannt.

---

## 2. Voraussetzungen

| | |
|---|---|
| Gerät | Raspberry Pi 3 oder neuer (**64-Bit** Raspberry Pi OS) oder ein Linux-PC (getestet für Debian-Familie, z. B. Linux Mint) |
| Speicher | mindestens 2 GB freier Platz plus Stimmen (die deutschen: grob 0,5 bis 1 GB); für große Scans deutlich mehr |
| Netz | Der Browser-Rechner und das Gerät im gleichen Heimnetz |
| Rechte | Normaler Benutzer mit `sudo` (nicht als root starten) |

Die Verarbeitung ist auf dem Pi 3 deutlich langsamer als die Abspieldauer (große Bücher laufen am besten über Nacht), auf einem PC wesentlich schneller. OCR ist der langsamste Schritt.

---

## 3. Installation (ca. 15–30 Minuten, einmalig)

1. Die Dateien `doc2audio.py`, `webui.py` und `install-doc2audio.sh` (alle aus **demselben** ZIP) in **einen** Ordner legen (z. B. per `scp` auf den Pi kopieren).
2. Im Terminal in diesen Ordner wechseln und ausführen:

   ```bash
   bash install-doc2audio.sh
   ```

   Das Skript fragt ein **Passwort für die Weboberfläche** ab und richtet dann alles ein: Systempakete (ffmpeg, poppler, qpdf, OCR mit deutschem und Fraktur-Modell), Python-Umgebung mit Piper und Flask, die **systemweite Sprachausgabe-Umgebung unter `/opt/tts`** (Piper-Programm, Microsoft Edge, Google, Azure-Client, Befehl `tts`), **die Stimmen**, Swap bei wenig Arbeitsspeicher (nur Raspberry Pi OS mit weniger als 3 GB RAM, siehe Abschnitt „Swap“), die Firewall-Freigabe (nur für das Heimnetz, falls `ufw` aktiv ist) und den Dienst.

3. Am Ende zeigt es die Adresse an, z. B. `http://192.168.178.123:8080`. Im Browser öffnen, Benutzername beliebig, Passwort wie gewählt. **Nur `http://`, nicht `https://`.**

Optionen (vor dem Befehl setzen):

```bash
WEB_PASSWORD=geheim bash install-doc2audio.sh              # ohne Passwortabfrage
PORT=8090 bash install-doc2audio.sh                        # anderer Port
LANGS="de en fr" bash install-doc2audio.sh                 # Sprachen der Stimmen (Standard: de; "all" = alle, sehr groß)
QUALITY="medium high" bash install-doc2audio.sh            # Qualitätsstufen (Standard: low medium high)
VOICES="de_DE-thorsten-medium" bash install-doc2audio.sh   # genau diese Stimme(n) statt der Auswahl
YES=1 bash install-doc2audio.sh                            # Rückfragen automatisch bejahen
SWAP_MB=4096 bash install-doc2audio.sh                     # gewünschte Swap-Größe (Standard 2048); SWAP_MB=0 oder --no-swap: Swap gar nicht anfassen
EXTRA_FORMATS=1 bash install-doc2audio.sh                  # zusätzlich Calibre + Pandoc (MOBI, AZW3, RTF; ca. 500 MB)
bash install-doc2audio.sh --with-coqui                     # zusätzlich Coqui-Stimmen (offline, PyTorch, mehrere GB)
bash install-doc2audio.sh --with-hf                        # zusätzlich Hugging-Face-Modelle (offline, mehrere GB)
bash install-doc2audio.sh --ohne-pocket                    # ohne Kyutai Pocket TTS (spart mehrere GB; Standard ist: Pocket TTS wird mitinstalliert)
bash install-doc2audio.sh --all                            # beides
bash install-doc2audio.sh --no-tts                         # schlank: nur Piper, ohne /opt/tts
OCR_JOBS=2 bash install-doc2audio.sh                       # parallele OCR-Prozesse
```

**Installieren (einfach):** `bash install-doc2audio.sh`. Pocket TTS ist dabei und braucht beim ersten Einrichten mehrere GB Download (PyTorch, Modell, Stimmen); danach läuft es offline. Wer es nicht möchte, hängt `--ohne-pocket` an. Auf 32-Bit-Systemen und bei Python unter 3.10 überspringt der Installer Pocket TTS von selbst und sagt es. Getestete Paketversionen stehen in `constraints-pocket.txt`.

**Hast du schon pdf2mp3 oder „PDF2MP3 Pocket“ (bis Version 0.0.16) installiert?** Der Installer erkennt die alte Installation und fragt, ob er sie übernehmen soll (Vorschlag: ja). Übernommen werden Daten (Aufträge, Listen), Passwort und Einstellungen; der alte Dienst `pdf2mp3` wird beendet und entfernt, der alte Programmordner wird zur Sicherheit in `~/pdf2mp3.alt` umbenannt und nicht gelöscht. Die alten Variablennamen `PDF2MP3_*` heißen jetzt `DOC2AUDIO_*` (die alten gelten noch eine Version lang weiter). Ohne Rückfrage: `--uebernehmen`; die alte Installation unberührt lassen: `--keine-uebernahme`. Eine ältere Doc2AudIO-Version ersetzt der Installer wie bisher (`--update`); sauberer ist es, sie vorher mit `bash install-doc2audio.sh --uninstall` zu entfernen. Alte und neue Umgebungen vermischen sich sonst leicht und verursachen schwer zu findende Fehler.

**Geschwindigkeit, Rechenkerne, Messen (besonders Raspberry Pi 4)?** `docs/PERFORMANCE.md` erklärt, wie Pocket TTS die CPU nutzt (mit Kennzeichnung, was gelesen, vermutet oder unbekannt ist), wie man mit `DOC2AUDIO_POCKET_THREADS` die Rechen-Threads begrenzt und mit `tools/pocket-benchmark.py` Echtzeitfaktor, Zeit je 1000 Wörter, Kernauslastung, Speicher, Swap und Temperatur misst. Nach jedem Pocket-Auftrag zeigt das Programm außerdem Messwerte an.

**macOS, BSD, Linux ohne apt?** Das Installationsskript läuft nur auf Debian-artigen Systemen. Ohne es startet `bash start-portable.sh` das Programm aus dem Home-Ordner (ohne Administratorrechte). Anleitung und Grenzen: `docs/MACOS-BSD.md` (auf macOS und BSD nicht geprüft).

**Nicht vorlesen:** Am Ende der Startseite führt „Nicht vorlesen“ zu einer Liste mit Texten, die nie mit vorgelesen werden sollen (Stempel, Kopfzeilen, „Seite # von #“). Zusätzlich gibt es beim Hochladen ein Feld nur für das jeweilige Buch. Auf der Kommandozeile: `--skip datei.txt`.

**Eigener Fork von pdf2mp3?** Eine Anleitung mit Patch und Hilfsskript, um die Neuerungen aus dem Stand 0.0.16 (vor der Umbenennung in Doc2AudIO) in einen Fork von pdf2mp3 zu übernehmen, steht in `docs/UEBERNAHME.md`. Dieser Stand wird nicht weitergeführt.

**Stimmenstudio:** Am Ende der Startseite führt der Link „Stimmenstudio“ zu einer Liste aller installierten Stimmen. ▶ spielt eine kurze Hörprobe (mit eigenem Probetext möglich) und färbt sich grün, sobald die Probe erzeugt ist. Mit den **fünf Herzen** bewertest du jede Stimme von 1 bis 5 (erneut auf dasselbe Herz klicken nimmt die Bewertung zurück); „Nach Bewertung sortieren“ ordnet die Listen, und bewertete Stimmen stehen in der Stimmenauswahl ganz oben. ⬇ lädt die Probe als MP3 (64 kbit/s), unten lassen sich alle erzeugten Proben als ZIP laden. Die erste Probe einer Stimme kann dauern, weil das Modell geladen werden muss; fertige Proben werden gespeichert. Während ein Auftrag läuft, sind Hörproben gesperrt, damit dem Rechner nicht der Arbeitsspeicher ausgeht. Bei Online-Stimmen (Edge, Google, Azure) geht der Probetext ins Internet.

**Aussprache-Wörterbuch:** Am Ende der Startseite führt der Link „Aussprache-Wörterbuch“ zu einer Seite, auf der man pro Zeile „Schreibweise = so sprechen“ einträgt (z. B. `Goethe = Gö-te`). Jede Sprache hat eine eigene Liste (Auswahlfeld „Sprache“), dazu eine Liste „Alle Sprachen“; für Deutsch liefert das Programm eine Standardbibliothek mit (`lexika/de.txt`), die eigene Einträge nie überschreiben. Die Ersetzung geschieht erst beim Vorlesen; PDF und erkannter Text bleiben unverändert. Es zählen ganze Wörter, Groß-/Kleinschreibung wird beachtet. Für deutsche Stimmen sind Abkürzungen wie „z. B.“, „usw.“ oder „Dr.“ schon eingebaut. Änderungen gelten für neu gestartete oder fortgesetzte Aufträge. Auf der Kommandozeile: `--lexicon datei.txt`.

Das Skript kann gefahrlos erneut ausgeführt werden (z. B. für Updates).

**Pi 3:** Coqui und Hugging Face brauchen viel Arbeitsspeicher; auf Geräten mit weniger als 3 GB RAM überspringt das Skript sie. Dort sind Piper und Edge die bessere Wahl.

**Stimmen:** Das Skript lädt die offizielle Stimmenliste von Piper, wählt die passenden Stimmen aus, nennt die Größe des Downloads und fragt bei mehr als 1,5 GB nach. Fehlgeschlagene Einzeldownloads werden übersprungen. Ist die Liste nicht abrufbar, wird eine kleine Notfall-Auswahl deutscher Stimmen installiert.

**Update:** das neue Paket (ZIP von der Seite „Releases“ oder `git pull`) entpacken und im Ordner `bash install-doc2audio.sh --update` ausführen. Das Skript kopiert **alle** Programmdateien gemeinsam, richtet Neues ein und startet den Dienst neu; Passwort, Aufträge und Hörbücher bleiben. Einzelne Dateien von Hand zu kopieren ist nicht empfohlen: Versionen, die nicht zusammenpassen, meldet das Programm als Fehler (siehe „Aktualisieren auf eine neue Version“).

---

### Aktualisieren auf eine neue Version

Die Dateien `doc2audio.py`, `webui.py`, `install-doc2audio.sh`, `uninstall-doc2audio.sh` und `README.md` gehören immer **zusammen** zu einer Version. Der sicherste Weg:

1. Das ZIP entpacken. Der Ordner heißt immer `doc2audio/` (ohne Versionsnummer), sodass beim Entpacken in denselben Ort **alle** Dateien der alten Version überschrieben werden, auch das Installationsskript.
2. In diesem Ordner das Installationsskript mit `--update` starten: `bash install-doc2audio.sh --update`. Es kopiert die Programmdateien, richtet neu Nötiges ein (z. B. 7-Zip, OCR-Sprachpakete) und startet den Dienst neu. Passwort, Aufträge und Hörbücher bleiben (beim Passwort einfach Enter drücken).

Passen die Dateien nicht zusammen (z. B. nur `webui.py` ersetzt), **bricht das Skript mit einer klaren Meldung ab**, und die Weboberfläche zeigt statt eines „Internal Server Error“ den Hinweis, welche Versionen sich nicht vertragen.

## 4. Bedienung

1. Seite im Browser öffnen.
2. **Buch-Datei** wählen. Nur bei Bedarf: Passwort des PDFs, Seitenbereich.
3. **Stimme**, **Geschwindigkeit**, **Format**, **Qualität** und **Aufteilung** einstellen.
4. Bei eingescannten PDFs: **OCR** auf „Automatisch“ lassen und die passende Schrift wählen.
5. Optional: **Hintergrundton** (Playlist oder einzelne Stücke) und Lautstärke.
6. **Umwandeln** drücken. Der Auftrag erscheint unten in der Liste, die Seite darf dabei geschlossen werden.
7. Wenn „fertig“ dasteht: im Browser anhören oder herunterladen.

**Playlists für den Hintergrund:** Hintergrund-Dateien lassen sich beim Auftrag hochladen und bleiben gespeichert. Unter „Playlists anlegen und bearbeiten“ legst du eine Reihenfolge fest (↑ ↓ ✕), die du bei späteren Aufträgen mit einem Klick wählst. Ein einzelnes Stück läuft als Endlosschleife durch das ganze Hörbuch. **Der Hintergrundton läuft auch über die Teile hinweg lückenlos weiter:** Wird das Hörbuch z. B. alle 60 Minuten geteilt, beginnt Teil 2 mit der Musik genau dort, wo sie in Teil 1 geendet hat, nicht wieder von vorn (auch nach „Fortsetzen“). Für Musik oder Geräusche sind 15–30 % Lautstärke meist angenehm.

**Tipps**
- Probiere neue Einstellungen zuerst mit einem **kleinen Seitenbereich** (z. B. 1–5). Die Stufe „high“ klingt meist besser, braucht aber länger, besonders auf dem Pi.
- **Erneut vorlesen:** Beim fertigen Hörbuch „Erneut vorlesen …“ drücken. Das Formular springt nach oben und übernimmt die bisherigen Einstellungen; Stimme, Tempo, Format, Qualität, Aufteilung und Hintergrund lassen sich frei ändern („Umwandeln“ drücken, eine Datei wird nicht gebraucht). Auch die Aufteilung „nach Kapiteln“ ist möglich, wenn die erste Fassung ungeteilt war. Das Original-Hörbuch bleibt unverändert, es entsteht ein neuer Eintrag. Der Text wird ab Version 1.7.0 bei jedem Auftrag mitgespeichert (er liegt wie die Hörbücher nur auf dem Gerät und verschwindet mit dem Löschen des Auftrags). Bei älteren Hörbüchern geht es, wenn Original oder texterkanntes PDF aufbewahrt wurden.
- **Fraktur-Bücher:** OCR auf „Immer“, Schrift „Fraktur“ wählen. Bei sehr schlechten Scans bleiben einzelne seltsame Wörter, das ist normal. Ein besseres Modell (`frak2021`) kann von Hand nachinstalliert werden (Quelle: https://ub-backup.bib.uni-mannheim.de/~stweil/tesstrain/), `tesseract --list-langs` zeigt, was installiert ist.
- Opus lässt sich in Safari/älteren Playern nicht abspielen, nimm dann MP3 oder M4A.
- Die Browser-Wiedergabe ist für große Dateien gedacht, nicht zum Durchspulen vieler Stunden. Fürs Hören unterwegs herunterladen.

---

### 4a. Verschlüsseltes Archiv (7-Zip)

Zum Weitergeben oder Ablegen vertraulicher Hörbücher: Unter „Verschlüsseltes Archiv (7-Zip)“ aufklappen, bei den fertigen Hörbüchern in der Liste **„Für Archiv auswählen“** ankreuzen (oder „Alle fertigen auswählen“), ein Passwort (mindestens 8 Zeichen, zweimal) und optional einen Namen eingeben und **Archiv erstellen** drücken. Das Archiv erscheint danach als eigener Eintrag in der Liste und lässt sich herunterladen.

- Format **.7z mit AES-256 und verschlüsselten Dateinamen** (Option `-mhe=on`). Ohne Passwort lässt sich nicht einmal sehen, welche Dateien enthalten sind. Jedes Hörbuch wird ein Ordner im Archiv.
- Geöffnet wird es mit 7-Zip (Windows, Linux, macOS), z. B. `7z x archiv.7z` oder per Rechtsklick im Dateimanager. Die Hörbücher werden nicht weiter komprimiert (MP3/M4A lassen sich kaum verkleinern), das Packen geht dadurch schnell.
- Nach dem Packen prüft das Programm, dass sich das Archiv mit dem Passwort öffnen lässt und ohne Passwort nicht lesbar ist. Andernfalls wird es nicht ausgeliefert.
- **Das Passwort wird nirgends gespeichert.** Es gibt keine Wiederherstellung: Passwort vergessen heißt Daten weg. Für andere Programme sind Passwörter nur mit normalen Zeichen (ohne Umlaute) am sichersten.
- Das Archiv ist so groß wie die ausgewählten Hörbücher; es muss genug freier Speicher da sein (die Oberfläche meldet es sonst).
- 7-Zip wird vom Installationsskript mitinstalliert, sonst nachholen: `sudo apt install 7zip` (oder `p7zip-full`), danach `sudo systemctl restart doc2audio`. Ohne 7-Zip bleibt nur dieser Bereich ausgeschaltet.
- Sicherheitshinweis: Die Weboberfläche nutzt `http` ohne Verschlüsselung (siehe Abschnitt 7). Das Passwort geht deshalb **unverschlüsselt durchs Heimnetz**, und es ist während des Packens auf dem Gerät kurz in der Prozessliste (`ps`) für andere Benutzer dieses Geräts sichtbar. Nur in einem vertrauenswürdigen Netz benutzen oder per VPN (z. B. WireGuard) zugreifen.

### Fortsetzen mit geänderten Einstellungen

Bei einem abgebrochenen, fehlgeschlagenen oder unterbrochenen Auftrag gibt es neben **Fortsetzen** den Knopf **„Einstellungen ändern …“**. Das Formular springt nach oben, übernimmt die bisherigen Einstellungen, und alles, was **noch fehlt**, wird mit den neuen Werten erstellt:
- **Fertige Teile bleiben unverändert** und werden nicht neu berechnet. Am Auftrag steht der Hinweis, ab welchem Teil welche Einstellungen gelten (z. B. „Ab Teil 3 gelten geänderte Einstellungen (Stimme: A → B; Tempo …)“).
- Änderbar sind **Stimme, Tempo, Format, Qualität, Aufteilung und Hintergrund**. Nicht änderbar sind Text, Seitenbereich und OCR.
- **Stimme oder Tempo geändert:** Abschnitte, die schon gesprochen, aber noch nicht zu einem Teil verarbeitet waren, stammen von der alten Einstellung und werden neu gesprochen (höchstens der Rest eines Teils). Bei einer reinen Änderung von Format, Qualität oder Hintergrund bleiben sie gültig.
- Die Wiedergabeliste (m3u) wird neu geschrieben und führt alle Teile, alte wie neue. Bei einem Wechsel des **Hintergrundtons** beginnt die neue Musik beim Fortsetzen von vorn und läuft ab da über die Teile durch.
- Die Teile eines Hörbuchs können dadurch **unterschiedliche Stimmen und Formate** haben (der Dateiname nennt die Stimme).

## 4c. Klassische Ansicht für alte Geräte (z. B. iPod touch 2. Generation)

Unter `/alt` gibt es eine **klassische Ansicht ohne JavaScript**, nur mit HTML-Formularen. Alte Geräte werden automatisch dorthin geleitet (iOS bis 10, Android bis 4, Internet Explorer); mit „Vollständige Ansicht“ (`/?full=1`) kommt man auf die moderne Seite. Sie bietet:
- die **Liste aller Aufträge** mit Status, Fortschrittsbalken und Fehlermeldungen; zum Aktualisieren „jetzt aktualisieren“ antippen (oder „automatisch aktualisieren“, das jedoch eine laufende Wiedergabe stoppt),
- **Anhören** (Player) und **Herunterladen** jedes Teils,
- **Fortsetzen**, **Einstellungen ändern und fortsetzen**, **Erneut vorlesen** (mit anderer Stimme, Tempo, Format, Qualität, Aufteilung), **Löschen/Abbrechen** (mit Rückfrage) und **Alle fertigen löschen**,
- **verschlüsseltes Archiv (7z)** und **Neues Buch** hochladen (nur dort, wo der Browser eine Dateiauswahl hat).

Grenzen: Der iPod touch 2. Generation (iOS 4.2.1) kann **keine Dateien auswählen**; Bücher müssen von einem anderen Gerät hochgeladen werden, alles andere geht aber auch dort. Er spielt MP3, M4A (AAC) und WAV, **kein Opus**. Hintergrundtöne und Stimmenverwaltung gibt es in der klassischen Ansicht nicht (der Hintergrund eines Auftrags bleibt beim Ändern der Einstellungen erhalten). Auch HTTPS-Seiten moderner Server erreichen so alte Geräte oft nicht; im Heimnetz mit `http://` geht es.

### Mehrere Bücher auf einmal hochladen

Im Feld „Buch-Datei(en)“ lassen sich **mehrere Dateien gleichzeitig** auswählen (bis zu 100). Jede Datei wird ein **eigener Auftrag**, alle bekommen **dieselben Einstellungen** (Stimme, Tempo, Format, Qualität, Aufteilung, Hintergrund, OCR, Seitenbereich und PDF-Passwort). Die Aufträge laufen wie gewohnt nacheinander oder, bei Online-Stimmen, auch gleichzeitig. Klappt bei einer Datei etwas nicht (nicht unterstütztes Format, beschädigte oder passwortgeschützte PDF, zu wenig Speicher), erscheint sie als **Fehler-Auftrag** mit Erklärung; die übrigen Bücher werden trotzdem verarbeitet. Ein Seitenbereich gilt für alle PDFs gleich; für verschiedene Bereiche die Bücher einzeln hochladen.

## 4a2. Parallel zu einer bestehenden Installation installieren

Wer schon eine ältere Version nutzt und eine neue **grundlegend andere** (z. B. die internationale) ausprobieren will, kann sie **daneben** installieren, ohne die bisherige anzufassen:

```bash
bash install-doc2audio.sh --instance international
```

- Die neue Installation bekommt einen **eigenen Ordner** (`~/doc2audio-international`), einen **eigenen Dienst** (`doc2audio-international`), **eigene Daten** (`~/doc2audio-data-international`), ein **eigenes Passwort** und einen **anderen Port**: der nächste freie ab 8081 (mit `PORT=8090` lässt er sich festlegen; ist er belegt, bricht das Skript ab).
- Die bisherige Installation läuft unverändert weiter, mit ihrem Port, ihren Aufträgen und Hörbüchern.
- Die Stimmen unter `/opt/tts` werden **gemeinsam** benutzt, das spart Platz (die neue Version sieht auch die dort schon vorhandenen Stimmen).
- Damit man die beiden Seiten nicht verwechselt, zeigt die neue oben einen **gelben Hinweis** mit Instanzname, Version, Port und Datenordner, und der Browser-Tab trägt den Namen.
- Am Ende des Skripts steht die Adresse mit dem neuen Port und der Befehl zum späteren **Entfernen** der Instanz.
- Startet man das Skript ohne `--instance`, obwohl schon eine **andere Version** installiert ist, fragt es nach: parallel daneben (empfohlen), aktualisieren (ersetzt die alte Version, Aufträge bleiben) oder abbrechen. Mit `--update` entfällt die Frage.

## 4b. Weitere Sprachen (internationale Nutzung)

Doc2AudIO liest Bücher in **vielen Sprachen** vor, nicht nur auf Deutsch. Als Quelle dient die **offizielle Piper-Sammlung** (`rhasspy/piper-voices`, Stimmen in rund 35 Sprachen, mehrere Qualitätsstufen). Der Katalog [PiperHub](https://piperhub.org) listet darüber hinaus Hunderte weitere Community-Modelle; die werden **nicht automatisch** installiert, weil ihre Lizenzen und ihre Qualität sehr unterschiedlich sind (darunter auch Spiel- und Fan-Stimmen). Eigene Stimmen lassen sich trotzdem benutzen: `.onnx` und `.onnx.json` in den Stimmenordner legen, sie erscheinen sofort in der Auswahl.

**Drei Wege zu weiteren Stimmen:**
1. **In der Weboberfläche** unter „Stimmen und Sprachen (weitere laden)“: Sprache wählen, bei einer Stimme **Laden** drücken. Das geht nach Bedarf und ohne Terminal; jede Stimme wird mit der Prüfsumme der Sammlung kontrolliert, nichts Halbfertiges bleibt liegen. Mit **Entfernen** schafft man wieder Platz. Danach die Seite neu laden, damit die Auswahl oben die neue Stimme kennt.
2. **Bei der Installation:** `LANGS="de en fr" bash install-doc2audio.sh` (nur diese Sprachen) oder `bash install-doc2audio.sh --international` (alle Sprachen, Qualität „medium“). Vorher wird die Download-Größe angezeigt, und bei zu wenig Speicher bricht das Skript ab. Nachholen später: `LANGS="es it" bash install-doc2audio.sh --voices-only`.
3. **Von Hand:** Dateien von [huggingface.co/rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) in den Stimmenordner kopieren.

**Wichtig zu wissen:**
- **Speicher:** Eine Stimme braucht etwa 20 bis 120 MB. „Alle Sprachen“ ist deshalb **sehr groß** (viele GB) und für eine kleine SD-Karte nicht gedacht. Besser nur die gebrauchten Sprachen laden.
- **Lizenzen:** Jede Stimme hat ihre eigene Lizenz (CC0, CC BY, CC BY-SA, teils auch nur nicht kommerziell, siehe das `MODEL_CARD` der Stimme). Das Programm liefert keine Stimmen mit, sie werden von der Quelle geladen. Wer Hörbücher weitergibt oder kommerziell nutzt, muss die Lizenz der benutzten Stimme einhalten.
- **Scans (OCR):** Für Scans in anderen Sprachen braucht Tesseract das passende Sprachpaket (z. B. `sudo apt install tesseract-ocr-eng`). Das Installationsskript richtet sie passend zu `LANGS` mit ein. Bereits installierte Sprachen erscheinen im Feld „Schrift für die Texterkennung“, und beim Wählen einer Stimme springt die OCR-Sprache automatisch auf die passende.
- **Kapitelerkennung:** Überschriften wie „Chapter 3“, „Chapitre 4“, „Capítulo 2“, „Глава 5“, „Prologue“ oder „Table of contents“ werden in den gängigen Sprachen erkannt.
- **Aussprache** von Zahlen, Abkürzungen und Eigennamen übernimmt Piper (eSpeak NG) und ist je nach Sprache unterschiedlich gut.
- Die **Oberfläche und die Meldungen sind deutsch.** Eine Übersetzung der Oberfläche ist bisher nicht enthalten.

## 5. Wartung

### Deinstallieren (restlos entfernen)

```bash
bash uninstall-doc2audio.sh --dry-run      # erst ansehen, was entfernt würde (ändert nichts)
bash uninstall-doc2audio.sh                # dann entfernen, mit Rückfragen
```
(oder `bash install-doc2audio.sh --uninstall …`, die Optionen werden weitergereicht). Das Skript findet die Installationen selbst (Dienste in `/etc/systemd/system`, Ordner `~/doc2audio*`) und entfernt je Installation den **Dienst**, den **Programmordner** mit der Einstellungsdatei, die **Firewall-Regel** für den Port und, nach ausdrücklicher Rückfrage, den **Datenordner** mit allen Aufträgen und Hörbüchern. Bleibt keine Installation mehr übrig, kommen die **gemeinsamen Teile** dazu: Piper-Umgebung (`~/piper-env`), Stimmen und Programme (`/opt/tts`, `~/piper-voices`), `~/.config/tts` (enthält ggf. den Azure-Schlüssel) und die Sperrdatei.

| Wunsch | Befehl |
|---|---|
| nur eine parallele Instanz entfernen | `bash uninstall-doc2audio.sh --instance international` |
| alles entfernen | `bash uninstall-doc2audio.sh --all` |
| Hörbücher und Aufträge **behalten** | `… --keep-data` |
| fertige Hörbücher vorher in einen Ordner **kopieren** | `… --export ~/Hörbücher` (kopiert Audiodateien und Wiedergabelisten, überschreibt nichts) |
| ohne Rückfragen | `… --all --yes` (löscht dann auch den Datenordner, außer mit `--keep-data`) |
| mitinstallierte Systempakete anbieten | `… --purge-packages` (Texterkennung, 7-Zip, Calibre/Pandoc, qpdf; **immer mit ausdrücklicher Rückfrage**, auch bei `--yes`, weil andere Programme sie brauchen können) |

**Sicherheit:** Gelöscht wird nur, was eindeutig zu Doc2AudIO gehört: Programm- und Datenordner werden an ihrem **Inhalt** erkannt (ein Ordner namens `~/doc2audio-notizen` bleibt unberührt), nie das Home-Verzeichnis oder ein Systemordner; ein fremder Dienst mit ähnlichem Namen wird ignoriert. Mit mehreren Instanzen bleiben die gemeinsamen Teile, solange noch eine übrig ist. **Nicht angefasst** werden Systempakete (ohne `--purge-packages`), die Swap-Einstellung (`dphys-swapfile`, vom Installationsskript angepasst) und Einträge im Systemprotokoll (`sudo journalctl --vacuum-time=1d`). Das Löschen der Hörbücher lässt sich nicht rückgängig machen: vorher `--export` oder `--keep-data`.

### Überlastung vermeiden (schwache Geräte, z. B. Raspberry Pi 3, ältere Laptops)

Die Sprachausgabe (Piper), die Texterkennung und die Umwandlung brauchen viel Rechenleistung und Arbeitsspeicher. Auf einem schwachen Gerät kann das den Rechner sehr zäh machen (Maus kaum bedienbar), vor allem, wenn er in den **Swap** ausweichen muss. Seit Version 1.13.0 ist das Programm deshalb **standardmäßig zurückhaltend** (Laufzeitverhalten wie bis Version 1.9.4, dazu ein vorsichtiger Speicherwächter):

- **Aufträge laufen nacheinander.** Der Schalter „Parallel arbeiten“ (siehe „Mehrere Aufträge parallel“) ist aus.
- **Der Speicherwächter** (Standard: an) startet bei **starkem Auslagern** (mehr als etwa 1500 Seiten pro Sekunde, das ist der Zustand „Rechner rammelt“) oder **sehr wenig freiem RAM** (unter 64 MB) keine neuen Arbeitsschritte (nächster Abschnitt, Umwandlung, Texterkennung), bis sich die Lage beruhigt hat. Am Auftrag steht „wartet auf freien Arbeitsspeicher“, die Infozeile zeigt den freien Speicher. Ein einzelner Schritt wartet **höchstens 60 Sekunden**, danach folgt eine **Schonfrist von 45 Sekunden**, in der es auf jeden Fall weitergeht: so bleibt nichts dauerhaft stehen. Einstellbar mit `DOC2AUDIO_SWAP_BUSY`, `DOC2AUDIO_MEM_LOW_MB`, `DOC2AUDIO_MEM_MAX_WAIT`, `DOC2AUDIO_MEM_GRACE`; abschaltbar mit `DOC2AUDIO_MEM_GUARD=0`. Laufende Schritte werden nicht unterbrochen.
- **Texterkennung sparsam:** Die Texterkennung (ocrmypdf) ist der größte Speicherfresser, jeder Prozess braucht bei großen Scans oft 0,5 bis 1 GB. Das Installationsskript startet deshalb nur **1 Prozess bei unter 6 GB RAM, 2 bei 6 bis 12 GB, erst darüber bis zu 4** (mit `OCR_JOBS=n` änderbar).
- **Automatisch fortsetzen:** Wird ein Auftrag **vom System beendet** (zu wenig Speicher: „Killed“, `SIGKILL`, Code -9), bricht er wegen eines **Netzaussetzers** ab, oder startet der Dienst neu (Absturz, Stromausfall), setzt er sich nach einer Pause **selbst fort** (nach 60, dann 120, dann 240 Sekunden, **höchstens 3 Versuche**; bei einem Dauerfehler wie voller Platte oder falschem Schlüssel nicht). Fertige Teile und gesprochene Abschnitte bleiben erhalten. Am Auftrag steht „automatischer Neustart … in N s“, und Abbrechen geht jederzeit. Einstellbar mit `DOC2AUDIO_AUTO_RESUME=0` (aus) oder einer anderen Zahl, `DOC2AUDIO_AUTO_RESUME_DELAY=Sekunden`.
- **Pause und Notbremse:** Jeder laufende Auftrag hat einen Knopf **„Pause“** (und „Weiter“). **„Alle pausieren (Notbremse)“** hält alle Aufträge an; Texterkennung und Umwandlung werden dabei mit SIGSTOP angehalten, die Sprachausgabe bleibt nach dem laufenden Abschnitt stehen, die CPU wird frei. Auch die klassische Ansicht (`/alt`) hat beides. Die Infozeile zeigt die CPU-Last und den freien Arbeitsspeicher.

**Zusätzlicher Schutz, nur auf Wunsch** (`CPU_PROTECT=1 bash install-doc2audio.sh --update`, vor allem nützlich, wenn auf dem Gerät noch **andere Dienste** wie Home Assistant laufen): Die Arbeitsschritte laufen mit **niedriger Priorität** (`nice 10`) und lassen einen Kern frei (`RESERVED_CORES`); Texterkennung, lokale Sprachausgabe und Archiv laufen auch **zwischen mehreren doc2audio-Installationen** auf dem Gerät nur einzeln (Sperrdatei); der Dienst bekommt `CPUQuota` (alle Kerne außer einem), `CPUWeight=50`, `IOWeight=50` und `OOMScoreAdjust=300` (bei Speichermangel wird dann **zuerst dieser Dienst** beendet, nicht etwa Home Assistant). Die Einstellung bleibt bei späteren `--update` erhalten. Einzeln geht auch `CPU_LIMIT=200` (Prozent eines Kerns, `0` = keine Grenze) und `MEM_LIMIT=600M`. Wer merkt, dass die Aufträge dadurch zu langsam werden, lässt `CPU_PROTECT` weg.

**Notfall per SSH**, wenn die Seite einmal nicht erreichbar ist: `sudo systemctl stop doc2audio` (bei einer parallelen Instanz `doc2audio-NAME`). Die Aufträge bleiben als „unterbrochen“ erhalten und lassen sich mit **Fortsetzen** weiterführen. Zum Nachsehen, was die Last verursacht: `top` (Taste `1` zeigt jeden Kern) und `vmstat 5 3` (hohe Werte unter `si`/`so` bedeuten, dass das Gerät in den Swap schreibt, also zu wenig Arbeitsspeicher hat; `wa` ist das Warten auf die SD-Karte); oder das Überwachungsskript `tools/doc2audio-monitor.sh`.

### Swap (Auslagerungsspeicher)

Auf einem **Raspberry Pi mit wenig RAM** (unter 3 GB, Raspberry Pi OS mit `dphys-swapfile`) richtet das Skript einen Swap von **2 GB** ein, damit Spitzen bei der Texterkennung und bei der Installation großer Pakete den Dienst nicht abschießen (Fehler „Code -9/137“). Dabei gilt:

- **Ein schon vorhandener Swap wird nie verkleinert**, auch nicht, wenn er größer als 2 GB ist; das Skript vergrößert nur. Ist er (fast) schon so groß, bleibt alles unverändert.
- **Andere Systeme bleiben unangetastet:** PCs und Rechner mit genug RAM (ab 3 GB) sowie Systeme, die ihren Swap selbst verwalten (Ubuntu, Debian-Desktop, zram), werden nicht verändert.
- Vergrößert wird nur, wenn genug **freier Speicherplatz** da ist (Swap-Größe plus 1 GB Reserve).
- Wer das nicht möchte: `bash install-doc2audio.sh --no-swap` (oder `SWAP_MB=0`). Eine andere Größe: `SWAP_MB=4096`.
- Ein größerer Swap macht nichts schneller; er verhindert nur, dass bei Speicherspitzen Prozesse beendet werden. Auf einer **SD-Karte** verschleißt viel Auslagern die Karte und bremst stark, deshalb sind 2 GB dort ein Kompromiss. Bei Betrieb von einer SSD kann ein größerer Wert sinnvoll sein.

### Wiedergabe im Browser bricht ab

Seit Version 1.7.2 lässt die Seite einen laufenden Titel beim Aktualisieren unangetastet. Stoppt ein Titel trotzdem, zeigt die Seite jetzt **unter dem Player den Grund** an: Netzwerkfehler (Verbindung zum Gerät unterbrochen), Datei nicht lesbar, Format nicht unterstützt oder „wartet auf Daten vom Gerät“ (Netz langsam oder Gerät ausgelastet). Zuerst prüfen: Steht unten auf der Seite die **aktuelle Versionsnummer**, und wurde die Seite mit **Strg+F5** neu geladen? Läuft der Zugriff über einen **Reverse-Proxy** (nginx o. Ä.), muss der Proxy Teilabrufe (`Range`) durchreichen und darf Audiodateien nicht puffern (`proxy_buffering off`).

### Protokoll für die Fehlersuche (Rechner wird zäh)

Das Skript `tools/doc2audio-monitor.sh` schreibt während der ganzen Laufzeit alle paar Sekunden den Zustand des Rechners in eine Datei (CPU, Wartezeit auf die Platte, freier Speicher, Swap und wie stark ausgelagert wird, Druck-Werte des Kernels, Speicherverbrauch der Dienste, freier Plattenplatz) und bei Belastung zusätzlich die größten Programme. Es braucht keine Root-Rechte und läuft mit niedrigster Priorität. Starten (am besten in `tmux`): `bash tools/doc2audio-monitor.sh`, beenden mit `Strg+C`. Die Datei `~/doc2audio-monitor-DATUM.log` bei einer Fehlermeldung (Issue) mit angeben, dazu die Uhrzeit des Hängers. Auf dem Raspberry Pi sind Druck-Werte (PSI) und der Speicherverbrauch des Dienstes aus, solange die **cgroup-Speicherabrechnung** nicht eingeschaltet ist: dafür `cgroup_enable=memory cgroup_memory=1` an die Zeile in `/boot/firmware/cmdline.txt` anhängen und neu starten (nur nötig für `MEM_LIMIT` und die Dienst-Spalte).

### Hintergrundton und Arbeitsspeicher

Bis Version 1.13.0 brauchte der Hintergrundton (ab dem zweiten Teil eines geteilten Hörbuchs) **Arbeitsspeicher in der Länge des Hintergrundstücks**: etwa 700 MB je Stunde Hintergrund. Fehlermeldung bei zu wenig RAM: „Verschieben des Hintergrundtons fehlgeschlagen (Code -9)“. Mit 1.13.1 ist das behoben (etwa 55 MB, unabhängig von der Länge). Wer eine ältere Version nutzt, wählt bis zum Update **kurze Hintergrundstücke** (unter 10 Minuten) oder keine Aufteilung in Teile.

### Fehlersuche

Tritt ein unerwarteter Programmfehler auf, zeigt die Seite jetzt **Fehlerart, Meldung und die letzten Zeilen des Fehlerprotokolls** zum Kopieren (statt nur „Internal Server Error“); dasselbe steht im Protokoll des Dienstes (`sudo journalctl -u doc2audio -n 60 --no-pager`). Beides bitte bei einer Fehlermeldung (Issue) mitschicken, am besten mit der Angabe, was man gerade getan hat.

### Speicherplatz

Unter der Auftragsliste steht der freie und belegte Speicher (Hörbücher, Hintergrundtöne), und jeder fertige Auftrag zeigt, wie viel Platz er belegt. Was viel Platz braucht:
- **Jeder Auftrag** enthält die Hörbuch-Dateien, den gespeicherten Text und, wenn „Original und texterkanntes PDF aufbewahren“ angehakt ist, das Original und das OCR-PDF (bei Scans oft mehrere hundert MB). Wer nur das Hörbuch will, nimmt den Haken heraus.
- **„Erneut vorlesen“** legt einen **neuen** Eintrag mit eigenen Audiodateien an; die erste Fassung bleibt. Nicht mehr gebrauchte Fassungen deshalb löschen.
- **Abgebrochene oder fehlgeschlagene Aufträge** behalten ihren Zwischenstand, damit „Fortsetzen“ geht. Wird der Auftrag nicht mehr gebraucht, löschen.
- **Verwaiste Reste:** Daten, die zu keinem Auftrag in der Liste gehören (z. B. Überbleibsel älterer Versionen oder abgebrochener Läufe), sind in der Oberfläche unsichtbar, belegen aber Platz. Ab etwa 20 MB erscheint dafür der Knopf **„Verwaiste Reste löschen“**. Er entfernt nur Dinge ohne Auftrag; die Hörbücher in der Liste bleiben unberührt.
- Löschen meldet jetzt einen Fehler, statt den Eintrag stillschweigend aus der Liste zu nehmen, wenn sich Dateien nicht löschen lassen (meist falscher Eigentümer, z. B. root). Abhilfe: `sudo chown -R $USER ~/doc2audio-data`.

**Schutz vor vollem Speicher:** Läuft auf dem Gerät noch anderes (z. B. Home Assistant), legt eine volle Karte alles lahm. Deshalb nimmt Doc2AudIO einen neuen Auftrag nur an, wenn mindestens **1000 MB** frei sind, und hält einen laufenden Auftrag an, wenn weniger als **300 MB** frei sind. Die fertigen Teile bleiben erhalten, und nach dem Freimachen von Platz geht es mit **Fortsetzen** weiter. Die Grenzen lassen sich über die Umgebungsvariablen `DOC2AUDIO_MIN_FREE_MB` und `DOC2AUDIO_STOP_FREE_MB` ändern.

**Daten auf einen größeren Datenträger legen** (z. B. USB-Stick oder -Festplatte am Pi): Den Datenträger dauerhaft einhängen (z. B. unter `/mnt/hoerbuch`, über `/etc/fstab`), dem Benutzer des Dienstes gehören lassen (`sudo chown -R $USER /mnt/hoerbuch`) und dem Dienst den Ort mitteilen:
```bash
sudo systemctl edit doc2audio
# im Editor eintragen und speichern:
#   [Service]
#   Environment=DOC2AUDIO_DATA=/mnt/hoerbuch/doc2audio-data
sudo systemctl restart doc2audio
```
Bereits vorhandene Daten vorher von `~/doc2audio-data` dorthin kopieren. SD-Karten sind für viele große Dateien auf Dauer nicht ideal; eine USB-SSD ist schneller und haltbarer.

Wo der Platz sonst bleibt (außerhalb des Programms), zeigt im Terminal:
```bash
df -h /                                          # wie voll ist die Platte?
du -h --max-depth=1 ~ 2>/dev/null | sort -h      # welche Ordner im Home sind groß?
du -sh /opt/tts ~/doc2audio-data/*                 # Stimmen und Programmdaten
sudo journalctl --vacuum-size=200M               # Systemprotokolle begrenzen
sudo apt clean                                   # heruntergeladene Pakete entfernen
```

```bash
sudo systemctl status doc2audio           # läuft der Dienst?
sudo journalctl -u doc2audio -n 40        # Log (bei einer parallelen Instanz: -u doc2audio-NAME)
sudo systemctl restart doc2audio          # Neustart
```

Dateien und Daten:

| Pfad | Inhalt |
|---|---|
| `~/doc2audio/` | Programm und `webui.env` (Passwort, Port) |
| `~/piper-env/` | Python-Umgebung mit Piper |
| `/opt/tts/` | systemweite Sprachausgabe: Stimmen (`voices/piper`), Konfiguration (`config/voices.conf`), Log (`install.log`) |
| `~/piper-voices/` | ältere Stimmen-Ablage (wird weiter gefunden) |
| `~/doc2audio-data/` | fertige Hörbücher, Hintergründe, Playlists |

**Weitere Stimmen oder Sprachen nachinstallieren** (ohne die ganze Installation zu wiederholen; die Seite findet sie nach dem Neuladen, ein Neustart ist nicht nötig):

```bash
LANGS="en fr" bash install-doc2audio.sh --voices-only
VOICES="de_DE-kerstin-low" bash install-doc2audio.sh --voices-only
```

**Die Engines im Überblick**

| Engine | Art | Hinweis |
|---|---|---|
| Piper | offline | Standard, läuft auch auf dem Pi 3 |
| Microsoft Edge | **online** | kostenlos, kein Schlüssel; nutzt den Dienst, den auch der Edge-Browser zum Vorlesen verwendet (inoffizielle Schnittstelle, kann sich ändern oder wegfallen) |
| Microsoft Azure | **online** | offizielle Schnittstelle, Konto und Schlüssel nötig, nach dem Gratiskontingent kostenpflichtig |
| Google | **online** | Google-Translate-Stimme, nur eine Stimme je Sprache, inoffizielle Schnittstelle, bei langen Büchern kann Google bremsen |
| Coqui | offline | schwer (PyTorch), nur `--with-coqui` |
| Hugging Face | offline | schwer (PyTorch), nur `--with-hf`; die MMS-Modelle sind nur für nicht-kommerzielle Nutzung lizenziert |
| Pocket TTS (Kyutai) | offline | mittel (PyTorch, CPU), Standard, abwählbar mit `--ohne-pocket`; 24 Stimmen, Lizenz je Stimme siehe `THIRD_PARTY.md` (Jean: nur nicht-kommerziell) |

**Online-Engines senden den Buchtext ins Internet.** Das widerspricht dem Offline-Gedanken des Programms und ist in der Stimmenauswahl und in den Einstellungen am Auftrag vermerkt. Bei Büchern, die privat bleiben sollen, nur Piper, Coqui oder Hugging Face nehmen.

**Mehrere Aufträge parallel (Schalter, standardmäßig AUS):** Bei Online-Stimmen wartet das Gerät fast nur auf das Netz und hat Rechenleistung übrig; mit dem Schalter **„Parallel arbeiten (nur für schnelle Rechner)“** unter der Auftragsliste (oder in der klassischen Ansicht) dürfen deshalb mehrere Aufträge gleichzeitig laufen: ein lokaler und bis zu 2 mit Online-Stimme (`ONLINE_JOBS=3 bash install-doc2audio.sh --update` ändert die Zahl, 1 bis 8). **Auf schwachen Geräten (Raspberry Pi, ältere Laptops) lieber ausgeschaltet lassen:** mehrere Aufträge brauchen Arbeitsspeicher gleichzeitig, und der Rechner kann dadurch sehr zäh werden, weil er in den Swap ausweichen muss. Ist der Schalter **aus** (Standard), laufen **alle Aufträge nacheinander**, auch Online- neben lokalen. Die Einstellung bleibt über Neustarts erhalten; als Standard für die Installation geht `PARALLEL=1 bash install-doc2audio.sh --update`. Eine parallele Installation auf einem anderen Port ist dafür **nicht nötig**.
- Lokale Stimmen laufen weiter einzeln; ein lokaler und ein Online-Auftrag dürfen aber zusammen laufen.
- Die **Texterkennung (OCR)** belastet die CPU und läuft immer nur für einen Auftrag; andere Aufträge warten dafür (Status „wartet“) und sprechen schon, sobald sie dran sind.
- Mehr Aufträge gleichzeitig heißen **nicht mehr Kontingent**: Das Zeichenkontingent von Azure (500.000 pro Monat im Gratis-Tarif) bleibt gleich, und Edge/Google können bei zu vielen gleichzeitigen Anfragen drosseln (Fehler 429/403). Bei Drosselung lieber `ONLINE_JOBS` senken.

**Grenzen und Fehlermeldungen der Online-Stimmen** (Stand November 2026; maßgeblich sind die Angaben der Anbieter):

| Dienst | Was es zu beachten gibt |
|---|---|
| Microsoft Edge (edge-tts) | inoffizielle Schnittstelle, kein veröffentlichtes Kontingent. Bei zu vielen Anfragen, falscher Uhrzeit oder veralteter edge-tts-Version kommt Fehler **403**. Hilfe: Uhrzeit prüfen (`timedatectl`), aktualisieren mit `sudo /opt/tts/venv/bin/pip install -U edge-tts`, später fortsetzen |
| Microsoft Azure | Gratis-Tarif (F0): **500.000 Zeichen pro Monat** für Neural-Stimmen; danach Fehler **429**, bis der Monat wechselt oder ein bezahlter Tarif genutzt wird. Auch zu viele Anfragen auf einmal führen zu 429. Fehler **401/403**: Schlüssel oder Region falsch |
| Netzwerk (alle Online-Stimmen) | Meldung „Name or service not known“ / „Cannot connect to host …“: Das Gerät konnte den Dienst im Moment nicht erreichen (WLAN-Aussetzer, Router/DNS), das ist **kein** Kontingent. Das Programm wartet bis zu gut 7 Minuten und versucht es immer wieder. Prüfen: `ping -c3 1.1.1.1` (Internet) und `getent hosts speech.platform.bing.com` (Namensauflösung). Klappt `ping`, aber `getent` nicht, liegt es am DNS (Router/Pi-hole prüfen, weiteren DNS-Server eintragen). Bei WLAN am Pi hilft oft `sudo iw dev wlan0 set power_save off` (Energiesparen des WLAN-Chips aus) |
| Google (gTTS) | inoffizielle Schnittstelle über Google Translate; bei sehr vielen Anfragen drosselt Google (429), das hebt sich meist nach einiger Zeit wieder auf |

Als Faustregel hat eine Buchseite grob 1.500 bis 2.500 Zeichen; ein Buch mit 300 Seiten liegt damit leicht über dem Azure-Gratiskontingent. Das Programm zeigt beim Auftrag die Zeichenzahl an. Bei vorübergehenden Fehlern wiederholt es die Anfrage selbst mehrfach mit wachsenden Pausen (5, 15, 45, 90 Sekunden). Hilft das nicht, wird der Auftrag mit einer **verständlichen Erklärung** beendet; die fertigen Teile bleiben erhalten, und mit **Fortsetzen** geht es später genau dort weiter.

**Azure einrichten:** Schlüssel und Region in `~/.config/tts/azure.env` eintragen (`AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`); danach erscheinen die Azure-Stimmen in der Auswahl. Weitere Stimmen der Engines trägst du in `/opt/tts/config/voices.conf` ein (Listen `EDGE_VOICES`, `AZURE_VOICES`, `GTTS_LANGS`, `COQUI_MODELS`, `HF_MODELS`).

**Stimmen aus anderen Ordnern:** Die Weboberfläche zeigt zusätzlich Piper-Stimmen aus `/opt/tts/voices` (und `/opt/tts/piper`) an (jeweils samt Unterordnern). Eine Stimme zählt nur, wenn neben der `.onnx`-Datei die passende `.onnx.json` liegt. Andere Ordner legst du mit der Umgebungsvariable `DOC2AUDIO_VOICE_DIRS` fest (mehrere durch `:` getrennt), z. B. in `~/doc2audio/webui.env`:

```
DOC2AUDIO_VOICE_DIRS="/opt/tts/piper:/mnt/stimmen"
```

Danach `sudo systemctl restart doc2audio`. 
**Vollständig entfernen:**

```bash
sudo systemctl disable --now doc2audio
sudo rm /etc/systemd/system/doc2audio.service && sudo systemctl daemon-reload
rm -rf ~/doc2audio ~/piper-env ~/piper-voices ~/doc2audio-data
sudo rm -rf /opt/tts /usr/local/bin/tts       # systemweite Sprachausgabe samt Stimmen
sudo ufw status numbered     # falls vorhanden: Regel für den Port mit "sudo ufw delete <Nr>" entfernen
```

---

## 6. Fehlerbehebung

| Meldung / Problem | Ursache und Lösung |
|---|---|
| Seite nicht erreichbar | Richtige IP (`hostname -I`)? Mit `http://`? Firewall: `sudo ufw allow from 192.168.178.0/24 to any port 8080 proto tcp` (Netz anpassen) |
| `apt-get update` meldet 404 / „enthält keine Release-Datei“ bei der Installation (z. B. WineHQ) | Eine **Fremd-Quelle auf dem System** ist defekt, nicht dieses Programm. Ab 1.10.1 macht das Skript trotzdem weiter. Reparieren: Quelle suchen mit `grep -rl winehq /etc/apt/sources.list /etc/apt/sources.list.d/`; bei **Linux Mint** steht darin oft der Mint-Codename (z. B. `zena`) statt der Ubuntu-Basis (z. B. `noble`): in der Datei `Suites:` auf den Ubuntu-Namen ändern oder die Quelle in den Software-Quellen abschalten, danach `sudo apt update` |
| `no attribute …` beim Auftrag, „Internal Server Error“ | Alte und neue Programmdatei vermischt (nicht alle Dateien aus demselben ZIP): ZIP erneut entpacken und `bash install-doc2audio.sh --update` ausführen. Ab 1.9.3 meldet das Programm das selbst |
| Keine Stimme in der Auswahl | `bash install-doc2audio.sh --voices-only` ausführen; prüfen, ob neben jeder `.onnx` eine `.onnx.json` liegt |
| Stimmen-Download scheitert | Internetverbindung prüfen; einzelne Stimmen werden übersprungen, den Befehl einfach wiederholen |
| OCR fehlgeschlagen (Code 3) | Gewähltes OCR-Sprachpaket fehlt, `tesseract --list-langs` prüfen, ggf. `sudo apt install tesseract-ocr-deu tesseract-ocr-frk tesseract-ocr-script-frak` |
| „No space left on device“ | Speicher voll: fertige Aufträge löschen (Knopf in der Oberfläche), Seitenbereich wählen |
| Sprachausgabe bricht mit Code -9/137 ab | Arbeitsspeicher knapp (Pi 3): Swap vergrößern (macht das Skript), nichts anderes parallel starten; Stimmen der Stufe „high“ brauchen mehr Speicher, dann „medium“ wählen |
| „Text ergibt kaum zusammenhängende Wörter“ | Schlechte OCR (meist Fraktur): Schrift „Fraktur“, OCR „Immer“, besserer Scan; Textprüfung lässt sich abschalten |
| E-Book gesperrt (DRM) | Wird bewusst nicht unterstützt |

---

## 7. Sicherheit und Datenschutz

- Die Weboberfläche ist für das **Heimnetz** gedacht. Sie nutzt einfachen Passwortschutz **ohne Verschlüsselung (http)**. **Nicht ungeschützt ins Internet stellen** (keine Portweiterleitung am Router). Für Zugriff von außen ein VPN (z. B. WireGuard) verwenden.
- Mit den Offline-Stimmen (Piper, Coqui, Hugging Face) bleiben Texte, Hörbücher und Uploads auf dem Gerät; nur beim Installieren werden Pakete und Stimmen heruntergeladen. **Die Online-Stimmen (Edge, Azure, Google) senden den Buchtext ins Internet** (siehe Abschnitt 5); für private Bücher also eine Offline-Stimme wählen.
- Das Archiv-Passwort (Abschnitt 4a) wird ebenfalls ohne Verschlüsselung übertragen; nur im vertrauenswürdigen Heimnetz oder über VPN eingeben.
- Wer das Passwort kennt, kann Dateien hochladen und Rechenzeit verbrauchen. Daher ein eigenes, nicht anderweitig genutztes Passwort wählen.

## 8. Rechtliches

- Das Programm selbst steht unter der **MIT-Lizenz**, **ohne Gewährleistung und Haftung**.
- Es benutzt Fremdsoftware mit eigenen Lizenzen, u. a. **Piper** (GPL), **edge-tts**, **gTTS**, **Coqui TTS**, **Hugging Face Transformers**, **Flask**, **ffmpeg**, **poppler**, **qpdf**, **Tesseract/OCRmyPDF**. Diese werden installiert, nicht mitgeliefert. Die **Stimmen** haben jeweils eigene Lizenzen (siehe Modellbeschreibung beim Download); da das Skript alle Stimmen einer Sprache lädt, vor einer Weitergabe von Hörbüchern die Lizenz der benutzten Stimme prüfen.
- Hörbücher nur aus Büchern herstellen, an denen du die **Rechte** hast (eigene Werke, gemeinfreie oder frei lizenzierte Bücher, privater Gebrauch im gesetzlichen Rahmen). Die Weitergabe urheberrechtlich geschützter Hörbücher ist nicht erlaubt.

---

## 9. Bekannte Grenzen

- Die klassische Ansicht für alte Geräte (`/alt`) ist für iOS 3 bis 10, alte Android-Geräte und Internet Explorer ausgelegt. Ein Tester hat sie auf einem **iPod touch 1. Generation (iOS 3.1.3)** ausprobiert: **Anhören und Streamen funktioniert, Hochladen nicht** (dieses iOS kann keine Dateien auswählen). Auf anderen Geräten ist sie nicht getestet. Sie braucht MP3, M4A oder WAV als Format. Auf Mobile Safari bis iOS 5 lässt sich keine Datei zum Hochladen auswählen (kein Dateiauswahl-Feld).
- Die Stimme liest, was dasteht: Fußnoten, Tabellen, Formeln und Abkürzungen können holprig klingen.
- Fraktur-OCR hängt stark von der Scan-Qualität ab.
- Kapitelerkennung funktioniert am besten bei EPUB/DOCX mit echten Überschriften oder PDFs mit klar erkennbaren Kapitelüberschriften.
- Aufträge laufen standardmäßig **nacheinander**. Mit dem Schalter „Parallel arbeiten“ (nur für schnelle Rechner) dürfen Aufträge mit **Online-Stimme** neben einem lokalen gleichzeitig laufen (siehe „Mehrere Aufträge parallel“); lokale Stimmen laufen immer einzeln, weil sie die CPU voll auslasten.
- Fortsetzen geht nur für Aufträge, die mit Version 1.5.0 oder neuer gestartet wurden. Stimme, Tempo, Format, Qualität, Aufteilung und Hintergrund lassen sich beim Fortsetzen ändern („Einstellungen ändern …“); Text, Seitenbereich und OCR nicht. Bis der Auftrag fertig oder gelöscht ist, belegt der Zwischenstand Speicherplatz (die noch nicht codierten Abschnitte).
- Teilung nach Zeit oder Kapiteln wird laufend erzeugt; ein sehr kurzer Rest am Ende bleibt deshalb eine eigene kurze Datei. Ohne Aufteilung ("eine Datei") gibt es erst am Schluss etwas zum Anhören.
- Eine Browser-Hochladegrenze von 600 MB pro Datei ist eingestellt.
- Das Programm wurde auf einem Raspberry Pi 3 und auf normalen Linux-PCs (Debian/Ubuntu/Linux Mint) benutzt, aber nicht auf allen Systemen. Automatische Tests liegen im Ordner `tests/` (siehe `CONTRIBUTING.md`). Rückmeldungen sind willkommen.

## 10. Feedback und Weiterentwicklung

Fehler und Ideen bitte als **Issue auf GitHub** melden (es gibt Vorlagen dafür). Fällt dir etwas auf oder hast du eine Idee? Notiere bitte: Gerät (Pi/PC), Dateiformat, gewählte Einstellungen (stehen in der grauen Zeile am Auftrag), die **Fehlermeldung** im Wortlaut und ggf. die Ausgabe von `sudo journalctl -u doc2audio -n 40`.

Ideen, die noch offen sind: mehrere Abschnitte **eines** Buches gleichzeitig an eine Online-Stimme schicken (schneller pro Buch, aber mit mehr Drosselungsrisiko), Stimmenvorschau (Hörprobe), Übersetzung der Oberfläche.

## Änderungsprotokoll

Siehe [CHANGELOG.de.md](CHANGELOG.de.md) (ausführlich, deutsch) und [CHANGELOG.md](CHANGELOG.md) (Überblick, englisch).
