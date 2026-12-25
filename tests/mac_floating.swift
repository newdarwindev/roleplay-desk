// Exercise the real floating window against only the local fictional test server.
// WKWebView takes a snapshot of its own contents. No screen permission is needed.
import AppKit
import WebKit

@main
final class FloatingViewCheck: NSObject, NSApplicationDelegate {
  var companion: MacCompanion?
  var attempts = 0
  var checking = false

  static func main() {
    let app = NSApplication.shared
    let controller = FloatingViewCheck()
    app.setActivationPolicy(.accessory)
    app.delegate = controller
    withExtendedLifetime(controller) { app.run() }
  }

  func applicationDidFinishLaunching(_ notification: Notification) {
    guard let line = readLine(), let url = URL(string: line), url.host == "127.0.0.1",
      url.path == "/", url.scheme == "http", url.fragment?.count == 43
    else { exit(2) }
    let ui = MacCompanion(resources: Bundle.main.bundleURL) { print($0) }
    companion = ui
    ui.prepareForCapture()
    precondition(!ui.canFloat, "wait until the capture filter is known")
    guard let stableID = ui.captureWindowNumber else {
      fatalError("the prepared, empty panel must have a window number")
    }
    ui.allowFloatingView(only: stableID &+ 1)
    precondition(!ui.canFloat, "a replacement window is outside the filter")
    ui.allowFloatingView(only: stableID)
    precondition(ui.canFloat)
    ui.float(url)
    Timer.scheduledTimer(withTimeInterval: 0.3, repeats: true) { timer in
      self.attempts += 1
      if self.attempts > 45 {
        print("WebKit never showed the example")
        exit(3)
      }
      guard !self.checking,
        let panel = NSApp.windows.compactMap({ $0 as? NSPanel }).first(where: {
          $0.contentView is WKWebView
        }),
        panel.isVisible, panel.level == .floating, panel.alphaValue > 0.8, panel.alphaValue < 1,
        let view = panel.contentView as? WKWebView
      else { return }
      self.checking = true
      view.evaluateJavaScript(
        """
        !!(document.querySelector('#spoken strong') &&
          document.querySelector('.katex-html') &&
          document.querySelector('.example [data-action=run]:enabled') &&
          document.querySelector('.example code.hljs') &&
          document.fonts.status === 'loaded' && location.hash === '')
        """
      ) { ready, error in
        guard ready as? Bool == true else {
          self.checking = false
          return
        }
        timer.invalidate()
        view.takeSnapshot(with: nil) { image, error in
          guard let image, let data = image.tiffRepresentation,
            let bitmap = NSBitmapImageRep(data: data),
            let png = bitmap.representation(using: .png, properties: [:]), png.count > 10000
          else { exit(4) }
          do {
            try png.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
            ui.act("overlay")
            precondition(!panel.isVisible && panel.contentView == nil)
            precondition(view.navigationDelegate == nil)
            precondition(ui.captureWindowNumber == stableID && ui.canFloat)
            ui.suspendFloatingView()
            ui.float(url)
            precondition(!panel.isVisible && !ui.canFloat)
            ui.expire()
            precondition(ui.canFloat)
            print("AppKit panel identity, suppression and WKWebView checked")
            exit(0)
          } catch { exit(5) }
        }
      }
    }
  }
}
