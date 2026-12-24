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
for tool in avahi-publish-address systemctl ip openssl tmux kitty wmctrl; do command -v "$tool" >/dev/null; done
test -x "$HOME/.roleplay-venv/bin/python"
test -e "$HOME/roleplay-desk/reference.wav"
mkdir -p "$HOME/.config/systemd/user" "$root/releases" "$HOME/roleplay-desk" build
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
  git archive "$revision" VERSION src deploy | tar -xf - -C "$stage"
  mv "$stage" "$dest"
fi
activate() {
  ln -s "$1" "$root/.switch-$$"
  mv -Tf "$root/.switch-$$" "$root/current"
  install -m 600 "$root/current/deploy/roleplay-desk.service" "$HOME/.config/systemd/user/"
  systemctl --user daemon-reload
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
"$HOME/.roleplay-venv/bin/python" tests/live_http.py "$HOME/roleplay-desk/reference.wav"
echo "$revision" > build/revision
trap - ERR
echo "HTTPS controller deployed, speech tested and worker stopped."
