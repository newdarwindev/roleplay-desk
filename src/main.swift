import AVFoundation
import Carbon
import Cocoa
import ScreenCaptureKit

let home = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(
  "Movies/Roleplay Desk")
try! FileManager.default.createDirectory(
  at: home, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
func log(_ line: String) {
  let file = home.appendingPathComponent("status.log")
  if !FileManager.default.fileExists(atPath: file.path) {
    FileManager.default.createFile(atPath: file.path, contents: nil)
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
  var output: SCRecordingOutput?
  var bridge: Process?
  var pipe: Pipe?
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
  let feedback = NSMenuItem(
    title: "Shortcuts · copy a snippet first", action: nil, keyEquivalent: "")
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
    entries[4].toolTip = "One change per press. Practice typos are repaired on the next press."
    entries[5].toolTip =
      "Select the old snippet, then press repeatedly to apply the copied version."
    let grant = menu.addItem(
      withTitle: "Set up text editing…", action: #selector(editing), keyEquivalent: "")
    grant.target = self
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
    let codes = [
      kVK_ANSI_R, kVK_ANSI_P, kVK_ANSI_B, kVK_ANSI_O, kVK_ANSI_C, kVK_ANSI_E, kVK_ANSI_N,
      kVK_ANSI_M,
    ]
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
    log("Global shortcuts registered \(shortcuts.count)/\(codes.count)")
    timer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { _ in
      let path = home.appendingPathComponent("command")
      guard
        let cmd = try? String(contentsOf: path, encoding: .utf8).trimmingCharacters(
          in: .whitespacesAndNewlines)
      else { return }
      try? FileManager.default.removeItem(at: path)
      switch cmd {
      case "start" where self.state == "Ready", "stop" where self.state == "REC": self.toggle()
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
    companion.reset()
    companion.stop()
    for ref in shortcuts.values { UnregisterEventHotKey(ref) }
  }
  func activate(_ id: UInt32) {
    switch id {
    case 1: toggle()
    case 2: resetProblem()
    case 3...8: companion.act(commands[Int(id) - 3])
    default: break
    }
  }
  @objc func performDesk(_ sender: NSMenuItem) {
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
  @objc func copyRequest(_ item: NSMenuItem) {
    let tasks = [
      "Run mode 1, the one-question website mic check with fictional context.",
      "Run mode 2, exactly two mock questions. Require my actual résumé, use the fictional vacancy and select a shareable excerpt from my résumé. Keep the Python example through both questions. Wait for my typed result, the requested revision and both spoken replies.",
      "Run mode 3. Require my actual résumé and a verified one-question website mic check. Wait for me to open my interview site, then read the visible job details. Wait for my instruction before the real recording.",
    ]
    let path = resources.appendingPathComponent(".agents/skills/roleplay-desk/SKILL.md").path
    let request =
      "Use the $roleplay-desk skill at " + path + ". " + tasks[item.tag]
      + " Send the structured résumé and vacancy. Stream concise, impersonal Markdown speech that integrates the question into the explanation of each example, with no first-person language. Use grammatical sentence case, preserve conventional technical capitalization, and spell out every abbreviation in each spoken answer. Prefer short bullets for separate steps, results and trade-offs. Pair prose, exact code expressions and KaTeX concepts using the same color keys. Include spoken Big O time and memory costs with runnable code when useful. Keep the same problem and example through follow-ups, and reset on a clear change of problem. Show progress for screenshots and delivery."
      + " Ask for missing context and delivery destinations. Tell me when to speak. Stay until the reviewed recording is uploaded to my agreed Drive folder and its link is verified in my agreed Slack destination."
    NSPasteboard.general.clearContents()
    NSPasteboard.general.setString(request, forType: .string)
  }
  func describePermissions() {
    let mic = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
    let screen = CGPreflightScreenCaptureAccess()
    permissions.title =
      "Mic " + (mic ? "✓" : "—") + "    Screen " + (screen ? "✓" : "—")
      + "    Editing " + (AXIsProcessTrusted() ? "✓" : "—")
  }
  @objc func trustBrowser() {
    companion.act("trust")
  }
  @objc func editing() {
    let trusted = AXIsProcessTrustedWithOptions(
      [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
    describePermissions()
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
    if own.isEmpty {
      companion.suspendFloatingView()
      log("Floating view disabled · no capture filter available")
    } else {
      log("Capture filter excludes the Desk app")
    }
    return SCContentFilter(display: display, excludingApplications: own, exceptingWindows: [])
  }
  @MainActor func snapshot() async throws {
    let content = try await SCShareableContent.excludingDesktopWindows(
      false, onScreenWindowsOnly: false)
    guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }),
      state == "REC"
    else { return }
    let config = SCStreamConfiguration()
    config.width = 1680
    config.height = 1680 * display.height / display.width
    let filter = captureFilter(content, display)
    let frame = try await SCScreenshotManager.captureImage(
      contentFilter: filter, configuration: config)
    let png = NSBitmapImageRep(cgImage: frame).representation(using: .png, properties: [:])
    try png?.write(to: dir.appendingPathComponent("latest.png"), options: .atomic)
    log("snapshot saved")
  }
  @objc func toggle() {
    if state == "REC" {
      set("Saving")
      stream?.stopCapture { e in
        if let e {
          log(e.localizedDescription)
          DispatchQueue.main.async { if self.state == "Saving" { self.finish(false) } }
        }
      }
    } else if state == "Ready" {
      set("Starting")
      Task { @MainActor in
        do { try await start() } catch {
          log(String(describing: error))
          finish(false)
        }
      }
    }
  }
  @MainActor func start() async throws {
    guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else {
      check()
      set("Ready")
      return
    }
    let content = try await SCShareableContent.excludingDesktopWindows(
      false, onScreenWindowsOnly: false)
    guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) else {
      set("Ready")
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
    let s = SCStream(
      filter: captureFilter(content, display), configuration: c,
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
    FileManager.default.createFile(atPath: path.path, contents: nil)
    p.standardError = try FileHandle(forWritingTo: path)
    try p.run()
    bridge = p
    queue.sync {
      pipe = input
      count = [0, 0]
    }
    try await s.startCapture()
  }
  func stream(
    _ stream: SCStream, didOutputSampleBuffer b: CMSampleBuffer, of type: SCStreamOutputType
  ) {
    guard type == .audio || type == .microphone, let desc = b.formatDescription,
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
    DispatchQueue.main.async { self.set("REC") }
  }
  func recordingOutputDidFinishRecording(_ recordingOutput: SCRecordingOutput) {
    DispatchQueue.main.async { self.finish(true) }
  }
  func recordingOutput(_ recordingOutput: SCRecordingOutput, didFailWithError error: Error) {
    log(error.localizedDescription)
    DispatchQueue.main.async { self.finish(false) }
  }
  func stream(_ stream: SCStream, didStopWithError error: Error) {
    log(error.localizedDescription)
    DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
      if self.stream === stream { self.finish(false) }
    }
  }
  func finish(_ ok: Bool) {
    queue.async {
      try? self.pipe?.fileHandleForWriting.close()
      self.pipe = nil
    }
    stream = nil
    output = nil
    bridge = nil
    companion.expire()
    log(ok ? "capture finished" : "capture failed")
    set("Ready")
  }
}
let app = NSApplication.shared
let desk = Desk()
app.delegate = desk
app.run()
