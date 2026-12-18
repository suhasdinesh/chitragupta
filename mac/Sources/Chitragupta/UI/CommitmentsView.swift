import SwiftUI

/// `chitragupta commitments --waiting` output: one open action I owe, or one someone owes me.
struct Commitment: Decodable, Identifiable, Hashable {
    let project: String
    let project_path: String
    let sakshi: String
    let id: String
    let kind: String  // "mine" | "waiting"
    let statement: String
    let owner: String?
    let due: String?
    let meeting: String
    let timestamp: String
    let manual: Bool
    let overdue: Bool
    var key: String { "\(sakshi)#\(id)" }
    var waiting: Bool { kind == "waiting" }
}

/// What I owe and what others owe me, across projects and the personal list. Grouped Overdue / Upcoming /
/// No date; ticking one animates it away.
struct CommitmentsView: View {
    @ObservedObject var library: Library
    @State private var tab = Tab.mine
    /// Which tab to show first (snapshots for marketing use .waiting).
    var initialTab: Tab = .mine
    @State private var editor: Editor?

    enum Tab: String, CaseIterable { case mine = "I owe", waiting = "Waiting on" }

    /// The add/edit sheet: nil commitment = adding.
    struct Editor: Identifiable {
        let id = UUID()
        let commitment: Commitment?
        let waiting: Bool
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            PageHeader(title: "Commitments", subtitle: library.digest?.components(separatedBy: " — ").first, icon: "checklist") {
                HStack(spacing: 8) {
                    Button { editor = Editor(commitment: nil, waiting: tab == .waiting) } label: {
                        Label("Add", systemImage: "plus")
                    }
                    .buttonStyle(.glass)
                    .keyboardShortcut("n", modifiers: [.command, .shift])
                    Button { withAnimation { library.loadCommitments() } } label: { Label("Refresh", systemImage: "arrow.clockwise") }
                        .buttonStyle(.glass)
                }
            }
            Picker("", selection: $tab) {
                ForEach(Tab.allCases, id: \.self) { tab in Text("\(tab.rawValue) (\(count(tab)))").tag(tab) }
            }
            .pickerStyle(.segmented).labelsHidden().fixedSize()
            .padding(.horizontal, 28).padding(.bottom, 14)
            if shown.isEmpty {
                EmptyState(title: tab == .mine ? "Nothing on your plate" : "No one owes you anything",
                           message: tab == .mine
                               ? "Actions you own from meetings show up here. Add your own with +, with or without a project."
                               : "Things others promised you: actions you asked for in a meeting, or ones you add with +.",
                           icon: "checkmark.circle.fill")
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 22) {
                        ForEach(groups, id: \.title) { group in
                            VStack(alignment: .leading, spacing: 10) {
                                SectionHeader(title: group.title, icon: group.icon, count: group.items.count)
                                ForEach(Array(group.items.enumerated()), id: \.element.key) { index, item in
                                    CommitmentRow(item: item, library: library) {
                                        editor = Editor(commitment: item, waiting: item.waiting)
                                    }
                                    .appearIn(index)
                                    .transition(.asymmetric(insertion: .opacity, removal: .opacity.combined(with: .move(edge: .trailing))))
                                }
                            }
                        }
                    }
                    .padding(.horizontal, 28).padding(.bottom, 28)
                    .animation(.spring(duration: 0.4), value: library.commitments)
                }
            }
        }
        .onAppear { tab = initialTab; library.loadCommitments() }
        .sheet(item: $editor) { editor in
            CommitmentSheet(editor: editor, projects: library.projects) { text, owner, due, project in
                if let item = editor.commitment {
                    let change = Self.changes(item, text: text, owner: owner, due: due)
                    library.editCommitment(item, text: change.text, owner: change.owner, due: change.due)
                } else {
                    library.addCommitment(text: text, owner: owner, due: due, project: project)
                }
            }
        }
    }

    /// What the edit sheet changed; nil = untouched. Switching a "waiting" item to "Me" sets owner "Me" (the engine
    /// counts that as mine), and an extracted owner or a due date that isn't a plain date is never wiped.
    static func changes(_ item: Commitment, text: String, owner: String, due: Date?) -> (text: String?, owner: String?, due: String?) {
        let newText = text == item.statement ? nil : text
        let newOwner: String?
        switch (item.waiting, !owner.isEmpty) {
        case (true, false): newOwner = "Me"
        case (true, true): newOwner = owner == item.owner ? nil : owner
        case (false, true): newOwner = owner
        case (false, false): newOwner = nil
        }
        let before = Library.day(item.due).map(Library.isoDay)
        let after = due.map(Library.isoDay)
        let newDue: String? = after == before || (after == nil && item.due != nil && before == nil) ? nil : (after ?? "")
        return (newText, newOwner, newDue)
    }

    private func count(_ tab: Tab) -> Int { library.commitments.filter { $0.waiting == (tab == .waiting) }.count }

    private var shown: [Commitment] { library.commitments.filter { $0.waiting == (tab == .waiting) } }

    private var groups: [(title: String, icon: String, items: [Commitment])] {
        let overdue = shown.filter(\.overdue)
        let upcoming = shown.filter { !$0.overdue && $0.due != nil }
        let undated = shown.filter { $0.due == nil }
        return [("Overdue", "exclamationmark.circle.fill", overdue), ("Upcoming", "calendar", upcoming), ("No date", "tray.fill", undated)]
            .filter { !$0.2.isEmpty }
    }
}

private struct CommitmentRow: View {
    let item: Commitment
    @ObservedObject var library: Library
    let edit: () -> Void
    @State private var done = false

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Button {
                withAnimation(.spring(duration: 0.35)) { done = true }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.45) { library.completeCommitment(item) }
            } label: {
                Image(systemName: done ? "checkmark.circle.fill" : "circle")
                    .font(.system(size: 20))
                    .foregroundStyle(done ? Color.green : (item.overdue ? Color.red.opacity(0.7) : .secondary))
                    .contentTransition(.symbolEffect(.replace))
                    .symbolEffect(.bounce, value: done)
            }
            .buttonStyle(.plain)
            .help(item.waiting ? "Mark received" : "Mark done")
            VStack(alignment: .leading, spacing: 7) {
                Text(item.statement).font(.system(size: 13.5, weight: .medium))
                    .strikethrough(done, color: .secondary)
                    .foregroundStyle(done ? .secondary : .primary)
                    .textSelection(.enabled)
                HStack(spacing: 6) {
                    if item.waiting, let owner = item.owner { Pill(text: owner, icon: "person.fill", tint: .gold, filled: true) }
                    Pill(text: item.project, icon: item.project == "Personal" ? "person.crop.circle" : "folder.fill", tint: .gold)
                    if let due = item.due {
                        Pill(text: item.overdue ? "Overdue · \(due)" : "Due \(due)", icon: "calendar", tint: item.overdue ? .red : .secondary,
                             filled: item.overdue)
                    }
                    if !item.waiting, let owner = item.owner { Pill(text: owner, icon: "person.fill") }
                    if item.manual {
                        Pill(text: "Added by you", icon: "hand.raised.fill")
                    } else {
                        Button {
                            library.jump(projectPath: item.project_path, meetingName: item.meeting, timestamp: item.timestamp)
                        } label: { Pill(text: item.timestamp, icon: "play.fill", tint: .gold) }
                        .buttonStyle(.plain)
                        .help("Open the meeting where this was said")
                    }
                }
            }
            Spacer(minLength: 0)
            Menu {
                Button("Edit…", action: edit)
                Button(item.waiting ? "No Longer Needed" : "Drop") { library.dropCommitment(item) }
            } label: { Image(systemName: "ellipsis.circle").foregroundStyle(.secondary) }
            .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
        }
        .card(padding: 14, tint: item.overdue ? .red : nil)
        .hoverLift()
        .opacity(done ? 0.6 : 1)
        .contextMenu {
            Button("Edit…", action: edit)
            Button(item.waiting ? "No Longer Needed" : "Drop") { library.dropCommitment(item) }
        }
    }
}

/// Add or edit a commitment: what, who owes it, when, and (when adding) which project or the personal list.
private struct CommitmentSheet: View {
    let editor: CommitmentsView.Editor
    let projects: [Project]
    let save: (String, String, Date?, Project?) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""
    @State private var waiting = false
    @State private var owner = ""
    @State private var hasDue = false
    @State private var due = Calendar.current.date(byAdding: .day, value: 1, to: .now) ?? .now
    @State private var projectPath = ""  // "" = personal

    var body: some View {
        Form {
            TextField(waiting ? "What they'll do" : "What you'll do", text: $text, axis: .vertical)
                .lineLimit(1...3)
            Picker("Who", selection: $waiting) {
                Text("Me").tag(false)
                Text("Someone else").tag(true)
            }
            .pickerStyle(.segmented)
            if waiting { TextField("Name", text: $owner, prompt: Text("e.g. Alex")) }
            Toggle("Due date", isOn: $hasDue)
            if hasDue { DatePicker("Due", selection: $due, displayedComponents: .date) }
            if editor.commitment == nil {
                Picker("Project", selection: $projectPath) {
                    Text("None (personal)").tag("")
                    ForEach(projects, id: \.path) { Text($0.name).tag($0.path) }
                }
            }
        }
        .formStyle(.grouped)
        .frame(width: 440)
        .onAppear(perform: load)
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button(editor.commitment == nil ? "Add" : "Save") {
                    save(text.trimmingCharacters(in: .whitespacesAndNewlines),
                         waiting ? owner.trimmingCharacters(in: .whitespaces) : "",
                         hasDue ? due : nil,
                         projects.first { $0.path == projectPath })
                    dismiss()
                }
                .disabled(!valid)
            }
        }
    }

    private var valid: Bool {
        !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && (!waiting || !owner.trimmingCharacters(in: .whitespaces).isEmpty)
    }

    private func load() {
        waiting = editor.waiting
        guard let item = editor.commitment else { return }
        text = item.statement
        owner = item.waiting ? item.owner ?? "" : ""
        if let date = Library.day(item.due) {
            hasDue = true
            due = date
        }
    }
}
