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
var file: ExtAudioFileRef?
print("open", ExtAudioFileOpenURL(url as CFURL, &file))

// 3. Undecoded in, 12 loudspeakers out: is anything above the head?
func levels(_ b: [Float], _ ch: Int) -> String {
    (0..<ch).map { c in
        var e = 0.0
        for i in stride(from: c, to: b.count, by: ch) { e += Double(b[i] * b[i]) }
        return String(format: "%.1f", 10 * log10(e / Double(max(1, b.count / ch)) + 1e-12))
    }.joined(separator: " ")
}
let tags: [(String, AudioChannelLayoutTag)] = [("5.1", kAudioChannelLayoutTag_MPEG_5_1_A), ("Atmos 5.1.2", kAudioChannelLayoutTag_Atmos_5_1_2), ("Atmos 5.1.4", kAudioChannelLayoutTag_Atmos_5_1_4),
    ("Atmos 7.1.4", kAudioChannelLayoutTag_Atmos_7_1_4), ("Atmos 9.1.6", kAudioChannelLayoutTag_Atmos_9_1_6)]
for (label, tag) in tags {
    let ch = Int(tag & 0xffff)
    for source in ["as it is", "ec+3", "ec-3"] {
        do {
            let reader = try AVAssetReader(asset: asset)
            reader.timeRange = CMTimeRange(start: .zero, duration: CMTime(seconds: 120, preferredTimescale: 48000))
            let raw = AVAssetReaderTrackOutput(track: track, outputSettings: nil)
            reader.add(raw)
            guard reader.startReading(), let first = raw.copyNextSampleBuffer(), let fd = CMSampleBufferGetFormatDescription(first) else { print(label, "no start", reader.error as Any); continue }
            var inn = CMAudioFormatDescriptionGetStreamBasicDescription(fd)!.pointee
            if source != "as it is" { inn.mFormatID = cc(source) }
            var out = AudioStreamBasicDescription(mSampleRate: 48000, mFormatID: kAudioFormatLinearPCM, mFormatFlags: kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked,
                mBytesPerPacket: UInt32(4 * ch), mFramesPerPacket: 1, mBytesPerFrame: UInt32(4 * ch), mChannelsPerFrame: UInt32(ch), mBitsPerChannel: 32, mReserved: 0)
            var conv: AudioConverterRef?
            let e = AudioConverterNew(&inn, &out, &conv)
            guard e == 0, let conv else { print(label, source, "converter", e); continue }
            var ol = AudioChannelLayout(); ol.mChannelLayoutTag = tag
            let le = AudioConverterSetProperty(conv, kAudioConverterOutputChannelLayout, UInt32(MemoryLayout<AudioChannelLayout>.size), &ol)
            final class Feed { var out: AVAssetReaderTrackOutput; var next: CMSampleBuffer?; var data = UnsafeMutableRawPointer.allocate(byteCount: 1 << 20, alignment: 16); var descs = UnsafeMutablePointer<AudioStreamPacketDescription>.allocate(capacity: 4096)
                init(_ o: AVAssetReaderTrackOutput, _ n: CMSampleBuffer) { out = o; next = n } }
            let feed = Feed(raw, first)
            var all = [Float](), err: OSStatus = 0
            var buf = [Float](repeating: 0, count: 1536 * ch)
            while all.count < 110 * 48000 * ch {
                var n: UInt32 = 1536
                err = buf.withUnsafeMutableBytes { p in
                    var list = AudioBufferList(mNumberBuffers: 1, mBuffers: AudioBuffer(mNumberChannels: UInt32(ch), mDataByteSize: UInt32(p.count), mData: p.baseAddress))
                    return AudioConverterFillComplexBuffer(conv, { _, count, io, pd, user in
                        let f = Unmanaged<Feed>.fromOpaque(user!).takeUnretainedValue()
                        guard let s = f.next else { count.pointee = 0; return 0 }
                        let packets = CMSampleBufferGetNumSamples(s), block = CMSampleBufferGetDataBuffer(s)!
                        let bytes = CMBlockBufferGetDataLength(block)
                        CMBlockBufferCopyDataBytes(block, atOffset: 0, dataLength: bytes, destination: f.data)
                        var at = 0
                        for i in 0..<packets { let z = CMSampleBufferGetSampleSize(s, at: i); f.descs[i] = AudioStreamPacketDescription(mStartOffset: Int64(at), mVariableFramesInPacket: 0, mDataByteSize: UInt32(z)); at += z }
                        count.pointee = UInt32(packets)
                        io.pointee.mBuffers.mData = f.data; io.pointee.mBuffers.mDataByteSize = UInt32(bytes)
                        pd?.pointee = f.descs
                        f.next = f.out.copyNextSampleBuffer()
                        return 0
                    }, Unmanaged.passUnretained(feed).toOpaque(), &n, &list, nil)
                }
                if err != 0 || n == 0 { break }
                all.append(contentsOf: buf[0..<(Int(n) * ch)])
            }
            print(label, source, "layout", le, "end", err, "seconds", all.count / ch / 48000, "| dB:", levels(all, ch))
            AudioConverterDispose(conv)
        } catch { print(label, source, error) }
    }
}

// 4. The reader of AVFoundation, asked for the same
for (label, tag) in tags {
    var l = AudioChannelLayout(); l.mChannelLayoutTag = tag
    let ch = Int(tag & 0xffff)
    let r = try AVAssetReader(asset: asset)
    let o = AVAssetReaderTrackOutput(track: track, outputSettings: [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 48000, AVNumberOfChannelsKey: ch, AVLinearPCMBitDepthKey: 32, AVLinearPCMIsFloatKey: true,
        AVLinearPCMIsNonInterleaved: false, AVLinearPCMIsBigEndianKey: false, AVChannelLayoutKey: Data(bytes: &l, count: MemoryLayout<AudioChannelLayout>.size)])
    guard r.canAdd(o) else { print("reader", label, "cannot"); continue }
    r.add(o); r.startReading()
    var all = [Float]()
    while let s = o.copyNextSampleBuffer(), let b = CMSampleBufferGetDataBuffer(s), all.count < 110 * 48000 * ch {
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
