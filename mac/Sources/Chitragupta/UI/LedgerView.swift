import SwiftUI

/// A project's ledger: filter chips with live counts per type, Open/All, search, and a card per entry.
struct LedgerView: View {
    let project: Project
    @ObservedObject var library: Library
    @State private var type = "all"
    @State private var openOnly = true
    @State private var search = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            PageHeader(title: "Ledger", subtitle: "\(project.name) · \(openCount) open of \(all.count)", icon: "list.bullet.rectangle.fill") {
                HStack(spacing: 10) {
                    Picker("Show", selection: $openOnly) {
                        Text("Open").tag(true)
                        Text("All").tag(false)
                    }
                    .pickerStyle(.segmented).labelsHidden().fixedSize()
                    SearchField(prompt: "Search the ledger", text: $search).frame(width: 220)
                }
            }
            filters.padding(.horizontal, 28).padding(.bottom, 14)
            if entries.isEmpty {
                EmptyState(title: search.isEmpty ? "Nothing here yet" : "No matches",
                           message: search.isEmpty ? "Decisions, actions, questions, constraints, risks and ideas appear after a meeting is summarised."
                                                   : "Try another word, or switch to All.",
                           icon: "list.bullet.rectangle")
            } else {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 10) {
                        ForEach(Array(entries.enumerated()), id: \.element.id) { index, entry in
                            LedgerRow(entry: entry, project: project, library: library).appearIn(index)
                        }
                    }
                    .padding(.horizontal, 28).padding(.bottom, 28)
                    .animation(.spring(duration: 0.35), value: entries.map(\.id))
                }
            }
        }
    }

    private var filters: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                FilterChip(title: "All", icon: "square.grid.2x2.fill", tint: .gold, count: scoped.count, selected: type == "all") { type = "all" }
                ForEach(EntryKind.order, id: \.self) { kind in
                    let count = scoped.filter { $0.type == kind }.count
                    if count > 0 || type == kind {
                        FilterChip(title: EntryKind.plural(kind), icon: EntryKind.icon(kind), tint: EntryKind.color(kind),
                                   count: count, selected: type == kind) { type = kind }
                    }
                }
            }
        }
        .animation(.spring(duration: 0.3), value: type)
    }

    private var all: [LedgerState.Entry] { library.ledgers[project.path]?.entries ?? [] }
    private var openCount: Int { all.filter(\.isOpen).count }
    /// Open/All and search applied, before the type filter (for the chip counts).
    private var scoped: [LedgerState.Entry] {
        let query = search.trimmingCharacters(in: .whitespaces)
        return all.filter { entry in
            (!openOnly || entry.isOpen)
                && (query.isEmpty || entry.statement.localizedCaseInsensitiveContains(query)
                    || entry.quote.localizedCaseInsensitiveContains(query) || entry.who.localizedCaseInsensitiveContains(query)
                    || entry.id.localizedCaseInsensitiveContains(query))
        }
    }
    private var entries: [LedgerState.Entry] { scoped.filter { type == "all" || $0.type == type }.reversed() }
}

struct FilterChip: View {
    let title: String
    let icon: String
    let tint: Color
    let count: Int
    let selected: Bool
    let action: () -> Void
    @State private var hovering = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                Image(systemName: icon).font(.system(size: 10, weight: .bold))
                Text(title).font(.system(size: 12.5, weight: .medium))
                Text("\(count)").font(.system(size: 11, weight: .semibold).monospacedDigit()).opacity(0.75)
                    .contentTransition(.numericText(value: Double(count)))
            }
            .padding(.horizontal, 11).padding(.vertical, 6)
            .foregroundStyle(selected ? Color.white : tint)
            .background(Capsule().fill(selected ? AnyShapeStyle(tint.gradient) : AnyShapeStyle(tint.opacity(hovering ? 0.2 : 0.12))))
        }
        .buttonStyle(.plain)
        .onHover { hovering = $0 }
        .animation(.easeOut(duration: 0.15), value: hovering)
    }
}

struct LedgerRow: View {
    let entry: LedgerState.Entry
    let project: Project
    @ObservedObject var library: Library

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: EntryKind.icon(entry.type))
                .font(.system(size: 12, weight: .bold))
                .foregroundStyle(EntryKind.color(entry.type))
                .frame(width: 28, height: 28)
                .background(EntryKind.color(entry.type).opacity(0.14), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            VStack(alignment: .leading, spacing: 7) {
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(entry.id).font(.system(size: 11, weight: .semibold, design: .monospaced)).foregroundStyle(EntryKind.color(entry.type))
                    Text(entry.statement)
                        .font(.system(size: 13.5, weight: .medium))
                        .strikethrough(!entry.isOpen, color: .secondary)
                        .foregroundStyle(entry.isOpen ? .primary : .secondary)
                        .textSelection(.enabled)
                }
                if !entry.quote.isEmpty {
                    Text("“\(entry.quote)”").font(.system(size: 12.5)).italic().foregroundStyle(.secondary).lineLimit(2)
                        .padding(.leading, 10)
                        .overlay(alignment: .leading) { Capsule().fill(EntryKind.color(entry.type).opacity(0.4)).frame(width: 2) }
                }
                HStack(spacing: 6) {
                    HStack(spacing: 5) {
                        PersonAvatar(name: entry.who_verified ? entry.who : entry.who, size: 16)
                        Text(entry.who_verified ? entry.who : "\(entry.who) (inferred)").font(.system(size: 11.5)).foregroundStyle(.secondary)
                    }
                    if entry.meeting == "manual" {
                        Pill(text: "Added by you", icon: "hand.raised.fill")
                    } else {
                        Button {
                            library.jump(projectPath: project.path, meetingName: entry.meeting, timestamp: entry.timestamp)
                        } label: { Pill(text: "\(meetingTitle) · \(entry.timestamp)", icon: "play.fill", tint: .gold) }
                        .buttonStyle(.plain)
                        .help("Open the meeting at this moment")
                    }
                    if let owner = entry.owner { Pill(text: owner, icon: "person.fill") }
                    if let due = entry.due { Pill(text: isOverdue(due) ? "Overdue · \(due)" : "Due \(due)", icon: "calendar", tint: isOverdue(due) ? .red : .secondary) }
                    if !entry.isOpen { Pill(text: entry.status.capitalized, icon: "checkmark", tint: .green) }
                }
            }
            Spacer(minLength: 4)
            let choices = LedgerActions.choices(for: entry.type)
            if entry.isOpen && !choices.isEmpty {
                Menu {
                    ForEach(choices, id: \.status) { choice in
                        Button(choice.label) { withAnimation { library.setStatus(project, id: entry.id, status: choice.status) } }
                    }
                } label: { Image(systemName: "ellipsis.circle").font(.system(size: 15)) }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                .help("Mark as done, resolved…")
            }
        }
        .card(padding: 14)
        .hoverLift()
    }

    private var meetingTitle: String {
        let title = library.meetings[project.path]?.first { $0.name == entry.meeting }?.title ?? entry.meeting
        return title.count > 26 ? String(title.prefix(24)) + "…" : title
    }

    private func isOverdue(_ due: String) -> Bool {
        guard entry.isOpen, let date = try? Date(due, strategy: .iso8601.year().month().day()) else { return false }
        return date < Calendar.current.startOfDay(for: Date())
    }
}

/// Contradictions waiting for the user: what was decided before, what was said now, and the choice.
struct ReviewView: View {
    let project: Project
    @ObservedObject var library: Library

    var body: some View {
        let reviews = library.ledgers[project.path]?.pending_reviews ?? []
        VStack(alignment: .leading, spacing: 0) {
            PageHeader(title: "Needs review", subtitle: "When a meeting says something different from an earlier decision, you decide which stands.",
                       icon: "exclamationmark.bubble.fill")
            if reviews.isEmpty {
                EmptyState(title: "All clear", message: "Nothing contradicts the ledger right now.", icon: "checkmark.seal.fill")
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        ForEach(Array(reviews.enumerated()), id: \.element.id) { index, review in
                            ReviewCard(review: review, project: project, library: library).appearIn(index)
                        }
                    }
                    .padding(.horizontal, 28).padding(.bottom, 28)
                }
            }
        }
    }
}

struct ReviewCard: View {
    let review: LedgerState.Review
    let project: Project
    @ObservedObject var library: Library

    var body: some View {
        let existing = library.ledgers[project.path]?.entries.first { $0.id == review.existing_id }
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .top, spacing: 12) {
                side(label: "Before", icon: "clock.arrow.circlepath", tint: .secondary) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        EntryBadge(id: review.existing_id, type: existing?.type ?? "decision")
                        Text(existing?.statement ?? "").font(.system(size: 13))
                    }
                }
                Image(systemName: "arrow.right").foregroundStyle(Color.gold).padding(.top, 26)
                side(label: "Now", icon: "bubble.left.fill", tint: .orange) {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(review.new_statement).font(.system(size: 13, weight: .medium))
                        Text("“\(review.quote)” — \(review.who)").font(.system(size: 12)).italic().foregroundStyle(.secondary)
                    }
                }
            }
            if !review.explanation.isEmpty {
                Label(review.explanation, systemImage: "info.circle").font(.system(size: 12)).foregroundStyle(.secondary)
            }
            HStack(spacing: 8) {
                Button("Supersede") { withAnimation { library.resolve(project, review: review.review_id, choice: "supersede") } }
                    .buttonStyle(.glassProminent).tint(.orange)
                Button("Both stand") { withAnimation { library.resolve(project, review: review.review_id, choice: "both_valid") } }
                    .buttonStyle(.glass)
                Button("Transcript error") { withAnimation { library.resolve(project, review: review.review_id, choice: "transcript_error") } }
                    .buttonStyle(.glass)
                Spacer()
                Button {
                    library.jump(projectPath: project.path, meetingName: review.meeting, timestamp: review.timestamp)
                } label: { Pill(text: review.timestamp, icon: "play.fill", tint: .gold) }
                .buttonStyle(.plain)
            }
        }
        .card(padding: 16)
    }

    private func side<Content: View>(label: String, icon: String, tint: Color, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Label(label.uppercased(), systemImage: icon).font(.system(size: 10.5, weight: .bold)).foregroundStyle(tint)
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(12)
        .background(tint.opacity(0.07), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
    }
}
