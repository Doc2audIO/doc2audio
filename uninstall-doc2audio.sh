#!/usr/bin/env bash
#
# uninstall-doc2audio.sh - entfernt Doc2AudIO wieder restlos (MIT-Lizenz)
#
# Was gefunden und entfernt werden kann:
#   je Installation : Dienst (systemd), Programmordner (~/doc2audio oder ~/doc2audio-NAME) mit Einstellungsdatei,
#                     Datenordner (~/doc2audio-data oder ~/doc2audio-data-NAME) mit Auftraegen und Hoerbuechern,
#                     Firewall-Regel (ufw) fuer den Port
#   gemeinsam       : Piper-Umgebung (~/piper-env), Stimmen und Programme (/opt/tts), ~/piper-voices,
#                     ~/.config/tts (Azure-Schluessel), Sperrdatei in /tmp
#                     -> werden nur entfernt, wenn KEINE andere Doc2AudIO-Installation mehr uebrig bleibt
#   optional        : mitinstallierte Systempakete (nur mit --purge-packages und nach Rueckfrage)
#
# Aufruf:
#   bash uninstall-doc2audio.sh                 fragt Schritt fuer Schritt (empfohlen)
#   bash uninstall-doc2audio.sh --dry-run       zeigt nur, was passieren wuerde, und aendert nichts
#   bash uninstall-doc2audio.sh --instance NAME nur die parallele Instanz NAME entfernen
#   bash uninstall-doc2audio.sh --all           alle Installationen entfernen
#   bash uninstall-doc2audio.sh --keep-data     Datenordner (Auftraege, Hoerbuecher) NICHT loeschen
#   bash uninstall-doc2audio.sh --export DIR    fertige Hoerbuecher vorher nach DIR kopieren
#   bash uninstall-doc2audio.sh --yes           keine Rueckfragen (Datenordner wird geloescht, ausser --keep-data)
#   bash uninstall-doc2audio.sh --purge-packages  auch mitinstallierte Systempakete anbieten (immer mit
#                                             ausdruecklicher Rueckfrage, auch bei --yes)
#   (auch moeglich: bash install-doc2audio.sh --uninstall [Optionen])
#
# Sicherheit: Es wird nur geloescht, was eindeutig zu Doc2AudIO gehoert (Programm- und Datenordner werden an
# ihren Inhalt erkannt), nie das Home-Verzeichnis oder ein Systemordner. Mit --dry-run laesst sich alles vorher
# ansehen. Nicht rueckgaengig machen laesst sich das Loeschen der Hoerbuecher: vorher --export oder --keep-data.

set -uo pipefail

SYSTEMD_DIR="${SYSTEMD_DIR:-/etc/systemd/system}"
TTS_ROOT_DEFAULT="${TTS_ROOT:-/opt/tts}"
LOCK_FILE="${DOC2AUDIO_LOCKDIR:-/tmp}/doc2audio-heavy.lock"
DRY=0; YES=0; KEEP_DATA=0; ALL=0; PURGE_PKGS=0; INSTANCE=""; EXPORT_DIR=""

C_B=$'\033[1m'; C_G=$'\033[32m'; C_Y=$'\033[33m'; C_R=$'\033[31m'; C_0=$'\033[0m'
say()  { printf '\n%s== %s%s\n' "$C_B" "$*" "$C_0"; }
ok()   { printf '%s[ OK ]%s %s\n' "$C_G" "$C_0" "$*"; }
warn() { printf '%sHinweis:%s %s\n' "$C_Y" "$C_0" "$*"; }
die()  { printf '%sFehler:%s %s\n' "$C_R" "$C_0" "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run|-n)     DRY=1 ;;
    --yes|-y)         YES=1 ;;
    --keep-data)      KEEP_DATA=1 ;;
    --all)            ALL=1 ;;
    --purge-packages) PURGE_PKGS=1 ;;
    --instance)       [ -n "${2:-}" ] || die "--instance braucht einen Namen"; INSTANCE="$2"; shift ;;
    --export)         [ -n "${2:-}" ] || die "--export braucht einen Zielordner"; EXPORT_DIR="$2"; shift ;;
    -h|--help)        sed -n '2,32p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)                die "Unbekannte Option: $1 (siehe --help)" ;;
  esac
  shift
done

if [ "$(id -u)" = 0 ] && [ "${UNINSTALL_ALLOW_ROOT:-0}" != 1 ]; then
  die "Bitte als normaler Benutzer starten, nicht als root (das Skript nutzt sudo selbst)."
fi
[ -n "${HOME:-}" ] && [ -d "$HOME" ] || die "HOME ist nicht gesetzt."
if [ -n "$INSTANCE" ] && ! [[ "$INSTANCE" =~ ^[A-Za-z0-9][A-Za-z0-9-]{0,30}$ ]]; then
  die "Ungueltiger Instanzname (nur Buchstaben, Ziffern, Bindestriche)."
fi

# ------------------------------------------------------------ Hilfsfunktionen
run() {   # Befehl ausfuehren oder (Probelauf) nur anzeigen
  if [ "$DRY" = 1 ]; then printf '   [Probelauf] %s\n' "$*"; return 0; fi
  "$@"
}
ask() {   # ask "Frage" [Standard j|n] -> 0 = ja
  local q="$1" def="${2:-n}" a
  [ "$YES" = 1 ] && return 0
  if [ "$def" = j ]; then read -r -p "$q [J/n] " a; [ -z "$a" ] || [[ "$a" =~ ^[jJyY] ]]
  else read -r -p "$q [j/N] " a; [[ "$a" =~ ^[jJyY] ]]; fi
}
human_size() { du -sh -- "$1" 2>/dev/null | awk '{print $1}'; }
env_value() { # env_value DATEI SCHLUESSEL
  [ -r "$1" ] && grep -m1 "^$2=" "$1" 2>/dev/null | cut -d= -f2- | tr -d '"' || true
}
under_home_or_opt() { case "$1" in "$HOME"/*|/opt/*) return 0 ;; *) return 1 ;; esac; }

# Eine Loeschung nur, wenn der Pfad plausibel ist und den erwarteten Inhalt hat
safe_remove_dir() {   # safe_remove_dir PFAD ART(app|data|shared) [sudo]
  local p="${1%/}" kind="$2" use_sudo="${3:-}"
  [ -n "$p" ] && [ -d "$p" ] || return 0
  case "$p" in
    /|"$HOME"|"$HOME"/.config|"$HOME"/.local|/opt|/usr|/usr/*|/etc|/etc/*|/var|/var/*|/home|/home/*/..|/root|/tmp|/mnt|/media)
      warn "Aus Sicherheitsgruenden nicht geloescht: $p"; return 1 ;;
  esac
  case "$p" in */*) ;; *) warn "Kein absoluter Pfad, nicht geloescht: $p"; return 1 ;; esac
  if ! under_home_or_opt "$p"; then
    # einzige Ausnahme: die bei der Installation gewaehlte Sprachumgebung (z. B. --tts-root /srv/tts)
    if [ "$kind" = shared ] && [ "$p" = "${TTS_ROOT_DEFAULT%/}" ]; then :; else
      warn "Liegt ausserhalb von $HOME und /opt, nicht geloescht: $p"; return 1
    fi
  fi
  case "$kind" in
    app)    [ -f "$p/webui.py" ] && [ -f "$p/doc2audio.py" ] || { warn "Das sieht nicht nach einem doc2audio-Programmordner aus, nicht geloescht: $p"; return 1; } ;;
    data)   [ -d "$p/outputs" ] || [ -d "$p/uploads" ] || [ -d "$p/backgrounds" ] || [ -f "$p/settings.json" ] \
              || { warn "Das sieht nicht nach einem doc2audio-Datenordner aus, nicht geloescht: $p"; return 1; } ;;
    shared) : ;;
  esac
  if [ "$use_sudo" = sudo ]; then run sudo rm -rf -- "$p"; else run rm -rf -- "$p"; fi
  [ "$DRY" = 1 ] || { [ ! -e "$p" ] && ok "Entfernt: $p" || warn "Konnte nicht vollstaendig entfernt werden: $p"; }
}

# ------------------------------------------------------------ Installationen finden
# Jede Installation: NAME|DIENST|PROGRAMMORDNER|ENV-DATEI|DATENORDNER|PORT|BENUTZER
declare -a INSTALLS=()
declare -A SEEN_APP=()

add_install() {
  local name="$1" svc="$2" app="$3" envf="$4" data="$5" port="$6" user="$7"
  [ -n "$app" ] && SEEN_APP["$app"]=1
  INSTALLS+=("$name|$svc|$app|$envf|$data|$port|$user")
}

scan_installs() {
  local f svc app envf data port inst name user
  # 1) ueber die Dienste
  for f in "$SYSTEMD_DIR"/doc2audio*.service; do
    [ -f "$f" ] || continue
    grep -q 'webui.py' "$f" || continue            # fremde Dienste mit aehnlichem Namen ignorieren
    svc="$(basename "$f" .service)"
    app="$(grep -m1 '^WorkingDirectory=' "$f" | cut -d= -f2-)"
    envf="$(grep -m1 '^EnvironmentFile=' "$f" | cut -d= -f2-)"
    user="$(grep -m1 '^User=' "$f" | cut -d= -f2-)"
    port="$(env_value "$envf" PORT)"
    inst="$(env_value "$envf" DOC2AUDIO_INSTANCE)"
    data="$(env_value "$envf" DOC2AUDIO_DATA)"
    [ -n "$data" ] || { [ -n "$inst" ] && data="$HOME/doc2audio-data-$inst" || data="$HOME/doc2audio-data"; }
    name="${svc#doc2audio}"; name="${name#-}"; [ -n "$name" ] || name="(Hauptinstallation)"
    add_install "$name" "$svc" "$app" "$envf" "$data" "${port:-?}" "${user:-$USER}"
  done
  # 2) Programmordner ohne Dienst (von Hand eingerichtet oder Dienst schon entfernt)
  for app in "$HOME"/doc2audio "$HOME"/doc2audio-*; do
    [ -f "$app/webui.py" ] && [ -f "$app/doc2audio.py" ] || continue
    [ -n "${SEEN_APP[$app]:-}" ] && continue
    envf="$app/webui.env"
    port="$(env_value "$envf" PORT)"; inst="$(env_value "$envf" DOC2AUDIO_INSTANCE)"; data="$(env_value "$envf" DOC2AUDIO_DATA)"
    if [ -z "$data" ]; then
      case "$(basename "$app")" in doc2audio) data="$HOME/doc2audio-data" ;; doc2audio-*) data="$HOME/doc2audio-data-${app##*/doc2audio-}" ;; esac
    fi
    name="$(basename "$app")"; name="${name#doc2audio}"; name="${name#-}"; [ -n "$name" ] || name="(Hauptinstallation)"
    add_install "$name" "" "$app" "$envf" "$data" "${port:-?}" "$USER"
  done
}

scan_installs

# Datenordner ohne zugehoerigen Programmordner (z. B. Programm schon geloescht)
declare -a LOOSE_DATA=()
for d in "$HOME"/doc2audio-data "$HOME"/doc2audio-data-*; do
  [ -d "$d" ] || continue
  [ -d "$d/outputs" ] || [ -d "$d/uploads" ] || [ -d "$d/backgrounds" ] || [ -f "$d/settings.json" ] || continue
  known=0
  for rec in "${INSTALLS[@]:-}"; do [ -n "$rec" ] && [ "$(echo "$rec" | cut -d'|' -f5)" = "$d" ] && known=1; done
  [ "$known" = 1 ] || LOOSE_DATA+=("$d")
done

if [ "${#INSTALLS[@]}" = 0 ] && [ "${#LOOSE_DATA[@]}" = 0 ]; then
  say "Nichts zu tun"
  echo "Es wurde keine Doc2AudIO-Installation gefunden (gesucht: Dienste in $SYSTEMD_DIR, Ordner ~/doc2audio*, ~/doc2audio-data*)."
  exit 0
fi

# ------------------------------------------------------------ Auswahl
declare -a SELECT=()
if [ -n "$INSTANCE" ]; then
  for i in "${!INSTALLS[@]}"; do [ "$(echo "${INSTALLS[$i]}" | cut -d'|' -f1)" = "$INSTANCE" ] && SELECT+=("$i"); done
  [ "${#SELECT[@]}" -gt 0 ] || die "Instanz \"$INSTANCE\" nicht gefunden."
elif [ "$ALL" = 1 ] || [ "${#INSTALLS[@]}" -le 1 ]; then
  for i in "${!INSTALLS[@]}"; do SELECT+=("$i"); done
else
  say "Mehrere Installationen gefunden"
  for i in "${!INSTALLS[@]}"; do
    IFS='|' read -r n s a e d p u <<< "${INSTALLS[$i]}"
    printf '  %s) %s   Port %s   Programm: %s\n' "$((i + 1))" "$n" "$p" "$a"
  done
  if [ "$YES" = 1 ]; then die "Mehrere Installationen: bitte mit --all oder --instance NAME angeben."; fi
  read -r -p "Welche entfernen? Nummern mit Leerzeichen getrennt, oder 'a' fuer alle: " ans
  if [[ "$ans" =~ ^[aA] ]]; then for i in "${!INSTALLS[@]}"; do SELECT+=("$i"); done
  else for n in $ans; do [[ "$n" =~ ^[0-9]+$ ]] && [ "$n" -ge 1 ] && [ "$n" -le "${#INSTALLS[@]}" ] && SELECT+=("$((n - 1))"); done; fi
  [ "${#SELECT[@]}" -gt 0 ] || die "Nichts ausgewaehlt."
fi

# bleibt nach dem Entfernen noch eine Installation uebrig? (dann bleiben gemeinsame Teile)
REMAINING=$(( ${#INSTALLS[@]} - ${#SELECT[@]} ))
[ "$REMAINING" -lt 0 ] && REMAINING=0
REMOVE_SHARED=0; [ "$REMAINING" = 0 ] && REMOVE_SHARED=1

# ------------------------------------------------------------ Plan anzeigen
say "Das wuerde entfernt"
[ "$DRY" = 1 ] && echo "(Probelauf: es wird nichts veraendert.)"
for i in "${SELECT[@]}"; do
  IFS='|' read -r n s a e d p u <<< "${INSTALLS[$i]}"
  echo "Installation \"$n\" (Port $p):"
  [ -n "$s" ] && echo "   Dienst:        $s   ($SYSTEMD_DIR/$s.service)"
  echo "   Programm:      $a  ($(human_size "$a"))"
  if [ -d "$d" ]; then
    if [ "$KEEP_DATA" = 1 ]; then echo "   Daten:         $d  ($(human_size "$d")) -> bleiben erhalten (--keep-data)"
    else echo "   Daten:         $d  ($(human_size "$d")) mit Auftraegen und Hoerbuechern"; fi
  fi
done
for d in "${LOOSE_DATA[@]:-}"; do [ -n "$d" ] && echo "Datenordner ohne Programm: $d  ($(human_size "$d"))"; done
if [ "$REMOVE_SHARED" = 1 ]; then
  echo "Gemeinsame Teile (keine andere Installation bleibt uebrig):"
  [ -d "$HOME/piper-env" ] && echo "   Piper-Umgebung:   $HOME/piper-env  ($(human_size "$HOME/piper-env"))"
  [ -d "$TTS_ROOT_DEFAULT" ] && echo "   Stimmen/Programme: $TTS_ROOT_DEFAULT  ($(human_size "$TTS_ROOT_DEFAULT"))"
  [ -d "$HOME/piper-voices" ] && echo "   Stimmen:          $HOME/piper-voices  ($(human_size "$HOME/piper-voices"))"
  [ -d "$HOME/.config/tts" ] && echo "   Einstellungen:    $HOME/.config/tts (enthaelt ggf. Ihren Azure-Schluessel)"
  [ -e "$LOCK_FILE" ] && echo "   Sperrdatei:       $LOCK_FILE"
else
  echo "Gemeinsame Teile (Piper-Umgebung, Stimmen) bleiben, weil noch $REMAINING andere Installation(en) uebrig sind."
fi
echo "Nicht angefasst: Systempakete, Swap-Einstellung, Systemprotokolle."

if [ "$DRY" != 1 ] && [ "$YES" != 1 ]; then
  echo
  ask "Fortfahren?" n || { echo "Abgebrochen. Es wurde nichts veraendert."; exit 0; }
fi

# ------------------------------------------------------------ ufw-Regeln entfernen
remove_ufw_port() {
  local port="$1" nums num
  [ -n "$port" ] && [ "$port" != "?" ] || return 0
  command -v ufw >/dev/null 2>&1 || return 0
  sudo ufw status 2>/dev/null | grep -q "Status: active" || return 0
  nums="$(sudo ufw status numbered 2>/dev/null | grep -E "\\b${port}(/tcp)?\\b" | grep -i "ALLOW" | sed -E 's/^\[ *([0-9]+)\].*/\1/' | sort -rn)"
  [ -n "$nums" ] || return 0
  for num in $nums; do run sudo ufw --force delete "$num"; done
  [ "$DRY" = 1 ] || ok "Firewall-Regel(n) fuer Port $port entfernt"
}

# ------------------------------------------------------------ Entfernen
for i in "${SELECT[@]}"; do
  IFS='|' read -r n s a e d p u <<< "${INSTALLS[$i]}"
  say "Entferne Installation \"$n\""
  if [ -n "$s" ]; then
    run sudo systemctl disable --now "$s" 2>/dev/null || true
    run sudo rm -f -- "$SYSTEMD_DIR/$s.service"
    run sudo systemctl daemon-reload
    run sudo systemctl reset-failed "$s" 2>/dev/null || true
    [ "$DRY" = 1 ] || ok "Dienst $s entfernt"
  fi
  remove_ufw_port "$p"
  if [ -n "$EXPORT_DIR" ] && [ -d "$d/outputs" ] && [ "$KEEP_DATA" != 1 ]; then
    run mkdir -p -- "$EXPORT_DIR"
    if [ "$DRY" = 1 ]; then echo "   [Probelauf] fertige Hoerbuecher aus $d/outputs nach $EXPORT_DIR kopieren"
    else
      cnt=0
      while IFS= read -r -d '' f; do cp -n -- "$f" "$EXPORT_DIR/" && cnt=$((cnt + 1)); done \
        < <(find "$d/outputs" -mindepth 2 -maxdepth 2 -type f \( -iname '*.mp3' -o -iname '*.m4a' -o -iname '*.opus' -o -iname '*.wav' -o -iname '*.m3u' -o -iname '*.7z' \) -print0 2>/dev/null)
      ok "$cnt Datei(en) nach $EXPORT_DIR kopiert"
    fi
  fi
  safe_remove_dir "$a" app
  if [ "$KEEP_DATA" != 1 ] && [ -d "$d" ]; then
    if [ "$YES" = 1 ] || [ "$DRY" = 1 ] || ask "Datenordner $d mit allen Auftraegen und Hoerbuechern ($(human_size "$d")) LOESCHEN? Das ist endgueltig." n; then
      safe_remove_dir "$d" data
    else
      echo "Datenordner bleibt erhalten: $d"
    fi
  fi
done
for d in "${LOOSE_DATA[@]:-}"; do
  [ -n "$d" ] || continue
  if [ "$KEEP_DATA" != 1 ] && { [ "$YES" = 1 ] || [ "$DRY" = 1 ] || ask "Datenordner ohne Programm $d ($(human_size "$d")) LOESCHEN?" n; }; then
    if [ "$ALL" = 1 ] || [ "$REMOVE_SHARED" = 1 ] || [ "$YES" != 1 ]; then safe_remove_dir "$d" data; fi
  fi
done

if [ "$REMOVE_SHARED" = 1 ]; then
  say "Entferne gemeinsame Teile"
  if [ -d "$HOME/piper-env" ] && { [ "$YES" = 1 ] || ask "Piper-Umgebung $HOME/piper-env entfernen?" j; }; then safe_remove_dir "$HOME/piper-env" shared; fi
  if [ -d "$HOME/piper-voices" ] && { [ "$YES" = 1 ] || ask "Stimmen in $HOME/piper-voices entfernen?" j; }; then safe_remove_dir "$HOME/piper-voices" shared; fi
  if [ -d "$TTS_ROOT_DEFAULT" ] && { [ "$YES" = 1 ] || ask "Stimmen und Programme in $TTS_ROOT_DEFAULT entfernen? Andere Programme, die /opt/tts benutzen, funktionieren dann nicht mehr." j; }; then
    if [ -f "$TTS_ROOT_DEFAULT/bin/tts" ] || [ -d "$TTS_ROOT_DEFAULT/voices" ] || [ -d "$TTS_ROOT_DEFAULT/venv" ]; then
      safe_remove_dir "$TTS_ROOT_DEFAULT" shared sudo
    else warn "$TTS_ROOT_DEFAULT sieht nicht nach der doc2audio-Sprachumgebung aus, nicht geloescht."; fi
  fi
  if [ -d "$HOME/.config/tts" ] && { [ "$YES" = 1 ] || ask "Einstellungen $HOME/.config/tts entfernen (enthaelt ggf. Ihren Azure-Schluessel)?" j; }; then safe_remove_dir "$HOME/.config/tts" shared; fi
  [ -e "$LOCK_FILE" ] && run rm -f -- "$LOCK_FILE"
fi

# ------------------------------------------------------------ Systempakete (nur auf Wunsch)
if [ "$PURGE_PKGS" = 1 ] && [ "$REMOVE_SHARED" = 1 ]; then
  say "Mitinstallierte Systempakete"
  echo "Diese Pakete hat das Installationsskript bei Bedarf mitinstalliert. Viele werden auch von anderen Programmen"
  echo "benutzt (z. B. ffmpeg, poppler-utils, curl). Entfernen Sie nur, was Sie sicher nicht brauchen."
  for grp in "ocrmypdf tesseract-ocr-deu tesseract-ocr-frk tesseract-ocr-script-frak:Texterkennung (ocrmypdf, Tesseract)" \
             "7zip p7zip-full:7-Zip (verschluesselte Archive)" "calibre pandoc:Calibre und Pandoc (zusaetzliche Dateiformate)" \
             "qpdf:qpdf (PDF-Pruefung)"; do
    pk="${grp%%:*}"; desc="${grp#*:}"; have=""
    for pkg in $pk; do dpkg -s "$pkg" >/dev/null 2>&1 && have="$have $pkg"; done
    [ -n "$have" ] || continue
    # Systempakete werden NIE ohne ausdrueckliche Antwort entfernt (auch nicht mit --yes): andere Programme koennten sie brauchen
    if [ -t 0 ]; then
      read -r -p "$desc entfernen ($have )? [j/N] " a_pkg
      if [[ "$a_pkg" =~ ^[jJyY] ]]; then run sudo apt-get remove -y $have; fi
    else
      echo "   $desc ($have ) bleibt: Rueckfrage nicht moeglich (kein Terminal)."
    fi
  done
  echo "Danach kann 'sudo apt autoremove' nicht mehr gebrauchte Abhaengigkeiten entfernen."
fi

say "Fertig"
[ "$DRY" = 1 ] && echo "Das war nur ein Probelauf, es wurde nichts veraendert." || ok "Doc2AudIO wurde wie gewuenscht entfernt."
echo "Hinweise: Die Swap-Groesse (dphys-swapfile) wurde vom Installationsskript angepasst und wird hier nicht zurueckgesetzt."
echo "          Alte Eintraege im Systemprotokoll bleiben bestehen (sudo journalctl --vacuum-time=1d loescht sie)."
exit 0
