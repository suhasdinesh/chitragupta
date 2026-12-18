import AVFoundation
import Foundation
import OSLog

/// One nudge or caption from the live engine.
struct LiveEvent: Identifiable, Hashable {
    let id = UUID()
    let type: String      // caption | nudge | status
    let kind: String      // contradiction | recall | unresolved | suggestion (nudges)
    let text: String
    let speaker: String
    let at: Double
    let interrupt: Bool
    let entryID: String?
    let receivedAt = Date()
}

/// Runs `chitragupta live` for the duration of an Assist/Critical meeting, streams both tracks to it
/// over a local WebSocket, and publishes captions and nudges for the strip.
@MainActor
final class LiveClient: ObservableObject {
    enum State: Equatable { case off, starting, live, failed(String) }

    @Published private(set) var state: State = .off
    @Published private(set) var nudges: [LiveEvent] = []
    @Published private(set) var captions: [LiveEvent] = []
    /// The latest interrupting nudge, shown in the strip until it fades.
    @Published private(set) var alert: LiveEvent?
    /// "sarvam" or "local", as reported by the engine once live.
    @Published private(set) var engine: String?

    static let port = 8765
    static let alertSeconds: TimeInterval = 10

    private let home: URL
    private var server: Process?
    private var socket: URLSessionWebSocketTask?
    private let logger = Logger(subsystem: "com.suhas.chitragupta", category: "live")
    private var startCommand: [String: Any] = [:]

    init(home: URL) {
        self.home = home
    }

    func start(sakshi: URL, meeting: URL, title: String, attendees: [String], mode: MeetingMode) {
        stop()
        nudges = []
        captions = []
        alert = nil
        engine = nil
        state = .starting
        startCommand = ["type": "start", "sakshi": sakshi.path, "meeting": meeting.path, "title": title,
                        "attendees": attendees, "mode": mode.rawValue]
        launchServer()
        Task { await connectWhenReady() }
    }

    func stop() {
        if let socket {
            sendText(["type": "stop"])
            socket.cancel(with: .goingAway, reason: nil)
        }
        socket = nil
        server?.terminate()
        server = nil
        if state != .off { state = .off }
    }

    /// Fills the strip with sample content (used by `--snapshot` to render it without a meeting).
    func loadPreview(alert showAlert: Bool, empty: Bool = false) {
        if empty {
            state = .live
            engine = "local"
            return
        }
        state = .live
        engine = "local"
        func nudge(_ kind: String, _ text: String, interrupt: Bool = false) -> LiveEvent {
            LiveEvent(type: "nudge", kind: kind, text: text, speaker: "", at: 0, interrupt: interrupt, entryID: nil)
        }
        nudges = [
            nudge("contradiction", "⚠ D-001: Discovery was capped at one month (Mohan, Oct 1)", interrupt: true),
            nudge("recall", "A-006 Meet Ravi Menon to break the ORB boxes down in detail (due 2026-10-05)"),
            nudge("unresolved", "Not discussed yet: Q-003 Where does the omni-channel platform live, and who builds it?"),
            nudge("suggestion", "Ask Pradeep who owns AI evaluator recalibration for Spark"),
            nudge("recall", "C-003 Discovery covers all of ORB (Spark, Launch, Boost) plus ATL, FPO and SHG"),
        ]
        captions = [
            LiveEvent(type: "caption", kind: "", text: "I think discovery should run for six weeks, one month is too short.",
                      speaker: "Others", at: 0, interrupt: false, entryID: nil),
        ]
        alert = showAlert ? nudges.first : nil
    }

    func askAnythingMissed() {
        sendText(["type": "suggest"])
    }

    /// Called from audio threads with 16 kHz mono float samples; sends int16 PCM tagged with the track.
    nonisolated func send(track: UInt8, buffer: AVAudioPCMBuffer) {
        guard let samples = buffer.floatChannelData?[0], buffer.frameLength > 0 else { return }
        var data = Data(capacity: Int(buffer.frameLength) * 2 + 1)
        data.append(track)
        for i in 0..<Int(buffer.frameLength) {
            let value = Int16(max(-1, min(1, samples[i])) * 32767)
            withUnsafeBytes(of: value.littleEndian) { data.append(contentsOf: $0) }
        }
        let payload = data
        Task { @MainActor [weak self] in
            guard let self, self.state == .live, let socket = self.socket else { return }
            socket.send(.data(payload)) { _ in }
        }
    }

    // MARK: - Server and socket

    private func launchServer() {
        guard let uv = EngineClient.uvPath, let engineDir = EngineClient.engineDir(home: home) else {
            state = .failed("uv or engine_dir missing")
            return
        }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: uv)
        process.arguments = ["run", "--quiet", "--project", engineDir, "chitragupta", "live", "--port", String(Self.port)]
        process.environment = WorkerSupervisor.environment(home: home)
        let log = WorkerSupervisor.logURL.deletingLastPathComponent().appendingPathComponent("live.log")
        FileManager.default.createFile(atPath: log.path, contents: nil)
        if let handle = try? FileHandle(forWritingTo: log) {
            process.standardOutput = handle
            process.standardError = handle
        }
        do {
            try process.run()
            server = process
        } catch {
            state = .failed("Live engine failed to start: \(error.localizedDescription)")
        }
    }

    /// Models take ~15 s to load; retry the connection until the server answers "ready".
    private func connectWhenReady() async {
        for _ in 0..<60 {
            guard state == .starting, server != nil else { return }
            let task = URLSession.shared.webSocketTask(with: URL(string: "ws://127.0.0.1:\(Self.port)")!)
            task.resume()
            if let first = try? await task.receive(), case .string(let text) = first, text.contains("ready") {
                socket = task
                state = .live
                sendText(startCommand)
                receiveLoop(task)
                logger.info("live connected")
                return
            }
            task.cancel()
            try? await Task.sleep(nanoseconds: 1_000_000_000)
        }
        if state == .starting { state = .failed("Live engine didn't start (see ~/Library/Logs/Chitragupta/live.log)") }
    }

    private func receiveLoop(_ task: URLSessionWebSocketTask) {
        task.receive { [weak self] result in
            Task { @MainActor in
                guard let self, self.socket === task else { return }
                switch result {
                case .success(.string(let text)):
                    self.handle(text)
                    self.receiveLoop(task)
                case .success:
                    self.receiveLoop(task)
                case .failure(let error):
                    if self.state == .live { self.state = .failed("Live connection lost: \(error.localizedDescription)") }
                }
            }
        }
    }

    private func handle(_ text: String) {
        guard let data = text.data(using: .utf8),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let type = json["type"] as? String else { return }
        if type == "status" {
            if let reported = json["engine"] as? String { engine = reported }
            return
        }
        let event = LiveEvent(
            type: type, kind: json["kind"] as? String ?? "", text: json["text"] as? String ?? "",
            speaker: json["speaker"] as? String ?? "", at: json["at"] as? Double ?? 0,
            interrupt: json["interrupt"] as? Bool ?? false, entryID: json["entry_id"] as? String
        )
        if type == "caption" {
            captions = Array((captions + [event]).suffix(40))
            return
        }
        nudges.insert(event, at: 0)
        if event.interrupt {
            alert = event
            DispatchQueue.main.asyncAfter(deadline: .now() + Self.alertSeconds) { [weak self] in
                if self?.alert?.id == event.id { self?.alert = nil }
            }
        }
    }

    private func sendText(_ object: [String: Any]) {
        guard let socket, let data = try? JSONSerialization.data(withJSONObject: object),
              let text = String(data: data, encoding: .utf8) else { return }
        socket.send(.string(text)) { _ in }
    }
}
