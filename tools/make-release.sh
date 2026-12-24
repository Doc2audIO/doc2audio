#!/usr/bin/env bash
# Baut das Release-Paket dist/doc2audio-X.Y.Z.zip (Ordner "doc2audio/" mit allem, was Nutzer brauchen).
# Aufruf: tools/make-release.sh
set -euo pipefail
cd "$(dirname "$0")/.."
V_CORE="$(grep -m1 '^__version__' doc2audio.py | sed 's/.*"\(.*\)".*/\1/')"
V_WEB="$(grep -m1 '^WEBUI_VERSION' webui.py | sed 's/.*"\(.*\)".*/\1/')"
V_INST="$(grep -m1 '^SCRIPT_VERSION' install-doc2audio.sh | sed 's/.*"\(.*\)".*/\1/')"
if [ "$V_CORE" != "$V_WEB" ] || [ "$V_CORE" != "$V_INST" ]; then
  echo "Versionen passen nicht zusammen: doc2audio.py=$V_CORE webui.py=$V_WEB install=$V_INST (tools/bump-version.sh benutzen)" >&2; exit 1
fi
command -v zip >/dev/null || { echo "Bitte 'zip' installieren (sudo apt install zip)" >&2; exit 1; }
OUT="dist/doc2audio-$V_CORE.zip"; STAGE="$(mktemp -d)"
FILES="doc2audio.py webui.py lexika/de.txt constraints-pocket.txt start-portable.sh tools/pocket-benchmark.py tools/make-assets.py install-doc2audio.sh uninstall-doc2audio.sh README.md README.de.md CHANGELOG.md CHANGELOG.de.md LICENSE THIRD_PARTY.md SECURITY.md tools/doc2audio-monitor.sh"
mkdir -p "$STAGE/doc2audio/tools" "$STAGE/doc2audio/lexika" dist
for f in $FILES; do cp "$f" "$STAGE/doc2audio/$f"; done
for d in assets docs; do [ -d "$d" ] && cp -r "$d" "$STAGE/doc2audio/$d"; done   # Logo/Symbole und Anleitungen
chmod +x "$STAGE/doc2audio/"*.sh "$STAGE/doc2audio/tools/"*.sh
rm -f "$OUT"; (cd "$STAGE" && zip -qr "$OLDPWD/$OUT" doc2audio)
rm -rf "$STAGE"
echo "Fertig: $OUT ($(du -h "$OUT" | cut -f1)), Version $V_CORE"
