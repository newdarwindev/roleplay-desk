import AVFoundation
import Carbon
import Cocoa
import ScreenCaptureKit

let home = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(
  "Movies/Roleplay Desk")
try! FileManager.default.createDirectory(
  at: home, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
private let statusLock = NSLock()
func log(_ line: String) {
  // Both the audio queue and the menu write here. Keep the status markers whole.
  statusLock.lock()
  defer { statusLock.unlock() }
  let file = home.appendingPathComponent("status.log")
  if !FileManager.default.fileExists(atPath: file.path) {
    FileManager.default.createFile(
      atPath: file.path, contents: nil, attributes: [.posixPermissions: 0o600])
  }
  if let h = try? FileHandle(forWritingTo: file) {
    h.seekToEndOfFile()
    h.write(Data("\(Date()) \(line)\n".utf8))
    try? h.close()
  }
}
class Desk: NSObject, NSApplicationDelegate, SCStreamOutput, SCRecordingOutputDelegate,
  SCStreamDelegate
{
  let icon = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
  let queue = DispatchQueue(label: "frames")
  var stream: SCStream?
  let sessions = CaptureSessionGate()
  var output: SCRecordingOutput?
  var activeFilter: SCContentFilter?
  var activeDisplaySize: CGSize?
  var bridge: Process?
  var practice: Process?
  var practiceURL: URL?
  var pipe: Pipe?
  var frameStream: SCStream?
  var state = "Ready"
  var dir = home
  var shortcuts = [UInt32: EventHotKeyRef]()
  var feedbackTimer: Timer?
  var pressed = Set<UInt32>()
  lazy var companion = MacCompanion(resources: resources) { [weak self] message in
    self?.feedback.title = message
    self?.icon.button?.toolTip = message
    self?.describePermissions()
    self?.flash(message)
    // Only fixed status labels. Never save clipboard or editor text.
    log(message)
  }
  let resetItem = NSMenuItem(
    title: "Reset problem context    ⌃⌥P", action: #selector(resetProblem), keyEquivalent: "")
  let practiceItem = NSMenuItem(
    title: "Open practice library", action: #selector(openPractice), keyEquivalent: "")
  let feedback = NSMenuItem(
    title: "Paste with ⌘V · Insert in the mock with ⌃⌥V", action: nil, keyEquivalent: "")
  var entries = [NSMenuItem]()
  let commands = ["browser", "overlay", "copy", "run", "next", "edit"]
  var timer: Timer?
  var count = [0, 0]
  let permissions = NSMenuItem(
    title: "Microphone and screen · unchecked", action: nil, keyEquivalent: "")
  let connection = NSMenuItem(title: "Checking Strix…", action: nil, keyEquivalent: "")
  let guide = URL(string: "https://newdarwindev.github.io/roleplay-desk/")!
  let resources = Bundle.main.resourceURL!
  func applicationDidFinishLaunching(_ notification: Notification) {
    signal(SIGPIPE, SIG_IGN)
    let menu = NSMenu()
    menu.autoenablesItems = false
    let version =
      Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
    menu.addItem(withTitle: "Roleplay Desk  " + version, action: nil, keyEquivalent: "")
    connection.isEnabled = false
    permissions.isEnabled = false
    menu.items.first?.isEnabled = false
    menu.addItem(connection)
    menu.addItem(permissions)
    describePermissions()
    menu.addItem(.separator())
    let requests = NSMenu()
    for (index, title) in [
      "1   Short mock + upload", "2   Two-question mock + upload", "3   Real interview + upload",
    ].enumerated() {
      let entry = requests.addItem(
        withTitle: title, action: #selector(copyRequest(_:)), keyEquivalent: "")
      entry.target = self
      entry.tag = index
    }
    let copy = menu.addItem(withTitle: "Copy Codex request", action: nil, keyEquivalent: "")
    copy.submenu = requests
    practiceItem.target = self
    menu.addItem(practiceItem)
    for (title, action) in [
      ("Open usage guide", #selector(openGuide)), ("Check permissions", #selector(check)),
      ("Check Strix", #selector(health)), ("Show recordings", #selector(show)),
    ] {
      menu.addItem(withTitle: title, action: action, keyEquivalent: "").target = self
    }
    menu.addItem(.separator())
    for (index, pair) in [
      ("Open Desk in browser    ⌃⌥B", "safari"),
      ("Toggle floating Desk    ⌃⌥O", "macwindow.on.rectangle"),
      ("Copy snippet    ⌃⌥C", "doc.on.doc"),
      ("Execute on Strix    ⌃⌥E", "play"),
      ("Type next word    ⌃⌥N", "text.cursor"),
      ("Edit selection    ⌃⌥M", "pencil.line"),
    ].enumerated() {
      if index == 2 { menu.addItem(.separator()) }
      let item = menu.addItem(
        withTitle: pair.0, action: #selector(performDesk(_:)), keyEquivalent: "")
      item.target = self
      item.tag = index
      item.image = NSImage(systemSymbolName: pair.1, accessibilityDescription: nil)
      entries.append(item)
    }
    entries[0].toolTip = "Open https://roleplay-desk.local:47652/ in Safari."
    entries[1].toolTip = "Other apps may include this panel in their screen shares."
    entries[2].toolTip = "Copy a complete example. Use ⌘V to paste it."
    entries[4].toolTip = "Place the cursor in the mock editor and press once per word or operator."
    entries[5].toolTip = "Select the old code and press once per change."
    let grant = menu.addItem(
      withTitle: "Set up text editing…", action: #selector(editing), keyEquivalent: "")
    grant.target = self
    grant.toolTip =
      "Optional for editing in other apps. The mock editor and ⌘V work without Accessibility."
    grant.image = NSImage(systemSymbolName: "accessibility", accessibilityDescription: nil)
    let trust = menu.addItem(
      withTitle: "Trust Strix for Safari…", action: #selector(trustBrowser), keyEquivalent: "")
    trust.target = self
    trust.toolTip =
      "Trust only the verified certificate for roleplay-desk.local in this login Keychain, then open Safari."
    trust.image = NSImage(systemSymbolName: "lock.shield", accessibilityDescription: nil)
    feedback.isEnabled = false
    menu.addItem(feedback)
    menu.addItem(.separator())
    resetItem.target = self
    menu.addItem(resetItem)
    for (title, action) in [
      ("Start / stop recording    ⌃⌥R", #selector(toggle)), ("Quit", #selector(quit)),
    ] {
      menu.addItem(withTitle: title, action: action, keyEquivalent: "").target = self
    }
    let symbols: [Selector: String] = [
      #selector(openPractice): "books.vertical",
      #selector(openGuide): "book", #selector(check): "lock.shield", #selector(health): "network",
      #selector(resetProblem): "arrow.counterclockwise", #selector(show): "folder",
      #selector(toggle): "record.circle", #selector(quit): "power",
    ]
    for item in menu.items {
      if let action = item.action, let symbol = symbols[action] {
        item.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
      }
    }
    copy.image = NSImage(systemSymbolName: "doc.on.doc", accessibilityDescription: nil)
    icon.menu = menu
    set("Ready")
    var specs = [kEventHotKeyPressed, kEventHotKeyReleased].map {
      EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32($0))
    }
    InstallEventHandler(
      GetApplicationEventTarget(),
      { _, event, _ in
        var key = EventHotKeyID()
        guard
          GetEventParameter(
            event, EventParamName(kEventParamDirectObject),
            EventParamType(typeEventHotKeyID), nil, MemoryLayout<EventHotKeyID>.size, nil, &key)
            == noErr, key.signature == 1234
        else { return OSStatus(eventNotHandledErr) }
        if GetEventKind(event) == UInt32(kEventHotKeyReleased) {
          desk.pressed.remove(key.id)
        } else if desk.pressed.insert(key.id).inserted {
          desk.activate(key.id)
        }
        return noErr
      }, 2, &specs, nil, nil)
    let codes = [kVK_ANSI_R, kVK_ANSI_P, kVK_ANSI_B, kVK_ANSI_O, kVK_ANSI_C, kVK_ANSI_E]
    let items = [menu.item(withTitle: "Start / stop recording    ⌃⌥R")!, resetItem] + entries
    for (position, code) in codes.enumerated() {
      let id = UInt32(position + 1)
      var ref: EventHotKeyRef?
      let result = RegisterEventHotKey(
        UInt32(code), UInt32(controlKey | optionKey),
        EventHotKeyID(signature: 1234, id: id), GetApplicationEventTarget(), 0, &ref)
      if result == noErr, let ref {
        shortcuts[id] = ref
        if position > 0 {
          companion.available.append(position == 1 ? "reset" : commands[position - 2])
        }
      } else {
        let item = items[position]
        item.title =
          (item.title.components(separatedBy: "    ").first ?? item.title)
          + "   ·   Shortcut in use"
      }
    }
    refreshEditingShortcuts()
    log("Global shortcuts registered \(shortcuts.count)/\(AXIsProcessTrusted() ? 8 : 6)")
    log(
      "mic granted=\(AVCaptureDevice.authorizationStatus(for: .audio) == .authorized) screen granted=\(CGPreflightScreenCaptureAccess()) editing=\(AXIsProcessTrusted())"
    )
    timer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { _ in
      let path = home.appendingPathComponent("command")
      guard
        let cmd = try? String(contentsOf: path, encoding: .utf8).trimmingCharacters(
          in: .whitespacesAndNewlines)
      else { return }
      let issued = try? path.resourceValues(forKeys: [.contentModificationDateKey])
        .contentModificationDate
      try? FileManager.default.removeItem(at: path)
      switch cmd {
      case "start" where self.state == "Ready":
        if let issued { self.beginCapture(requestedAt: issued) }
      case "stop" where self.state == "REC": self.toggle()
      case "check": self.check()
      case "editing": self.editing()
      case "trust-browser": self.trustBrowser()
      case "browser", "overlay": self.companion.act(cmd)
      case "snapshot" where self.state == "REC":
        Task { @MainActor in
          do { try await self.snapshot() } catch { log(error.localizedDescription) }
        }
      case "quit": self.quit()
      default: break
      }
    }
    health()
  }
  func applicationWillTerminate(_ notification: Notification) {
    if let practice, practice.isRunning { practice.terminate() }
    companion.reset()
    companion.stop()
    for ref in shortcuts.values { UnregisterEventHotKey(ref) }
  }
  func applicationDidBecomeActive(_ notification: Notification) {
    refreshEditingShortcuts()
  }

  /// N and M must reach a mock page when Accessibility is unavailable.
  /// A nonprompting trust check also lets a newly granted permission take
  /// effect when Desk returns from System Settings.
  func refreshEditingShortcuts() {
    guard entries.count == commands.count else { return }
    let trusted = AXIsProcessTrusted()
    let conflict = "   ·   Shortcut in use"
    for (id, code, command) in [(7, kVK_ANSI_N, "next"), (8, kVK_ANSI_M, "edit")] {
      let item = entries[id - 3]
      if item.title.hasSuffix(conflict) { item.title.removeLast(conflict.count) }
      if trusted {
        guard shortcuts[UInt32(id)] == nil else { continue }
        var ref: EventHotKeyRef?
        let result = RegisterEventHotKey(
          UInt32(code), UInt32(controlKey | optionKey),
          EventHotKeyID(signature: 1234, id: UInt32(id)), GetApplicationEventTarget(), 0, &ref)
        if result == noErr, let ref {
          shortcuts[UInt32(id)] = ref
          companion.available.append(command)
        } else {
          item.title += conflict
        }
      } else {
        if let ref = shortcuts.removeValue(forKey: UInt32(id)) { UnregisterEventHotKey(ref) }
        companion.available.removeAll { $0 == command }
        pressed.remove(UInt32(id))
      }
    }
  }
  func activate(_ id: UInt32) {
    refreshEditingShortcuts()
    switch id {
    case 1: toggle()
    case 2: resetProblem()
    case 3...8: companion.act(commands[Int(id) - 3])
    default: break
    }
  }
  @objc func performDesk(_ sender: NSMenuItem) {
    refreshEditingShortcuts()
    if commands.indices.contains(sender.tag) { companion.act(commands[sender.tag]) }
  }
  @objc func resetProblem() {
    guard state == "REC" else { return }
    companion.reset()
    let task = Process()
    let sid = dir.lastPathComponent
    task.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
    task.arguments = [
      "-B", resources.appendingPathComponent("scripts/client.py").path, "reset", sid,
    ]
    task.standardOutput = FileHandle.nullDevice
    task.standardError = FileHandle.nullDevice
    task.terminationHandler = { proc in
      DispatchQueue.main.async {
        guard self.state == "REC", self.dir.lastPathComponent == sid else { return }
        self.connection.title =
          proc.terminationStatus == 0
          ? "Strix · problem context reset" : "Strix · no reset, check session"
        log(self.connection.title)
      }
    }
    do { try task.run() } catch { log("Problem reset unavailable") }
  }
  @objc func openGuide() { NSWorkspace.shared.open(guide) }
  @objc func openPractice() {
    guard state == "Ready" else { return }
    if let practice, practice.isRunning {
      if let practiceURL { NSWorkspace.shared.open(practiceURL) }
      return
    }
    let task = Process()
    let output = Pipe()
    task.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
    task.arguments = ["-B", resources.appendingPathComponent("scripts/practice.py").path]
    task.standardOutput = output
    task.standardError = FileHandle.nullDevice
    practiceURL = nil
    practice = task
    do {
      try task.run()
    } catch {
      feedback.title = "Practice library could not start"
      return
    }
    // Read the one launch URL off the main thread. Never write it to the status log.
    DispatchQueue.global().async {
      let data = output.fileHandleForReading.availableData
      let address = String(decoding: data, as: UTF8.self).trimmingCharacters(
        in: .whitespacesAndNewlines)
      DispatchQueue.main.async {
        guard self.practice === task else { return }
        guard let url = URL(string: address), url.scheme == "http", url.host == "127.0.0.1",
          url.port != nil, url.fragment != nil, task.isRunning
        else {
          self.feedback.title = "Practice library unavailable"
          return
        }
        self.practiceURL = url
        if self.state == "Ready" { NSWorkspace.shared.open(url) }
      }
    }
  }
  @objc func copyRequest(_ item: NSMenuItem) {
    let tasks = [
      "Run mode 1, the one-question website mic check with fictional context.",
      "Run mode 2, exactly two mock questions. Require my actual résumé, use the fictional vacancy and select a shareable excerpt from my résumé. Keep the Python example through both questions. Allow ten minutes for both spoken replies. After each reply let me submit code or choose ‘Next question without code’ or ‘Finish without code’. Never submit automatically.",
      "Run mode 3. Require my actual résumé and a verified one-question website mic check. Wait for me to open my interview site, then read the visible job details. Wait for my instruction before the real recording.",
    ]
    let path = resources.appendingPathComponent(".agents/skills/roleplay-desk/SKILL.md").path
    let request =
      "Use the $roleplay-desk skill at " + path + ". " + tasks[item.tag]
      + " Send the structured résumé and vacancy. Stream concise, impersonal Markdown speech that integrates the question into the explanation of each example, with no first-person language. Use grammatical sentence case, preserve conventional technical capitalization, and spell out every abbreviation in each spoken answer. Prefer short bullets for separate steps, results and trade-offs. Pair prose, exact code expressions and KaTeX concepts using the same color keys. Include spoken Big O time and memory costs with runnable code when useful. Keep the same problem and example through follow-ups, and reset on a clear change of problem. Show progress for screenshots and delivery."
      + " Ask for missing context and delivery destinations. Tell me when to speak. Stay until the reviewed recording is uploaded to my agreed Drive folder and its link is verified in my agreed Slack destination."
    NSPasteboard.general.clearContents()
    NSPasteboard.general.setString(request, forType: .string)
    refreshEditingShortcuts()
    feedback.title = "Request copied · Paste with ⌘V"
  }
  func describePermissions() {
    let mic = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
    let screen = CGPreflightScreenCaptureAccess()
    permissions.title =
      "Mic " + (mic ? "✓" : "—") + "    Screen " + (screen ? "✓" : "—")
      + "    External editing " + (AXIsProcessTrusted() ? "✓" : "optional")
  }
  @objc func trustBrowser() {
    companion.act("trust")
  }
  @objc func editing() {
    let trusted = AXIsProcessTrustedWithOptions(
      [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
    describePermissions()
    refreshEditingShortcuts()
    companion.status(trusted ? "Text editing ready" : "Allow Accessibility in Settings")
  }
  func flash(_ message: String) {
    let symbol: String
    if message.hasPrefix("Copied") {
      symbol = "✓"
    } else if message.hasPrefix("Opened on Strix") {
      symbol = "▶"
    } else if message.hasPrefix("Typo") {
      symbol = "↶"
    } else if message.contains(" left") {
      symbol = message.split(separator: " ").dropLast().last.map(String.init) ?? "·"
    } else if message == "Complete" || message == "Text editing ready" {
      symbol = "✓"
    } else if message.contains("view") {
      return
    } else {
      symbol = "!"
    }
    feedbackTimer?.invalidate()
    icon.button?.title = (state == "Ready" ? "Desk" : state) + " " + symbol
    feedbackTimer = Timer.scheduledTimer(withTimeInterval: 1.4, repeats: false) { [weak self] _ in
      guard let self else { return }
      self.icon.button?.title = self.state == "Ready" ? "Desk" : self.state
    }
  }
  @objc func health() {
    let began = ProcessInfo.processInfo.systemUptime
    connection.title = "Checking Strix…"
    let probe = Process()
    let output = Pipe()
    probe.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
    probe.arguments = ["-B", resources.appendingPathComponent("scripts/client.py").path, "health"]
    probe.standardOutput = output
    probe.standardError = FileHandle.nullDevice
    probe.terminationHandler = { task in
      let data = output.fileHandleForReading.readDataToEndOfFile()
      let info = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
      let ready = task.terminationStatus == 0 && info?["transport"] as? String == "https"
      let busy = info?["busy"] as? Bool == true
      let result =
        ready
        ? (busy ? "Strix · session active" : "Strix · connected via HTTPS") : "Strix · unavailable"
      DispatchQueue.main.async {
        let ms = Int((ProcessInfo.processInfo.systemUptime - began) * 1000)
        self.connection.title = result + " · " + String(ms) + " ms"
        log(result)
      }
    }
    do { try probe.run() } catch {
      connection.title = "Strix · Python unavailable"
      log("Could not run the Strix connection check")
    }
  }
  func set(_ newState: String) {
    state = newState
    practiceItem.isEnabled = newState == "Ready"
    resetItem.isEnabled = newState == "REC"
    let symbol =
      newState == "REC" ? "record.circle" : (newState == "Ready" ? "waveform" : "hourglass")
    icon.button?.image = NSImage(
      systemSymbolName: symbol, accessibilityDescription: "Roleplay Desk")
    icon.button?.imagePosition = .imageLeading
    icon.button?.title = newState == "Ready" ? "Desk" : state
    log(state)
  }
  @objc func show() { NSWorkspace.shared.open(home) }
  @objc func quit() { if state == "Ready" { NSApp.terminate(nil) } }
  @objc func check() {
    log(
      "screen=\(CGPreflightScreenCaptureAccess()) mic=\(AVCaptureDevice.authorizationStatus(for:.audio).rawValue)"
    )
    AVCaptureDevice.requestAccess(for: .audio) { granted in
      DispatchQueue.main.async {
        let screen = CGPreflightScreenCaptureAccess() || CGRequestScreenCaptureAccess()
        self.describePermissions()
        self.refreshEditingShortcuts()
        log("mic granted=\(granted) screen granted=\(screen) editing=\(AXIsProcessTrusted())")
      }
    }
  }
  @MainActor func captureFilter(_ content: SCShareableContent, _ display: SCDisplay)
    -> SCContentFilter
  {
    let own = content.applications.filter {
      $0.processID == ProcessInfo.processInfo.processIdentifier
    }
    let processID = ProcessInfo.processInfo.processIdentifier
    let panelID = CaptureExclusionPlan.matchingPanelWindowID(
      companion.captureWindowNumber, processID: processID,
      windows: content.windows.map {
        CaptureWindowReference(
          windowID: $0.windowID, processID: $0.owningApplication?.processID ?? -1)
      })
    let panelWindow = content.windows.first { $0.windowID == panelID }
    switch CaptureExclusionPlan.choose(
      applicationAvailable: !own.isEmpty, panelWindowAvailable: panelWindow != nil)
    {
    case .application:
      companion.allowFloatingView()
      log("Capture filter excludes the Desk app")
      return SCContentFilter(display: display, excludingApplications: own, exceptingWindows: [])
    case .panelWindow:
      companion.allowFloatingView(only: panelID)
      log("Capture filter excludes the floating Desk window")
      return SCContentFilter(display: display, excludingWindows: [panelWindow!])
    case .suppressPanel:
      companion.suspendFloatingView()
      log("Floating view suppressed · no capture exclusion available")
      return SCContentFilter(display: display, excludingWindows: [])
    }
  }
  @MainActor func snapshot() async throws {
    guard let session = sessions.current, state == "REC" else { return }
    let sessionDirectory = dir
    guard let filter = activeFilter, let displaySize = activeDisplaySize else { return }
    let config = SCStreamConfiguration()
    config.width = 1680
    config.height = Int(1680 * displaySize.height / displaySize.width)
    let frame = try await SCScreenshotManager.captureImage(
      contentFilter: filter, configuration: config)
    guard sessions.isCurrent(session), state == "REC", dir == sessionDirectory else { return }
    let png = NSBitmapImageRep(cgImage: frame).representation(using: .png, properties: [:])
    try png?.write(to: sessionDirectory.appendingPathComponent("latest.png"), options: .atomic)
    log("snapshot saved")
  }
  @objc func toggle() {
    if state == "REC" {
      guard let session = sessions.current else { return }
      set("Saving")
      stream?.stopCapture { e in
        if let e {
          DispatchQueue.main.async {
            guard self.sessions.isCurrent(session), self.state == "Saving" else { return }
            self.logCaptureError(e)
            self.finish(session, ok: false)
          }
        }
      }
    } else if state == "Ready" {
      beginCapture(requestedAt: Date())
    }
  }
  func beginCapture(requestedAt: Date) {
    let session = sessions.begin(requestedAt: requestedAt)
    set("Starting")
    let remaining = sessions.startTimeLeft(session)
    guard remaining > 0 else { return expireStart(session) }
    DispatchQueue.main.asyncAfter(deadline: .now() + remaining) {
      self.expireStart(session)
    }
    companion.prepareForCapture()
    Task { @MainActor in
      do { try await start(session) } catch {
        guard sessions.isCurrent(session) else { return }
        logCaptureError(error)
        finish(session, ok: false)
      }
    }
  }
  func expireStart(_ session: UUID) {
    guard sessions.isCurrent(session), state == "Starting" else { return }
    log("Recorder start timed out")
    stream?.stopCapture { _ in }
    finish(session, ok: false)
  }
  @MainActor func start(_ session: UUID) async throws {
    guard sessions.startTimeLeft(session) > 0 else { return expireStart(session) }
    // A newly granted permission applies to a fresh start. Do not leave an
    // unattended start waiting behind a macOS dialog after practice times out.
    guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized,
      CGPreflightScreenCaptureAccess()
    else {
      log("Recording permissions required")
      check()
      finish(session, ok: false)
      return
    }
    let content = try await SCShareableContent.excludingDesktopWindows(
      false, onScreenWindowsOnly: false)
    guard sessions.startTimeLeft(session) > 0 else { return expireStart(session) }
    guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) else {
      finish(session, ok: false)
      return
    }
    let fmt = DateFormatter()
    fmt.dateFormat = "yyyyMMdd-HHmmss-SSS"
    dir = home.appendingPathComponent(fmt.string(from: Date()))
    try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
    log(dir.lastPathComponent)
    let c = SCStreamConfiguration()
    c.width = 1920
    c.height = 2 * Int(960.0 * Double(display.height) / Double(display.width))
    c.minimumFrameInterval = CMTime(value: 1, timescale: 15)
    c.capturesAudio = true
    c.captureMicrophone = true
    c.sampleRate = 48000
    c.channelCount = 1
    let filter = captureFilter(content, display)
    activeFilter = filter
    activeDisplaySize = CGSize(width: display.width, height: display.height)
    let s = SCStream(
      filter: filter, configuration: c,
      delegate: self)
    stream = s
    let rc = SCRecordingOutputConfiguration()
    rc.outputURL = dir.appendingPathComponent("original.mp4")
    rc.outputFileType = .mp4
    if #available(macOS 27, *) { rc.mixesAudioWithMicrophone = false }
    let out = SCRecordingOutput(configuration: rc, delegate: self)
    output = out
    try s.addRecordingOutput(out)
    try s.addStreamOutput(self, type: .audio, sampleHandlerQueue: queue)
    try s.addStreamOutput(self, type: .microphone, sampleHandlerQueue: queue)
    let p = Process()
    let input = Pipe()
    p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
    p.arguments = ["-B", resources.appendingPathComponent("scripts/relay.py").path, dir.path]
    p.environment = ProcessInfo.processInfo.environment.merging(
      ["ROLEPLAY_RECORDER_PID": String(ProcessInfo.processInfo.processIdentifier)]
    ) { _, new in new }
    p.standardInput = input
    let path = dir.appendingPathComponent("relay.log")
    FileManager.default.createFile(
      atPath: path.path, contents: nil, attributes: [.posixPermissions: 0o600])
    p.standardError = try FileHandle(forWritingTo: path)
    try p.run()
    bridge = p
    queue.sync {
      pipe = input
      frameStream = s
      count = [0, 0]
    }
    guard sessions.startTimeLeft(session) > 0 else { return expireStart(session) }
    try await s.startCapture()
    // An in-flight start may have outlived the stop request on timeout.
    if !sessions.isCurrent(session) { try? await s.stopCapture() }
  }
  func stream(
    _ stream: SCStream, didOutputSampleBuffer b: CMSampleBuffer, of type: SCStreamOutputType
  ) {
    guard frameStream === stream, type == .audio || type == .microphone,
      let desc = b.formatDescription,
      let a = CMAudioFormatDescriptionGetStreamBasicDescription(desc)?.pointee,
      let block = b.dataBuffer, let h = pipe?.fileHandleForWriting
    else { return }
    let channel = type == .audio ? 0 : 1
    if count[channel] == 0 { log("channel \(channel) \(a)") }
    count[channel] += 1
    let bytes = Int(a.mBitsPerChannel / 8)
    let length = b.numSamples * bytes
    let stride =
      a.mFormatFlags & kAudioFormatFlagIsNonInterleaved != 0 ? 1 : Int(a.mChannelsPerFrame)
    guard a.mFormatID == kAudioFormatLinearPCM,
      a.mBitsPerChannel == 16
        || (a.mBitsPerChannel == 32 && a.mFormatFlags & kAudioFormatFlagIsFloat != 0),
      stride > 0, length > 0, length * stride <= CMBlockBufferGetDataLength(block)
    else {
      if count[channel] == 1 { log("Unsupported format for captions") }
      return
    }
    var frame = Data(count: length + 16)
    frame.withUnsafeMutableBytes { (ptr: UnsafeMutableRawBufferPointer) in
      let header = ptr.bindMemory(to: UInt32.self)
      header[0] = UInt32(channel)
      header[1] = UInt32(a.mSampleRate)
      header[2] = a.mFormatFlags & kAudioFormatFlagIsFloat != 0 ? 4 : 2
      header[3] = UInt32(length)
      let destination = ptr.baseAddress! + 16
      if stride == 1 {
        _ = CMBlockBufferCopyDataBytes(
          block, atOffset: 0, dataLength: length, destination: destination)
      } else {
        var all = Data(count: length * stride)
        all.withUnsafeMutableBytes { (raw: UnsafeMutableRawBufferPointer) in
          _ = CMBlockBufferCopyDataBytes(
            block, atOffset: 0, dataLength: length * stride, destination: raw.baseAddress!)
          for i in 0..<b.numSamples {
            (destination + i * bytes).copyMemory(
              from: raw.baseAddress! + i * bytes * stride, byteCount: bytes)
          }
        }
      }
    }
    do { try h.write(contentsOf: frame) } catch {
      log("relay disconnected")
      pipe = nil
    }
  }
  func recordingOutputDidStartRecording(_ recordingOutput: SCRecordingOutput) {
    DispatchQueue.main.async {
      guard self.output === recordingOutput, let session = self.sessions.current,
        self.state == "Starting"
      else { return }
      guard self.sessions.startTimeLeft(session) > 0 else { return self.expireStart(session) }
      self.set("REC")
    }
  }
  func recordingOutputDidFinishRecording(_ recordingOutput: SCRecordingOutput) {
    DispatchQueue.main.async {
      guard self.output === recordingOutput, let session = self.sessions.current else { return }
      self.finish(session, ok: true)
    }
  }
  func recordingOutput(_ recordingOutput: SCRecordingOutput, didFailWithError error: Error) {
    DispatchQueue.main.async {
      guard self.output === recordingOutput, let session = self.sessions.current else { return }
      self.logCaptureError(error)
      self.finish(session, ok: false)
    }
  }
  func stream(_ stream: SCStream, didStopWithError error: Error) {
    DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
      if self.stream === stream, let session = self.sessions.current {
        self.logCaptureError(error)
        self.finish(session, ok: false)
      }
    }
  }
  func finish(_ session: UUID, ok: Bool) {
    guard sessions.end(session) else { return }
    queue.async {
      try? self.pipe?.fileHandleForWriting.close()
      self.pipe = nil
      self.frameStream = nil
    }
    stream = nil
    output = nil
    activeFilter = nil
    activeDisplaySize = nil
    bridge = nil
    companion.expire()
    log(ok ? "capture finished" : "capture failed")
    set("Ready")
  }

  func logCaptureError(_ error: Error) {
    let failure = error as NSError
    if CaptureStartFailure.isPermissionRejection(
      domain: failure.domain, code: failure.code, captureDomain: SCStreamErrorDomain as String)
    {
      log("Recording permissions required")
    } else {
      log(error.localizedDescription)
    }
  }
}
let app = NSApplication.shared
let desk = Desk()
app.delegate = desk
app.run()
