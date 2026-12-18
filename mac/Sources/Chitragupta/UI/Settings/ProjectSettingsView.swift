import SwiftUI

/// `chitragupta vocabulary SAKSHI --json`: one learned name or term.
struct VocabularyTerm: Decodable, Identifiable, Hashable {
    let term: String
    let kind: String
    let meetings: Int
    let heard_as: [String]
    var id: String { term }
}

/// One project's settings: how its meetings are recorded, what may leave this Mac, and the names and terms
/// transcription is primed with.
struct ProjectSettingsView: View {
    let project: Project
    @ObservedObject var library: Library
    @State private var newTerm = ""
    @State private var vocabulary: [VocabularyTerm] = []
    @State private var showAllVocabulary = false

    private var settings: EngineStatus.ProjectSettings? {
        library.status?.projects.first { $0.path == project.path }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            PageHeader(title: project.name, subtitle: "Project settings", icon: "folder.fill") {
                Button { NSWorkspace.shared.open(URL(fileURLWithPath: project.path)) } label: {
                    Label("Show in Finder", systemImage: "folder")
                }
                .buttonStyle(.glass)
            }
            ScrollView {
                if let settings {
                    VStack(alignment: .leading, spacing: 22) {
                        recording(settings)
                        privacy(settings)
                        glossary(settings)
                        learned
                    }
                    .frame(maxWidth: 680, alignment: .leading)
                    .padding(.horizontal, 28).padding(.bottom, 30)
                } else {
                    ProgressView("Loading…").padding(40)
                }
            }
        }
        .onAppear {
            library.refreshStatus()
            loadVocabulary()
        }
        .id(project.path)
    }

    // MARK: - Sections

    private func recording(_ settings: EngineStatus.ProjectSettings) -> some View {
        SettingsSection(title: "Recording", icon: "record.circle") {
            SettingsRow(title: "Default mode", detail: modeDetail(settings.default_mode)) {
                Picker("", selection: Binding(get: { settings.default_mode }, set: { library.setProject(project.path, "default_mode", $0) })) {
                    ForEach(MeetingMode.allCases) { Text($0.label).tag($0.rawValue) }
                }
                .pickerStyle(.segmented).labelsHidden().frame(width: 240)
            }
            SettingsRow(title: "Review ledger items first",
                        detail: "New meetings hold their decisions and actions until you approve them. Handy for brainstorms.",
                        divider: false) {
                Toggle("", isOn: Binding(get: { settings.review_before_ledger ?? false },
                                         set: { library.setProject(project.path, "review_before_ledger", $0 ? "true" : "false") }))
                    .toggleStyle(.switch).labelsHidden()
            }
        }
    }

    private func privacy(_ settings: EngineStatus.ProjectSettings) -> some View {
        let local = settings.privacy == "local-only"
        return SettingsSection(title: "Privacy", icon: "lock.shield.fill",
                               footer: local
                                   ? "Nothing from this project leaves the Mac: no summaries, ledger updates, Ask or cloud transcription."
                                   : "Summaries, the ledger and Ask send this project's transcripts to your AI provider; Critical meetings use cloud transcription.") {
            SettingsRow(title: "Where it's processed", divider: false) {
                Picker("", selection: Binding(get: { settings.privacy }, set: { library.setProject(project.path, "privacy", $0) })) {
                    Text("Cloud OK").tag("cloud-ok")
                    Text("This Mac only").tag("local-only")
                }
                .pickerStyle(.segmented).labelsHidden().frame(width: 220)
            }
        }
    }

    private func glossary(_ settings: EngineStatus.ProjectSettings) -> some View {
        SettingsSection(title: "Glossary", icon: "character.book.closed.fill",
                        footer: "Names and terms transcription should expect, always included. Chitragupta also learns them from meetings (below).") {
            VStack(alignment: .leading, spacing: 10) {
                if settings.glossary.isEmpty {
                    Text("No terms yet").font(.system(size: 12)).foregroundStyle(.secondary)
                } else {
                    TermGrid(terms: settings.glossary) { term in
                        save(glossary: settings.glossary.filter { $0 != term })
                    }
                }
                HStack(spacing: 6) {
                    TextField("Add a name or term, e.g. Ravi Menon", text: $newTerm).textFieldStyle(.roundedBorder)
                        .onSubmit { add(to: settings.glossary) }
                    Button("Add") { add(to: settings.glossary) }
                        .disabled(newTerm.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
            .padding(14)
        }
    }

    private var learned: some View {
        SettingsSection(title: "Learned from meetings", icon: "brain.head.profile",
                        footer: "Picked up after each meeting, with how transcripts misheard them. Forget anything that's wrong.") {
            if vocabulary.isEmpty {
                SettingsRow(title: "Nothing learned yet", divider: false) { EmptyView() }
            } else {
                let shown = showAllVocabulary ? vocabulary : Array(vocabulary.prefix(12))
                ForEach(Array(shown.enumerated()), id: \.element.id) { index, item in
                    SettingsRow(title: item.term,
                                detail: [item.kind == "person" ? "Person" : "Term", "\(item.meetings) meeting\(item.meetings == 1 ? "" : "s")",
                                         item.heard_as.isEmpty ? nil : "heard as \(item.heard_as.prefix(4).joined(separator: ", "))"]
                                    .compactMap { $0 }.joined(separator: " · "),
                                divider: index < shown.count - 1 || vocabulary.count > 12) {
                        Button("Forget") { forget(item) }.buttonStyle(.borderless).foregroundStyle(.secondary)
                    }
                }
                if vocabulary.count > 12 {
                    Button(showAllVocabulary ? "Show fewer" : "Show all \(vocabulary.count)") { showAllVocabulary.toggle() }
                        .buttonStyle(.borderless).padding(12)
                }
            }
        }
    }

    // MARK: - Actions

    private func modeDetail(_ mode: String) -> String {
        switch mode {
        case "assist": "Live captions and nudges on this Mac."
        case "critical": "Also the best cloud transcript (costs per hour)."
        default: "Records only; transcribed after the meeting."
        }
    }

    private func add(to current: [String]) {
        let term = newTerm.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: ",", with: " ")
        guard !term.isEmpty, !current.contains(where: { $0.caseInsensitiveCompare(term) == .orderedSame }) else { return }
        save(glossary: current + [term])
        newTerm = ""
    }

    private func save(glossary: [String]) {
        library.setProject(project.path, "glossary", glossary.joined(separator: ", "))
    }

    private func loadVocabulary() {
        Task {
            guard let json = try? await library.engine.run(["vocabulary", project.sakshi.path, "--json"]),
                  let terms = try? JSONDecoder().decode([VocabularyTerm].self, from: Data(json.utf8)) else { return }
            vocabulary = terms
        }
    }

    private func forget(_ item: VocabularyTerm) {
        Task {
            _ = try? await library.engine.run(["vocabulary", project.sakshi.path, "--forget=\(item.term)"])
            withAnimation { vocabulary.removeAll { $0.id == item.id } }
        }
    }
}

/// Glossary terms as removable chips.
private struct TermGrid: View {
    let terms: [String]
    let remove: (String) -> Void

    var body: some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 130), spacing: 6, alignment: .leading)], alignment: .leading, spacing: 6) {
            ForEach(terms, id: \.self) { term in
                HStack(spacing: 5) {
                    Text(term).font(.system(size: 12, weight: .medium)).lineLimit(1)
                    Button { remove(term) } label: { Image(systemName: "xmark").font(.system(size: 8.5, weight: .bold)) }
                        .buttonStyle(.plain).foregroundStyle(.secondary).help("Remove")
                }
                .padding(.horizontal, 9).padding(.vertical, 5)
                .background(Capsule().fill(Color.gold.opacity(0.14)))
                .overlay(Capsule().strokeBorder(Color.gold.opacity(0.35)))
            }
        }
    }
}
