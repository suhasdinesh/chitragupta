import MarkdownUI
import SwiftUI

/// Renders the small markdown subset Chitragupta writes: # / ## headings, "- " bullets, paragraphs,
/// with inline **bold**, `code` and *italics*.
struct MarkdownView: View {
    let markdown: String

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(blocks.enumerated()), id: \.offset) { _, block in
                switch block {
                case .title(let text): Text(inline(text)).font(.title2.weight(.semibold))
                case .heading(let text): Text(inline(text)).font(.headline).padding(.top, 8)
                case .bullet(let text):
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text("•").foregroundStyle(.secondary)
                        Text(inline(text)).textSelection(.enabled)
                    }
                case .paragraph(let text): Text(inline(text)).foregroundStyle(.secondary).textSelection(.enabled)
                case .quote(let text):
                    Text(inline(text)).italic().textSelection(.enabled)
                        .padding(.leading, 10)
                        .overlay(alignment: .leading) { Rectangle().fill(.secondary.opacity(0.4)).frame(width: 3) }
                }
            }
        }
    }

    private enum Block { case title(String), heading(String), bullet(String), paragraph(String), quote(String) }

    private var blocks: [Block] {
        markdown.components(separatedBy: "\n").compactMap { raw in
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line.isEmpty { return nil }
            if line.hasPrefix("## ") { return .heading(String(line.dropFirst(3))) }
            if line.hasPrefix("# ") { return .title(String(line.dropFirst(2))) }
            if line.hasPrefix("- ") || line.hasPrefix("* ") { return .bullet(String(line.dropFirst(2))) }
            if line.hasPrefix("> ") { return .quote(String(line.dropFirst(2))) }
            if line.hasPrefix("### ") { return .heading(String(line.dropFirst(4))) }
            return .paragraph(line)
        }
    }

    private func inline(_ text: String) -> AttributedString {
        (try? AttributedString(markdown: text, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)))
            ?? AttributedString(text)
    }
}

/// The brief window: the latest generated brief, refreshed while Claude's suggested focus is added.
struct BriefView: View {
    @ObservedObject var library: Library

    var body: some View {
        Group {
            if let url = library.briefURL, let text = try? String(contentsOf: url, encoding: .utf8) {
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        PageHeader(title: "Brief", subtitle: "From the ledger and the last meeting", icon: "doc.text.magnifyingglass")
                        VStack(alignment: .leading, spacing: 12) {
                            if library.briefBusy {
                                HStack(spacing: 8) {
                                    ThinkingAvatar(active: true, size: 20)
                                    Text("Adding Claude's suggested focus…").foregroundStyle(.secondary).shimmering()
                                }
                            }
                            Markdown(text).markdownTheme(.copilot).card().appearIn()
                        }
                        .padding(.horizontal, 28).padding(.bottom, 28)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .id(library.briefRevision)
            } else if library.briefBusy {
                VStack(spacing: 12) {
                    ThinkingAvatar(active: true, size: 44)
                    Text("Preparing the brief…").foregroundStyle(.secondary).shimmering()
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                EmptyState(title: "No brief yet", message: "Use Prepare Brief… in the menu bar, or start a recording.",
                           icon: "doc.text.magnifyingglass")
            }
        }
        .frame(minWidth: 520, minHeight: 600)
        .background(alignment: .top) { BrandGlow().frame(height: 260).ignoresSafeArea() }
    }
}
