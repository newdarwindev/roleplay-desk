#!/bin/bash
# Build just the production menu. The hosted Mac needs no recorder SDK,
# microphone, network probe, shortcuts, status log or interview data.
set -euo pipefail
mkdir -p build/guide-menu
swiftc -swift-version 5 src/CaptureSafety.swift tests/capture_safety.swift -o build/guide-menu/check-safety
build/guide-menu/check-safety
python3 - <<'PY'
from pathlib import Path

native = Path("src/main.swift").read_text()

def extract(start, end):
    assert native.count(start) == native.count(end) == 1
    return native[native.index(start):native.index(end)]

items = extract("  let resetItem = NSMenuItem(", "  let guide = URL(")
menu = extract("    let menu = NSMenu()", "    icon.menu = menu")
assert menu.count("    describePermissions()\n") == 1
menu = menu.replace("    describePermissions()\n", "")
assert "NSMenu()" in menu and "menu.addItem(resetItem)" in menu
Path("build/guide-menu/main.swift").write_text("""import AppKit

final class MenuDelegate: NSObject, NSApplicationDelegate {
  @objc func performDesk(_ item: NSMenuItem) {}
  @objc func resetProblem() {}
  @objc func copyRequest(_ item: NSMenuItem) {}
  @objc func openGuide() {}
  @objc func openPractice() {}
  @objc func check() {}
  @objc func editing() {}
  @objc func trustBrowser() {}
  @objc func health() {}
  @objc func show() {}
  @objc func toggle() {}
  @objc func quit() {}
""" + items + """
  func applicationDidFinishLaunching(_ notification: Notification) {
""" + menu + """
    captureMenus(menu, requests, connection, permissions, resetItem)
  }
}
let app = NSApplication.shared
// The guide displays transparent menu captures on a light background.
app.appearance = NSAppearance(named: .aqua)
let delegate = MenuDelegate()
app.delegate = delegate
app.run()
""")
PY
swiftc -swift-version 5 build/guide-menu/main.swift tests/guide_menu.swift -o build/guide-menu/capture
if [[ "${1:-}" == --compile-only ]]; then exit 0; fi
[[ "$RUNNER_ENVIRONMENT" == github-hosted && "$GITHUB_ACTIONS" == true && "$RUNNER_OS" == macOS ]]
mkdir -p build/shots/mac
build/guide-menu/capture "$PWD/build/shots/mac" "$(cat VERSION)"
