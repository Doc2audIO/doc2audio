#!/usr/bin/env bash
# Deinstallation in einer nachgebauten Umgebung (eigenes HOME, Attrappen fuer systemctl/ufw/sudo/apt).
source "$(dirname "$0")/lib.sh"
SCRIPT="$REPO/uninstall-doc2audio.sh"

mkenv() {
  T="$(mktemp -d)"; export HOME="$T/home"; export SYSTEMD_DIR="$T/systemd"; export TTS_ROOT="$T/opt/tts"; export DOC2AUDIO_LOCKDIR="$T/tmp"
  mkdir -p "$HOME" "$SYSTEMD_DIR" "$TTS_ROOT/bin" "$TTS_ROOT/voices/piper" "$DOC2AUDIO_LOCKDIR" "$T/bin" "$HOME/.config/tts" "$HOME/piper-env/bin" "$HOME/piper-voices"
  touch "$TTS_ROOT/bin/tts" "$HOME/.config/tts/azure.env" "$DOC2AUDIO_LOCKDIR/doc2audio-heavy.lock"
  mkdir -p "$HOME/doc2audio" "$HOME/doc2audio-data/outputs/job1" "$HOME/doc2audio-data/uploads"
  touch "$HOME/doc2audio/doc2audio.py" "$HOME/doc2audio/webui.py"; echo 'PORT=8080' > "$HOME/doc2audio/webui.env"
  echo "audio" > "$HOME/doc2audio-data/outputs/job1/Buch - Stimme.mp3"; echo '{}' > "$HOME/doc2audio-data/outputs/job1/meta.json"
  mkdir -p "$HOME/doc2audio-international" "$HOME/doc2audio-data-international/outputs/job2"
  touch "$HOME/doc2audio-international/doc2audio.py" "$HOME/doc2audio-international/webui.py"
  printf 'PORT=8081\nDOC2AUDIO_INSTANCE=international\nDOC2AUDIO_DATA=%s\n' "$HOME/doc2audio-data-international" > "$HOME/doc2audio-international/webui.env"
  echo "audio2" > "$HOME/doc2audio-data-international/outputs/job2/Zweit.m4a"
  unit() { printf '[Unit]\nDescription=PDF zu MP3\n[Service]\nUser=%s\nWorkingDirectory=%s\nEnvironmentFile=%s\nExecStart=%s/piper-env/bin/python webui.py\n' "$(id -un)" "$2" "$3" "$HOME" > "$SYSTEMD_DIR/$1.service"; }
  unit doc2audio "$HOME/doc2audio" "$HOME/doc2audio/webui.env"; unit doc2audio-international "$HOME/doc2audio-international" "$HOME/doc2audio-international/webui.env"
  # Fremdes, das NICHT angefasst werden darf
  mkdir -p "$HOME/doc2audio-notes" "$HOME/doc2audio-data-fremd/dokumente"; echo wichtig > "$HOME/doc2audio-notes/a.txt"; echo wichtig > "$HOME/doc2audio-data-fremd/dokumente/b.txt"
  printf '[Service]\nExecStart=/usr/bin/backup\n' > "$SYSTEMD_DIR/doc2audio-backup.service"
  printf '#!/bin/sh\nexec "$@"\n' > "$T/bin/sudo"
  printf '#!/bin/sh\necho "systemctl $*" >> "%s/calls.log"\nexit 0\n' "$T" > "$T/bin/systemctl"
  cat > "$T/bin/ufw" <<'UFW'
#!/bin/sh
LOG="$(dirname "$0")/../calls.log"
case "$1 $2" in
  "status numbered") printf 'Status: active\n\n     To                         Action      From\n     --                         ------      ----\n[ 1] 22/tcp                     ALLOW IN    Anywhere\n[ 2] 8080/tcp                   ALLOW IN    192.168.178.0/24\n[ 3] 8081/tcp                   ALLOW IN    192.168.178.0/24\n' ;;
  "status ") printf 'Status: active\n' ;;
  *) echo "ufw $*" >> "$LOG" ;;
esac
UFW
  printf '#!/bin/sh\nexit 1\n' > "$T/bin/dpkg"; printf '#!/bin/sh\necho "apt-get $*" >> "%s/calls.log"\n' "$T" > "$T/bin/apt-get"
  chmod +x "$T/bin/"*; export PATH="$T/bin:$PATH"; touch "$T/calls.log"
}
snap() { (cd "$T" && find home opt systemd tmp -mindepth 1 | sort | md5sum | cut -c1-8); }
gone() { [ ! -e "$1" ]; }
stays() { [ -e "$1" ]; }
RUN() { UNINSTALL_ALLOW_ROOT=1 bash "$SCRIPT" "$@" 2>&1; }

echo "=== Probelauf"
mkenv; before=$(snap); out=$(RUN --dry-run --all </dev/null); after=$(snap)
check '[ "$before" = "$after" ]' "Probelauf aendert nichts"
check '[ "$(echo "$out" | grep -c "Installation \"")" -ge 2 ]' "Plan nennt beide Installationen"

echo "=== nur eine Instanz, Daten behalten"
mkenv; RUN --instance international --yes --keep-data </dev/null >/dev/null
check 'gone "$HOME/doc2audio-international" && gone "$SYSTEMD_DIR/doc2audio-international.service"' "Instanz: Programm und Dienst entfernt"
check 'stays "$HOME/doc2audio-data-international" && stays "$HOME/doc2audio" && stays "$SYSTEMD_DIR/doc2audio.service"' "Instanz: Daten und Hauptinstallation bleiben"
check 'stays "$HOME/piper-env" && stays "$TTS_ROOT"' "gemeinsame Teile bleiben, solange noch eine Installation uebrig ist"
check 'grep -q "ufw --force delete 3" "$T/calls.log" && ! grep -q "delete 2" "$T/calls.log"' "nur die Firewall-Regel der Instanz (Port 8081) wird entfernt"

echo "=== alles, Daten behalten"
mkenv; RUN --all --yes --keep-data </dev/null >/dev/null
check 'gone "$HOME/doc2audio" && gone "$HOME/doc2audio-international" && stays "$HOME/doc2audio-data" && stays "$HOME/doc2audio-data-international"' "Programme weg, Daten bleiben"
check 'gone "$HOME/piper-env" && gone "$TTS_ROOT" && gone "$HOME/.config/tts" && gone "$DOC2AUDIO_LOCKDIR/doc2audio-heavy.lock"' "gemeinsame Teile werden entfernt, wenn keine Installation uebrig bleibt"

echo "=== alles restlos"
mkenv; RUN --all --yes </dev/null >/dev/null
check 'gone "$HOME/doc2audio" && gone "$HOME/doc2audio-data" && gone "$HOME/doc2audio-data-international" && gone "$HOME/piper-env" && gone "$TTS_ROOT"' "alles ist weg"
check 'stays "$HOME/doc2audio-notes/a.txt" && stays "$HOME/doc2audio-data-fremd/dokumente/b.txt" && stays "$SYSTEMD_DIR/doc2audio-backup.service"' "Fremdes (aehnlich benannte Ordner, fremder Dienst) bleibt unberuehrt"
check '[ "$(grep -c "disable --now" "$T/calls.log")" = 2 ] && [ "$(grep -c "ufw --force delete" "$T/calls.log")" = 2 ] && ! grep -q "delete 1" "$T/calls.log"' "beide Dienste gestoppt, Firewall-Regeln 8080/8081 entfernt, SSH-Regel (22) bleibt"

echo "=== Export der Hoerbuecher"
mkenv; RUN --all --yes --export "$T/export" </dev/null >/dev/null
check '[ "$(ls "$T/export" | wc -l)" = 2 ] && gone "$HOME/doc2audio-data"' "Hoerbuecher werden vor dem Loeschen kopiert"

echo "=== Sicherheitssperren"
mkenv; sed -i "s#^WorkingDirectory=.*#WorkingDirectory=$HOME#" "$SYSTEMD_DIR/doc2audio.service"; printf 'PORT=8080\nDOC2AUDIO_DATA=%s\n' "$HOME" > "$HOME/doc2audio/webui.env"
RUN --all --yes </dev/null >/dev/null
check 'stays "$HOME" && stays "$HOME/doc2audio-notes/a.txt" && stays "$HOME/doc2audio-data-fremd/dokumente/b.txt"' "Home-Verzeichnis als Programm-/Datenordner eingetragen: wird nie geloescht"

echo "=== interaktiv"
mkenv; out=$(printf '1\nj\nn\n' | RUN)
check 'echo "$out" | grep -q "Mehrere Installationen" && gone "$HOME/doc2audio-international" && stays "$HOME/doc2audio" && stays "$HOME/doc2audio-data-international"' "Auswahl 1 entfernt nur diese Installation; Datenordner bleibt bei 'nein'"

echo "=== Sonderfaelle"
mkenv; rm -rf "$TTS_ROOT/bin" "$TTS_ROOT/voices"; mkdir -p "$TTS_ROOT/meine-dateien"; echo x > "$TTS_ROOT/meine-dateien/x"; RUN --all --yes --keep-data </dev/null >/dev/null
check 'stays "$TTS_ROOT/meine-dateien/x"' "Sprachordner ohne die erwarteten Dateien wird nicht geloescht"
mkenv; RUN --all --yes --keep-data --purge-packages </dev/null >/dev/null
check '! grep -q apt-get "$T/calls.log"' "Systempakete werden ohne ausdrueckliche Antwort nie entfernt (auch nicht mit --yes)"
T="$(mktemp -d)"; export HOME="$T/h"; mkdir -p "$HOME" "$T/s"; export SYSTEMD_DIR="$T/s"
out=$(RUN --all --yes </dev/null); check 'echo "$out" | grep -q "keine Doc2AudIO-Installation gefunden"' "nichts gefunden: verstaendliche Meldung"
out=$(bash "$SCRIPT" --dry-run 2>&1 </dev/null); [ "$(id -u)" = 0 ] && check 'echo "$out" | grep -q "nicht als root"' "als root ohne Freigabe: Abbruch"
mkenv; out=$(RUN --yes </dev/null); check 'echo "$out" | grep -q "Fehler"' "--yes bei mehreren Installationen ohne --all/--instance: Abbruch"
finish
