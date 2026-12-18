import Foundation

enum SidebarItem: Hashable {
    case commitments
    case upcoming
    case settings
    case projectSettings(String)  // Project.path
    case meeting(String)  // MeetingRecord.id
    case ledger(String)   // Project.path
    case review(String)   // Project.path
    case ask(String)      // Project.path: the meeting copilot
}

/// Everything the window shows, loaded from the .sakshi folders; changes go through the engine.
@MainActor
final class Library: ObservableObject {
    @Published private(set) var projects: [Project] = []
    @Published private(set) var meetings: [String: [MeetingRecord]] = [:]
    @Published private(set) var ledgers: [String: LedgerState] = [:]
    @Published private(set) var status: EngineStatus?
    @Published var selection: SidebarItem?
    @Published var pendingJump: (meetingID: String, seconds: Double)?
    @Published var errorMessage: String?
    @Published private(set) var busy = false
    @Published private(set) var commitments: [Commitment] = []
    @Published private(set) var digest: String?
    @Published private(set) var briefURL: URL?
    @Published private(set) var briefBusy = false
    @Published private(set) var briefRevision = 0

    let store: ProjectStore
    let engine: EngineClient
    private var chats: [String: CopilotChat] = [:]

    /// The project's copilot conversation, kept while the app runs.
    func chat(for project: Project) -> CopilotChat {
        if let chat = chats[project.path] { return chat }
        let chat = CopilotChat(project: project, engine: engine)
        chats[project.path] = chat
        return chat
    }

    init(store: ProjectStore) {
        self.store = store
        self.engine = EngineClient(home: store.home)
    }

    func reload() {
        projects = store.projects()
        meetings = Dictionary(uniqueKeysWithValues: projects.map { ($0.path, MeetingRecord.all(in: $0)) })
        ledgers = Dictionary(uniqueKeysWithValues: projects.map { ($0.path, LedgerState.load($0)) })
        if selection == nil, let first = projects.first, let meeting = meetings[first.path]?.first {
            selection = .meeting(meeting.id)
        }
    }

    func meeting(id: String) -> MeetingRecord? {
        meetings.values.flatMap { $0 }.first { $0.id == id }
    }

    func project(path: String) -> Project? {
        projects.first { $0.path == path }
    }

    /// Opens the meeting a ledger item cites and scrolls the transcript to its timestamp.
    func jump(projectPath: String, meetingName: String, timestamp: String) {
        guard let meeting = meetings[projectPath]?.first(where: { $0.name == meetingName }) else {
            errorMessage = "Meeting \(meetingName) isn't in this project"
            return
        }
        selection = .meeting(meeting.id)
        if let seconds = TranscriptLine.seconds(timestamp) { pendingJump = (meeting.id, seconds) }
    }

    // MARK: - Commitments and briefs

    private var commitmentsGeneration = 0

    func loadCommitments() {
        commitmentsGeneration += 1
        let generation = commitmentsGeneration
        Task {
            do {
                let json = try await engine.run(["commitments", "--waiting"])
                let loaded = try JSONDecoder().decode([Commitment].self, from: Data(json.utf8))
                guard generation == commitmentsGeneration else { return }  // a newer load is on its way
                commitments = loaded
                digest = try await engine.run(["commitments", "--digest"]).trimmingCharacters(in: .whitespacesAndNewlines)
            } catch {
                errorMessage = error.localizedDescription
            }
        }
    }

    func completeCommitment(_ item: Commitment) { changeCommitment(["set-status", item.sakshi, item.id, "done"]) }

    func dropCommitment(_ item: Commitment) { changeCommitment(["set-status", item.sakshi, item.id, "dropped"]) }

    /// A commitment typed in by hand. `project` nil = the personal list; `owner` empty = mine, a name = waiting
    /// on them; `due` is YYYY-MM-DD or nil.
    func addCommitment(text: String, owner: String, due: Date?, project: Project?) {
        let place = project.map { ["--sakshi", $0.sakshi.path] } ?? ["--personal"]
        changeCommitment(["add-commitment"] + place + ["--owner=\(owner)"] + (due.map { ["--due", Self.isoDay($0)] } ?? [])
                         + ["--", text])
    }

    /// Only what changed goes to the engine (nil = leave as is), so an extracted owner or an unparseable due date
    /// isn't wiped by a text-only edit.
    func editCommitment(_ item: Commitment, text: String?, owner: String?, due: String?) {
        let changes = [text.map { "--text=\($0)" }, owner.map { "--owner=\($0)" }, due.map { "--due=\($0)" }].compactMap { $0 }
        guard !changes.isEmpty else { return }
        changeCommitment(["edit-commitment", item.sakshi, item.id] + changes)
    }

    /// YYYY-MM-DD in the user's time zone (ISO-8601 formatting would use UTC and can shift the day).
    nonisolated static func isoDay(_ date: Date) -> String {
        dayFormatter().string(from: date)
    }

    nonisolated static func day(_ text: String?) -> Date? {
        text.flatMap { dayFormatter().date(from: $0) }
    }

    private nonisolated static func dayFormatter() -> DateFormatter {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = .current
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter
    }

    private func changeCommitment(_ arguments: [String]) {
        Task {
            do {
                _ = try await engine.run(arguments)
                reload()
                loadCommitments()
            } catch {
                errorMessage = error.localizedDescription
            }
        }
    }

    func digestText() async -> String? {
        try? await engine.run(["commitments", "--digest"]).trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Writes a brief (ledger-based immediately, then again with Claude's suggested focus).
    /// The ledger-based brief, then (if `focus`) Claude's suggested focus on top. The engine skips the focus
    /// for local-only projects regardless.
    func generateBrief(project: Project, title: String, description: String, attendees: [String], into out: URL? = nil,
                       focus: Bool = true) {
        briefBusy = true
        let base = ["brief", project.sakshi.path, "--title=\(title)", "--description=\(description)",
                    "--attendees=\(attendees.joined(separator: ", "))"] + (out.map { ["--out", $0.path] } ?? [])
        Task {
            defer { briefBusy = false }
            do {
                let path = try await engine.run(base).trimmingCharacters(in: .whitespacesAndNewlines)
                briefURL = URL(fileURLWithPath: path)
                briefRevision += 1
                guard focus else { return }
                _ = try await engine.run(base + ["--out", path, "--focus"])
                briefRevision += 1
            } catch {
                errorMessage = "Brief: \(error.localizedDescription)"
            }
        }
    }

    // MARK: - Changes (all through the engine)

    func setStatus(_ project: Project, id: String, status: String) {
        perform(["set-status", project.sakshi.path, id, status])
    }

    func resolve(_ project: Project, review: String, choice: String) {
        perform(["resolve", project.sakshi.path, review, choice])
    }

    func edit(_ meeting: MeetingRecord, title: String, description: String) {
        perform(["edit-meeting", meeting.folder.path, "--title=\(title)", "--description=\(description)"])
    }

    /// A Teams/Zoom/Meet transcript: combined with the overlapping meeting, or added as a new one. Selects it.
    func importTranscript(_ file: URL, into project: Project) {
        busy = true
        Task {
            defer { busy = false }
            do {
                let folder = try await engine.run(["import-transcript", project.sakshi.path, file.path])
                    .trimmingCharacters(in: .whitespacesAndNewlines)
                reload()
                selection = .meeting(URL(fileURLWithPath: folder).path)
            } catch {
                errorMessage = error.localizedDescription
            }
        }
    }

    /// Add the chosen proposals to the ledger; the rest are excluded (kept in ledger_proposed.json).
    func applyReview(_ meeting: MeetingRecord, include: Set<String>) {
        perform(["apply-review", meeting.folder.path, "--include", include.sorted().joined(separator: ",")])
    }

    /// Hold this meeting's ledger items for review (pulls back ones already added).
    func holdForReview(_ meeting: MeetingRecord) {
        perform(["hold-for-review", meeting.folder.path])
    }

    /// Back to the worker: re-transcribe (needs audio) or only redo the summary + ledger.
    /// Delete a meeting: its ledger items are withdrawn and its folder goes to the Trash.
    func deleteMeeting(_ meeting: MeetingRecord) {
        if case .meeting(meeting.id) = selection { selection = nil }
        busy = true
        Task {
            defer { busy = false }
            do {
                _ = try await engine.run(["delete-meeting", meeting.folder.path])
                reload()
                loadCommitments()
            } catch {
                errorMessage = error.localizedDescription
            }
        }
    }

    func requeue(_ meeting: MeetingRecord, ledgerOnly: Bool) {
        perform(["requeue", meeting.folder.path] + (ledgerOnly ? ["--ledger-only"] : []))
    }

    func setConfig(_ key: String, _ value: String) {
        perform(["set-config", key, value], refreshStatus: true)
    }

    func setProject(_ path: String, _ key: String, _ value: String) {
        guard let project = project(path: path) else { return }
        perform(["set-project", project.sakshi.path, key, value], refreshStatus: true)
    }

    func setSarvamKey(_ key: String) { setSecret("SARVAM_API_KEY", key) }

    /// Saved in the app's private settings file; never shown again.
    func setSecret(_ name: String, _ key: String) {
        perform(["set-secret", name], stdin: key, refreshStatus: true)
    }

    @Published private(set) var geminiModels: [GeminiModel] = []

    /// What the saved Gemini key can use, cheapest first.
    func loadGeminiModels() {
        Task {
            do {
                let json = try await engine.run(["gemini-models"])
                geminiModels = try JSONDecoder().decode([GeminiModel].self, from: Data(json.utf8))
            } catch {
                errorMessage = "Gemini: \(error.localizedDescription)"
            }
        }
    }

    func refreshStatus() {
        Task {
            do {
                let output = try await engine.run(["status"])
                status = try JSONDecoder().decode(EngineStatus.self, from: Data(output.utf8))
            } catch {
                errorMessage = error.localizedDescription
            }
        }
    }

    private func perform(_ arguments: [String], stdin: String? = nil, refreshStatus: Bool = false) {
        busy = true
        Task {
            defer { busy = false }
            do {
                _ = try await engine.run(arguments, stdin: stdin)
                reload()
                if refreshStatus { self.refreshStatus() }
            } catch {
                errorMessage = error.localizedDescription
            }
        }
    }
}
