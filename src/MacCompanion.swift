import AppKit
import WebKit

/// This local control pipe never handles audio. Closing a view cannot stop capture.
final class MacCompanion: NSObject, WKNavigationDelegate, NSWindowDelegate {
  let resources: URL
  let field: MacField
  var status: (String) -> Void
  var available = [String]()
  var canFloat = true
  private var helper: Process?
  private var commands: Pipe?
  private var panel: NSPanel?
  private var web: WKWebView?
  private var requested = false
  private var copiedAt: Int?
  private var generation = UUID()

  init(resources: URL, status: @escaping (String) -> Void) {
    self.resources = resources
    self.status = status
    self.field = MacField(resources: resources)
    super.init()
  }

  func act(_ action: String) {
    switch action {
    case "overlay":
      if panel?.isVisible == true || requested {
        requested = false
        panel?.close()
        status("Floating view closed")
        return
      }
      guard canFloat else {
        status("Floating view unavailable during capture")
        return
      }
      requested = true
      send(action)
    case "next", "edit":
      status(field.step(edit: action == "edit"))
    case "copy", "run", "browser", "trust":
      send(action)
    default: break
    }
  }

  func reset() {
    field.stage("", slips: false)
    // Only retire Desk's last pasteboard item. A subsequent copy, even
    // one containing the same text, belongs to the user.
    if let copiedAt, NSPasteboard.general.changeCount == copiedAt {
      NSPasteboard.general.clearContents()
    }
    copiedAt = nil
  }

  func windowWillClose(_ notification: Notification) {
    guard let window = notification.object as? NSPanel, window === panel else { return }
    requested = false
    web?.navigationDelegate = nil
    web?.stopLoading()
    web?.loadHTMLString("", baseURL: nil)
    window.contentView = nil
    window.delegate = nil
    web = nil
    panel = nil
  }

  func suspendFloatingView() {
    canFloat = false
    requested = false
    panel?.close()
  }

  func expire() {
    reset()
    suspendFloatingView()
    canFloat = true
    if helper?.isRunning == true { send("expire") }
  }

  func stop() {
    generation = UUID()
    try? commands?.fileHandleForWriting.close()
    commands = nil
    if helper?.isRunning == true { helper?.terminate() }
    helper = nil
  }

  private func send(_ command: String) {
    do {
      if helper?.isRunning != true {
        stop()
        let run = generation
        let task = Process()
        let input = Pipe()
        let output = Pipe()
        task.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        task.arguments = ["-B", resources.appendingPathComponent("scripts/companion.py").path]
        task.standardInput = input
        task.standardOutput = output
        task.standardError = FileHandle.nullDevice
        try task.run()
        commands = input
        helper = task
        DispatchQueue.global(qos: .userInitiated).async {
          var buffer = Data()
          while true {
            let bytes = output.fileHandleForReading.availableData
            if bytes.isEmpty { break }
            buffer.append(bytes)
            while let end = buffer.firstIndex(of: 10) {
              let line = buffer[..<end]
              buffer.removeSubrange(...end)
              guard let record = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any]
              else { continue }
              DispatchQueue.main.async {
                if self.generation == run { self.receive(record) }
              }
            }
          }
          DispatchQueue.main.async {
            if self.generation == run {
              self.requested = false
              self.panel?.close()
              self.reset()
              self.status("Local view unavailable")
            }
          }
        }
        try input.fileHandleForWriting.write(
          contentsOf: Data(("keys " + available.joined(separator: " ") + "\n").utf8))
      }
      try commands?.fileHandleForWriting.write(contentsOf: Data((command + "\n").utf8))
    } catch {
      requested = false
      stop()
      status("Local view unavailable")
    }
  }

  private func receive(_ record: [String: Any]) {
    if record["clear"] as? Bool == true { reset() }
    if let code = record["copy"] as? String {
      let clipboard = NSPasteboard.general
      clipboard.clearContents()
      if clipboard.setString(code, forType: .string) {
        copiedAt = clipboard.changeCount
        field.stage(code, slips: record["slips"] as? Bool == true)
        status("Copied · ⌃⌥N word · ⌃⌥M edit")
      } else {
        reset()
        status("Clipboard unavailable")
      }
    }
    if let message = record["message"] as? String, message != "Copied" {
      status(String(message.prefix(75)))
    }
    guard let destination = record["show"] as? String, let raw = record["url"] as? String,
      let url = URL(string: raw), url.user == nil, url.password == nil, url.path == "/",
      url.query == nil, let invitation = url.fragment,
      invitation.range(of: #"^[A-Za-z0-9_-]{43}$"#, options: .regularExpression) != nil
    else { return }
    if destination == "browser" {
      // Safari honors the hostname-specific login Keychain trust. Never open
      // the local floating panel in an external browser.
      guard url.scheme == "https", url.host == "roleplay-desk.local", url.port == 47652,
        let safari = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.apple.Safari")
      else {
        status("Check Safari and Strix")
        return
      }
      NSWorkspace.shared.open(
        [url], withApplicationAt: safari, configuration: NSWorkspace.OpenConfiguration()
      ) { app, error in
        DispatchQueue.main.async {
          self.status(app != nil && error == nil ? "Browser view opened" : "Check Safari")
        }
      }
    } else if destination == "overlay" && requested && canFloat && url.scheme == "http"
      && url.host == "127.0.0.1" && url.port != nil
    {
      requested = false
      float(url)
    }
  }

  func float(_ url: URL) {
    let area = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1024, height: 768)
    let width = min(690, area.width * 0.52)
    let height = min(580, area.height * 0.72)
    let frame = NSRect(
      x: area.maxX - width - 20, y: area.maxY - height - 20,
      width: width, height: height)
    let window =
      panel
      ?? NSPanel(
        contentRect: frame,
        styleMask: [.titled, .closable, .resizable, .nonactivatingPanel, .utilityWindow],
        backing: .buffered, defer: false)
    window.title = "Roleplay Desk  ·  Other screen shares may show this window"
    window.delegate = self
    window.isReleasedWhenClosed = false
    window.hidesOnDeactivate = false
    window.level = .floating
    window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
    window.minSize = NSSize(width: 430, height: 350)
    window.alphaValue = 0.91
    window.appearance = NSAppearance(named: .darkAqua)
    let config = WKWebViewConfiguration()
    config.websiteDataStore = .nonPersistent()
    let view = WKWebView(frame: .zero, configuration: config)
    view.navigationDelegate = self
    view.allowsLinkPreview = false
    window.contentView = view
    view.load(URLRequest(url: url))
    panel = window
    web = view
    window.orderFrontRegardless()
    status("Floating view opened · may appear in shares")
  }

  func webView(
    _ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
    decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
  ) {
    guard action.targetFrame?.isMainFrame == true, let url = action.request.url,
      url.scheme == "http", url.host == "127.0.0.1", url.path == "/",
      action.navigationType == .other
    else {
      decisionHandler(.cancel)
      return
    }
    decisionHandler(.allow)
  }

  func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
    webView.evaluateJavaScript(
      "typeof window.renderDesk === 'function' && document.body.classList.contains('companion')"
    ) { ready, _ in
      if self.web === webView {
        self.status(ready as? Bool == true ? "Floating view loaded" : "Check the local view")
      }
    }
  }
}
