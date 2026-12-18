import Foundation

/// One turn in a copilot conversation.
struct ChatMessage: Identifiable, Hashable {
    enum Role: String { case user, assistant }
    let id = UUID()
    let role: Role
    var text: String
    var error: String?
}

/// A saved conversation in .sakshi/chats/<id>.json (written by the engine), for the chat list.
struct ChatSummary: Identifiable, Hashable {
    let id: String
    let title: String
    let updated: Date
    let turns: Int
}

/// The copilot for one project: its saved conversations and the one open now. Questions go to
/// `chitragupta ask --chat <id>` (Claude Code or Codex, read-only), which streams the answer, resumes the same
/// agent session for follow-ups, and saves both turns.
@MainActor
final class CopilotChat: ObservableObject {
    enum Backend: String, CaseIterable, Identifiable {
        case claude, codex, gemini
        var id: String { rawValue }
        var label: String { rawValue.capitalized }
    }

    let project: Project
    @Published private(set) var chats: [ChatSummary] = []
    @Published private(set) var currentID: String?
    @Published private(set) var messages: [ChatMessage] = []
    @Published private(set) var status: String?
    @Published private(set) var busy = false
    @Published var backend: Backend = Backend(rawValue: UserDefaults.standard.string(forKey: "copilotBackend") ?? "") ?? .claude {
        didSet { UserDefaults.standard.set(backend.rawValue, forKey: "copilotBackend") }
    }
    private let engine: EngineClient
    private var task: Task<Void, Never>?

    init(project: Project, engine: EngineClient) {
        self.project = project
        self.engine = engine
        reloadChats()
    }

    private var chatsFolder: URL { project.sakshi.appendingPathComponent("chats", isDirectory: true) }

    var currentTitle: String {
        chats.first { $0.id == currentID }?.title ?? messages.first { $0.role == .user }?.text ?? "New chat"
    }

    // MARK: - Conversations

    func reloadChats() {
        let files = (try? FileManager.default.contentsOfDirectory(at: chatsFolder, includingPropertiesForKeys: nil)) ?? []
        chats = files.filter { $0.pathExtension == "json" }.compactMap(Self.summary).sorted { $0.updated > $1.updated }
    }

    func newChat() {
        stop()
        currentID = nil
        messages = []
    }

    func open(_ id: String) {
        guard id != currentID, !busy else { return }
        let url = chatsFolder.appendingPathComponent("\(id).json")
        guard let data = try? Data(contentsOf: url),
              let chat = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return }
        currentID = id
        messages = (chat["turns"] as? [[String: Any]] ?? []).compactMap { turn in
            guard let role = (turn["role"] as? String).flatMap(ChatMessage.Role.init(rawValue:)) else { return nil }
            return ChatMessage(role: role, text: turn["text"] as? String ?? "", error: turn["error"] as? String)
        }
    }

    func delete(_ id: String) {
        Task {
            _ = try? await engine.run(["delete-chat", project.sakshi.path, id])
            if currentID == id { newChat() }
            reloadChats()
        }
    }

    // MARK: - Asking

    func send(_ question: String) {
        let question = question.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !question.isEmpty, !busy else { return }
        let id = currentID ?? Self.newID()
        currentID = id
        messages.append(ChatMessage(role: .user, text: question))
        messages.append(ChatMessage(role: .assistant, text: ""))
        busy = true
        status = "Reading the ledger and meeting summaries…"
        task = Task { [weak self] in await self?.run(question, chat: id) }
    }

    func stop() {
        task?.cancel()
    }

    /// Fills the conversation with sample turns (used by `--snapshot` to render the screen).
    func loadPreview(_ turns: [(question: String, answer: String)], status: String? = nil, busy: Bool = false) {
        messages = turns.flatMap { [ChatMessage(role: .user, text: $0.question), ChatMessage(role: .assistant, text: $0.answer)] }
        self.status = status
        self.busy = busy
        currentID = "preview"
    }

    private func run(_ question: String, chat: String) async {
        defer { busy = false; status = nil; task = nil; reloadChats() }
        do {
            let arguments = ["ask", project.sakshi.path, question, "--json", "--backend", backend.rawValue, "--chat", chat]
            for try await line in engine.stream(arguments) {
                guard let data = line.data(using: .utf8),
                      let event = try? JSONSerialization.jsonObject(with: data) as? [String: String] else { continue }
                switch event["type"] {
                case "text": append(event["text"] ?? "")
                case "status": status = event["text"]
                case "error": fail(event["text"] ?? "The copilot failed")
                default: break
                }
            }
            if Task.isCancelled && lastAnswerIsEmpty { fail("Stopped") }
        } catch {
            fail(error.localizedDescription)
        }
    }

    private var lastAnswerIsEmpty: Bool { messages.last?.text.isEmpty ?? false }

    private func append(_ text: String) {
        guard let last = messages.indices.last else { return }
        status = nil
        messages[last].text += text
    }

    private func fail(_ message: String) {
        guard let last = messages.indices.last else { return }
        messages[last].error = message
    }

    private static func newID() -> String {
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyyMMdd-HHmmss"
        return "chat-\(formatter.string(from: Date()))-\(UUID().uuidString.prefix(4).lowercased())"
    }

    private static func summary(_ url: URL) -> ChatSummary? {
        guard let data = try? Data(contentsOf: url),
              let chat = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let id = chat["id"] as? String else { return nil }
        let updated = (chat["updated_at"] as? String).flatMap { try? Date($0, strategy: .iso8601) } ?? .distantPast
        let title = (chat["title"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "Untitled chat"
        return ChatSummary(id: id, title: title, updated: updated, turns: (chat["turns"] as? [Any])?.count ?? 0)
    }
}
