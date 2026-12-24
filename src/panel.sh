#!/bin/bash
# The display stays on Term. A started take brings it forward once.
set -euo pipefail
export DISPLAY="${DISPLAY:-:0}"
code=$(cd "$(dirname "$0")" && pwd)
if ! tmux has-session -t roleplay-display 2>/dev/null; then
  tmux new-session -d -s roleplay-display "kitty --class RoleplayDesk --title RoleplayDesk -o font_size=15 -o background=#081321 -o foreground=#e7effa -o window_padding_width=16 python3 '$code/desk.py'"
fi
for n in {1..40}; do
  id=$(wmctrl -lx | awk '/RoleplayDesk.RoleplayDesk/ {print $1; exit}')
  if [ -n "$id" ]; then
    wmctrl -ir "$id" -t 0
    wmctrl -ir "$id" -b add,maximized_vert,maximized_horz
    wmctrl -s 0
    wmctrl -ia "$id"
    exit
  fi
  sleep .1
done
exit 1
