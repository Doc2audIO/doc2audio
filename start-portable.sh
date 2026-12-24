#!/usr/bin/env bash
# Doc2AudIO ohne Installationsskript starten - fuer macOS, BSD und Linux ohne apt/systemd.
# Es wird nichts im System installiert: alles landet in deinem Home-Ordner (Python-Umgebung, Daten, Stimmen).
#
# Aufruf:  bash start-portable.sh [--pruefen] [--ohne-stimmen] [--mit-pocket]
#   --pruefen        nur pruefen, ob Python und die noetigen Programme da sind, dann beenden
#   --ohne-stimmen   keine Piper-Stimme herunterladen
#   --mit-pocket     zusaetzlich Pocket TTS einrichten (macOS und Linux; mehrere GB Download)
# Einstellungen per Umgebungsvariable: PORT (8080), WEB_PASSWORD, DOC2AUDIO_DATA, DOC2AUDIO_ENV, TTS_ROOT
set -eu

HIER="$(cd "$(dirname "$0")" && pwd)"
ENV_DIR="${DOC2AUDIO_ENV:-$HOME/doc2audio-env}"
# Daten einer frueheren pdf2mp3-Installation weiterbenutzen, solange es noch keinen neuen Ordner gibt
if [ -z "${DOC2AUDIO_DATA:-}" ] && [ -d "$HOME/pdf2mp3-data" ] && [ ! -e "$HOME/doc2audio-data" ]; then
  DOC2AUDIO_DATA="$HOME/pdf2mp3-data"
fi
export DOC2AUDIO_DATA="${DOC2AUDIO_DATA:-$HOME/doc2audio-data}"
export TTS_ROOT="${TTS_ROOT:-$HOME/doc2audio-tts}"
PORT="${PORT:-8080}"; export PORT
NUR_PRUEFEN=0; OHNE_STIMMEN=0; MIT_POCKET=0
for a in "$@"; do
  case "$a" in
    --pruefen) NUR_PRUEFEN=1 ;;
    --ohne-stimmen) OHNE_STIMMEN=1 ;;
    --mit-pocket) MIT_POCKET=1 ;;
    -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
    *) echo "Unbekannte Option: $a  (Hilfe: bash start-portable.sh --help)"; exit 1 ;;
  esac
done

say()  { printf '%s\n' "$*"; }
warn() { printf 'Hinweis: %s\n' "$*" >&2; }
fail() { printf 'FEHLER: %s\n' "$*" >&2; exit 1; }

OS="$(uname -s)"
case "$OS" in
  Darwin)  PKG_REQ="brew install python ffmpeg poppler"
           PKG_OPT="brew install tesseract tesseract-lang ocrmypdf qpdf pandoc sevenzip   (Calibre: brew install --cask calibre)" ;;
  FreeBSD) PKG_REQ="pkg install python3 ffmpeg poppler-utils"
           PKG_OPT="pkg install tesseract ocrmypdf qpdf pandoc 7-zip" ;;
  OpenBSD) PKG_REQ="pkg_add python ffmpeg poppler-utils"
           PKG_OPT="pkg_add tesseract qpdf pandoc" ;;
  NetBSD)  PKG_REQ="pkgin install python312 ffmpeg poppler-utils"
           PKG_OPT="pkgin install tesseract qpdf pandoc" ;;
  *)       PKG_REQ="sudo apt install python3 python3-venv ffmpeg poppler-utils   (oder der Paketmanager deiner Distribution)"
           PKG_OPT="sudo apt install tesseract-ocr tesseract-ocr-deu ocrmypdf qpdf pandoc 7zip" ;;
esac

# --- 1) Python ---
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || fail "Python 3 nicht gefunden. Installieren mit:  $PKG_REQ"
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' \
  || fail "Python ist zu alt ($("$PY" -V 2>&1)). Gebraucht wird Python 3.9 oder neuer (Pocket TTS: 3.10 oder neuer)."
say "Python:  $("$PY" -V 2>&1)   System: $OS $(uname -m)"
"$PY" -c 'import venv' 2>/dev/null || fail "Das Python-Modul 'venv' fehlt (unter Debian/Ubuntu: sudo apt install python3-venv)."

# --- 2) Programme ---
MISSING=""
for t in ffmpeg ffprobe pdftotext pdfinfo; do
  command -v "$t" >/dev/null 2>&1 || MISSING="$MISSING $t"
done
if [ -n "$MISSING" ]; then
  fail "Es fehlen:$MISSING
Installieren mit:  $PKG_REQ"
fi
OPT_MISSING=""
for t in tesseract ocrmypdf qpdf pandoc ebook-convert; do
  command -v "$t" >/dev/null 2>&1 || OPT_MISSING="$OPT_MISSING $t"
done
say "Programme: ffmpeg, pdftotext, pdfinfo vorhanden."
if [ -n "$OPT_MISSING" ]; then
  say "Optional fehlen:$OPT_MISSING   (OCR fuer gescannte Buecher, weitere Dateiformate)"
  say "Nachinstallieren mit:  $PKG_OPT"
fi
[ "$NUR_PRUEFEN" = 1 ] && { say "Pruefung abgeschlossen."; exit 0; }

# --- 3) Python-Umgebung mit Flask und Piper ---
if [ ! -x "$ENV_DIR/bin/python" ]; then
  say "Lege die Python-Umgebung an: $ENV_DIR"
  "$PY" -m venv "$ENV_DIR"
fi
if ! "$ENV_DIR/bin/python" -c 'import flask, piper' 2>/dev/null; then
  say "Installiere Flask und Piper (einmalig) ..."
  "$ENV_DIR/bin/pip" install --quiet --upgrade pip
  "$ENV_DIR/bin/pip" install --quiet --retries 10 --timeout 120 "flask>=2.3" piper-tts \
    || fail "Flask/Piper konnten nicht installiert werden (Internet? Meldung siehe oben). Hinweis: Piper gibt es nicht fuer jedes System; ohne Piper laufen nur Online- und Pocket-Stimmen."
fi

# --- 4) Eine deutsche Stimme ---
VOICES="$HOME/piper-voices"
if [ "$OHNE_STIMMEN" = 0 ] && ! ls "$VOICES"/*.onnx >/dev/null 2>&1; then
  say "Lade die Stimme de_DE-thorsten-medium nach $VOICES ..."
  mkdir -p "$VOICES"
  "$ENV_DIR/bin/python" -m piper.download_voices de_DE-thorsten-medium --download-dir "$VOICES" \
    || warn "Stimme konnte nicht geladen werden (Internet?). Weitere Stimmen: $ENV_DIR/bin/python -m piper.download_voices <name> --download-dir $VOICES"
fi

# --- 5) Pocket TTS (optional) ---
if [ "$MIT_POCKET" = 1 ]; then
  case "$OS" in
    *BSD) warn "Pocket TTS braucht PyTorch, das es fuer BSD nicht gibt. Ohne Pocket-Stimmen weiter." ;;
    *)
      PV="$TTS_ROOT/venv-pocket"
      if ! "$PV/bin/python" -c 'import torch, pocket_tts' 2>/dev/null; then
        say "Richte Pocket TTS ein (mehrere GB, dauert) ..."
        mkdir -p "$TTS_ROOT/voices/pocket"
        "$PY" -m venv "$PV" && "$PV/bin/pip" install --quiet --upgrade pip
        CONS="$HIER/constraints-pocket.txt"; [ -f "$CONS" ] || CONS=/dev/null
        if [ "$OS" = Darwin ]; then
          "$PV/bin/pip" install --quiet --retries 10 --timeout 120 -c "$CONS" torch pocket-tts || warn "Pocket TTS konnte nicht installiert werden."
        else
          "$PV/bin/pip" install --quiet --retries 10 --timeout 120 -c "$CONS" torch --index-url https://download.pytorch.org/whl/cpu \
            && "$PV/bin/pip" install --quiet --retries 10 --timeout 120 -c "$CONS" pocket-tts || warn "Pocket TTS konnte nicht installiert werden."
        fi
        if "$PV/bin/python" -c 'import torch, pocket_tts' 2>/dev/null; then
          say "Lade das deutsche Pocket-Modell und alle Stimmen vorab ..."
          HF_HOME="$TTS_ROOT/voices/pocket" HF_HUB_DISABLE_TELEMETRY=1 "$PV/bin/python" - <<'PY' || warn "Pocket-Modell konnte nicht geladen werden (Internet?)."
from pocket_tts import TTSModel
m = TTSModel.load_model(language="german")
for v in ["jane", "alba", "bill_boerst", "caro_davy", "peter_yearsley", "stuart_bell", "anna", "azelma",
          "charles", "eponine", "eve", "fantine", "george", "mary", "michael", "paul", "vera", "jean",
          "daan", "estelle", "giovanni", "juergen", "lola", "rafael"]:
    try:
        m.get_state_for_audio_prompt(v)
    except Exception as e:
        print("Stimme nicht geladen:", v, str(e)[:80])
PY
        fi
      fi ;;
  esac
fi

# --- 6) Passwort und Start ---
if [ -z "${WEB_PASSWORD:-}" ]; then
  WEB_PASSWORD="$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 12 || true)"
  say "Kein WEB_PASSWORD gesetzt - fuer diesen Lauf wurde eines erzeugt: $WEB_PASSWORD"
  say "(Benutzername beliebig. Eigenes festlegen:  WEB_PASSWORD=geheim bash start-portable.sh)"
fi
export WEB_PASSWORD
mkdir -p "$DOC2AUDIO_DATA"
say ""
say "Start. Im Browser oeffnen:  http://localhost:$PORT   (nicht https)"
say "Aus dem Heimnetz:  http://<IP-Adresse dieses Rechners>:$PORT   (IP: macOS 'ipconfig getifaddr en0', sonst 'hostname -I' oder 'ifconfig')"
say "Beenden mit Strg+C. Die Daten liegen in $DOC2AUDIO_DATA"
exec "$ENV_DIR/bin/python" "$HIER/webui.py"
