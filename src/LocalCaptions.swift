import AVFoundation
import Cocoa
import Speech

final class LocalCaptions: NSObject, NSWindowDelegate {
  private let engine = AVAudioEngine()
  private var recognizer: SFSpeechRecognizer?
  private let language = NSPopUpButton()
  private let locales = ["en-US", "ru-RU"]
  private var task: SFSpeechRecognitionTask?
  private var generation = UUID()
  private var committed = ""
  private var tapped = false
  private var running = false
  private let status = NSTextField(labelWithString: "Start when you’re ready to caption the microphone.")
  private let button = NSButton()
  private let transcript = NSTextView(frame: NSRect(x: 0, y: 0, width: 590, height: 180))

  private lazy var panel: NSPanel = {
    let panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 620, height: 310),
      styleMask: [.titled, .closable, .resizable, .utilityWindow], backing: .buffered, defer: false)
    panel.title = "Roleplay Desk · On-device captions"
    panel.isReleasedWhenClosed = false
    panel.isFloatingPanel = true
    panel.hidesOnDeactivate = false
    panel.delegate = self
    panel.setFrameAutosaveName("Local Captions")
    button.title = "Start microphone captions"
    button.target = self
    button.action = #selector(toggle)
    let scroll = NSScrollView()
    transcript.isEditable = false
    transcript.isVerticallyResizable = true
    transcript.isHorizontallyResizable = false
    transcript.minSize = NSSize(width: 0, height: 160)
    transcript.maxSize = NSSize(width: CGFloat.greatestFiniteMagnitude, height: CGFloat.greatestFiniteMagnitude)
    transcript.textContainer?.widthTracksTextView = true
    transcript.autoresizingMask = [.width]
    transcript.font = .systemFont(ofSize: 19)
    transcript.textContainerInset = NSSize(width: 8, height: 8)
    scroll.documentView = transcript
    scroll.hasVerticalScroller = true
    language.addItems(withTitles: ["English (US)", "Russian"])
    language.setAccessibilityLabel("Caption language")
    let controls = NSStackView(views: [button, language])
    let stack = NSStackView(views: [controls, status, scroll])
    stack.orientation = .vertical
    stack.alignment = .leading
    stack.spacing = 10
    stack.edgeInsets = NSEdgeInsets(top: 14, left: 14, bottom: 14, right: 14)
    stack.translatesAutoresizingMaskIntoConstraints = false
    guard let content = panel.contentView else { return panel }
    content.addSubview(stack)
    NSLayoutConstraint.activate([
      stack.leadingAnchor.constraint(equalTo: content.leadingAnchor),
      stack.trailingAnchor.constraint(equalTo: content.trailingAnchor),
      stack.topAnchor.constraint(equalTo: content.topAnchor),
      stack.bottomAnchor.constraint(equalTo: content.bottomAnchor),
      scroll.widthAnchor.constraint(equalTo: stack.widthAnchor, constant: -28),
    ])
    panel.minSize = NSSize(width: 540, height: 190)
    panel.center()
    return panel
  }()

  func show() {
    panel.makeKeyAndOrderFront(nil)
    NSApp.activate(ignoringOtherApps: true)
  }

  @objc private func toggle() {
    if running {
      stop("Microphone stopped.")
      return
    }
    recognizer = SFSpeechRecognizer(locale: Locale(identifier: locales[language.indexOfSelectedItem]))
    guard recognizer?.supportsOnDeviceRecognition == true else {
      status.stringValue = "On-device speech recognition is unavailable for this Mac’s language."
      return
    }
    let attempt = UUID()
    generation = attempt
    button.isEnabled = false
    language.isEnabled = false
    status.stringValue = "Waiting for microphone and speech permissions…"
    SFSpeechRecognizer.requestAuthorization { [weak self] speech in
      DispatchQueue.main.async {
        guard let self, self.generation == attempt else { return }
        guard speech == .authorized else {
          self.stop("Allow Speech Recognition in System Settings to start captions.")
          return
        }
        AVCaptureDevice.requestAccess(for: .audio) { allowed in
          DispatchQueue.main.async {
            guard self.generation == attempt else { return }
            guard allowed else {
              self.stop("Allow Microphone in System Settings to start captions.")
              return
            }
            self.running = true
            self.button.isEnabled = true
            self.button.title = "Stop microphone captions"
            self.listen()
          }
        }
      }
    }
  }

  private func listen() {
    guard let recognizer, recognizer.isAvailable else {
      stop("The on-device recognizer is temporarily unavailable.")
      return
    }
    let attempt = UUID()
    generation = attempt
    let request = SFSpeechAudioBufferRecognitionRequest()
    request.requiresOnDeviceRecognition = true
    request.shouldReportPartialResults = true
    request.taskHint = .dictation
    let input = engine.inputNode
    let format = input.outputFormat(forBus: 0)
    guard format.channelCount > 0, format.sampleRate > 0 else {
      stop("No microphone input is available.")
      return
    }
    let monoFormat = AVAudioFormat(standardFormatWithSampleRate: format.sampleRate, channels: 1)!
    var lastMeter = Date.distantPast
    input.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self] buffer, _ in
      guard let samples = buffer.floatChannelData,
            let mono = AVAudioPCMBuffer(pcmFormat: monoFormat, frameCapacity: buffer.frameLength),
            let output = mono.floatChannelData else { return }
      mono.frameLength = buffer.frameLength
      var bestChannel = 0
      var peak: Float = 0
      for channel in 0..<Int(buffer.format.channelCount) {
        var channelPeak: Float = 0
        for frame in 0..<Int(buffer.frameLength) {
          channelPeak = max(channelPeak, abs(samples[channel][frame]))
        }
        if channelPeak > peak {
          peak = channelPeak
          bestChannel = channel
        }
      }
      output[0].update(from: samples[bestChannel], count: Int(buffer.frameLength))
      request.append(mono)
      if Date().timeIntervalSince(lastMeter) > 0.5 {
        lastMeter = Date()
        let db = Int(20 * log10(max(peak, 0.000001)))
        DispatchQueue.main.async {
          guard let self, self.generation == attempt else { return }
          self.status.stringValue = "Listening · Microphone \(db) dB"
        }
      }
    }
    tapped = true
    do {
      try engine.start()
    } catch {
      stop("Couldn’t start the microphone.")
      return
    }
    status.stringValue = "Listening on this Mac…"
    task = recognizer.recognitionTask(with: request) { [weak self] result, error in
      DispatchQueue.main.async {
        guard let self, self.generation == attempt else { return }
        if let result {
          let line = result.bestTranscription.formattedString
          let updated = self.committed + line
          self.transcript.string = updated
          self.transcript.scrollRangeToVisible(NSRange(location: updated.utf16.count, length: 0))
          if result.isFinal {
            self.committed = updated + "\n"
            self.endInput()
            self.listen()
          }
        } else if error != nil {
          self.stop("Recognition stopped. " + (error?.localizedDescription ?? "Unknown error"))
        }
      }
    }
  }

  private func endInput() {
    generation = UUID()
    task?.cancel()
    task = nil
    engine.stop()
    if tapped {
      engine.inputNode.removeTap(onBus: 0)
      tapped = false
    }
  }

  private func stop(_ message: String) {
    endInput()
    running = false
    language.isEnabled = true
    button.isEnabled = true
    button.title = "Start microphone captions"
    status.stringValue = message
    committed = transcript.string.isEmpty ? "" : transcript.string + "\n"
  }

  func windowWillClose(_ notification: Notification) {
    stop("Microphone stopped.")
  }
}
