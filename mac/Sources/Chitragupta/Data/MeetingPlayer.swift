import AVFoundation
import Foundation

/// Plays a meeting's tracks (me + others) mixed on one timeline, seekable to any transcript timestamp.
@MainActor
final class MeetingPlayer: ObservableObject {
    @Published private(set) var isPlaying = false
    @Published private(set) var loadedMeeting: String?
    @Published var errorMessage: String?

    private var player: AVPlayer?

    func play(_ meeting: MeetingRecord, at seconds: Double) {
        Task {
            do {
                if loadedMeeting != meeting.id { try await load(meeting) }
                guard let player else { return }
                await player.seek(to: CMTime(seconds: max(0, seconds - 1), preferredTimescale: 600),
                                  toleranceBefore: .zero, toleranceAfter: .zero)
                player.play()
                isPlaying = true
            } catch {
                errorMessage = "Could not play audio: \(error.localizedDescription)"
            }
        }
    }

    func pause() {
        player?.pause()
        isPlaying = false
    }

    private func load(_ meeting: MeetingRecord) async throws {
        let composition = AVMutableComposition()
        for track in meeting.tracks where FileManager.default.fileExists(atPath: track.file.path) {
            let asset = AVURLAsset(url: track.file)
            guard let source = try await asset.loadTracks(withMediaType: .audio).first else { continue }
            let duration = try await asset.load(.duration)
            let target = composition.addMutableTrack(withMediaType: .audio, preferredTrackID: kCMPersistentTrackID_Invalid)
            try target?.insertTimeRange(CMTimeRange(start: .zero, duration: duration), of: source,
                                        at: CMTime(seconds: track.offset, preferredTimescale: 600))
        }
        guard !composition.tracks.isEmpty else { throw CaptureError("this meeting's audio is no longer kept") }
        player?.pause()
        player = AVPlayer(playerItem: AVPlayerItem(asset: composition))
        loadedMeeting = meeting.id
    }
}
