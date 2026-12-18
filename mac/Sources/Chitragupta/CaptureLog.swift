import Foundation
import OSLog

/// Append-only capture.log in the meeting folder: tap starts, device changes, stalls, restarts.
/// Lets us explain after the fact why a track has a gap.
final class CaptureLog {
    private let url: URL
    private let lock = NSLock()
    private let formatter = ISO8601DateFormatter()
    private let logger = Logger(subsystem: "com.suhas.chitragupta", category: "capture")

    init(folder: URL) {
        url = folder.appendingPathComponent("capture.log")
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    }

    func write(_ message: String) {
        logger.info("\(message, privacy: .public)")
        lock.lock()
        defer { lock.unlock() }
        let line = Data("\(formatter.string(from: Date())) \(message)\n".utf8)
        if let handle = try? FileHandle(forWritingTo: url) {
            defer { try? handle.close() }
            _ = try? handle.seekToEnd()
            try? handle.write(contentsOf: line)
        } else {
            try? line.write(to: url)
        }
    }
}
