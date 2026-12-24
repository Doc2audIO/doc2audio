#!/usr/bin/env bash
# Setzt die Versionsnummer in allen Dateien, die sie brauchen (muss immer uebereinstimmen!) und legt
# Platzhalter-Eintraege im Changelog an.   Aufruf: tools/bump-version.sh 1.15.0
set -euo pipefail
NEW="${1:-}"
[[ "$NEW" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Aufruf: $0 X.Y.Z (z. B. 1.15.0)" >&2; exit 1; }
cd "$(dirname "$0")/.."
OLD="$(grep -m1 '^__version__' doc2audio.py | sed 's/.*"\(.*\)".*/\1/')"
[ -n "$OLD" ] || { echo "Alte Version nicht gefunden" >&2; exit 1; }
[ "$OLD" != "$NEW" ] || { echo "Version ist schon $NEW" >&2; exit 1; }
sed -i "s/^__version__ = \"$OLD\"/__version__ = \"$NEW\"/" doc2audio.py
sed -i "s/^WEBUI_VERSION = \"$OLD\"/WEBUI_VERSION = \"$NEW\"/" webui.py
sed -i "s/^SCRIPT_VERSION=\"$OLD\"/SCRIPT_VERSION=\"$NEW\"/; 0,/(Version $OLD,/s//(Version $NEW,/" install-doc2audio.sh
sed -i "0,/^# Doc2AudIO – Dokumente als Hörbuch – Version $OLD/s//# Doc2AudIO – Dokumente als Hörbuch – Version $NEW/" README.de.md
python3 - "$NEW" <<'PY'
import sys, re
new = sys.argv[1]
import re
def prepend(path, pattern, block):
    # vor dem ersten Versionseintrag einsetzen (Zeilenanfang), nicht vor irgendeinem "**" mitten im Text
    s = open(path, encoding="utf-8").read()
    i = re.search(pattern, s, re.M).start()
    open(path, "w", encoding="utf-8").write(s[:i] + block + s[i:])
prepend("CHANGELOG.md", r"^## ", f"## {new}\n- TODO: describe the changes\n\n")
prepend("CHANGELOG.de.md", r"^\*\*\d", f"**{new}** – TODO: Änderungen beschreiben\n\n")
PY
echo "Version $OLD -> $NEW gesetzt. Bitte die TODO-Eintraege in CHANGELOG.md und CHANGELOG.de.md ausfuellen und 'bash tests/run_all.sh' ausfuehren."
