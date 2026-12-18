import Foundation

/// The browser extension's record card talks to the engine's native-messaging host, which drops request files in
/// `<home>/requests/`. This picks them up (once a second) and keeps `<home>/recording.json` in step with what's
/// being recorded, so the card can show "Recording" and offer Stop.
@MainActor
final class BrowserBridge {
    struct RecordRequest: Decodable {
        let action: String
        let at: String?
        let project_path: String?
        let title: String?
        let description: String?
        let attendees: [String]?
        let meet_code: String?
        let event_id: String?
        let remember: Bool?
    }

    struct State: Encodable, Equatable {
        let project: String
        let project_path: String
        let title: String
        let meet_code: String?
        let started_at: String
    }

    /// Requests older than this are ignored (e.g. left over from when the app wasn't running).
    static let maxAge: TimeInterval = 120

    var onRecord: ((RecordRequest) -> Void)?
    var onStop: (() -> Void)?
    var state: () -> State? = { nil }

    private let requests: URL
    private let stateFile: URL
    private var timer: Timer?
    private var written: State??  // nil = never written

    /// The extension has talked to Chitragupta recently (the native host touches this file on every command), so
    /// its record card handles browser meetings.
    var extensionActive: Bool {
        guard let date = (try? FileManager.default.attributesOfItem(atPath: seen.path))?[.modificationDate] as? Date else { return false }
        return Date().timeIntervalSince(date) < 7 * 24 * 3600
    }

    private let seen: URL

    init(home: URL) {
        seen = home.appendingPathComponent("extension-seen")
        extensionFolder = home.appendingPathComponent("chrome-extension", isDirectory: true)
        requests = home.appendingPathComponent("requests", isDirectory: true)
        stateFile = home.appendingPathComponent("recording.json")
    }

    /// Where Chrome loads the extension from ("Load unpacked"): a copy kept in the app home, refreshed when the app
    /// brings a newer one, so it survives the disk image being ejected.
    let extensionFolder: URL

    /// Copy the bundled extension into the app home when it's new or changed. Returns true if it changed (Chrome
    /// then needs the extension reloaded).
    @discardableResult
    func installExtension() -> Bool {
        guard let bundled = Bundle.main.url(forResource: "chrome-extension", withExtension: nil) else { return false }
        let fm = FileManager.default
        let manifest = { (folder: URL) in try? Data(contentsOf: folder.appendingPathComponent("manifest.json")) }
        let prompt = { (folder: URL) in try? Data(contentsOf: folder.appendingPathComponent("prompt.js")) }
        guard manifest(bundled) != manifest(extensionFolder) || prompt(bundled) != prompt(extensionFolder) else { return false }
        let staging = extensionFolder.deletingLastPathComponent().appendingPathComponent("chrome-extension.new")
        try? fm.removeItem(at: staging)
        do {
            try fm.copyItem(at: bundled, to: staging)
            if fm.fileExists(atPath: extensionFolder.path) { _ = try fm.replaceItemAt(extensionFolder, withItemAt: staging) }
            else { try fm.moveItem(at: staging, to: extensionFolder) }
            return true
        } catch {
            return false
        }
    }

    func start() {
        try? FileManager.default.createDirectory(at: requests, withIntermediateDirectories: true)
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.tick() }
        }
    }

    private func tick() {
        publishState()
        let files = (try? FileManager.default.contentsOfDirectory(at: requests, includingPropertiesForKeys: [.creationDateKey]))?
            .filter { $0.pathExtension == "json" }
            .sorted { $0.lastPathComponent < $1.lastPathComponent } ?? []
        for file in files {
            defer { try? FileManager.default.removeItem(at: file) }  // transient: handled or stale, never replayed
            guard let data = try? Data(contentsOf: file),
                  let request = try? JSONDecoder().decode(RecordRequest.self, from: data),
                  let created = (try? file.resourceValues(forKeys: [.creationDateKey]))?.creationDate,
                  Date().timeIntervalSince(created) < Self.maxAge else { continue }
            switch request.action {
            case "record": onRecord?(request)
            case "stop": onStop?()
            default: continue
            }
        }
    }

    private func publishState() {
        let current = state()
        guard written == nil || written! != current else { return }
        written = .some(current)
        if let current, let data = try? JSONEncoder().encode(current) {
            try? data.write(to: stateFile, options: .atomic)
        } else {
            try? FileManager.default.removeItem(at: stateFile)
        }
    }
}
