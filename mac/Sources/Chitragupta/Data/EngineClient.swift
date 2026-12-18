import Foundation

/// Runs the Python engine (`uv run --project <engine_dir> chitragupta …`). The engine is the only
/// writer of the ledger and settings; the app asks it to make changes.
struct EngineClient {
    struct Failure: LocalizedError {
        let message: String
        var errorDescription: String? { message }
    }

    let home: URL

    /// The engine's source: a developer checkout named by `engine_dir` in config.toml, else the copy bundled in the app.
    static func engineDir(home: URL) -> String? {
        let config = home.appendingPathComponent("config.toml")
        if let text = try? String(contentsOf: config, encoding: .utf8),
           let dir = TOMLLite.parse(text)["engine_dir"] as? String,
           FileManager.default.fileExists(atPath: (dir as NSString).appendingPathComponent("pyproject.toml")) {
            return dir
        }
        return bundledEngineDir
    }

    static var bundledEngineDir: String? {
        guard let dir = Bundle.main.resourceURL?.appendingPathComponent("engine").path,
              FileManager.default.fileExists(atPath: (dir as NSString).appendingPathComponent("pyproject.toml")) else { return nil }
        return dir
    }

    static func usesBundledEngine(home: URL) -> Bool {
        engineDir(home: home) != nil && engineDir(home: home) == bundledEngineDir
    }

    /// uv: the copy bundled in the app first (testers need nothing installed), then the usual install locations.
    static var uvPath: String? {
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let bundled = Bundle.main.resourceURL?.appendingPathComponent("bin/uv").path
        return ([bundled].compactMap { $0 } + ["/opt/homebrew/bin/uv", "/usr/local/bin/uv", "\(home)/.local/bin/uv", "\(home)/.cargo/bin/uv"])
            .first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    /// Runs one command and yields its stdout line by line as it is written (the copilot's streamed answer).
    /// Ending the stream early (e.g. Stop) terminates the process.
    func stream(_ arguments: [String]) -> AsyncThrowingStream<String, Error> {
        streamUV { engineDir in ["run", "--quiet", "--project", engineDir, "chitragupta"] + arguments }
    }

    /// Installs the engine's Python environment (`uv sync`), yielding uv's progress lines (stdout and stderr).
    func syncEngine() -> AsyncThrowingStream<String, Error> {
        streamUV(mergeStderr: true) { engineDir in ["sync", "--project", engineDir] }
    }

    private func streamUV(mergeStderr: Bool = false, _ arguments: @escaping (String) -> [String]) -> AsyncThrowingStream<String, Error> {
        AsyncThrowingStream { continuation in
            guard let uv = Self.uvPath, let engineDir = Self.engineDir(home: home) else {
                continuation.finish(throwing: Failure(message: "The engine isn't set up (uv or engine_dir missing)"))
                return
            }
            let process = Process()
            process.executableURL = URL(fileURLWithPath: uv)
            process.arguments = arguments(engineDir)
            process.environment = WorkerSupervisor.environment(home: home)
            process.standardInput = FileHandle.nullDevice
            let out = Pipe(), err = Pipe()
            process.standardOutput = out
            process.standardError = err
            let lines = LineSplitter { continuation.yield($0) }
            let errLines = LineSplitter { continuation.yield($0) }
            let errText = TextBuffer()
            out.fileHandleForReading.readabilityHandler = { handle in lines.append(handle.availableData) }
            err.fileHandleForReading.readabilityHandler = { handle in
                let data = handle.availableData
                errText.append(data)
                if mergeStderr { errLines.append(data) }
            }
            process.terminationHandler = { finished in
                out.fileHandleForReading.readabilityHandler = nil
                err.fileHandleForReading.readabilityHandler = nil
                lines.append(out.fileHandleForReading.readDataToEndOfFile())
                lines.flush()
                errText.append(err.fileHandleForReading.readDataToEndOfFile())
                if mergeStderr { errLines.flush() }
                guard finished.terminationStatus == 0, finished.terminationReason == .exit else {
                    let text = errText.string
                    let message = text.split(separator: "\n").last { $0.hasPrefix("chitragupta:") }
                        .map { String($0.dropFirst("chitragupta: ".count)) }
                        ?? text.split(separator: "\n").last.map(String.init)
                    continuation.finish(throwing: Failure(message: message ?? "The engine stopped (\(finished.terminationStatus))"))
                    return
                }
                continuation.finish()
            }
            continuation.onTermination = { _ in if process.isRunning { process.terminate() } }
            do {
                try process.run()
            } catch {
                continuation.finish(throwing: error)
            }
        }
    }

    /// Runs one command off the main thread; returns stdout or throws with the engine's error message.
    func run(_ arguments: [String], stdin: String? = nil) async throws -> String {
        guard let uv = Self.uvPath else { throw Failure(message: "uv not found; install it to use the engine") }
        guard let engineDir = Self.engineDir(home: home) else {
            throw Failure(message: "engine_dir is not set in \(home.path)/config.toml")
        }

        return try await Task.detached(priority: .userInitiated) {
            let process = Process()
            process.executableURL = URL(fileURLWithPath: uv)
            process.arguments = ["run", "--quiet", "--project", engineDir, "chitragupta"] + arguments
            process.environment = WorkerSupervisor.environment(home: home)
            let out = Pipe(), err = Pipe(), input = Pipe()
            process.standardOutput = out
            process.standardError = err
            process.standardInput = input
            try process.run()
            if let stdin { input.fileHandleForWriting.write(Data((stdin + "\n").utf8)) }
            try input.fileHandleForWriting.close()
            let output = out.fileHandleForReading.readDataToEndOfFile()
            let errors = err.fileHandleForReading.readDataToEndOfFile()
            process.waitUntilExit()
            guard process.terminationStatus == 0 else {
                let text = String(decoding: errors, as: UTF8.self)
                let message = text.split(separator: "\n").last { $0.hasPrefix("chitragupta:") }
                    .map { String($0.dropFirst("chitragupta: ".count)) } ?? text.suffix(300).description
                throw Failure(message: message)
            }
            return String(decoding: output, as: UTF8.self)
        }.value
    }
}

/// `chitragupta status` output, shown in Settings.
struct EngineStatus: Decodable {
    struct ProjectSettings: Decodable, Identifiable {
        let name: String
        let path: String
        let privacy: String
        let default_mode: String
        let glossary: [String]
        let review_before_ledger: Bool?
        var id: String { path }
    }

    struct Claude: Decodable {
        let found: Bool
        let logged_in: Bool
    }

    struct Copilot: Decodable {
        struct Backends: Decodable {
            let claude: Bool
            let codex: Bool
            let gemini: Bool?
        }
        let model: String
        let backends: Backends
    }

    let copilot: Copilot?
    let user_names: [String]?
    let digest_time: String?
    let apex_model_path: String?
    let live_model_path: String?

    let projects: [ProjectSettings]
    let budget_inr: Double
    let spent_this_month_inr: Double
    let audio_retention_days: Int
    let sarvam_key_set: Bool
    let claude: Claude

    struct AI: Decodable {
        let provider: String  // claude | gemini
        let gemini_model: String
        let gemini_key_set: Bool
    }
    let ai: AI?
    let cloud_stt: String?  // sarvam | deepgram
    let deepgram_key_set: Bool?
    let respect_mute: Bool?
}

/// `chitragupta gemini-models`: a text model the saved key can use; price is USD per 1M tokens (in, out) if known.
struct GeminiModel: Decodable, Identifiable, Hashable {
    let id: String
    let name: String
    let price: [Double]?
    var label: String {
        guard let price, price.count == 2 else { return name }
        return "\(name) · $\(price[0].formatted()) / $\(price[1].formatted()) per 1M tokens"
    }
}


/// Splits bytes arriving from a pipe into lines (the pipe's handler and termination run on other threads).
private final class LineSplitter: @unchecked Sendable {
    private let lock = NSLock()
    private var buffer = Data()
    private let emit: (String) -> Void

    init(emit: @escaping (String) -> Void) {
        self.emit = emit
    }

    func append(_ data: Data) {
        guard !data.isEmpty else { return }
        lock.lock()
        defer { lock.unlock() }
        buffer.append(data)
        while let newline = buffer.firstIndex(of: 0x0A) {
            emit(String(decoding: buffer[buffer.startIndex..<newline], as: UTF8.self))
            buffer.removeSubrange(buffer.startIndex...newline)
        }
    }

    func flush() {
        lock.lock()
        defer { lock.unlock() }
        if !buffer.isEmpty { emit(String(decoding: buffer, as: UTF8.self)) }
        buffer.removeAll()
    }
}


/// Collects bytes from a pipe handler for an error message (thread-safe).
private final class TextBuffer: @unchecked Sendable {
    private let lock = NSLock()
    private var data = Data()

    func append(_ chunk: Data) {
        lock.lock()
        defer { lock.unlock() }
        data.append(chunk)
    }

    var string: String {
        lock.lock()
        defer { lock.unlock() }
        return String(decoding: data, as: UTF8.self)
    }
}
