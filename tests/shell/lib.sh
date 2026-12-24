# Gemeinsame Hilfen fuer die Shell-Tests (wird mit "source" eingebunden)
FAILS=0
check() {   # check 'Bedingung' 'Beschreibung'
  if eval "$1"; then echo "PASS  $2"; else echo "FAIL  $2"; FAILS=$((FAILS + 1)); fi
}
finish() {
  if [ "$FAILS" = 0 ]; then echo; echo "$(basename "$0"): alles in Ordnung"; exit 0
  else echo; echo "$(basename "$0"): $FAILS Pruefung(en) fehlgeschlagen"; exit 1; fi
}
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
