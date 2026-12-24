#!/bin/bash
# Compile the production AppKit menu with test callbacks, no capture or recorder.
set -euo pipefail
[[ "$RUNNER_ENVIRONMENT" == github-hosted && "$GITHUB_ACTIONS" == true && "$RUNNER_OS" == macOS ]]
mkdir -p build/guide-menu build/shots/mac
python3 - <<'PY'
from pathlib import Path
native=Path("src/main.swift").read_text()
start="    icon.menu = menu"
assert native.count(start)==1
# Stop initialization before global shortcuts, permission checks, network or app commands.
native=native.replace("    describePermissions()\n    menu.addItem", "    menu.addItem")
native=native.replace(start,"    captureMenus(menu, requests, connection, permissions, resetItem)\n    return\n"+start)
Path("build/guide-menu/main.swift").write_text(native)
PY
swiftc -swift-version 5 -target arm64-apple-macos15.0 build/guide-menu/main.swift tests/guide_menu.swift -o build/guide-menu/capture
build/guide-menu/capture "$PWD/build/shots/mac" "$(cat VERSION)"
