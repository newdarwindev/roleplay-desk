#!/bin/bash
# Bring forward only the window registered by the local display process.
set -euo pipefail
export DISPLAY="${DISPLAY:-:0}"
systemctl --user start roleplay-panel.service
exec /usr/bin/python3 -B "$(dirname "$0")/workspace.py" --activate-panel
