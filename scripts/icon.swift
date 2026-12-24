import AppKit

func color(_ hex: Int) -> NSColor {
  NSColor(
    srgbRed: CGFloat(hex >> 16 & 255) / 255, green: CGFloat(hex >> 8 & 255) / 255,
    blue: CGFloat(hex & 255) / 255, alpha: 1)
}

let dest = URL(fileURLWithPath: CommandLine.arguments[1])
try FileManager.default.createDirectory(at: dest, withIntermediateDirectories: true)
for dimension in [16, 32, 128, 256, 512] {
  for scale in 1...2 {
    let size = dimension * scale
    let bitmap = NSBitmapImageRep(
      bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size,
      bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
      colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
    let factor = CGFloat(size) / 1024
    let transform = NSAffineTransform()
    transform.scale(by: factor)
    transform.concat()
    let card = NSBezierPath(
      roundedRect: NSRect(x: 60, y: 60, width: 904, height: 904), xRadius: 210, yRadius: 210)
    NSGradient(starting: color(0x193644), ending: color(0x071721))!.draw(in: card, angle: -70)
    color(0x294654).setStroke()
    card.lineWidth = 8
    card.stroke()
    let speech = NSBezierPath(
      roundedRect: NSRect(x: 193, y: 292, width: 638, height: 488), xRadius: 117, yRadius: 117)
    let pointer = NSBezierPath()
    pointer.move(to: NSPoint(x: 280, y: 340))
    pointer.line(to: NSPoint(x: 280, y: 162))
    pointer.line(to: NSPoint(x: 473, y: 312))
    pointer.close()
    color(0x9fe8c9).setFill()
    speech.fill()
    pointer.fill()
    color(0x0d2a35).setFill()
    for (i, height) in [108, 196, 316, 202, 128].enumerated() {
      NSBezierPath(
        roundedRect: NSRect(
          x: CGFloat(286 + i * 97), y: 536 - CGFloat(height) / 2, width: 64, height: CGFloat(height)
        ), xRadius: 32, yRadius: 32
      ).fill()
    }
    NSGraphicsContext.restoreGraphicsState()
    let name = "icon_\(dimension)x\(dimension)" + (scale == 2 ? "@2x" : "") + ".png"
    try bitmap.representation(using: .png, properties: [:])!.write(
      to: dest.appendingPathComponent(name))
  }
}
