import Foundation

enum CaptureExclusionPlan: Equatable {
  case application
  case panelWindow
  case suppressPanel

  static func choose(applicationAvailable: Bool, panelWindowAvailable: Bool) -> Self {
    if applicationAvailable { return .application }
    if panelWindowAvailable { return .panelWindow }
    return .suppressPanel
  }

  static func matchingPanelWindowID(
    _ panelWindowID: UInt32?, processID: Int32, windows: [CaptureWindowReference]
  ) -> UInt32? {
    guard let panelWindowID,
      windows.contains(where: { $0.windowID == panelWindowID && $0.processID == processID })
    else { return nil }
    return panelWindowID
  }
}

struct CaptureWindowReference {
  let windowID: UInt32
  let processID: Int32
}

enum CaptureStartFailure {
  static func isPermissionRejection(domain: String, code: Int, captureDomain: String) -> Bool {
    domain == captureDomain && code == -3801
  }
}

/// Rejects callbacks and async work from any capture session that has ended.
final class CaptureSessionGate {
  private(set) var current: UUID?
  // The practice controller waits ten seconds for REC. Start commands can
  // sit on disk while the app opens or its main run loop is occupied.
  static let startTimeout: TimeInterval = 8
  private var requestedAt = Date.distantPast

  @discardableResult
  func begin(requestedAt: Date = Date()) -> UUID {
    let id = UUID()
    current = id
    self.requestedAt = requestedAt
    return id
  }

  func isCurrent(_ id: UUID) -> Bool { current == id }

  func startTimeLeft(_ id: UUID, now: Date = Date()) -> TimeInterval {
    let age = now.timeIntervalSince(requestedAt)
    guard isCurrent(id), age >= 0 else { return 0 }
    return max(0, Self.startTimeout - age)
  }

  @discardableResult
  func end(_ id: UUID) -> Bool {
    guard current == id else { return false }
    current = nil
    return true
  }
}
