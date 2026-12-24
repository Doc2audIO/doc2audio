#!/usr/bin/env bash
# Fuehrt alle Tests aus: jedes Szenario in einem eigenen Prozess. Aufruf: bash tests/run_all.sh [Muster]
# Voraussetzungen: python3 mit flask, ffmpeg, poppler-utils (pdftotext).
cd "$(dirname "$0")/.." || exit 1
PATTERN="${1:-}"
FAILED=(); N=0
run() {
  local name="$1"; shift
  [ -z "$PATTERN" ] || [[ "$name" == *$PATTERN* ]] || return 0
  N=$((N + 1)); printf '\n===== %s\n' "$name"
  # Zeitabhaengige Tests koennen auf langsamen Rechnern (z. B. CI) einmal knapp scheitern: ein zweiter Versuch
  if timeout 280 "$@"; then :; else
    printf '\n----- %s: Versuch 1 fehlgeschlagen, zweiter Versuch ...\n' "$name"
    timeout 280 "$@" || FAILED+=("$name")
  fi
}
for f in tests/scenarios/s_*.py; do run "$(basename "$f")" python3 "$f"; done
for f in tests/shell/test_*.sh; do run "$(basename "$f")" bash "$f"; done
printf '\n===== Ergebnis: %d Testdatei(en), %d fehlgeschlagen\n' "$N" "${#FAILED[@]}"
[ "${#FAILED[@]}" = 0 ] || { printf 'Fehlgeschlagen: %s\n' "${FAILED[*]}"; exit 1; }
