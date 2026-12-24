#!/bin/bash
# Bring forward only the window registered by the local display process.
set -euo pipefail
export DISPLAY="${DISPLAY:-:0}"
systemctl --user start roleplay-panel.service
for n in {1..54}; do
  if [[ -s panel-window.json ]]; then
    read -r id target pid < <(python3 -c 'import json; v=json.load(open("panel-window.json")); print(v["window"],v["desktop"],v["pid"])')
    if [[ "$id" =~ ^0x[[:xdigit:]]+$ && "$target" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null && wmctrl -l | grep -F "$id" | grep -q 'Roleplay Desk · Workspace'; then
      wmctrl -ir "$id" -t "$target"
      wmctrl -s "$target"
      wmctrl -ia "$id"
      wmctrl -ir "$id" -b add,fullscreen
      exit 0
    fi
  fi
  sleep .1
done
echo "The local Roleplay Desk display is unavailable" >&2
exit 1
