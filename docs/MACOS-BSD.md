# Doc2AudIO auf macOS, BSD und anderen Systemen (ohne Installationsskript)

**Kurz:** Das Installationsskript `install-doc2audio.sh` läuft nur auf Debian-artigen Linux-Systemen (Raspberry Pi OS,
Ubuntu, Linux Mint, Debian), denn es benutzt `apt` und `systemd`. Das Programm selbst ist aber ein gewöhnliches
Python-Programm mit Standardwerkzeugen. Darum gibt es einen **portablen Start**: `start-portable.sh` legt alles im
eigenen Home-Ordner an, ohne Administratorrechte, ohne Dienst, ohne `apt`. Eine eigene App ist dafür nicht nötig.

## Was geprüft ist und was nicht

- **Geprüft** (Linux, x86): Der portable Start ohne `/opt/tts`, ohne `systemd` und ohne Installationsskript. Die
  Python-Umgebung wird angelegt, Flask und Piper werden installiert, die Oberfläche startet, das Passwort wird verlangt,
  Seiten und Listen lassen sich öffnen und speichern.
- **Nicht geprüft:** macOS, FreeBSD, OpenBSD, NetBSD und ältere Systeme. Ich konnte sie hier nicht ausprobieren.
  Die folgenden Angaben stammen aus dem Quellcode und aus allgemeinem Wissen und können sich als falsch erweisen.

## Voraussetzungen

| | |
|---|---|
| Python | 3.9 oder neuer (Pocket TTS: 3.10 oder neuer). Sehr alte Systeme (z. B. ein macOS, für das es kein Python 3.9 mehr gibt) gehen nicht. |
| Programme (nötig) | `ffmpeg` (mit `ffprobe`), `pdftotext` und `pdfinfo` (Paket „poppler“) |
| Programme (optional) | `tesseract` und `ocrmypdf` (OCR für gescannte Bücher), `qpdf`, `pandoc`, Calibre (`ebook-convert`), 7-Zip |
| Stimmen | Piper (läuft über das Python-Paket `piper-tts`), Online-Stimmen (Edge, Google), optional Pocket TTS |

## Schritt für Schritt: macOS

1. Homebrew installieren (Anleitung auf <https://brew.sh>), dann im Terminal:
   `brew install python ffmpeg poppler`
   (optional für OCR: `brew install tesseract tesseract-lang ocrmypdf qpdf pandoc`)
2. Projektordner öffnen und prüfen: `bash start-portable.sh --pruefen`
   Das Skript sagt, was noch fehlt, und nennt den passenden Installationsbefehl.
3. Starten: `bash start-portable.sh`
   Beim ersten Mal wird eine Python-Umgebung angelegt, Flask und Piper installiert und eine deutsche Stimme geladen.
   Ein Passwort für die Oberfläche wird erzeugt und angezeigt (oder selbst festlegen: `WEB_PASSWORD=geheim bash start-portable.sh`).
4. Im Browser öffnen: `http://localhost:8080` (mit **http**, nicht https). Benutzername beliebig.
5. Mit Pocket TTS: `bash start-portable.sh --mit-pocket` (lädt mehrere GB, braucht Python 3.10+).

## FreeBSD, OpenBSD, NetBSD

Gleicher Ablauf, die Installationsbefehle für die Programme nennt `--pruefen` (`pkg install …`, `pkg_add …`, `pkgin …`).
Wahrscheinliche Einschränkungen (nicht geprüft):

- **Pocket TTS geht nicht:** Es braucht PyTorch, das es für BSD nicht gibt. `--mit-pocket` meldet das und macht weiter.
- **Piper** hängt von `onnxruntime` ab. Ob es für dein BSD installierbar ist, hängt vom System ab; sonst bleiben die
  Online-Stimmen (Edge, Google), die nur Python und Internet brauchen.

## Unterschiede zur Installation unter Linux

- **Kein Hintergrunddienst:** Das Programm läuft, solange das Terminal offen ist. Für Dauerbetrieb bräuchte man
  `launchd` (macOS) oder `rc.d` (BSD). Das ist nicht vorbereitet.
- **Kein Speicherwächter:** Der Schutz vor Speichermangel liest `/proc/meminfo`, das es nur unter Linux gibt. Auf macOS und BSD
  läuft das Programm trotzdem, nimmt aber ausreichend Arbeitsspeicher an. Auf schwachen Geräten ist Vorsicht geboten.
- **Daten:** Alles liegt in `~/doc2audio-data` (Aufträge, Listen), die Python-Umgebung in `~/doc2audio-env`, Pocket in
  `~/doc2audio-tts`. Ändern lässt sich das mit `DOC2AUDIO_DATA`, `DOC2AUDIO_ENV` und `TTS_ROOT`. Wer den portablen Start schon unter dem alten Namen benutzt hat: Ein vorhandener Ordner `~/pdf2mp3-data` wird weiterbenutzt, solange es `~/doc2audio-data` noch nicht gibt (die Python-Umgebung wird einmal neu angelegt).
- **Aktualisieren:** Neuen Projektordner holen und `bash start-portable.sh` erneut starten. Die Daten bleiben erhalten.
- **Sicherheit:** wie bei der normalen Installation nur für das Heimnetz gedacht (kein HTTPS, ein gemeinsames Passwort).

## Windows

Nicht Teil dieser Anleitung. Über WSL2 (Linux unter Windows) sollte der normale Linux-Weg funktionieren, geprüft habe ich das nicht.

## Rückmeldungen

Wenn du es auf macOS oder BSD ausprobierst: Bitte die Ausgabe von `bash start-portable.sh --pruefen` und die letzten
Zeilen der Fehlermeldung mitschicken. So lässt sich diese Anleitung mit echten Erfahrungen verbessern.
