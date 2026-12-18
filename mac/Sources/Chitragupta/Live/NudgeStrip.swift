import AppKit
import SwiftUI

/// The floating strip at the top-centre of the screen, just under the camera: one line at a time,
/// expandable into the full nudge list. Asks macOS to keep it out of screen captures.
@MainActor
final class NudgeStripController {
    private var panel: NSPanel?
    private let live: LiveClient

    init(live: LiveClient) {
        self.live = live
    }

    var isVisible: Bool { panel?.isVisible ?? false }

    func show() {
        if panel == nil { panel = makePanel() }
        position()
        panel?.orderFrontRegardless()
    }

    func hide() {
        panel?.orderOut(nil)
    }

    private func makePanel() -> NSPanel {
        let panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 560, height: 44),
                            styleMask: [.nonactivatingPanel, .borderless], backing: .buffered, defer: false)
        panel.isFloatingPanel = true
        panel.level = .statusBar
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.sharingType = .none  // best effort: some capture paths still include it, hence the presenting toggle
        panel.isMovableByWindowBackground = true
        let host = NSHostingView(rootView: NudgeStripView(live: live) { [weak self] height in
            self?.resize(height: height)
        })
        panel.contentView = host
        return panel
    }

    private func position() {
        guard let panel, let screen = NSScreen.main else { return }
        let frame = screen.visibleFrame
        let size = panel.frame.size
        panel.setFrameOrigin(NSPoint(x: frame.midX - size.width / 2, y: frame.maxY - size.height - 6))
    }

    private func resize(height: CGFloat) {
        guard let panel else { return }
        var frame = panel.frame
        frame.origin.y += frame.height - height
        frame.size.height = height
        panel.setFrame(frame, display: true, animate: false)
    }
}

struct NudgeStripView: View {
    @ObservedObject var live: LiveClient
    let onResize: (CGFloat) -> Void
    @State private var expanded: Bool

    init(live: LiveClient, expanded: Bool = false, onResize: @escaping (CGFloat) -> Void) {
        self.live = live
        self.onResize = onResize
        _expanded = State(initialValue: expanded)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Image(systemName: icon).foregroundStyle(iconColor)
                Text(headline).lineLimit(1).truncationMode(.tail)
                Spacer(minLength: 4)
                if live.state == .live {
                    Button("Missed?") { live.askAnythingMissed() }
                        .buttonStyle(.borderless).font(.caption)
                }
                Button { toggle() } label: { Image(systemName: expanded ? "chevron.up" : "chevron.down") }
                    .buttonStyle(.borderless)
            }
            .font(.callout)
            if expanded {
                Divider()
                ScrollView {
                    VStack(alignment: .leading, spacing: 6) {
                        if live.nudges.isEmpty {
                            Text("No nudges yet. Related ledger items, unresolved questions and contradictions appear here.")
                                .foregroundStyle(.secondary)
                        }
                        ForEach(live.nudges) { nudge in
                            HStack(alignment: .firstTextBaseline, spacing: 6) {
                                Text(label(nudge.kind)).font(.caption2.weight(.semibold)).foregroundStyle(color(nudge.kind))
                                    .frame(width: 70, alignment: .leading)
                                Text(display(nudge.text)).font(.callout).textSelection(.enabled)
                            }
                        }
                        if !live.captions.isEmpty {
                            Divider()
                            ForEach(live.captions.suffix(4)) { caption in
                                Text("\(caption.speaker): \(caption.text)").font(.caption).foregroundStyle(.secondary).lineLimit(2)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(height: 240)
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
        .frame(width: 560)
        // Nearly opaque over the blur: readable on top of moving video in any call app.
        .background(Color(nsColor: .windowBackgroundColor).opacity(0.92), in: RoundedRectangle(cornerRadius: 12))
        .background(.thickMaterial, in: RoundedRectangle(cornerRadius: 12))
        .environment(\.colorScheme, .dark)
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(live.alert != nil ? Color.orange : .clear, lineWidth: 1.5))
    }

    private var headline: String {
        if let alert = live.alert { return display(alert.text) }
        switch live.state {
        case .off: return "Live help is off"
        case .starting: return "Loading live help…"
        case .failed(let message): return message
        case .live:
            if let latest = live.nudges.first { return "\(label(latest.kind)): \(display(latest.text))" }
            let source = live.engine == "sarvam" ? "Sarvam" : "on-device"
            return "Listening (\(source)) · nudges appear here"
        }
    }

    /// The strip shows its own warning icon, so drop the engine's "⚠ " prefix.
    private func display(_ text: String) -> String {
        text.hasPrefix("⚠ ") ? String(text.dropFirst(2)) : text
    }

    private var icon: String {
        if live.alert != nil { return "exclamationmark.triangle.fill" }
        if case .failed = live.state { return "xmark.octagon" }
        return live.state == .live ? "waveform" : "hourglass"
    }

    private var iconColor: Color { live.alert != nil ? .orange : .secondary }

    private func toggle() {
        expanded.toggle()
        onResize(expanded ? 320 : 44)
    }

    private func label(_ kind: String) -> String {
        switch kind {
        case "contradiction": return "Conflict"
        case "recall": return "Related"
        case "unresolved": return "Open"
        case "suggestion": return "Ask"
        default: return kind.capitalized
        }
    }

    private func color(_ kind: String) -> Color {
        switch kind {
        case "contradiction": return .orange
        case "recall": return .gold
        case "unresolved": return .purple
        default: return .teal
        }
    }
}
