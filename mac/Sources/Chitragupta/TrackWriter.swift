import AVFoundation
import Foundation

/// Converts incoming audio of any format to 16 kHz mono and appends it to a CAF file.
/// Each instance is fed from a single thread (the mic tap or the process-tap queue).
final class TrackWriter {
    static let sampleRate: Double = 16_000

    let fileURL: URL
    private let outputFormat: AVAudioFormat
    private let file: AVAudioFile
    private var converter: AVAudioConverter?
    private var converterInputFormat: AVAudioFormat?
    private let lock = NSLock()

    /// Gaps longer than this (capture stalled, tap restarted) are filled with silence so the
    /// track stays on the same clock as the other track.
    static let maxGapSeconds: Double = 0.5

    /// Host time (seconds) at which the first sample of this track was captured.
    private(set) var firstSampleHostTime: TimeInterval?
    private(set) var framesWritten: AVAudioFramePosition = 0
    private(set) var lastError: Error?
    private(set) var silenceFilledSeconds: Double = 0
    private var lastAppendUptime = ProcessInfo.processInfo.systemUptime
    /// Receives every converted 16 kHz buffer (live mode streams these to the engine).
    var onConverted: ((AVAudioPCMBuffer) -> Void)?

    /// How long since audio last arrived (from creation, if none has arrived yet).
    var secondsSinceLastAppend: TimeInterval {
        lock.lock()
        defer { lock.unlock() }
        return ProcessInfo.processInfo.systemUptime - lastAppendUptime
    }

    init(fileURL: URL) throws {
        self.fileURL = fileURL
        guard let format = AVAudioFormat(
            commonFormat: .pcmFormatFloat32,
            sampleRate: Self.sampleRate,
            channels: 1,
            interleaved: false
        ) else {
            throw CaptureError("Could not create 16 kHz mono format")
        }
        outputFormat = format
        let settings: [String: Any] = [
            AVFormatIDKey: kAudioFormatLinearPCM,
            AVSampleRateKey: Self.sampleRate,
            AVNumberOfChannelsKey: 1,
            AVLinearPCMBitDepthKey: 16,
            AVLinearPCMIsFloatKey: false,
        ]
        file = try AVAudioFile(
            forWriting: fileURL,
            settings: settings,
            commonFormat: .pcmFormatFloat32,
            interleaved: false
        )
    }

    func append(_ buffer: AVAudioPCMBuffer, hostTime: UInt64) {
        lock.lock()
        defer { lock.unlock() }
        lastAppendUptime = ProcessInfo.processInfo.systemUptime
        do {
            if hostTime != 0 {
                let now = AVAudioTime.seconds(forHostTime: hostTime)
                if let first = firstSampleHostTime {
                    let expected = AVAudioFramePosition((now - first) * Self.sampleRate)
                    let missing = expected - framesWritten
                    if missing > AVAudioFramePosition(Self.maxGapSeconds * Self.sampleRate) {
                        try writeSilence(frames: missing)
                    }
                } else {
                    firstSampleHostTime = now
                }
            }
            let converted = try convert(buffer)
            try file.write(from: converted)
            onConverted?(converted)
            framesWritten += AVAudioFramePosition(converted.frameLength)
        } catch {
            lastError = error
        }
    }

    /// Releases the file so it is fully flushed to disk.
    func close() {
        lock.lock()
        defer { lock.unlock() }
        file.close()
    }

    var durationSeconds: Double { Double(framesWritten) / Self.sampleRate }

    private func writeSilence(frames: AVAudioFramePosition) throws {
        var remaining = frames
        while remaining > 0 {
            let count = AVAudioFrameCount(min(remaining, AVAudioFramePosition(Self.sampleRate)))
            guard let silence = AVAudioPCMBuffer(pcmFormat: outputFormat, frameCapacity: count) else {
                throw CaptureError("Could not allocate silence buffer")
            }
            silence.frameLength = count
            if let samples = silence.floatChannelData?[0] {
                samples.update(repeating: 0, count: Int(count))
            }
            try file.write(from: silence)
            remaining -= AVAudioFramePosition(count)
        }
        framesWritten += frames
        silenceFilledSeconds += Double(frames) / Self.sampleRate
    }

    private func convert(_ buffer: AVAudioPCMBuffer) throws -> AVAudioPCMBuffer {
        if converter == nil || converterInputFormat != buffer.format {
            guard let newConverter = AVAudioConverter(from: buffer.format, to: outputFormat) else {
                throw CaptureError("No converter from \(buffer.format) to 16 kHz mono")
            }
            converter = newConverter
            converterInputFormat = buffer.format
        }
        guard let converter else { throw CaptureError("Converter unavailable") }

        let ratio = outputFormat.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount((Double(buffer.frameLength) * ratio).rounded(.up)) + 32
        guard let output = AVAudioPCMBuffer(pcmFormat: outputFormat, frameCapacity: capacity) else {
            throw CaptureError("Could not allocate output buffer")
        }

        var supplied = false
        var conversionError: NSError?
        let status = converter.convert(to: output, error: &conversionError) { _, inputStatus in
            if supplied {
                inputStatus.pointee = .noDataNow
                return nil
            }
            supplied = true
            inputStatus.pointee = .haveData
            return buffer
        }
        if status == .error {
            throw conversionError ?? CaptureError("Audio conversion failed")
        }
        return output
    }
}
