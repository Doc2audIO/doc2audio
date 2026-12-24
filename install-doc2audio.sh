#!/usr/bin/env bash
#
# install-doc2audio.sh (Version 0.0.17, MIT-Lizenz) - richtet Doc2AudIO (Piper, Pocket TTS + Weboberflaeche) auf einem
# Raspberry Pi (Raspberry Pi OS / Debian) oder Linux-PC komplett ein, inklusive der systemweiten
# Sprachausgabe-Umgebung /opt/tts (Piper, Edge, Azure, Google, optional Coqui und Hugging Face)
# und dem Befehl "tts".
#
# Benutzung (als normaler Benutzer, NICHT als root):
#   1. doc2audio.py, webui.py und dieses Skript in denselben Ordner legen
#   2. bash install-doc2audio.sh
#
# Das Skript kann gefahrlos erneut ausgefuehrt werden (z. B. zum Aktualisieren
# der beiden Python-Dateien). Ein laufender Auftrag wird dabei abgebrochen.
#
# Optionen:
#   --with-coqui     zusaetzlich Coqui-Stimmen (offline, schwer: PyTorch, mehrere GB)
#   --with-hf        zusaetzlich Hugging-Face-Modelle (offline, schwer)
#   --ohne-pocket    Kyutai Pocket TTS NICHT installieren (spart mehrere GB). Standard ist: Pocket TTS wird mit
#                    installiert (offline, CPU, eigene Umgebung; Modell und Stimmen werden von den offiziellen
#                    Quellen geladen). --with-pocket bleibt als Abkuerzung ohne Wirkung erhalten.
#   --uebernehmen    Daten und Einstellungen einer alten pdf2mp3-Installation ohne Rueckfrage uebernehmen
#   --keine-uebernahme  eine alte pdf2mp3-Installation unberuehrt lassen
#   --all            beides
#   --no-tts         ohne /opt/tts: nur Piper (schlanke Installation)
#   --voices-only    nur Stimmen nachinstallieren, ohne alles andere
#   --tts-root PFAD  anderer Ordner statt /opt/tts
#   --instance NAME  PARALLELE Installation neben einer bestehenden: eigener Ordner (~/doc2audio-NAME),
#                    eigener Dienst (doc2audio-NAME), eigener Datenordner (~/doc2audio-data-NAME) und
#                    ein ANDERER PORT (ab 8081, der naechste freie). Die bisherige Installation
#                    bleibt unveraendert. Stimmen (/opt/tts) werden gemeinsam genutzt.
#   --no-swap        Auslagerungsspeicher (Swap) gar nicht anfassen (auch SWAP_MB=0)
#   --uninstall      Doc2AudIO wieder restlos entfernen (startet uninstall-doc2audio.sh; weitere Optionen werden
#                    weitergereicht, z. B. --dry-run, --keep-data, --instance NAME)
#   --update         bestehende Installation ohne Rueckfrage aktualisieren (ersetzt die alte Version)
#   --international  Stimmen ALLER Sprachen der offiziellen Piper-Sammlung (Qualitaet medium) und
#                    passende Tesseract-Sprachpakete fuer Scans; braucht viel Speicher (vorher wird
#                    die Groesse angezeigt). Einzelne Sprachen geht auch spaeter in der Weboberflaeche.
#
# Umgebungsvariablen (vor dem Befehl setzen):
#   WEB_PASSWORD=geheim   ohne Passwortabfrage
#   ONLINE_JOBS=3         wie viele Auftraege mit Online-Stimme gleichzeitig laufen (Standard 2, max. 8)
#   CPU_PROTECT=1         Schutz vor Ueberlastung einschalten (niedrige Prioritaet, ein Kern frei, Sperrdatei
#                         zwischen Installationen, Dienst-Grenzen CPUQuota/CPUWeight/IOWeight/OOMScoreAdjust).
#                         Standard: AUS (Verhalten wie bis Version 1.9.4); sinnvoll, wenn nebenher andere
#                         Dienste laufen
#   CPU_LIMIT=300         Obergrenze fuer die CPU-Nutzung des Dienstes in Prozent EINES Kerns (300 = drei
#                         Kerne). Standard: alle Kerne ausser einem; CPU_LIMIT=0 = keine Grenze
#   MEM_LIMIT=600M        Obergrenze fuer den Arbeitsspeicher des Dienstes (Standard: keine)
#   RESERVED_CORES=2      so viele Kerne bleiben fuer Weboberflaeche und andere Dienste frei (Standard 1)
#   SWAP_MB=4096          gewuenschte Swap-Groesse in MB (Standard 2048; wird nur vergroessert, nie
#                         verkleinert; nur Raspberry Pi OS/dphys-swapfile mit < 3 GB RAM)
#   PORT=8090             anderer Port (Standard: 8080; bei --instance: der naechste freie ab 8081)
#   LANGS="de en fr"      Sprachen der Stimmen (Standard: de; "all" = alle, sehr gross); es werden
#                         auch die passenden Tesseract-Sprachpakete fuer Scans installiert
#   QUALITY="medium high" Qualitaetsstufen der Piper-Stimmen (Standard: low medium high)
#   VOICES="de_DE-thorsten-medium"   genau diese Piper-Stimme(n) statt der Auswahl
#   YES=1                 Rueckfragen (z. B. grosser Download) automatisch bejahen
#   OCR_JOBS=4            parallele OCR-Prozesse (Standard: 1 bei unter 6 GB RAM, 2 bei 6-12 GB, sonst bis 4)
#   PARALLEL=1            mehrere Auftraege gleichzeitig erlauben (Standard: aus; nur fuer schnelle Rechner
#                         mit viel RAM; laesst sich auch in der Weboberflaeche umschalten)
#   EXTRA_FORMATS=1       zusaetzlich Calibre + Pandoc (MOBI/AZW3/RTF/LIT; gross, ca. 500 MB)
#
# Beispiel: weitere Sprachen spaeter nachholen
#   LANGS="en fr" bash install-doc2audio.sh --voices-only

set -euo pipefail

APP_DIR="$HOME/doc2audio"
VENV="$HOME/piper-env"
TTS_ROOT="${TTS_ROOT:-/opt/tts}"
WITH_TTS=1; WITH_COQUI=0; WITH_HF=0; WITH_POCKET=1; VOICES_ONLY=0; INTERNATIONAL=0; MIGRATE=ask
INSTANCE=""; DO_UPDATE=0; NO_SWAP=0; SERVICE="doc2audio"; DATA_DIR=""; PORT_FROM_USER="${PORT:-}"
VOICE_DIR=""   # wird nach dem Lesen der Optionen gesetzt
PORT="${PORT:-8080}"
VOICES="${VOICES:-}"
VOICE_LANGS="${LANGS:-de}"
QUALITIES="${QUALITY:-low medium high}"
# Notfall-Auswahl, falls die Stimmenliste nicht abgerufen werden kann
FALLBACK_VOICES="de_DE-thorsten-high de_DE-thorsten-medium de_DE-ramona-low de_DE-kerstin-low"
VOICES_URL="https://huggingface.co/rhasspy/piper-voices/resolve/main/voices.json"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT_VERSION="0.0.17"
# Skript und Programmdateien muessen zusammenpassen (alle aus demselben ZIP), sonst entstehen Fehler
for _f in doc2audio.py webui.py; do
  [ -f "$SRC/$_f" ] || { echo "Fehler: $_f fehlt neben dem Skript ($SRC). Bitte den ganzen Inhalt des ZIPs in einen Ordner entpacken." >&2; exit 1; }
done
PY_V="$(grep -m1 '^__version__' "$SRC/doc2audio.py" | sed 's/.*"\(.*\)".*/\1/')"
WEB_V="$(grep -m1 '^WEBUI_VERSION' "$SRC/webui.py" | sed 's/.*"\(.*\)".*/\1/')"
if [ "$SCRIPT_VERSION" != "$PY_V" ] || [ "$PY_V" != "$WEB_V" ]; then
  echo "Fehler: Die Dateien passen nicht zusammen (aus verschiedenen ZIP-Versionen):" >&2
  echo "  install-doc2audio.sh = $SCRIPT_VERSION, doc2audio.py = ${PY_V:-?}, webui.py = ${WEB_V:-?}" >&2
  echo "Bitte alle Dateien aus demselben ZIP in einen Ordner legen (alte Kopien loeschen oder ueberschreiben)." >&2
  exit 1
fi
USER_NAME="$(id -un)"
export TTS_RUN_USER="$USER_NAME"   # fuer das TTS-Teilskript (laeuft als root): Eigentuemer der Stimmen-Speicher

say()  { printf '\n\033[1m== %s\033[0m\n' "$*"; }
warn() { printf '\033[33mHinweis: %s\033[0m\n' "$*"; }
die()  { printf '\033[31mFehler: %s\033[0m\n' "$*" >&2; exit 1; }

# ------------------------------------------- Eingebettetes TTS-Installationsskript
# Das Skript "install-tts.sh" (systemweite Sprachausgabe unter /opt/tts mit dem Befehl "tts")
# steckt hier eingebettet, damit nur eine Datei noetig ist.
write_tts_installer() {
cat > "$1" <<'INSTALL_TTS_EMBEDDED_EOF'
#!/usr/bin/env bash
# =============================================================================
#  install-tts.sh  –  Systemweite Text-to-Speech-Umgebung unter /opt/tts
# =============================================================================
#  Zielsysteme: Linux Mint (Ubuntu/Debian-Basis) und Raspberry Pi 3 (Pi OS /
#  Debian, 32- oder 64-Bit).
#
#  Backends:
#    piper   Offline, schnell, sehr gute Qualität   (läuft auch auf dem Pi 3)
#    edge    Microsoft-Neural-Stimmen via edge-tts   (online, kostenlos, kein Key)
#    azure   Offizielle Azure Speech API             (online, braucht Key)
#    gtts    Google Translate TTS                    (online, eine Stimme/Sprache)
#    coqui   Coqui-TTS-Modelle                       (offline, schwer, opt-in)
#    hf      Hugging-Face-Modelle (MMS/VITS)         (offline, schwer, opt-in)
#
#  Wichtig zu wissen:
#    * Azure und Google TTS sind Cloud-Dienste – es gibt keine Stimm-Dateien zum
#      Herunterladen. "Installieren" heißt hier: Client einrichten (Azure: Key).
#    * Coqui + Hugging Face brauchen PyTorch (mehrere GB Platz, viel RAM).
#      Auf dem Pi 3 (1 GB RAM) NICHT empfohlen -> dort Piper + edge nutzen.
#    * "tts_models/en/ljspeech/v3" existiert bei Coqui nicht. Echte Modelle
#      siehst du mit:  /opt/tts/venv-ml/bin/python -m TTS.bin.synthesize --list_models
#      (nach der Installation mit --with-coqui).
#
#  Aufruf:
#    sudo ./install-tts.sh                  # Basis: Piper + edge + gTTS + Azure-Client
#    sudo ./install-tts.sh --with-coqui     # zusätzlich Coqui
#    sudo ./install-tts.sh --with-hf        # zusätzlich Hugging Face
#    sudo ./install-tts.sh --all            # alles
#    sudo ./install-tts.sh --root /pfad     # anderer Zielordner
#
#  Stimmen hinzufügen / ändern:
#    1. /opt/tts/config/voices.conf bearbeiten (Listen PIPER_VOICES usw.)
#    2. Skript erneut starten (bereits vorhandene Dateien werden übersprungen)
#    Oder einzelne Piper-Stimme direkt:  sudo tts add-piper de_DE-karlsson-low
#
#  Nutzung danach:
#    tts test "Hallo, Welt!"
#    tts say -b piper -v de_DE-thorsten-high "Guten Tag"
#    tts say -b edge  -v de-DE-ConradNeural -o datei.mp3 "Hallo"
#    echo "Text per Pipe" | tts say
#    tts list | tts doctor | tts test --all
# =============================================================================

set -Eeuo pipefail

# ------------------------------- Einstellungen -------------------------------
TTS_ROOT="${TTS_ROOT:-/opt/tts}"
PIPER_VERSION="2023.11.14-2"          # Release von github.com/rhasspy/piper
WITH_COQUI=0
WITH_HF=0
WITH_POCKET=1
SCRIPT_PATH="$(readlink -f "$0")"

# ------------------------------- Ausgabe-Helfer ------------------------------
if [ -t 1 ]; then C_R=$'\e[31m'; C_G=$'\e[32m'; C_Y=$'\e[33m'; C_B=$'\e[34m'; C_0=$'\e[0m'
else C_R=""; C_G=""; C_Y=""; C_B=""; C_0=""; fi
info() { echo "${C_B}[INFO]${C_0} $*"; }
ok()   { echo "${C_G}[ OK ]${C_0} $*"; }
warn() { echo "${C_Y}[WARN]${C_0} $*" >&2; }
err()  { echo "${C_R}[FEHLER]${C_0} $*" >&2; }
die()  { err "$*"; exit 1; }

on_error() {
  local code=$? line=$1
  err "Unerwarteter Abbruch in Zeile $line (Exit-Code $code)."
  err "Das Skript kann gefahrlos erneut gestartet werden; Fertiges wird übersprungen."
  exit "$code"
}
trap 'on_error $LINENO' ERR

# "must": Befehl ausführen, bei Fehler verständliche Meldung und return 1.
# (Nötig, weil set -e in Funktionen innerhalb von "||" nicht greift.)
must() { "$@" || { err "Befehl fehlgeschlagen: $*"; return 1; }; }

usage() { sed -n '2,40p' "$SCRIPT_PATH" | sed 's/^# \{0,1\}//'; exit 0; }

# --------------------------------- Argumente ---------------------------------
while [ $# -gt 0 ]; do
  case "$1" in
    --with-coqui) WITH_COQUI=1 ;;
    --with-hf)    WITH_HF=1 ;;
    --with-pocket) WITH_POCKET=1 ;;                       # Standard, nur noch als Abkuerzung
    --ohne-pocket|--without-pocket) WITH_POCKET=0 ;;
    --all)        WITH_COQUI=1; WITH_HF=1 ;;
    --root)       [ -n "${2:-}" ] || die "--root braucht einen Pfad"; TTS_ROOT="$2"; shift ;;
    -h|--help)    usage ;;
    *)            die "Unbekannte Option: $1 (siehe --help)" ;;
  esac
  shift
done

# ------------------------------ Root / Vorprüfung ----------------------------
if [ "${EUID:-$(id -u)}" -ne 0 ]; then
  command -v sudo >/dev/null 2>&1 || die "Bitte als root ausführen (sudo fehlt)."
  info "Starte neu mit sudo ..."
  exec sudo -E bash "$SCRIPT_PATH" "$@"
fi

command -v apt-get >/dev/null 2>&1 || die "Nur apt-basierte Systeme (Mint/Ubuntu/Debian/Pi OS) werden unterstützt."

ARCH="$(uname -m)"
case "$ARCH" in
  x86_64|aarch64|armv7l) ;;
  *) die "Nicht unterstützte Architektur: $ARCH" ;;
esac

VENV="$TTS_ROOT/venv"          # leichte Python-Umgebung (edge-tts, gTTS)
MLVENV="$TTS_ROOT/venv-ml"     # schwere Umgebung (PyTorch, Coqui, Hugging Face)
CONF="$TTS_ROOT/config/voices.conf"

mkdir -p "$TTS_ROOT"/{bin,config,cache,voices/piper,voices/coqui,voices/hf}
LOG="$TTS_ROOT/install.log"
exec > >(tee -a "$LOG") 2>&1
info "Installation nach $TTS_ROOT (Arch: $ARCH) – Log: $LOG"

FREE_MB=$(df -Pm "$TTS_ROOT" | awk 'NR==2{print $4}')
[ "${FREE_MB:-0}" -ge 1500 ] || die "Zu wenig Speicherplatz in $TTS_ROOT (${FREE_MB} MB frei, mind. 1500 MB)."

if [ "$ARCH" != "x86_64" ] && { [ "$WITH_COQUI" = 1 ] || [ "$WITH_HF" = 1 ]; }; then
  RAM_MB=$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)
  if [ "$RAM_MB" -lt 3000 ]; then
    warn "Nur ${RAM_MB} MB RAM: Coqui/Hugging Face laufen hier kaum oder gar nicht (Pi 3)."
    warn "Überspringe die schweren Module. Piper + edge sind auf dem Pi die bessere Wahl."
    WITH_COQUI=0; WITH_HF=0
  fi
fi

# --------------------------- Download-Hilfsfunktion --------------------------
download() {  # download URL ZIEL  – atomar (erst .part, dann umbenennen)
  local url=$1 dest=$2 tmp="$2.part"
  [ -s "$dest" ] && return 0
  wget -q --show-progress --tries=3 --timeout=30 -O "$tmp" "$url" || {
    rm -f "$tmp"; err "Download fehlgeschlagen: $url"; return 1; }
  mv "$tmp" "$dest"
}

# ------------------------------ Standard-Konfig ------------------------------
# Wird nur angelegt, wenn nicht vorhanden -> deine Änderungen bleiben erhalten.
write_default_conf() {
  [ -f "$CONF" ] && return 0
  cat > "$CONF" <<'CONF_EOF'
# /opt/tts/config/voices.conf – hier Stimmen ergänzen, dann install-tts.sh erneut starten.
DEFAULT_BACKEND="piper"
DEFAULT_VOICE_piper="de_DE-thorsten-high"
DEFAULT_VOICE_edge="de-DE-KatjaNeural"
DEFAULT_VOICE_azure="de-DE-KatjaNeural"
DEFAULT_VOICE_gtts="de"
DEFAULT_VOICE_coqui="tts_models/de/thorsten/vits"
DEFAULT_VOICE_hf="facebook/mms-tts-deu"

# Piper-Stimmen (Format: sprache_REGION-name-qualität, Liste: huggingface.co/rhasspy/piper-voices)
PIPER_VOICES=(
  de_DE-thorsten-high
  de_DE-thorsten-medium
)

# Nur Info-Listen (Cloud-Stimmen werden nicht heruntergeladen)
EDGE_VOICES=(de-DE-KatjaNeural de-DE-ConradNeural en-US-JennyNeural en-US-GuyNeural)
AZURE_VOICES=(de-DE-KatjaNeural de-DE-ConradNeural en-US-JennyNeural en-US-AriaNeural)
GTTS_LANGS=(de en en-GB)

# Coqui-Modelle (werden bei --with-coqui vorab geladen)
COQUI_MODELS=(
  tts_models/de/thorsten/vits
  tts_models/en/ljspeech/vits
)

# Pocket-TTS-Sprachmodelle (bei --with-pocket; je Sprache ein Modell, Stimmen werden mitgeladen)
POCKET_LANGS=(german)

# Hugging-Face-Modelle (bei --with-hf; MMS-Lizenz: CC-BY-NC, nur nicht-kommerziell!)
HF_MODELS=(
  facebook/mms-tts-deu
  facebook/mms-tts-eng
)
CONF_EOF
  ok "Konfiguration angelegt: $CONF"
}

# ================================== MODULE ===================================

# --- 1) Systempakete ---------------------------------------------------------
mod_deps() {
  info "Installiere Systempakete ..."
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -y || warn "apt-get update meldete Fehler (defektes Fremd-Repository?); es wird mit den vorhandenen Paketlisten weitergemacht."
  must apt-get install -y python3 python3-pip python3-venv ffmpeg wget curl \
       ca-certificates alsa-utils sox libsndfile1 espeak-ng jq
}

# --- 2) Python-Umgebung für leichte Backends ---------------------------------
mod_python() {
  info "Richte Python-venv ein ($VENV) ..."
  [ -x "$VENV/bin/python" ] || must python3 -m venv "$VENV"
  must "$VENV/bin/pip" install --quiet --upgrade pip
  must "$VENV/bin/pip" install --quiet edge-tts gTTS
  # Liste aller Microsoft-Stimmen der gewuenschten Sprachen fuer die Weboberflaeche merken (online, optional)
  "$VENV/bin/python" - "$TTS_ROOT/cache/edge-voices.json" "${LANGS:-de}" <<'PY' \
    || warn "Stimmenliste von Microsoft konnte nicht geladen werden (Internet?). Die Standardliste wird benutzt."
import asyncio, json, sys
import edge_tts
out, langs = sys.argv[1], sys.argv[2].split()
voices = asyncio.run(edge_tts.list_voices())
sel = [{"ShortName": v["ShortName"], "Locale": v["Locale"], "Gender": v.get("Gender", "")}
       for v in voices if "all" in langs or v["Locale"].split("-")[0] in langs]
json.dump(sel, open(out, "w", encoding="utf-8"), ensure_ascii=False)
print(len(sel), "Microsoft-Stimmen gemerkt")
PY
}

# --- 3) Piper (Programm + Stimmen) -------------------------------------------
piper_voice_url() {  # de_DE-thorsten-high -> URL ohne Endung
  local v=$1 locale rest name quality lang
  locale=${v%%-*}; rest=${v#*-}; name=${rest%-*}; quality=${rest##*-}; lang=${locale%%_*}
  echo "https://huggingface.co/rhasspy/piper-voices/resolve/main/$lang/$locale/$name/$quality/$v"
}

install_piper_voice() {
  local v=$1 base dir="$TTS_ROOT/voices/piper"
  base=$(piper_voice_url "$v")
  download "$base.onnx"      "$dir/$v.onnx"      || return 1
  download "$base.onnx.json" "$dir/$v.onnx.json" || return 1
}

mod_piper() {
  local a
  case "$ARCH" in x86_64) a=x86_64 ;; aarch64) a=aarch64 ;; armv7l) a=armv7l ;; esac
  if [ ! -x "$TTS_ROOT/piper/piper" ]; then
    info "Lade Piper $PIPER_VERSION ($a) ..."
    local tgz="$TTS_ROOT/cache/piper_$a.tar.gz"
    download "https://github.com/rhasspy/piper/releases/download/$PIPER_VERSION/piper_linux_$a.tar.gz" "$tgz" || return 1
    rm -rf "$TTS_ROOT/piper"
    must tar -xzf "$tgz" -C "$TTS_ROOT"
  fi
  [ -x "$TTS_ROOT/piper/piper" ] || { err "Piper-Binary fehlt nach dem Entpacken."; return 1; }

  local v failed=0 total=0
  # shellcheck disable=SC1090
  source "$CONF"
  for v in "${PIPER_VOICES[@]}"; do
    total=$((total+1))
    info "Piper-Stimme: $v"
    install_piper_voice "$v" || { warn "Stimme $v übersprungen."; failed=$((failed+1)); }
  done
  [ "$failed" -lt "$total" ] || { err "Keine Piper-Stimme konnte geladen werden."; return 1; }
  [ "$failed" -eq 0 ] || warn "$failed von $total Piper-Stimmen fehlgeschlagen."
}

# --- 4) Azure: nur Client-Konfiguration --------------------------------------
mod_azure() {
  local f="$TTS_ROOT/config/azure.env"
  if [ ! -f "$f" ]; then
    cat > "$f" <<'AZ_EOF'
# Azure Speech: Ressource im Azure-Portal anlegen (Free-Tier F0 verfügbar),
# dann Key + Region eintragen. Pro Benutzer geht auch ~/.config/tts/azure.env
AZURE_SPEECH_KEY=""
AZURE_SPEECH_REGION="germanywestcentral"
AZ_EOF
    chmod 600 "$f"
  fi
  ok "Azure-Client bereit. Key eintragen in: $f (oder ~/.config/tts/azure.env)"
}

# --- 5) Schwere ML-Umgebung (Coqui + Hugging Face) ---------------------------
mod_ml_env() {
  [ -x "$MLVENV/bin/python" ] || must python3 -m venv "$MLVENV"
  must "$MLVENV/bin/pip" install --quiet --upgrade pip
  info "Installiere PyTorch (CPU) – das dauert und braucht mehrere GB ..."
  # CPU-Index auch auf ARM: das PyPI-Paket fuer aarch64 zieht sonst grosse, hier nutzlose NVIDIA-CUDA-Bibliotheken
  if ! "$MLVENV/bin/pip" install --quiet --retries 10 --timeout 120 torch torchaudio \
        --index-url https://download.pytorch.org/whl/cpu; then
    warn "PyTorch-CPU-Pakete nicht erhaltbar. Ausweichversion von PyPI (auf ARM mit grossen CUDA-Zusatzpaketen) ..."
    must "$MLVENV/bin/pip" install --quiet --retries 10 --timeout 120 torch torchaudio
  fi
  must "$MLVENV/bin/pip" install --quiet coqui-tts transformers scipy soundfile huggingface_hub
}

mod_coqui() {
  local m
  # shellcheck disable=SC1090
  source "$CONF"
  for m in "${COQUI_MODELS[@]}"; do
    info "Coqui-Modell: $m"
    TTS_HOME="$TTS_ROOT/voices/coqui" "$MLVENV/bin/python" - "$m" <<'PY' \
      || { warn "Modell $m konnte nicht geladen werden."; continue; }
import sys
from TTS.api import TTS
TTS(model_name=sys.argv[1])
PY
  done
}

mod_hf() {
  local m
  # shellcheck disable=SC1090
  source "$CONF"
  for m in "${HF_MODELS[@]}"; do
    info "Hugging-Face-Modell: $m"
    HF_HOME="$TTS_ROOT/voices/hf" "$MLVENV/bin/python" - "$m" <<'PY' \
      || { warn "Modell $m konnte nicht geladen werden."; continue; }
import sys
from huggingface_hub import snapshot_download
snapshot_download(sys.argv[1])
PY
  done
}

# --- 5b) Pocket TTS (Kyutai): eigene, schlanke Umgebung ------------------------
mod_pocket() {
  local pv="$TTS_ROOT/venv-pocket" l pocket_failed=0
  case "${ARCH:-$(uname -m)}" in
    x86_64|aarch64|arm64) ;;
    *) warn "Pocket TTS braucht ein 64-Bit-System (hier: ${ARCH:-$(uname -m)}) und wird uebersprungen. Piper laeuft weiter."; return 0 ;;
  esac
  if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    warn "Pocket TTS braucht Python 3.10 oder neuer (hier: $(python3 -V 2>&1)) und wird uebersprungen. Piper laeuft weiter."
    return 0
  fi
  # Getestete Paketversionen (gleicher Inhalt wie constraints-pocket.txt im Projekt)
  local cons="$TTS_ROOT/pocket-constraints.txt"
  cat > "$cons" <<'POCKET_CONSTRAINTS_EOF'
# Getestete Versionen fuer Pocket TTS (Stand 2026-12, Python 3.13, aarch64). Festgelegt sind nur die
# empfindlichen Pakete; alles Uebrige waehlt pip passend dazu. Aenderungen nur nach einem Test.
pocket-tts==4.0.1
tokenizers==0.23.3
torch==2.15.0
huggingface_hub==2.7.0
sentencepiece==0.2.3
numpy<3
POCKET_CONSTRAINTS_EOF
  # Eine halb fertige oder fremde Umgebung (z. B. von einem abgebrochenen Versuch) wird neu angelegt
  if [ -x "$pv/bin/python" ] && ! "$pv/bin/python" -c "import torch, numpy, pocket_tts" 2>/dev/null; then
    warn "Die vorhandene Pocket-Umgebung ist unvollstaendig und wird neu angelegt."
    rm -rf "$pv"
  fi
  [ -x "$pv/bin/python" ] || must python3 -m venv "$pv"
  # Grosse Pakete (PyTorch) brechen bei schwachem Netz oder WLAN oft mitten im Download ab: mehrere Anlaeufe
  pip_retry() {
    local n extra=()
    "$pv/bin/pip" install --help 2>/dev/null | grep -q -- '--resume-retries' && extra=(--resume-retries 20)
    for n in 1 2 3; do
      "$pv/bin/pip" install --quiet --retries 10 --timeout 120 "${extra[@]}" "$@" && return 0
      warn "pip-Download fehlgeschlagen (Versuch $n von 3). Neuer Versuch in 10 Sekunden ..."
      sleep 10
    done
    return 1
  }
  must pip_retry --upgrade pip
  info "Installiere PyTorch (CPU) und Pocket TTS - das sind mehrere hundert MB, bitte Geduld ..."
  # Wichtig: Immer den CPU-Index verwenden, auch auf ARM (Raspberry Pi). Das normale PyPI-Paket fuer aarch64
  # zieht sonst mehrere hundert MB NVIDIA-CUDA-Bibliotheken (nvidia-cublas ...), die ohne NVIDIA-Grafikkarte
  # nutzlos sind und auf schwachem Netz oft den Download abbrechen lassen.
  if ! pip_retry -c "$cons" torch --index-url https://download.pytorch.org/whl/cpu; then
    warn "Getestete PyTorch-Version nicht erhaeltlich (andere Python-Version?). Es wird die neueste CPU-Version genommen ..."
    if ! pip_retry torch --index-url https://download.pytorch.org/whl/cpu; then
      warn "PyTorch-CPU-Paket nicht erhaltbar. Ausweichversion von PyPI (auf ARM mit grossen CUDA-Zusatzpaketen) ..."
      must pip_retry torch
    fi
  fi
  # "tokenizers<1": Version 1.0 hat die Funktion get_vocab_size entfernt, die Pocket TTS 4.0.1 aufruft
  # ("AttributeError ... get_vocab_size"). Gilt auch bei einer schon vorhandenen Umgebung (stuft zurueck).
  if ! pip_retry -c "$cons" pocket-tts; then
    warn "Getestete Paketversionen nicht erhaeltlich. Es werden neuere genommen (kann instabil sein)."
    must pip_retry pocket-tts "tokenizers>=0.21,<1"
  fi
  if ! "$pv/bin/python" -c "import torch, numpy, pocket_tts" 2>/dev/null; then
    err "Pocket TTS ist nach der Installation nicht importierbar. Details im Log: $LOG"
    "$pv/bin/python" -c "import torch, numpy, pocket_tts" 2>&1 | tail -5 || true
    return 1
  fi
  # shellcheck disable=SC1090
  source "$CONF"
  for l in "${POCKET_LANGS[@]:-german}"; do
    info "Pocket-TTS-Sprachmodell und Stimme laden: $l"
    HF_HOME="$TTS_ROOT/voices/pocket" HF_HUB_DISABLE_TELEMETRY=1 "$pv/bin/python" - "$l" <<'PY' \
      || { err "Pocket-TTS-Sprachmodell '$l' konnte nicht geladen werden (Meldung siehe oben). Pocket TTS ist NICHT einsatzbereit."; pocket_failed=1; continue; }
import sys
from pocket_tts import TTSModel
m = TTSModel.load_model(language=sys.argv[1])
# alle Stimmen der Kyutai-Demoseite vorab laden, damit spaeter kein Internet noetig ist
# (Liste wie POCKET_VOICES in doc2audio.py)
voices = ["jane", "alba", "bill_boerst", "caro_davy", "peter_yearsley", "stuart_bell", "anna", "azelma",
          "charles", "eponine", "eve", "fantine", "george", "mary", "michael", "paul", "vera", "jean",
          "daan", "estelle", "giovanni", "juergen", "lola", "rafael"]
missing = []
for v in voices:
    try:
        m.get_state_for_audio_prompt(v)
    except Exception as e:
        missing.append(v + " (" + str(e)[:60] + ")")
print("Stimmen geladen:", len(voices) - len(missing), "von", len(voices))
if missing:
    print("Nicht geladen:", ", ".join(missing))
PY
  done
  # Der Dienst laeuft als normaler Benutzer: Zwischenspeicher (Hugging-Face-Cache) muss ihm gehoeren,
  # sonst scheitern spaetere Nachladungen mit "Permission denied"
  local run_user="${TTS_RUN_USER:-${SUDO_USER:-}}"
  if [ -n "$run_user" ] && [ "$run_user" != "root" ]; then
    chown -R "$run_user": "$TTS_ROOT/voices/pocket" \
      || warn "Stimmen-Speicher konnte nicht an '$run_user' uebergeben werden. Reparatur: sudo chown -R $run_user: $TTS_ROOT/voices/pocket"
  else
    warn "Benutzer des Dienstes nicht ermittelbar. Falls Hoerproben mit 'Keine Schreibrechte' scheitern: sudo chown -R BENUTZER: $TTS_ROOT/voices/pocket"
  fi
  [ "$pocket_failed" = 0 ] || return 1
}

# --- 6) Wrapper-Befehl "tts" -------------------------------------------------
mod_wrapper() {
  local w="$TTS_ROOT/bin/tts"
  cat > "$w" <<'WRAPPER_EOF'
#!/usr/bin/env bash
# tts – Wrapper für alle installierten TTS-Backends (erzeugt von install-tts.sh)
set -uo pipefail
ROOT="__TTS_ROOT__"
VENV="$ROOT/venv"; MLVENV="$ROOT/venv-ml"
# shellcheck disable=SC1090
[ -f "$ROOT/config/voices.conf" ] && source "$ROOT/config/voices.conf"
BACKENDS=(piper edge azure gtts coqui hf)

die() { echo "tts: Fehler: $*" >&2; exit 1; }

usage() { cat <<'EOF'
Benutzung:
  tts test ["Text"] [-b BACKEND] [-v STIMME]   Stimme testen (Standard: Piper)
  tts test --all                               alle verfügbaren Backends testen
  tts say  [-b B] [-v S] [-o datei.wav|mp3] ["Text" | - ]   sprechen/speichern
  tts list                                     Stimmen anzeigen
  tts doctor                                   Installation prüfen
  tts add-piper STIMME                         Piper-Stimme nachladen (sudo)
Backends: piper edge azure gtts coqui hf
EOF
}

play_file() {
  if   command -v ffplay >/dev/null 2>&1; then ffplay -nodisp -autoexit -loglevel quiet "$1"
  elif command -v paplay >/dev/null 2>&1; then paplay "$1"
  elif command -v aplay  >/dev/null 2>&1; then aplay -q "$1"
  else die "Kein Abspielprogramm gefunden (ffplay/paplay/aplay). Nutze -o datei.wav."; fi
}

to_wav() { ffmpeg -y -loglevel error -i "$1" "$2"; }

# ---------------------------- Backends: text voice out.wav -------------------
synth_piper() {
  local m="$ROOT/voices/piper/$2.onnx"
  [ -f "$m" ] || { echo "Piper-Stimme '$2' nicht installiert. Nachladen: sudo tts add-piper $2" >&2; return 1; }
  [ -x "$ROOT/piper/piper" ] || { echo "Piper-Programm fehlt." >&2; return 1; }
  printf '%s' "$1" | "$ROOT/piper/piper" --model "$m" --output_file "$3" >/dev/null 2>&1
}

synth_edge() {
  [ -x "$VENV/bin/edge-tts" ] || { echo "edge-tts nicht installiert." >&2; return 1; }
  local mp3; mp3=$(mktemp --suffix=.mp3)
  "$VENV/bin/edge-tts" --voice "$2" --text="$1" --write-media "$mp3" >/dev/null 2>&1 \
    || { rm -f "$mp3"; echo "edge-tts fehlgeschlagen (Internet? Stimmenname richtig?)." >&2; return 1; }
  to_wav "$mp3" "$3"; local rc=$?; rm -f "$mp3"; return $rc
}

synth_gtts() {
  [ -x "$VENV/bin/python" ] || { echo "gTTS nicht installiert." >&2; return 1; }
  local mp3; mp3=$(mktemp --suffix=.mp3)
  "$VENV/bin/python" - "$1" "$2" "$mp3" <<'PY' || { rm -f "$mp3"; echo "gTTS fehlgeschlagen (Internet?)." >&2; return 1; }
import sys
from gtts import gTTS
text, lang, out = sys.argv[1:4]
tld = "com"
if "-" in lang:
    lang, region = lang.split("-", 1)
    tld = {"US": "com", "GB": "co.uk", "AU": "com.au", "CA": "ca", "IN": "co.in"}.get(region.upper(), "com")
gTTS(text=text, lang=lang.lower(), tld=tld).save(out)
PY
  to_wav "$mp3" "$3"; local rc=$?; rm -f "$mp3"; return $rc
}

synth_azure() {
  # shellcheck disable=SC1090
  if   [ -f "$HOME/.config/tts/azure.env" ]; then source "$HOME/.config/tts/azure.env"
  elif [ -r "$ROOT/config/azure.env" ];      then source "$ROOT/config/azure.env"; fi
  if [ -z "${AZURE_SPEECH_KEY:-}" ] || [ -z "${AZURE_SPEECH_REGION:-}" ]; then
    echo "Azure-Key fehlt. Eintragen in ~/.config/tts/azure.env (AZURE_SPEECH_KEY, AZURE_SPEECH_REGION)." >&2
    return 1
  fi
  local a b _r locale esc ssml
  IFS=- read -r a b _r <<<"$2"; locale="$a-$b"
  esc=$(printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g')
  ssml="<speak version=\"1.0\" xml:lang=\"$locale\"><voice name=\"$2\">$esc</voice></speak>"
  curl -fsS -X POST "https://$AZURE_SPEECH_REGION.tts.speech.microsoft.com/cognitiveservices/v1" \
    -H "Ocp-Apim-Subscription-Key: $AZURE_SPEECH_KEY" \
    -H "Content-Type: application/ssml+xml" \
    -H "X-Microsoft-OutputFormat: riff-24khz-16bit-mono-pcm" \
    -H "User-Agent: tts-wrapper" \
    --data "$ssml" -o "$3" || { echo "Azure-Anfrage fehlgeschlagen (Key/Region/Stimme prüfen)." >&2; return 1; }
}

synth_coqui() {
  [ -x "$MLVENV/bin/python" ] || { echo "Coqui nicht installiert (install-tts.sh --with-coqui)." >&2; return 1; }
  TTS_HOME="$ROOT/voices/coqui" "$MLVENV/bin/python" - "$2" "$1" "$3" <<'PY'
import sys
from TTS.api import TTS
TTS(model_name=sys.argv[1]).tts_to_file(text=sys.argv[2], file_path=sys.argv[3])
PY
}

synth_hf() {
  [ -x "$MLVENV/bin/python" ] || { echo "Hugging-Face-Umgebung fehlt (install-tts.sh --with-hf)." >&2; return 1; }
  HF_HOME="$ROOT/voices/hf" "$MLVENV/bin/python" - "$2" "$1" "$3" <<'PY'
import sys, torch
import scipy.io.wavfile as wav
from transformers import VitsModel, AutoTokenizer
name, text, out = sys.argv[1:4]
model = VitsModel.from_pretrained(name); tok = AutoTokenizer.from_pretrained(name)
with torch.no_grad():
    audio = model(**tok(text, return_tensors="pt")).waveform
wav.write(out, model.config.sampling_rate, audio.squeeze().numpy())
PY
}

backend_ready() {
  case "$1" in
    piper) [ -x "$ROOT/piper/piper" ] ;;
    edge)  [ -x "$VENV/bin/edge-tts" ] ;;
    gtts)  [ -x "$VENV/bin/python" ] && "$VENV/bin/python" -c 'import gtts' 2>/dev/null ;;
    azure) [ -f "$HOME/.config/tts/azure.env" ] || grep -q 'AZURE_SPEECH_KEY="."' "$ROOT/config/azure.env" 2>/dev/null ;;
    coqui|hf) [ -x "$MLVENV/bin/python" ] ;;
    *) return 1 ;;
  esac
}

# --------------------------------- Befehle -----------------------------------
cmd_say() {
  local backend="${DEFAULT_BACKEND:-piper}" voice="" out="" text="" v tmp
  while [ $# -gt 0 ]; do
    case "$1" in
      -b|--backend) [ -n "${2:-}" ] || die "$1 braucht einen Wert"; backend=$2; shift 2 ;;
      -v|--voice)   [ -n "${2:-}" ] || die "$1 braucht einen Wert"; voice=$2;   shift 2 ;;
      -o|--output)  [ -n "${2:-}" ] || die "$1 braucht einen Wert"; out=$2;     shift 2 ;;
      -)            break ;;
      --)           shift; break ;;
      -*)           die "Unbekannte Option: $1" ;;
      *)            break ;;
    esac
  done
  text="$*"
  if [ -z "$text" ] || [ "$text" = "-" ]; then
    [ -t 0 ] && die "Kein Text angegeben (Argument oder per Pipe)."
    text=$(cat)
  fi
  [ -n "$text" ] || die "Leerer Text."
  declare -F "synth_$backend" >/dev/null || die "Unbekanntes Backend '$backend'. Verfügbar: ${BACKENDS[*]}"
  backend_ready "$backend" || die "Backend '$backend' ist nicht installiert/eingerichtet. Siehe: tts doctor"
  v="DEFAULT_VOICE_$backend"; [ -n "$voice" ] || voice="${!v:-}"
  [ -n "$voice" ] || die "Keine Stimme angegeben und kein Standard in voices.conf."

  tmp=$(mktemp --suffix=.wav); trap 'rm -f "$tmp"' EXIT
  "synth_$backend" "$text" "$voice" "$tmp" || die "Sprachsynthese mit '$backend' ($voice) fehlgeschlagen."
  [ -s "$tmp" ] || die "Backend '$backend' hat keine Audiodaten erzeugt."

  if [ -n "$out" ]; then
    case "$out" in *.wav) cp "$tmp" "$out" ;; *) ffmpeg -y -loglevel error -i "$tmp" "$out" || die "Konvertierung nach $out fehlgeschlagen." ;; esac
    echo "Gespeichert: $out"
  else
    play_file "$tmp"
  fi
}

cmd_test() {
  local text="Hallo, Welt! Das ist ein Test der Sprachausgabe." b
  if [ "${1:-}" = "--all" ]; then
    for b in "${BACKENDS[@]}"; do
      if backend_ready "$b"; then
        echo "--> $b"; ( cmd_say -b "$b" "$text" ) || echo "    (fehlgeschlagen)"
      else echo "--> $b: übersprungen (nicht eingerichtet)"; fi
    done
    return 0
  fi
  local args=()
  while [ $# -gt 0 ]; do
    case "$1" in
      -b|-v|--backend|--voice) args+=("$1" "${2:-}"); shift 2 ;;
      *) text="$*"; break ;;
    esac
  done
  cmd_say "${args[@]}" "$text"
}

cmd_list() {
  echo "== Piper (installiert) =="; ls "$ROOT/voices/piper" 2>/dev/null | sed -n 's/\.onnx$//p' | sed 's/^/  /'
  echo "== edge (Microsoft, online, Beispiele) =="; printf '  %s\n' "${EDGE_VOICES[@]:-}"
  echo "== azure (online, Key nötig, Beispiele) =="; printf '  %s\n' "${AZURE_VOICES[@]:-}"
  echo "== gtts (Sprachcodes) =="; printf '  %s\n' "${GTTS_LANGS[@]:-}"
  echo "== coqui (konfiguriert) =="; printf '  %s\n' "${COQUI_MODELS[@]:-}"
  echo "== hf (konfiguriert) =="; printf '  %s\n' "${HF_MODELS[@]:-}"
  echo; echo "Alle edge-Stimmen: $VENV/bin/edge-tts --list-voices"
}

cmd_doctor() {
  local b
  for b in "${BACKENDS[@]}"; do
    if backend_ready "$b"; then echo "[ok]      $b"; else echo "[fehlt]   $b"; fi
  done
  for c in ffmpeg curl wget; do command -v "$c" >/dev/null 2>&1 && echo "[ok]      $c" || echo "[fehlt]   $c"; done
  echo "Konfiguration: $ROOT/config/voices.conf"
}

cmd_add_piper() {
  [ -n "${1:-}" ] || die "Stimmenname fehlt, z. B. de_DE-karlsson-low"
  local v=$1 locale rest name quality lang base dir="$ROOT/voices/piper"
  locale=${v%%-*}; rest=${v#*-}; name=${rest%-*}; quality=${rest##*-}; lang=${locale%%_*}
  base="https://huggingface.co/rhasspy/piper-voices/resolve/main/$lang/$locale/$name/$quality/$v"
  [ -w "$dir" ] || die "Keine Schreibrechte auf $dir – mit sudo ausführen."
  for ext in onnx onnx.json; do
    wget -q --show-progress -O "$dir/$v.$ext.part" "$base.$ext" \
      || { rm -f "$dir/$v.$ext.part"; die "Download fehlgeschlagen (Stimmenname korrekt? $base.$ext)"; }
    mv "$dir/$v.$ext.part" "$dir/$v.$ext"
  done
  echo "Installiert: $v"
}

case "${1:-}" in
  say)        shift; cmd_say "$@" ;;
  test)       shift; cmd_test "$@" ;;
  list)       cmd_list ;;
  doctor)     cmd_doctor ;;
  add-piper)  shift; cmd_add_piper "$@" ;;
  -h|--help|help|"") usage ;;
  *)          usage; exit 1 ;;
esac
WRAPPER_EOF
  must sed -i "s|__TTS_ROOT__|$TTS_ROOT|g" "$w"
  must chmod 755 "$w"
  must ln -sf "$w" /usr/local/bin/tts
  ok "Befehl installiert: /usr/local/bin/tts"
}

# ================================ Ablaufsteuerung ============================
OK_MODS=(); FAILED_MODS=()
run_module() {  # run_module BESCHREIBUNG FUNKTION
  info "=== $1 ==="
  if "$2"; then OK_MODS+=("$1"); else FAILED_MODS+=("$1"); warn "Modul '$1' nicht vollständig installiert."; fi
}

write_default_conf

run_module "Systempakete"       mod_deps    || true
[ "${#FAILED_MODS[@]}" -eq 0 ] || die "Systempakete fehlen – Abbruch (ohne sie geht nichts). Internet/apt prüfen."
run_module "Python-Umgebung"    mod_python  || true
run_module "Piper"              mod_piper   || true
run_module "Azure-Client"       mod_azure   || true

if [ "$WITH_COQUI" = 1 ] || [ "$WITH_HF" = 1 ]; then
  run_module "ML-Umgebung (PyTorch)" mod_ml_env || true
  if [ -x "$MLVENV/bin/python" ]; then
    [ "$WITH_COQUI" = 1 ] && { run_module "Coqui-Modelle" mod_coqui || true; }
    [ "$WITH_HF" = 1 ]    && { run_module "Hugging-Face-Modelle" mod_hf || true; }
  fi
fi

if [ "$WITH_POCKET" = 1 ]; then
  run_module "Pocket TTS" mod_pocket || true
fi

run_module "tts-Befehl"         mod_wrapper || true

chmod -R a+rX "$TTS_ROOT" 2>/dev/null || true
chmod 600 "$TTS_ROOT/config/azure.env" 2>/dev/null || true

echo
echo "================ Zusammenfassung ================"
for m in "${OK_MODS[@]}";     do ok   "$m"; done
for m in "${FAILED_MODS[@]}"; do err  "$m"; done
echo
if [ "${#FAILED_MODS[@]}" -eq 0 ]; then
  ok "Fertig. Test:  tts test \"Hallo, Welt!\"   |   Übersicht:  tts list"
else
  warn "Teilweise fertig. Fehlgeschlagene Module: siehe oben und $LOG – Skript einfach erneut starten."
  exit 2
fi
INSTALL_TTS_EMBEDDED_EOF
}

run_tts_installer() {
  local t args=(--root "$TTS_ROOT")
  t="$(mktemp --suffix=.sh)"
  write_tts_installer "$t"
  [ "$WITH_COQUI" = 1 ] && args+=(--with-coqui)
  [ "$WITH_HF" = 1 ] && args+=(--with-hf)
  [ "$WITH_POCKET" = 0 ] && args+=(--ohne-pocket)
  [ "$WITH_POCKET" = 1 ] && echo "Pocket TTS wird mitinstalliert (mehrere GB Download, dauert). Weglassen mit --ohne-pocket."
  if sudo env LANGS="$VOICE_LANGS" bash "$t" "${args[@]}"; then
    echo "Die systemweite Sprachausgabe-Umgebung ist eingerichtet ($TTS_ROOT). Test: tts test \"Hallo, Welt!\""
  else
    warn "Die Umgebung $TTS_ROOT wurde nicht vollstaendig eingerichtet (Log: $TTS_ROOT/install.log). Piper und die Weboberflaeche funktionieren trotzdem; die Online-/Zusatz-Engines eventuell nicht. Das Skript kann erneut gestartet werden."
  fi
  rm -f "$t"
  # Das Voice-Verzeichnis gehoert dem Benutzer, damit weitere Stimmen ohne sudo geladen werden koennen
  sudo mkdir -p "$VOICE_DIR" && sudo chown "$USER_NAME": "$VOICE_DIR"
}

# ------------------------------------------------------------ Stimmen
# Waehlt aus der offiziellen Piper-Stimmenliste alle Stimmen der Sprachen $VOICE_LANGS in den
# Qualitaetsstufen $QUALITIES (oder genau die Liste $VOICES) und laedt sie nach $VOICE_DIR.
# Die Weboberflaeche findet neue Stimmen sofort, ein Neustart ist nicht noetig.
install_voices() {
  local list="" total=0 n=0 id size ok=0 fail=0 free_mb need_mb tmpj
  if [ "$WITH_TTS" = 1 ]; then
    sudo mkdir -p "$VOICE_DIR" && sudo chown "$USER_NAME": "$VOICE_DIR"
  else
    mkdir -p "$VOICE_DIR"
  fi
  if [ -n "$VOICES" ]; then
    list="$VOICES"
  else
    tmpj="$(mktemp)"
    if curl -fsSL --max-time 60 "$VOICES_URL" -o "$tmpj" 2>/dev/null; then
      # Ausgabe: je Zeile "<id> <bytes>"
      local sel
      sel="$(python3 - "$tmpj" "$VOICE_LANGS" "$QUALITIES" <<'PYSEL'
import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
langs, quals = sys.argv[2].split(), sys.argv[3].split()
for vid, v in sorted(data.items()):
    lang = v.get("language", {})
    fam = lang.get("family") or vid.split("_")[0]
    if "all" not in langs and fam not in langs and lang.get("code") not in langs:
        continue
    if v.get("quality") not in quals:
        continue
    size = sum(int(f.get("size_bytes", 0)) for f in v.get("files", {}).values())
    print(vid, size)
PYSEL
)" || sel=""
      while read -r id size; do
        [ -n "$id" ] || continue
        list="$list $id"; total=$((total + size)); n=$((n + 1))
      done <<< "$sel"
    fi
    rm -f "$tmpj"
    if [ -z "$list" ]; then
      warn "Die Stimmenliste konnte nicht abgerufen werden (oder nichts passt zur Auswahl LANGS=\"$VOICE_LANGS\" QUALITY=\"$QUALITIES\"). Es wird die Notfall-Auswahl installiert."
      list="$FALLBACK_VOICES"
    else
      echo "Gefunden: $n Stimmen (Sprachen: $VOICE_LANGS, Qualitaet: $QUALITIES), Download ca. $((total / 1048576)) MB."
      free_mb=$(( $(df -Pk "$VOICE_DIR" | awk 'NR==2 {print $4}') / 1024 ))
      need_mb=$(( total / 1048576 + 500 ))
      [ "$free_mb" -ge "$need_mb" ] || die "Zu wenig freier Speicher fuer die Stimmen (frei: ${free_mb} MB, noetig: ca. ${need_mb} MB). Mit QUALITY=\"medium\" oder weniger Sprachen (LANGS) erneut versuchen."
      if [ "$total" -gt $((1500 * 1048576)) ] && [ "${YES:-0}" != "1" ] && [ -t 0 ]; then
        read -rp "Das ist viel. Trotzdem alles herunterladen? [j/N] " a
        case "$a" in j|J|y|Y) ;; *) die "Abgebrochen. Mit weniger Sprachen (LANGS=...) oder QUALITY=\"medium high\" erneut starten." ;; esac
      fi
    fi
  fi
  for v in $list; do
    if [ -f "$VOICE_DIR/$v.onnx" ] && [ -f "$VOICE_DIR/$v.onnx.json" ]; then
      echo "$v ist schon vorhanden."
    elif "$VENV/bin/python" -m piper.download_voices "$v" --download-dir "$VOICE_DIR"; then
      ok=$((ok + 1))
    else
      warn "Stimme $v konnte nicht geladen werden (wird uebersprungen)."
      fail=$((fail + 1))
    fi
  done
  echo "Stimmen: $ok neu geladen, $fail fehlgeschlagen. Vorhanden in $VOICE_DIR: $(ls "$VOICE_DIR"/*.onnx 2>/dev/null | wc -l)"
}

# Tesseract-Sprachpakete passend zu den Stimmen-Sprachen ($VOICE_LANGS), damit auch Scans in
# anderen Sprachen erkannt werden. Pakete, die es auf dem System nicht gibt, werden uebersprungen.
install_ocr_langs() {
  local map="de:deu en:eng fr:fra es:spa it:ita nl:nld pt:por ru:rus pl:pol cs:ces sv:swe da:dan no:nor fi:fin uk:ukr el:ell hu:hun ro:ron tr:tur ca:cat ar:ara fa:fas zh:chi-sim ja:jpn ko:kor hi:hin vi:vie bg:bul sk:slk sl:slv sr:srp is:isl kk:kaz ka:kat lt:lit lv:lav ml:mal ne:nep sw:swa te:tel th:tha id:ind cy:cym lb:ltz et:est eu:eus he:heb hy:hye sq:sqi bn:ben ta:tam ur:urd mr:mar kn:kan si:sin ms:msa af:afr"
  local e fam code w pkgs="" skipped=""
  for e in $map; do
    fam="${e%%:*}"; code="${e#*:}"
    for w in $VOICE_LANGS; do
      if [ "$w" = "all" ] || [ "${w%%_*}" = "$fam" ]; then
        if dpkg -s "tesseract-ocr-$code" >/dev/null 2>&1; then :
        elif apt-cache show "tesseract-ocr-$code" >/dev/null 2>&1; then pkgs="$pkgs tesseract-ocr-$code"
        else skipped="$skipped $code"; fi
        break
      fi
    done
  done
  if [ -n "$pkgs" ]; then
    say "OCR-Sprachpakete fuer Scans:$(echo $pkgs | sed 's/tesseract-ocr-//g; s/^/ /')"
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y $pkgs || warn "Einige OCR-Sprachpakete konnten nicht installiert werden (Scans in diesen Sprachen gehen dann nicht)."
  fi
  [ -z "$skipped" ] || warn "Fuer diese Sprachen gibt es kein Tesseract-Paket in deinem System:$skipped"
}

# ------------------------------------------------- Port und bestehende Installation
port_in_use() {   # lauscht schon etwas auf diesem Port?
  if command -v ss >/dev/null 2>&1; then [ -n "$(ss -ltnH "sport = :$1" 2>/dev/null)" ]
  else (exec 3<>"/dev/tcp/127.0.0.1/$1") >/dev/null 2>&1; fi
}
next_free_port() {   # naechster freier Port ab $1
  local p="$1"
  while port_in_use "$p"; do p=$((p + 1)); done
  echo "$p"
}
installed_version() {   # Version einer vorhandenen Installation in $1 (leer, wenn keine)
  # "|| true": ohne vorhandene Installation findet grep nichts; mit "set -e" + "pipefail" wuerde das Skript
  # sonst bei einer Neuinstallation ohne jede Meldung abbrechen
  { grep -m1 '^__version__' "$1/doc2audio.py" 2>/dev/null | sed 's/.*"\(.*\)".*/\1/'; } || true
}

# ---------------------------------------------------------------- Pruefungen
[ "$(id -u)" -ne 0 ] || die "Bitte als normaler Benutzer starten, nicht als root (das Skript nutzt sudo selbst)."

while [ $# -gt 0 ]; do
  case "$1" in
    --voices-only) VOICES_ONLY=1 ;;
    --with-coqui)  WITH_COQUI=1 ;;
    --with-hf)     WITH_HF=1 ;;
    --with-pocket) WITH_POCKET=1 ;;                       # Standard, nur noch als Abkuerzung
    --ohne-pocket|--without-pocket) WITH_POCKET=0 ;;
    --uebernehmen) MIGRATE=yes ;;
    --keine-uebernahme) MIGRATE=no ;;
    --all)         WITH_COQUI=1; WITH_HF=1 ;;
    --no-tts)      WITH_TTS=0 ;;
    --international) INTERNATIONAL=1 ;;
    --update)      DO_UPDATE=1 ;;
    --uninstall)   shift; [ -f "$SRC/uninstall-doc2audio.sh" ] || die "uninstall-doc2audio.sh fehlt neben diesem Skript (aus demselben ZIP)."; exec bash "$SRC/uninstall-doc2audio.sh" "$@" ;;
    --no-swap)     NO_SWAP=1 ;;
    --instance)    [ -n "${2:-}" ] || die "--instance braucht einen Namen (z. B. --instance international)"
                   [[ "$2" =~ ^[A-Za-z0-9][A-Za-z0-9-]{0,30}$ ]] || die "Der Instanzname darf nur Buchstaben, Ziffern und Bindestriche enthalten (z. B. international)."
                   INSTANCE="$2"; shift ;;
    --tts-root)    [ -n "${2:-}" ] || die "--tts-root braucht einen Pfad"; TTS_ROOT="$2"; shift ;;
    -h|--help)     sed -n '2,/^set -euo/p' "${BASH_SOURCE[0]}" | sed '$d' | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)             die "Unbekannte Option: $1 (siehe --help)" ;;
  esac
  shift
done
if [ "$WITH_TTS" = 1 ]; then VOICE_DIR="$TTS_ROOT/voices/piper"; else VOICE_DIR="$HOME/piper-voices"; fi
if [ -n "$INSTANCE" ]; then
  APP_DIR="$HOME/doc2audio-$INSTANCE"
  SERVICE="doc2audio-$INSTANCE"
  DATA_DIR="$HOME/doc2audio-data-$INSTANCE"
fi
if [ "$INTERNATIONAL" = 1 ]; then
  [ -n "${LANGS:-}" ] || VOICE_LANGS="all"
  [ -n "${QUALITY:-}" ] || QUALITIES="medium"
fi

if [ "$VOICES_ONLY" = 1 ]; then
  say "Nur Stimmen installieren"
  [ -x "$VENV/bin/python" ] || die "Die Piper-Umgebung ($VENV) fehlt. Zuerst die normale Installation ohne --voices-only ausfuehren."
  install_voices
  install_ocr_langs
  echo "Fertig. Neue Stimmen erscheinen nach dem Neuladen der Seite in der Weboberflaeche."
  exit 0
fi
for f in doc2audio.py webui.py; do
  [ -f "$SRC/$f" ] || die "$f fehlt im Ordner $SRC. Beide Python-Dateien muessen neben dem Skript liegen."
done
command -v sudo >/dev/null || die "sudo ist nicht installiert."
command -v apt-get >/dev/null || die "Dieses Skript ist fuer Debian/Raspberry Pi OS (apt) gedacht."

case "$(uname -m)" in
  aarch64|x86_64) ;;
  *) warn "Du hast ein 32-Bit-System ($(uname -m)). Fuer Piper wird meist 64-Bit Raspberry Pi OS benoetigt; die Installation kann fehlschlagen." ;;
esac

NEW_VERSION="$(grep -m1 '^__version__' "$SRC/doc2audio.py" | sed 's/.*"\(.*\)".*/\1/')"
OLD_VERSION="$(installed_version "$APP_DIR")"
if [ -z "$INSTANCE" ] && [ -n "$OLD_VERSION" ] && [ "$OLD_VERSION" != "$NEW_VERSION" ] && [ "$SRC" != "$APP_DIR" ] && [ "$DO_UPDATE" != 1 ]; then
  say "Es ist schon eine Installation vorhanden (Version $OLD_VERSION, Ordner $APP_DIR)"
  if [ "$WITH_POCKET" = 1 ]; then
    echo "HINWEIS: Fuer eine saubere Installation von Doc2AudIO die alte Version ZUERST entfernen:"
    echo "         bash install-doc2audio.sh --uninstall     (danach dieses Skript noch einmal starten)"
  fi
  echo "Diese Version ist $NEW_VERSION. Du kannst:"
  echo "  [P] PARALLEL daneben installieren (empfohlen bei einer grundlegend neuen Version):"
  echo "      eigener Ordner, eigener Dienst, eigene Daten und ein ANDERER PORT; die alte bleibt wie sie ist"
  echo "  [A] die vorhandene Installation AKTUALISIEREN (ersetzt die alte Version, Auftraege bleiben)"
  echo "  [Q] abbrechen"
  if [ -t 0 ]; then
    read -rp "Auswahl [P/a/q]: " ans
    case "${ans:-P}" in
      a|A) DO_UPDATE=1 ;;
      q|Q) die "Abgebrochen." ;;
      *)   read -rp "Name der neuen Instanz [international]: " INSTANCE; INSTANCE="${INSTANCE:-international}"
           [[ "$INSTANCE" =~ ^[A-Za-z0-9][A-Za-z0-9-]{0,30}$ ]] || die "Ungueltiger Name (nur Buchstaben, Ziffern, Bindestriche)."
           APP_DIR="$HOME/doc2audio-$INSTANCE"; SERVICE="doc2audio-$INSTANCE"; DATA_DIR="$HOME/doc2audio-data-$INSTANCE" ;;
    esac
  else
    die "Nicht interaktiv: bitte mit --instance NAME (parallel) oder --update (ersetzen) erneut starten."
  fi
fi
ENV_FILE="$APP_DIR/webui.env"
# ---------------------------------------------------------------------------
#  Uebernahme einer alten pdf2mp3-Installation (vor der Umbenennung in Doc2AudIO)
# ---------------------------------------------------------------------------
SYSTEMD_DIR="${SYSTEMD_DIR:-/etc/systemd/system}"

migrate_old_install() {
  local old_app="$HOME/pdf2mp3" old_data="$HOME/pdf2mp3-data" old_unit="$SYSTEMD_DIR/pdf2mp3.service"
  local new_data="$HOME/doc2audio-data" alt answer
  [ -z "$INSTANCE" ] || return 0                                   # nur die Hauptinstallation
  [ "$MIGRATE" != no ] || return 0
  [ -f "$old_app/pdf2mp3.py" ] || [ -f "$old_unit" ] || return 0   # nichts Altes da
  [ -f "$APP_DIR/doc2audio.py" ] && return 0                       # schon uebernommen
  say "Alte pdf2mp3-Installation gefunden"
  echo "  Programm: $old_app    Daten: $old_data    Dienst: pdf2mp3"
  echo "  Doc2AudIO ist die umbenannte Weiterentwicklung. Uebernommen werden: Daten (Auftraege, Listen), Passwort und Einstellungen."
  echo "  Der alte Dienst wird beendet und entfernt, der alte Programmordner wird umbenannt (zum Sichern), nichts wird geloescht."
  if [ "$MIGRATE" = ask ]; then
    if [ -t 0 ]; then
      read -rp "Alte Installation uebernehmen? [J/n] " answer
      case "${answer:-j}" in [nN]*) echo "Alte Installation bleibt unberuehrt."; return 0 ;; esac
    else
      die "Nicht interaktiv: bitte mit --uebernehmen (ja) oder --keine-uebernahme (nein) erneut starten."
    fi
  fi
  if [ -f "$old_unit" ] || command -v systemctl >/dev/null 2>&1; then
    sudo systemctl stop pdf2mp3 2>/dev/null || true
    sudo systemctl disable pdf2mp3 2>/dev/null || true
    [ ! -f "$old_unit" ] || sudo rm -f "$old_unit"
    sudo systemctl daemon-reload 2>/dev/null || true
    echo "  Alter Dienst pdf2mp3 beendet und entfernt."
  fi
  if [ -d "$old_data" ]; then
    if [ -e "$new_data" ]; then
      warn "$new_data gibt es schon: die alten Daten bleiben in $old_data (bitte von Hand zusammenfuehren)."
    else
      mv "$old_data" "$new_data" && echo "  Daten verschoben: $new_data"
    fi
  fi
  if [ -f "$old_app/webui.env" ]; then
    mkdir -p "$APP_DIR"
    sed -e 's/^PDF2MP3_/DOC2AUDIO_/' -e 's#/pdf2mp3-data#/doc2audio-data#g' "$old_app/webui.env" > "$APP_DIR/webui.env"
    chmod 600 "$APP_DIR/webui.env"
    echo "  Einstellungen und Passwort uebernommen (Variablen PDF2MP3_* heissen jetzt DOC2AUDIO_*)."
  fi
  if [ -d "$old_app" ]; then
    alt="$old_app.alt"; [ ! -e "$alt" ] || alt="$old_app.alt-$(date +%Y%m%d%H%M%S)"
    mv "$old_app" "$alt" && echo "  Alter Programmordner gesichert als $alt (kann spaeter geloescht werden)."
  fi
  echo "  Uebernahme abgeschlossen. Die neue Installation laeuft unter dem Namen doc2audio."
}

migrate_old_install

# Port bestimmen
EXISTING_PORT="$(grep -m1 '^PORT=' "$ENV_FILE" 2>/dev/null | cut -d= -f2 || true)"
if [ -n "$INSTANCE" ] && [ -z "$PORT_FROM_USER" ]; then
  PORT="$(next_free_port "${EXISTING_PORT:-8081}")"
  [ -n "$EXISTING_PORT" ] && [ "$EXISTING_PORT" = "$PORT" ] || echo "Diese Instanz bekommt Port $PORT (die bisherige Installation behaelt ihren Port)."
elif [ "$PORT" != "${EXISTING_PORT:-}" ] && port_in_use "$PORT"; then
  if [ -n "$PORT_FROM_USER" ]; then
    die "Port $PORT ist schon belegt. Einen anderen waehlen, z. B. PORT=$(next_free_port $((PORT + 1))) bash install-doc2audio.sh ..."
  fi
  NEWP="$(next_free_port "$PORT")"; warn "Port $PORT ist belegt, es wird Port $NEWP benutzt."; PORT="$NEWP"
fi

say "Passwort fuer die Weboberflaeche"
PW="${WEB_PASSWORD:-}"
if [ -z "$PW" ]; then
  if [ -f "$ENV_FILE" ]; then
    read -rsp "Neues Passwort (Enter = bisheriges behalten): " PW; echo
  else
    while [ -z "$PW" ]; do
      read -rsp "Passwort waehlen: " PW; echo
      [ -n "$PW" ] || { warn "Das Passwort darf nicht leer sein."; continue; }
      read -rsp "Passwort wiederholen: " PW2; echo
      [ "$PW" = "$PW2" ] || { warn "Die Eingaben stimmen nicht ueberein."; PW=""; }
    done
  fi
fi

sudo -v   # sudo-Passwort einmal abfragen

# ------------------------------------------------------ 1. Systempakete
say "1/8 Systempakete installieren (dauert etwas)"
# Ein defektes Fremd-Repository (z. B. WineHQ, Google, PPAs) laesst "apt-get update" mit Fehler enden, auch
# wenn die Ubuntu/Debian-Quellen in Ordnung sind. Das ist kein Grund abzubrechen: mit den vorhandenen
# Paketlisten geht es meist trotzdem. Nur wenn die Pakete selbst nicht installierbar sind, wird abgebrochen.
APT_LOG="$(mktemp)"
if ! sudo apt-get update 2>&1 | tee "$APT_LOG"; then
  warn "'apt-get update' meldete Fehler. Meist ist ein Fremd-Repository auf diesem System defekt (nicht dieses Programm)."
  BAD="$(grep -E '^(Fehl:|Err:|E: Das Depot|E: The repository|W: Fehlschlag|W: Failed)' "$APT_LOG" | head -6 || true)"
  [ -z "$BAD" ] || { echo "Betroffene Quellen laut apt:"; echo "$BAD" | sed 's/^/   /'; }
  warn "Die Installation wird mit den vorhandenen Paketlisten fortgesetzt. Die Quelle kann danach repariert oder abgeschaltet werden (siehe README, Abschnitt Fehlerbehebung)."
fi
rm -f "$APT_LOG"
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  poppler-utils ffmpeg qpdf python3-venv curl ocrmypdf tesseract-ocr-deu \
  tesseract-ocr-frk tesseract-ocr-script-frak \
  || die "Die Systempakete konnten nicht installiert werden. Steht oben, dass 'apt-get update' eine Quelle nicht erreicht hat (z. B. 404 / keine Release-Datei), zuerst diese Quelle reparieren oder abschalten und das Skript noch einmal starten."

# 7-Zip fuer verschluesselte Archive (optional; ohne 7-Zip bleibt nur diese Funktion aus)
if ! command -v 7zz >/dev/null 2>&1 && ! command -v 7z >/dev/null 2>&1 && ! command -v 7za >/dev/null 2>&1; then
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y 7zip 2>/dev/null \
    || sudo DEBIAN_FRONTEND=noninteractive apt-get install -y p7zip-full \
    || warn "7-Zip konnte nicht installiert werden; die Funktion 'Verschluesseltes Archiv' bleibt dann ausgeschaltet."
fi

if [ "${EXTRA_FORMATS:-0}" = "1" ]; then
  say "Zusatzformate (Calibre, Pandoc)"
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y calibre pandoc
fi

# Audio-Encoder pruefen (fuer die Formate MP3, M4A, Opus)
for enc in libmp3lame aac libopus; do
  ffmpeg -hide_banner -encoders 2>/dev/null | grep -qw "$enc" || \
    warn "In dieser ffmpeg-Version fehlt der Encoder $enc; das zugehoerige Format steht dann nicht zur Auswahl."
done

# ------------------------------------------------- 2. Python-Umgebung
say "2/8 Python-Umgebung mit Piper und Flask"
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
fi
"$VENV/bin/pip" install --upgrade pip
"$VENV/bin/pip" install piper-tts flask

# --------------------------------------------------------- 3. Stimmen
if [ "$WITH_TTS" = 1 ]; then
  say "3/8 Systemweite Sprachausgabe-Umgebung ($TTS_ROOT)"
  run_tts_installer
else
  say "3/8 Systemweite Sprachausgabe-Umgebung: uebersprungen (--no-tts)"
fi

say "4/8 Stimmen herunterladen"
install_voices
install_ocr_langs

# Azure-Zugangsdaten (nur noetig, wenn du Azure nutzen willst): Datei fuer den Benutzer, unter dem der Dienst laeuft
if [ "$WITH_TTS" = 1 ] && [ ! -f "$HOME/.config/tts/azure.env" ]; then
  mkdir -p "$HOME/.config/tts"
  printf '# Microsoft Azure Speech (optional, Online-Dienst, Konto noetig).\n# Schluessel und Region aus dem Azure-Portal eintragen, danach erscheinen die Azure-Stimmen in der Weboberflaeche.\nAZURE_SPEECH_KEY=""\nAZURE_SPEECH_REGION="germanywestcentral"\n' > "$HOME/.config/tts/azure.env"
  chmod 600 "$HOME/.config/tts/azure.env"
fi

# -------------------------------------------------- 4. Programmdateien
say "5/8 Programmdateien nach $APP_DIR kopieren"
mkdir -p "$APP_DIR"
if [ "$SRC" != "$APP_DIR" ]; then
  cp "$SRC/doc2audio.py" "$SRC/webui.py" "$APP_DIR/"
  # mitgelieferte Aussprache-Standardbibliotheken (lexika/<sprache>.txt)
  if [ -d "$SRC/lexika" ]; then rm -rf "$APP_DIR/lexika"; cp -r "$SRC/lexika" "$APP_DIR/lexika"; fi
  # Logo, Symbole und Manifest (assets/)
  if [ -d "$SRC/assets" ]; then rm -rf "$APP_DIR/assets"; cp -r "$SRC/assets" "$APP_DIR/assets"; fi
fi

# --------------------------------------------------------- 5. Swap
# Auslagerungsspeicher fuer Spitzen bei wenig RAM (OCR, Installation von PyTorch). Grundsaetze:
#  - nur auf Systemen mit dphys-swapfile (Raspberry Pi OS) und weniger als 3 GB RAM,
#  - NIEMALS verkleinern: ein schon vorhandener groesserer Swap bleibt unveraendert,
#  - nur vergroessern, wenn dafuer genug freier Platz da ist,
#  - mit SWAP_MB=Groesse waehlbar, SWAP_MB=0 oder --no-swap = gar nichts aendern.
say "6/8 Auslagerungsspeicher (Swap)"
MEM_KB="$(awk '/MemTotal/ {print $2}' "${MEMINFO:-/proc/meminfo}")"
MEM_MB=$((MEM_KB / 1024))
CUR_SWAP_MB=$(( $(awk '/SwapTotal/ {print $2}' "${MEMINFO:-/proc/meminfo}") / 1024 ))
SWAP_CONF="${SWAP_CONF:-/etc/dphys-swapfile}"
SWAP_TARGET="${SWAP_MB:-2048}"
SWAP_TARGET="${SWAP_TARGET//[!0-9]/}"; SWAP_TARGET="${SWAP_TARGET:-2048}"
if [ "$NO_SWAP" = 1 ] || [ "$SWAP_TARGET" = 0 ]; then
  echo "Swap wird nicht veraendert (auf Wunsch). Aktuell: $CUR_SWAP_MB MB."
elif [ ! -f "$SWAP_CONF" ]; then
  echo "Swap bleibt unveraendert: dieses System verwaltet ihn selbst (aktuell $CUR_SWAP_MB MB)."
elif [ "$MEM_KB" -ge 3000000 ]; then
  echo "Swap bleibt unveraendert: genug Arbeitsspeicher ($MEM_MB MB, Swap aktuell $CUR_SWAP_MB MB)."
else
  # bisherige Einstellung lesen; leerer Wert bedeutet bei dphys-swapfile "automatisch" (doppelter RAM)
  CUR_CONF="$(grep -E '^CONF_SWAPSIZE=' "$SWAP_CONF" | tail -1 | cut -d= -f2)"; CUR_CONF="${CUR_CONF//[!0-9]/}"
  if grep -Eq '^CONF_SWAPSIZE=[[:space:]]*$' "$SWAP_CONF"; then CUR_CONF=$((MEM_MB * 2)); fi
  CUR_CONF="${CUR_CONF:-0}"
  CUR_MAX="$(grep -E '^CONF_MAXSWAP=' "$SWAP_CONF" | tail -1 | cut -d= -f2)"; CUR_MAX="${CUR_MAX//[!0-9]/}"; CUR_MAX="${CUR_MAX:-0}"
  # Toleranz von 10 %: der aktive Swap ist wegen Verwaltungsdaten immer etwas kleiner als eingestellt
  NEAR=$((SWAP_TARGET * 9 / 10))
  if [ "$CUR_SWAP_MB" -ge "$NEAR" ] || [ "$CUR_CONF" -ge "$NEAR" ]; then
    echo "Swap ist schon gross genug (aktiv: $CUR_SWAP_MB MB, Einstellung: $CUR_CONF MB, gewuenscht: $SWAP_TARGET MB): bleibt unveraendert. Er wird nie verkleinert."
  else
    SWAP_DIR="$(dirname "$(grep -E '^CONF_SWAPFILE=' "$SWAP_CONF" | tail -1 | cut -d= -f2 | grep . || echo /var/swap)")"
    FREE_MB="$(df -Pm "$SWAP_DIR" 2>/dev/null | awk 'NR==2 {print $4}')"; FREE_MB="${FREE_MB:-0}"
    ADD_MB=$((SWAP_TARGET - CUR_SWAP_MB)); [ "$ADD_MB" -ge 0 ] || ADD_MB=0
    if [ "$FREE_MB" -lt $((ADD_MB + 1024)) ]; then
      warn "Swap bleibt bei $CUR_SWAP_MB MB: zu wenig freier Platz fuer $SWAP_TARGET MB ($FREE_MB MB frei, $((ADD_MB + 1024)) MB noetig)."
    else
      echo "Swap wird von $CUR_SWAP_MB MB auf $SWAP_TARGET MB vergroessert."
      for pair in "CONF_SWAPSIZE=$SWAP_TARGET" "CONF_MAXSWAP=$( [ "$CUR_MAX" -gt "$SWAP_TARGET" ] && echo "$CUR_MAX" || echo "$SWAP_TARGET" )"; do
        key="${pair%%=*}"
        if grep -Eq "^$key=" "$SWAP_CONF"; then
          sudo sed -i "s/^$key=.*/$pair/" "$SWAP_CONF"
        else
          echo "$pair" | sudo tee -a "$SWAP_CONF" >/dev/null
        fi
      done
      sudo dphys-swapfile swapoff || true
      sudo dphys-swapfile setup
      sudo dphys-swapfile swapon
    fi
  fi
fi

# ------------------------------------------------------- 6. Firewall
say "7/8 Firewall"
if command -v ufw >/dev/null && sudo ufw status | grep -q "Status: active"; then
  DEV="$(ip -4 route show default | awk '{for(i=1;i<=NF;i++) if($i=="dev"){print $(i+1); exit}}')"
  CIDR="$(ip -o -4 addr show dev "$DEV" | awk '{print $4; exit}')"
  NET="$(python3 -c 'import ipaddress,sys; print(ipaddress.ip_interface(sys.argv[1]).network)' "$CIDR")"
  echo "ufw ist aktiv: erlaube Port $PORT fuer dein Heimnetz ($NET)."
  sudo ufw allow from "$NET" to any port "$PORT" proto tcp
else
  echo "Keine aktive ufw-Firewall gefunden, nichts zu tun."
fi

# ----------------------------------------------------------- 7. Dienst
say "8/8 Dienst einrichten und starten"
# Die Texterkennung (ocrmypdf) ist der groesste Speicherfresser: jeder Prozess braucht oft 0,5 bis 1 GB bei
# grossen Scans. Deshalb vorsichtig: 1 Prozess bei weniger als 6 GB RAM, 2 bei 6 bis 12 GB, ab 12 GB bis 4.
if [ -z "${OCR_JOBS:-}" ]; then
  if [ "$MEM_KB" -ge 12000000 ]; then
    OCR_JOBS="$(nproc)"; [ "$OCR_JOBS" -le 4 ] || OCR_JOBS=4
  elif [ "$MEM_KB" -ge 6000000 ]; then
    OCR_JOBS=2
  else
    OCR_JOBS=1
  fi
fi
if [ -n "$PW" ]; then
  PW_ESC="${PW//\\/\\\\}"; PW_ESC="${PW_ESC//\"/\\\"}"
  umask 077
  KEEP_LINE="$(grep '^DOC2AUDIO_VOICE_DIRS=' "$ENV_FILE" 2>/dev/null || true)"   # eigene Stimmen-Ordner behalten
  printf 'WEB_PASSWORD="%s"\nPORT=%s\nOCR_JOBS=%s\nTTS_ROOT=%s\n' "$PW_ESC" "$PORT" "$OCR_JOBS" "$TTS_ROOT" > "$ENV_FILE"
  [ -z "$INSTANCE" ] || printf 'DOC2AUDIO_INSTANCE=%s\nDOC2AUDIO_DATA=%s\n' "$INSTANCE" "$DATA_DIR" >> "$ENV_FILE"
  [ -z "$KEEP_LINE" ] || echo "$KEEP_LINE" >> "$ENV_FILE"
  umask 022
elif [ -f "$ENV_FILE" ]; then
  # Passwort behalten, Port aktualisieren
  sed -i -e '/^PORT=/d' -e '/^OCR_JOBS=/d' -e '/^TTS_ROOT=/d' -e '/^DOC2AUDIO_INSTANCE=/d' -e '/^DOC2AUDIO_DATA=/d' "$ENV_FILE"
  printf 'PORT=%s\nOCR_JOBS=%s\nTTS_ROOT=%s\n' "$PORT" "$OCR_JOBS" "$TTS_ROOT" >> "$ENV_FILE"
  [ -z "$INSTANCE" ] || printf 'DOC2AUDIO_INSTANCE=%s\nDOC2AUDIO_DATA=%s\n' "$INSTANCE" "$DATA_DIR" >> "$ENV_FILE"
fi
for _pair in "ONLINE_JOBS:DOC2AUDIO_ONLINE_JOBS" "RESERVED_CORES:DOC2AUDIO_RESERVED_CORES" "PARALLEL:DOC2AUDIO_PARALLEL" "CPU_PROTECT:DOC2AUDIO_CPU_PROTECT" "POCKET_THREADS:DOC2AUDIO_POCKET_THREADS"; do   # Zahlenwerte fuers Programm
  _src="${_pair%%:*}"; _dst="${_pair#*:}"
  if [ -n "${!_src:-}" ]; then
    sed -i "/^$_dst=/d" "$ENV_FILE"; echo "$_dst=${!_src//[!0-9]/}" >> "$ENV_FILE"
  fi
done
chmod 600 "$ENV_FILE"

# Schutz vor Ueberlastung (nur auf Wunsch: CPU_PROTECT=1; bleibt bei spaeteren --update erhalten): CPUQuota
# begrenzt den Dienst samt Unterprozessen (Piper, ffmpeg, ocrmypdf), CPUWeight/IOWeight geben bei Auslastung
# anderen Vorrang, OOMScoreAdjust sorgt dafuer, dass bei Speichermangel zuerst dieser Dienst beendet wird.
# Ohne CPU_PROTECT bleiben diese Zeilen weg; CPU_LIMIT und MEM_LIMIT gelten auch einzeln, wenn angegeben.
PROT_NOW="${CPU_PROTECT:-$(grep -m1 '^DOC2AUDIO_CPU_PROTECT=' "$ENV_FILE" 2>/dev/null | cut -d= -f2 || true)}"
PROT_NOW="${PROT_NOW:-0}"
NCPU="$(nproc 2>/dev/null || echo 1)"
CPU_Q="${CPU_LIMIT:-}"
if [ -z "$CPU_Q" ] && [ "$PROT_NOW" = 1 ] && [ "$NCPU" -ge 2 ]; then CPU_Q=$(( (NCPU - 1) * 100 )); fi
CPU_Q="${CPU_Q//[!0-9]/}"
CPU_LINE=""; [ -z "$CPU_Q" ] || [ "$CPU_Q" = 0 ] || CPU_LINE="CPUQuota=${CPU_Q}%"
MEM_LINE=""; [[ "${MEM_LIMIT:-}" =~ ^[0-9]+[KMG]?$ ]] && MEM_LINE="MemoryMax=${MEM_LIMIT}"
PROT_LINES=""; [ "$PROT_NOW" = 1 ] && PROT_LINES=$'CPUWeight=50\nIOWeight=50\nOOMScoreAdjust=300'
if [ "$PROT_NOW" = 1 ]; then echo "Schutz vor Ueberlastung: AN (${CPU_LINE:-keine CPU-Grenze}, niedrige Prioritaet)."; else echo "Schutz vor Ueberlastung: aus (Standard). Einschalten: CPU_PROTECT=1 bash install-doc2audio.sh --update"; fi
sudo tee "/etc/systemd/system/$SERVICE.service" >/dev/null <<EOF
[Unit]
Description=Doc2AudIO Weboberflaeche${INSTANCE:+ (Instanz $INSTANCE, Port $PORT)}
After=network-online.target
Wants=network-online.target

[Service]
User=$USER_NAME
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
ExecStart=$VENV/bin/python webui.py
Restart=on-failure
RestartSec=5
$PROT_LINES
$CPU_LINE
$MEM_LINE

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable "$SERVICE" >/dev/null
sudo systemctl restart "$SERVICE"

# ------------------------------------------------------------- Pruefung
say "Pruefung"
CODE="000"
for _ in 1 2 3 4 5 6 7 8 9 10; do
  sleep 1
  CODE="$(curl -s -o /dev/null -w '%{http_code}' "http://localhost:$PORT/" || true)"
  [ "$CODE" != "000" ] && break
done
IP="$(hostname -I | awk '{print $1}')"

if [ "$CODE" = "401" ] || [ "$CODE" = "200" ]; then
  printf '\n\033[32mFertig! Der Dienst laeuft.\033[0m\n'
  if [ -n "$INSTANCE" ]; then
    echo
    echo "=============================================================="
    echo " Parallele Installation \"$INSTANCE\" (Version $NEW_VERSION)"
    echo "   Adresse:  http://$IP:$PORT        <-- ANDERER PORT als die bisherige Installation"
    echo "   Dienst:   $SERVICE"
    echo "   Ordner:   $APP_DIR"
    echo "   Daten:    $DATA_DIR"
    echo " Die bisherige Installation laeuft unveraendert weiter."
    echo "=============================================================="
  fi
  echo "Im Browser oeffnen:  http://localhost:$PORT   (von anderen Geraeten: http://$IP:$PORT)"
  echo "Benutzername: beliebig, Passwort: das eben gewaehlte."
  echo
  echo "Danach: https://... funktioniert NICHT, nur http://"
  echo "Log ansehen:   sudo journalctl -u $SERVICE -n 40"
  echo "Neu starten:   sudo systemctl restart $SERVICE"
  if [ -n "$INSTANCE" ]; then
    echo "Entfernen:     bash uninstall-doc2audio.sh --instance $INSTANCE   (vorher mit --dry-run ansehen)"
  fi
else
  warn "Der Dienst antwortet nicht (Code $CODE). Pruefe das Log:"
  echo "  sudo journalctl -u $SERVICE -n 40"
  exit 1
fi
