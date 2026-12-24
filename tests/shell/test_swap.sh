#!/usr/bin/env bash
# Swap-Behandlung des Installationsskripts: nie verkleinern, nur vergroessern, Opt-out.
source "$(dirname "$0")/lib.sh"
SCRIPT="$REPO/install-doc2audio.sh"
BLOCK="$(sed -n '/^say "6\/8 Auslagerungsspeicher (Swap)"/,/^# -* 6. Firewall/p' "$SCRIPT" | sed '$d')"
[ -n "$BLOCK" ] || { echo "FAIL  Swap-Block im Installationsskript nicht gefunden"; exit 1; }
say() { :; }; warn() { echo "HINWEIS: $*"; }
sudo() { "$@"; }; dphys-swapfile() { echo "[dphys-swapfile $*]"; }

run() {   # RAM_MB SwapTotal_MB Konfiguration SWAP_MB NO_SWAP freier_Platz_MB
  T=$(mktemp -d); MEMINFO=$T/meminfo; SWAP_CONF=$T/dphys; export MEMINFO SWAP_CONF
  printf 'MemTotal: %d kB\nSwapTotal: %d kB\n' $(($1 * 1024)) $(($2 * 1024)) > "$MEMINFO"
  if [ "$3" = KEINE ]; then rm -f "$SWAP_CONF"; else printf "$3" > "$SWAP_CONF"; fi
  [ -n "$4" ] && export SWAP_MB="$4" || unset SWAP_MB
  FREEMB="${6:-50000}"
  df() { printf 'Filesystem 1M-blocks Used Available Use%% Mounted\n/dev/x 100000 1 %d 1%% /\n' "$FREEMB"; }
  NO_SWAP="${5:-0}"
  OUT=$( eval "$BLOCK" 2>&1 ); CONF="$(grep -E '^CONF_(SWAPSIZE|MAXSWAP)=' "$SWAP_CONF" 2>/dev/null | tr '\n' ' ')"
}

run 1000 100 'CONF_SWAPSIZE=100\nCONF_MAXSWAP=2048\n' "" 0
check 'echo "$CONF" | grep -q "CONF_SWAPSIZE=2048" && echo "$OUT" | grep -q "swapon"' "Pi mit 1 GB und 100 MB Swap: wird auf 2048 MB vergroessert"
run 1900 4096 'CONF_SWAPSIZE=4096\nCONF_MAXSWAP=4096\n' "" 0
check 'echo "$CONF" | grep -q "CONF_SWAPSIZE=4096" && echo "$OUT" | grep -q "nie verkleinert"' "vorhandener groesserer Swap (4096 MB) wird NICHT verkleinert"
run 2000 8192 'CONF_SWAPSIZE=100\n' "" 0
check 'echo "$CONF" | grep -q "CONF_SWAPSIZE=100" && ! echo "$OUT" | grep -q swapon' "aktiver Swap von 8 GB (Einstellung klein): bleibt"
run 16000 2048 'CONF_SWAPSIZE=2048\n' "" 0
check 'echo "$OUT" | grep -q "genug Arbeitsspeicher"' "PC mit 16 GB RAM: unveraendert"
run 2000 4096 KEINE "" 0
check 'echo "$OUT" | grep -q "verwaltet ihn selbst"' "System ohne dphys-swapfile: unveraendert"
run 1000 2048 'CONF_SWAPSIZE=2048\nCONF_MAXSWAP=2048\n' 4096 0
check 'echo "$CONF" | grep -q "CONF_SWAPSIZE=4096"' "SWAP_MB=4096 vergroessert"
run 1000 100 'CONF_SWAPSIZE=100\n' 0 0
check 'echo "$OUT" | grep -q "nicht veraendert" && echo "$CONF" | grep -q "SWAPSIZE=100"' "SWAP_MB=0: nichts anfassen"
run 1000 100 'CONF_SWAPSIZE=100\n' "" 1
check 'echo "$OUT" | grep -q "nicht veraendert" && echo "$CONF" | grep -q "SWAPSIZE=100"' "--no-swap: nichts anfassen"
run 1000 2000 'CONF_SWAPSIZE=\n' "" 0
check 'echo "$OUT" | grep -q "gross genug"' "leere Einstellung (= automatisch, doppelter RAM): bleibt"
run 1000 100 'CONF_SWAPSIZE=100\nCONF_MAXSWAP=2048\n' "" 0 1500
check 'echo "$OUT" | grep -q "zu wenig freier Platz" && echo "$CONF" | grep -q "SWAPSIZE=100"' "zu wenig freier Platz: unveraendert, mit Hinweis"
run 1000 2047 'CONF_SWAPSIZE=2048\nCONF_MAXSWAP=2048\n' "" 0
check '! echo "$OUT" | grep -q swapon' "2047 MB aktiv bei Einstellung 2048: wird nicht bei jedem Start neu eingestellt (Toleranz)"
finish
