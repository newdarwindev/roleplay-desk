#!/bin/bash
# Use a disposable X server, its own D-Bus session and an isolated XFCE configuration.
set -euo pipefail
export XDG_CONFIG_HOME="$1/config" XDG_CACHE_HOME="$1/cache" XDG_RUNTIME_DIR="$1/run" XDG_DATA_HOME="$1/data"
mkdir -p "$XDG_CONFIG_HOME" "$XDG_CACHE_HOME" "$XDG_RUNTIME_DIR" "$XDG_DATA_HOME"
chmod 700 "$XDG_RUNTIME_DIR"
xfwm4 --compositor=off >"$1/wm.log" 2>&1 &
wm=$!
trap 'kill "$wm" 2>/dev/null || true' EXIT
for n in {1..50}; do wmctrl -m >/dev/null 2>&1 && break; sleep .1;done
xfconf-query -c xfwm4 -p /general/workspace_count -n -t int -s 1
xfconf-query -c xfwm4 -p /general/workspace_names -n -a -t string -s "Test"
gdbus call --session --dest org.a11y.Bus --object-path /org/a11y/bus --method org.freedesktop.DBus.Properties.Set org.a11y.Status IsEnabled '<true>'
export NO_AT_BRIDGE=0
"$HOME/.roleplay-venv/bin/python" -B tests/desktop.py
