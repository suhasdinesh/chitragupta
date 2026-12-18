import Foundation
import UserNotifications

/// macOS notifications: "Record this meeting?" (with a Record button) and the morning commitments digest.
@MainActor
final class Notifier: NSObject, UNUserNotificationCenterDelegate {
    static let meetingCategory = "MEETING_DETECTED"
    static let digestCategory = "DIGEST"
    static let calendarCategory = "CALENDAR_MEETING"
    static let skipAction = "SKIP"
    static let recordAction = "RECORD"

    var onRecord: ((String) -> Void)?
    var onRecordEvent: ((String) -> Void)?  // calendar event id
    var onOpenCommitments: (() -> Void)?

    func setUp() {
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        let record = UNNotificationAction(identifier: Self.recordAction, title: "Record", options: [.foreground])
        center.setNotificationCategories([
            UNNotificationCategory(identifier: Self.meetingCategory, actions: [record], intentIdentifiers: []),
            UNNotificationCategory(identifier: Self.digestCategory, actions: [], intentIdentifiers: []),
            UNNotificationCategory(identifier: Self.calendarCategory,
                                   actions: [record, UNNotificationAction(identifier: Self.skipAction, title: "Not This One")],
                                   intentIdentifiers: []),
        ])
        center.requestAuthorization(options: [.alert, .sound]) { _, _ in }
    }

    func meetingDetected(bundleID: String, appName: String, project: String?) {
        let content = UNMutableNotificationContent()
        content.title = "Meeting in \(appName)?"
        content.body = project.map { "Record it to \($0)." } ?? "Record it with Chitragupta."
        content.categoryIdentifier = Self.meetingCategory
        content.userInfo = ["bundleID": bundleID]
        post(content, id: "meeting-\(bundleID)")
    }

    /// "Record 'Weekly sync' in Acme?" when a calendar meeting with a Meet link is starting.
    func calendarMeeting(_ event: CalendarEvent, project: String?) {
        let content = UNMutableNotificationContent()
        content.title = "Record \u{201C}\(event.title)\u{201D}?"
        let who = event.attendees.prefix(3).joined(separator: ", ")
        content.body = [project.map { "In \($0)" } ?? "You'll pick the project", who.isEmpty ? nil : "with \(who)"]
            .compactMap { $0 }.joined(separator: " · ")
        content.categoryIdentifier = Self.calendarCategory
        content.userInfo = ["eventID": event.id]
        content.interruptionLevel = .timeSensitive
        post(content, id: "calendar-\(event.id)")
    }

    func captureProblem(_ text: String) {
        let content = UNMutableNotificationContent()
        content.title = "Chitragupta isn't recording properly"
        content.body = text
        content.interruptionLevel = .timeSensitive
        post(content, id: "capture-problem")
    }

    func workerProblem(_ problem: WorkerProblem) {
        let content = UNMutableNotificationContent()
        content.title = "Chitragupta can't transcribe meetings"
        content.body = "\(problem.title). \(problem.needsRepair ? "Open Chitragupta and choose Repair." : "Open Chitragupta for details.")"
        content.interruptionLevel = .timeSensitive
        post(content, id: "worker-problem")
    }

    func digest(_ text: String) {
        let content = UNMutableNotificationContent()
        content.title = "Your commitments today"
        content.body = text
        content.categoryIdentifier = Self.digestCategory
        post(content, id: "digest")
    }

    private func post(_ content: UNMutableNotificationContent, id: String) {
        content.sound = .default
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: id, content: content, trigger: nil))
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                            withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .sound])
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                            withCompletionHandler completionHandler: @escaping () -> Void) {
        let category = response.notification.request.content.categoryIdentifier
        let bundleID = response.notification.request.content.userInfo["bundleID"] as? String
        let eventID = response.notification.request.content.userInfo["eventID"] as? String
        let action = response.actionIdentifier
        Task { @MainActor in
            if category == Self.meetingCategory, let bundleID,
               action == Self.recordAction || action == UNNotificationDefaultActionIdentifier {
                self.onRecord?(bundleID)
            } else if category == Self.calendarCategory, let eventID,
                      action == Self.recordAction || action == UNNotificationDefaultActionIdentifier {
                self.onRecordEvent?(eventID)
            } else if category == Self.digestCategory {
                self.onOpenCommitments?()
            }
            completionHandler()
        }
    }
}

/// Fires the commitments digest once a day at `digest_time` (config.toml, default 09:00) while the app runs.
@MainActor
final class DigestScheduler {
    private var timer: Timer?
    private let home: URL
    private let fire: () -> Void

    init(home: URL, fire: @escaping () -> Void) {
        self.home = home
        self.fire = fire
    }

    func start() {
        timer = Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.check() }
        }
        check()
    }

    private var digestTime: String {
        let text = (try? String(contentsOf: home.appendingPathComponent("config.toml"), encoding: .utf8)) ?? ""
        return TOMLLite.parse(text)["digest_time"] as? String ?? "09:00"
    }

    private func check() {
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyy-MM-dd"
        let today = formatter.string(from: Date())
        formatter.dateFormat = "HH:mm"
        guard formatter.string(from: Date()) >= digestTime,
              UserDefaults.standard.string(forKey: "lastDigestDate") != today else { return }
        UserDefaults.standard.set(today, forKey: "lastDigestDate")
        fire()
    }
}
