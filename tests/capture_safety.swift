import Foundation

func expect(_ condition: @autoclosure () -> Bool, _ message: String) {
  guard condition() else { fatalError(message) }
}

@main
enum CaptureSafetyTests {
  static func main() {
    expect(
      CaptureExclusionPlan.choose(applicationAvailable: true, panelWindowAvailable: false)
        == .application,
      "self-app exclusion should protect hidden and reopened windows")
    expect(
      CaptureExclusionPlan.choose(applicationAvailable: false, panelWindowAvailable: true)
        == .panelWindow,
      "the exact panel window should be excluded when the app is not listed")
    expect(
      CaptureExclusionPlan.choose(applicationAvailable: false, panelWindowAvailable: false)
        == .suppressPanel,
      "the panel should stay unavailable when no exclusion can be established")
    let ownPanel = CaptureWindowReference(windowID: 42, processID: 100)
    let otherWindow = CaptureWindowReference(windowID: 43, processID: 101)
    let fixture = [ownPanel, otherWindow]
    expect(
      CaptureExclusionPlan.matchingPanelWindowID(42, processID: 100, windows: fixture) == 42,
      "the hidden panel's stable window ID should remain excluded after reopening")
    expect(
      CaptureExclusionPlan.matchingPanelWindowID(43, processID: 100, windows: fixture) == nil,
      "a window owned by another process must not stand in for the Desk panel")
    expect(
      CaptureStartFailure.isPermissionRejection(
        domain: "screen-capture", code: -3801, captureDomain: "screen-capture"),
      "the user-declined capture error should identify a permission-blocked start")
    expect(
      !CaptureStartFailure.isPermissionRejection(
        domain: "screen-capture", code: -3802, captureDomain: "screen-capture"),
      "other capture errors should not be reported as permission rejection")
    expect(
      !CaptureStartFailure.isPermissionRejection(
        domain: "other", code: -3801, captureDomain: "screen-capture"),
      "a matching numeric code in another domain is not a permission rejection")

    let sessions = CaptureSessionGate()
    let issued = Date(timeIntervalSinceReferenceDate: 40)
    let first = sessions.begin(requestedAt: issued)
    expect(sessions.startTimeLeft(first, now: issued) == 8, "new requests have time to start")
    expect(
      sessions.startTimeLeft(first, now: issued.addingTimeInterval(7)) == 1,
      "delay while opening the app counts towards the deadline")
    expect(
      sessions.startTimeLeft(first, now: issued.addingTimeInterval(8)) == 0,
      "a delayed start must expire before the practice controller gives up")
    expect(
      sessions.startTimeLeft(first, now: issued.addingTimeInterval(-1)) == 0,
      "a clock change must not extend a pending request indefinitely")
    expect(sessions.isCurrent(first), "new session should be current")
    let second = sessions.begin()
    expect(sessions.startTimeLeft(first, now: issued) == 0, "replaced starts cannot resume")
    expect(!sessions.isCurrent(first), "callbacks from a replaced session should be stale")
    expect(!sessions.end(first), "a stale callback must not end the current session")
    expect(sessions.isCurrent(second), "a stale callback must leave the new session active")
    expect(sessions.end(second), "the current session should end")
    expect(!sessions.isCurrent(second), "callbacks after finish should be stale")
    print("capture safety checks passed")
  }
}
