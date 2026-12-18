import Foundation

/// `chitragupta calendar-events` output: one upcoming Google Calendar event with its project guess.
struct CalendarEvent: Decodable, Identifiable, Hashable {
    let id: String
    let series: String
    let title: String
    let description: String
    let start: String
    let end: String
    let all_day: Bool
    let meet_url: String?
    let meet_code: String?
    let attendees: [String]
    let attendee_emails: [String]
    let project: String?
    let project_path: String?
    let match: String?
    let ignored: Bool
    var my_response: String? = nil
    var account: String? = nil
    var calendar_name: String? = nil
    var color: String? = nil
    var declined: Bool { my_response == "declined" }

    var startDate: Date? { Self.parse(start) }
    var endDate: Date? { Self.parse(end) }

    private static func parse(_ text: String) -> Date? {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime]
        return formatter.date(from: text)
    }
}

/// Google Calendar, read-only. While connected: refreshes upcoming events every few minutes, and when a meeting
/// with a Meet link is about to start, asks once (via `onMeetingStarting`) whether to record it. Never starts or
/// stops a recording by itself: meetings overrun, and the user decides.
@MainActor
final class CalendarWatcher: ObservableObject {
    struct Status: Decodable, Equatable {
        let client: Bool
        let connected: Bool
        let account: String?
        var accounts: [String]? = nil
    }

    /// `chitragupta calendar-list`: one account's calendars and which ones count.
    struct AccountCalendars: Decodable, Identifiable, Equatable {
        struct Item: Decodable, Identifiable, Equatable {
            let id: String
            let name: String
            let color: String?
            let primary: Bool
            let enabled: Bool
        }
        let account: String
        let calendars: [Item]
        let error: String?
        var id: String { account }
    }

    @Published private(set) var status: Status?
    @Published private(set) var events: [CalendarEvent] = []
    @Published private(set) var lastError: String?
    @Published private(set) var connecting = false
    /// The Calendar page: every event in the week it shows.
    @Published private(set) var weekEvents: [CalendarEvent] = []
    @Published private(set) var weekLoading = false
    @Published private(set) var accountCalendars: [AccountCalendars] = []
    private(set) var weekStart: Date?

    /// Ask this many seconds before the start, and up to `lateWindow` after it (joined late, app just opened).
    static let leadTime: TimeInterval = 60
    static let lateWindow: TimeInterval = 10 * 60
    static let refreshEvery: TimeInterval = 5 * 60

    var onMeetingStarting: ((CalendarEvent) -> Void)?
    /// Whether a prompt makes sense now (e.g. not already recording).
    var shouldPrompt: () -> Bool = { true }

    private let engine: EngineClient
    private var timer: Timer?
    private var lastRefresh: Date = .distantPast
    private var prompted: Set<String> = []  // "id@start": a rescheduled event is asked about again
    private var handled: [String: CalendarEvent] = [:]  // prompted or recorded, kept after it leaves the window

    init(engine: EngineClient) {
        self.engine = engine
    }

    func start() {
        installBundledClient()
        timer = Timer.scheduledTimer(withTimeInterval: 30, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.tick() }
        }
        Task { await refreshStatus() }
    }

    /// The app ships Google's OAuth client file; the engine reads it from the app home.
    private func installBundledClient() {
        let target = engine.home.appendingPathComponent("google-oauth-client.json")
        guard let bundled = Bundle.main.url(forResource: "google-oauth-client", withExtension: "json"),
              !FileManager.default.fileExists(atPath: target.path) else { return }
        try? FileManager.default.createDirectory(at: engine.home, withIntermediateDirectories: true)
        do {
            try FileManager.default.copyItem(at: bundled, to: target)
        } catch {
            lastError = "Couldn't set up Google sign-in: \(error.localizedDescription)"
        }
    }

    func refreshStatus() async {
        do {
            let json = try await engine.run(["calendar-status"])
            status = try JSONDecoder().decode(Status.self, from: Data(json.utf8))
            if status?.connected == true { await refreshEvents() } else { events = [] }
        } catch {
            lastError = error.localizedDescription
        }
    }

    func refreshEvents() async {
        guard status?.connected == true else { return }
        lastRefresh = Date()
        do {
            let json = try await engine.run(["calendar-events", "--hours", "18"])
            events = try JSONDecoder().decode([CalendarEvent].self, from: Data(json.utf8))
            lastError = nil
        } catch {
            lastError = error.localizedDescription
        }
    }

    func loadWeek(starting day: Date) async {
        guard status?.connected == true else { return }
        weekLoading = true
        weekStart = day
        defer { weekLoading = false }
        do {
            let json = try await engine.run(["calendar-events", "--from", Library.isoDay(day), "--days", "7"])
            weekEvents = try JSONDecoder().decode([CalendarEvent].self, from: Data(json.utf8))
            lastError = nil
        } catch {
            lastError = error.localizedDescription
        }
    }

    /// Opens Google's sign-in in the browser; the engine waits for it to come back.
    func connect() {
        connecting = true
        Task {
            defer { connecting = false }
            do {
                _ = try await engine.run(["calendar-connect"])
                lastError = nil
            } catch {
                lastError = error.localizedDescription
            }
            await refreshStatus()
            await loadCalendars()
        }
    }

    func disconnect(account: String? = nil) {
        Task {
            _ = try? await engine.run(["calendar-disconnect"] + (account.map { ["--account=\($0)"] } ?? []))
            await refreshStatus()
            await loadCalendars()
        }
    }

    func loadCalendars() async {
        guard status?.connected == true else { accountCalendars = []; return }
        do {
            let json = try await engine.run(["calendar-list"])
            accountCalendars = try JSONDecoder().decode([AccountCalendars].self, from: Data(json.utf8))
        } catch {
            lastError = error.localizedDescription
        }
    }

    /// Turn one of an account's calendars on or off.
    func setCalendar(_ calendarID: String, enabled: Bool, in account: String) {
        guard let entry = accountCalendars.first(where: { $0.account == account }) else { return }
        let ids = entry.calendars.filter { $0.id == calendarID ? enabled : $0.enabled }.map(\.id)
        Task {
            do {
                _ = try await engine.run(["calendar-select", account, "--ids=\(ids.joined(separator: ","))"])
                await loadCalendars()
                await refreshEvents()
                if let weekStart { await loadWeek(starting: weekStart) }
            } catch {
                lastError = error.localizedDescription
            }
        }
    }

    /// Remember which project this event (its whole series) belongs to; nil = don't ask about it again.
    func assign(_ event: CalendarEvent, to project: Project?) {
        Task {
            do {
                _ = try await engine.run(["calendar-assign", "--emails=\(event.attendee_emails.joined(separator: ","))", "--",
                                          event.series, event.title, project?.path ?? ""])
                await refreshEvents()
                if let weekStart { await loadWeek(starting: weekStart) }
            } catch {
                lastError = error.localizedDescription
            }
        }
    }

    private static func key(_ event: CalendarEvent) -> String { "\(event.id)@\(event.start)" }

    /// Don't ask about this event (again): it was prompted, or recorded by hand.
    func markHandled(_ event: CalendarEvent) {
        prompted.insert(Self.key(event))
        handled[event.id] = event
    }

    /// The browser card started this meeting: don't also post a calendar notification for it.
    func markHandled(meetCode: String) {
        for event in events where event.meet_code == meetCode { markHandled(event) }
    }

    /// An event by id, even after it dropped out of the refresh window (a notification clicked late).
    func event(id: String) -> CalendarEvent? {
        events.first { $0.id == id } ?? handled[id]
    }

    /// The next meeting that hasn't ended (for the menu bar).
    var next: CalendarEvent? {
        let now = Date()
        return events.first { !$0.all_day && !$0.ignored && ($0.endDate ?? .distantPast) > now }
    }

    private func tick() {
        guard status?.connected == true else { return }
        if Date().timeIntervalSince(lastRefresh) > Self.refreshEvery { Task { await refreshEvents() } }
        let now = Date()
        for event in events where !event.all_day && !event.ignored && event.meet_code != nil && !prompted.contains(Self.key(event)) {
            guard let start = event.startDate else { continue }
            let untilStart = start.timeIntervalSince(now)
            guard untilStart <= Self.leadTime, untilStart >= -Self.lateWindow, shouldPrompt() else { continue }
            markHandled(event)
            onMeetingStarting?(event)
        }
    }
}
