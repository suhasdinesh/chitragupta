import SwiftUI

struct MainWindow: View {
    @ObservedObject var library: Library
    @ObservedObject var worker: WorkerSupervisor
    let addProject: () -> Void
    let repair: () -> Void

    var body: some View {
        NavigationSplitView {
            Sidebar(library: library, addProject: addProject)
                .navigationSplitViewColumnWidth(min: 230, ideal: 260)
        } detail: {
            detail
                .id(library.selection)
                .transition(.opacity)
                .animation(.easeInOut(duration: 0.18), value: library.selection)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                // One full-width wash behind every page (no per-page box, so no edges).
                .background(alignment: .top) { BrandGlow().frame(height: 300).ignoresSafeArea() }
                .safeAreaInset(edge: .top, spacing: 0) {
                    if let problem = worker.problem {
                        WorkerProblemBanner(problem: problem, repair: repair) {
                            NSWorkspace.shared.open(WorkerSupervisor.logURL)
                        }
                        .transition(.move(edge: .top).combined(with: .opacity))
                    }
                }
                .animation(.spring(duration: 0.3), value: worker.problem)
                .environment(\.workerProblem, worker.problem)
        }
        .toolbar(removing: .title)  // each page shows its own large title
        .toolbar {
            ToolbarItem {
                Button { withAnimation { library.reload() } } label: { Label("Refresh", systemImage: "arrow.clockwise") }
                    .help("Reload meetings and the ledger")
            }
        }
        .alert("Something went wrong", isPresented: Binding(
            get: { library.errorMessage != nil }, set: { if !$0 { library.errorMessage = nil } }
        )) {
            Button("OK") { library.errorMessage = nil }
        } message: {
            Text(library.errorMessage ?? "")
        }
        .onAppear {
            library.reload()
            library.loadCommitments()
        }
        .frame(minWidth: 900, minHeight: 580)
    }

    @ViewBuilder private var detail: some View {
        switch library.selection {
        case .meeting(let id):
            if let meeting = library.meeting(id: id) {
                MeetingDetailView(meeting: meeting, library: library).id(meeting.id)
            } else {
                placeholder
            }
        case .ledger(let path):
            if let project = library.project(path: path) { LedgerView(project: project, library: library) }
        case .review(let path):
            if let project = library.project(path: path) { ReviewView(project: project, library: library) }
        case .ask(let path):
            if let project = library.project(path: path) {
                AskView(project: project, chat: library.chat(for: project), library: library).id(path)
            }
        case .commitments:
            CommitmentsView(library: library)
        case .upcoming:
            CalendarView(library: library)
        case .settings:
            AppSettingsView(library: library)
        case .projectSettings(let path):
            if let project = library.project(path: path) { ProjectSettingsView(project: project, library: library) }
        case nil:
            placeholder
        }
    }

    private var placeholder: some View {
        EmptyState(title: "Pick a meeting", message: "Meetings you record show up on the left with their summary, ledger items and transcript.",
                   icon: "book.closed.fill")
    }
}

/// The sidebar: brand header, commitments, then each project with Ask / Ledger / Needs review above its meetings.
struct Sidebar: View {
    @ObservedObject var library: Library
    let addProject: () -> Void
    /// Projects the user collapsed (paths, newline-separated), remembered across launches.
    @EnvironmentObject private var calendar: CalendarWatcher
    @AppStorage("collapsedProjects") private var collapsedRaw = ""

    var body: some View {
        List(selection: $library.selection) {
            // The app's name is an ordinary row, so the list never scrolls underneath it.
            brand.selectionDisabled()
            Section {
                SidebarRow(title: "Commitments", icon: "checklist", tint: .gold,
                           badge: library.commitments.filter { !$0.waiting }.count,
                           prominent: library.commitments.contains { $0.overdue && !$0.waiting })
                    .tag(SidebarItem.commitments)
                if calendar.status?.connected == true {
                    SidebarRow(title: "Calendar", icon: "calendar", tint: .gold,
                               badge: calendar.events.filter { !$0.all_day && !$0.ignored && Calendar.current.isDateInToday($0.startDate ?? .distantPast) }.count)
                        .tag(SidebarItem.upcoming)
                    SidebarRow(title: "Settings", icon: "gearshape.fill", tint: .secondary)
                    .tag(SidebarItem.settings)
            }
            }
            ForEach(library.projects) { project in
                Section(isExpanded: expanded(project)) {
                    SidebarRow(title: "Ask", icon: "sparkles", tint: .gold)
                        .tag(SidebarItem.ask(project.path))
                    SidebarRow(title: "Project Settings", icon: "slider.horizontal.3", tint: .secondary)
                        .tag(SidebarItem.projectSettings(project.path))
                    SidebarRow(title: "Ledger", icon: "list.bullet.rectangle.fill", tint: EntryKind.color("decision"),
                               badge: openCount(project))
                        .tag(SidebarItem.ledger(project.path))
                    if reviewCount(project) > 0 {
                        SidebarRow(title: "Needs review", icon: "exclamationmark.bubble.fill", tint: .orange,
                                   badge: reviewCount(project), prominent: true)
                            .tag(SidebarItem.review(project.path))
                    }
                    ForEach(library.meetings[project.path] ?? []) { meeting in
                        MeetingSidebarRow(meeting: meeting).tag(SidebarItem.meeting(meeting.id))
                    }
                } header: {
                    HStack(spacing: 6) {
                        Image(systemName: "folder.fill").foregroundStyle(Color.gold.opacity(0.8))
                        Text(project.name)
                        Spacer()
                        Text("\(library.meetings[project.path]?.count ?? 0)").foregroundStyle(.tertiary).monospacedDigit()
                    }
                    .font(.system(size: 11.5, weight: .semibold))
                    .contentShape(Rectangle())
                    .onTapGesture { withAnimation(.spring(duration: 0.3)) { expanded(project).wrappedValue.toggle() } }
                    .help("Click to expand or collapse")
                }
            }
        }
        .listStyle(.sidebar)
        .animation(.spring(duration: 0.3), value: library.meetings.values.map(\.count))
        .animation(.spring(duration: 0.3), value: collapsedRaw)
        // Sticky footer with its own background: the list ends above it, nothing scrolls underneath.
        .safeAreaInset(edge: .bottom, spacing: 0) {
            VStack(spacing: 0) {
                Divider()
                Button(action: addProject) {
                    HStack(spacing: 9) {
                        Image(systemName: "plus")
                            .font(.system(size: 11, weight: .semibold))
                            .frame(width: 22, height: 22)
                            .background(Color.surface, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                        Text("Add project folder").font(.system(size: 13))
                        Spacer()
                    }
                    .foregroundStyle(.secondary)
                    .padding(.horizontal, 18).padding(.vertical, 10)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
            .background(.bar)
        }
    }

    private func expanded(_ project: Project) -> Binding<Bool> {
        Binding(
            get: { !collapsedRaw.split(separator: "\n").contains(Substring(project.path)) },
            set: { open in
                var collapsed = Set(collapsedRaw.split(separator: "\n").map(String.init))
                if open { collapsed.remove(project.path) } else { collapsed.insert(project.path) }
                collapsedRaw = collapsed.sorted().joined(separator: "\n")
            }
        )
    }

    private var brand: some View {
        HStack(spacing: 10) {
            Image(nsImage: Self.appIcon).resizable().frame(width: 28, height: 28)
            VStack(alignment: .leading, spacing: 0) {
                Text("Chitragupta").font(.system(size: 13.5, weight: .bold))
                Text("Keeper of your meetings").font(.system(size: 10.5)).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 4)
    }

    private func openCount(_ project: Project) -> Int {
        library.ledgers[project.path]?.entries.filter(\.isOpen).count ?? 0
    }

    private func reviewCount(_ project: Project) -> Int {
        library.ledgers[project.path]?.pending_reviews.count ?? 0
    }

    /// The palm-leaf icon from the bundle (falls back to the app's icon when run outside the .app).
    private static let appIcon: NSImage = Bundle.main.image(forResource: "AppIcon") ?? NSApp.applicationIconImage
}

struct SidebarRow: View {
    let title: String
    let icon: String
    var tint: Color = .secondary
    var badge: Int?
    var prominent = false

    var body: some View {
        HStack(spacing: 9) {
            Image(systemName: icon)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(tint)
                .frame(width: 22, height: 22)
                .background(tint.opacity(0.14), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
            Text(title).font(.system(size: 13, weight: .medium))
            Spacer()
            if let badge, badge > 0 { CountBadge(count: badge, tint: prominent ? .orange : .secondary, prominent: prominent) }
        }
        .padding(.vertical, 2)
    }
}

struct MeetingSidebarRow: View {
    let meeting: MeetingRecord

    var body: some View {
        HStack(alignment: .top, spacing: 9) {
            Image(systemName: ModeStyle.icon(meeting.mode))
                .font(.system(size: 10, weight: .semibold))
                .foregroundStyle(ModeStyle.color(meeting.mode))
                .frame(width: 22, height: 22)
                .background(Color.surface, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                .help("\(meeting.mode.capitalized) mode")
            VStack(alignment: .leading, spacing: 2) {
                Text(meeting.title).font(.system(size: 13)).lineLimit(1)
                Text(subtitle).font(.system(size: 11)).foregroundStyle(.secondary).lineLimit(1)
            }
            Spacer(minLength: 4)
            status
        }
        .padding(.vertical, 2)
    }

    private var subtitle: String {
        let date = meeting.startedAt.map { $0.formatted(.dateTime.day().month(.abbreviated).hour().minute()) } ?? ""
        return "\(date) · \(Format.duration(meeting.duration))"
    }

    @ViewBuilder private var status: some View {
        switch meeting.status {
        case "processing", "recorded":
            if let progress = meeting.progress {
                Text("\(Int(progress * 100))%").font(.system(size: 10.5, weight: .semibold).monospacedDigit())
                    .foregroundStyle(Color.gold).padding(.top, 3).help("Being transcribed")
            } else {
                ProgressView().controlSize(.mini).help("Being transcribed")
            }
        case "recording":
            Circle().fill(.red).frame(width: 7, height: 7).padding(.top, 6).help("Recording")
        case "failed":
            Image(systemName: "exclamationmark.circle.fill").foregroundStyle(.red).font(.system(size: 11)).help("Processing failed")
        default:
            if meeting.awaitingReview {
                Circle().fill(Color.gold).frame(width: 7, height: 7).padding(.top, 6).help("Ledger items wait for your review")
            }
        }
    }
}

enum Format {
    static func duration(_ seconds: Double) -> String {
        let total = Int(seconds)
        let (h, m, s) = (total / 3600, (total % 3600) / 60, total % 60)
        return h > 0 ? String(format: "%d:%02d:%02d", h, m, s) : String(format: "%d:%02d", m, s)
    }
}
