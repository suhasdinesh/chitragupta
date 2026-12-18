import AppKit
import MarkdownUI
import SwiftUI

/// The copilot's avatar: an indigo disc with a gold spark. While it works, a gold ring sweeps around it
/// and it breathes, so a pending answer never looks frozen.
struct ThinkingAvatar: View {
    var active: Bool
    var size: CGFloat = 28

    var body: some View {
        TimelineView(.animation(paused: !active)) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            ZStack {
                Circle().fill(LinearGradient(colors: [.ink, .inkDeep], startPoint: .topLeading, endPoint: .bottomTrailing))
                Image(systemName: "sparkles")
                    .font(.system(size: size * 0.45, weight: .semibold))
                    .foregroundStyle(LinearGradient(colors: [.gold, .white.opacity(0.9)], startPoint: .bottom, endPoint: .top))
                if active {
                    Circle()
                        .strokeBorder(AngularGradient(colors: [.gold, .gold.opacity(0), .gold.opacity(0), .gold],
                                                      center: .center), lineWidth: max(1.5, size * 0.07))
                        .rotationEffect(.radians(t * 3))
                }
            }
            .frame(width: size, height: size)
            .scaleEffect(active ? 1 + 0.04 * sin(t * 4) : 1)
            .shadow(color: .gold.opacity(active ? 0.35 : 0), radius: size * 0.3)
        }
    }
}

/// Three dots that bob in turn: "the answer is coming".
struct TypingDots: View {
    var body: some View {
        TimelineView(.animation) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            HStack(spacing: 5) {
                ForEach(0..<3) { index in
                    Circle()
                        .fill(Color.secondary)
                        .frame(width: 6, height: 6)
                        .offset(y: -3 * max(0, sin(t * 6 - Double(index) * 0.7)))
                        .opacity(0.45 + 0.55 * max(0, sin(t * 6 - Double(index) * 0.7)))
                }
            }
        }
        .frame(height: 14)
    }
}

/// A soft highlight that sweeps across text (status lines while the agent searches).
struct Shimmer: ViewModifier {
    func body(content: Content) -> some View {
        content.overlay {
            TimelineView(.animation) { context in
                let phase = context.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 1.8) / 1.8
                GeometryReader { geometry in
                    LinearGradient(colors: [.clear, .white.opacity(0.55), .clear], startPoint: .leading, endPoint: .trailing)
                        .frame(width: geometry.size.width * 0.4)
                        .offset(x: (phase * 1.4 - 0.4) * geometry.size.width)
                }
            }
            .mask(content)
            .blendMode(.plusLighter)
        }
    }
}

extension View {
    func shimmering() -> some View { modifier(Shimmer()) }
}

/// A starter question: glass chip that lifts on hover and slides in after the ones above it.
struct SuggestionChip: View {
    let text: String
    let index: Int
    let action: () -> Void
    @State private var hovering = false
    @State private var shown = false

    var body: some View {
        Button(action: action) {
            HStack(spacing: 10) {
                Image(systemName: "arrow.up.right").font(.system(size: 11, weight: .bold)).foregroundStyle(Color.gold)
                Text(text).font(.system(size: 13.5)).lineLimit(1).foregroundStyle(.primary)
            }
            .padding(.horizontal, 14).padding(.vertical, 9)
            .background(Capsule().fill(Color.primary.opacity(hovering ? 0.09 : 0.055)))
            .overlay(Capsule().strokeBorder(Color.gold.opacity(hovering ? 0.55 : 0.18), lineWidth: 1))
        }
        .buttonStyle(.plain)
        .scaleEffect(hovering ? 1.025 : 1)
        .offset(y: shown ? 0 : 10)
        .opacity(shown ? 1 : 0)
        .onHover { hovering = $0 }
        .animation(.spring(duration: 0.25), value: hovering)
        .onAppear {
            withAnimation(.spring(duration: 0.45).delay(0.08 * Double(index) + 0.1)) { shown = true }
        }
    }
}

/// Markdown for copilot answers: readable body text, compact headings, quiet quotes, tag-like ledger ids, gold links.
extension Theme {
    static let copilot = Theme()
        .text {
            FontSize(14)
            ForegroundColor(.primary)
        }
        .link {
            ForegroundColor(Color.gold)
            FontWeight(.medium)
        }
        .code {
            FontFamilyVariant(.monospaced)
            FontSize(.em(0.8))
            FontWeight(.semibold)
            ForegroundColor(Color.gold)
            BackgroundColor(Color.gold.opacity(0.12))
        }
        .strong { FontWeight(.semibold) }
        .heading1 { configuration in
            configuration.label.markdownTextStyle { FontSize(18); FontWeight(.semibold) }.markdownMargin(top: 14, bottom: 6)
        }
        .heading2 { configuration in
            configuration.label.markdownTextStyle { FontSize(16); FontWeight(.semibold) }.markdownMargin(top: 14, bottom: 6)
        }
        .heading3 { configuration in
            configuration.label.markdownTextStyle { FontSize(14); FontWeight(.semibold) }.markdownMargin(top: 10, bottom: 4)
        }
        .paragraph { configuration in
            configuration.label.lineSpacing(3.5).markdownMargin(top: 0, bottom: 9)
        }
        .listItem { configuration in
            configuration.label.markdownMargin(top: 4)
        }
        .blockquote { configuration in
            configuration.label
                .markdownTextStyle { FontSize(13); FontStyle(.italic); ForegroundColor(.secondary) }
                .padding(.leading, 12).padding(.vertical, 2)
                .overlay(alignment: .leading) {
                    Capsule().fill(LinearGradient(colors: [.gold, .gold.opacity(0.2)], startPoint: .top, endPoint: .bottom))
                        .frame(width: 2.5)
                }
                .markdownMargin(top: 4, bottom: 6)
        }
        .table { configuration in
            configuration.label.markdownTableBorderStyle(.init(color: .secondary.opacity(0.3))).markdownMargin(top: 4, bottom: 10)
        }
        .tableCell { configuration in
            configuration.label
                .markdownTextStyle { if configuration.row == 0 { FontWeight(.semibold) } }
                .padding(.vertical, 5).padding(.horizontal, 8)
        }
}

extension ISO8601DateFormatter {
    /// yyyy-MM-dd in the local time zone, to compare with ledger due dates.
    static let date: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withFullDate]
        formatter.timeZone = .current
        return formatter
    }()
}
