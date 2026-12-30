import Cocoa

final class LocalDesk: NSObject, NSApplicationDelegate {
  private let captions = LocalCaptions()
  private let icon = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)

  func applicationDidFinishLaunching(_ notification: Notification) {
    icon.button?.title = "Desk Local"
    let menu = NSMenu()
    menu.addItem(
      withTitle: "Open on-device captions", action: #selector(showCaptions),
      keyEquivalent: ""
    ).target = self
    menu.addItem(
      withTitle: "Quit", action: #selector(NSApplication.terminate(_:)),
      keyEquivalent: "q"
    ).target = NSApp
    icon.menu = menu
    captions.show()
  }

  @objc private func showCaptions() {
    captions.show()
  }
}

@main
struct LocalMain {
  static func main() {
    let application = NSApplication.shared
    let delegate = LocalDesk()
    application.delegate = delegate
    application.run()
    withExtendedLifetime(delegate) {}
  }
}
