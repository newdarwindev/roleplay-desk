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
  var timer: Timer?
  var count = [0, 0]
  func applicationDidFinishLaunching(_ notification: Notification) {
    signal(SIGPIPE, SIG_IGN)
    let menu = NSMenu()
    for (title, action) in [
      ("Start / Stop    ⌃⌥R", #selector(toggle)), ("Check permissions", #selector(check)),
      ("Show recordings", #selector(show)), ("Quit", #selector(quit)),
    ] {
      menu.addItem(withTitle: title, action: action, keyEquivalent: "").target = self
    }
    icon.menu = menu
    set("Ready")
    var spec = EventTypeSpec(
      eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
    InstallEventHandler(
      GetApplicationEventTarget(),
      { _, _, _ in
        desk.toggle()
        return noErr
      }, 1, &spec, nil, nil)
    let result = RegisterEventHotKey(
      UInt32(kVK_ANSI_R), UInt32(controlKey | optionKey), EventHotKeyID(signature: 1234, id: 1),
      GetApplicationEventTarget(), 0, &hot)
    log("hotkey \(result)")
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
    check()
  }
  func set(_ newState: String) {
    state = newState
    icon.button?.title = newState == "Ready" ? "◉ Desk" : "◉ \(state)"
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
    p.arguments = [Bundle.main.resourceURL!.appendingPathComponent("relay.py").path, dir.path]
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
