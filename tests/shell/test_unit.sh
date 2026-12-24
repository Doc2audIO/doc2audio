#!/usr/bin/env bash
# systemd-Dienst: Standard ohne Grenzen; CPU_PROTECT/CPU_LIMIT/MEM_LIMIT nur auf Wunsch.
source "$(dirname "$0")/lib.sh"
SCRIPT="$REPO/install-doc2audio.sh"
BLOCK="$(sed -n '/^PROT_NOW=/,/^if \[ "\$PROT_NOW" = 1 \]; then echo/p' "$SCRIPT")"
UNIT="$(sed -n '/^sudo tee "\/etc\/systemd\/system\/\$SERVICE.service"/,/^EOF$/p' "$SCRIPT" | sed '1d;$d')"
[ -n "$BLOCK" ] && [ -n "$UNIT" ] || { echo "FAIL  Dienst-Block im Installationsskript nicht gefunden"; exit 1; }
unit_lines() {
  ( SERVICE=doc2audio; INSTANCE=""; PORT=8080; USER_NAME=pi; APP_DIR=/home/pi/doc2audio; ENV_FILE="${ENVF:-/nonexistent}"; VENV=/home/pi/piper-env
    nproc() { echo "$FAKE_NCPU"; }
    eval "$BLOCK" >/dev/null; eval "cat <<EOF
$UNIT
EOF" | sed -n '/\[Service\]/,/\[Install\]/p' | grep -E "CPU|IOWeight|OOM|Memory" )
}
OUT="$(FAKE_NCPU=4 unit_lines)"; check '[ -z "$OUT" ]' "Standard: keine Grenzen im Dienst"
OUT="$(FAKE_NCPU=4 CPU_PROTECT=1 unit_lines)"
check 'echo "$OUT" | grep -q "CPUQuota=300%" && echo "$OUT" | grep -q "OOMScoreAdjust=300" && echo "$OUT" | grep -q "CPUWeight=50"' "CPU_PROTECT=1 (4 Kerne): CPUQuota 300 %, CPUWeight, IOWeight, OOMScoreAdjust"
OUT="$(FAKE_NCPU=4 MEM_LIMIT=2G unit_lines)"; check '[ "$OUT" = "MemoryMax=2G" ]' "MEM_LIMIT gilt auch ohne CPU_PROTECT"
OUT="$(FAKE_NCPU=4 CPU_LIMIT=200 unit_lines)"; check '[ "$OUT" = "CPUQuota=200%" ]' "CPU_LIMIT=200 gilt einzeln"
OUT="$(FAKE_NCPU=2 MEM_LIMIT='1G; rm -rf /' unit_lines)"; check '[ -z "$OUT" ]' "ungueltiger MEM_LIMIT wird ignoriert"
T="$(mktemp)"; echo "DOC2AUDIO_CPU_PROTECT=1" > "$T"
OUT="$(ENVF=$T FAKE_NCPU=2 unit_lines)"; check 'echo "$OUT" | grep -q "CPUQuota=100%"' "spaeteres --update ohne Angabe behaelt CPU_PROTECT aus der Einstellungsdatei"
finish
