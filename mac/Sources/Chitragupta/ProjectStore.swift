import Foundation

enum MeetingMode: String, CaseIterable, Identifiable {
    case quiet, assist, critical
    var id: String { rawValue }
    var label: String { rawValue.capitalized }
}

/// A project folder the user picked. Chitragupta writes its records into <path>/.sakshi.
struct Project: Codable, Hashable, Identifiable {
    let name: String
    let path: String
    var id: String { path }

    var folder: URL { URL(fileURLWithPath: path, isDirectory: true) }
    var sakshi: URL { folder.appendingPathComponent(".sakshi", isDirectory: true) }
}

/// Registry of project folders in ~/Library/Application Support/Chitragupta/projects.json,
/// shared with the Python engine (which reads the same file).
struct ProjectStore {
    let home: URL

    /// $CHITRAGUPTA_HOME when set (as the engine reads it; used for demo data), else the app's folder.
    static var defaultHome: URL {
        if let custom = ProcessInfo.processInfo.environment["CHITRAGUPTA_HOME"], !custom.isEmpty {
            return URL(fileURLWithPath: (custom as NSString).expandingTildeInPath, isDirectory: true)
        }
        return FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Chitragupta", isDirectory: true)
    }

    private var registryURL: URL { home.appendingPathComponent("projects.json") }

    private struct Registry: Codable { var projects: [Project] }

    func projects() -> [Project] {
        guard let data = try? Data(contentsOf: registryURL),
              let registry = try? JSONDecoder().decode(Registry.self, from: data) else { return [] }
        return registry.projects
    }

    /// Registers a folder: creates .sakshi/meetings and project.toml, git-ignores .sakshi, adds it to the registry.
    func add(folder: URL) throws -> Project {
        let path = folder.standardizedFileURL.path
        let existing = projects()
        let project = existing.first { $0.path == path } ?? Project(name: Self.slug(folder.lastPathComponent), path: path)

        try FileManager.default.createDirectory(
            at: project.sakshi.appendingPathComponent("meetings", isDirectory: true),
            withIntermediateDirectories: true
        )
        let projectToml = project.sakshi.appendingPathComponent("project.toml")
        if !FileManager.default.fileExists(atPath: projectToml.path) {
            try Self.projectTemplate(name: project.name).write(to: projectToml, atomically: true, encoding: .utf8)
        }
        try Self.ensureGitignored(project.folder)

        if !existing.contains(project) {
            try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
            let encoder = JSONEncoder()
            encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
            try encoder.encode(Registry(projects: existing + [project])).write(to: registryURL, options: .atomic)
        }
        return project
    }

    /// Reads `default_mode` from .sakshi/project.toml (the engine owns full TOML parsing).
    func defaultMode(for project: Project) -> MeetingMode? {
        let file = project.sakshi.appendingPathComponent("project.toml")
        guard let text = try? String(contentsOf: file, encoding: .utf8) else { return nil }
        for line in text.split(separator: "\n") {
            let parts = line.split(separator: "=", maxSplits: 1).map { $0.trimmingCharacters(in: .whitespaces) }
            guard parts.count == 2, parts[0] == "default_mode" else { continue }
            let value = parts[1].split(separator: "#").first?.trimmingCharacters(in: CharacterSet(charactersIn: "\" "))
            return value.flatMap(MeetingMode.init(rawValue:))
        }
        return nil
    }

    func newMeetingFolder(project: Project, startedAt: Date, title: String) throws -> URL {
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyy-MM-dd-HHmm"
        let slug = Self.slug(title).prefix(40)
        let base = project.sakshi.appendingPathComponent("meetings", isDirectory: true)
        let stem = slug.isEmpty ? formatter.string(from: startedAt) : "\(formatter.string(from: startedAt))-\(slug)"
        var folder = base.appendingPathComponent(stem, isDirectory: true)
        var suffix = 2
        while FileManager.default.fileExists(atPath: folder.path) {
            folder = base.appendingPathComponent("\(stem)-\(suffix)", isDirectory: true)
            suffix += 1
        }
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        return folder
    }

    static func slug(_ name: String) -> String {
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "-"))
        let dashed = name.lowercased().replacingOccurrences(of: " ", with: "-")
        let kept = dashed.unicodeScalars.filter { allowed.contains($0) }.map(String.init).joined()
        return kept.split(separator: "-").joined(separator: "-")
    }

    static func ensureGitignored(_ folder: URL) throws {
        let gitignore = folder.appendingPathComponent(".gitignore")
        let existing = (try? String(contentsOf: gitignore, encoding: .utf8)) ?? ""
        let lines = existing.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
        guard !lines.contains(where: { [".sakshi", ".sakshi/", "/.sakshi", "/.sakshi/"].contains($0) }) else { return }
        let prefix = existing.isEmpty || existing.hasSuffix("\n") ? existing : existing + "\n"
        try (prefix + ".sakshi/\n").write(to: gitignore, atomically: true, encoding: .utf8)
    }

    private static func projectTemplate(name: String) -> String {
        """
        name = "\(name)"
        privacy = "cloud-ok"        # cloud-ok | local-only
        default_mode = "quiet"      # quiet | assist | critical
        language = "hinglish"
        glossary = []               # names and jargon, e.g. ["Suhas", "Sam", "planner agent"]

        """
    }
}

/// Adds (once) a pointer to the project's .sakshi records in CLAUDE.md or AGENTS.md.
enum AgentFileConnector {
    static let startMarker = "<!-- chitragupta -->"
    static let block = """
    \(startMarker)
    ## Meeting context (Chitragupta)
    Decisions, actions, open questions and meeting summaries for this project are in `.sakshi/LEDGER.md`
    and `.sakshi/MEETINGS.md`; full transcripts are in `.sakshi/meetings/`. Read them before planning or
    answering questions about what was agreed, and cite the meeting and timestamp.
    <!-- /chitragupta -->
    """

    enum Outcome { case added(URL), alreadyPresent(URL) }

    static func connect(project: Project, fileName: String) throws -> Outcome {
        let file = project.folder.appendingPathComponent(fileName)
        let existing = (try? String(contentsOf: file, encoding: .utf8)) ?? ""
        if existing.contains(startMarker) { return .alreadyPresent(file) }
        let separator = existing.isEmpty ? "" : (existing.hasSuffix("\n") ? "\n" : "\n\n")
        try (existing + separator + block + "\n").write(to: file, atomically: true, encoding: .utf8)
        return .added(file)
    }
}

/// meta.toml for one meeting. Written at start (status "recording") and rewritten at stop.
struct MeetingMeta {
    var project: String
    var title: String
    var description: String
    var attendees: [String] = []
    var mode: MeetingMode
    var source: String
    var startedAt: Date
    var endedAt: Date?
    var status: String
    var tracks: [(name: String, file: String, offset: Double, duration: Double)] = []
    var warnings: [String] = []
    var reviewBeforeLedger: Bool?  // nil: the project's default

    var calendarEventID: String?  // set when the recording was started from a Google Calendar event
    var meetCode: String?

    /// A TOML basic string: backslash, quote and control characters escaped (calendar agendas are multi-line).
    static func quoted(_ value: String) -> String {
        var out = "\""
        for scalar in value.unicodeScalars {
            switch scalar {
            case "\\": out += "\\\\"
            case "\"": out += "\\\""
            case "\n": out += "\\n"
            case "\r": out += "\\r"
            case "\t": out += "\\t"
            case _ where scalar.value < 0x20 || scalar.value == 0x7F: out += String(format: "\\u%04X", scalar.value)
            default: out.unicodeScalars.append(scalar)
            }
        }
        return out + "\""
    }

    func toml() -> String {
        let iso = ISO8601DateFormatter()
        iso.formatOptions = [.withInternetDateTime]
        iso.timeZone = .current
        var lines = [
            "project = \(Self.quoted(project))",
            "title = \(Self.quoted(title))",
            "description = \(Self.quoted(description))",
            "attendees = [\(attendees.map(Self.quoted).joined(separator: ", "))]",
            "mode = \"\(mode.rawValue)\"",
            "source = \(Self.quoted(source))",
            "status = \"\(status)\"",
            "started_at = \"\(iso.string(from: startedAt))\"",
        ]
        if let reviewBeforeLedger { lines.append("review_before_ledger = \(reviewBeforeLedger)") }
        if let calendarEventID { lines.append("calendar_event_id = \(Self.quoted(calendarEventID))") }
        if let meetCode { lines.append("meet_code = \(Self.quoted(meetCode))") }
        if let endedAt {
            lines.append("ended_at = \"\(iso.string(from: endedAt))\"")
            lines.append("duration_s = \(String(format: "%.1f", endedAt.timeIntervalSince(startedAt)))")
        }
        if !warnings.isEmpty {
            lines.append("warnings = [\(warnings.map(Self.quoted).joined(separator: ", "))]")
        }
        for track in tracks {
            lines.append("")
            lines.append("[tracks.\(track.name)]")
            lines.append("file = \"\(track.file)\"")
            lines.append("start_offset_s = \(String(format: "%.3f", track.offset))")
            lines.append("duration_s = \(String(format: "%.1f", track.duration))")
        }
        return lines.joined(separator: "\n") + "\n"
    }

    func write(to folder: URL) throws {
        try toml().write(to: folder.appendingPathComponent("meta.toml"), atomically: true, encoding: .utf8)
    }
}
