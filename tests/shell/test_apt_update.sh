#!/usr/bin/env bash
# Ein defektes Fremd-Repository (apt-get update schlaegt fehl) darf die Installation nicht abbrechen.
source "$(dirname "$0")/lib.sh"
SCRIPT="$REPO/install-doc2audio.sh"
BLOCK="$(sed -n '/^APT_LOG="\$(mktemp)"/,/^  || die "Die Systempakete/p' "$SCRIPT")"
[ -n "$BLOCK" ] || { echo "FAIL  apt-Block im Installationsskript nicht gefunden"; exit 1; }
warn() { echo "HINWEIS: $*"; }; die() { echo "ABBRUCH: $*"; exit 1; }
sudo() { while [[ "${1:-}" == *=* ]]; do shift; done; "$@"; }
run() {   # $1 = update (ok|fail), $2 = install (ok|fail)
  UPD="$1"; INS="$2"
  apt-get() {
    if [ "$1" = update ]; then
      echo "Fehl:3 https://dl.winehq.org/wine-builds/ubuntu zena Release"; echo "  404  Not Found [IP: 146.75.122.217 443]"; echo "OK:7 http://ftp.uni-mainz.de/ubuntu noble InRelease"
      [ "$UPD" = ok ] && return 0
      echo "E: Das Depot »https://dl.winehq.org/wine-builds/ubuntu zena Release« enthält keine Release-Datei."; return 100
    fi
    [ "$INS" = ok ] && { echo "(Pakete installiert)"; return 0; } || return 100
  }
  OUT="$( ( set -euo pipefail; eval "$BLOCK"; echo "WEITER-MIT-SCHRITT-2" ) 2>&1 )"; RC=$?
}
run fail ok
check 'echo "$OUT" | grep -q WEITER-MIT-SCHRITT-2 && echo "$OUT" | grep -q "Pakete installiert"' "update schlaegt fehl, Pakete lassen sich trotzdem installieren: Installation laeuft weiter"
check 'echo "$OUT" | grep -q "Betroffene Quellen" && echo "$OUT" | grep -q winehq' "die betroffene Quelle wird genannt"
run ok ok
check 'echo "$OUT" | grep -q WEITER-MIT-SCHRITT-2 && ! echo "$OUT" | grep -q HINWEIS' "alles in Ordnung: keine Warnung"
run fail fail
check '[ "$RC" != 0 ] && echo "$OUT" | grep -q "ABBRUCH" && ! echo "$OUT" | grep -q WEITER-MIT-SCHRITT-2' "nur wenn auch die Installation scheitert: Abbruch mit Erklaerung"
finish
