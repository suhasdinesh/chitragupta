import SwiftUI

/// The setup assistant window: steps on the left, the current step on the right.
struct SetupView: View {
    @ObservedObject var setup: SetupModel
    @Environment(\.dismissWindow) private var dismissWindow
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        HStack(spacing: 0) {
            rail.frame(width: 210)
            Divider()
            VStack(alignment: .leading, spacing: 0) {
                ScrollView {
                    content
                        .padding(32)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .id(setup.stage)
                        .transition(.asymmetric(insertion: .move(edge: .trailing).combined(with: .opacity), removal: .opacity))
                }
                if let error = setup.error {
                    Label(error, systemImage: "exclamationmark.triangle.fill")
                        .font(.system(size: 12)).foregroundStyle(.orange)
                        .padding(.horizontal, 32).padding(.bottom, 8)
                }
                Divider()
                footer.padding(.horizontal, 24).padding(.vertical, 14)
            }
        }
        .frame(width: 780, height: 560)
        .background(alignment: .top) { BrandGlow().frame(height: 220).ignoresSafeArea() }
        .animation(.spring(duration: 0.35), value: setup.stage)
    }

    // MARK: - Rail

    private var rail: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 10) {
                Image(nsImage: Bundle.main.image(forResource: "AppIcon") ?? NSApp.applicationIconImage)
                    .resizable().frame(width: 34, height: 34)
                VStack(alignment: .leading, spacing: 0) {
                    Text("Chitragupta").font(.system(size: 14, weight: .bold))
                    Text("Setup").font(.system(size: 11)).foregroundStyle(.secondary)
                }
            }
            .padding(.bottom, 18)
            ForEach(SetupModel.Stage.allCases, id: \.self) { stage in
                HStack(spacing: 10) {
                    ZStack {
                        Circle().fill(stage.rawValue < setup.stage.rawValue ? Color.gold
                                      : stage == setup.stage ? Color.ink : Color.surface)
                        if stage.rawValue < setup.stage.rawValue {
                            Image(systemName: "checkmark").font(.system(size: 9, weight: .bold)).foregroundStyle(.white)
                        } else {
                            Text("\(stage.rawValue + 1)").font(.system(size: 10, weight: .semibold))
                                .foregroundStyle(stage == setup.stage ? .white : .secondary)
                        }
                    }
                    .frame(width: 20, height: 20)
                    Text(stage.title).font(.system(size: 13, weight: stage == setup.stage ? .semibold : .regular))
                        .foregroundStyle(stage.rawValue <= setup.stage.rawValue ? .primary : .secondary)
                }
                .padding(.vertical, 5)
            }
            Spacer()
        }
        .padding(22)
        .frame(maxHeight: .infinity, alignment: .top)
        .background(Color.primary.opacity(0.03))
    }

    // MARK: - Steps

    @ViewBuilder private var content: some View {
        switch setup.stage {
        case .welcome: welcome
        case .aboutYou: aboutYou
        case .install: install
        case .claude: claude
        case .sarvam: sarvam
        case .permissions: permissions
        case .done: done
        }
    }

    private func heading(_ title: String, _ subtitle: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.system(size: 24, weight: .bold))
            Text(subtitle).font(.system(size: 13.5)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
        .padding(.bottom, 18)
    }

    private var welcome: some View {
        VStack(alignment: .leading, spacing: 14) {
            heading("Welcome to Chitragupta",
                    "It records your meetings, transcribes them (Hindi, English and Hinglish), and keeps a ledger of decisions, actions and open questions inside each project folder, with live nudges during calls.")
            feature("lock.shield.fill", "Private by default", "Recording and transcription run on this Mac. Summaries use your own Claude account or Gemini key.")
            feature("tray.full.fill", "Your files", "Everything stays on this Mac as plain files, in a hidden folder inside each project folder.")
            feature("clock.fill", "About 15 minutes", "Setup downloads and prepares about 8 GB of speech and language models.")
            if !setup.problems.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    ForEach(setup.problems, id: \.self) { Label($0, systemImage: "xmark.octagon.fill") }
                }
                .font(.system(size: 12.5)).foregroundStyle(.red)
                .card(padding: 12, tint: .red)
            }
        }
    }

    private func feature(_ icon: String, _ title: String, _ text: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: icon).foregroundStyle(Color.gold).frame(width: 22)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.system(size: 13.5, weight: .semibold))
                Text(text).font(.system(size: 12.5)).foregroundStyle(.secondary)
            }
        }
    }

    private var aboutYou: some View {
        VStack(alignment: .leading, spacing: 18) {
            heading("About you", "Your name lets Chitragupta tell your words and commitments apart from everyone else's.")
            VStack(alignment: .leading, spacing: 6) {
                Text("Your name, and how others say it").font(.system(size: 12.5, weight: .semibold))
                TextField("e.g. Asha, Ashu", text: $setup.names).textFieldStyle(.roundedBorder).frame(maxWidth: 380)
                Text("Comma-separated. Transcription may spell it differently, so add variants.")
                    .font(.system(size: 11.5)).foregroundStyle(.secondary)
            }
            VStack(alignment: .leading, spacing: 6) {
                Text("Your first project folder").font(.system(size: 12.5, weight: .semibold))
                HStack {
                    Button(setup.projectFolder == nil ? "Choose Folder…" : "Change…") { setup.chooseProjectFolder() }
                    if let folder = setup.projectFolder {
                        Label(folder.path.replacingOccurrences(of: NSHomeDirectory(), with: "~"), systemImage: "folder.fill")
                            .font(.system(size: 12)).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                    }
                }
                Text("Meetings are recorded into a project. You can add more from the menu bar later.")
                    .font(.system(size: 11.5)).foregroundStyle(.secondary)
            }
        }
    }

    private var install: some View {
        VStack(alignment: .leading, spacing: 14) {
            heading("Installing", "Downloading Python, the libraries and the speech models, then preparing them for this Mac. Keep the Mac awake and online; you can leave this window open in the background.")
            ForEach(setup.tasks) { task in
                HStack(alignment: .top, spacing: 12) {
                    Group {
                        switch task.state {
                        case "done": Image(systemName: "checkmark.circle.fill").foregroundStyle(.green)
                        case "failed": Image(systemName: "xmark.octagon.fill").foregroundStyle(.red)
                        case "running": ProgressView().controlSize(.small)
                        default: Image(systemName: "circle").foregroundStyle(.tertiary)
                        }
                    }
                    .font(.system(size: 16)).frame(width: 20)
                    VStack(alignment: .leading, spacing: 5) {
                        Text(task.title).font(.system(size: 13.5, weight: .medium))
                        if task.state == "running", let progress = task.progress {
                            ProgressView(value: progress).tint(Color.gold).frame(maxWidth: 380)
                        }
                        if !task.detail.isEmpty {
                            Text(task.detail).font(.system(size: 11.5)).foregroundStyle(task.state == "failed" ? .red : .secondary)
                                .lineLimit(2)
                        }
                    }
                }
                .padding(.vertical, 4)
            }
        }
        .onAppear { if !setup.installDone && !setup.installing { setup.install() } }
    }

    private var aiReady: Bool {
        setup.aiChoice == "gemini" ? !setup.geminiKey.trimmingCharacters(in: .whitespaces).isEmpty : setup.claude?.loggedIn == true
    }

    private var claude: some View {
        VStack(alignment: .leading, spacing: 16) {
            heading("AI", "Chitragupta writes meeting summaries, keeps the ledger and answers your questions with an AI model. Use your Claude account (Pro or Max), or a Gemini API key that's billed per use (on Flash-Lite, under ₹1 a meeting and about ₹1 an Ask question).")
            Picker("", selection: $setup.aiChoice) {
                Text("Claude account").tag("claude")
                Text("Gemini API key").tag("gemini")
            }
            .pickerStyle(.segmented).labelsHidden().fixedSize()
            if setup.aiChoice == "gemini" {
                step("1", "Get a key", "At aistudio.google.com, sign in and click Get API key.") {
                    Button("Open AI Studio") { NSWorkspace.shared.open(URL(string: "https://aistudio.google.com/apikey")!) }
                }
                SecureField("Paste the key", text: $setup.geminiKey).textFieldStyle(.roundedBorder).frame(maxWidth: 360)
            } else if let status = setup.claude {
                if !status.found {
                    step("1", "Install Claude Code", "Opens Terminal and runs Anthropic's installer.") {
                        Button("Install in Terminal") { setup.runInTerminal("curl -fsSL https://claude.ai/install.sh | bash") }
                    }
                }
                if !status.loggedIn {
                    step(status.found ? "1" : "2", "Sign in", "Opens Terminal; follow the browser sign-in.") {
                        Button("Sign In in Terminal") { setup.runInTerminal("claude auth login") }
                    }
                } else {
                    Label("Claude is installed and signed in.", systemImage: "checkmark.seal.fill").foregroundStyle(.green)
                }
                Button("Check Again") { Swift.Task { await setup.checkClaude() } }
            } else {
                ProgressView("Checking…").controlSize(.small)
            }
        }
        .task { await setup.checkClaude() }
    }

    private func step<Action: View>(_ number: String, _ title: String, _ text: String, @ViewBuilder action: () -> Action) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text(number).font(.system(size: 12, weight: .bold)).foregroundStyle(.white)
                .frame(width: 22, height: 22).background(Circle().fill(Color.ink))
            VStack(alignment: .leading, spacing: 6) {
                Text(title).font(.system(size: 13.5, weight: .semibold))
                Text(text).font(.system(size: 12)).foregroundStyle(.secondary)
                action()
            }
        }
        .card(padding: 14)
    }

    private var sarvam: some View {
        VStack(alignment: .leading, spacing: 14) {
            heading("Sarvam (optional)", "For meetings you mark Critical, Chitragupta can use Sarvam's cloud transcription: the best Hinglish quality, with speaker labels, about ₹45 an hour. Without a key, everything stays on this Mac.")
            SecureField("Sarvam API key (from dashboard.sarvam.ai)", text: $setup.sarvamKey)
                .textFieldStyle(.roundedBorder).frame(maxWidth: 420)
            Text("Stored only in a private file on this Mac. You can add it later in Settings.")
                .font(.system(size: 11.5)).foregroundStyle(.secondary)
        }
    }

    private var permissions: some View {
        VStack(alignment: .leading, spacing: 16) {
            heading("Permissions", "macOS asks before any app can hear your microphone or other apps' audio.")
            step("1", "Microphone", "To record your side of meetings.") {
                if setup.micGranted {
                    Label("Allowed", systemImage: "checkmark.circle.fill").foregroundStyle(.green)
                } else {
                    Button("Allow Microphone") { Swift.Task { await setup.requestMicrophone() } }
                }
            }
            step("2", "Meeting audio", "To record the other participants from Zoom, Meet or Teams. macOS asks the first time you start a recording; choose Allow.") {
                EmptyView()
            }
        }
    }

    private var done: some View {
        VStack(alignment: .leading, spacing: 14) {
            heading("You're set", "Chitragupta lives in the menu bar and the Dock.")
            feature("record.circle", "Record", "Menu bar → Start Recording when a meeting begins (it also offers when Zoom, Meet or Teams starts).")
            feature("sparkles", "Ask", "Ask anything about a project's meetings, with links to the moment it was said.")
            feature("ladybug.fill", "Found a problem?", "Menu bar → Send Diagnostics makes a zip of logs (no audio or transcripts) to send back.")
        }
    }

    // MARK: - Footer

    private var footer: some View {
        HStack {
            if setup.stage != .welcome && setup.stage != .done && setup.stage != .install {
                Button("Back") { setup.stage = SetupModel.Stage(rawValue: setup.stage.rawValue - 1) ?? .welcome }
            }
            Spacer()
            switch setup.stage {
            case .welcome:
                Button("Continue") { setup.stage = .aboutYou }.buttonStyle(.borderedProminent).tint(Color.gold).keyboardShortcut(.defaultAction)
                    .disabled(!setup.problems.isEmpty)
            case .aboutYou:
                Button("Continue") {
                    Swift.Task { if await setup.saveAboutYou() { setup.stage = .install } }
                }
                .buttonStyle(.borderedProminent).tint(Color.gold).keyboardShortcut(.defaultAction)
                .disabled(setup.names.trimmingCharacters(in: .whitespaces).isEmpty || setup.projectFolder == nil)
            case .install:
                if setup.installFailed && !setup.installing {
                    Button("Try Again") { setup.install() }
                }
                Button("Continue") { setup.stage = .claude }.buttonStyle(.borderedProminent).tint(Color.gold).keyboardShortcut(.defaultAction)
                    .disabled(!setup.installDone)
            case .claude:
                Button(aiReady ? "Continue" : "Skip for Now") {
                    Swift.Task { if await setup.saveAIChoice() { setup.stage = .sarvam } }
                }
                    .buttonStyle(.borderedProminent).tint(Color.gold).keyboardShortcut(.defaultAction)
            case .sarvam:
                Button(setup.sarvamKey.isEmpty ? "Skip" : "Save and Continue") {
                    Swift.Task { if await setup.saveSarvamKey() { setup.stage = .permissions } }
                }
                .buttonStyle(.borderedProminent).tint(Color.gold).keyboardShortcut(.defaultAction)
            case .permissions:
                Button("Finish") { setup.finish() }.buttonStyle(.borderedProminent).tint(Color.gold).keyboardShortcut(.defaultAction)
            case .done:
                Button("Open Chitragupta") {
                    openWindow(id: "main")
                    dismissWindow(id: "setup")
                }
                .buttonStyle(.borderedProminent).tint(Color.gold).keyboardShortcut(.defaultAction)
            }
        }
    }
}
