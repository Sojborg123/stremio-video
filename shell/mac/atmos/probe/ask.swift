// What does Apple's own software make of Atmos in E-AC-3?  ask FILE.mp4
import AVFoundation
import AudioToolbox

setvbuf(stdout, nil, _IONBF, 0)
func cc(_ s: String) -> UInt32 { s.utf8.reduce(0) { $0 << 8 | UInt32($1) } }
func name(_ v: UInt32) -> String { String(bytes: [24, 16, 8, 0].map { UInt8(v >> $0 & 255) }, encoding: .ascii) ?? "\(v)" }

// 1. Decoders
var size: UInt32 = 0
AudioFormatGetPropertyInfo(kAudioFormatProperty_DecodeFormatIDs, 0, nil, &size)
var ids = [UInt32](repeating: 0, count: Int(size) / 4)
AudioFormatGetProperty(kAudioFormatProperty_DecodeFormatIDs, 0, nil, &size, &ids)
print("decodes:", ids.map(name).joined(separator: " "))
for f in ["ec-3", "ec+3", "ac-3", "trhd", "mlpa"] {
    var id = cc(f), n: UInt32 = 0
    let e = AudioFormatGetPropertyInfo(kAudioFormatProperty_Decoders, 4, &id, &n)
    print("decoders of", f, e == 0 ? Int(n) / MemoryLayout<AudioClassDescription>.size : -1)
}

// 2. What the file says it is
let url = URL(fileURLWithPath: CommandLine.arguments[1])
let asset = AVURLAsset(url: url)
let track = try await asset.loadTracks(withMediaType: .audio)[0]
for d in try await track.load(.formatDescriptions) {
    print("track:", name(CMFormatDescriptionGetMediaSubType(d)), CMAudioFormatDescriptionGetStreamBasicDescription(d)!.pointee)
    var n = 0
    if let list = CMAudioFormatDescriptionGetFormatList(d, sizeOut: &n) {
        for i in 0..<(n / MemoryLayout<AudioFormatListItem>.size) { print("  as", name(list[i].mASBD.mFormatID), list[i].mASBD.mChannelsPerFrame, "channels, layout", list[i].mChannelLayoutTag >> 16, list[i].mChannelLayoutTag & 65535) }
    }
}

// 3. Undecoded in, many loudspeakers out: is anything above the head?
func levels(_ b: [Float], _ ch: Int) -> String {
    (0..<ch).map { c in
        var e = 0.0
        for i in stride(from: c, to: b.count, by: ch) { e += Double(b[i] * b[i]) }
        return String(format: "%.1f", 10 * log10(e / Double(max(1, b.count / ch)) + 1e-12))
    }.joined(separator: " ")
}
let tags: [(String, AudioChannelLayoutTag)] = [("5.1", kAudioChannelLayoutTag_MPEG_5_1_A), ("Atmos 5.1.4", kAudioChannelLayoutTag_Atmos_5_1_4), ("Atmos 7.1.4", kAudioChannelLayoutTag_Atmos_7_1_4), ("Atmos 9.1.6", kAudioChannelLayoutTag_Atmos_9_1_6)]
final class Feed { var packets: [Data] = [], at = 0, mem = UnsafeMutableRawPointer.allocate(byteCount: 65536, alignment: 16), desc = UnsafeMutablePointer<AudioStreamPacketDescription>.allocate(capacity: 1) }
let feed = Feed()
do {
    let r = try AVAssetReader(asset: asset), o = AVAssetReaderTrackOutput(track: track, outputSettings: nil)
    r.add(o); r.startReading()
    while let s = o.copyNextSampleBuffer() {
        guard let b = CMSampleBufferGetDataBuffer(s) else { continue }
        var at = 0
        for i in 0..<CMSampleBufferGetNumSamples(s) {
            let z = CMSampleBufferGetSampleSize(s, at: i)
            var d = Data(count: z)
            _ = d.withUnsafeMutableBytes { CMBlockBufferCopyDataBytes(b, atOffset: at, dataLength: z, destination: $0.baseAddress!) }
            feed.packets.append(d); at += z
        }
    }
}
print("packets", feed.packets.count, "bytes each", feed.packets[0].count)
for (label, tag) in tags {
    for (source, inTag) in [("ec-3", kAudioChannelLayoutTag_MPEG_5_1_A), ("ec+3", tag)] {
        let ch = Int(tag & 0xffff)
        var inn = AudioStreamBasicDescription(mSampleRate: 48000, mFormatID: cc(source), mFormatFlags: 0, mBytesPerPacket: 0, mFramesPerPacket: 1536, mBytesPerFrame: 0, mChannelsPerFrame: inTag & 0xffff, mBitsPerChannel: 0, mReserved: 0)
        var out = AudioStreamBasicDescription(mSampleRate: 48000, mFormatID: kAudioFormatLinearPCM, mFormatFlags: kAudioFormatFlagsNativeFloatPacked, mBytesPerPacket: UInt32(4 * ch), mFramesPerPacket: 1, mBytesPerFrame: UInt32(4 * ch), mChannelsPerFrame: UInt32(ch), mBitsPerChannel: 32, mReserved: 0)
        var made: AudioConverterRef?
        let e = AudioConverterNew(&inn, &out, &made)
        guard e == 0, let conv = made else { print(label, "from", source, "converter says", name(UInt32(bitPattern: e)), e); continue }
        var il = AudioChannelLayout(), ol = AudioChannelLayout(); il.mChannelLayoutTag = inTag; ol.mChannelLayoutTag = tag
        let size = UInt32(MemoryLayout<AudioChannelLayout>.size)
        let le = (AudioConverterSetProperty(conv, kAudioConverterInputChannelLayout, size, &il), AudioConverterSetProperty(conv, kAudioConverterOutputChannelLayout, size, &ol))
        feed.at = 0
        var all = [Float](), err: OSStatus = 0
        let buf = UnsafeMutablePointer<Float>.allocate(capacity: 1536 * ch)
        let began = clock()
        while all.count < 60 * 48000 * ch {
            var n: UInt32 = 1536
            var list = AudioBufferList(mNumberBuffers: 1, mBuffers: AudioBuffer(mNumberChannels: UInt32(ch), mDataByteSize: UInt32(1536 * ch * 4), mData: buf))
            err = AudioConverterFillComplexBuffer(conv, { _, count, io, pd, user in
                let f = Unmanaged<Feed>.fromOpaque(user!).takeUnretainedValue()
                guard f.at < f.packets.count else { count.pointee = 0; return 0 }
                let d = f.packets[f.at]; f.at += 1
                d.copyBytes(to: f.mem.assumingMemoryBound(to: UInt8.self), count: d.count)
                f.desc.pointee = AudioStreamPacketDescription(mStartOffset: 0, mVariableFramesInPacket: 0, mDataByteSize: UInt32(d.count))
                count.pointee = 1
                io.pointee.mBuffers.mData = f.mem; io.pointee.mBuffers.mDataByteSize = UInt32(d.count)
                pd?.pointee = f.desc
                return 0
            }, Unmanaged.passUnretained(feed).toOpaque(), &n, &list, nil)
            if err != 0 || n == 0 { break }
            all.append(contentsOf: UnsafeBufferPointer(start: buf, count: Int(n) * ch))
        }
        print(label, "from", source, "layouts", le, "ends", err, "after", all.count / ch / 48000, "s, processor", String(format: "%.2f s", Double(clock() - began) / 1e6), "| dB:", levels(all, ch))
        AudioConverterDispose(conv)
    }
}

// 4. The reader of AVFoundation, asked for the same
for (label, tag) in tags {
    var l = AudioChannelLayout(); l.mChannelLayoutTag = tag
    let ch = Int(tag & 0xffff)
    let r = try AVAssetReader(asset: asset)
    r.timeRange = CMTimeRange(start: .zero, duration: CMTime(seconds: 60, preferredTimescale: 48000))
    let o = AVAssetReaderTrackOutput(track: track, outputSettings: [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 48000, AVNumberOfChannelsKey: ch, AVLinearPCMBitDepthKey: 32, AVLinearPCMIsFloatKey: true,
        AVLinearPCMIsNonInterleaved: false, AVLinearPCMIsBigEndianKey: false, AVChannelLayoutKey: Data(bytes: &l, count: MemoryLayout<AudioChannelLayout>.size)])
    guard r.canAdd(o) else { print("reader", label, "cannot"); continue }
    r.add(o); r.startReading()
    var all = [Float]()
    while let s = o.copyNextSampleBuffer() {
        guard let b = CMSampleBufferGetDataBuffer(s) else { continue }
        var part = [Float](repeating: 0, count: CMBlockBufferGetDataLength(b) / 4)
        CMBlockBufferCopyDataBytes(b, atOffset: 0, dataLength: part.count * 4, destination: &part); all += part
    }
    print("reader", label, r.status.rawValue, r.error.map { "\($0)" } ?? "", "| dB:", levels(all, ch))
}

// 5. What the two players say
let item = AVPlayerItem(asset: asset), player = AVPlayer(playerItem: item)
print("AVPlayerItem allowed formats", item.allowedAudioSpatializationFormats)
player.play(); try await Task.sleep(for: .seconds(4))
print("AVPlayer", item.status.rawValue, player.timeControlStatus.rawValue, item.currentTime().seconds, item.error as Any, "at", player.audioOutputDeviceUniqueID as Any)
player.pause()
let ren = AVSampleBufferAudioRenderer(), sync = AVSampleBufferRenderSynchronizer()
sync.addRenderer(ren)
print("renderer allowed formats", ren.allowedAudioSpatializationFormats)
let r = try AVAssetReader(asset: asset), o = AVAssetReaderTrackOutput(track: track, outputSettings: nil)
r.add(o); r.startReading()
for _ in 0..<200 { if let s = o.copyNextSampleBuffer() { ren.enqueue(s) } }
sync.setRate(1, time: .zero); try await Task.sleep(for: .seconds(4))
print("renderer", ren.status.rawValue, ren.error as Any, "clock", sync.currentTime().seconds)
