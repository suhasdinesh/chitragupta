import AppKit
import SwiftUI

/// A titled group of settings rows on a card.
struct SettingsSection<Content: View>: View {
    let title: String
    var icon: String?
    var footer: String?
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 7) {
                if let icon { Image(systemName: icon).font(.system(size: 12, weight: .semibold)).foregroundStyle(Color.gold) }
                Text(title).font(.system(size: 12, weight: .semibold)).foregroundStyle(.secondary).textCase(.uppercase)
                    .tracking(0.6)
            }
            .padding(.leading, 4)
            VStack(spacing: 0) { content() }
                .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.primary.opacity(0.045)))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Color.primary.opacity(0.07)))
            if let footer {
                Text(footer).font(.system(size: 11.5)).foregroundStyle(.secondary).padding(.horizontal, 4)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

/// One row: a label (with an optional explanation) on the left, the control on the right.
struct SettingsRow<Control: View>: View {
    let title: String
    var detail: String?
    var divider = true
    @ViewBuilder var control: () -> Control

    var body: some View {
        VStack(spacing: 0) {
            HStack(alignment: .center, spacing: 16) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.system(size: 13))
                    if let detail {
                        Text(detail).font(.system(size: 11.5)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                }
                Spacer(minLength: 12)
                control()
            }
            .padding(.horizontal, 14).padding(.vertical, 11)
            if divider { Divider().padding(.leading, 14) }
        }
    }
}

/// An API key: shows whether one is saved, and lets you replace it. Paste works from the button as well as ⌘V,
/// so it never depends on the app's menus. The key is sent to the engine once and never shown again.
struct KeyField: View {
    let title: String
    var detail: String?
    let isSet: Bool
    var getKeyURL: URL?
    var divider = true
    let save: (String) -> Void
    @State private var editing = false
    @State private var value = ""
    @State private var reveal = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SettingsRow(title: title, detail: detail, divider: false) {
                if editing {
                    EmptyView()
                } else {
                    HStack(spacing: 8) {
                        if isSet {
                            Label("Saved", systemImage: "checkmark.seal.fill").font(.system(size: 12)).foregroundStyle(.green)
                        } else {
                            Text("Not set").font(.system(size: 12)).foregroundStyle(.secondary)
                        }
                        Button(isSet ? "Replace…" : "Add Key…") { editing = true; value = "" }
                    }
                }
            }
            if editing {
                HStack(spacing: 8) {
                    Group {
                        if reveal { TextField("Paste the key", text: $value) } else { SecureField("Paste the key", text: $value) }
                    }
                    .textFieldStyle(.roundedBorder)
                    .font(.system(size: 12.5, design: .monospaced))
                    .onSubmit(commit)
                    Button { reveal.toggle() } label: { Image(systemName: reveal ? "eye.slash" : "eye") }
                        .buttonStyle(.borderless).help(reveal ? "Hide" : "Show")
                    Button("Paste") {
                        value = NSPasteboard.general.string(forType: .string)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? value
                    }
                    Button("Save", action: commit).buttonStyle(.borderedProminent).tint(.gold)
                        .disabled(trimmed.isEmpty)
                    Button("Cancel") { editing = false; value = "" }
                }
                .padding(.horizontal, 14).padding(.bottom, 11)
                if let getKeyURL {
                    Link("Get a key ↗", destination: getKeyURL).font(.system(size: 11.5))
                        .padding(.horizontal, 14).padding(.bottom, 10)
                }
            }
            if divider { Divider().padding(.leading, 14) }
        }
    }

    private var trimmed: String { value.trimmingCharacters(in: .whitespacesAndNewlines) }

    private func commit() {
        guard !trimmed.isEmpty else { return }
        save(trimmed)
        value = ""
        editing = false
        reveal = false
    }
}

/// A text value saved on Return or with its Save button (budget, names, digest time…).
struct SavedTextField: View {
    let placeholder: String
    let initial: String
    var width: CGFloat = 180
    let save: (String) -> Void
    @State private var text = ""
    @State private var loaded = false

    var body: some View {
        HStack(spacing: 6) {
            TextField(placeholder, text: $text).textFieldStyle(.roundedBorder).frame(width: width)
                .onSubmit { save(text) }
            if text != initial {
                Button("Save") { save(text) }.buttonStyle(.borderedProminent).tint(.gold).controlSize(.small)
            }
        }
        .onAppear { if !loaded { text = initial; loaded = true } }
        .onChange(of: initial) { text = initial }
    }
}
