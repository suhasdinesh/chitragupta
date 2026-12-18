import Foundation
import OSLog

/// Why the worker can't run, shown in the menu, the main window and on meetings waiting to be transcribed.
struct WorkerProblem: Equatable, Sendable {
    /// The engine's own one-line error ("Apex model not found at …").
    let detail: String
    /// A speech model is missing or broken: the setup assistant reinstalls it.
    let needsRepair: Bool

    var title: String { needsRepair ? "A speech model is missing" : "Transcription has stopped" }
    var advice: String {
        needsRepair
            ? "Meetings will wait until it's back. Repair reinstalls only what's missing; your recordings are safe."
            : "Meetings will wait until it runs again; your recordings are safe. Send Diagnostics if this keeps happening."
    }
}

/// Keeps `chitragupta watch` running for as long as the app runs: transcribes finished recordings and runs
/// the summary + ledger pass. Restarts it if it exits; stops it when the app quits. A worker that keeps dying
/// right after starting is reported as a `problem` instead of being restarted silently forever.
@MainActor
final class WorkerSupervisor: ObservableObject {
    @Published private(set) var isRunning = false
    @Published private(set) var restarts = 0
    @Published private(set) var lastError: String?
    @Published private(set) var problem: WorkerProblem?
    var onProblem: ((WorkerProblem) -> Void)?

    static let restartDelay: TimeInterval = 10
    /// A worker that exits sooner than this after starting counts as failing to start.
    static let healthyAfter: TimeInterval = 60
    static let failuresBeforeProblem = 2

    private var startedAt: Date?
    private var quickFailures = 0

    private let home: URL
    private var process: Process?
    private var stopping = false
    private let logger = Logger(subsystem: "com.suhas.chitragupta", category: "worker")

    nonisolated static var logURL: URL {
        FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/Chitragupta/worker.log")
    }

    init(home: URL) {
        self.home = home
    }

    func start() {
        guard process == nil else { return }
        stopping = false
        guard let uv = EngineClient.uvPath, let engineDir = EngineClient.engineDir(home: home) else {
            lastError = "Worker not started: uv or engine_dir missing"
            return
        }
        do {
            try FileManager.default.createDirectory(at: Self.logURL.deletingLastPathComponent(), withIntermediateDirectories: true)
            if !FileManager.default.fileExists(atPath: Self.logURL.path) {
                FileManager.default.createFile(atPath: Self.logURL.path, contents: nil)
            }
            let log = try FileHandle(forWritingTo: Self.logURL)
            try log.seekToEnd()

            let process = Process()
            process.executableURL = URL(fileURLWithPath: uv)
            process.arguments = ["run", "--quiet", "--project", engineDir, "chitragupta", "watch", "--interval", "20"]
            process.environment = Self.environment(home: home)
            process.standardOutput = log
            process.standardError = log
            process.terminationHandler = { [weak self] finished in
                Task { @MainActor in self?.handleExit(status: finished.terminationStatus) }
            }
            try process.run()
            self.process = process
            isRunning = true
            lastError = nil
            startedAt = Date()
            DispatchQueue.main.asyncAfter(deadline: .now() + Self.healthyAfter) { [weak self, weak process] in
                guard let self, let process, process === self.process, process.isRunning else { return }
                self.quickFailures = 0
                if self.problem?.detail.hasPrefix("Missing: ") != true {
                    self.problem = nil  // it stayed up: whatever was wrong is fixed (a missing model stays until Repair)
                }
            }
            logger.info("worker started (pid \(process.processIdentifier))")
        } catch {
            lastError = "Worker failed to start: \(error.localizedDescription)"
            report(WorkerProblem(detail: error.localizedDescription, needsRepair: false))
            scheduleRestart()
        }
    }

    func stop() {
        stopping = true
        process?.terminate()
        process = nil
        isRunning = false
    }

    private func handleExit(status: Int32) {
        process = nil
        isRunning = false
        guard !stopping else { return }
        lastError = "Worker exited (status \(status)); restarting"
        logger.error("worker exited with status \(status)")
        if let startedAt, Date().timeIntervalSince(startedAt) < Self.healthyAfter {
            quickFailures += 1
            if quickFailures >= Self.failuresBeforeProblem {
                report(Self.diagnose(Self.lastEngineError() ?? "The worker exits right after starting (status \(status))."))
            }
        } else {
            quickFailures = 0
        }
        scheduleRestart()
    }

    /// Models the engine says aren't installed (checked at launch), e.g. after a cache clean-up removed one.
    func reportMissingModels(_ titles: [String]) {
        guard !titles.isEmpty, problem == nil else { return }
        report(WorkerProblem(detail: "Missing: " + titles.joined(separator: ", "), needsRepair: true))
    }

    func clearMissingModels() {
        if problem?.detail.hasPrefix("Missing: ") == true { problem = nil }
    }

    private func report(_ new: WorkerProblem) {
        guard new != problem else { return }
        let first = problem == nil
        problem = new
        if first { onProblem?(new) }
    }

    nonisolated static func diagnose(_ detail: String) -> WorkerProblem {
        let lowered = detail.lowercased()
        let repair = lowered.contains("model not found") || lowered.contains("model_path")
            || (lowered.contains("safetensors") && lowered.contains("no such file"))
        return WorkerProblem(detail: detail, needsRepair: repair)
    }

    /// The latest fatal error in the log's tail: "chitragupta: <message>" (cli.main's known errors) or the last
    /// line of a Python traceback ("KeyError: …").
    nonisolated static func lastEngineError(in url: URL = logURL, tailBytes: UInt64 = 32_768) -> String? {
        guard let handle = try? FileHandle(forReadingFrom: url) else { return nil }
        defer { try? handle.close() }
        let end = (try? handle.seekToEnd()) ?? 0
        try? handle.seek(toOffset: end > tailBytes ? end - tailBytes : 0)
        guard let data = try? handle.readToEnd(), let text = String(data: data, encoding: .utf8) else { return nil }
        for line in text.split(separator: "\n").reversed() {
            if line.hasPrefix("chitragupta: ") { return String(line.dropFirst("chitragupta: ".count)) }
            if line.range(of: #"^[A-Za-z_.]+(Error|Exception): "#, options: .regularExpression) != nil { return String(line) }
        }
        return nil
    }

    private func scheduleRestart() {
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.restartDelay) { [weak self] in
            guard let self, !self.stopping, self.process == nil else { return }
            self.restarts += 1
            self.start()
        }
    }

    /// GUI apps don't inherit the shell PATH; give the engine what it needs to find uv, ffmpeg and claude.
    nonisolated static func environment(home: URL) -> [String: String] {
        var environment = ProcessInfo.processInfo.environment
        let user = FileManager.default.homeDirectoryForCurrentUser.path
        let extra = ["/opt/homebrew/bin", "/usr/local/bin", "\(user)/.local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
        environment["PATH"] = (extra + [environment["PATH"] ?? ""]).joined(separator: ":")
        environment["CHITRAGUPTA_HOME"] = home.path
        environment["PYTHONUNBUFFERED"] = "1"
        environment["CHITRAGUPTA_PARENT_PID"] = String(ProcessInfo.processInfo.processIdentifier)
        if EngineClient.usesBundledEngine(home: home) {
            // The app bundle is read-only and signed: the engine's Python environment lives in the app home,
            // installed exactly from the bundled lockfile.
            environment["UV_PROJECT_ENVIRONMENT"] = home.appendingPathComponent("engine-env").path
            environment["UV_FROZEN"] = "1"
            environment["UV_NO_DEV"] = "1"  // testers don't need the test tools
            environment["PYTHONPYCACHEPREFIX"] = home.appendingPathComponent("pycache").path  // never write into the app
        }
        return environment
    }
}
