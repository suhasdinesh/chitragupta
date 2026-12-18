import AppKit
import MarkdownUI
import SwiftUI

/// The open conversation: messages animate in, the avatar works while an answer streams, citations link to the
/// meeting moment, and the input is a glass bar that glows when focused.
struct ConversationView: View {
    let project: Project
    @ObservedObject var chat: CopilotChat
    @ObservedObject var library: Library
    @State private var question = ""
    @State private var nearBottom = true
    @FocusState private var focused: Bool

    private var localOnly: Bool {
        library.status?.projects.first { $0.path == project.path }?.privacy == "local-only"
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            ZStack(alignment: .bottom) {
                messagesScroll
                inputBar
            }
        }
        .environment(\.openURL, OpenURLAction { url in open(url) })
        .onAppear { focused = true; syncBackend() }
        .onChange(of: library.status?.ai?.provider) { syncBackend() }
        .onChange(of: library.status?.copilot?.backends.gemini) { syncBackend() }
    }

    // MARK: - Header

    private var header: some View {
        HStack(spacing: 10) {
            Text(chat.messages.isEmpty ? "New chat" : chat.currentTitle)
                .font(.headline).lineLimit(1)
                .contentTransition(.opacity)
            Spacer()
            if CopilotChat.Backend.allCases.filter(installed).count > 1 {
                Picker("Model", selection: Binding(get: { chat.backend }, set: { chat.backend = $0; Self.userChose = true })) {
                    ForEach(CopilotChat.Backend.allCases.filter(installed)) { Text($0.label).tag($0) }
                }
                .pickerStyle(.segmented).labelsHidden().fixedSize()
            } else {
                Label(chat.backend.label, systemImage: "cpu")
                    .font(.caption).foregroundStyle(.secondary)
                    .padding(.horizontal, 9).padding(.vertical, 4)
                    .background(Capsule().fill(Color.primary.opacity(0.06)))
                    .help("Add a Gemini key in Settings, or install Codex, to choose another model")
            }
        }
        .padding(.horizontal, 20).padding(.vertical, 12)
        .animation(.easeInOut(duration: 0.2), value: chat.currentID)
    }

    // MARK: - Messages

    private var messagesScroll: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 26) {
                    if chat.messages.isEmpty {
                        emptyState.transition(.opacity)
                    }
                    ForEach(chat.messages) { message in
                        MessageRow(message: message, streaming: chat.busy && message.id == chat.messages.last?.id,
                                   status: chat.status, prepare: prepared)
                            .id(message.id)
                            .transition(.asymmetric(insertion: .opacity.combined(with: .offset(y: 14)), removal: .opacity))
                    }
                    Color.clear.frame(height: 110).id("bottom")  // room under the floating input bar
                }
                .padding(.horizontal, 32).padding(.top, 12)
                .frame(maxWidth: 800, alignment: .leading)
                .frame(maxWidth: .infinity)
                .animation(.spring(duration: 0.4, bounce: 0.15), value: chat.messages.count)
            }
            .onScrollGeometryChange(for: Bool.self) { geometry in
                geometry.contentSize.height - geometry.contentOffset.y - geometry.containerSize.height < 160
            } action: { _, isNear in
                withAnimation(.easeOut(duration: 0.2)) { nearBottom = isNear }
            }
            .onChange(of: chat.messages.last?.text) { if nearBottom { proxy.scrollTo("bottom", anchor: .bottom) } }
            .onChange(of: chat.messages.count) { withAnimation(.spring(duration: 0.4)) { proxy.scrollTo("bottom", anchor: .bottom) } }
            .onChange(of: chat.currentID) { proxy.scrollTo("bottom", anchor: .bottom) }
            .overlay(alignment: .bottom) {
                if !nearBottom && !chat.messages.isEmpty {
                    Button { withAnimation(.spring(duration: 0.4)) { proxy.scrollTo("bottom", anchor: .bottom) } } label: {
                        Image(systemName: "arrow.down").font(.system(size: 13, weight: .semibold)).frame(width: 30, height: 30)
                    }
                    .buttonStyle(.glass)
                    .clipShape(Circle())
                    .padding(.bottom, 96)
                    .transition(.scale(scale: 0.6).combined(with: .opacity))
                    .help("Jump to the latest")
                }
            }
        }
    }

    private var emptyState: some View {
        VStack(alignment: .leading, spacing: 18) {
            ThinkingAvatar(active: true, size: 52)
                .padding(.top, 36)
            VStack(alignment: .leading, spacing: 6) {
                Text("Ask about \(project.name)").font(.system(size: 26, weight: .semibold))
                Text(localOnly
                     ? "This project is local-only. The copilot uses Claude or Codex in the cloud, so it's off here."
                     : "Decisions, open actions, people or what was said, answered from your meetings with a link to the exact moment.")
                    .font(.system(size: 14)).foregroundStyle(.secondary)
            }
            if !localOnly {
                VStack(alignment: .leading, spacing: 9) {
                    ForEach(Array(suggestions.enumerated()), id: \.element) { index, suggestion in
                        SuggestionChip(text: suggestion, index: index) { ask(suggestion) }
                    }
                }
                .padding(.top, 6)
            }
        }
    }

    // MARK: - Input

    private var inputBar: some View {
        HStack(alignment: .bottom, spacing: 10) {
            TextField(localOnly ? "The copilot is off for local-only projects" : "Ask about a meeting, decision or person…",
                      text: $question, axis: .vertical)
                .textFieldStyle(.plain)
                .font(.system(size: 14))
                .lineLimit(1...6)
                .focused($focused)
                .onSubmit { ask(question) }
                .disabled(localOnly)
                .padding(.vertical, 6)
            Button {
                if chat.busy { chat.stop() } else { ask(question) }
            } label: {
                Image(systemName: chat.busy ? "stop.fill" : "arrow.up")
                    .font(.system(size: chat.busy ? 11 : 13, weight: .bold))
                    .contentTransition(.symbolEffect(.replace))
                    .foregroundStyle(.white)
                    .frame(width: 30, height: 30)
                    .background(Circle().fill(sendFill))
                    .scaleEffect(canSend || chat.busy ? 1 : 0.92)
            }
            .buttonStyle(.plain)
            .disabled(!canSend && !chat.busy)
            .help(chat.busy ? "Stop" : "Ask (Return)")
            .animation(.spring(duration: 0.3), value: chat.busy)
            .animation(.spring(duration: 0.3), value: canSend)
        }
        .padding(.leading, 18).padding(.trailing, 8).padding(.vertical, 8)
        .background {
            RoundedRectangle(cornerRadius: 24, style: .continuous).fill(Color(nsColor: .controlBackgroundColor))
        }
        .overlay {
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .strokeBorder(focused
                              ? AnyShapeStyle(LinearGradient(colors: [.gold.opacity(0.8), .ink.opacity(0.6)], startPoint: .leading, endPoint: .trailing))
                              : AnyShapeStyle(Color.primary.opacity(0.12)),
                              lineWidth: focused ? 1.3 : 1)
        }
        .shadow(color: .gold.opacity(focused ? 0.18 : 0), radius: 14)
        .animation(.easeOut(duration: 0.2), value: focused)
        .frame(maxWidth: 760)
        .padding(.horizontal, 28).padding(.bottom, 18)
    }

    private var sendFill: AnyShapeStyle {
        if chat.busy { return AnyShapeStyle(Color.primary.opacity(0.75)) }
        return canSend ? AnyShapeStyle(LinearGradient(colors: [.gold, .ink], startPoint: .topLeading, endPoint: .bottomTrailing))
                       : AnyShapeStyle(Color.secondary.opacity(0.3))
    }

    private var canSend: Bool {
        !question.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !localOnly && installed(chat.backend) && !chat.busy
    }

    private func ask(_ text: String) {
        guard !chat.busy, !localOnly, installed(chat.backend) else { return }
        withAnimation(.spring(duration: 0.4)) { chat.send(text) }
        question = ""
    }

    /// Set once the user picks a model here; until then Ask follows Settings → AI.
    @AppStorage("copilotBackendChosen") private static var userChose = false

    /// Ask uses the provider chosen in Settings → AI (Gemini or Claude) unless the user picked one here; and never
    /// stays on a model that isn't set up.
    private func syncBackend() {
        let available = CopilotChat.Backend.allCases.filter(installed)
        guard !available.isEmpty else { return }
        if !Self.userChose {
            let preferred: CopilotChat.Backend = library.status?.ai?.provider == "gemini" ? .gemini : .claude
            if available.contains(preferred) { chat.backend = preferred; return }
        }
        if !available.contains(chat.backend) { chat.backend = available[0] }
    }

    private func installed(_ backend: CopilotChat.Backend) -> Bool {
        guard let backends = library.status?.copilot?.backends else { return backend == .claude }
        switch backend {
        case .claude: return backends.claude
        case .codex: return backends.codex
        case .gemini: return backends.gemini ?? false
        }
    }

    // MARK: - Starter questions

    private var suggestions: [String] {
        Self.suggestions(meetings: library.meetings[project.path] ?? [], ledger: library.ledgers[project.path] ?? .empty,
                         userNames: library.status?.user_names ?? [])
    }

    /// From this project's own records: its latest meeting, the person with the most open actions, the newest open
    /// question, and anything overdue. No model call, so they appear instantly.
    static func suggestions(meetings: [MeetingRecord], ledger: LedgerState, userNames: [String],
                            today: String = ISO8601DateFormatter.date.string(from: Date())) -> [String] {
        var out: [String] = []
        if let latest = meetings.first(where: { !["", "test", "meeting"].contains($0.title.lowercased()) && !$0.title.hasPrefix("20") }) {
            out.append("What came out of “\(latest.title)”?")
        }
        let me = Set((userNames + ["me"]).map { $0.lowercased() })
        let openActions = ledger.entries.filter { $0.type == "action" && $0.isOpen }
        let owners = openActions.flatMap { ($0.owner ?? "").components(separatedBy: CharacterSet(charactersIn: ",&/")) }
            .flatMap { $0.components(separatedBy: " and ") }
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty && !me.contains($0.lowercased()) }
        if let person = Dictionary(grouping: owners, by: { $0 }).max(by: { $0.value.count < $1.value.count })?.key {
            out.append("What's still open with \(person)?")
        }
        if let newest = ledger.entries.filter({ $0.type == "question" && $0.isOpen }).max(by: { number($0.id) < number($1.id) }) {
            out.append("\(newest.id): \(shortQuestion(newest.statement))")
        }
        if openActions.contains(where: { ($0.due ?? "9999") < today }) {
            out.append("What's overdue, and who owns it?")
        }
        return out.isEmpty ? ["What's still open, and who owns it?", "What did we decide in the last meeting?"] : out
    }

    private static func shortQuestion(_ statement: String, limit: Int = 70) -> String {
        var text = statement.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.count > limit {
            let cut = text.prefix(limit)
            text = String(cut[..<(cut.lastIndex(of: " ") ?? cut.endIndex)]).trimmingCharacters(in: CharacterSet(charactersIn: " ,;:-")) + "…?"
        }
        return text.hasSuffix("?") ? text : text + "?"
    }

    private static func number(_ id: String) -> Int { Int(id.split(separator: "-").last ?? "") ?? 0 }

    // MARK: - Citations

    /// Citations → short links with the meeting's title; ledger ids → tags.
    private func prepared(_ text: String) -> String {
        Self.tagLedgerIDs(Self.linkingCitations(text) { folder in
            library.meeting(id: project.sakshi.appendingPathComponent("meetings").appendingPathComponent(folder).path)?.title
        })
    }

    static func linkingCitations(_ text: String, title: (String) -> String? = { _ in nil }) -> String {
        let pattern = #"\[(\d{4}-\d{2}-\d{2}-\d{4}[A-Za-z0-9-]*) (\d{1,2}:\d{2}(?::\d{2})?)\](?!\()"#
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return text }
        var result = text
        for match in regex.matches(in: text, range: NSRange(text.startIndex..., in: text)).reversed() {
            guard let whole = Range(match.range, in: text), let folderRange = Range(match.range(at: 1), in: text),
                  let timeRange = Range(match.range(at: 2), in: text) else { continue }
            let folder = String(text[folderRange]), time = String(text[timeRange])
            result.replaceSubrange(whole, with: "[\(shortTitle(title(folder), folder: folder)) · \(time)](chitragupta-jump://\(folder)/\(time))")
        }
        return result
    }

    private static func shortTitle(_ title: String?, folder: String) -> String {
        if let title, !title.isEmpty, !title.hasPrefix("20") {
            return title.count > 30 ? String(title.prefix(28)) + "…" : title
        }
        let parts = folder.split(separator: "-")
        guard parts.count >= 3, let month = Int(parts[1]), let day = Int(parts[2]), (1...12).contains(month) else { return folder }
        return "\(day) \(DateFormatter().shortMonthSymbols[month - 1])"
    }

    static func tagLedgerIDs(_ text: String) -> String {
        let pattern = #"(?<![`/\w-])([DACQRI]-\d{3})(?![`\w])"#
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return text }
        return regex.stringByReplacingMatches(in: text, range: NSRange(text.startIndex..., in: text), withTemplate: "`$1`")
    }

    private func open(_ url: URL) -> OpenURLAction.Result {
        guard url.scheme == "chitragupta-jump", let folder = url.host() else { return .systemAction }
        let timestamp = url.path().trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        let id = project.sakshi.appendingPathComponent("meetings").appendingPathComponent(folder).path
        guard library.meeting(id: id) != nil else { return .handled }
        library.selection = .meeting(id)
        if let seconds = TranscriptLine.seconds(timestamp) { library.pendingJump = (id, seconds) }
        return .handled
    }
}

/// One message. Questions sit right in a tinted bubble; answers sit left beside the avatar, with a copy button on hover.
private struct MessageRow: View {
    let message: ChatMessage
    let streaming: Bool
    let status: String?
    let prepare: (String) -> String
    @State private var hovering = false
    @State private var copied = false

    var body: some View {
        switch message.role {
        case .user:
            HStack {
                Spacer(minLength: 90)
                Text(message.text)
                    .font(.system(size: 14))
                    .textSelection(.enabled)
                    .padding(.horizontal, 15).padding(.vertical, 10)
                    .background(
                        LinearGradient(colors: [.ink.opacity(0.55), .ink.opacity(0.35)], startPoint: .topLeading, endPoint: .bottomTrailing),
                        in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Color.gold.opacity(0.15)))
            }
        case .assistant:
            HStack(alignment: .top, spacing: 14) {
                ThinkingAvatar(active: streaming)
                VStack(alignment: .leading, spacing: 10) {
                    if message.text.isEmpty && message.error == nil {
                        HStack(spacing: 10) {
                            TypingDots()
                            if let status {
                                Text(status).font(.callout).foregroundStyle(.secondary).shimmering()
                                    .contentTransition(.opacity).id(status)
                            }
                        }
                        .padding(.top, 5)
                        .animation(.easeInOut(duration: 0.3), value: status)
                    } else if !message.text.isEmpty {
                        Markdown(prepare(message.text))
                            .markdownTheme(.copilot)
                            .textSelection(.enabled)
                        if streaming, let status {
                            Label(status, systemImage: "magnifyingglass").font(.caption).foregroundStyle(.secondary).shimmering()
                        }
                    }
                    if let error = message.error {
                        Label(error, systemImage: "exclamationmark.triangle.fill")
                            .font(.callout).foregroundStyle(.orange)
                            .padding(.horizontal, 10).padding(.vertical, 6)
                            .background(Color.orange.opacity(0.1), in: RoundedRectangle(cornerRadius: 8))
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .overlay(alignment: .topTrailing) {
                    if hovering && !streaming && !message.text.isEmpty {
                        Button(action: copy) {
                            Label(copied ? "Copied" : "Copy", systemImage: copied ? "checkmark" : "doc.on.doc")
                                .font(.caption)
                                .contentTransition(.symbolEffect(.replace))
                        }
                        .buttonStyle(.glass)
                        .offset(y: -6)
                        .transition(.opacity.combined(with: .scale(scale: 0.9, anchor: .topTrailing)))
                    }
                }
            }
            .contentShape(Rectangle())
            .onHover { hovering = $0 }
            .animation(.easeOut(duration: 0.15), value: hovering)
        }
    }

    private func copy() {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(message.text, forType: .string)
        withAnimation { copied = true }
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { withAnimation { copied = false } }
    }
}
