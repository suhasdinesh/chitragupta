import SwiftUI

/// Your Google Calendar, a week at a time: every event (declined ones faded), its project, and for past meetings
/// the recording. Click an event for details, Join, Record, or to change its project.
struct CalendarView: View {
    @ObservedObject var library: Library
    @EnvironmentObject private var calendar: CalendarWatcher
    @State private var weekStart = CalendarView.monday(of: Date())
    @State private var selected: CalendarEvent?

    static let hourHeight: CGFloat = 54
    static let gutter: CGFloat = 52

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            PageHeader(title: "Calendar", subtitle: calendar.status?.account, icon: "calendar") {
                HStack(spacing: 8) {
                    if calendar.weekLoading { ProgressView().controlSize(.small) }
                    Button { shift(-7) } label: { Image(systemName: "chevron.left") }.buttonStyle(.glass)
                        .help("Previous week")
                    Button("Today") { weekStart = Self.monday(of: Date()); reload() }.buttonStyle(.glass)
                    Button { shift(7) } label: { Image(systemName: "chevron.right") }.buttonStyle(.glass)
                        .help("Next week")
                }
            }
            if calendar.status?.connected != true {
                EmptyState(title: "Connect Google Calendar",
                           message: "See your week here, and get a one-click \u{201C}Record?\u{201D} when a meeting with a Meet link starts. Settings → Google Calendar.",
                           icon: "calendar.badge.plus")
            } else {
                Text(weekLabel).font(.system(size: 13, weight: .semibold)).foregroundStyle(.secondary)
                    .padding(.horizontal, 28).padding(.bottom, 8)
                if let error = calendar.lastError {
                    Label(error, systemImage: "exclamationmark.triangle.fill").font(.callout).foregroundStyle(.orange)
                        .padding(.horizontal, 28).padding(.bottom, 8)
                }
                week.frame(maxHeight: .infinity, alignment: .top)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .task { await calendar.refreshStatus(); reload() }
        .sheet(item: $selected) { event in
            EventDetail(event: event, projects: library.projects, recording: recording(for: event)) { meeting in
                selected = nil
                library.selection = .meeting(meeting.id)
            }
        }
    }

    // MARK: - Week grid

    private var days: [Date] { (0..<7).compactMap { Calendar.current.date(byAdding: .day, value: $0, to: weekStart) } }

    private var week: some View {
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                Color.clear.frame(width: Self.gutter, height: 1)
                ForEach(days, id: \.self) { day in dayHeader(day).frame(maxWidth: .infinity) }
            }
            .fixedSize(horizontal: false, vertical: true)
            .padding(.bottom, 6)
            let allDay = days.map { day in events(on: day).filter(\.all_day) }
            if allDay.contains(where: { !$0.isEmpty }) {
                HStack(alignment: .top, spacing: 0) {
                    Text("all-day").font(.system(size: 10)).foregroundStyle(.tertiary).frame(width: Self.gutter)
                    ForEach(Array(allDay.enumerated()), id: \.offset) { _, list in
                        VStack(spacing: 2) {
                            ForEach(list) { event in
                                Button { selected = event } label: {
                                    Text(event.title).font(.system(size: 11, weight: .medium)).lineLimit(1)
                                        .frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 6).padding(.vertical, 3)
                                        .background(RoundedRectangle(cornerRadius: 5).fill(Color.gold.opacity(0.18)))
                                }
                                .buttonStyle(.plain)
                            }
                        }
                        .padding(.horizontal, 2).frame(maxWidth: .infinity)
                    }
                }
                .padding(.bottom, 6)
            }
            Divider()
            ScrollViewReader { proxy in
                ScrollView {
                    ZStack(alignment: .topLeading) {
                        hourLines
                        HStack(alignment: .top, spacing: 0) {
                            Color.clear.frame(width: Self.gutter)
                            ForEach(days, id: \.self) { day in
                                DayColumn(day: day, events: events(on: day).filter { !$0.all_day },
                                          recorded: { recording(for: $0) != nil }) { selected = $0 }
                                    .frame(maxWidth: .infinity)
                            }
                        }
                    }
                    .frame(height: Self.hourHeight * 24)
                    .padding(.horizontal, 12)
                }
                .frame(maxHeight: .infinity)
                .onAppear { proxy.scrollTo(scrollHour, anchor: .top) }
                .onChange(of: weekStart) { proxy.scrollTo(scrollHour, anchor: .top) }
            }
        }
        .padding(.horizontal, 16).padding(.bottom, 12)
    }

    private var scrollHour: Int {
        let isThisWeek = days.contains { Calendar.current.isDateInToday($0) }
        let hour = Calendar.current.component(.hour, from: Date())
        return isThisWeek ? max(0, hour - 2) : 8
    }

    private var hourLines: some View {
        VStack(spacing: 0) {
            ForEach(0..<24, id: \.self) { hour in
                HStack(alignment: .top, spacing: 6) {
                    Text(hour == 0 ? "" : Self.hourLabel(hour)).font(.system(size: 10, weight: .medium)).foregroundStyle(.tertiary)
                        .frame(width: Self.gutter - 6, alignment: .trailing).offset(y: -6)
                    Rectangle().fill(Color.primary.opacity(0.07)).frame(height: 1)
                }
                .frame(height: Self.hourHeight, alignment: .top)
                .id(hour)
            }
        }
    }

    private func dayHeader(_ day: Date) -> some View {
        let today = Calendar.current.isDateInToday(day)
        return VStack(spacing: 3) {
            Text(day.formatted(.dateTime.weekday(.abbreviated))).font(.system(size: 10.5, weight: .semibold))
                .foregroundStyle(today ? Color.gold : .secondary).textCase(.uppercase)
            Text(day.formatted(.dateTime.day())).font(.system(size: 17, weight: today ? .bold : .medium))
                .foregroundStyle(today ? Color.black : .primary)
                .frame(width: 30, height: 30)
                .background(Circle().fill(today ? Color.gold : .clear))
        }
    }

    // MARK: - Data

    private func events(on day: Date) -> [CalendarEvent] {
        calendar.weekEvents.filter { event in
            guard let start = event.startDate else { return false }
            if event.all_day {
                let end = event.endDate ?? start
                return start <= day && day < end
            }
            return Calendar.current.isDate(start, inSameDayAs: day)
        }
    }

    /// The meeting recorded from this event, if any.
    private func recording(for event: CalendarEvent) -> MeetingRecord? {
        library.meetings.values.flatMap { $0 }.first { $0.calendarEventID == event.id }
    }

    private var weekLabel: String {
        let end = Calendar.current.date(byAdding: .day, value: 6, to: weekStart) ?? weekStart
        return "\(weekStart.formatted(.dateTime.day().month(.abbreviated))) – \(end.formatted(.dateTime.day().month(.abbreviated).year()))"
    }

    private func shift(_ days: Int) {
        weekStart = Calendar.current.date(byAdding: .day, value: days, to: weekStart) ?? weekStart
        reload()
    }

    private func reload() {
        let start = weekStart
        Task { await calendar.loadWeek(starting: start) }
    }

    static func monday(of date: Date) -> Date {
        var cal = Calendar.current
        cal.firstWeekday = 2
        return cal.dateInterval(of: .weekOfYear, for: date)?.start ?? cal.startOfDay(for: date)
    }

    static func hourLabel(_ hour: Int) -> String {
        let date = Calendar.current.date(bySettingHour: hour, minute: 0, second: 0, of: Date()) ?? Date()
        return date.formatted(.dateTime.hour())
    }
}

/// One day's timed events, laid out in side-by-side lanes where they overlap, with a "now" line today.
private struct DayColumn: View {
    let day: Date
    let events: [CalendarEvent]
    let recorded: (CalendarEvent) -> Bool
    let open: (CalendarEvent) -> Void

    var body: some View {
        GeometryReader { geo in
            let laid = lanes()
            ZStack(alignment: .topLeading) {
                Rectangle().fill(Calendar.current.isDateInToday(day) ? Color.gold.opacity(0.035) : .clear)
                ForEach(laid, id: \.event.id) { item in
                    let width = (geo.size.width - 4) / CGFloat(item.count)
                    EventBlock(event: item.event, recorded: recorded(item.event))
                        .frame(width: max(width - 2, 10), height: max(height(item.event), 18))
                        .offset(x: 2 + width * CGFloat(item.lane), y: y(item.event.startDate))
                        .onTapGesture { open(item.event) }
                }
                if Calendar.current.isDateInToday(day) {
                    TimelineView(.periodic(from: .now, by: 60)) { context in
                        HStack(spacing: 0) {
                            Circle().fill(Color.red).frame(width: 7, height: 7)
                            Rectangle().fill(Color.red).frame(height: 1.5)
                        }
                        .offset(x: -3, y: y(context.date) - 3.5)
                    }
                }
            }
            .overlay(alignment: .leading) { Rectangle().fill(Color.primary.opacity(0.06)).frame(width: 1) }
        }
    }

    private func y(_ date: Date?) -> CGFloat {
        guard let date else { return 0 }
        let parts = Calendar.current.dateComponents([.hour, .minute], from: date)
        return CGFloat(parts.hour ?? 0) * CalendarView.hourHeight + CGFloat(parts.minute ?? 0) / 60 * CalendarView.hourHeight
    }

    private func height(_ event: CalendarEvent) -> CGFloat {
        guard let start = event.startDate, let end = event.endDate else { return CalendarView.hourHeight / 2 }
        let endOfDay = Calendar.current.date(byAdding: .day, value: 1, to: Calendar.current.startOfDay(for: day)) ?? end
        return CGFloat(min(end, endOfDay).timeIntervalSince(start) / 3600) * CalendarView.hourHeight
    }

    /// Greedy lanes: each event takes the first lane free at its start; a cluster of overlapping events shares
    /// the column width equally.
    private func lanes() -> [(event: CalendarEvent, lane: Int, count: Int)] {
        let sorted = events.sorted { ($0.startDate ?? .distantPast) < ($1.startDate ?? .distantPast) }
        var result: [(event: CalendarEvent, lane: Int, count: Int)] = []
        var cluster: [(event: CalendarEvent, lane: Int)] = []
        var laneEnds: [Date] = []
        var clusterEnd = Date.distantPast
        func flush() {
            let count = max(1, laneEnds.count)
            result += cluster.map { ($0.event, $0.lane, count) }
            cluster = []
            laneEnds = []
        }
        for event in sorted {
            let start = event.startDate ?? .distantPast
            let end = event.endDate ?? start
            if start >= clusterEnd { flush() }
            if let free = laneEnds.firstIndex(where: { $0 <= start }) {
                laneEnds[free] = end
                cluster.append((event, free))
            } else {
                laneEnds.append(end)
                cluster.append((event, laneEnds.count - 1))
            }
            clusterEnd = max(clusterEnd, end)
        }
        flush()
        return result
    }
}

private struct EventBlock: View {
    let event: CalendarEvent
    let recorded: Bool

    var body: some View {
        let tint: Color = Color(hex: event.color) ?? (event.project != nil ? .gold : .indigo)
        let past = (event.endDate ?? .distantFuture) < Date()
        VStack(alignment: .leading, spacing: 1) {
            HStack(spacing: 4) {
                if recorded { Image(systemName: "waveform").font(.system(size: 8, weight: .bold)).foregroundStyle(.red) }
                else if event.meet_code != nil { Image(systemName: "video.fill").font(.system(size: 7.5)).foregroundStyle(tint) }
                Text(event.title).font(.system(size: 11, weight: .semibold)).lineLimit(2)
            }
            Text(event.startDate?.formatted(date: .omitted, time: .shortened) ?? "")
                .font(.system(size: 9.5)).foregroundStyle(.secondary).lineLimit(1)
        }
        .padding(.horizontal, 5).padding(.vertical, 3)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: 6, style: .continuous).fill(tint.opacity(event.declined ? 0.06 : 0.20)))
        .overlay(alignment: .leading) { RoundedRectangle(cornerRadius: 2).fill(tint).frame(width: 3).padding(.vertical, 2) }
        .overlay(RoundedRectangle(cornerRadius: 6, style: .continuous)
            .strokeBorder(tint.opacity(event.declined ? 0.4 : 0), style: StrokeStyle(lineWidth: 1, dash: [3, 2])))
        .opacity(event.declined ? 0.55 : past ? 0.7 : 1)
        .strikethrough(event.declined)
        .contentShape(Rectangle())
        .help(event.title)
    }
}

/// An event's details: time, Join, attendees, agenda, its project, and Record or the recording.
private struct EventDetail: View {
    let event: CalendarEvent
    let projects: [Project]
    let recording: MeetingRecord?
    let openRecording: (MeetingRecord) -> Void
    @EnvironmentObject private var calendar: CalendarWatcher
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(event.title).font(.system(size: 17, weight: .semibold)).textSelection(.enabled)
                    Text(timeText).font(.system(size: 12.5)).foregroundStyle(.secondary)
                    if let name = event.calendar_name {
                        Label(event.account.map { "\(name) · \($0)" } ?? name, systemImage: "calendar")
                            .font(.system(size: 11.5)).foregroundStyle(.secondary)
                    }
                    if event.declined { Pill(text: "You declined", icon: "xmark.circle", tint: .secondary) }
                }
                Spacer()
                Button { dismiss() } label: { Image(systemName: "xmark.circle.fill").font(.system(size: 18)).foregroundStyle(.tertiary) }
                    .buttonStyle(.plain).keyboardShortcut(.cancelAction)
            }
            HStack(spacing: 8) {
                if let url = event.meet_url.flatMap(URL.init(string:)) {
                    Button { NSWorkspace.shared.open(url) } label: { Label("Join Meet", systemImage: "video.fill") }
                        .buttonStyle(.borderedProminent).tint(.indigo)
                }
                if let recording {
                    Button { openRecording(recording) } label: { Label("Open Recording", systemImage: "waveform") }
                        .buttonStyle(.bordered)
                } else if recordable {
                    Button { dismiss(); AppModel.shared?.record(event) } label: { Label("Record", systemImage: "record.circle") }
                        .buttonStyle(.bordered).tint(.red)
                }
                Spacer()
                Menu {
                    ForEach(projects) { project in Button(project.name) { calendar.assign(event, to: project) } }
                    Divider()
                    Button("Don't Ask About This Meeting") { calendar.assign(event, to: nil) }
                } label: {
                    Label(event.ignored ? "Not recorded" : event.project ?? "Choose project",
                          systemImage: event.project == nil ? "questionmark.folder" : "folder.fill")
                }
                .fixedSize()
            }
            if !event.attendees.isEmpty {
                VStack(alignment: .leading, spacing: 6) {
                    Text("\(event.attendees.count) attendees").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                    FlowText(items: event.attendees)
                }
            }
            if !event.description.isEmpty {
                ScrollView {
                    Text(event.description).font(.system(size: 12.5)).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: 180)
            }
        }
        .padding(20)
        .frame(width: 460)
    }

    /// Recording makes sense from 15 minutes before the start until the end.
    private var recordable: Bool {
        guard let start = event.startDate, let end = event.endDate, !event.all_day else { return false }
        let now = Date()
        return now >= start.addingTimeInterval(-15 * 60) && now <= end
    }

    private var timeText: String {
        guard let start = event.startDate else { return "" }
        if event.all_day { return start.formatted(date: .complete, time: .omitted) }
        let end = event.endDate.map { $0.formatted(date: .omitted, time: .shortened) } ?? ""
        return "\(start.formatted(.dateTime.weekday(.wide).day().month(.wide))) · \(start.formatted(date: .omitted, time: .shortened)) – \(end)"
    }
}

/// Attendee names as wrapping pills.
private struct FlowText: View {
    let items: [String]

    var body: some View {
        let shown = Array(items.prefix(24))
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 120), spacing: 6, alignment: .leading)], alignment: .leading, spacing: 6) {
            ForEach(Array(shown.enumerated()), id: \.offset) { _, name in Pill(text: name, icon: "person.fill") }
            if items.count > shown.count { Pill(text: "+\(items.count - shown.count) more") }
        }
    }
}
