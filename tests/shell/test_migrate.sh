#!/usr/bin/env bash
# Uebernahme einer alten pdf2mp3-Installation: Dienst entfernen, Daten und Einstellungen uebernehmen
source "$(dirname "$0")/lib.sh"
SCRIPT="$REPO/install-doc2audio.sh"
FUNC="$(sed -n '/^migrate_old_install() {/,/^}/p' "$SCRIPT")"
check '[ -n "$FUNC" ]' "Funktion migrate_old_install im Installer gefunden"

T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
LOG="$T/calls.log"
mk_old() {   # frische "alte Installation" in einem neuen Home anlegen
  rm -rf "$T/home" "$T/sd"; mkdir -p "$T/home/pdf2mp3" "$T/home/pdf2mp3-data/jobs" "$T/sd"
  echo 'print("alt")' > "$T/home/pdf2mp3/pdf2mp3.py"
  printf 'WEB_PASSWORD="geheim"\nPORT=8080\nOCR_JOBS=1\nTTS_ROOT=/opt/tts\nPDF2MP3_NICE=7\nPDF2MP3_DATA=%s/home/pdf2mp3-data\n' "$T" > "$T/home/pdf2mp3/webui.env"
  echo "Hoerbuch" > "$T/home/pdf2mp3-data/jobs/a.txt"
  echo "[Service]" > "$T/sd/pdf2mp3.service"
  : > "$LOG"
}
run() {   # run MIGRATE INSTANCE : Funktion mit Attrappen ausfuehren (eigener Prozess, damit "die" nur dort endet)
  ( export HOME="$T/home" SYSTEMD_DIR="$T/sd"; APP_DIR="$T/home/doc2audio"; MIGRATE="$1"; INSTANCE="${2:-}"
    say() { echo "== $*"; }; warn() { echo "WARN: $*"; }; die() { echo "DIE: $*"; exit 1; }
    sudo() { "$@"; }; systemctl() { echo "systemctl $*" >> "$LOG"; }
    eval "$FUNC"; migrate_old_install )
}

# 1) nichts Altes da
mk_old; rm -rf "$T/home/pdf2mp3" "$T/home/pdf2mp3-data" "$T/sd/pdf2mp3.service"
OUT="$(run yes)"
check '[ -z "$OUT" ] && [ ! -s "$LOG" ]' "ohne alte Installation passiert nichts"

# 2) alte Installation wird uebernommen
mk_old; OUT="$(run yes)"
check 'grep -q "systemctl stop pdf2mp3" "$LOG" && grep -q "systemctl disable pdf2mp3" "$LOG" && grep -q "daemon-reload" "$LOG"' "alter Dienst wird gestoppt, abgeschaltet und neu geladen"
check '[ ! -e "$T/sd/pdf2mp3.service" ]' "alte Dienstdatei entfernt"
check '[ "$(cat "$T/home/doc2audio-data/jobs/a.txt")" = "Hoerbuch" ] && [ ! -e "$T/home/pdf2mp3-data" ]' "Daten nach doc2audio-data verschoben"
E="$T/home/doc2audio/webui.env"
check 'grep -q "^WEB_PASSWORD=\"geheim\"" "$E" && grep -q "^PORT=8080" "$E"' "Passwort und Port uebernommen"
check 'grep -q "^DOC2AUDIO_NICE=7" "$E" && ! grep -q "PDF2MP3_" "$E"' "Variablen PDF2MP3_* heissen jetzt DOC2AUDIO_*"
check 'grep -q "^DOC2AUDIO_DATA=$T/home/doc2audio-data" "$E"' "Datenpfad in den Einstellungen zeigt auf den neuen Ordner"
check '[ "$(stat -c %a "$E")" = 600 ]' "Einstellungsdatei nur fuer den Besitzer lesbar"
check '[ -f "$T/home/pdf2mp3.alt/pdf2mp3.py" ] && [ ! -e "$T/home/pdf2mp3" ]' "alter Programmordner als pdf2mp3.alt gesichert, nichts geloescht"
check 'echo "$OUT" | grep -q "Uebernahme abgeschlossen"' "Abschlussmeldung"

# 3) zweiter Lauf: nichts mehr zu tun
: > "$LOG"; OUT2="$(run yes)"
check '[ -z "$OUT2" ] && [ ! -s "$LOG" ] && [ ! -e "$T/home/pdf2mp3.alt-"* ] 2>/dev/null' "zweiter Lauf aendert nichts mehr"

# 4) "nein" laesst alles unberuehrt
mk_old; OUT="$(run no)"
check '[ -f "$T/home/pdf2mp3/pdf2mp3.py" ] && [ -f "$T/sd/pdf2mp3.service" ] && [ -d "$T/home/pdf2mp3-data" ] && [ ! -s "$LOG" ]' "--keine-uebernahme: alles bleibt wie es war"

# 5) neuer Datenordner existiert schon: nichts wird ueberschrieben
mk_old; mkdir -p "$T/home/doc2audio-data"; echo neu > "$T/home/doc2audio-data/neu.txt"; OUT="$(run yes)"
check '[ -f "$T/home/pdf2mp3-data/jobs/a.txt" ] && [ -f "$T/home/doc2audio-data/neu.txt" ] && echo "$OUT" | grep -q "WARN"' "vorhandene neue Daten werden nicht ueberschrieben (Warnung)"

# 6) ohne Rueckfrage-Moeglichkeit: Hinweis statt Raten
mk_old; OUT="$(run ask </dev/null || true)"
check 'echo "$OUT" | grep -q "DIE: Nicht interaktiv" && [ -f "$T/home/pdf2mp3/pdf2mp3.py" ]' "nicht interaktiv: klare Meldung, nichts veraendert"

# 7) Zusatzinstallation (--instance) und schon vorhandene neue Installation werden nicht angefasst
mk_old; OUT="$(run yes demo)"
check '[ -f "$T/home/pdf2mp3/pdf2mp3.py" ] && [ ! -s "$LOG" ]' "mit --instance wird nichts uebernommen"
mk_old; mkdir -p "$T/home/doc2audio"; echo x > "$T/home/doc2audio/doc2audio.py"; OUT="$(run yes)"
check '[ -f "$T/home/pdf2mp3/pdf2mp3.py" ] && [ ! -s "$LOG" ]' "ist Doc2AudIO schon installiert, wird nichts uebernommen"

# 8) Pocket-Standard und Optionen im Installer
check 'grep -q "WITH_POCKET=1; VOICES_ONLY=0" "$SCRIPT"' "Pocket TTS ist Standard"
check 'grep -q -- "--ohne-pocket|--without-pocket) WITH_POCKET=0" "$SCRIPT" && grep -q -- "--with-pocket) WITH_POCKET=1" "$SCRIPT"' "--ohne-pocket schaltet aus, --with-pocket bleibt als Abkuerzung"
check 'grep -q "args+=(--ohne-pocket)" "$SCRIPT"' "--ohne-pocket wird an das Teilskript weitergegeben"
finish
