// Invoked by the screenshot build only. Draw the app's actual NSMenu in a
// disposable hosted macOS runner. No screen-wide snapshots or real sessions.
import AppKit

@MainActor
private func ownWindows() -> Set<Int> {
  let windows =
    CGWindowListCopyWindowInfo(
      [.optionOnScreenOnly, .excludeDesktopElements],
      kCGNullWindowID) as? [[String: Any]] ?? []
  return Set(
    windows.compactMap { info -> Int? in
      guard
        info[kCGWindowOwnerPID as String] as? Int == Int(ProcessInfo.processInfo.processIdentifier),
        let bounds = info[kCGWindowBounds as String] as? [String: CGFloat],
        let width = bounds["Width"], let height = bounds["Height"],
        width >= 170 && width <= 720 && height > 55 && height < 760
      else { return nil }
      return info[kCGWindowNumber as String] as? Int
    })
}

@MainActor
private final class MenuShot: NSObject {
  let menu: NSMenu
  let file: URL
  let existing: Set<Int>

  init(_ menu: NSMenu, file: URL) {
    self.menu = menu
    self.file = file
    self.existing = ownWindows().union(
      NSApp.windows.filter { $0.isVisible }.map { $0.windowNumber })
  }

  @objc func save() {
    defer { menu.cancelTracking() }
    let candidates = NSApp.windows.filter {
      $0.isVisible && !existing.contains($0.windowNumber) && $0.frame.width >= 180
        && $0.frame.height > 55 && $0.frame.width <= 720 && $0.frame.height < 760
    }
    let window = candidates.max(by: { $0.frame.height < $1.frame.height })
    // Some AppKit releases omit popup windows from NSApp.windows. Accept a
    // WindowServer ID only for a new on-screen window owned by this process.
    guard let number = window?.windowNumber ?? ownWindows().subtracting(existing).first else {
      fatalError("No private menu window appeared")
    }
    let shot = Process()
    shot.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
    shot.arguments = ["-x", "-o", "-l", String(number), file.path]
    try? shot.run()
    if shot.isRunning { shot.waitUntilExit() }
    if (try? Data(contentsOf: file).count) ?? 0 < 3000 {
      guard let view = window?.contentView,
        let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds)
      else { fatalError("No AppKit menu view") }
      view.cacheDisplay(in: view.bounds, to: bitmap)
      try! bitmap.representation(using: .png, properties: [:])!.write(to: file)
    }
  }
}

@MainActor
private func captureMenu(_ menu: NSMenu, to file: URL) {
  precondition(ProcessInfo.processInfo.environment["RUNNER_ENVIRONMENT"] == "github-hosted")
  precondition(ProcessInfo.processInfo.environment["GITHUB_ACTIONS"] == "true")
  guard let screen = NSScreen.main else { fatalError("No hosted screen") }
  let shot = MenuShot(menu, file: file)
  let t = Timer(
    timeInterval: 0.55, target: shot, selector: #selector(MenuShot.save),
    userInfo: nil, repeats: false)
  RunLoop.main.add(t, forMode: .common)
  RunLoop.main.add(t, forMode: .eventTracking)
  menu.popUp(
    positioning: nil,
    at: NSPoint(x: screen.visibleFrame.midX - 112, y: screen.visibleFrame.maxY - 60), in: nil)
  guard let picture = NSImage(contentsOf: file), picture.size.width > 170 else {
    fatalError("Menu capture failed")
  }
}

@MainActor
func captureMenus(
  _ menu: NSMenu, _ modes: NSMenu, _ connection: NSMenuItem, _ permissions: NSMenuItem,
  _ reset: NSMenuItem
) {
  let directory = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
  let version = CommandLine.arguments[2]
  menu.items[0].title = "Roleplay Desk  " + version
  connection.title = "Strix · connected via HTTPS · 7 ms"
  permissions.title = "Mic —    Screen —    Editing —"
  reset.isEnabled = false
  NSApp.setActivationPolicy(.accessory)
  NSApp.activate(ignoringOtherApps: true)
  captureMenu(menu, to: directory.appendingPathComponent("permissions.png"))
  permissions.title = "Mic ✓    Screen ✓    Editing ✓"
  reset.isEnabled = true
  connection.title = "Strix · session active · 7 ms"
  captureMenu(menu, to: directory.appendingPathComponent("menu.png"))
  // Use the same menu items in their own popup so the whole list is readable.
  menu.items.first(where: { $0.submenu == modes })?.submenu = nil
  captureMenu(modes, to: directory.appendingPathComponent("modes.png"))
  exit(0)
}
