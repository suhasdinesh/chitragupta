import AppKit
import AVFoundation
import Foundation

/// First-run setup: check the Mac, ask the user's name and first project, install the engine and models, sign in to
/// Claude, optional Sarvam key, microphone permission. Each step can be re-run; nothing is lost if it's quit midway.
@MainActor
final class SetupModel: ObservableObject {
    enum Stage: Int, CaseIterable {
        case welcome, aboutYou, install, claude, sarvam, permissions, done

        var title: String {
            switch self {
            case .welcome: return "Welcome"
            case .aboutYou: return "About you"
            case .install: return "Install"
            case .claude: return "AI"
            case .sarvam: return "Sarvam (optional)"
            case .permissions: return "Permissions"
            case .done: return "Ready"
            }
        }
    }

    struct Task: Identifiable, Equatable {
        let id: String
        let title: String
        var state = "waiting"  // waiting | running | done | failed
        var detail = ""
        var progress: Double?
    }

    @Published var stage: Stage = .welcome
    @Published var names = ""
    @Published var projectFolder: URL?
    @Published private(set) var problems: [String] = []
    @Published private(set) var tasks: [Task] = [
        Task(id: "engine", title: "Chitragupta's engine (Python and libraries)"),
        Task(id: "apex", title: "Hinglish transcription after meetings"),
        Task(id: "nemotron", title: "Live Hinglish captions"),
        Task(id: "judge", title: "Live nudges"),
    ]
    @Published private(set) var installing = false
    @Published private(set) var claude: (found: Bool, loggedIn: Bool)?
    @Published var sarvamKey = ""
    @Published var aiChoice = "claude"  // claude | gemini
    @Published var geminiKey = ""
    @Published private(set) var micGranted = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
    @Published var error: String?

    let store: ProjectStore
    private let engine: EngineClient
    var onFinish: (() -> Void)?

    init(store: ProjectStore) {
        self.store = store
        self.engine = EngineClient(home: store.home)
        problems = Self.macProblems()
        names = Self.defaultName
    }

    var installFailed: Bool { tasks.contains { $0.state == "failed" } }
    var installDone: Bool { tasks.allSatisfy { $0.state == "done" } }

    // MARK: - Is setup needed?

    /// True when this Mac hasn't been set up: no names, no project, or a model missing. A developer Mac that already
    /// has everything configured is marked set up without showing the assistant.
    static func needed(store: ProjectStore) -> Bool {
        if UserDefaults.standard.bool(forKey: "setupComplete") { return false }
        let config = (try? String(contentsOf: store.home.appendingPathComponent("config.toml"), encoding: .utf8))
            .map(TOMLLite.parse) ?? [:]
        let names = (config["user_names"] as? [Any])?.isEmpty == false
        let models = ["apex_model_path", "live_model_path"].allSatisfy { key in
            (config[key] as? String).map { FileManager.default.fileExists(atPath: ($0 as NSString).expandingTildeInPath) } ?? false
        }
        let complete = names && models && !store.projects().isEmpty
        if complete { UserDefaults.standard.set(true, forKey: "setupComplete") }
        return !complete
    }

    static func macProblems() -> [String] {
        var problems: [String] = []
        #if !arch(arm64)
        problems.append("Chitragupta needs a Mac with Apple Silicon (M1 or later).")
        #endif
        let version = ProcessInfo.processInfo.operatingSystemVersion
        if version.majorVersion < 26 {
            problems.append("Chitragupta needs macOS 26 or later (this Mac has \(version.majorVersion).\(version.minorVersion)).")
        }
        let home = FileManager.default.homeDirectoryForCurrentUser
        if let free = try? home.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]).volumeAvailableCapacityForImportantUsage,
           free < 12_000_000_000 {
            problems.append("Free up some disk space: setup needs about 12 GB (\(free / 1_000_000_000) GB free).")
        }
        return problems
    }

    private static var defaultName: String {
        NSFullUserName().split(separator: " ").first.map(String.init) ?? ""
    }

    // MARK: - Steps

    func chooseProjectFolder() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.prompt = "Use This Folder"
        panel.message = "Pick a folder for this project: any folder works, like a client's folder in Documents. Chitragupta keeps its records in a hidden folder inside it."
        if panel.runModal() == .OK { projectFolder = panel.url }
    }

    func saveAboutYou() async -> Bool {
        do {
            if let projectFolder { _ = try store.add(folder: projectFolder) }
            return true
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    func install() {
        guard !installing else { return }
        installing = true
        error = nil
        Swift.Task {
            defer { installing = false }
            update("engine") { $0.state = "running"; $0.detail = "Preparing Python…"; $0.progress = nil }
            do {
                for try await line in engine.syncEngine() {
                    let text = line.trimmingCharacters(in: .whitespaces)
                    if !text.isEmpty { update("engine") { $0.detail = String(text.prefix(90)) } }
                }
                update("engine") { $0.state = "done"; $0.detail = "Installed"; $0.progress = 1 }
            } catch {
                update("engine") { $0.state = "failed"; $0.detail = error.localizedDescription }
                return
            }
            do {
                for try await line in engine.stream(["setup", "--json"]) {
                    guard let data = line.data(using: .utf8),
                          let event = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                          let id = event["id"] as? String else { continue }
                    update(id) { task in
                        task.state = event["state"] as? String ?? task.state
                        task.detail = event["detail"] as? String ?? ""
                        task.progress = event["progress"] as? Double
                    }
                }
                let trimmed = names.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
                if !trimmed.isEmpty { _ = try await engine.run(["set-config", "user_names", trimmed.joined(separator: ", ")]) }
            } catch {
                self.error = error.localizedDescription
            }
            if installDone { await checkClaude() }
        }
    }

    private func update(_ id: String, _ change: (inout Task) -> Void) {
        guard let index = tasks.firstIndex(where: { $0.id == id }) else { return }
        change(&tasks[index])
    }

    func checkClaude() async {
        guard let output = try? await engine.run(["doctor"]),
              let data = output.data(using: .utf8),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let claude = json["claude"] as? [String: Bool] else { return }
        self.claude = (claude["found"] ?? false, claude["logged_in"] ?? false)
    }

    /// Opens Terminal with a command typed in, for steps the user must do themselves (installing, signing in).
    func runInTerminal(_ command: String) {
        let script = "tell application \"Terminal\"\nactivate\ndo script \"\(command.replacingOccurrences(of: "\"", with: "\\\""))\"\nend tell"
        var failure: NSDictionary?
        NSAppleScript(source: script)?.executeAndReturnError(&failure)
        if failure != nil {
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(command, forType: .string)
            NSWorkspace.shared.open(URL(fileURLWithPath: "/System/Applications/Utilities/Terminal.app"))
            error = "Couldn't type into Terminal, so the command is on your clipboard: paste it into Terminal and press Return."
        }
    }

    /// Gemini chosen: save the key and switch summaries to it. Claude: nothing to save.
    func saveAIChoice() async -> Bool {
        guard aiChoice == "gemini" else {
            _ = try? await engine.run(["set-config", "ai_provider", "claude"])
            return true
        }
        let key = geminiKey.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !key.isEmpty else { return true }
        do {
            _ = try await engine.run(["set-secret", "GEMINI_API_KEY"], stdin: key)
            _ = try await engine.run(["set-config", "ai_provider", "gemini"])
            geminiKey = ""
            return true
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    func saveSarvamKey() async -> Bool {
        let key = sarvamKey.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !key.isEmpty else { return true }
        do {
            _ = try await engine.run(["set-secret", "SARVAM_API_KEY"], stdin: key)
            sarvamKey = ""
            return true
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    func requestMicrophone() async {
        micGranted = await MicCapture.requestPermission()
    }

    /// Sample state for `--snapshot` renders.
    func loadPreview(stage: Stage) {
        self.stage = stage
        names = "Asha, Ashu"
        projectFolder = URL(fileURLWithPath: NSHomeDirectory() + "/Documents/acme")
        problems = []
        tasks = [
            Task(id: "engine", title: tasks[0].title, state: "done", detail: "Installed", progress: 1),
            Task(id: "apex", title: tasks[1].title, state: "running", detail: "1.9 of ~3.2 GB · 4 min", progress: 0.59),
            Task(id: "nemotron", title: tasks[2].title, state: "waiting"),
            Task(id: "judge", title: tasks[3].title, state: "waiting"),
        ]
        claude = (true, false)
    }

    func finish() {
        UserDefaults.standard.set(true, forKey: "setupComplete")
        stage = .done
        onFinish?()
    }
}
