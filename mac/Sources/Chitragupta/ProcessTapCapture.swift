// Captures audio played by other apps via a Core Audio process tap.
// Tap + aggregate-device setup adapted from AudioCap by Guilherme Rambo
// (https://github.com/insidegui/AudioCap), BSD-2-Clause.

import AVFoundation
import AudioToolbox
import CoreAudio

/// What the "others" track should capture.
enum TapTarget: Hashable {
    /// Specific apps, by bundle ID. Helper processes (e.g. Chrome's audio service) are included.
    case apps([String])
    /// Everything the Mac plays, except this app.
    case allSystemAudio
}

final class ProcessTapCapture {
    private let target: TapTarget
    private let writer: TrackWriter
    private let log: CaptureLog
    private let queue = DispatchQueue(label: "chitragupta.processtap", qos: .userInitiated)

    private var tapID = AudioObjectID.unknown
    private var aggregateID = AudioObjectID.unknown
    private var ioProcID: AudioDeviceIOProcID?

    init(target: TapTarget, writer: TrackWriter, log: CaptureLog) {
        self.target = target
        self.writer = writer
        self.log = log
    }

    func start() throws {
        let description = makeTapDescription()
        var newTapID = AudioObjectID.unknown
        var err = AudioHardwareCreateProcessTap(description, &newTapID)
        guard err == noErr else { throw CaptureError("Creating the process tap failed (\(err)). Is System Audio Recording allowed?") }
        tapID = newTapID

        let clockDevice = try AudioObjectID.builtInOutputDevice() ?? AudioObjectID.defaultSystemOutputDevice()
        let outputUID = try clockDevice.readDeviceUID()
        let aggregate: [String: Any] = [
            kAudioAggregateDeviceNameKey: "Chitragupta-Tap",
            kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceMainSubDeviceKey: outputUID,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceIsStackedKey: false,
            kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: outputUID]],
            kAudioAggregateDeviceTapListKey: [[
                kAudioSubTapDriftCompensationKey: true,
                kAudioSubTapUIDKey: description.uuid.uuidString,
            ]],
        ]

        var streamDescription = try tapID.readTapFormat()
        guard let format = AVAudioFormat(streamDescription: &streamDescription) else {
            throw CaptureError("Unsupported tap format")
        }

        var newAggregateID = AudioObjectID.unknown
        err = AudioHardwareCreateAggregateDevice(aggregate as CFDictionary, &newAggregateID)
        guard err == noErr else { throw CaptureError("Creating the aggregate device failed (\(err))") }
        aggregateID = newAggregateID

        err = AudioDeviceCreateIOProcIDWithBlock(&ioProcID, aggregateID, queue) { [writer] _, inputData, inputTime, _, _ in
            guard let buffer = AVAudioPCMBuffer(pcmFormat: format, bufferListNoCopy: inputData, deallocator: nil) else { return }
            let hostTime = inputTime.pointee.mFlags.contains(.hostTimeValid) ? inputTime.pointee.mHostTime : 0
            writer.append(buffer, hostTime: hostTime)
        }
        guard err == noErr else { throw CaptureError("Creating the tap I/O proc failed (\(err))") }

        err = AudioDeviceStart(aggregateID, ioProcID)
        guard err == noErr else { throw CaptureError("Starting the tap failed (\(err))") }
        log.write("tap: started \(target) clocked by \(outputUID) (\(Int(format.sampleRate)) Hz, \(format.channelCount) ch)")
    }

    func stop() {
        if aggregateID.isValid {
            AudioDeviceStop(aggregateID, ioProcID)
            if let ioProcID { AudioDeviceDestroyIOProcID(aggregateID, ioProcID) }
            AudioHardwareDestroyAggregateDevice(aggregateID)
        }
        if tapID.isValid { AudioHardwareDestroyProcessTap(tapID) }
        ioProcID = nil
        aggregateID = .unknown
        tapID = .unknown
    }

    deinit { stop() }

    private func makeTapDescription() -> CATapDescription {
        let description: CATapDescription
        switch target {
        case .apps(let bundleIDs):
            description = CATapDescription(monoMixdownOfProcesses: [])
            description.bundleIDs = bundleIDs.flatMap { [$0, "\($0).helper"] }
            description.isProcessRestoreEnabled = true
        case .allSystemAudio:
            let ownProcess = AudioObjectID.processObject(for: ProcessInfo.processInfo.processIdentifier)
            description = CATapDescription(monoGlobalTapButExcludeProcesses: ownProcess.map { [$0] } ?? [])
        }
        description.uuid = UUID()
        description.name = "Chitragupta"
        description.isPrivate = true
        description.muteBehavior = .unmuted
        return description
    }
}
