import SwiftUI

/// "Ask about <project>": saved conversations on the left, the open one on the right.
struct AskView: View {
    let project: Project
    @ObservedObject var chat: CopilotChat
    @ObservedObject var library: Library

    var body: some View {
        HStack(spacing: 0) {
            ChatList(chat: chat)
                .frame(width: 240)
            Divider()
            ConversationView(project: project, chat: chat, library: library)
        }
        .background(Color(nsColor: .textBackgroundColor))
        .onAppear {
            chat.reloadChats()
            if library.status == nil { library.refreshStatus() }  // privacy and installed backends
        }
    }
}

/// Saved conversations, newest first, grouped by day. Hover a row to delete it (moved to the Trash).
private struct ChatList: View {
    @ObservedObject var chat: CopilotChat

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("Chats").font(.headline)
                Spacer()
                Button { withAnimation(.spring(duration: 0.3)) { chat.newChat() } } label: {
                    Label("New chat", systemImage: "square.and.pencil").labelStyle(.iconOnly)
                }
                .buttonStyle(.glass)
                .keyboardShortcut("n", modifiers: [.command, .shift])
                .help("New chat (⇧⌘N)")
            }
            .padding(.horizontal, 14).padding(.top, 14).padding(.bottom, 8)

            ScrollView {
                LazyVStack(alignment: .leading, spacing: 2) {
                    if chat.chats.isEmpty {
                        Text("Your conversations are saved here, in this project's .sakshi folder.")
                            .font(.callout).foregroundStyle(.secondary)
                            .padding(.horizontal, 14).padding(.top, 8)
                    }
                    ForEach(groups, id: \.title) { group in
                        Text(group.title.uppercased())
                            .font(.system(size: 10.5, weight: .semibold)).foregroundStyle(.tertiary)
                            .padding(.horizontal, 14).padding(.top, 12).padding(.bottom, 4)
                        ForEach(group.chats) { summary in
                            ChatRow(summary: summary, selected: summary.id == chat.currentID,
                                    open: { withAnimation(.spring(duration: 0.3)) { chat.open(summary.id) } },
                                    delete: { withAnimation { chat.delete(summary.id) } })
                                .transition(.opacity.combined(with: .move(edge: .top)))
                        }
                    }
                }
                .padding(.horizontal, 6).padding(.bottom, 12)
                .animation(.spring(duration: 0.35), value: chat.chats)
            }
        }
        .background(Color.primary.opacity(0.025))
    }

    private var groups: [(title: String, chats: [ChatSummary])] {
        let calendar = Calendar.current
        let buckets = Dictionary(grouping: chat.chats) { summary -> String in
            if calendar.isDateInToday(summary.updated) { return "Today" }
            if calendar.isDateInYesterday(summary.updated) { return "Yesterday" }
            if let days = calendar.dateComponents([.day], from: summary.updated, to: Date()).day, days < 7 { return "This week" }
            return "Earlier"
        }
        return ["Today", "Yesterday", "This week", "Earlier"].compactMap { key in buckets[key].map { (key, $0) } }
    }
}

private struct ChatRow: View {
    let summary: ChatSummary
    let selected: Bool
    let open: () -> Void
    let delete: () -> Void
    @State private var hovering = false

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            VStack(alignment: .leading, spacing: 3) {
                Text(summary.title).font(.system(size: 13, weight: selected ? .semibold : .regular)).lineLimit(2)
                Text(summary.updated, format: .relative(presentation: .named))
                    .font(.system(size: 11)).foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            if hovering {
                Button(action: delete) { Image(systemName: "trash").font(.system(size: 11)) }
                    .buttonStyle(.borderless).foregroundStyle(.secondary).help("Delete chat (moved to the Trash)")
                    .transition(.opacity.combined(with: .scale(scale: 0.8)))
            }
        }
        .padding(.horizontal, 10).padding(.vertical, 8)
        .background {
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .fill(selected ? Color.gold.opacity(0.16) : (hovering ? Color.primary.opacity(0.05) : .clear))
        }
        .overlay(alignment: .leading) {
            if selected {
                Capsule().fill(Color.gold).frame(width: 3, height: 18).offset(x: -1)
                    .transition(.scale.combined(with: .opacity))
            }
        }
        .contentShape(Rectangle())
        .onTapGesture(perform: open)
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.15), value: hovering)
        .animation(.spring(duration: 0.3), value: selected)
        .contextMenu { Button("Delete Chat", role: .destructive, action: delete) }
    }
}
