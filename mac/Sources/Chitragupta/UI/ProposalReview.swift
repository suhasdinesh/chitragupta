import SwiftUI

/// Ledger items proposed for a meeting held for review (brainstorming etc.): nothing reaches the ledger,
/// commitments or live nudges until it is ticked here and added. Unticked items are excluded but kept on record.
struct ProposalReview: View {
    let meeting: MeetingRecord
    @ObservedObject var library: Library
    let jump: (String) -> Void
    @State private var proposals: [LedgerProposal] = []
    @State private var chosen: Set<String> = []

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                SectionHeader(title: "Proposed for the ledger", icon: "checklist.unchecked", count: proposals.count)
                Button("Select all") { withAnimation { chosen = Set(proposals.map(\.pid)) } }.buttonStyle(.link)
                Button("None") { withAnimation { chosen = [] } }.buttonStyle(.link)
            }
            Text("Held for your review. Tick what should go into the ledger; the rest is left out but kept on record.")
                .font(.system(size: 12.5)).foregroundStyle(.secondary)
            VStack(spacing: 0) {
                ForEach(Array(proposals.enumerated()), id: \.element.id) { index, item in
                    let picked = chosen.contains(item.pid)
                    Button {
                        withAnimation(.spring(duration: 0.25)) { if picked { chosen.remove(item.pid) } else { chosen.insert(item.pid) } }
                    } label: {
                        HStack(alignment: .top, spacing: 12) {
                            Image(systemName: picked ? "checkmark.circle.fill" : "circle")
                                .font(.system(size: 17))
                                .foregroundStyle(picked ? Color.gold : .secondary)
                                .contentTransition(.symbolEffect(.replace))
                            VStack(alignment: .leading, spacing: 5) {
                                HStack(alignment: .firstTextBaseline, spacing: 8) {
                                    Pill(text: item.label, icon: EntryKind.icon(item.type ?? "idea"), tint: EntryKind.color(item.type ?? "idea"))
                                    Text(item.text).font(.system(size: 13)).foregroundStyle(.primary).multilineTextAlignment(.leading)
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                                if !details(item).isEmpty {
                                    Text(details(item)).font(.system(size: 11.5)).foregroundStyle(.secondary).lineLimit(2)
                                        .multilineTextAlignment(.leading)
                                }
                            }
                            Spacer(minLength: 6)
                            if let timestamp = item.timestamp, !timestamp.isEmpty {
                                Button { jump(timestamp) } label: { Pill(text: timestamp, icon: "play.fill", tint: .gold) }
                                    .buttonStyle(.plain)
                            }
                        }
                        .padding(.horizontal, 12).padding(.vertical, 10)
                        .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(picked ? Color.gold.opacity(0.09) : .clear))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    if index < proposals.count - 1 { Divider().padding(.leading, 40) }
                }
            }
            HStack(spacing: 8) {
                Button("Add \(chosen.count) to Ledger") { withAnimation { library.applyReview(meeting, include: chosen) } }
                    .buttonStyle(.glassProminent).tint(Color.gold)
                    .disabled(chosen.isEmpty)
                Button("Leave All Out") { withAnimation { library.applyReview(meeting, include: []) } }
                    .buttonStyle(.glass)
            }
        }
        .card(padding: 16, tint: .gold)
        .onAppear(perform: load)
        .onChange(of: meeting.ledgerStatus) { load() }
    }

    private func details(_ item: LedgerProposal) -> String {
        var parts: [String] = []
        if !item.who.isEmpty { parts.append(item.who) }
        if let owner = item.owner, !owner.isEmpty { parts.append("owner: \(owner)") }
        if let due = item.due, !due.isEmpty { parts.append("due: \(due)") }
        if let quote = item.quote, !quote.isEmpty { parts.append("“\(quote)”") }
        return parts.joined(separator: " · ")
    }

    private func load() {
        proposals = LedgerProposal.load(meeting).filter { $0.decision == "pending" }
        chosen = []
    }
}
