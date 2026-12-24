import Foundation

@main
enum MacFieldChecks {
  static func main() throws {
    let resources = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)

    let insertion = try MacField.plannerOutput(
      source: "", target: "let value = 42", slips: false, resources: resources)
    precondition(insertion.count == 4, "one planned change per keypress")
    precondition(insertion.first?[0] as? Int == 0, "empty caret starts at UTF-16 offset zero")
    precondition(insertion.allSatisfy { ($0[1] as? Int) == 0 }, "insertion does not delete source")

    let unicode = try MacField.plannerOutput(
      source: "🧪 old", target: "🧪 new", slips: false, resources: resources)
    precondition(unicode.count == 1, "single replacement")
    precondition(unicode[0][0] as? Int == 3, "planner uses UTF-16 offsets after astral characters")
    precondition(unicode[0][1] as? Int == 3, "planner delete length uses UTF-16 units")

    let slipped = try MacField.plannerOutput(
      source: "", target: "alpha beta gamma delta", slips: true, resources: resources)
    precondition(
      slipped.contains { $0[3] as? String == "typo" }, "occasionally plans a visible typo")
    precondition(
      slipped.contains { $0[3] as? String == "repair" }, "repair gets its own later press")

    do {
      _ = try MacField.plannerOutput(
        source: String(repeating: "x", count: 8001), target: "y", slips: false, resources: resources
      )
      preconditionFailure("oversized source must be rejected")
    } catch {
      // Expected: Python planner enforces the same 8,000-codepoint limit.
    }

    print("MacField planner checks passed")
  }
}
