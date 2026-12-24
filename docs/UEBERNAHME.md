# Änderungen von PDF2MP3 Pocket in einen eigenen Fork übernehmen

> **Archiv, Stand 0.0.16:** Diese Anleitung und der Patch beziehen sich auf den Zustand **vor der Umbenennung** in Doc2AudIO (Dateinamen `pdf2mp3.py`, `install-pdf2mp3.sh` usw.) und werden nicht weitergeführt. Doc2AudIO ist inzwischen ein eigenständiges Projekt auf Grundlage von pdf2mp3 von Vielfaltwald (MIT-Lizenz).


Für alle, die sich von pdf2mp3 (Vielfaltwald) einen eigenen Fork gebaut haben und die Neuerungen von
PDF2MP3 Pocket (Stand: Version 0.0.16) haben möchten. **Nichts muss neu gebaut werden.**

## Was du brauchst

- Linux mit Git (Debian, Ubuntu, Linux Mint, Raspberry Pi OS).
- Deinen Fork als Git-Ordner, der auf **pdf2mp3 1.14.0** (Commit `7d2394c`) beruht.
- Alle Änderungen liegen als Patch vor: `docs/uebernahme/pdf2mp3-pocket-gegen-1.14.0.patch`.

## Weg 1: Ein Befehl (empfohlen, wenn dein Fork dem Original 1.14.0 ähnelt)

```bash
git clone https://github.com/DEIN-NAME/pdf2mp3-pocket.git      # diese Dateien holen
bash pdf2mp3-pocket/docs/uebernahme/uebernehmen.sh  /pfad/zu/deinem/fork
```

Das Skript prüft zuerst, ob alles passt, und ändert **nichts**, wenn nicht. Es verlangt, dass dein Fork keine
ungesicherten Änderungen hat (vorher `git commit` oder `git stash`). Bei Erfolg liegen die Änderungen in einem
neuen Zweig `pocket-uebernahme`; dein bisheriger Stand bleibt unberührt. Danach:

```bash
bash tests/run_all.sh                     # alle Tests laufen lassen
git add -A && git commit -m "Pocket TTS uebernommen"
bash tools/bump-version.sh 1.2.3          # optional: eigene Versionsnummer setzen
bash install-pdf2mp3.sh --with-pocket     # installieren (alte Version vorher entfernen!)
```

Ohne das Skript, von Hand: `git apply --check PATCH` (nur prüfen), dann `git apply PATCH`.

## Weg 2: Dein Fork weicht ab (der Patch passt nicht sauber)

Das Skript meldet dann, welche Datei nicht passt. Versuche:

```bash
git apply --3way docs/uebernahme/pdf2mp3-pocket-gegen-1.14.0.patch
```

Git markiert Konflikte in den Dateien (`<<<<<<<`), die du von Hand auflöst. Besonders wahrscheinlich sind Konflikte in
`pdf2mp3.py`, `webui.py` und `install-pdf2mp3.sh`, wenn du dort selbst viel geändert hast.

## Weg 3: Nur einzelne Funktionen übernehmen

| Funktion | Wo im Code (Dateien und Stichwörter zum Suchen) |
|---|---|
| Pocket TTS als Stimmen-Engine | `pdf2mp3.py`: `ENGINES`, `POCKET_VOICES`, `_PocketEngine`, `_POCKET_WORKER`, `pocket_ready`, `backend_voices`, `open_voice`; `webui.py`: Gruppe „Pocket TTS“; `install-pdf2mp3.sh`: `mod_pocket`, `--with-pocket`; `constraints-pocket.txt` |
| Zahlen, Jahre, Daten, Uhrzeiten ausschreiben | `pdf2mp3.py`: `normalize_de`, `number_to_german`, `year_to_german`; Aufruf in `render_audio` und `_PocketEngine.speak` |
| Qualitätsprüfung für Pocket | `pdf2mp3.py`: `POCKET_RATIO_OK`, `POCKET_TRY_FACTORS`, `speech_ratio`, `_PocketEngine.speak`, Hinweis am Ende von `render_audio` |
| Aussprache-Wörterbuch (je Sprache, Standardbibliothek) | `pdf2mp3.py`: `parse_lexicon`, `lexicon_replacer`, `voice_language`, `default_library`, `render_audio(lexicon=…)`, `--lexicon`; `webui.py`: Seite `/aussprache`, `load_lexicon`; Ordner `lexika/`; Installer kopiert `lexika/` |
| Stimmenstudio (Hörproben, 1–5 Herzen, Download, ZIP) | `webui.py`: `/stimmen`, `/api/probe`, `/api/probe-status`, `/api/proben.zip`, `/api/bewertung`, `voice_groups` |
| Stimmen-Nennung und Hinweis in den Metadaten | `pdf2mp3.py`: `voice_credit`, `_POCKET_LICENSES`, Kommentar in `render_audio` |
| „Nicht vorlesen“-Liste (Stempel, Kopfzeilen entfernen) | `pdf2mp3.py`: `parse_skiplist`, `strip_unwanted`, `--skip`; `webui.py`: Seite `/nicht-vorlesen`, `skip_entries`, Feld `skip` im Formular, Aufruf in `get_text` |
| Start ohne Installationsskript (macOS, BSD) | `start-portable.sh`; Beschreibung in `docs/MACOS-BSD.md` |
| Rechen-Threads, Messwerte, Benchmark (Pocket TTS) | `pdf2mp3.py`: `_POCKET_WORKER` (Threads, READY-Zeile), `_PocketEngine` (`PDF2MP3_POCKET_THREADS`, `stat_*`, `speak`), `_dur`, Messzeile am Ende von `render_audio`; `tools/pocket-benchmark.py`; `install-pdf2mp3.sh`: Option `POCKET_THREADS`; Doku `docs/PERFORMANCE.md` |
| Hintergrundmusik 5 % als Standard | `pdf2mp3.py` (`bgvol`-Standard, `--bg-volume`), `webui.py` (Formular) |
| Installer-Verbesserungen (stiller Abbruch bei Erstinstallation, Wiederholungen bei Downloads, CPU-PyTorch auf ARM, Prüfungen) | `install-pdf2mp3.sh`: `installed_version`, `pip_retry`, `mod_pocket` |
| Verständliche Fehlermeldungen der Sprachmodelle | `pdf2mp3.py`: `_worker_death_message`, `_hf_cache_miss` |

Die zugehörigen Tests liegen in `tests/scenarios/s_pocket.py`, `s_lexicon.py`, `s_studio.py`, `s_skip.py` und `s_benchmark.py` (außerdem räumt `tests/common.py` jetzt seine temporären Ordner auf).

## Was der Patch bewusst nicht enthält

Versionsnummern, `README`, `CHANGELOG` und `docs/`: Das sind deine eigenen Dateien. Die Beschreibung jeder Neuerung
steht im `CHANGELOG.de.md` dieses Projekts. Die Lizenzangaben der Stimmen sind dagegen **im Patch** (`THIRD_PARTY.md`).

## Lizenz und Rechte

pdf2mp3 steht unter der MIT-Lizenz; die Urheberrechts- und Lizenzhinweise des Originals müssen erhalten bleiben. Die
Stimmen von Pocket TTS haben je nach Stimme eigene Lizenzen (z. B. Jean nur nicht-kommerziell), siehe `THIRD_PARTY.md`.
Das ist keine Rechtsberatung.

## Was geprüft wurde (Stand 18.12.2026)

- Der Patch lässt sich auf eine frische Kopie von pdf2mp3 1.14.0 anwenden, danach laufen alle 20 Testdateien grün.
- Das Skript `uebernehmen.sh` wurde mit einem sauberen Fork (Erfolg), einem abweichenden Fork (bricht ab, ändert nichts)
  und einem Fork mit ungesicherten Änderungen (bricht ab) ausprobiert.
- **Nicht geprüft:** Eine Installation auf einem echten System mit dem Patch und ein Lauf mit dem echten Pocket TTS.
