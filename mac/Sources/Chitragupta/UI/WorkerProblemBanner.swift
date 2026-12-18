import SwiftUI

private struct WorkerProblemKey: EnvironmentKey {
    static let defaultValue: WorkerProblem? = nil
}

extension EnvironmentValues {
    /// Set by the main window so any page (e.g. a meeting waiting to be transcribed) can say why it's waiting.
    var workerProblem: WorkerProblem? {
        get { self[WorkerProblemKey.self] }
        set { self[WorkerProblemKey.self] = newValue }
    }
}

/// Across the top of the main window while the worker can't run: what's wrong, and the fix.
struct WorkerProblemBanner: View {
    let problem: WorkerProblem
    let repair: () -> Void
    let showLog: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: "exclamationmark.triangle.fill")
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(.orange)
                .padding(.top, 1)
            VStack(alignment: .leading, spacing: 3) {
                Text(problem.title).font(.system(size: 13, weight: .semibold))
                Text(problem.advice).font(.system(size: 12)).foregroundStyle(.secondary)
                Text(problem.detail)
                    .font(.system(size: 11, design: .monospaced)).foregroundStyle(.tertiary)
                    .lineLimit(2).truncationMode(.middle).textSelection(.enabled)
            }
            Spacer(minLength: 8)
            if problem.needsRepair {
                Button("Repair…", action: repair).buttonStyle(.borderedProminent).tint(.orange)
            }
            Button("Show Log", action: showLog).buttonStyle(.bordered)
        }
        .padding(12)
        .background(Color.orange.opacity(0.12), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 10, style: .continuous).strokeBorder(Color.orange.opacity(0.35)))
        .padding(.horizontal, 16).padding(.top, 10)
    }
}
