import MarkdownUI
import SwiftUI

struct MeetingDetailView: View {
    @Environment(\.workerProblem) private var workerProblem
    let meeting: MeetingRecord
    @ObservedObject var library: Library
    @StateObject private var player = MeetingPlayer()
    @State private var lines: [TranscriptLine] = []
    @State private var summary: [(level: Int, text: String)] = []
    @State private var search = ""
    @State private var editing = false
    @State private var highlighted: Int?
    @State private var brief: String?
    @State private var briefOpen = false

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    header
                    VStack(alignment: .leading, spacing: 22) {
                        if meeting.isProcessing { processingCard.appearIn(1) }
                        if !meeting.warnings.isEmpty { warnings.appearIn(1) }
                        if !summary.isEmpty { summarySection.appearIn(2) }
                        if meeting.awaitingReview {
                            ProposalReview(meeting: meeting, library: library) { jump(to: $0) }.appearIn(3)
                        }
                        if !fromThisMeeting.isEmpty { ledgerSection.appearIn(3) }
                        if let brief { briefSection(brief).appearIn(4) }
                        transcriptSection.appearIn(5)
                    }
                    .padding(.horizontal, 28).padding(.bottom, 80)
                }
                .frame(maxWidth: 900, alignment: .leading)
                .frame(maxWidth: .infinity)
            }
            .onChange(of: library.pendingJump?.seconds) { scrollToJump(proxy) }
            .task(id: meeting.isProcessing) {
                // While it transcribes, refresh progress and the partial transcript every few seconds.
                while meeting.isProcessing && !Task.isCancelled {
                    try? await Task.sleep(for: .seconds(4))
                    library.reload()
                    load()
                }
            }
            .onAppear {
                load()
                scrollToJump(proxy)
            }
        }
        .overlay(alignment: .bottom) { if player.isPlaying { playerBar.transition(.move(edge: .bottom).combined(with: .opacity)) } }
        .animation(.spring(duration: 0.35), value: player.isPlaying)
        .sheet(isPresented: $editing) {
            EditMeetingSheet(meeting: meeting) { title, description in
                library.edit(meeting, title: title, description: description)
            }
        }
        .onDisappear { player.pause() }
    }

    // MARK: - Header

    private var header: some View {
        VStack(alignment: .leading, spacing: 12) {
            PageHeader(title: meeting.title, subtitle: meeting.description, icon: ModeStyle.icon(meeting.mode)) {
                HStack(spacing: 8) {
                    Button { editing = true } label: { Label("Edit", systemImage: "pencil") }
                        .buttonStyle(.glass)
                    Menu {
                        Button("Transcribe Again…") { confirmRequeue(ledgerOnly: false) }
                            .disabled(!meeting.hasAudio)
                        Button("Redo Summary and Ledger…") { confirmRequeue(ledgerOnly: true) }
                        Divider()
                        Button("Hold Ledger Items for Review…") { confirmHold() }
                            .disabled(meeting.awaitingReview)
                        Divider()
                        Button("Show in Finder") { NSWorkspace.shared.open(meeting.folder) }
                        Divider()
                        Button("Delete Meeting…", role: .destructive) { confirmDelete() }
                            .disabled(meeting.status == "recording" || meeting.status == "processing")
                    } label: { Label("Process", systemImage: "ellipsis.circle") }
                    .menuStyle(.button)
                    .buttonStyle(.glass)
                    .disabled(meeting.status == "recording")
                    .fixedSize()
                }
            }
            .padding(.horizontal, -28)
            HStack(spacing: 6) {
                ForEach(Array(facts.enumerated()), id: \.offset) { _, fact in Pill(text: fact.text, icon: fact.icon, tint: fact.tint) }
            }
            if !meeting.attendees.isEmpty {
                HStack(spacing: 6) {
                    HStack(spacing: -6) {
                        ForEach(meeting.attendees.prefix(6), id: \.self) { name in
                            PersonAvatar(name: name, size: 24)
                                .overlay(Circle().strokeBorder(Color(nsColor: .windowBackgroundColor), lineWidth: 2))
                        }
                    }
                    Text(meeting.attendees.joined(separator: ", ")).font(.system(size: 12.5)).foregroundStyle(.secondary)
                }
            }
        }
        .padding(.horizontal, 28).padding(.bottom, 22)
    }

    private var facts: [(text: String, icon: String, tint: Color)] {
        var out: [(String, String, Color)] = []
        if let date = meeting.startedAt { out.append((date.formatted(.dateTime.weekday(.abbreviated).day().month(.abbreviated).hour().minute()), "calendar", .secondary)) }
        out.append((Format.duration(meeting.duration), "clock", .secondary))
        out.append((meeting.mode.capitalized, ModeStyle.icon(meeting.mode), ModeStyle.color(meeting.mode)))
        if !meeting.engine.isEmpty { out.append((meeting.engine, "waveform.badge.mic", .secondary)) }
        if meeting.costINR > 0 { out.append((String(format: "₹%.2f", meeting.costINR), "indianrupeesign", .secondary)) }
        if !meeting.hasAudio { out.append(("Audio not kept", "speaker.slash", .secondary)) }
        if meeting.status != "transcribed" { out.append((meeting.status.capitalized, "hourglass", .orange)) }
        return out
    }

    private var processingCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 10) {
                ThinkingAvatar(active: !blocked, size: 26)
                VStack(alignment: .leading, spacing: 2) {
                    Text(blocked ? "Waiting: \(workerProblem?.title.lowercased() ?? "")"
                         : meeting.status == "recorded" ? "Waiting to transcribe…" : "Transcribing on this Mac")
                        .font(.system(size: 13.5, weight: .semibold))
                    Text(blocked ? "It starts by itself once that's fixed: see the banner above." : progressText)
                        .font(.system(size: 12)).foregroundStyle(.secondary)
                        .contentTransition(.numericText())
                }
                Spacer()
                if let progress = meeting.progress {
                    Text("\(Int(progress * 100))%").font(.system(size: 20, weight: .bold).monospacedDigit())
                        .foregroundStyle(Color.gold)
                        .contentTransition(.numericText(value: progress))
                }
            }
            if let progress = meeting.progress {
                ProgressView(value: progress).tint(Color.gold).animation(.easeInOut, value: progress)
            }
            if !blocked {
                Text("Lines appear below as they're transcribed. The summary and ledger follow when it finishes.")
                    .font(.system(size: 11.5)).foregroundStyle(.secondary)
            }
        }
        .card(padding: 14, tint: blocked ? .orange : .gold)
    }

    /// Waiting for a worker that can't run (see WorkerProblemBanner).
    private var blocked: Bool { meeting.status == "recorded" && workerProblem != nil }

    private var progressText: String {
        guard let eta = meeting.progressETA, eta >= 0 else { return "Working out how long this will take…" }
        let minutes = Int((eta / 60).rounded(.up))
        return minutes <= 1 ? "Less than a minute left" : "About \(minutes) min left"
    }

    private var playerBar: some View {
        HStack(spacing: 12) {
            ThinkingAvatar(active: true, size: 22)
            Text("Playing \(meeting.title)").font(.system(size: 12.5, weight: .medium)).lineLimit(1)
            Button { player.pause() } label: { Image(systemName: "pause.fill") }
                .buttonStyle(.glass)
        }
        .padding(.leading, 12).padding(.trailing, 6).padding(.vertical, 6)
        .background(Capsule().fill(Color(nsColor: .controlBackgroundColor)))
        .overlay(Capsule().strokeBorder(Color.gold.opacity(0.35)))
        .shadow(color: .black.opacity(0.25), radius: 14, y: 6)
        .padding(.bottom, 20)
    }

    private func confirmHold() {
        let alert = NSAlert()
        alert.messageText = "Hold this meeting's ledger items for your review?"
        alert.informativeText = "Items already added from this meeting are taken out of the ledger and listed here, "
            + "so you can choose which go back in. Nothing is re-run."
        alert.addButton(withTitle: "Hold for Review")
        alert.addButton(withTitle: "Cancel")
        if alert.runModal() == .alertFirstButtonReturn { library.holdForReview(meeting) }
    }

    /// Asks first: deleting withdraws what this meeting put in the ledger and moves its folder to the Trash.
    private func confirmDelete() {
        let items = (library.ledgers[meeting.projectPath]?.entries ?? []).filter { $0.meeting == meeting.name }.count
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = "Delete \u{201C}\(meeting.title)\u{201D}?"
        alert.informativeText = [
            "Its recording, transcript and summary go to the Trash.",
            items > 0 ? "The \(items) ledger item\(items == 1 ? "" : "s") it added are removed, along with any status changes it made to other items, and commitments from it disappear." : "It added nothing to the ledger.",
            "Names and terms learned only from this meeting are forgotten.",
        ].joined(separator: " ")
        alert.addButton(withTitle: "Delete Meeting")
        alert.addButton(withTitle: "Cancel")
        alert.buttons.first?.hasDestructiveAction = true
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        library.deleteMeeting(meeting)
    }

    /// Asks first: re-processing replaces this meeting's transcript/summary and its ledger entries.
    private func confirmRequeue(ledgerOnly: Bool) {
        let alert = NSAlert()
        alert.messageText = ledgerOnly ? "Redo the summary and ledger for this meeting?" : "Transcribe this meeting again?"
        var info = ledgerOnly
            ? "The transcript stays. The summary is rewritten, and this meeting's ledger entries are replaced."
            : "The transcript, summary and this meeting's ledger entries are all redone from the audio."
        info += " Changes you made to those entries (text, owner, due date, done) start over."
        if !ledgerOnly && meeting.engine.contains("sarvam") {
            info += " Critical meetings use Sarvam again, which costs about ₹45 per hour."
        }
        if meeting.status == "processing" {
            info += "\n\nIt shows as processing right now. Use this only if it seems stuck."
        }
        alert.informativeText = info
        alert.addButton(withTitle: ledgerOnly ? "Redo" : "Transcribe Again")
        alert.addButton(withTitle: "Cancel")
        if alert.runModal() == .alertFirstButtonReturn {
            library.requeue(meeting, ledgerOnly: ledgerOnly)
        }
    }

    private var warnings: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(meeting.warnings, id: \.self) { warning in
                Label(warning, systemImage: "exclamationmark.triangle.fill").font(.system(size: 12.5))
            }
        }
        .foregroundStyle(.orange)
        .card(padding: 12, tint: .orange)
    }

    private var summarySection: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionHeader(title: "Summary", icon: "text.alignleft")
            VStack(alignment: .leading, spacing: 10) {
                ForEach(Array(summary.enumerated()), id: \.offset) { _, bullet in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Circle().fill(bullet.level == 0 ? Color.gold : Color.gold.opacity(0.45))
                            .frame(width: bullet.level == 0 ? 5 : 4, height: bullet.level == 0 ? 5 : 4).offset(y: -2)
                        Text((try? AttributedString(markdown: bullet.text)) ?? AttributedString(bullet.text))
                            .font(.system(size: 13.5))
                            .lineSpacing(3)
                            .textSelection(.enabled)
                    }
                    .padding(.leading, CGFloat(bullet.level) * 22)
                }
            }
            .card()
        }
    }

    private func briefSection(_ text: String) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Button { withAnimation(.spring(duration: 0.3)) { briefOpen.toggle() } } label: {
                HStack {
                    SectionHeader(title: "Brief prepared before the meeting", icon: "doc.text.magnifyingglass")
                    Image(systemName: "chevron.right").rotationEffect(.degrees(briefOpen ? 90 : 0)).foregroundStyle(.secondary)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            if briefOpen {
                Markdown(text).markdownTheme(.copilot).card().transition(.opacity.combined(with: .move(edge: .top)))
            }
        }
    }

    private var fromThisMeeting: [LedgerState.Entry] {
        (library.ledgers[meeting.projectPath]?.entries ?? []).filter { $0.meeting == meeting.name }
    }

    private var ledgerSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionHeader(title: "From this meeting", icon: "list.bullet.rectangle.fill", count: fromThisMeeting.count)
            VStack(spacing: 0) {
                ForEach(Array(fromThisMeeting.enumerated()), id: \.element.id) { index, entry in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        EntryBadge(id: entry.id, type: entry.type)
                        Text(entry.statement)
                            .font(.system(size: 13))
                            .strikethrough(!entry.isOpen, color: .secondary)
                            .foregroundStyle(entry.isOpen ? .primary : .secondary)
                            .textSelection(.enabled)
                        Spacer(minLength: 8)
                        Button { jump(to: entry.timestamp) } label: { Pill(text: entry.timestamp, icon: "play.fill", tint: .gold) }
                            .buttonStyle(.plain)
                            .help("Jump to this moment in the transcript")
                    }
                    .padding(.horizontal, 14).padding(.vertical, 10)
                    .hoverLift()
                    if index < fromThisMeeting.count - 1 { Divider().padding(.leading, 14) }
                }
            }
            .card(padding: 4)
        }
    }

    private var transcriptSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                SectionHeader(title: "Transcript", icon: "text.bubble.fill", count: lines.filter { $0.kind == .speech }.count)
                SearchField(prompt: "Search transcript", text: $search).frame(width: 240)
            }
            if let error = player.errorMessage {
                Label(error, systemImage: "speaker.slash").font(.caption).foregroundStyle(.orange)
            }
            LazyVStack(alignment: .leading, spacing: 2) {
                let shown = filteredLines
                ForEach(Array(shown.enumerated()), id: \.element.id) { index, line in
                    TranscriptRow(line: line, canPlay: meeting.hasAudio, highlighted: highlighted == line.id,
                                  showSpeaker: index == 0 || shown[index - 1].speaker != line.speaker || shown[index - 1].kind != .speech) {
                        if let seconds = line.seconds { player.play(meeting, at: seconds) }
                    }
                    .id(line.id)
                }
            }
        }
    }

    private var filteredLines: [TranscriptLine] {
        let query = search.trimmingCharacters(in: .whitespaces)
        guard !query.isEmpty else { return lines }
        return lines.filter { $0.text.localizedCaseInsensitiveContains(query) || $0.speaker.localizedCaseInsensitiveContains(query) }
    }

    private func load() {
        let finished = try? String(contentsOf: meeting.transcriptURL, encoding: .utf8)
        let partial = meeting.isProcessing ? try? String(contentsOf: meeting.partialTranscriptURL, encoding: .utf8) : nil
        let transcript = partial ?? finished ?? ""
        lines = TranscriptLine.parse(transcript)
        brief = try? String(contentsOf: meeting.folder.appendingPathComponent("brief.md"), encoding: .utf8)
        let summaryText = (try? String(contentsOf: meeting.summaryURL, encoding: .utf8)) ?? ""
        // "- " bullets; indented ones ("  - ") are sub-points.
        summary = summaryText.components(separatedBy: "\n").compactMap { raw in
            let indent = raw.prefix { $0 == " " || $0 == "\t" }.count
            let line = raw.trimmingCharacters(in: .whitespaces)
            guard line.hasPrefix("- ") || line.hasPrefix("* ") else { return nil }
            return (indent >= 2 ? 1 : 0, String(line.dropFirst(2)))
        }
    }

    private func jump(to timestamp: String) {
        if let seconds = TranscriptLine.seconds(timestamp) { library.pendingJump = (meeting.id, seconds) }
    }

    private func scrollToJump(_ proxy: ScrollViewProxy) {
        guard let jump = library.pendingJump, jump.meetingID == meeting.id else { return }
        search = ""
        let target = lines.last { ($0.seconds ?? -1) <= jump.seconds } ?? lines.first
        if let target {
            highlighted = target.id
            withAnimation { proxy.scrollTo(target.id, anchor: .center) }
        }
        library.pendingJump = nil
    }
}

struct TranscriptRow: View {
    let line: TranscriptLine
    let canPlay: Bool
    let highlighted: Bool
    var showSpeaker = true
    let play: () -> Void
    @State private var hovering = false

    var body: some View {
        switch line.kind {
        case .note:
            Text(line.text).font(.callout).italic().foregroundStyle(.secondary).padding(.vertical, 6)
        case .unclear, .speech:
            HStack(alignment: .top, spacing: 12) {
                Group {
                    if showSpeaker && line.kind == .speech { PersonAvatar(name: line.speaker, size: 26) } else { Color.clear }
                }
                .frame(width: 26)
                VStack(alignment: .leading, spacing: 3) {
                    if showSpeaker && line.kind == .speech {
                        HStack(spacing: 8) {
                            Text(line.speaker).font(.system(size: 12.5, weight: .semibold))
                                .foregroundStyle(PersonAvatar.color(for: line.speaker))
                            stamp
                        }
                    }
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        if line.kind == .unclear {
                            Label(line.text, systemImage: "waveform.badge.exclamationmark").italic().foregroundStyle(.orange)
                        } else {
                            Text(line.text).font(.system(size: 13.5)).lineSpacing(2.5).textSelection(.enabled)
                        }
                        Spacer(minLength: 4)
                        if !showSpeaker || line.kind == .unclear { stamp.opacity(hovering ? 1 : 0) }
                    }
                }
            }
            .padding(.horizontal, 10).padding(.vertical, showSpeaker ? 7 : 3)
            .background(RoundedRectangle(cornerRadius: 10, style: .continuous)
                .fill(highlighted ? Color.gold.opacity(0.16) : (hovering ? Color.primary.opacity(0.035) : .clear)))
            .overlay(alignment: .leading) {
                if highlighted { Capsule().fill(Color.gold).frame(width: 3).padding(.vertical, 6) }
            }
            .onHover { hovering = $0 }
            .animation(.easeOut(duration: 0.12), value: hovering)
            .animation(.spring(duration: 0.4), value: highlighted)
        }
    }

    private var stamp: some View {
        Button(action: play) {
            HStack(spacing: 3) {
                Image(systemName: "play.fill").font(.system(size: 8))
                Text(line.stamp).font(.system(size: 11, weight: .medium).monospacedDigit())
            }
            .foregroundStyle(canPlay ? Color.gold : .secondary)
        }
        .buttonStyle(.plain)
        .disabled(!canPlay || line.seconds == nil)
        .help(canPlay ? "Play from here" : "Audio not kept")
    }
}

struct EditMeetingSheet: View {
    let meeting: MeetingRecord
    let save: (String, String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var title = ""
    @State private var description = ""

    var body: some View {
        Form {
            TextField("Title", text: $title)
            TextField("Description", text: $description, axis: .vertical).lineLimit(2...4)
        }
        .padding(20)
        .frame(width: 440)
        .onAppear {
            title = meeting.title
            description = meeting.description
        }
        .toolbar {
            ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            ToolbarItem(placement: .confirmationAction) {
                Button("Save") {
                    save(title, description)
                    dismiss()
                }
                .disabled(title.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
    }
}
