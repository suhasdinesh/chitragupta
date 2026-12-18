import AppKit
import CoreAudio
import Foundation

/// Notices when a meeting app starts using the microphone, so Chitragupta can offer to record.
@MainActor
final class MicMonitor {
    static let meetingApps: [String: String] = [
        "com.google.Chrome": "Google Chrome", "com.apple.Safari": "Safari", "company.thebrowser.Browser": "Arc",
        "com.microsoft.edgemac": "Microsoft Edge", "us.zoom.xos": "Zoom", "com.microsoft.teams2": "Microsoft Teams",
        "com.tinyspeck.slackmacgap": "Slack", "com.hnc.Discord": "Discord", "com.apple.FaceTime": "FaceTime",
    ]
    static let pollInterval: TimeInterval = 3
    /// Don't ask about the same app again for this long after asking.
    static let quietPeriod: TimeInterval = 20 * 60

    private var timer: Timer?
    private var active: Set<String> = []
    private var lastPrompt: [String: Date] = [:]
    private let shouldPrompt: () -> Bool
    private let onMeetingStarted: (_ bundleID: String, _ name: String) -> Void

    init(shouldPrompt: @escaping () -> Bool, onMeetingStarted: @escaping (String, String) -> Void) {
        self.shouldPrompt = shouldPrompt
        self.onMeetingStarted = onMeetingStarted
    }

    func start() {
        timer = Timer.scheduledTimer(withTimeInterval: Self.pollInterval, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.poll() }
        }
    }

    private func poll() {
        let now = Self.meetingAppsUsingMic()
        let started = now.subtracting(active)
        active = now
        guard shouldPrompt() else { return }
        for bundleID in started {
            if let last = lastPrompt[bundleID], Date().timeIntervalSince(last) < Self.quietPeriod { continue }
            lastPrompt[bundleID] = Date()
            onMeetingStarted(bundleID, Self.meetingApps[bundleID] ?? bundleID)
        }
    }

    /// Meeting apps (by main bundle ID) with a process currently capturing audio input.
    static func meetingAppsUsingMic() -> Set<String> {
        var result: Set<String> = []
        for process in processObjects() where isRunningInput(process) {
            guard let bundle = bundleID(of: process), bundle != Bundle.main.bundleIdentifier else { continue }
            if let app = meetingApps.keys.first(where: { bundle == $0 || bundle.hasPrefix($0 + ".") }) {
                result.insert(app)
            }
        }
        return result
    }

    private static func address(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    }

    private static func processObjects() -> [AudioObjectID] {
        var addr = address(kAudioHardwarePropertyProcessObjectList)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(AudioObjectID.system, &addr, 0, nil, &size) == noErr, size > 0 else { return [] }
        var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(AudioObjectID.system, &addr, 0, nil, &size, &ids) == noErr else { return [] }
        return ids
    }

    private static func isRunningInput(_ process: AudioObjectID) -> Bool {
        var addr = address(kAudioProcessPropertyIsRunningInput)
        var value: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        return AudioObjectGetPropertyData(process, &addr, 0, nil, &size, &value) == noErr && value != 0
    }

    private static func bundleID(of process: AudioObjectID) -> String? {
        (try? process.read(kAudioProcessPropertyBundleID, defaultValue: "" as CFString) as String).flatMap { $0.isEmpty ? nil : $0 }
    }
}
