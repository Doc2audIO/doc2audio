#!/usr/bin/env bash
# Traegt nach dem Anlegen des GitHub-Repositories die Adresse ein (Platzhalter <repository-url>) und fuegt
# das CI-Abzeichen in die READMEs ein.   Aufruf: tools/set-repo-url.sh MEIN-NAME/doc2audio
set -euo pipefail
SLUG="${1:-}"
[[ "$SLUG" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]] || { echo "Aufruf: $0 BENUTZER/REPOSITORY (z. B. max-muster/doc2audio)" >&2; exit 1; }
cd "$(dirname "$0")/.."
URL="https://github.com/$SLUG"
sed -i "s#<repository-url>#$URL.git#g" README.md README.de.md CONTRIBUTING.md
BADGE="[![CI]($URL/actions/workflows/ci.yml/badge.svg)]($URL/actions/workflows/ci.yml)"
for f in README.md; do
  grep -q "actions/workflows/ci.yml/badge.svg" "$f" || sed -i "0,/^\[!\[License/s##$BADGE\n&#" "$f" || true
done
echo "Repository-Adresse gesetzt: $URL"
echo "Pruefen mit: git diff"
