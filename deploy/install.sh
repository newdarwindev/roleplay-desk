#!/bin/bash
# Runs on the trusted Strix runner as the graphical desktop user.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
revision=$(git rev-parse HEAD)
root="$HOME/.local/share/roleplay-desk"
dest="$root/releases/$revision"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$UID}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"
export DISPLAY="${DISPLAY:-:0}"
for tool in avahi-publish-address systemctl ip openssl npm chromium xclip wmctrl xprop xfconf-query bwrap node gcc g++ sqlite3 prlimit; do
  command -v "$tool" >/dev/null || { echo "Missing Strix dependency: $tool" >&2; exit 1; }
done
test -x "$HOME/.roleplay-venv/bin/python"
/usr/bin/python3 -c 'import Xlib'
test -e "$HOME/roleplay-desk/reference.wav"
mkdir -p "$HOME/.config/autostart" "$HOME/.config/systemd/user" "$root/releases" "$HOME/roleplay-desk" build
deploy/certificate.sh "$root/tls/identity"
install -m 644 "$root/tls/identity/trust.pem" build/server.pem
if systemctl --user is-active --quiet roleplay-desk.service; then
  previous_cert="$root/tls/identity/trust.pem"
  if ! grep -q 'tls/identity/' "$root/current/deploy/start.sh"; then previous_cert="$root/tls/server.pem"; fi
  curl -fsS --max-time 5 --cacert "$previous_cert" https://roleplay-desk.local:47652/v1/health >build/previous-health.json
  python3 -c 'import json; assert json.load(open("build/previous-health.json"))["busy"] is False, "Active take. Retry after it stops."'
fi
previous=$(readlink "$root/current" || true)
if [[ ! -d "$dest" ]]; then
  stage=$(mktemp -d "$root/releases/stage.XXXXXXXX")
  git archive "$revision" VERSION src deploy panel mock/questions.json | tar -xf - -C "$stage"
  npm ci --prefix "$stage/panel" --ignore-scripts --no-audit --no-fund
  npm run build --prefix "$stage/panel"
  mv "$stage" "$dest"
fi
activate() {
  ln -s "$1" "$root/.switch-$$"
  mv -Tf "$root/.switch-$$" "$root/current"
  install -m 600 "$root/current/deploy/roleplay-desk.service" "$HOME/.config/systemd/user/"
  if [[ -f "$root/current/deploy/roleplay-panel.service" ]]; then
    install -m 600 "$root/current/deploy/roleplay-panel.service" "$HOME/.config/systemd/user/"
    install -m 600 "$root/current/deploy/roleplay-desk.desktop" "$HOME/.config/autostart/"
  elif [[ -f "$HOME/.config/systemd/user/roleplay-panel.service" ]]; then
    systemctl --user stop roleplay-panel.service
    mv "$HOME/.config/autostart/roleplay-desk.desktop" "$root/rolled-back.desktop"
  fi
  systemctl --user daemon-reload
  if [[ -f "$root/current/deploy/roleplay-panel.service" ]]; then
    systemctl --user restart roleplay-panel.service
  fi
  systemctl --user enable roleplay-desk.service
  systemctl --user restart roleplay-desk.service
}
rollback() {
  trap - ERR
  echo "Deployment verification failed" >&2
  if [[ -n "$previous" && -d "$previous" ]]; then
    activate "$previous"
  else
    systemctl --user stop roleplay-desk.service
  fi
  exit 1
}
trap rollback ERR
activate "$dest"
for try in {1..30}; do
  if curl -fsS --max-time 3 --cacert build/server.pem https://roleplay-desk.local:47652/v1/health >build/health.json 2>/dev/null; then break; fi
  sleep 1
done
python3 -c 'import json; data=json.load(open("build/health.json")); assert data["version"]==open("VERSION").read().strip() and not data["busy"]'
# The public browser entry point must serve the renderer without session data.
curl -fsS --max-time 5 --cacert build/server.pem https://roleplay-desk.local:47652/ >build/start-page.html
cmp "$dest/panel/index.html" build/start-page.html
curl -fsS --max-time 5 --cacert build/server.pem https://roleplay-desk.local:47652/companion.js >build/desk-browser.js
cmp "$dest/panel/companion.js" build/desk-browser.js
"$HOME/.roleplay-venv/bin/python" tests/live_http.py "$HOME/roleplay-desk/reference.wav"
systemctl --user is-active --quiet roleplay-panel.service
"$HOME/.roleplay-venv/bin/python" tests/read_along.py
"$HOME/.roleplay-venv/bin/python" tests/bank_speech.py > build/bank.jsonl
test "$(wc -l <build/bank.jsonl)" -eq 100
echo "All 100 spoken prompts verified via HTTPS."
echo "$revision" > build/revision
trap - ERR
echo "HTTPS controller deployed, speech tested and worker stopped."
