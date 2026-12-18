import AVFoundation

/// Records the default input device (the user's mic) into a TrackWriter.
///
/// When the audio hardware changes (headphones plugged in, a Bluetooth headset connecting and switching to its
/// call profile) AVAudioEngine stops silently. Restarting the same engine straight away can come back with a stale
/// input format and deliver nothing (seen 6 Oct 2026 with a Bluetooth headset), so a change is debounced until the
/// device settles and then a fresh engine is built. MeetingSession also calls `rebuild` when no mic audio arrives.
final class MicCapture {
    private var engine = AVAudioEngine()
    private var pendingRebuild: DispatchWorkItem?
    /// Bluetooth fires several configuration changes while it renegotiates; rebuild once, after they stop.
    static let settleSeconds = 1.0
    private let writer: TrackWriter
    private let log: CaptureLog
    private var configObserver: NSObjectProtocol?
    private(set) var restarts = 0

    init(writer: TrackWriter, log: CaptureLog) {
        self.writer = writer
        self.log = log
    }

    static func requestPermission() async -> Bool {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: return true
        case .notDetermined: return await AVCaptureDevice.requestAccess(for: .audio)
        default: return false
        }
    }

    func start() throws {
        try startEngine()
        observeConfigurationChanges()
    }

    func stop() {
        pendingRebuild?.cancel()
        pendingRebuild = nil
        if let configObserver { NotificationCenter.default.removeObserver(configObserver) }
        configObserver = nil
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
    }

    /// Tear the engine down and start a new one on the current default input.
    func rebuild(reason: String) {
        pendingRebuild?.cancel()
        pendingRebuild = nil
        log.write("mic: rebuilding (\(reason))")
        stop()
        engine = AVAudioEngine()
        do {
            try start()
            restarts += 1
        } catch {
            log.write("mic: rebuild failed: \(error.localizedDescription)")
        }
    }

    private func observeConfigurationChanges() {
        configObserver = NotificationCenter.default.addObserver(
            forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main
        ) { [weak self] _ in
            self?.handleConfigurationChange()
        }
    }

    /// macOS voice processing on the mic. OFF by default: in the same process it stops the meeting-app
    /// process tap from receiving any audio (seen 5 Oct 2026). Only enable for in-person recordings.
    static var voiceProcessingEnabled: Bool {
        UserDefaults.standard.object(forKey: "voiceProcessing") as? Bool ?? false
    }

    private func startEngine() throws {
        let input = engine.inputNode
        if Self.voiceProcessingEnabled {
            do {
                try input.setVoiceProcessingEnabled(true)
                // Keep the call itself at normal volume: duck other audio as little as macOS allows.
                input.voiceProcessingOtherAudioDuckingConfiguration =
                    AVAudioVoiceProcessingOtherAudioDuckingConfiguration(enableAdvancedDucking: false, duckingLevel: .min)
                log.write("mic: voice processing on (echo cancellation, noise suppression)")
            } catch {
                log.write("mic: voice processing unavailable, recording raw mic: \(error.localizedDescription)")
            }
        } else {
            log.write("mic: voice processing off (raw mic)")
        }
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else {
            throw CaptureError("No microphone input available")
        }
        input.installTap(onBus: 0, bufferSize: 4096, format: format) { [writer] buffer, time in
            writer.append(buffer, hostTime: time.isHostTimeValid ? time.hostTime : 0)
        }
        engine.prepare()
        try engine.start()
        log.write("mic: started (\(Int(format.sampleRate)) Hz, \(format.channelCount) ch)")
    }

    private func handleConfigurationChange() {
        log.write("mic: audio configuration changed; rebuilding once the device settles")
        pendingRebuild?.cancel()
        let work = DispatchWorkItem { [weak self] in self?.rebuild(reason: "configuration change") }
        pendingRebuild = work
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.settleSeconds, execute: work)
    }
}
