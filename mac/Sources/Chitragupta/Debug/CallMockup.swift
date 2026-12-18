import SwiftUI

/// A Meet-style video call filling a 1440×900 screen, with the real nudge strip where the app places it
/// (top-centre, under the camera). Used by `--snapshot` to show how the strip sits over a call.
struct CallMockup: View {
    let live: LiveClient
    var expanded = false

    private let tiles: [(name: String, initials: String, color: Color, speaking: Bool)] = [
        ("Mohan", "M", .orange, true),
        ("Pradeep", "P", .teal, false),
        ("Sam", "J", .purple, false),
        ("You", "S", .blue, false),
    ]

    var body: some View {
        ZStack(alignment: .top) {
            Color(red: 0.125, green: 0.129, blue: 0.141)
            VStack(spacing: 0) {
                menuBar
                callGrid.padding(.horizontal, 16).padding(.top, 16)
                controls.padding(.vertical, 14)
            }
            NudgeStripView(live: live, expanded: expanded) { _ in }
                .padding(.top, 30)
        }
        .frame(width: 1440, height: 900)
    }

    private var menuBar: some View {
        HStack(spacing: 18) {
            Image(systemName: "apple.logo")
            Text("Chrome").fontWeight(.semibold)
            ForEach(["File", "Edit", "View", "History", "Window", "Help"], id: \.self) { Text($0) }
            Spacer()
            Image(systemName: "record.circle.fill").foregroundStyle(.red)
            Image(systemName: "wifi")
            Text("Thu 2 Oct  3:12 PM")
        }
        .font(.system(size: 13))
        .foregroundStyle(.white.opacity(0.9))
        .padding(.horizontal, 14)
        .frame(height: 24)
        .background(Color.black.opacity(0.55))
    }

    private var callGrid: some View {
        let columns = [GridItem(.flexible(), spacing: 12), GridItem(.flexible(), spacing: 12)]
        return LazyVGrid(columns: columns, spacing: 12) {
            ForEach(tiles, id: \.name) { tile in
                ZStack(alignment: .bottomLeading) {
                    RoundedRectangle(cornerRadius: 12).fill(Color(red: 0.235, green: 0.251, blue: 0.263))
                    Circle().fill(tile.color.opacity(0.85)).frame(width: 110, height: 110)
                        .overlay(Text(tile.initials).font(.system(size: 46, weight: .medium)).foregroundStyle(.white))
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                    Text(tile.name).font(.system(size: 14)).foregroundStyle(.white).padding(12)
                }
                .overlay(RoundedRectangle(cornerRadius: 12).stroke(tile.speaking ? Color.blue : .clear, lineWidth: 3))
                .frame(height: 360)
            }
        }
    }

    private var controls: some View {
        HStack(spacing: 14) {
            Text("3:12 PM | acme weekly sync").font(.system(size: 14)).foregroundStyle(.white.opacity(0.85))
            Spacer()
            ForEach(["mic.fill", "video.fill", "captions.bubble", "hand.raised", "rectangle.on.rectangle", "ellipsis"], id: \.self) { icon in
                Circle().fill(Color(red: 0.235, green: 0.251, blue: 0.263)).frame(width: 46, height: 46)
                    .overlay(Image(systemName: icon).foregroundStyle(.white))
            }
            Capsule().fill(Color.red).frame(width: 72, height: 46)
                .overlay(Image(systemName: "phone.down.fill").foregroundStyle(.white))
            Spacer()
            Image(systemName: "person.2").foregroundStyle(.white.opacity(0.85))
            Image(systemName: "message").foregroundStyle(.white.opacity(0.85))
        }
        .font(.system(size: 17))
        .padding(.horizontal, 24)
    }
}
