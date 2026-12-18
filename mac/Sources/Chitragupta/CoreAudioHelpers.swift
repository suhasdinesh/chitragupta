// Core Audio property helpers.
// Adapted from AudioCap by Guilherme Rambo (https://github.com/insidegui/AudioCap), BSD-2-Clause.

import AudioToolbox
import Foundation

struct CaptureError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

extension AudioObjectID {
    static let system = AudioObjectID(kAudioObjectSystemObject)
    static let unknown = kAudioObjectUnknown

    var isValid: Bool { self != .unknown }

    static func defaultSystemOutputDevice() throws -> AudioDeviceID {
        try AudioObjectID.system.read(kAudioHardwarePropertyDefaultSystemOutputDevice, defaultValue: AudioDeviceID.unknown)
    }

    /// The Core Audio process object for a PID, or nil if that process has not touched audio yet.
    static func processObject(for pid: pid_t) -> AudioObjectID? {
        let object = try? AudioObjectID.system.read(
            kAudioHardwarePropertyTranslatePIDToProcessObject,
            defaultValue: AudioObjectID.unknown,
            qualifier: pid
        )
        guard let object, object.isValid else { return nil }
        return object
    }

    /// The Mac's built-in output (speakers/headphone jack): a steady clock for process taps, unlike Bluetooth
    /// headsets in call mode, which never start the tap's I/O.
    static func builtInOutputDevice() -> AudioDeviceID? {
        var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices,
                                                 mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(AudioObjectID.system, &address, 0, nil, &size) == noErr else { return nil }
        var devices = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
        guard AudioObjectGetPropertyData(AudioObjectID.system, &address, 0, nil, &size, &devices) == noErr else { return nil }
        return devices.first { device in
            let transport: UInt32 = (try? device.read(kAudioDevicePropertyTransportType, defaultValue: UInt32(0))) ?? 0
            var streams = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreams,
                                                     mScope: kAudioObjectPropertyScopeOutput, mElement: kAudioObjectPropertyElementMain)
            var streamSize: UInt32 = 0
            AudioObjectGetPropertyDataSize(device, &streams, 0, nil, &streamSize)
            return transport == kAudioDeviceTransportTypeBuiltIn && streamSize > 0
        }
    }

    func readDeviceUID() throws -> String {
        try read(kAudioDevicePropertyDeviceUID, defaultValue: "" as CFString) as String
    }

    func readTapFormat() throws -> AudioStreamBasicDescription {
        try read(kAudioTapPropertyFormat, defaultValue: AudioStreamBasicDescription())
    }

    func read<T>(_ selector: AudioObjectPropertySelector, defaultValue: T) throws -> T {
        var address = Self.address(selector)
        return try read(&address, defaultValue: defaultValue, qualifierSize: 0, qualifier: nil)
    }

    func read<T, Q>(_ selector: AudioObjectPropertySelector, defaultValue: T, qualifier: Q) throws -> T {
        var address = Self.address(selector)
        var inQualifier = qualifier
        let size = UInt32(MemoryLayout<Q>.size(ofValue: qualifier))
        return try withUnsafeMutablePointer(to: &inQualifier) { pointer in
            try read(&address, defaultValue: defaultValue, qualifierSize: size, qualifier: pointer)
        }
    }

    private static func address(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(
            mSelector: selector,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
    }

    private func read<T>(
        _ address: inout AudioObjectPropertyAddress,
        defaultValue: T,
        qualifierSize: UInt32,
        qualifier: UnsafeRawPointer?
    ) throws -> T {
        var size: UInt32 = 0
        var err = AudioObjectGetPropertyDataSize(self, &address, qualifierSize, qualifier, &size)
        guard err == noErr else { throw CaptureError("Reading size of property \(address.mSelector) failed: \(err)") }

        var value = defaultValue
        err = withUnsafeMutablePointer(to: &value) { pointer in
            AudioObjectGetPropertyData(self, &address, qualifierSize, qualifier, &size, pointer)
        }
        guard err == noErr else { throw CaptureError("Reading property \(address.mSelector) failed: \(err)") }
        return value
    }
}
