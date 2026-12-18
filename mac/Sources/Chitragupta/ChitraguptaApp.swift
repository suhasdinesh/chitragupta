import AppKit
import ServiceManagement
import SwiftUI
import UniformTypeIdentifiers

/// Chitragupta: keeps the record (sakshi) of your meetings inside each project folder.
@main
struct ChitraguptaApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var model = AppModel()

    init() {
        if let directory = Snapshot.outputDirectory {
            DispatchQueue.main.async { [model] in Snapshot.run(library: model.library, into: directory) }
        }
    }

    var body: some Scene {
        MenuBarExtra {
            MenuContent(model: model)
        } label: {
            MenuBarLabel(model: model, session: model.session, worker: model.worker)
        }
        .menuBarExtraStyle(.menu)

        Window("Chitragupta", id: "main") {
            MainWindow(library: model.library, worker: model.worker, addProject: model.addProjectFolder,
                       repair: model.repairModels)
                .environmentObject(model.calendar)
        }
        .defaultSize(width: 1100, height: 720)
        .commands {
            CommandGroup(replacing: .appSettings) {
                Button("Settings…") { model.showSettings() }.keyboardShortcut(",")
            }
        }
        .defaultLaunchBehavior(.suppressed)  // opens at login quietly; the Dock icon or menu opens the window

        Window("Set Up Chitragupta", id: "setup") {
            SetupView(setup: model.setup)
        }
        .windowResizability(.contentSize)
        .defaultLaunchBehavior(.suppressed)

        Window("Brief", id: "brief") {
            BriefView(library: model.library)
        }
        .defaultSize(width: 640, height: 760)

    }
}

/// Dock behaviour: clicking the icon opens the main window, and quitting mid-recording saves the recording first.
final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag { MainActor.assumeIsolated { AppModel.shared?.showMainWindow() } }
        return true
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        MainActor.assumeIsolated {
            guard let model = AppModel.shared, model.session.isRecording else { return .terminateNow }
            let alert = NSAlert()
            alert.messageText = "A meeting is being recorded"
            alert.informativeText = "Quitting stops the recording. It is saved and processed as usual."
            alert.addButton(withTitle: "Save and Quit")
            alert.addButton(withTitle: "Keep Recording")
            NSApp.activate(ignoringOtherApps: true)
            guard alert.runModal() == .alertFirstButtonReturn else { return .terminateCancel }
            model.session.stop()
            model.live.stop()
            return .terminateNow
        }
    }
}

/// Selections and actions behind the menu. Choices persist across launches.
@MainActor
final class AppModel: ObservableObject {
    /// The app's one model, for the AppKit delegate (Dock clicks, quitting).
    static weak var shared: AppModel?
    let session = MeetingSession()
    let store = ProjectStore(home: ProjectStore.defaultHome)
    lazy var library = Library(store: store)
    lazy var worker = WorkerSupervisor(home: store.home)
    lazy var calendar = CalendarWatcher(engine: library.engine)
    lazy var browserBridge = BrowserBridge(home: store.home)
    lazy var live = LiveClient(home: store.home)
    lazy var strip = NudgeStripController(live: live)
    @Published var stripVisible = false
    @Published var opensAtLogin = SMAppService.mainApp.status == .enabled
    /// Set by the always-present menu bar label, so notifications can open windows.
    var openWindow: ((String) -> Void)?
    private let notifier = Notifier()
    private var micMonitor: MicMonitor?
    private var digestScheduler: DigestScheduler?

    @Published var projects: [Project] = []
    @Published var sources: [AudioSourceChoice] = []
    @Published var project: Project? {
        didSet {
            UserDefaults.standard.set(project?.path, forKey: "projectPath")
            if let project, let mode = store.defaultMode(for: project) { self.mode = mode }
        }
    }
    @Published var mode: MeetingMode = .quiet {
        didSet { UserDefaults.standard.set(mode.rawValue, forKey: "mode") }
    }
    @Published var source: AudioSourceChoice = .inPerson {
        didSet { if case .app(let id, _) = source { UserDefaults.standard.set(id, forKey: "sourceBundleID") } }
    }

    init() {
        mode = UserDefaults.standard.string(forKey: "mode").flatMap(MeetingMode.init(rawValue:)) ?? .quiet
        Self.shared = self
        refresh()
        needsSetup = Snapshot.outputDirectory == nil && SetupModel.needed(store: store)
        setup.onFinish = { [weak self] in self?.setupFinished() }
        if Snapshot.outputDirectory == nil {
            // Before setup the engine isn't installed yet: the worker and assistants start when it finishes.
            if !needsSetup { worker.start() }
            NotificationCenter.default.addObserver(forName: NSApplication.willTerminateNotification, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.worker.stop() }
            }
            if !UserDefaults.standard.bool(forKey: "loginItemConfigured") {
                UserDefaults.standard.set(true, forKey: "loginItemConfigured")
                setOpensAtLogin(true)
            }
            if !needsSetup { startAssistants() }
        }
        let remembered = UserDefaults.standard.string(forKey: "projectPath")
        project = projects.first { $0.path == remembered } ?? projects.first
    }

    lazy var setup = SetupModel(store: store)
    @Published var needsSetup = false

    private func setupFinished() {
        needsSetup = false
        refresh()
        project = project ?? projects.first
        library.reload()
        worker.start()
        startAssistants()
    }

    func openSetup() {
        openWindow?("setup")
        NSApp.activate(ignoringOtherApps: true)
    }

    /// Reinstall whatever speech model is missing: the setup assistant's install step skips what's present and
    /// points the settings at the reinstalled copies. The worker picks them up on its next restart by itself.
    /// A model can disappear after setup (a cache clean-up, a deleted folder): say so, with Repair.
    func checkModels() async {
        guard let output = try? await library.engine.run(["doctor"]),
              let json = try? JSONSerialization.jsonObject(with: Data(output.utf8)) as? [String: Any],
              let ready = json["models"] as? [String: Bool] else { return }
        let titles = json["models_titles"] as? [String: String] ?? [:]
        worker.reportMissingModels(ready.filter { !$0.value }.keys.sorted().map { titles[$0] ?? $0 })
    }

    func repairModels() {
        setup.stage = .install
        openSetup()
        worker.clearMissingModels()  // setup installs what is missing; checked again at the next launch
    }

    /// A zip on the Desktop for bug reports: logs, settings (no secrets), engine health and recent capture logs.
    /// No audio, transcripts or ledger content.
    func sendDiagnostics() {
        let stamp = Date().formatted(.iso8601.year().month().day().dateSeparator(.dash).time(includingFractionalSeconds: false).timeSeparator(.omitted))
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("Chitragupta-diagnostics-\(stamp)")
        let desktop = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Desktop/\(folder.lastPathComponent).zip")
        Task {
            let fm = FileManager.default
            try? fm.createDirectory(at: folder, withIntermediateDirectories: true)
            let logs = fm.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/Chitragupta")
            try? fm.copyItem(at: logs, to: folder.appendingPathComponent("logs"))
            try? fm.copyItem(at: store.home.appendingPathComponent("config.toml"), to: folder.appendingPathComponent("config.toml"))
            let doctor = (try? await library.engine.run(["doctor"])) ?? "doctor failed"
            try? doctor.write(to: folder.appendingPathComponent("doctor.json"), atomically: true, encoding: .utf8)
            let info = Bundle.main.infoDictionary ?? [:]
            let about = "Chitragupta \(info["CFBundleShortVersionString"] ?? "?") (\(info["CFBundleVersion"] ?? "?"))\n"
                + "macOS \(ProcessInfo.processInfo.operatingSystemVersionString)\n"
            try? about.write(to: folder.appendingPathComponent("about.txt"), atomically: true, encoding: .utf8)
            for project in projects {  // capture logs of the 3 latest meetings per project
                for meeting in MeetingRecord.all(in: project).prefix(3) {
                    let log = meeting.folder.appendingPathComponent("capture.log")
                    try? fm.copyItem(at: log, to: folder.appendingPathComponent("capture-\(project.name)-\(meeting.name).log"))
                }
            }
            let zip = Process()
            zip.executableURL = URL(fileURLWithPath: "/usr/bin/ditto")
            zip.arguments = ["-c", "-k", "--keepParent", folder.path, desktop.path]
            try? zip.run()
            zip.waitUntilExit()
            try? fm.removeItem(at: folder)
            NSWorkspace.shared.activateFileViewerSelecting([desktop])
        }
    }

    /// Re-reads projects and running apps; called whenever the menu opens.
    func refresh() {
        projects = store.projects()
        sources = AudioSourceChoice.available()
        let remembered = UserDefaults.standard.string(forKey: "sourceBundleID")
        if case .app(let current, _) = source, sources.contains(source) || current == remembered { return }
        source = sources.first { if case .app(let id, _) = $0 { return id == remembered } else { return false } }
            ?? sources.first { if case .app = $0 { return true } else { return false } }
            ?? .inPerson
    }

    /// What live help was started with, so it can be restarted mid-meeting.
    private var liveContext: (sakshi: URL, folder: URL, title: String, attendees: [String], mode: MeetingMode)?

    func toggleRecording() {
        if session.isRecording {
            session.stop()
            live.stop()
            liveContext = nil
            setStripVisible(false)
            return
        }
        guard let project, let details = askMeetingDetails(confirm: "Start Recording") else { return }
        let liveHelp = mode != .quiet
        recordingTitle = details.title
        recordingMeetCode = nil
        Task {
            await session.start(store: store, project: project, title: details.title, description: details.description,
                                attendees: details.attendees, mode: mode, source: source,
                                reviewBeforeLedger: details.reviewBeforeLedger, live: liveHelp ? live : nil)
            if liveHelp, let folder = session.folder, session.isRecording {
                liveContext = (project.sakshi, folder, details.title, details.attendees, mode)
                live.start(sakshi: project.sakshi, meeting: folder, title: details.title, attendees: details.attendees, mode: mode)
                setStripVisible(true)
            }
            if let folder = session.folder, session.isRecording {
                // Quiet mode makes no cloud calls while recording: the brief comes from the ledger alone.
                library.generateBrief(project: project, title: details.title, description: details.description,
                                      attendees: details.attendees, into: folder.appendingPathComponent("brief.md"),
                                      focus: mode != .quiet)
            }
        }
    }

    /// Brief for an upcoming meeting, shown in its own window.
    func prepareBrief() {
        guard let project, let details = askMeetingDetails(confirm: "Prepare Brief") else { return }
        library.generateBrief(project: project, title: details.title, description: details.description, attendees: details.attendees)
        openWindow?("brief")
        NSApp.activate(ignoringOtherApps: true)
    }

    struct MeetingDetails {
        let title: String
        let description: String
        let attendees: [String]
        var reviewBeforeLedger: Bool?  // only asked when starting a recording
    }

    /// Title (required), description and attendees (optional) for the meeting log and brief.
    private func askMeetingDetails(confirm: String) -> MeetingDetails? {
        let alert = NSAlert()
        alert.messageText = "Meeting in \(project?.name ?? "")"
        alert.informativeText = "A title, a line of context and who's attending make the brief, log and summary far more useful."
        let fields = [("Title, e.g. ORB deep dive", 64), ("Description (optional): purpose", 32), ("Attendees (optional): Ravi Menon, Sam", 0)]
            .map { placeholder, y -> NSTextField in
                let field = NSTextField(frame: NSRect(x: 0, y: y, width: 340, height: 24))
                field.placeholderString = placeholder
                return field
            }
        let recording = confirm == "Start Recording"
        let review = NSButton(checkboxWithTitle: "Brainstorm: review ledger items before they're added", target: nil, action: nil)
        review.frame = NSRect(x: 0, y: 0, width: 340, height: 22)
        review.state = projectReviewsByDefault ? .on : .off
        let stack = NSView(frame: NSRect(x: 0, y: 0, width: 340, height: recording ? 118 : 88))
        fields.forEach { field in
            if recording { field.frame.origin.y += 30 }
            stack.addSubview(field)
        }
        if recording { stack.addSubview(review) }
        alert.accessoryView = stack
        alert.addButton(withTitle: confirm)
        alert.addButton(withTitle: "Cancel")
        NSApp.activate(ignoringOtherApps: true)
        alert.window.initialFirstResponder = fields[0]
        guard alert.runModal() == .alertFirstButtonReturn else { return nil }
        let values = fields.map { $0.stringValue.trimmingCharacters(in: .whitespacesAndNewlines) }
        let attendees = values[2].split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        return MeetingDetails(title: values[0].isEmpty ? "Meeting" : values[0], description: values[1], attendees: attendees,
                              reviewBeforeLedger: recording ? review.state == .on : nil)
    }

    /// The project's review_before_ledger default (project.toml), so the checkbox starts in the right state.
    private var projectReviewsByDefault: Bool {
        guard let project,
              let text = try? String(contentsOf: project.sakshi.appendingPathComponent("project.toml"), encoding: .utf8)
        else { return false }
        return TOMLLite.parse(text)["review_before_ledger"] as? Bool ?? false
    }

    /// The strip can be hidden while presenting (full-screen shares can still capture floating windows).
    func setStripVisible(_ visible: Bool) {
        if visible { strip.show() } else { strip.hide() }
        stripVisible = visible
    }

    // MARK: - Meeting detection and the morning digest

    private func startAssistants() {
        notifier.setUp()
        notifier.onRecord = { [weak self] bundleID in self?.recordDetected(bundleID: bundleID) }
        notifier.onOpenCommitments = { [weak self] in self?.showCommitments() }
        notifier.onRecordEvent = { [weak self] id in
            guard let self, let event = self.calendar.event(id: id) else { return }
            self.record(event)
        }
        calendar.shouldPrompt = { [weak self] in self.map { !$0.session.isRecording } ?? false }
        calendar.onMeetingStarting = { [weak self] event in self?.notifier.calendarMeeting(event, project: event.project) }
        calendar.start()
        browserBridge.onRecord = { [weak self] request in self?.recordFromBrowser(request) }
        browserBridge.onStop = { [weak self] in
            guard let self, self.session.isRecording else { return }
            self.toggleRecording()
        }
        browserBridge.state = { [weak self] in
            guard let self, self.session.isRecording, let project = self.project, let started = self.session.startedAt else { return nil }
            return BrowserBridge.State(project: project.name, project_path: project.path, title: self.recordingTitle ?? "Meeting",
                                       meet_code: self.recordingMeetCode,
                                       started_at: started.formatted(.iso8601))
        }
        browserBridge.start()
        // Keep the extension copy current and let it reach the engine (the helper's manifest is per user).
        let extensionChanged = browserBridge.installExtension()
        let hostManifest = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/Google/Chrome/NativeMessagingHosts/com.chitragupta.speaker_probe.json")
        if extensionChanged || !FileManager.default.fileExists(atPath: hostManifest.path) {
            Task { _ = try? await library.engine.run(["install-probe-host"]) }
        }
        session.onCaptureProblem = { [weak self] problem in self?.notifier.captureProblem(problem) }
        worker.onProblem = { [weak self] problem in self?.notifier.workerProblem(problem) }
        Task { await self.checkModels() }

        micMonitor = MicMonitor(
            shouldPrompt: { [weak self] in self.map { !$0.session.isRecording && $0.project != nil } ?? false },
            onMeetingStarted: { [weak self] bundleID, name in
                guard let self else { return }
                // In a browser the extension's record card asks (with the project picker); don't ask twice.
                if Self.browsers.contains(bundleID) && self.browserBridge.extensionActive { return }
                self.notifier.meetingDetected(bundleID: bundleID, appName: name, project: self.project?.name)
            }
        )
        micMonitor?.start()

        digestScheduler = DigestScheduler(home: store.home) { [weak self] in
            guard let self else { return }
            Task {
                if let text = await self.library.digestText(), text != "No open commitments." {
                    self.notifier.digest(text)
                }
            }
        }
        digestScheduler?.start()
    }

    /// One click from a calendar event: its project (or the current one, which is then remembered for the
    /// series), title, agenda and attendees, no questions. The browser is the meeting audio when it's open.
    func record(_ event: CalendarEvent) {
        guard !session.isRecording else { return }
        refresh()
        calendar.markHandled(event)
        if let path = event.project_path, let match = projects.first(where: { $0.path == path }) {
            project = match
        } else {
            guard let choice = askProject(for: event) else { return }
            project = choice.project
            if choice.remember { calendar.assign(event, to: choice.project) }
        }
        guard let project else { return }
        startBrowserMeeting(project: project, title: event.title, description: event.description,
                            attendees: event.attendees, eventID: event.id, meetCode: event.meet_code)
    }

    /// The browser extension's record card: the project, title and attendees were picked there.
    private func recordFromBrowser(_ request: BrowserBridge.RecordRequest) {
        guard !session.isRecording else { return }
        refresh()
        guard let path = request.project_path, let match = projects.first(where: { $0.path == path }) else { return }
        project = match
        if let code = request.meet_code { calendar.markHandled(meetCode: code) }
        if request.remember == true, let id = request.event_id, let event = calendar.event(id: id), event.project_path != path {
            calendar.assign(event, to: match)
        }
        startBrowserMeeting(project: match, title: request.title ?? "Meeting", description: request.description ?? "",
                            attendees: request.attendees ?? [], eventID: request.event_id, meetCode: request.meet_code)
    }

    /// What's being recorded, for the browser card (recording.json).
    @Published private(set) var recordingTitle: String?
    private var recordingMeetCode: String?

    /// Start recording a meeting held in the browser: its tab's audio, no questions asked.
    private func startBrowserMeeting(project: Project, title: String, description: String, attendees: [String],
                                     eventID: String?, meetCode: String?) {
        if let browser = sources.first(where: { if case .app(let id, _) = $0 { return Self.browsers.contains(id) } else { return false } }) {
            source = browser
        }
        let liveHelp = mode != .quiet
        Task {
            await session.start(store: store, project: project, title: title, description: description,
                                attendees: attendees, mode: mode, source: source, live: liveHelp ? live : nil,
                                calendarEventID: eventID, meetCode: meetCode)
            guard let folder = session.folder, session.isRecording else { return }
            recordingTitle = title
            recordingMeetCode = meetCode
            if liveHelp {
                liveContext = (project.sakshi, folder, title, attendees, mode)
                live.start(sakshi: project.sakshi, meeting: folder, title: title, attendees: attendees, mode: mode)
                setStripVisible(true)
            }
            library.generateBrief(project: project, title: title, description: description,
                                  attendees: attendees, into: folder.appendingPathComponent("brief.md"),
                                  focus: mode != .quiet)
        }
    }

    /// Which project an unrecognised calendar meeting goes into, and whether to remember it for the series.
    private func askProject(for event: CalendarEvent) -> (project: Project, remember: Bool)? {
        guard !projects.isEmpty else {
            addProjectFolder()
            return nil
        }
        let alert = NSAlert()
        alert.messageText = "Record \u{201C}\(event.title)\u{201D}"
        alert.informativeText = "Which project is this meeting for?"
        let popup = NSPopUpButton(frame: NSRect(x: 0, y: 30, width: 320, height: 26), pullsDown: false)
        let ordered = (project.map { [$0] } ?? []) + projects.filter { $0.path != project?.path }
        popup.addItems(withTitles: ordered.map(\.name))
        let remember = NSButton(checkboxWithTitle: "Use it for this meeting from now on", target: nil, action: nil)
        remember.frame = NSRect(x: 0, y: 0, width: 320, height: 22)
        remember.state = event.ignored ? .off : .on
        let stack = NSView(frame: NSRect(x: 0, y: 0, width: 320, height: 58))
        stack.addSubview(popup)
        stack.addSubview(remember)
        alert.accessoryView = stack
        alert.addButton(withTitle: "Start Recording")
        alert.addButton(withTitle: "Cancel")
        NSApp.activate(ignoringOtherApps: true)
        guard alert.runModal() == .alertFirstButtonReturn else { return nil }
        return (ordered[max(0, popup.indexOfSelectedItem)], remember.state == .on)
    }

    static let browsers: Set<String> = ["com.google.Chrome", "com.apple.Safari", "company.thebrowser.Browser",
                                        "com.microsoft.edgemac", "org.mozilla.firefox", "com.brave.Browser"]

    private func recordDetected(bundleID: String) {
        guard !session.isRecording else { return }  // a late click on "Meeting in …?" must never stop a recording
        refresh()
        if let match = sources.first(where: { if case .app(let id, _) = $0 { return id == bundleID } else { return false } }) {
            source = match
        }
        toggleRecording()
    }

    /// A fresh live engine for the meeting being recorded (e.g. after "Live connection lost"). The recording
    /// itself is untouched; captions and nudges resume in about 20 s while the models load.
    func restartLiveHelp() {
        guard session.isRecording, let context = liveContext else { return }
        live.stop()
        live.start(sakshi: context.sakshi, meeting: context.folder, title: context.title, attendees: context.attendees,
                   mode: context.mode)
        setStripVisible(true)
    }

    func importTranscript() {
        guard let project else { return }
        let panel = NSOpenPanel()
        panel.allowedContentTypes = ["docx", "vtt", "txt", "md"].compactMap { UTType(filenameExtension: $0) }
        panel.allowsMultipleSelection = false
        panel.prompt = "Import"
        panel.message = "A Teams, Zoom or Meet transcript for \(project.name). If it overlaps a recorded meeting, "
            + "the two are combined; otherwise it becomes a new meeting."
        NSApp.activate(ignoringOtherApps: true)
        guard panel.runModal() == .OK, let url = panel.url else { return }
        library.importTranscript(url, into: project)
        openWindow?("main")
    }

    func showMainWindow() {
        library.reload()
        openWindow?("main")
        NSApp.activate(ignoringOtherApps: true)
    }

    func showSettings() {
        library.selection = .settings
        showMainWindow()
    }

    func showCommitments() {
        library.selection = .commitments
        library.loadCommitments()
        openWindow?("main")
        NSApp.activate(ignoringOtherApps: true)
    }

    func addProjectFolder() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.prompt = "Use This Folder"
        panel.message = "Pick a folder for this project: any folder works, like a client's folder in Documents. Chitragupta keeps its records in a hidden folder inside it."
        NSApp.activate(ignoringOtherApps: true)
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let added = try store.add(folder: url)
            refresh()
            library.reload()
            project = projects.first { $0.path == added.path }
        } catch {
            NSAlert(error: error).runModal()
        }
    }

    func connect(fileName: String) {
        guard let project else { return }
        let alert = NSAlert()
        do {
            switch try AgentFileConnector.connect(project: project, fileName: fileName) {
            case .added(let file):
                alert.messageText = "Connected \(fileName)"
                alert.informativeText = "Added a meeting-context section to \(file.path). Agents reading it will look at .sakshi/LEDGER.md and MEETINGS.md."
            case .alreadyPresent(let file):
                alert.messageText = "\(fileName) is already connected"
                alert.informativeText = file.path
            }
        } catch {
            alert.messageText = "Could not update \(fileName)"
            alert.informativeText = error.localizedDescription
        }
        NSApp.activate(ignoringOtherApps: true)
        alert.runModal()
    }

    func setOpensAtLogin(_ enabled: Bool) {
        do {
            if enabled { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() }
        } catch {
            session.report("Open at login: \(error.localizedDescription)")
        }
        opensAtLogin = SMAppService.mainApp.status == .enabled
    }

    func open(_ relative: String) {
        guard let project else { return }
        let url = relative.isEmpty ? project.sakshi : project.sakshi.appendingPathComponent(relative)
        NSWorkspace.shared.open(url)
    }
}

struct MenuBarLabel: View {
    let model: AppModel
    @ObservedObject var session: MeetingSession
    @ObservedObject var worker: WorkerSupervisor
    @Environment(\.openWindow) private var openWindow

    // Static icons only: a live timer in a MenuBarExtra label re-renders the status item
    // continuously (100% CPU) and the menu stops responding to clicks.
    var body: some View {
        Image(systemName: icon)
            .onAppear {
                model.openWindow = { id in openWindow(id: id) }
                if model.needsSetup { model.openSetup() }
            }
    }

    private var icon: String {
        guard session.isRecording else { return worker.problem == nil ? "book.closed" : "exclamationmark.triangle" }
        if session.captureProblem != nil { return "exclamationmark.octagon.fill" }
        return session.othersStalled ? "exclamationmark.triangle.fill" : "record.circle.fill"
    }
}

struct MenuContent: View {
    @ObservedObject var model: AppModel
    @ObservedObject var session: MeetingSession
    @ObservedObject var worker: WorkerSupervisor
    @ObservedObject var calendar: CalendarWatcher
    @Environment(\.openWindow) private var openWindow

    init(model: AppModel) {
        self.model = model
        self.session = model.session
        self.worker = model.worker
        self.calendar = model.calendar
    }

    var body: some View {
        Group {
            if let problem = worker.problem {
                Text("⚠︎ \(problem.title): meetings won't be transcribed")
                if problem.needsRepair {
                    Button("Repair Speech Models…") { model.repairModels() }
                }
                Button("Show Worker Log") { NSWorkspace.shared.open(WorkerSupervisor.logURL) }
                Divider()
            }
            if !session.isRecording, let next = calendar.next, let start = next.startDate {
                Button("Record \u{201C}\(next.title)\u{201D} · \(start.formatted(date: .omitted, time: .shortened))") {
                    model.record(next)
                }
                .disabled(next.meet_code == nil && start.timeIntervalSinceNow > 15 * 60)
                Divider()
            }
            if session.isRecording {
                Text("Recording · \(model.project?.name ?? "") · \(model.mode.label) · \(elapsed)")
                if session.tapRestarts > 0 {
                    Text("Meeting audio reconnected \(session.tapRestarts)×")
                }
                if model.mode != .quiet {
                    Toggle("Show Nudge Strip (off while presenting)", isOn: Binding(
                        get: { model.stripVisible }, set: { model.setStripVisible($0) }))
                        .keyboardShortcut("h", modifiers: [.command, .shift])
                    Button("Anything I Missed?") { model.live.askAnythingMissed() }
                    Button("Restart Live Help") { model.restartLiveHelp() }
                }
                Button("Stop Recording") { model.toggleRecording() }
                    .keyboardShortcut("r")
            } else {
                if model.needsSetup {
                    Button("Finish Setting Up Chitragupta…") { model.openSetup() }
                    Divider()
                }
                projectMenu
                Picker("Mode", selection: $model.mode) {
                    ForEach(MeetingMode.allCases) { Text($0.label).tag($0) }
                }
                Picker("Meeting audio", selection: $model.source) {
                    ForEach(model.sources, id: \.self) { Text($0.label).tag($0) }
                }
                Divider()
                Button("Start Recording…") { model.toggleRecording() }
                    .keyboardShortcut("r")
                    .disabled(model.project == nil || model.needsSetup)
            }
            if let message = session.lastMessage {
                Divider()
                Text(message)
            }
            Divider()
            Button("Open Chitragupta") {
                model.library.reload()
                openWindow(id: "main")
                NSApp.activate(ignoringOtherApps: true)
            }
            .keyboardShortcut("o")
            Button("Prepare Brief…") { model.prepareBrief() }
                .disabled(model.project == nil)
            Button("Import Transcript…") { model.importTranscript() }
                .disabled(model.project == nil)
            Button("My Commitments") { model.showCommitments() }
            Button("Settings…") { model.showSettings() }.keyboardShortcut(",")
                .keyboardShortcut(",")
            Toggle("Open at Login", isOn: Binding(get: { model.opensAtLogin }, set: { model.setOpensAtLogin($0) }))
            Button("Set Up Chitragupta…") { model.openSetup() }
            Button("Send Diagnostics") { model.sendDiagnostics() }
            Divider()
            if model.project != nil {
                Button("Open Meetings Log") { model.open("MEETINGS.md") }
                Button("Open Ledger") { model.open("LEDGER.md") }
                Button("Show Records in Finder") { model.open("") }
                Menu("Connect to Agent File") {
                    Button("CLAUDE.md") { model.connect(fileName: "CLAUDE.md") }
                    Button("AGENTS.md") { model.connect(fileName: "AGENTS.md") }
                }
                Divider()
            }
            Button(session.isRecording ? "Save Recording and Quit" : "Quit Chitragupta") {
                if session.isRecording { session.stop() }
                model.live.stop()
                NSApp.terminate(nil)
            }
            .keyboardShortcut("q")
        }
        .onAppear { model.refresh() }
    }

    /// Elapsed time, computed when the menu opens (no live updating).
    private var elapsed: String {
        guard let startedAt = session.startedAt else { return "" }
        let seconds = Int(Date().timeIntervalSince(startedAt))
        return String(format: "%d:%02d", seconds / 60, seconds % 60)
    }

    @ViewBuilder private var projectMenu: some View {
        Menu("Project: \(model.project?.name ?? "none")") {
            ForEach(model.projects) { project in
                Button {
                    model.project = project
                } label: {
                    if project == model.project { Label(project.name, systemImage: "checkmark") } else { Text(project.name) }
                }
            }
            if !model.projects.isEmpty { Divider() }
            Button("Add Project Folder…") { model.addProjectFolder() }
        }
    }
}
