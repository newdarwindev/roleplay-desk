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
  var hot: EventHotKeyRef?
  var resetHot: EventHotKeyRef?
  let resetItem = NSMenuItem(
    title: "Reset problem context    ⌃⌥P", action: #selector(resetProblem), keyEquivalent: "")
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
    var spec = EventTypeSpec(
      eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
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
        if key.id == 2 { desk.resetProblem() }
        if key.id == 1 { desk.toggle() }
        return noErr
      }, 1, &spec, nil, nil)
    let result = RegisterEventHotKey(
      UInt32(kVK_ANSI_R), UInt32(controlKey | optionKey), EventHotKeyID(signature: 1234, id: 1),
      GetApplicationEventTarget(), 0, &hot)
    log("hotkey \(result)")
    let resetResult = RegisterEventHotKey(
      UInt32(kVK_ANSI_P), UInt32(controlKey | optionKey), EventHotKeyID(signature: 1234, id: 2),
      GetApplicationEventTarget(), 0, &resetHot)
    log("reset hotkey \(resetResult)")
    if resetResult != noErr { resetItem.title = "Reset problem context    Shortcut in use" }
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
  @objc func resetProblem() {
    guard state == "REC" else { return }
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
      "Run mode 2, exactly two mock questions. Require my actual résumé, use the fictional vacancy and select a shareable excerpt from my résumé.",
      "Run mode 3. Require my actual résumé and a verified one-question website mic check. Wait for me to open my interview site, then read the visible job details. Wait for my instruction before the real recording.",
    ]
    let path = resources.appendingPathComponent(".agents/skills/roleplay-desk/SKILL.md").path
    let request =
      "Use the $roleplay-desk skill at " + path + ". " + tasks[item.tag]
      + " Send the structured résumé and vacancy. Stream concise, impersonal Markdown speech that integrates the question into the explanation of each example, with no first-person language. Pair prose, exact code expressions and KaTeX concepts using the same color keys. Include spoken Big O time and memory costs with runnable code when useful. Keep the same problem and example through follow-ups, and reset on a clear change of problem. Show progress for screenshots and delivery."
      + " Ask for missing context and delivery destinations. Tell me when to speak. Stay until the reviewed recording is uploaded to my agreed Drive folder and its link is verified in my agreed Slack destination."
    NSPasteboard.general.clearContents()
    NSPasteboard.general.setString(request, forType: .string)
  }
  func describePermissions() {
    let mic = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
    let screen = CGPreflightScreenCaptureAccess()
    permissions.title = "Mic " + (mic ? "✓" : "—") + "    Screen " + (screen ? "✓" : "—")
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
        log("mic granted=\(granted) screen granted=\(screen)")
      }
    }
  }
  @MainActor func snapshot() async throws {
    let content = try await SCShareableContent.excludingDesktopWindows(
      false, onScreenWindowsOnly: true)
    guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }),
      state == "REC"
    else { return }
    let config = SCStreamConfiguration()
    config.width = 1680
    config.height = 1680 * display.height / display.width
    let filter = SCContentFilter(display: display, excludingWindows: [])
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
      false, onScreenWindowsOnly: true)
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
      filter: SCContentFilter(display: display, excludingWindows: []), configuration: c,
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
    log(ok ? "capture finished" : "capture failed")
    set("Ready")
  }
}
let app = NSApplication.shared
let desk = Desk()
app.delegate = desk
app.run()
