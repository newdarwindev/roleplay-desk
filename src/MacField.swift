import AppKit
import ApplicationServices
import Foundation

/// Applies one planned text change to the currently focused macOS editor.
/// All Accessibility calls happen only when `step` is deliberately invoked.
final class MacField {
  private struct Change: Decodable {
    let offset: Int
    let length: Int
    let text: String
    let kind: String

    init(from decoder: Decoder) throws {
      var values = try decoder.unkeyedContainer()
      offset = try values.decode(Int.self)
      length = try values.decode(Int.self)
      text = try values.decode(String.self)
      kind = try values.decode(String.self)
    }
  }

  private let resources: URL
  private var code = ""
  private var previous = ""
  private var slips = false
  private var field: AXUIElement?
  private var owner: AXUIElement?
  private var anchor = 0
  private var region = ""
  private var expectedSelection = CFRange(location: 0, length: 0)
  private var plan: [Change] = []

  init(resources: URL) {
    self.resources = resources
  }

  func stage(_ code: String, slips: Bool) {
    if code.isEmpty {
      previous = ""
    } else if code != self.code {
      previous = self.code.isEmpty ? previous : self.code
    }
    self.code = code
    self.slips = slips
    clearEditState()
  }

  /// Call on the main thread once per N (insert) or M (edit) keypress.
  func step(edit: Bool) -> String {
    guard Thread.isMainThread else { return "Use Desk on the main thread" }
    guard !code.isEmpty else { return "Copy a Desk snippet first" }
    guard valid(code) else { return "Snippet is too large or invalid" }
    guard
      AXIsProcessTrustedWithOptions(
        [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
      )
    else { return "Allow Accessibility in Settings" }

    let requestedMode = edit ? "edit" : "insert"
    do {
      if field == nil {
        try begin(mode: requestedMode)
      } else if mode != requestedMode {
        return "Copy again to switch actions"
      }
      guard !plan.isEmpty else { return "Complete · copy to restart" }
      let change = plan[0]
      try applyNext()
      if plan.isEmpty { return "Complete" }
      return change.kind == "typo"
        ? "Typo · press again to repair" : "\(change.kind.capitalized) · \(plan.count) left"
    } catch let error as FieldError {
      if field != nil { stage("", slips: false) } else { clearEditState() }
      return error.message
    } catch {
      stage("", slips: false)
      return "Editor unavailable · copy again"
    }
  }

  private enum FieldError: Error {
    case message(String)
    var message: String {
      if case .message(let text) = self { return text }
      return "Editor unavailable · copy again"
    }
  }

  private var mode = ""

  private func begin(mode: String) throws {
    guard let app = activeApplication(),
      let focused = uiElement(attribute(app, kAXFocusedUIElementAttribute as CFString))
    else { throw FieldError.message("Focus an editable text field") }

    guard eligible(focused),
      let value = attribute(focused, kAXValueAttribute as CFString) as? String,
      let selected = range(attribute(focused, kAXSelectedTextRangeAttribute as CFString))
    else { throw FieldError.message("Focus an editable text field") }
    let nsValue = value as NSString
    guard selected.location >= 0, selected.length >= 0,
      selected.location <= nsValue.length,
      selected.length <= nsValue.length - selected.location
    else { throw FieldError.message("Editor selection is unavailable") }

    var start = selected.location
    var source = nsValue.substring(
      with: NSRange(location: selected.location, length: selected.length))
    if mode == "insert" {
      guard selected.length == 0 else { throw FieldError.message("Place the caret or use Edit") }
    } else if selected.length == 0 {
      let priorLength = (previous as NSString).length
      guard !previous.isEmpty, start >= priorLength else {
        throw FieldError.message("Select the previous snippet")
      }
      let prior = nsValue.substring(
        with: NSRange(location: start - priorLength, length: priorLength))
      guard prior == previous else { throw FieldError.message("Select the previous snippet") }
      start -= priorLength
      source = prior
    }
    guard valid(source), valid(code) else { throw FieldError.message("Select a shorter snippet") }
    let changes = try Self.makePlan(
      source: source, target: code, slips: slips, resources: resources)

    self.owner = app
    self.field = focused
    self.anchor = start
    self.region = source
    self.expectedSelection = selected
    self.plan = changes
    self.mode = mode
  }

  // The system-wide AXFocusedApplication query can fail even with an active,
  // accessible Chrome editor. Resolve the foreground process and require the
  // same active application and focused control before any selection or edit.
  private func activeApplication() -> AXUIElement? {
    guard let application = NSWorkspace.shared.frontmostApplication, application.isActive else {
      return nil
    }
    return AXUIElementCreateApplication(application.processIdentifier)
  }

  private func stillFocused(_ element: AXUIElement) -> Bool {
    guard let owner, let active = activeApplication(), CFEqual(active, owner),
      attribute(active, kAXFrontmostAttribute as CFString) as? Bool == true,
      let focused = uiElement(attribute(active, kAXFocusedUIElementAttribute as CFString))
    else { return false }
    return CFEqual(focused, element)
  }

  private func selectionMatches(_ target: CFRange, in field: AXUIElement) -> Bool {
    guard let actual = range(attribute(field, kAXSelectedTextRangeAttribute as CFString))
    else { return false }
    return actual.location == target.location && actual.length == target.length
  }

  // Chrome acknowledges writes before the renderer has updated its AX tree.
  // Poll for the exact expected result. Never send the same change a second time.
  private func waitForUpdate(in field: AXUIElement, until ready: () -> Bool) -> Bool {
    let end = ProcessInfo.processInfo.systemUptime + 0.24
    repeat {
      guard stillFocused(field) else { return false }
      if ready() { return true }
      Thread.sleep(forTimeInterval: 0.008)
    } while ProcessInfo.processInfo.systemUptime < end
    return false
  }

  private func select(_ target: CFRange, in field: AXUIElement) -> Bool {
    guard stillFocused(field) else { return false }
    if selectionMatches(target, in: field) { return true }
    guard setRange(target, on: field) else { return false }
    return waitForUpdate(in: field) { selectionMatches(target, in: field) }
  }

  private func applyNext() throws {
    guard let field, stillFocused(field), eligible(field),
      let value = attribute(field, kAXValueAttribute as CFString) as? String,
      selectionMatches(expectedSelection, in: field)
    else { throw FieldError.message("Field changed · copy again") }

    let nsValue = value as NSString
    let nsRegion = region as NSString
    guard anchor >= 0, anchor <= nsValue.length,
      nsRegion.length <= nsValue.length - anchor,
      nsValue.substring(with: NSRange(location: anchor, length: nsRegion.length)) == region
    else { throw FieldError.message("Field changed · copy again") }

    let change = plan[0]
    let nsChange = change.text as NSString
    guard change.offset >= 0, change.length >= 0,
      change.offset <= nsRegion.length,
      change.length <= nsRegion.length - change.offset
    else { throw FieldError.message("Plan is invalid · copy again") }
    let targetStart = anchor + change.offset
    let current = CFRange(location: targetStart, length: change.length)
    let updatedRegion = nsRegion.replacingCharacters(
      in: NSRange(location: change.offset, length: change.length), with: change.text)
    let expected = nsValue.replacingCharacters(
      in: NSRange(location: targetStart, length: change.length), with: change.text)

    // Chromium reports AXSelectedText as writable but silently discards it.
    // For its plain text controls use AXValue, only after rechecking the whole
    // field and the original selection. Never retry with a second write method.
    let browser = usesValueSetter(field)
    if browser {
      guard nsValue.length <= 65_536, (expected as NSString).length <= 65_536,
        isSettable(field, kAXValueAttribute as CFString) == true
      else { throw FieldError.message("Use a smaller editable browser field") }
    } else if !select(current, in: field) {
      throw FieldError.message("Editor rejected the selection")
    }
    let attributeName = browser ? kAXValueAttribute : kAXSelectedTextAttribute
    let replacement = browser ? expected : change.text
    guard stillFocused(field), eligible(field),
      selectionMatches(browser ? expectedSelection : current, in: field),
      let before = attribute(field, kAXValueAttribute as CFString) as? String,
      before.utf8.elementsEqual(value.utf8), stillFocused(field)
    else { throw FieldError.message("Field changed · copy again") }
    guard
      AXUIElementSetAttributeValue(field, attributeName as CFString, replacement as CFString)
        == .success,
      waitForUpdate(
        in: field,
        until: {
          guard let actual = attribute(field, kAXValueAttribute as CFString) as? String else {
            return false
          }
          return actual.utf8.elementsEqual(expected.utf8)
        })
    else { throw FieldError.message("Editor rejected the change · copy again") }

    let caret =
      plan.count == 1 ? anchor + (updatedRegion as NSString).length : targetStart + nsChange.length
    guard select(CFRange(location: caret, length: 0), in: field) else {
      throw FieldError.message("Editor rejected the caret")
    }
    region = updatedRegion
    expectedSelection = CFRange(location: caret, length: 0)
    plan.removeFirst()
  }

  private func usesValueSetter(_ element: AXUIElement) -> Bool {
    var pid: pid_t = 0
    guard AXUIElementGetPid(element, &pid) == .success,
      let bundle = NSRunningApplication(processIdentifier: pid)?.bundleIdentifier
    else { return false }
    return [
      "com.google.Chrome", "com.google.Chrome.beta", "com.google.Chrome.dev",
      "com.google.Chrome.canary", "org.chromium.Chromium", "com.microsoft.edgemac",
      "com.brave.Browser", "company.thebrowser.Browser", "com.vivaldi.Vivaldi",
    ].contains(bundle)
  }

  private func eligible(_ element: AXUIElement) -> Bool {
    guard let role = attribute(element, kAXRoleAttribute as CFString) as? String,
      [kAXTextFieldRole, kAXTextAreaRole].contains(role),
      let settable = isSettable(element, kAXSelectedTextRangeAttribute as CFString), settable,
      let writableText = isSettable(element, kAXSelectedTextAttribute as CFString), writableText
    else { return false }
    if let subrole = attribute(element, kAXSubroleAttribute as CFString) as? String,
      subrole == kAXSecureTextFieldSubrole
    {
      return false
    }
    var pid: pid_t = 0
    if AXUIElementGetPid(element, &pid) == .success,
      let bundle = NSRunningApplication(processIdentifier: pid)?.bundleIdentifier,
      [
        "com.apple.Terminal", "com.googlecode.iterm2", "io.alacritty", "net.kovidgoyal.kitty",
        "com.github.wez.wezterm", "com.mitchellh.ghostty", "co.zeit.hyper",
      ].contains(bundle)
    {
      return false
    }
    return true
  }

  private func attribute(_ element: AXUIElement, _ name: CFString) -> CFTypeRef? {
    var result: CFTypeRef?
    guard AXUIElementCopyAttributeValue(element, name, &result) == .success else { return nil }
    return result
  }

  private func isSettable(_ element: AXUIElement, _ name: CFString) -> Bool? {
    var result = DarwinBoolean(false)
    guard AXUIElementIsAttributeSettable(element, name, &result) == .success else { return nil }
    return result.boolValue
  }

  private func uiElement(_ value: CFTypeRef?) -> AXUIElement? {
    guard let value, CFGetTypeID(value) == AXUIElementGetTypeID() else { return nil }
    return (value as! AXUIElement)
  }

  private func range(_ value: CFTypeRef?) -> CFRange? {
    guard let value, CFGetTypeID(value) == AXValueGetTypeID(),
      AXValueGetType(value as! AXValue) == .cfRange
    else { return nil }
    var result = CFRange(location: 0, length: 0)
    return AXValueGetValue(value as! AXValue, .cfRange, &result) ? result : nil
  }

  private func setRange(_ value: CFRange, on element: AXUIElement) -> Bool {
    var mutable = value
    guard let axValue = AXValueCreate(.cfRange, &mutable) else { return false }
    return AXUIElementSetAttributeValue(element, kAXSelectedTextRangeAttribute as CFString, axValue)
      == .success
  }

  private func valid(_ value: String) -> Bool {
    value.unicodeScalars.count <= 8000
      && value.unicodeScalars.allSatisfy { scalar in
        !CharacterSet.controlCharacters.contains(scalar) || scalar == "\n" || scalar == "\r"
          || scalar == "\t"
      }
  }

  private func clearEditState() {
    field = nil
    owner = nil
    anchor = 0
    region = ""
    expectedSelection = CFRange(location: 0, length: 0)
    plan = []
    mode = ""
  }

  static func plannerOutput(source: String, target: String, slips: Bool, resources: URL) throws
    -> [[Any]]
  {
    let input: [Any] = [source, target, slips]
    let data = try JSONSerialization.data(withJSONObject: input)
    let process = Process()
    let stdin = Pipe()
    let stdout = Pipe()
    process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
    process.arguments = ["-B", resources.appendingPathComponent("src/steps.py").path]
    process.standardInput = stdin
    process.standardOutput = stdout
    process.standardError = FileHandle.nullDevice
    try process.run()
    let group = DispatchGroup()
    group.enter()
    let output = DataBox()
    DispatchQueue.global(qos: .userInitiated).async {
      output.value = stdout.fileHandleForReading.readDataToEndOfFile()
      group.leave()
    }
    stdin.fileHandleForWriting.write(data)
    try? stdin.fileHandleForWriting.close()
    process.waitUntilExit()
    group.wait()
    guard process.terminationStatus == 0 else {
      throw FieldError.message("Could not plan the edit")
    }
    guard let rows = try JSONSerialization.jsonObject(with: output.value) as? [[Any]] else {
      throw FieldError.message("Could not plan the edit")
    }
    return rows
  }
}

extension MacField {
  private static func makePlan(source: String, target: String, slips: Bool, resources: URL) throws
    -> [Change]
  {
    let rows = try plannerOutput(source: source, target: target, slips: slips, resources: resources)
    let data = try JSONSerialization.data(withJSONObject: rows)
    return try JSONDecoder().decode([Change].self, from: data)
  }
}

private final class DataBox {
  private let lock = NSLock()
  private var stored = Data()
  var value: Data {
    get {
      lock.lock()
      defer { lock.unlock() }
      return stored
    }
    set {
      lock.lock()
      stored = newValue
      lock.unlock()
    }
  }
}
