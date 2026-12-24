// Invoked by the screenshot build only. Draw the app's actual NSMenu in a
// disposable hosted macOS runner. No screen-wide snapshots or real sessions.
import AppKit

func captureMenu(_ menu: NSMenu, to file: URL) {
  precondition(ProcessInfo.processInfo.environment["RUNNER_ENVIRONMENT"] == "github-hosted")
  precondition(ProcessInfo.processInfo.environment["GITHUB_ACTIONS"] == "true")
  guard let screen = NSScreen.main else { fatalError("No hosted screen") }
  let existing = Set(NSApp.windows.filter { $0.isVisible }.map { $0.windowNumber })
  let t = Timer(timeInterval: 0.55, repeats: false) { _ in
    defer { menu.cancelTracking() }
    let candidates = NSApp.windows.filter {
      $0.isVisible && !existing.contains($0.windowNumber) && $0.frame.width >= 180
        && $0.frame.height > 55 && $0.frame.width <= 720 && $0.frame.height < 760
    }
    guard let window = candidates.max(by: { $0.frame.height < $1.frame.height }) else {
      fatalError("The app menu window did not appear")
    }
    let shot = Process()
    shot.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
    shot.arguments = ["-x", "-o", "-l", String(window.windowNumber), file.path]
    try? shot.run()
    if shot.isRunning { shot.waitUntilExit() }
    if (try? Data(contentsOf: file).count) ?? 0 < 3000 {
      guard let view = window.contentView,
        let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds)
      else { fatalError("No AppKit menu view") }
      view.cacheDisplay(in: view.bounds, to: bitmap)
      try! bitmap.representation(using: .png, properties: [:])!.write(to: file)
    }
  }
  RunLoop.main.add(t, forMode: .common)
  RunLoop.main.add(t, forMode: .eventTracking)
  menu.popUp(
    positioning: nil,
    at: NSPoint(x: screen.visibleFrame.midX - 112, y: screen.visibleFrame.maxY - 60), in: nil)
  guard let picture = NSImage(contentsOf: file), picture.size.width > 170 else {
    fatalError("Menu capture failed")
  }
}

func captureMenus(
  _ menu: NSMenu, _ modes: NSMenu, _ connection: NSMenuItem, _ permissions: NSMenuItem,
  _ reset: NSMenuItem
) {
  let directory = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
  let version = CommandLine.arguments[2]
  menu.items[0].title = "Roleplay Desk  " + version
  connection.title = "Strix · connected via HTTPS · 7 ms"
  permissions.title = "Mic —    Screen —"
  reset.isEnabled = false
  NSApp.setActivationPolicy(.accessory)
  NSApp.activate(ignoringOtherApps: true)
  captureMenu(menu, to: directory.appendingPathComponent("permissions.png"))
  permissions.title = "Mic ✓    Screen ✓"
  reset.isEnabled = true
  connection.title = "Strix · session active · 7 ms"
  captureMenu(menu, to: directory.appendingPathComponent("menu.png"))
  // Use the same menu items in their own popup so the whole list is readable.
  menu.items.first(where: { $0.submenu == modes })?.submenu = nil
  captureMenu(modes, to: directory.appendingPathComponent("modes.png"))
  exit(0)
}
