import AppKit
import CoreAudio
import Foundation

/// Where the "others" audio comes from.
enum AudioSourceChoice: Hashable {
    case app(bundleID: String, name: String)
    case allSystemAudio
    case inPerson

    var label: String {
        switch self {
        case .app(_, let name): return name
        case .allSystemAudio: return "All system audio"
        case .inPerson: return "None (in person)"
        }
    }

    var metaValue: String {
        switch self {
        case .app(let bundleID, _): return "app:\(bundleID)"
        case .allSystemAudio: return "system"
        case .inPerson: return "in-person"
        }
    }

    var tapTarget: TapTarget? {
        switch self {
        case .app(let bundleID, _): return .apps([bundleID])
        case .allSystemAudio: return .allSystemAudio
        case .inPerson: return nil
        }
    }

    /// Running apps worth offering, meeting apps first.
    static func available() -> [AudioSourceChoice] {
        let meetingApps = [
            "com.google.Chrome", "com.apple.Safari", "company.thebrowser.Browser", "com.microsoft.edgemac",
            "us.zoom.xos", "com.microsoft.teams2", "com.tinyspeck.slackmacgap", "com.hnc.Discord",
        ]
        let running = NSWorkspace.shared.runningApplications
            .filter { $0.activationPolicy == .regular }
            .compactMap { app -> (String, String)? in
                guard let id = app.bundleIdentifier, id != Bundle.main.bundleIdentifier else { return nil }
                return (id, app.localizedName ?? id)
            }
        let ranked = running.sorted { a, b in
            let ia = meetingApps.firstIndex(of: a.0) ?? Int.max
            let ib = meetingApps.firstIndex(of: b.0) ?? Int.max
            return ia != ib ? ia < ib : a.1 < b.1
        }
        return ranked.map { AudioSourceChoice.app(bundleID: $0.0, name: $0.1) } + [.allSystemAudio, .inPerson]
    }
}

/// One recording: mic track (+ others track unless in person), written into a meeting folder.
/// A watchdog rebuilds the process tap when meeting audio stops arriving or the output device
/// changes, so one hiccup cannot silently drop the rest of the meeting.
@MainActor
final class MeetingSession: ObservableObject {
    /// No meeting audio for this long counts as a stall.
    static let stallSeconds: TimeInterval = 3
    /// Minimum time between tap rebuild attempts.
    static let restartBackoff: TimeInterval = 5

    @Published private(set) var isRecording = false
    @Published private(set) var startedAt: Date?
    @Published private(set) var lastMessage: String?
    /// True while meeting audio is not arriving; drives the ⚠ menu bar icon.
    @Published private(set) var othersStalled = false
    @Published private(set) var tapRestarts = 0
    /// Set when a track isn't capturing (pre-flight failed, or the tap keeps stalling); drives the red icon.
    @Published private(set) var captureProblem: String?
    /// Called once per problem so the app can raise a notification.
    var onCaptureProblem: ((String) -> Void)?

    /// Rebuilds without any audio arriving before we tell the user loudly.
    static let alarmAfterRestarts = 3
    /// Seconds after Start to confirm both tracks are receiving audio.
    static let preflightSeconds: TimeInterval = 6

    private(set) var folder: URL?
    private var meta: MeetingMeta?
    private var log: CaptureLog?
    private var micWriter: TrackWriter?
    private var othersWriter: TrackWriter?
    private var mic: MicCapture?
    private var micRebuildsSinceAudio = 0
    private var nextMicRebuildAllowed = Date.distantPast
    private var tap: ProcessTapCapture?
    private var tapTarget: TapTarget?
    private var watchdog: Timer?
    private var nextRestartAllowed = Date.distantPast
    private var stalledSince: Date?
    private var isStarting = false
    private var restartsSinceAudio = 0
    private var deviceListener: AudioObjectPropertyListenerBlock?

    func start(store: ProjectStore, project: Project, title: String, description: String, attendees: [String] = [],
               mode: MeetingMode, source: AudioSourceChoice, reviewBeforeLedger: Bool? = nil,
               live: LiveClient? = nil, calendarEventID: String? = nil, meetCode: String? = nil) async {
        guard !isRecording, !isStarting else { return }  // a notification click and a menu click at once
        isStarting = true
        defer { isStarting = false }
        guard await MicCapture.requestPermission() else {
            lastMessage = "Microphone access is off. Enable it in System Settings → Privacy & Security → Microphone."
            return
        }
        let now = Date()
        do {
            let folder = try store.newMeetingFolder(project: project, startedAt: now, title: title)
            let log = CaptureLog(folder: folder)
            var meta = MeetingMeta(project: project.name, title: title, description: description, attendees: attendees,
                                   mode: mode, source: source.metaValue, startedAt: now, status: "recording",
                                   reviewBeforeLedger: reviewBeforeLedger)
            meta.calendarEventID = calendarEventID
            meta.meetCode = meetCode
            try meta.write(to: folder)
            log.write("session: start project=\(project.name) title=\(title) mode=\(mode.rawValue) source=\(source.metaValue)")

            let micWriter = try TrackWriter(fileURL: folder.appendingPathComponent("me.caf"))
            if let live { micWriter.onConverted = { [live] buffer in live.send(track: 0, buffer: buffer) } }
            let mic = MicCapture(writer: micWriter, log: log)
            try mic.start()

            self.folder = folder
            self.log = log
            self.micWriter = micWriter
            self.mic = mic
            self.tapTarget = source.tapTarget

            if let target = source.tapTarget {
                let writer = try TrackWriter(fileURL: folder.appendingPathComponent("others.caf"))
                if let live { writer.onConverted = { [live] buffer in live.send(track: 1, buffer: buffer) } }
                othersWriter = writer
                do {
                    tap = try startTap(target: target, writer: writer, log: log)
                } catch {
                    meta.warnings.append("others track failed to start: \(error.localizedDescription)")
                    lastMessage = "Meeting audio not captured yet — \(error.localizedDescription). Retrying."
                }
                installDeviceListener()
            }
            startWatchdog()  // mic always; meeting audio too when there is a tap

            self.meta = meta
            startedAt = now
            isRecording = true
            othersStalled = false
            tapRestarts = 0
            restartsSinceAudio = 0
            micRebuildsSinceAudio = 0
            nextMicRebuildAllowed = .distantPast
            captureProblem = nil
            schedulePreflight(source: source)
            if tap != nil || source == .inPerson { lastMessage = nil }
        } catch {
            lastMessage = "Could not start: \(error.localizedDescription)"
        }
    }

    func stop() {
        guard isRecording, var meta, let folder else { return }
        watchdog?.invalidate()
        watchdog = nil
        removeDeviceListener()
        mic?.stop()
        tap?.stop()
        micWriter?.close()
        othersWriter?.close()

        let writers = [("me", micWriter), ("others", othersWriter)].compactMap { name, writer in
            writer.map { (name, $0) }
        }
        let origin = writers.compactMap { $0.1.firstSampleHostTime }.min() ?? 0
        meta.tracks = writers.map { name, writer in
            let offset = writer.firstSampleHostTime.map { $0 - origin } ?? 0
            return (name, writer.fileURL.lastPathComponent, offset, writer.durationSeconds)
        }
        for (name, writer) in writers {
            if let error = writer.lastError { meta.warnings.append("\(name) track error: \(error.localizedDescription)") }
            if writer.framesWritten == 0 { meta.warnings.append("\(name) track is empty") }
            if writer.silenceFilledSeconds >= 1 {  // sub-second fills are normal clock jitter, not worth a warning
                meta.warnings.append("\(name) track has \(Int(writer.silenceFilledSeconds)) s of gaps filled with silence")
            }
        }
        if tapRestarts > 0 { meta.warnings.append("meeting audio tap restarted \(tapRestarts) times") }
        if let micRestarts = mic?.restarts, micRestarts > 0 { meta.warnings.append("mic restarted \(micRestarts) times") }
        meta.endedAt = Date()
        meta.status = "recorded"
        do {
            try meta.write(to: folder)
            lastMessage = meta.warnings.isEmpty ? "Saved \(folder.lastPathComponent)" : meta.warnings.joined(separator: "; ")
        } catch {
            lastMessage = "Recording saved but meta.toml failed: \(error.localizedDescription)"
        }
        log?.write("session: stop warnings=\(meta.warnings)")

        isRecording = false
        othersStalled = false
        captureProblem = nil
        startedAt = nil
        mic = nil
        tap = nil
        tapTarget = nil
        micWriter = nil
        othersWriter = nil
        self.meta = nil
        self.folder = nil
        self.log = nil
    }

    /// Shows a one-line message at the bottom of the menu.
    func report(_ message: String) {
        lastMessage = message
    }

    // MARK: - Problems the user must see

    private func raise(_ problem: String) {
        guard captureProblem != problem else { return }
        captureProblem = problem
        lastMessage = "⛔ " + problem
        log?.write("ALERT: \(problem)")
        onCaptureProblem?(problem)
    }

    /// A few seconds after Start, confirm each track is actually receiving audio.
    private func schedulePreflight(source: AudioSourceChoice) {
        let started = startedAt
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.preflightSeconds) { [weak self] in
            guard let self, self.isRecording, self.startedAt == started else { return }
            var missing: [String] = []
            if (self.micWriter?.framesWritten ?? 0) == 0 { missing.append("your microphone") }
            if source.tapTarget != nil, (self.othersWriter?.framesWritten ?? 0) == 0 {
                missing.append("the meeting audio from \(source.label)")
            }
            if missing.isEmpty {
                self.log?.write("preflight: both tracks receiving audio")
            } else {
                self.raise("Not capturing \(missing.joined(separator: " or ")) after \(Int(Self.preflightSeconds)) s. Check the source and permissions, then Stop and Start.")
            }
        }
    }

    // MARK: - Tap watchdog

    private func startTap(target: TapTarget, writer: TrackWriter, log: CaptureLog) throws -> ProcessTapCapture {
        let capture = ProcessTapCapture(target: target, writer: writer, log: log)
        try capture.start()
        return capture
    }

    private func startWatchdog() {
        watchdog = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.checkMeetingAudio() }
        }
    }

    /// The mic's own watchdog: no mic audio for a while (e.g. a Bluetooth headset switched profiles and the
    /// restarted engine went silent) → build a fresh mic engine; alarm if that keeps failing.
    private func checkMic() {
        guard isRecording, let mic, let micWriter else { return }
        guard micWriter.secondsSinceLastAppend >= Self.stallSeconds else {
            micRebuildsSinceAudio = 0
            if captureProblem?.hasPrefix("Not capturing your microphone") == true { captureProblem = nil }
            return
        }
        guard Date() >= nextMicRebuildAllowed else { return }
        nextMicRebuildAllowed = Date().addingTimeInterval(Self.restartBackoff)
        log?.write(String(format: "watchdog: no mic audio for %.1f s", micWriter.secondsSinceLastAppend))
        mic.rebuild(reason: "no audio")
        micRebuildsSinceAudio += 1
        if micRebuildsSinceAudio == Self.alarmAfterRestarts {
            raise("Not capturing your microphone: it stopped sending audio and rebuilding it didn't help. "
                  + "The other participants are still recorded. Check the input device in Control Centre, then Stop and Start.")
        }
    }

    private func checkMeetingAudio() {
        checkMic()
        guard isRecording, let othersWriter else { return }
        let silentFor = othersWriter.secondsSinceLastAppend
        if silentFor < Self.stallSeconds {
            if othersStalled {
                let lost = stalledSince.map { Int(Date().timeIntervalSince($0)) } ?? 0
                log?.write("watchdog: meeting audio flowing again after ~\(lost) s")
                othersStalled = false
                stalledSince = nil
                lastMessage = nil
            }
            restartsSinceAudio = 0
            if captureProblem?.hasPrefix("Not capturing the other") == true { captureProblem = nil }
            return
        }
        if !othersStalled {
            othersStalled = true
            stalledSince = Date()
            log?.write(String(format: "watchdog: no meeting audio for %.1f s", silentFor))
            lastMessage = "⚠ Meeting audio lost — reconnecting…"
        }
        restartTap(reason: "stall")
    }

    private func restartTap(reason: String) {
        guard isRecording, let tapTarget, let othersWriter, let log, Date() >= nextRestartAllowed else { return }
        nextRestartAllowed = Date().addingTimeInterval(Self.restartBackoff)
        tap?.stop()
        tap = nil
        do {
            tap = try startTap(target: tapTarget, writer: othersWriter, log: log)
            tapRestarts += 1
            restartsSinceAudio += 1
            log.write("watchdog: tap rebuilt (\(reason)), restart #\(tapRestarts)")
            if restartsSinceAudio == Self.alarmAfterRestarts {
                raise("Not capturing the other participants: the meeting audio isn't reaching Chitragupta. Your own voice is still recorded. Try Stop and Start, or switch Meeting audio.")
            }
        } catch {
            log.write("watchdog: tap rebuild failed (\(reason)): \(error.localizedDescription)")
        }
    }

    // MARK: - Output device changes

    private static var defaultOutputAddresses: [AudioObjectPropertyAddress] {
        [kAudioHardwarePropertyDefaultOutputDevice, kAudioHardwarePropertyDefaultSystemOutputDevice].map {
            AudioObjectPropertyAddress(mSelector: $0, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        }
    }

    private func installDeviceListener() {
        let listener: AudioObjectPropertyListenerBlock = { [weak self] _, _ in
            MainActor.assumeIsolated {
                self?.log?.write("device: default output changed")
                self?.nextRestartAllowed = .distantPast
                self?.restartTap(reason: "output device changed")
            }
        }
        for var address in Self.defaultOutputAddresses {
            AudioObjectAddPropertyListenerBlock(AudioObjectID.system, &address, DispatchQueue.main, listener)
        }
        deviceListener = listener
    }

    private func removeDeviceListener() {
        guard let deviceListener else { return }
        for var address in Self.defaultOutputAddresses {
            AudioObjectRemovePropertyListenerBlock(AudioObjectID.system, &address, DispatchQueue.main, deviceListener)
        }
        self.deviceListener = nil
    }
}
