import AppKit
import ApplicationServices
import Foundation

/// Driven only by tests/mac_editor.py, against its own uniquely titled Chrome page.
@main
enum MacEditorTest {
  static func read(_ target: AXUIElement, _ name: String) -> CFTypeRef? {
    var result: CFTypeRef?
    guard AXUIElementCopyAttributeValue(target, name as CFString, &result) == .success else {
      return nil
    }
    return result
  }

  static func fixture(_ title: String) -> AXUIElement? {
    guard AXIsProcessTrusted(), let active = NSWorkspace.shared.frontmostApplication,
      active.bundleIdentifier == "com.google.Chrome"
    else { return nil }
    let app = AXUIElementCreateApplication(active.processIdentifier)
    guard let window = read(app, kAXFocusedWindowAttribute),
      CFGetTypeID(window) == AXUIElementGetTypeID(),
      let name = read(window as! AXUIElement, kAXTitleAttribute) as? String, name.contains(title),
      let field = read(app, kAXFocusedUIElementAttribute),
      CFGetTypeID(field) == AXUIElementGetTypeID()
    else { return nil }
    return (field as! AXUIElement)
  }

  static func waitForFixture(_ title: String) -> AXUIElement? {
    for _ in 0..<12 {
      if let active = fixture(title) { return active }
      Thread.sleep(forTimeInterval: 0.05)
    }
    return nil
  }

  static func main() {
    let args = CommandLine.arguments
    guard args.count == 2, args[1].hasPrefix("DeskFixture-"), args[1].count == 28 else { exit(2) }
    while let mode = readLine() {
      RunLoop.main.run(until: Date().addingTimeInterval(0.04))
      guard let field = waitForFixture(args[1]) else {
        print("Chrome test window unavailable. Check Accessibility and foreground focus.")
        exit(2)
      }
      verify(field, mode, args[1])
      print("done")
      fflush(stdout)
    }
  }

  static func verify(_ field: AXUIElement, _ mode: String, _ title: String) {
    let writer = MacField(resources: URL(fileURLWithPath: FileManager.default.currentDirectoryPath))
    if ["password", "readonly"].contains(mode) {
      guard read(field, kAXRoleAttribute) as? String == "AXTextField" else { exit(3) }
      writer.stage("blocked", slips: false)
      let status = writer.step(edit: false)
      guard
        status == "Focus an editable text field" || status == "Use a smaller editable browser field"
      else {
        print(mode, "unexpected result", status)
        exit(3)
      }
      print(mode, "guarded")
      return
    }
    let selected = mode == "selected"
    guard selected || mode == "linked",
      read(field, kAXRoleAttribute) as? String == (selected ? "AXTextField" : "AXTextArea"),
      read(field, kAXValueAttribute) as? String == (selected ? "🪴 [old] suffix" : "")
    else {
      print("Unexpected fixture state")
      exit(4)
    }
    let answers =
      selected
      ? ["new value"]
      : [
        "result = old_fields <= new_fields\n", "result = len(old_fields - new_fields)\n",
      ]
    for (index, code) in answers.enumerated() {
      writer.stage(code, slips: true)
      for press in 1...25 {
        guard let active = fixture(title), CFEqual(active, field) else { exit(5) }
        let message = writer.step(edit: selected || index > 0)
        if message == "Complete" {
          print(mode, "turn", index + 1, "edits", press)
          break
        }
        guard message.contains("left") || message.contains("Typo") else {
          print(mode, message)
          exit(6)
        }
      }
      guard read(field, kAXValueAttribute) as? String == (selected ? "🪴 [new value] suffix" : code)
      else {
        print("Value mismatch")
        exit(7)
      }
    }
  }
}
