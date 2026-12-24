#!/bin/bash
# Re-evaluate the LAN address on startup, including after DHCP changes.
set -euo pipefail
root="$HOME/.local/share/roleplay-desk"
iface=${ROLEPLAY_LAN_INTERFACE:-$(ip -4 route show default | awk 'NR==1 {for(i=1;i<=NF;i++) if ($i=="dev") print $(i+1)}')}
test -n "$iface"
cidr=$(ip -4 -o addr show dev "$iface" scope global | awk 'NR==1 {print $4}')
test -n "$cidr"
export DISPLAY="${DISPLAY:-:0}"
avahi-publish-address -R roleplay-desk.local "${cidr%/*}" &
discovery=$!
"$HOME/.roleplay-venv/bin/python" -u "$root/current/src/service.py" "$cidr" \
  "$root/tls/identity/server.pem" "$root/tls/identity/server.key" &
controller=$!
trap 'kill "$controller" "$discovery" 2>/dev/null || true; wait || true' EXIT
while kill -0 "$controller" && kill -0 "$discovery"; do
  sleep 5
  [[ $(ip -4 -o addr show dev "$iface" scope global | awk 'NR==1 {print $4}') == "$cidr" ]] || exit 1
done
exit 1
