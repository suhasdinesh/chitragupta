import Foundation

/// One meeting folder in a project's .sakshi/meetings, read from meta.toml.
struct MeetingRecord: Identifiable, Hashable {
    struct Track: Hashable {
        let name: String
        let file: URL
        let offset: Double
    }

    let folder: URL
    let projectPath: String
    let title: String
    let description: String
    let attendees: [String]
    let startedAt: Date?
    let duration: Double
    let mode: String
    let engine: String
    let status: String
    let costINR: Double
    let mergedInto: String?
    let tracks: [Track]
    let warnings: [String]
    let ledgerStatus: String
    let reviewBeforeLedger: Bool
    var calendarEventID: String? = nil  // set when it was recorded from a calendar event
    /// While transcribing on this Mac: fraction done and seconds left (-1 = not known yet).
    let progress: Double?
    let progressETA: Double?

    var isProcessing: Bool { status == "processing" || status == "recorded" }
    var partialTranscriptURL: URL { folder.appendingPathComponent("transcript.partial.md") }

    var awaitingReview: Bool { ledgerStatus == "awaiting_review" }
    var proposalsURL: URL { folder.appendingPathComponent("ledger_proposed.json") }

    var id: String { folder.path }
    var name: String { folder.lastPathComponent }
    var transcriptURL: URL { folder.appendingPathComponent("transcript.md") }
    var summaryURL: URL { folder.appendingPathComponent("summary.md") }
    var hasAudio: Bool { tracks.contains { FileManager.default.fileExists(atPath: $0.file.path) } }

    static func load(folder: URL, projectPath: String) -> MeetingRecord? {
        guard let text = try? String(contentsOf: folder.appendingPathComponent("meta.toml"), encoding: .utf8) else { return nil }
        let meta = TOMLLite.parse(text)
        let iso = ISO8601DateFormatter()
        let tracks = (meta["tracks"] as? [String: Any] ?? [:]).compactMap { name, value -> Track? in
            guard let track = value as? [String: Any], let file = track["file"] as? String else { return nil }
            return Track(name: name, file: folder.appendingPathComponent(file), offset: track["start_offset_s"] as? Double ?? 0)
        }
        return MeetingRecord(
            folder: folder,
            projectPath: projectPath,
            title: (meta["title"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? folder.lastPathComponent,
            description: meta["description"] as? String ?? "",
            attendees: (meta["attendees"] as? [Any])?.compactMap { $0 as? String } ?? [],
            startedAt: (meta["started_at"] as? String).flatMap(iso.date(from:)),
            duration: meta["duration_s"] as? Double ?? 0,
            mode: meta["mode"] as? String ?? "",
            engine: meta["engine"] as? String ?? "",
            status: meta["status"] as? String ?? "",
            costINR: meta["cost_inr"] as? Double ?? 0,
            mergedInto: meta["merged_into"] as? String,
            tracks: tracks.sorted { $0.name < $1.name },
            warnings: meta["warnings"] as? [String] ?? [],
            ledgerStatus: meta["ledger_status"] as? String ?? "",
            reviewBeforeLedger: meta["review_before_ledger"] as? Bool ?? false,
            calendarEventID: meta["calendar_event_id"] as? String,
            progress: meta["progress"] as? Double,
            progressETA: (meta["progress_eta_s"] as? Double) ?? (meta["progress_eta_s"] as? Int).map(Double.init)
        )
    }

    static func all(in project: Project) -> [MeetingRecord] {
        let meetings = project.sakshi.appendingPathComponent("meetings", isDirectory: true)
        let folders = (try? FileManager.default.contentsOfDirectory(at: meetings, includingPropertiesForKeys: nil)) ?? []
        return folders
            .compactMap { load(folder: $0, projectPath: project.path) }
            .filter { $0.mergedInto == nil }
            .sorted { ($0.startedAt ?? .distantPast) > ($1.startedAt ?? .distantPast) }
    }
}

/// An item the ledger pass proposed for a meeting held for review (ledger_proposed.json).
struct LedgerProposal: Decodable, Identifiable, Hashable {
    let pid: String
    let kind: String          // new | update | conflict
    let type: String?
    let statement: String?
    let new_statement: String?
    let entryID: String?      // the existing entry an update or conflict is about (JSON "id"/"existing_id")
    let status: String?
    let speaker: String?
    let speaker_name: String?
    let owner: String?
    let due: String?
    let timestamp: String?
    let quote: String?
    let decision: String

    var id: String { pid }

    enum CodingKeys: String, CodingKey {
        case pid, kind, type, statement, new_statement, status, speaker, speaker_name, owner, due, timestamp, quote, decision
        case entryID = "id", existingID = "existing_id"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        func str(_ key: CodingKeys) -> String? { (try? c.decodeIfPresent(String.self, forKey: key)) ?? nil }
        pid = try c.decode(String.self, forKey: .pid)
        kind = try c.decode(String.self, forKey: .kind)
        decision = try c.decode(String.self, forKey: .decision)
        type = str(.type); statement = str(.statement); new_statement = str(.new_statement); status = str(.status)
        speaker = str(.speaker); speaker_name = str(.speaker_name); owner = str(.owner); due = str(.due)
        timestamp = str(.timestamp); quote = str(.quote)
        entryID = str(.entryID) ?? str(.existingID)
    }
    var text: String {
        switch kind {
        case "update": return "\(entryID ?? "?") → \(status ?? "?")"
        case "conflict": return new_statement ?? ""
        default: return statement ?? ""
        }
    }
    var label: String { kind == "new" ? (type ?? "item").capitalized : kind.capitalized }
    var who: String { speaker_name ?? speaker ?? "" }

    static func load(_ meeting: MeetingRecord) -> [LedgerProposal] {
        struct File: Decodable { let items: [LedgerProposal] }
        guard let data = try? Data(contentsOf: meeting.proposalsURL) else { return [] }
        return (try? JSONDecoder().decode(File.self, from: data))?.items ?? []
    }
}

/// One line of transcript.md: a timestamped utterance, an [unclear] marker, or an editorial note.
struct TranscriptLine: Identifiable, Hashable {
    enum Kind: Hashable { case speech, unclear, note }

    let id: Int
    let seconds: Double?
    let stamp: String
    let speaker: String
    let text: String
    let kind: Kind

    private static let speech = try! NSRegularExpression(pattern: #"^\[([\d:]+)\] \*\*(.+?):\*\* (.*)$"#)
    private static let unclear = try! NSRegularExpression(pattern: #"^\[([\d:]+)\] \*\[unclear (.+?)\]\*$"#)

    static func parse(_ markdown: String) -> [TranscriptLine] {
        var lines: [TranscriptLine] = []
        for raw in markdown.components(separatedBy: "\n") where !raw.isEmpty {
            let range = NSRange(raw.startIndex..., in: raw)
            if let m = speech.firstMatch(in: raw, range: range) {
                let stamp = String(raw[Range(m.range(at: 1), in: raw)!])
                lines.append(TranscriptLine(id: lines.count, seconds: seconds(stamp), stamp: stamp,
                                            speaker: String(raw[Range(m.range(at: 2), in: raw)!]),
                                            text: String(raw[Range(m.range(at: 3), in: raw)!]), kind: .speech))
            } else if let m = unclear.firstMatch(in: raw, range: range) {
                let stamp = String(raw[Range(m.range(at: 1), in: raw)!])
                lines.append(TranscriptLine(id: lines.count, seconds: seconds(stamp), stamp: stamp, speaker: "",
                                            text: "Unclear audio " + String(raw[Range(m.range(at: 2), in: raw)!]), kind: .unclear))
            } else if raw.hasPrefix("*[") {
                lines.append(TranscriptLine(id: lines.count, seconds: nil, stamp: "", speaker: "",
                                            text: raw.trimmingCharacters(in: CharacterSet(charactersIn: "*[]")), kind: .note))
            }
        }
        return lines
    }

    static func seconds(_ stamp: String) -> Double? {
        let parts = stamp.split(separator: ":").compactMap { Double($0) }
        guard parts.count >= 2 else { return nil }
        return parts.reduce(0) { $0 * 60 + $1 }
    }
}

/// ledger.json, written by the engine after every change.
struct LedgerState: Decodable {
    struct HistoryStep: Decodable, Hashable {
        let status: String
        let meeting: String
    }

    struct Entry: Decodable, Identifiable, Hashable {
        let id: String
        let type: String
        let statement: String
        let who: String
        let who_verified: Bool
        let meeting: String
        let timestamp: String
        let quote: String
        let status: String
        let owner: String?
        let due: String?
        let history: [HistoryStep]

        var isOpen: Bool { ["active", "open", "parked"].contains(status) }
    }

    struct Review: Decodable, Identifiable, Hashable {
        let review_id: String
        let existing_id: String
        let new_statement: String
        let who: String
        let meeting: String
        let timestamp: String
        let quote: String
        let explanation: String
        var id: String { review_id }
    }

    let entries: [Entry]
    let pending_reviews: [Review]

    static let empty = LedgerState(entries: [], pending_reviews: [])

    static func load(_ project: Project) -> LedgerState {
        let url = project.sakshi.appendingPathComponent("ledger.json")
        guard let data = try? Data(contentsOf: url), let state = try? JSONDecoder().decode(LedgerState.self, from: data) else {
            return .empty
        }
        return state
    }
}

/// Statuses a user can move an entry to, per type (mirrors the engine's TYPES table).
enum LedgerActions {
    static func choices(for type: String) -> [(status: String, label: String)] {
        switch type {
        case "action": return [("done", "Mark done"), ("dropped", "Drop")]
        case "question": return [("answered", "Mark answered")]
        case "risk": return [("mitigated", "Mitigated"), ("happened", "Happened"), ("closed", "Close")]
        case "idea": return [("adopted", "Adopt"), ("dropped", "Drop")]
        default: return []  // decisions and constraints change only through review
        }
    }
}
