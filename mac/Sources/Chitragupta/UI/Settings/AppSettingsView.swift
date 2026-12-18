import SwiftUI

/// Settings for the whole app, as a page in the main window: a section list on the left, the section on the right.
struct AppSettingsView: View {
    @ObservedObject var library: Library
    @EnvironmentObject private var calendar: CalendarWatcher
    @AppStorage("settingsSection") private var section = Section.general.rawValue
    @AppStorage("voiceProcessing") private var voiceProcessing = false

    enum Section: String, CaseIterable, Identifiable {
        case general, ai, transcription, calendar, browser, models
        var id: String { rawValue }
        var title: String {
            switch self {
            case .general: "General"
            case .ai: "AI"
            case .transcription: "Transcription"
            case .calendar: "Calendar"
            case .browser: "Browser"
            case .models: "Speech Models"
            }
        }
        var icon: String {
            switch self {
            case .general: "gearshape.fill"
            case .ai: "sparkles"
            case .transcription: "waveform"
            case .calendar: "calendar"
            case .browser: "globe"
            case .models: "cpu.fill"
            }
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            PageHeader(title: "Settings", subtitle: "Chitragupta on this Mac", icon: "gearshape.fill") { EmptyView() }
            HStack(alignment: .top, spacing: 22) {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(Section.allCases) { item in
                        Button { withAnimation(.spring(duration: 0.25)) { section = item.rawValue } } label: {
                            Label(item.title, systemImage: item.icon)
                                .font(.system(size: 13, weight: section == item.rawValue ? .semibold : .regular))
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.horizontal, 10).padding(.vertical, 7)
                                .background(RoundedRectangle(cornerRadius: 8)
                                    .fill(section == item.rawValue ? Color.gold.opacity(0.16) : .clear))
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(section == item.rawValue ? Color.primary : .secondary)
                    }
                }
                .frame(width: 180)
                ScrollView {
                    VStack(alignment: .leading, spacing: 22) {
                        if let status = library.status {
                            content(status)
                        } else {
                            ProgressView("Loading settings…").padding(40)
                        }
                    }
                    .frame(maxWidth: 640, alignment: .leading)
                    .padding(.bottom, 30)
                }
            }
            .padding(.horizontal, 28)
        }
        .onAppear {
            library.refreshStatus()
            Task { await calendar.refreshStatus() }
        }
    }

    @ViewBuilder
    private func content(_ status: EngineStatus) -> some View {
        switch Section(rawValue: section) ?? .general {
        case .general: general(status)
        case .ai: ai(status)
        case .transcription: transcription(status)
        case .calendar: calendarSection
        case .browser: browser
        case .models: models(status)
        }
    }

    // MARK: - Sections

    private func general(_ status: EngineStatus) -> some View {
        VStack(alignment: .leading, spacing: 22) {
            SettingsSection(title: "You", icon: "person.fill",
                            footer: "How meetings and the ledger refer to you, so your actions show up under Commitments.") {
                SettingsRow(title: "Your names", detail: "Comma-separated, e.g. Suhas, Suhaas", divider: false) {
                    SavedTextField(placeholder: "Your name", initial: (status.user_names ?? []).joined(separator: ", "), width: 220) {
                        library.setConfig("user_names", $0)
                    }
                }
            }
            SettingsSection(title: "Everyday", icon: "sun.max.fill") {
                SettingsRow(title: "Open at login", detail: "Starts quietly in the menu bar.") {
                    Toggle("", isOn: Binding(get: { AppModel.shared?.opensAtLogin ?? false },
                                             set: { AppModel.shared?.setOpensAtLogin($0) }))
                        .toggleStyle(.switch).labelsHidden()
                }
                SettingsRow(title: "Morning commitments", detail: "A notification with what's due, at this time (24-hour).", divider: false) {
                    SavedTextField(placeholder: "09:00", initial: status.digest_time ?? "09:00", width: 80) {
                        library.setConfig("digest_time", $0)
                    }
                }
            }
            SettingsSection(title: "Projects", icon: "folder.fill") {
                ForEach(Array(library.projects.enumerated()), id: \.element.path) { index, project in
                    SettingsRow(title: project.name, detail: project.path, divider: index < library.projects.count - 1) {
                        Button("Project Settings…") { library.selection = .projectSettings(project.path) }
                    }
                }
                if library.projects.isEmpty {
                    SettingsRow(title: "No projects yet", divider: false) { EmptyView() }
                }
            }
        }
    }

    private func ai(_ status: EngineStatus) -> some View {
        let gemini = status.ai?.provider == "gemini"
        return VStack(alignment: .leading, spacing: 22) {
            SettingsSection(title: "Summaries, ledger and Ask", icon: "sparkles",
                            footer: "Local-only projects never send anything to either.") {
                SettingsRow(title: "Use", divider: false) {
                    Picker("", selection: Binding(get: { status.ai?.provider ?? "claude" }, set: { library.setConfig("ai_provider", $0) })) {
                        Text("Claude").tag("claude")
                        Text("Gemini").tag("gemini")
                    }
                    .pickerStyle(.segmented).labelsHidden().frame(width: 200)
                }
            }
            if gemini {
                SettingsSection(title: "Gemini", icon: "diamond.fill",
                                footer: "Billed to your Google AI account per use. Flash-Lite is the cheapest and handles summaries well; pick Flash if items are missed.") {
                    KeyField(title: "API key", isSet: status.ai?.gemini_key_set ?? false,
                             getKeyURL: URL(string: "https://aistudio.google.com/apikey")) { key in
                        library.setSecret("GEMINI_API_KEY", key)
                        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { library.loadGeminiModels() }
                    }
                    SettingsRow(title: "Model", divider: false) {
                        HStack(spacing: 6) {
                            Picker("", selection: Binding(get: { status.ai?.gemini_model ?? "" }, set: { library.setConfig("gemini_model", $0) })) {
                                ForEach(modelChoices(current: status.ai?.gemini_model)) { Text($0.label).tag($0.id) }
                            }
                            .labelsHidden().frame(maxWidth: 320)
                            Button { library.loadGeminiModels() } label: { Image(systemName: "arrow.clockwise") }
                                .buttonStyle(.borderless).help("Reload the models your key can use")
                                .disabled(status.ai?.gemini_key_set != true)
                        }
                    }
                }
                .onAppear { if status.ai?.gemini_key_set == true && library.geminiModels.isEmpty { library.loadGeminiModels() } }
            } else {
                SettingsSection(title: "Claude", icon: "sparkle",
                                footer: status.claude.logged_in ? nil : "Runs on your own Claude plan. Sign in once in Terminal with: claude auth login") {
                    SettingsRow(title: "Claude Code", divider: false) {
                        HStack(spacing: 8) {
                            if status.claude.logged_in {
                                Label("Signed in", systemImage: "checkmark.seal.fill").font(.system(size: 12)).foregroundStyle(.green)
                            } else {
                                Text(status.claude.found ? "Not signed in" : "Not installed").font(.system(size: 12)).foregroundStyle(.orange)
                                Button("Copy Sign-in Command") {
                                    NSPasteboard.general.clearContents()
                                    NSPasteboard.general.setString("claude auth login", forType: .string)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    private func transcription(_ status: EngineStatus) -> some View {
        let deepgram = status.cloud_stt == "deepgram"
        return VStack(alignment: .leading, spacing: 22) {
            SettingsSection(title: "Cloud transcription", icon: "cloud.fill",
                            footer: "Used for meetings recorded in Critical mode (cloud-OK projects). Everything else is transcribed on this Mac for free.") {
                SettingsRow(title: "Service") {
                    Picker("", selection: Binding(get: { status.cloud_stt ?? "sarvam" }, set: { library.setConfig("cloud_stt", $0) })) {
                        Text("Sarvam").tag("sarvam")
                        Text("Deepgram").tag("deepgram")
                    }
                    .pickerStyle(.segmented).labelsHidden().frame(width: 200)
                }
                if deepgram {
                    KeyField(title: "Deepgram API key", detail: "Nova-3, Hindi + English", isSet: status.deepgram_key_set ?? false,
                             getKeyURL: URL(string: "https://console.deepgram.com"), divider: false) {
                        library.setSecret("DEEPGRAM_API_KEY", $0)
                    }
                } else {
                    KeyField(title: "Sarvam API key", detail: "Best for Hinglish, about ₹30 an hour", isSet: status.sarvam_key_set,
                             getKeyURL: URL(string: "https://dashboard.sarvam.ai"), divider: false) {
                        library.setSecret("SARVAM_API_KEY", $0)
                    }
                }
            }
            SettingsSection(title: "Spending", icon: "indianrupeesign.circle.fill") {
                SettingsRow(title: "Monthly budget", detail: "Critical meetings fall back to this Mac once it's reached.") {
                    SavedTextField(placeholder: "₹", initial: String(format: "%.0f", status.budget_inr), width: 90) {
                        library.setConfig("monthly_budget_inr", $0)
                    }
                }
                SettingsRow(title: "Spent this month", detail: "Sarvam, Deepgram and Gemini together.", divider: false) {
                    Text(String(format: "₹%.2f", status.spent_this_month_inr)).font(.system(size: 13, weight: .semibold)).monospacedDigit()
                }
            }
            SettingsSection(title: "Audio", icon: "mic.fill") {
                SettingsRow(title: "Keep recordings for", detail: "Days. Transcripts and ledgers are kept for good.") {
                    SavedTextField(placeholder: "30", initial: String(status.audio_retention_days), width: 70) {
                        library.setConfig("audio_retention_days", $0)
                    }
                }
                SettingsRow(title: "Leave me out while I'm muted",
                            detail: "In Meet, Teams and Zoom on the web (with the Chrome extension), your mic isn't transcribed while you're muted in the call. The audio is still kept.") {
                    Toggle("", isOn: Binding(get: { status.respect_mute ?? true },
                                             set: { library.setConfig("respect_mute", $0 ? "true" : "false") }))
                        .toggleStyle(.switch).labelsHidden()
                }
                SettingsRow(title: "Voice processing", detail: "Echo cancellation for in-person recordings only: it stops meeting-app audio from being captured. From the next recording.", divider: false) {
                    Toggle("", isOn: $voiceProcessing).toggleStyle(.switch).labelsHidden()
                }
            }
        }
    }

    private var calendarSection: some View {
        VStack(alignment: .leading, spacing: 22) {
            if calendar.status?.client == false {
                SettingsSection(title: "Google Calendar", icon: "calendar") {
                    SettingsRow(title: "Not available in this build", divider: false) { EmptyView() }
                }
            }
            ForEach(calendar.accountCalendars) { entry in
                SettingsSection(title: entry.account, icon: "person.crop.circle.fill",
                                footer: entry.error ?? "Events from the switched-on calendars show in Calendar and can prompt \u{201C}Record?\u{201D}.") {
                    ForEach(Array(entry.calendars.enumerated()), id: \.element.id) { index, item in
                        SettingsRow(title: item.name, detail: item.primary ? "Your calendar" : nil, divider: true) {
                            HStack(spacing: 10) {
                                Circle().fill(Color(hex: item.color) ?? .gold).frame(width: 10, height: 10)
                                Toggle("", isOn: Binding(get: { item.enabled },
                                                         set: { calendar.setCalendar(item.id, enabled: $0, in: entry.account) }))
                                    .toggleStyle(.switch).labelsHidden()
                            }
                        }
                    }
                    SettingsRow(title: entry.error == nil ? "Account" : "Needs reconnecting", divider: false) {
                        HStack(spacing: 8) {
                            if entry.error != nil {
                                Button("Reconnect") { calendar.connect() }.buttonStyle(.borderedProminent).tint(.gold)
                            }
                            Button("Remove", role: .destructive) { calendar.disconnect(account: entry.account) }
                        }
                    }
                }
            }
            if calendar.status?.client != false {
                SettingsSection(title: calendar.accountCalendars.isEmpty ? "Google Calendar" : "More accounts", icon: "plus.circle.fill",
                                footer: "Read-only. Add each Google account you meet from (work, personal); choose which calendars count. When a meeting with a Meet link starts, Chitragupta asks whether to record it.") {
                    SettingsRow(title: calendar.accountCalendars.isEmpty ? "Not connected" : "Add another Google account",
                                detail: calendar.lastError, divider: false) {
                        HStack(spacing: 8) {
                            if calendar.connecting { ProgressView().controlSize(.small) }
                            Button(calendar.connecting ? "Waiting for Google…" : "Add Google Account…") { calendar.connect() }
                                .buttonStyle(.borderedProminent).tint(.gold).disabled(calendar.connecting)
                        }
                    }
                }
            }
        }
        .task { await calendar.loadCalendars() }
    }

    private var browser: some View {
        let connected = AppModel.shared?.browserBridge.extensionActive ?? false
        return VStack(alignment: .leading, spacing: 22) {
            SettingsSection(title: "Chrome extension", icon: "puzzlepiece.extension.fill",
                            footer: "Offers to record when you join a Meet, Teams or Zoom call (pick the project right there), and notes who's speaking so transcripts get names. It talks only to this Mac. Turn either part off from its icon in Chrome.") {
                SettingsRow(title: connected ? "Connected" : "Not connected yet",
                            detail: connected ? "The extension has talked to Chitragupta this week." : "Install it once in Chrome, in three steps.",
                            divider: !connected) {
                    Image(systemName: connected ? "checkmark.seal.fill" : "circle.dashed")
                        .foregroundStyle(connected ? .green : .secondary)
                }
                if !connected {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("1. Click Install below: Chrome opens its Extensions page and Finder shows the extension folder.")
                        Text("2. In Chrome, turn on **Developer mode** (top right), then click **Load unpacked**.")
                        Text("3. Choose the **chrome-extension** folder Finder showed. Pin Chitragupta to the toolbar.")
                    }
                    .font(.system(size: 12.5)).padding(14)
                }
                SettingsRow(title: connected ? "Reinstall or update" : "Install", divider: false) {
                    Button(connected ? "Show Extension Folder" : "Install in Chrome…") { installExtension() }
                        .buttonStyle(.borderedProminent).tint(.gold)
                }
            }
        }
    }

    private func installExtension() {
        guard let bridge = AppModel.shared?.browserBridge else { return }
        bridge.installExtension()
        Task { _ = try? await library.engine.run(["install-probe-host"]) }
        NSWorkspace.shared.activateFileViewerSelecting([bridge.extensionFolder])
        let chrome = URL(fileURLWithPath: "/Applications/Google Chrome.app")
        if FileManager.default.fileExists(atPath: chrome.path), let page = URL(string: "chrome://extensions") {
            NSWorkspace.shared.open([page], withApplicationAt: chrome, configuration: NSWorkspace.OpenConfiguration())
        }
    }

    private func models(_ status: EngineStatus) -> some View {
        SettingsSection(title: "On-device speech models", icon: "cpu.fill") {
            SettingsRow(title: "After-meeting transcription", detail: status.apex_model_path) { EmptyView() }
            SettingsRow(title: "Live captions", detail: status.live_model_path) { EmptyView() }
            SettingsRow(title: "Something missing or broken?", detail: "Reinstalls only what's missing.", divider: false) {
                Button("Repair…") { AppModel.shared?.repairModels() }
            }
        }
    }

    /// The models the key can use; the saved one stays listed even before the list loads.
    private func modelChoices(current: String?) -> [GeminiModel] {
        let models = library.geminiModels
        guard let current, !models.contains(where: { $0.id == current }) else { return models }
        return [GeminiModel(id: current, name: current, price: nil)] + models
    }
}
