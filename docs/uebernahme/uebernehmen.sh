#!/usr/bin/env bash
# Uebernimmt die Aenderungen von PDF2MP3 Pocket in einen eigenen Fork von pdf2mp3 (Git-Ordner).
# Aufruf:  bash uebernehmen.sh  /pfad/zu/deinem/fork
# Es wird nichts veraendert, solange der Patch nicht sauber passt. Alles landet in einem neuen Zweig
# "pocket-uebernahme" - dein bisheriger Stand bleibt unberuehrt.
set -euo pipefail
PATCH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/pdf2mp3-pocket-gegen-1.14.0.patch"
ZIEL="${1:-.}"
cd "$ZIEL"
[ -d .git ] || { echo "Fehler: '$ZIEL' ist kein Git-Ordner (kein .git)."; exit 1; }
{ [ -f pdf2mp3.py ] && [ -f webui.py ] && [ -f install-pdf2mp3.sh ]; } \
  || { echo "Fehler: pdf2mp3.py, webui.py oder install-pdf2mp3.sh fehlt - falscher Ordner?"; exit 1; }
[ -z "$(git status --porcelain)" ] \
  || { echo "Fehler: Es gibt nicht gesicherte Aenderungen. Erst 'git commit' (oder 'git stash') ausfuehren."; exit 1; }
if ! git apply --check "$PATCH" 2>/tmp/uebernahme-fehler.txt; then
  echo "Der Patch passt nicht sauber - dein Fork weicht vom Original 1.14.0 an diesen Stellen ab:"
  sed 's/^/  /' /tmp/uebernahme-fehler.txt | head -20
  echo
  echo "Optionen: (1) 'git apply --3way $PATCH' versuchen und Konflikte von Hand loesen,"
  echo "          (2) die Funktionen einzeln uebernehmen (Tabelle in docs/UEBERNAHME.md)."
  exit 2
fi
git checkout -q -b pocket-uebernahme
git apply "$PATCH"
echo "Fertig: Aenderungen sind im Zweig 'pocket-uebernahme' (noch nicht committet)."
echo "Naechste Schritte:  bash tests/run_all.sh   und danach   git add -A && git commit -m 'Pocket TTS uebernommen'"
echo "Versionsnummer ggf. mit  bash tools/bump-version.sh X.Y.Z  auf deine eigene setzen."
