#!/usr/bin/env bash
# doc2audio-monitor.sh - schreibt waehrend der ganzen Laufzeit alle paar Sekunden den Zustand des Rechners
# in eine Protokolldatei, damit sich spaeter erkennen laesst, WAS den Rechner zaeh gemacht hat.
#
# Start:   bash doc2audio-monitor.sh            (alle 5 Sekunden, Datei ~/doc2audio-monitor-DATUM.log)
#          bash doc2audio-monitor.sh 2          (alle 2 Sekunden)
#          bash doc2audio-monitor.sh 5 /pfad/datei.log
# Stop:    Strg+C  (oder: pkill -f doc2audio-monitor.sh)
# Empfohlen: in tmux oder screen starten, dann laeuft es auch weiter, wenn die SSH-Verbindung abbricht.
#
# Es braucht keine Root-Rechte, laeuft mit niedrigster Prioritaet und schreibt wenig: pro Messung eine
# Zeile; nur wenn der Rechner belastet ist, kommen die groessten Programme dazu. Die Datei wird bei 30 MB
# gekuerzt (die alte Datei bleibt als .alt erhalten).

INTERVAL="${1:-5}"
OUT="${2:-$HOME/doc2audio-monitor-$(date +%F_%H%M).log}"
MAXMB="${MAXMB:-30}"
renice -n 19 $$ >/dev/null 2>&1; ionice -c3 -p $$ >/dev/null 2>&1   # selbst moeglichst unauffaellig
NCPU="$(nproc 2>/dev/null || echo 1)"
MEMTOTAL_MB=$(( $(awk '/^MemTotal/ {print $2}' /proc/meminfo) / 1024 ))

header() {
  {
    echo "# doc2audio-monitor gestartet $(date '+%F %T') | Rechner: $(hostname) | Kerne: $NCPU | RAM: ${MEMTOTAL_MB} MB | Kernel: $(uname -r)"
    echo "# Spalten: Zeit | load 1/5/15 | CPU% user/system/wait(E/A)/frei | RAM verfuegbar MB | Swap belegt MB | Swap ein/aus (Seiten pro Messung) | Nachladen von der Platte (Seiten) | PSI (Druck, some/full %) cpu mem io | Dienst-RAM MB | frei auf / MB"
    for f in "$HOME"/doc2audio*/doc2audio.py; do [ -f "$f" ] && echo "# Programm: $(dirname "$f") Version $(grep -m1 '^__version__' "$f" | sed 's/.*"\(.*\)".*/\1/')"; done
    for e in "$HOME"/doc2audio*/webui.env; do [ -f "$e" ] && echo "# Einstellungen $(dirname "$e"): $(grep -E '^(PORT|OCR_JOBS|DOC2AUDIO_ONLINE_JOBS|DOC2AUDIO_RESERVED_CORES)=' "$e" | tr '\n' ' ')"; done
    command -v systemctl >/dev/null && systemctl list-units --no-legend --plain 'doc2audio*.service' 2>/dev/null | awk '{print "# Dienst: " $1 " " $3 "/" $4}'
  } >> "$OUT"
}
trap 'echo "# beendet $(date "+%F %T")" >> "$OUT"; exit 0' INT TERM

read_cpu() { awk '/^cpu / {print $2, $3, $4, $5, $6, $7, $8, $9}' /proc/stat; }
read_vm()  { awk '/^pswpin / {a=$2} /^pswpout / {b=$2} /^pgmajfault / {c=$2} END {print a, b, c}' /proc/vmstat; }
psi() { # $1 = cpu|memory|io -> "some/full" avg10
  local f="/proc/pressure/$1"; [ -r "$f" ] || { echo "-"; return; }
  awk '/^some/ {split($2,a,"="); s=a[2]} /^full/ {split($2,b,"="); fu=b[2]} END {printf "%s/%s", s, (fu==""?"0":fu)}' "$f"
}

header
set -- $(read_cpu); P_U=$1 P_N=$2 P_S=$3 P_I=$4 P_W=$5 P_IRQ=$6 P_SI=$7 P_ST=$8
set -- $(read_vm);  P_SWIN=$1 P_SWOUT=$2 P_MAJ=$3
while true; do
  sleep "$INTERVAL"
  set -- $(read_cpu); U=$1 N=$2 S=$3 I=$4 W=$5 IRQ=$6 SI=$7 ST=$8
  TOT=$(( (U+N+S+I+W+IRQ+SI+ST) - (P_U+P_N+P_S+P_I+P_W+P_IRQ+P_SI+P_ST) )); [ "$TOT" -gt 0 ] || TOT=1
  CU=$(( 100*((U+N)-(P_U+P_N))/TOT )); CS=$(( 100*((S+IRQ+SI)-(P_S+P_IRQ+P_SI))/TOT )); CW=$(( 100*(W-P_W)/TOT )); CI=$(( 100*(I-P_I)/TOT ))
  P_U=$U P_N=$N P_S=$S P_I=$I P_W=$W P_IRQ=$IRQ P_SI=$SI P_ST=$ST
  set -- $(read_vm); SWIN=$1 SWOUT=$2 MAJ=$3
  D_SWIN=$((SWIN-P_SWIN)); D_SWOUT=$((SWOUT-P_SWOUT)); D_MAJ=$((MAJ-P_MAJ)); P_SWIN=$SWIN P_SWOUT=$SWOUT P_MAJ=$MAJ
  read -r L1 L5 L15 _ < /proc/loadavg
  AVAIL=$(( $(awk '/^MemAvailable/ {print $2}' /proc/meminfo) / 1024 ))
  SWAPUSED=$(awk '/^SwapTotal/ {t=$2} /^SwapFree/ {f=$2} END {print int((t-f)/1024)}' /proc/meminfo)
  PC=$(psi cpu); PM=$(psi memory); PIO=$(psi io)
  SVC=""
  if command -v systemctl >/dev/null 2>&1; then
    for u in $(systemctl list-units --no-legend --plain --state=active 'doc2audio*.service' 2>/dev/null | awk '{print $1}'); do
      m=$(systemctl show -p MemoryCurrent --value "$u" 2>/dev/null); case "$m" in ''|*[!0-9]*) ;; *) SVC="$SVC ${u%.service}=$((m/1048576))";; esac
    done
  fi
  FREEDISK=$(df -Pm / 2>/dev/null | awk 'NR==2 {print $4}')
  echo "$(date '+%F %T') | load $L1 $L5 $L15 | cpu ${CU}/${CS}/${CW}/${CI} | ram ${AVAIL} | swap ${SWAPUSED} | si/so ${D_SWIN}/${D_SWOUT} | majfl ${D_MAJ} | psi ${PC} ${PM} ${PIO} | dienst${SVC:- -} | frei ${FREEDISK}" >> "$OUT"
  # Belastet? Dann die groessten Programme mit aufschreiben.
  BUSY=0
  awk -v l="$L1" -v n="$NCPU" 'BEGIN {exit !(l > n)}' && BUSY=1
  [ "$CW" -ge 15 ] && BUSY=1
  [ "$AVAIL" -lt $((MEMTOTAL_MB / 6)) ] && BUSY=1
  [ "$D_SWIN" -gt 200 ] || [ "$D_SWOUT" -gt 200 ] && BUSY=1
  [ -n "${MONITOR_TEST_BUSY:-}" ] && BUSY=1   # nur zum Testen des Ausgabeformats
  if [ "$BUSY" = 1 ]; then
    { echo "   -- belastet: groesste Programme nach Speicher (PID %CPU RSS-MB Status Laufzeit-s Name):"
      ps -eo pid=,pcpu=,rss=,stat=,etimes=,args= --sort=-rss 2>/dev/null | head -6 | awk '{a=$6; for(i=7;i<=NF;i++) a=a" "$i; printf "      %s %s %d %s %s %s\n",$1,$2,$3/1024,$4,$5,substr(a,1,70)}'
      echo "   -- nach CPU:"
      ps -eo pid=,pcpu=,rss=,stat=,etimes=,args= --sort=-pcpu 2>/dev/null | head -4 | awk '{a=$6; for(i=7;i<=NF;i++) a=a" "$i; printf "      %s %s %d %s %s %s\n",$1,$2,$3/1024,$4,$5,substr(a,1,70)}'
      echo "   -- Programme im Plattenwarten-Zustand (D): $(ps -eo stat= | grep -c '^D')"
    } >> "$OUT"
  fi
  SZ=$(stat -c %s "$OUT" 2>/dev/null || echo 0)
  if [ "$SZ" -gt $((MAXMB*1048576)) ]; then mv -f "$OUT" "$OUT.alt"; header; fi
done
