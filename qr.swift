import AppKit
import CoreImage

// Read the credential only from stdin. Do not save it or put it on the clipboard.
guard let line = readLine(), line.utf8.count <= 4096,
      let url = URLComponents(string: line), url.scheme == "https",
      url.host != nil, url.path == "/pair", !(url.fragment ?? "").isEmpty,
      let filter = CIFilter(name: "CIQRCodeGenerator") else { exit(1) }
filter.setValue(Data(line.utf8), forKey: "inputMessage")
filter.setValue("M", forKey: "inputCorrectionLevel")
guard let code = filter.outputImage else { exit(1) }
let factor = floor(440 / code.extent.width)
let scaled = code.transformed(by: CGAffineTransform(scaleX: factor, y: factor))
guard let bitmap = CIContext().createCGImage(scaled, from: scaled.extent) else { exit(1) }
if CommandLine.arguments.contains("--check") { exit(0) }

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 544, height: 544),
                      styleMask: [.titled, .closable], backing: .buffered, defer: false)
window.title = "T3 Mobile · Scan in T3 Code · Close to cancel"
window.sharingType = .none
window.isReleasedWhenClosed = false
window.backgroundColor = .white
let size = scaled.extent.size
let margin = floor((544 - size.width) / 2)
let image = NSImageView(frame: NSRect(origin: NSPoint(x: margin, y: margin), size: size))
image.image = NSImage(cgImage: bitmap, size: size)
image.imageScaling = .scaleNone
window.contentView?.addSubview(image)
let observer = NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification,
    object: window, queue: .main) { _ in exit(0) }
window.center()
window.makeKeyAndOrderFront(nil)
app.activate(ignoringOtherApps: true)
Timer.scheduledTimer(withTimeInterval: 180, repeats: false) { _ in exit(0) }
app.run()
