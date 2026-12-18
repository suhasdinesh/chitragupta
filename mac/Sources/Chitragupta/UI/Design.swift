import AppKit
import SwiftUI

// Chitragupta's design system: the icon's indigo and palm-leaf gold, soft cards, pills, avatars and gentle motion.
// Every screen builds from these so the app looks and moves as one thing.

extension Color {
    static let ink = Color(red: 0.17, green: 0.15, blue: 0.44)
    static let inkDeep = Color(red: 0.08, green: 0.07, blue: 0.23)
    static let gold = Color(red: 0.90, green: 0.66, blue: 0.27)
    /// Faint fill for cards and chips, readable in light and dark.
    static let surface = Color.primary.opacity(0.04)
    static let hairline = Color.primary.opacity(0.08)
}

/// Ledger entry types: colour, icon and plural label.
enum EntryKind {
    static func color(_ type: String) -> Color {
        switch type {
        case "decision": return Color(red: 0.25, green: 0.72, blue: 0.48)
        case "action": return Color(red: 0.30, green: 0.58, blue: 0.95)
        case "question": return Color(red: 0.62, green: 0.45, blue: 0.95)
        case "constraint": return Color(red: 0.55, green: 0.60, blue: 0.68)
        case "risk": return Color(red: 0.95, green: 0.55, blue: 0.25)
        default: return Color(red: 0.25, green: 0.70, blue: 0.75)
        }
    }

    static func icon(_ type: String) -> String {
        switch type {
        case "decision": return "checkmark.seal.fill"
        case "action": return "bolt.fill"
        case "question": return "questionmark.circle.fill"
        case "constraint": return "lock.fill"
        case "risk": return "exclamationmark.triangle.fill"
        default: return "lightbulb.fill"
        }
    }

    static func plural(_ type: String) -> String {
        switch type {
        case "decision": return "Decisions"
        case "action": return "Actions"
        case "question": return "Questions"
        case "constraint": return "Constraints"
        case "risk": return "Risks"
        default: return "Ideas"
        }
    }

    static let order = ["decision", "action", "question", "constraint", "risk", "idea"]
}

/// Ledger id with its type's icon and colour (D-013, A-027…).
struct EntryBadge: View {
    let id: String
    let type: String

    var body: some View {
        HStack(spacing: 4) {
            Image(systemName: EntryKind.icon(type)).font(.system(size: 9, weight: .bold))
            Text(id).font(.system(size: 11, weight: .semibold, design: .monospaced))
        }
        .padding(.horizontal, 7).padding(.vertical, 3)
        .foregroundStyle(EntryKind.color(type))
        .background(EntryKind.color(type).opacity(0.14), in: Capsule())
        .fixedSize()
    }
}

/// A small capsule of metadata: date, duration, owner, due…
struct Pill: View {
    let text: String
    var icon: String?
    var tint: Color = .secondary
    var filled = false

    var body: some View {
        HStack(spacing: 4) {
            if let icon { Image(systemName: icon).font(.system(size: 10, weight: .semibold)) }
            Text(text).font(.system(size: 11.5, weight: .medium)).lineLimit(1)
        }
        .padding(.horizontal, 8).padding(.vertical, 3.5)
        .foregroundStyle(filled ? Color.white : tint)
        .background(filled ? AnyShapeStyle(tint) : AnyShapeStyle(tint.opacity(0.12)), in: Capsule())
        .fixedSize()
    }
}

/// A count badge for the sidebar and headers; animates when the number changes.
struct CountBadge: View {
    let count: Int
    var tint: Color = .secondary
    var prominent = false

    var body: some View {
        Text("\(count)")
            .font(.system(size: 11, weight: .semibold).monospacedDigit())
            .contentTransition(.numericText(value: Double(count)))
            .padding(.horizontal, 7).padding(.vertical, 1.5)
            .foregroundStyle(prominent ? Color.white : tint)
            .background(prominent ? AnyShapeStyle(tint) : AnyShapeStyle(tint.opacity(0.14)), in: Capsule())
            .animation(.spring(duration: 0.3), value: count)
    }
}

/// Initials in a circle, coloured consistently per name; "Me" gets the brand gold.
struct PersonAvatar: View {
    let name: String
    var size: CGFloat = 22

    var body: some View {
        Text(initials)
            .font(.system(size: size * 0.42, weight: .semibold))
            .foregroundStyle(.white)
            .frame(width: size, height: size)
            .background(Circle().fill(color.gradient))
            .help(name)
    }

    private var initials: String {
        if name == "Me" { return "Me" }
        let words = name.split(whereSeparator: { $0 == " " || $0 == "." }).filter { $0.first?.isLetter ?? false }
        if words.first?.lowercased() == "speaker", let last = words.last { return String(last.prefix(2)).uppercased() }
        return words.prefix(2).compactMap { $0.first.map(String.init) }.joined().uppercased()
    }

    private var color: Color { Self.color(for: name) }

    static func color(for name: String) -> Color {
        if name == "Me" { return .gold }
        let palette: [Color] = [Color(red: 0.36, green: 0.55, blue: 0.95), Color(red: 0.29, green: 0.70, blue: 0.55),
                                Color(red: 0.75, green: 0.45, blue: 0.85), Color(red: 0.92, green: 0.48, blue: 0.42),
                                Color(red: 0.25, green: 0.68, blue: 0.80), Color(red: 0.85, green: 0.58, blue: 0.25),
                                Color(red: 0.55, green: 0.52, blue: 0.95)]
        let hash = name.unicodeScalars.reduce(5381) { ($0 &* 33) &+ Int($1.value) }
        return palette[abs(hash) % palette.count]
    }
}

/// A soft card: faint fill, hairline border, rounded corners.
struct CardModifier: ViewModifier {
    var padding: CGFloat = 16
    var tint: Color?

    func body(content: Content) -> some View {
        content
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background((tint ?? .primary).opacity(tint == nil ? 0.035 : 0.08),
                        in: RoundedRectangle(cornerRadius: 14, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous)
                .strokeBorder((tint ?? .primary).opacity(tint == nil ? 0.08 : 0.25)))
    }
}

/// Lifts slightly and brightens on hover (cards, rows).
struct HoverLift: ViewModifier {
    @State private var hovering = false

    func body(content: Content) -> some View {
        content
            .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.primary.opacity(hovering ? 0.03 : 0)))
            .scaleEffect(hovering ? 1.004 : 1)
            .onHover { hovering = $0 }
            .animation(.easeOut(duration: 0.15), value: hovering)
    }
}

/// Fades and rises into place, a little after the items before it.
struct AppearIn: ViewModifier {
    let index: Int
    @State private var shown = false

    func body(content: Content) -> some View {
        content
            .opacity(shown ? 1 : 0)
            .offset(y: shown ? 0 : 8)
            .onAppear {
                withAnimation(.spring(duration: 0.45).delay(min(Double(index), 12) * 0.035)) { shown = true }
            }
    }
}

extension View {
    func card(padding: CGFloat = 16, tint: Color? = nil) -> some View { modifier(CardModifier(padding: padding, tint: tint)) }
    func hoverLift() -> some View { modifier(HoverLift()) }
    func appearIn(_ index: Int = 0) -> some View { modifier(AppearIn(index: index)) }
}

/// Section title with a gold icon and an optional count.
struct SectionHeader: View {
    let title: String
    var icon: String?
    var count: Int?

    var body: some View {
        HStack(spacing: 8) {
            if let icon { Image(systemName: icon).font(.system(size: 13, weight: .semibold)).foregroundStyle(Color.gold) }
            Text(title).font(.system(size: 15, weight: .semibold))
            if let count { CountBadge(count: count) }
            Spacer()
        }
    }
}

/// Top of every page: a big title over a soft indigo-and-gold glow, with an optional subtitle and trailing controls.
struct PageHeader<Trailing: View>: View {
    let title: String
    var subtitle: String?
    var icon: String?
    @ViewBuilder var trailing: () -> Trailing

    var body: some View {
        HStack(alignment: .center, spacing: 14) {
            if let icon {
                Image(systemName: icon)
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundStyle(Color.gold)
                    .frame(width: 40, height: 40)
                    .background(LinearGradient(colors: [.ink, .inkDeep], startPoint: .topLeading, endPoint: .bottomTrailing),
                                in: RoundedRectangle(cornerRadius: 11, style: .continuous))
                    .shadow(color: .ink.opacity(0.4), radius: 8, y: 3)
            }
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.system(size: 24, weight: .bold)).lineLimit(2)
                if let subtitle, !subtitle.isEmpty {
                    Text(subtitle).font(.system(size: 13)).foregroundStyle(.secondary).lineLimit(2)
                }
            }
            Spacer(minLength: 12)
            trailing()
        }
        .padding(.horizontal, 28).padding(.top, 22).padding(.bottom, 16)
    }
}

extension PageHeader where Trailing == EmptyView {
    init(title: String, subtitle: String? = nil, icon: String? = nil) {
        self.init(title: title, subtitle: subtitle, icon: icon) { EmptyView() }
    }
}

/// The faint indigo/gold wash behind page headers.
struct BrandGlow: View {
    var body: some View {
        ZStack {
            RadialGradient(colors: [.ink.opacity(0.30), .clear], center: UnitPoint(x: 0.12, y: 0), startRadius: 0, endRadius: 380)
            RadialGradient(colors: [.gold.opacity(0.10), .clear], center: UnitPoint(x: 0.88, y: 0), startRadius: 0, endRadius: 300)
        }
        // Fades out downwards so the wash never shows an edge.
        .mask(LinearGradient(colors: [.black, .black.opacity(0.5), .clear], startPoint: .top, endPoint: .bottom))
        .allowsHitTesting(false)
    }
}

/// Search field in a rounded capsule.
struct SearchField: View {
    let prompt: String
    @Binding var text: String

    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: "magnifyingglass").font(.system(size: 12)).foregroundStyle(.secondary)
            TextField(prompt, text: $text).textFieldStyle(.plain).font(.system(size: 13))
            if !text.isEmpty {
                Button { text = "" } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.tertiary) }
                    .buttonStyle(.plain)
            }
        }
        .padding(.horizontal, 10).padding(.vertical, 6)
        .background(Color.surface, in: Capsule())
        .overlay(Capsule().strokeBorder(Color.hairline))
    }
}

/// Branded empty state.
struct EmptyState: View {
    let title: String
    let message: String
    var icon = "sparkles"

    var body: some View {
        VStack(spacing: 12) {
            Image(systemName: icon)
                .font(.system(size: 26, weight: .semibold))
                .foregroundStyle(Color.gold)
                .frame(width: 64, height: 64)
                .background(Circle().fill(LinearGradient(colors: [.ink, .inkDeep], startPoint: .topLeading, endPoint: .bottomTrailing)))
                .shadow(color: .gold.opacity(0.2), radius: 16)
            Text(title).font(.system(size: 17, weight: .semibold))
            Text(message).font(.system(size: 13)).foregroundStyle(.secondary).multilineTextAlignment(.center).frame(maxWidth: 360)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .appearIn()
    }
}

/// Meeting modes as icons.
enum ModeStyle {
    static func icon(_ mode: String) -> String {
        switch mode {
        case "critical": return "bolt.fill"
        case "assist": return "waveform"
        default: return "moon.fill"
        }
    }

    static func color(_ mode: String) -> Color {
        switch mode {
        case "critical": return .gold
        case "assist": return Color(red: 0.36, green: 0.62, blue: 0.95)
        default: return .secondary
        }
    }
}

extension Color {
    /// "#4285f4" (Google Calendar's colours); nil if it isn't a 6-digit hex colour.
    init?(hex: String?) {
        guard var text = hex?.trimmingCharacters(in: .whitespaces) else { return nil }
        if text.hasPrefix("#") { text.removeFirst() }
        guard text.count == 6, let value = UInt32(text, radix: 16) else { return nil }
        self.init(red: Double((value >> 16) & 0xFF) / 255, green: Double((value >> 8) & 0xFF) / 255, blue: Double(value & 0xFF) / 255)
    }
}
