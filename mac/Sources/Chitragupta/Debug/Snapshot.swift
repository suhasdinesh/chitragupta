import AppKit
import SwiftUI

/// `Chitragupta --snapshot <dir>`: renders each screen with real data to PNGs, then quits.
/// Used to check the UI without clicking through it.
@MainActor
enum Snapshot {
    static var outputDirectory: URL? {
        let args = CommandLine.arguments
        guard let index = args.firstIndex(of: "--snapshot"), index + 1 < args.count else { return nil }
        return URL(fileURLWithPath: args[index + 1], isDirectory: true)
    }

    static func run(library: Library, into directory: URL) {
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        if ProcessInfo.processInfo.environment["SNAP_MARKETING"] == "1" {
            marketing(library: library, into: directory)
            return
        }
        library.reload()
        library.refreshStatus()
        let project = library.projects.first

        var shots: [(String, AnyView, CGSize)] = []
        let wanted = ProcessInfo.processInfo.environment["SNAP_MEETING"]
        if let project, let meeting = library.meetings[project.path]?.first(where: { $0.name == wanted }) ?? library.meetings[project.path]?.first {
            let bg = Color(nsColor: .windowBackgroundColor)
            shots.append(("0-sidebar", AnyView(Sidebar(library: library, addProject: {}).environmentObject(CalendarWatcher(engine: library.engine)).background(bg)), CGSize(width: 280, height: 900)))
            shots.append(("1-meeting", AnyView(MeetingDetailView(meeting: meeting, library: library).background(bg)), CGSize(width: 1000, height: 1400)))
            shots.append(("2-ledger", AnyView(LedgerView(project: project, library: library).background(bg)), CGSize(width: 1000, height: 900)))
            shots.append(("3-review", AnyView(ReviewView(project: project, library: library).background(bg)), CGSize(width: 1000, height: 500)))
            library.selection = .meeting(meeting.id)
            library.loadCommitments()
            library.generateBrief(project: project, title: "ORB deep dive with Ravi Menon", description: "",
                                  attendees: ["Ravi Menon", "Sam"], into: directory.appendingPathComponent("brief.md"))
            let problem = WorkerSupervisor.diagnose("Apex model not found at '/Users/me/second-brain/experiments/stt/models/hinglish-apex-mlx' (set apex_model_path in config.toml)")
            shots.append(("9-worker-problem", AnyView(VStack(spacing: 0) {
                WorkerProblemBanner(problem: problem, repair: {}, showLog: {})
                MeetingDetailView(meeting: meeting, library: library).environment(\.workerProblem, problem)
            }.background(bg)), CGSize(width: 1000, height: 520)))
            shots.append(("5-commitments", AnyView(CommitmentsView(library: library).background(bg)), CGSize(width: 1000, height: 900)))
            if let answer = try? String(contentsOfFile: ProcessInfo.processInfo.environment["ASK_PREVIEW"] ?? "", encoding: .utf8) {
                let done = CopilotChat(project: project, engine: library.engine)
                done.loadPreview([("Who owns the Moodle instance list?", "Alok owns it (A-038). He offered to prepare and share the list of Moodle instances with their products and programs [2026-10-06-1233-moodle-integration 26:23]."),
                                  ("What's still open with Priya, and what did Arjun say about where product questions should go?", answer)])
                shots.append(("8-ask", AnyView(AskView(project: project, chat: done, library: library)), CGSize(width: 1180, height: 900)))
                let working = CopilotChat(project: project, engine: library.engine)
                working.loadPreview([("And when did Alok promise it?", "")], status: "Searching the transcripts…", busy: true)
                shots.append(("8-ask-working", AnyView(AskView(project: project, chat: working, library: library)), CGSize(width: 1180, height: 520)))
                shots.append(("8-ask-empty", AnyView(AskView(project: project, chat: CopilotChat(project: project, engine: library.engine), library: library)), CGSize(width: 1180, height: 700)))
            }
            shots.append(("6-brief", AnyView(BriefView(library: library).background(Color(nsColor: .windowBackgroundColor))), CGSize(width: 640, height: 760)))
        }
        for stage in [SetupModel.Stage.welcome, .aboutYou, .install, .claude] {
            let setup = SetupModel(store: library.store)
            setup.loadPreview(stage: stage)
            shots.append(("9-setup-\(stage.rawValue)", AnyView(SetupView(setup: setup).background(Color(nsColor: .windowBackgroundColor))),
                          CGSize(width: 780, height: 560)))
        }
        let alertStrip = LiveClient(home: library.store.home)
        alertStrip.loadPreview(alert: true)
        let listStrip = LiveClient(home: library.store.home)
        listStrip.loadPreview(alert: false)
        let desktop = Color(red: 0.16, green: 0.20, blue: 0.27)
        shots.append(("strip-alert", AnyView(NudgeStripView(live: alertStrip) { _ in }.padding(24).background(desktop)),
                      CGSize(width: 608, height: 92)))
        shots.append(("strip-expanded", AnyView(NudgeStripView(live: listStrip, expanded: true) { _ in }.padding(24).background(desktop)),
                      CGSize(width: 608, height: 380)))
        let idleStrip = LiveClient(home: library.store.home)
        idleStrip.loadPreview(alert: false, empty: true)
        let call = CGSize(width: 1440, height: 900)
        shots.append(("meet-1-listening", AnyView(CallMockup(live: idleStrip)), call))
        shots.append(("meet-2-alert", AnyView(CallMockup(live: alertStrip)), call))
        shots.append(("meet-3-expanded", AnyView(CallMockup(live: listStrip, expanded: true)), call))
        let snapCalendar = CalendarWatcher(engine: library.engine)
        Task { await snapCalendar.refreshStatus(); await snapCalendar.loadWeek(starting: CalendarView.monday(of: Date())) }
        shots.append(("10-calendar", AnyView(CalendarView(library: library).environmentObject(snapCalendar)
            .background(Color(nsColor: .windowBackgroundColor))), CGSize(width: 1100, height: 820)))
        if let project {
            shots.append(("11-project-settings", AnyView(ProjectSettingsView(project: project, library: library)
                .background(Color(nsColor: .windowBackgroundColor))), CGSize(width: 1000, height: 1100)))
        }
        shots.append(("4-settings", AnyView(AppSettingsView(library: library).environmentObject(CalendarWatcher(engine: library.engine))
            .background(Color(nsColor: .windowBackgroundColor))), CGSize(width: 1000, height: 760)))

        // Give async work (engine status, transcript loading) time to land before capturing.
        DispatchQueue.main.asyncAfter(deadline: .now() + 6) {
            var all = shots
            if let url = library.briefURL, let text = try? String(contentsOf: url, encoding: .utf8) {
                all.append(("7-markdown", AnyView(MarkdownView(markdown: text).padding(24).background(Color(nsColor: .windowBackgroundColor))), CGSize(width: 640, height: 900)))
            }
            for (name, view, size) in all { capture(view, size: size, to: directory.appendingPathComponent("\(name).png")) }
            NSApp.terminate(nil)
        }
    }

    /// Marketing screenshots from demo data (CHITRAGUPTA_HOME + CHITRAGUPTA_DEMO=1), always in dark appearance.
    private static func marketing(library: Library, into directory: URL) {
        // The debug binary has no app icon; use the real one (the sidebar shows it).
        let icon = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
            .appendingPathComponent("../../../Resources/icon/AppIcon.icns").standardized
        if let image = NSImage(contentsOf: icon) { NSApp.applicationIconImage = image }
        library.reload()
        library.refreshStatus()
        library.loadCommitments()
        let bg = Color(nsColor: .windowBackgroundColor)
        let calendar = CalendarWatcher(engine: library.engine)
        Task { await calendar.refreshStatus(); await calendar.loadWeek(starting: CalendarView.monday(of: Date())) }
        let atlas = library.projects.first { $0.name == "Atlas Launch" } ?? library.projects.first
        var shots: [(String, AnyView, CGSize)] = []
        if let atlas {
            let meetings = library.meetings[atlas.path] ?? []
            let sync = meetings.first { $0.title == "Atlas launch sync" } ?? meetings.first
            if let sync {
                library.selection = .meeting(sync.id)
                shots.append(("03-meeting-summary", AnyView(MeetingDetailView(meeting: sync, library: library).background(bg)),
                              CGSize(width: 1100, height: 1300)))
                // The split view doesn't capture offscreen: sidebar + page side by side (the window frame is added later).
                shots.append(("09-main-window", AnyView(HStack(spacing: 0) {
                    Sidebar(library: library, addProject: {}).environmentObject(calendar).frame(width: 290)
                        .background(Color(nsColor: .underPageBackgroundColor))
                    Divider()
                    MeetingDetailView(meeting: sync, library: library).background(bg)
                }), CGSize(width: 1440, height: 900)))
            }
            shots.append(("04-ledger", AnyView(LedgerView(project: atlas, library: library).background(bg)), CGSize(width: 1100, height: 1000)))
            let chat = library.chat(for: atlas)
            chat.reloadChats()
            chat.open("launch-date")
            shots.append(("08-ask", AnyView(AskView(project: atlas, chat: chat, library: library).background(bg)),
                          CGSize(width: 1200, height: 800)))
        }
        shots.append(("05-commitments-i-owe", AnyView(CommitmentsView(library: library).background(bg)), CGSize(width: 1100, height: 900)))
        shots.append(("06-commitments-waiting", AnyView(CommitmentsView(library: library, initialTab: .waiting).background(bg)),
                      CGSize(width: 1100, height: 900)))
        shots.append(("07-calendar-week", AnyView(CalendarView(library: library).environmentObject(calendar).background(bg)),
                      CGSize(width: 1300, height: 860)))
        DispatchQueue.main.asyncAfter(deadline: .now() + 8) {
            for (name, view, size) in shots { capture(view, size: size, to: directory.appendingPathComponent("\(name).png")) }
            NSApp.terminate(nil)
        }
    }

    private static func capture(_ view: AnyView, size: CGSize, to url: URL) {
        let window = NSWindow(contentRect: CGRect(origin: .zero, size: size), styleMask: [.titled], backing: .buffered, defer: false)
        if ProcessInfo.processInfo.environment["SNAP_MARKETING"] == "1" { window.appearance = NSAppearance(named: .darkAqua) }
        let host = NSHostingView(rootView: view.frame(width: size.width, height: size.height))
        window.contentView = host
        window.layoutIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(1.0))
        host.layoutSubtreeIfNeeded()
        guard let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
        host.cacheDisplay(in: host.bounds, to: rep)
        try? rep.representation(using: .png, properties: [:])?.write(to: url)
    }
}
