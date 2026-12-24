# Geschwindigkeit, CPU-Nutzung und Messen (Pocket TTS, besonders Raspberry Pi 4)

Diese Seite beantwortet häufige Fragen zur Rechenleistung. **Ehrlicher Vorbehalt:** Ich habe Pocket TTS selbst nicht auf einem
Raspberry Pi gemessen. Was unten steht, stammt aus dem Quellcode von Doc2AudIO und Pocket TTS, aus der README von Pocket TTS und aus
allgemeinem Wissen. Es ist jeweils gekennzeichnet, was **gelesen**, **vermutet** und **unbekannt** ist. Mit dem Messwerkzeug unten
kannst du es auf deinem Gerät selbst herausfinden.

## 1. Wie viele Kerne werden genutzt? Kann ich das einstellen?

- **Gelesen:** Die README von Pocket TTS nennt „~6x real-time on a CPU of MacBook Air M4“ und „Uses only 2 CPU cores“. Das ist die Aussage der
  Entwickler für ihr Testgerät, keine Obergrenze im Programm. Im Quellcode von Pocket TTS habe ich keine Einstellung für die Thread-Zahl gefunden.
- **Vermutet:** Dann gilt der Standard von PyTorch (so viele Rechen-Threads wie Prozessorkerne, auf dem Pi 4 also vier). Ob alle vier
  tatsächlich ausgelastet werden und ob das schneller ist als zwei, hängt von der Größe der Rechenschritte ab. Bei kleinen Modellen bringen
  zusätzliche Kerne oft weniger als erwartet.
- **Einstellbar (neu ab Version 0.0.16):** `DOC2AUDIO_POCKET_THREADS=3` begrenzt die Rechen-Threads. Einstellen:
  ```bash
  POCKET_THREADS=3 bash install-doc2audio.sh --update     # Variante A, wie die anderen Optionen
  # oder von Hand: Zeile  DOC2AUDIO_POCKET_THREADS=3  in ~/doc2audio/webui.env eintragen, dann:
  sudo systemctl restart doc2audio
  ```
  Drei Threads lassen einen Kern für System, Weboberfläche und ffmpeg frei. Ob das bei Pocket spürbar langsamer oder sogar gleich schnell ist,
  zeigt die Messung (Abschnitt 5).
- Unabhängig davon arbeitet Doc2AudIO **immer nur einen Auftrag gleichzeitig** und mit niedriger Priorität (`nice 10`). Für Geräte, auf denen noch
  anderes läuft: `CPU_PROTECT=1`, `RESERVED_CORES` und `CPU_LIMIT` (siehe README).

## 2. ARM-Optimierung, NEON, INT8

- **Gelesen:** Pocket TTS ist reines PyTorch-Python. Doc2AudIO installiert die offizielle CPU-Version von PyTorch (festgelegt in
  `constraints-pocket.txt`). Eigene NEON-Programmierung enthält Pocket TTS nicht.
- **Unbekannt:** Welche ARM-Optimierungen genau in diesem PyTorch-Paket aktiv sind. Das lässt sich auf dem Pi abfragen und dann beurteilen:
  ```bash
  /opt/tts/venv-pocket/bin/python -c "import torch; print(torch.get_num_threads(), torch.backends.cpu.get_cpu_capability()); print(torch.__config__.show())"
  ```
  Schick mir die Ausgabe, dann kann ich sie einordnen.
- **Vermutet:** Der Cortex-A72 des Pi 4 (Befehlssatz ARMv8.0) hat keine Dot-Product-Befehle (SDOT), kein bfloat16 und kein SVE. Gerade das macht
  INT8- und bf16-Beschleunigung auf dem Pi 4 deutlich weniger wirkungsvoll als auf neueren Chips.
- **INT8:** Pocket TTS hat nach meinem Lesen **keine** Quantisierungs-Option. Es gibt Drittanbieter-Exporte (ONNX, INT8), die ich weder eingebaut
  noch gemessen habe. Ob sie auf dem Pi 4 messbar schneller sind und wie die Stimme dann klingt, ist offen. Das wäre ein eigenes Vorhaben
  (neue Engine), kein Schalter.

## 3. Eigene und mitgelieferte Stimmen: gleicher Aufwand?

- **Gelesen:** Eine „Stimme“ ist bei Pocket TTS ein **vorberechneter Zustand** (Datei `.safetensors`). Die mitgelieferten Stimmen werden fertig geladen.
  Bei einer eigenen Aufnahme muss der Zustand einmal aus der Audiodatei berechnet werden (die Doku sagt, das Laden eines exportierten Zustands ist
  „much faster“ als das Berechnen aus Audio). Doc2AudIO lädt die Stimme **einmal pro Auftrag**.
- **Vermutet:** Der Rechenaufwand **pro gesprochenem Satz** hängt nicht von der Identität der Stimme ab. Eine sehr lange Referenzaufnahme macht den Zustand
  etwas größer und kostet dadurch etwas mehr Speicher und Zeit. Ob das messbar ist, habe ich nicht geprüft. Eigene Stimmen gibt es in Doc2AudIO
  noch nicht.

## 4. Übertakten von 1,5 auf 1,8 GHz

- **Rechnerisch:** 1,8 GHz sind 20 % mehr Takt. Bei Rechenarbeit, die den Prozessor voll auslastet, ist im Idealfall ein ähnlicher Zugewinn
  denkbar, in der Praxis meist weniger, weil auch der Arbeitsspeicher mitspielt. **Nicht gemessen.**
- **Wichtiger als der Takt:** Bei Dauerlast drosselt der Pi 4 selbst, wenn er zu heiß wird (ab etwa 80 °C) oder die Spannung einbricht. Ein Pi, der unter Last
  drosselt, ist langsamer als ein gut gekühlter ohne Übertaktung. Reihenfolge, die ich empfehle: gutes Netzteil (offizielles 5,1 V / 3 A), Kühlung,
  Thread-Zahl messen, erst danach übertakten.
- **Wie man es prüft:** `vcgencmd measure_temp`, `vcgencmd measure_clock arm` und `vcgencmd get_throttled` (Ergebnis `0x0` = keine Drosselung). Das
  Messwerkzeug unten liest alle drei mit.
- **Einstellung:** Die passende Kombination aus `arm_freq` und `over_voltage` steht in der offiziellen Raspberry-Pi-Dokumentation. Dort steht auch, dass
  Übertakten die Lebensdauer verkürzen kann. Bitte dort nachlesen und schrittweise testen (z. B. erst 1,7 GHz), dann Stabilität mit einem langen Durchlauf prüfen.

## 5. Messen

**a) Echter Auftrag:** Nach jedem Hörbuch mit Pocket TTS steht am Auftrag eine Zeile wie
„Pocket TTS Messwerte: 1240 Wörter in 38 min 12 s Rechenzeit, 7 min 41 s Hörbuch, Echtzeitfaktor 4,97 (1 Minute Hörbuch braucht 5,0 Minuten),
1000 Wörter in 30,8 Minuten, Rechen-Threads: 4.“ (Beispielzahlen, keine Messung.) Die Rechenzeit enthält auch automatische Wiederholungen
der Qualitätsprüfung.

**b) Messwerkzeug (ohne Administratorrechte, nur wenn gerade kein Auftrag läuft):**
```bash
/opt/tts/venv-pocket/bin/python tools/pocket-benchmark.py --threads 1,2,3,4 --words 150 --json ~/pocket-messung.json
```
Es spricht denselben Beispieltext mit jeder Thread-Zahl und zeigt pro Einstellung: Rechenzeit, Hörbuchlänge, **Echtzeitfaktor**, **Minuten je 1000 Wörter**,
**wie viele Kerne im Mittel genutzt wurden**, **Auslastung je Kern**, Spitzen-RAM, **Änderung der Swap-Nutzung**, Temperatur vorher/nachher, höchster
Takt und Drosselung. (Die Zufallsanteile der Stimme lassen die Werte etwas schwanken; mit `--repeats 3` wird es genauer.)

**c) Dauerbeobachtung:** `tools/doc2audio-monitor.sh` schreibt alle paar Sekunden Last, CPU-Anteile, freien Speicher und Swap in eine Datei. Auslastung je
Kern zeigen `htop` (Taste F2, „CPU-Anzeige je Kern“) oder `mpstat -P ALL 5` (Paket `sysstat`).

## 6. Für den Dauerbetrieb auf dem Pi 4 (4 GB)

1. Netzteil und Kühlung prüfen (`vcgencmd get_throttled` muss `0x0` zeigen).
2. SSD statt SD-Karte für Daten und Swap.
3. Mit `tools/pocket-benchmark.py` die Thread-Zahl 2, 3 und 4 vergleichen, dann `DOC2AUDIO_POCKET_THREADS` entsprechend setzen.
4. Läuft noch anderes auf dem Gerät: `CPU_PROTECT=1 bash install-doc2audio.sh --update`.
5. Wenn du Messwerte hast, schick sie mit der Ausgabe von `torch.__config__.show()` (siehe Abschnitt 2). Daraus lässt sich etwas Belastbares über Pocket TTS auf
   dem Pi 4 sagen, auch für die Qualitätsprüfung (deren Grenzwerte noch Schätzungen sind).
