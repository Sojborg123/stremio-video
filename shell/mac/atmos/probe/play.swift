// Plays a film's E-AC-3 through Apple on a virtual device and records what arrives there.   play player|ec-3|ec+3|ordinary FILE DEVICE CHANNELS SECONDS
import AVFoundation
import CoreAudio

setvbuf(stdout, nil, _IONBF, 0)
let a = CommandLine.arguments, mode = a[1], url = URL(fileURLWithPath: a[2]), seconds = Double(a[5])!
func get<T>(_ id: AudioObjectID, _ sel: AudioObjectPropertySelector, _ start: T, scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> T {
    var v = start, n = UInt32(MemoryLayout<T>.size), at = AudioObjectPropertyAddress(mSelector: sel, mScope: scope, mElement: 0)
    AudioObjectGetPropertyData(id, &at, 0, nil, &n, &v); return v
}
var at = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices, mScope: kAudioObjectPropertyScopeGlobal, mElement: 0), n: UInt32 = 0
AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &at, 0, nil, &n)
var ids = [AudioObjectID](repeating: 0, count: Int(n) / 4)
AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &at, 0, nil, &n, &ids)
func text(_ id: AudioObjectID, _ sel: AudioObjectPropertySelector) -> String { get(id, sel, "" as CFString) as String }
guard let dev = ids.first(where: { text($0, kAudioObjectPropertyName) == a[3] }) else { print("no device", ids.map { text($0, kAudioObjectPropertyName) }); exit(1) }
// 7.1.4, as descriptions: the device has more channels than any layout with a name
let labels: [AudioChannelLabel] = [1, 2, 3, 4, 5, 6, 33, 34, 13, 15, 52, 54], outs = Int(a[4])!
let size = MemoryLayout<AudioChannelLayout>.size + (outs - 1) * MemoryLayout<AudioChannelDescription>.stride
let layout = UnsafeMutableRawPointer.allocate(byteCount: size, alignment: 16); memset(layout, 0, size)
layout.assumingMemoryBound(to: AudioChannelLayout.self).pointee.mNumberChannelDescriptions = UInt32(outs)
for i in 0..<outs { (layout + 12 + i * MemoryLayout<AudioChannelDescription>.stride).storeBytes(of: i < labels.count ? labels[i] : kAudioChannelLabel_Unused, as: UInt32.self) }
at = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyPreferredChannelLayout, mScope: kAudioDevicePropertyScopeOutput, mElement: 0)
let set = AudioObjectSetPropertyData(dev, &at, 0, nil, UInt32(size), layout)
var back = [UInt8](repeating: 0, count: 2048); n = 2048
AudioObjectGetPropertyData(dev, &at, 0, nil, &n, &back)
print("layout set", set, "now", (0..<outs).map { c in back.withUnsafeBytes { $0.load(fromByteOffset: 12 + c * 20, as: UInt32.self) } })
var d = dev
at = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice, mScope: kAudioObjectPropertyScopeGlobal, mElement: 0)
print("default", AudioObjectSetPropertyData(AudioObjectID(kAudioObjectSystemObject), &at, 0, nil, 4, &d))

// Record
final class Tape { var x = [Float](), ch = 0; let lock = NSLock() }
let tape = Tape(); tape.x.reserveCapacity(48000 * 16 * Int(seconds + 3))
var proc: AudioDeviceIOProcID?
AudioDeviceCreateIOProcIDWithBlock(&proc, dev, nil) { _, input, _, _, _ in
    let b = input.pointee.mBuffers
    guard let m = b.mData else { return }
    tape.lock.lock(); tape.ch = Int(b.mNumberChannels)
    tape.x.append(contentsOf: UnsafeBufferPointer(start: m.assumingMemoryBound(to: Float.self), count: Int(b.mDataByteSize) / 4)); tape.lock.unlock()
}
print("record", AudioDeviceStart(dev, proc), "microphone allowed", AVCaptureDevice.authorizationStatus(for: .audio).rawValue)

let uid = text(dev, kAudioDevicePropertyDeviceUID), asset = AVURLAsset(url: url)
var keep: [Any] = []
if mode == "player" {
    let item = AVPlayerItem(asset: asset); item.allowedAudioSpatializationFormats = .monoStereoAndMultichannel
    let p = AVPlayer(playerItem: item); p.audioOutputDeviceUniqueID = uid; p.play(); keep = [p]
} else {
    let track = try await asset.loadTracks(withMediaType: .audio)[0]
    let r = try AVAssetReader(asset: asset), o = AVAssetReaderTrackOutput(track: track, outputSettings: nil)
    r.add(o); r.startReading()
    let ren = AVSampleBufferAudioRenderer(), sync = AVSampleBufferRenderSynchronizer()
    ren.allowedAudioSpatializationFormats = .monoStereoAndMultichannel; ren.audioOutputDeviceUniqueID = uid; sync.addRenderer(ren)
    var other: CMAudioFormatDescription?
    if mode == "ec+3" {
        var f = AudioStreamBasicDescription(mSampleRate: 48000, mFormatID: 0x65632b33, mFormatFlags: 0, mBytesPerPacket: 0, mFramesPerPacket: 1536, mBytesPerFrame: 0, mChannelsPerFrame: 16, mBitsPerChannel: 0, mReserved: 0)
        var l = AudioChannelLayout(); l.mChannelLayoutTag = kAudioChannelLayoutTag_Atmos_9_1_6
        let cookie = (try await track.load(.formatDescriptions))[0].withUnsafe { d -> Data in var z = 0; let p = CMAudioFormatDescriptionGetMagicCookie(d, sizeOut: &z); return p.map { Data(bytes: $0, count: z) } ?? Data() }
        print("description", cookie.withUnsafeBytes { CMAudioFormatDescriptionCreate(allocator: nil, asbd: &f, layoutSize: MemoryLayout<AudioChannelLayout>.size, layout: &l, magicCookieSize: cookie.count, magicCookie: $0.baseAddress, extensions: nil, formatDescriptionOut: &other) })
    }
    var fed = 0
    while fed < Int((seconds + 2) * 48000 / 1536), let s = o.copyNextSampleBuffer() {
        fed += CMSampleBufferGetNumSamples(s)
        if let other, let b = CMSampleBufferGetDataBuffer(s) {
            let k = CMSampleBufferGetNumSamples(s), sizes = (0..<k).map { CMSampleBufferGetSampleSize(s, at: $0) }
            var t = CMSampleTimingInfo(duration: CMTime(value: 1536, timescale: 48000), presentationTimeStamp: CMSampleBufferGetPresentationTimeStamp(s), decodeTimeStamp: .invalid), made: CMSampleBuffer?
            CMSampleBufferCreateReady(allocator: nil, dataBuffer: b, formatDescription: other, sampleCount: k, sampleTimingEntryCount: 1, sampleTimingArray: &t, sampleSizeEntryCount: k, sampleSizeArray: sizes, sampleBufferOut: &made)
            if let made { ren.enqueue(made) }
        } else { ren.enqueue(s) }
    }
    sync.setRate(1, time: .zero); keep = [ren, sync]
}
try await Task.sleep(for: .seconds(seconds + 1))
if let p = keep[0] as? AVPlayer { print("player", p.status.rawValue, p.currentTime().seconds, p.currentItem?.error as Any) }
if let r = keep[0] as? AVSampleBufferAudioRenderer { print("renderer", r.status.rawValue, r.error as Any) }
AudioDeviceStop(dev, proc)
tape.lock.lock()
let ch = max(1, tape.ch), x = tape.x
print(mode, "recorded", x.count / ch / 48000, "s,", ch, "channels")
for from in stride(from: 0, to: x.count / ch, by: 48000) {
    let to = min(from + 48000, x.count / ch)
    let db = (0..<min(ch, 16)).map { c -> String in var e = 0.0; for i in from..<to { let v = Double(x[i * ch + c]); e += v * v }; let v = 10 * log10(e / 48000 + 1e-12); return v < -90 ? "   ." : String(format: "%4.0f", v) }
    print(String(format: "%3d", from / 48000), db.joined(separator: " "))
}
exit(0)
extension CMFormatDescription { func withUnsafe<T>(_ f: (CMFormatDescription) -> T) -> T { f(self) } }
