// Apple's own mixer for placed sounds, without a device: what reaches the left and the right ear from each direction, for headphones and for the Mac's own loudspeakers?
import AudioToolbox
import Foundation

setvbuf(stdout, nil, _IONBF, 0)
let n = 48000, block = 512
var seed: UInt64 = 7
let noise: [Float] = (0..<n).map { _ in seed = seed &* 6364136223846793005 &+ 1442695040888963407; return (Float(seed >> 40) / Float(1 << 24) - 0.5) * 0.25 }
final class Source { var at = 0 }

func render(_ type: UInt32, _ algorithm: UInt32, _ az: Float, _ el: Float) -> ([Float], [Float], Double)? {
    var d = AudioComponentDescription(componentType: kAudioUnitType_Mixer, componentSubType: kAudioUnitSubType_SpatialMixer, componentManufacturer: kAudioUnitManufacturer_Apple, componentFlags: 0, componentFlagsMask: 0)
    var made: AudioUnit?
    AudioComponentInstanceNew(AudioComponentFindNext(nil, &d)!, &made)
    let u = made!
    func set<T>(_ id: AudioUnitPropertyID, _ scope: AudioUnitScope, _ v: T) -> OSStatus { var v = v; return AudioUnitSetProperty(u, id, scope, 0, &v, UInt32(MemoryLayout<T>.size)) }
    func pcm(_ ch: UInt32) -> AudioStreamBasicDescription { AudioStreamBasicDescription(mSampleRate: 48000, mFormatID: kAudioFormatLinearPCM, mFormatFlags: kAudioFormatFlagsNativeFloatPacked | kAudioFormatFlagIsNonInterleaved, mBytesPerPacket: 4, mFramesPerPacket: 1, mBytesPerFrame: 4, mChannelsPerFrame: ch, mBitsPerChannel: 32, mReserved: 0) }
    var e = [set(kAudioUnitProperty_ElementCount, kAudioUnitScope_Input, UInt32(1))]
    e.append(set(kAudioUnitProperty_StreamFormat, kAudioUnitScope_Input, pcm(1)))
    e.append(set(kAudioUnitProperty_StreamFormat, kAudioUnitScope_Output, pcm(2)))
    e.append(set(kAudioUnitProperty_SpatialMixerOutputType, kAudioUnitScope_Global, type))
    e.append(set(kAudioUnitProperty_SpatializationAlgorithm, kAudioUnitScope_Input, algorithm))
    e.append(set(kAudioUnitProperty_SpatialMixerSourceMode, kAudioUnitScope_Input, UInt32(2)))
    e.append(set(kAudioUnitProperty_MaximumFramesPerSlice, kAudioUnitScope_Global, UInt32(block)))
    let src = Source()
    e.append(set(kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input, AURenderCallbackStruct(inputProc: { ref, _, _, _, count, data in
        let s = Unmanaged<Source>.fromOpaque(ref).takeUnretainedValue(), p = UnsafeMutableAudioBufferListPointer(data!)[0].mData!.assumingMemoryBound(to: Float.self)
        for i in 0..<Int(count) { p[i] = s.at < n ? noise[s.at] : 0; s.at += 1 }
        return 0
    }, inputProcRefCon: Unmanaged.passUnretained(src).toOpaque())))
    e.append(AudioUnitInitialize(u))
    for (p, v) in [(kSpatialMixerParam_Azimuth, az), (kSpatialMixerParam_Elevation, el), (kSpatialMixerParam_Distance, 1)] { e.append(AudioUnitSetParameter(u, p, kAudioUnitScope_Input, 0, v, 0)) }
    if e.contains(where: { $0 != 0 }) { print("  setup", type, algorithm, e); if e[8] != 0 { return nil } }
    var lat = 0.0, z = UInt32(8)
    AudioUnitGetProperty(u, kAudioUnitProperty_Latency, kAudioUnitScope_Global, 0, &lat, &z)
    var l = [Float](repeating: 0, count: n), r = l
    for at in stride(from: 0, to: n - block, by: block) {
        var flags = AudioUnitRenderActionFlags(), t = AudioTimeStamp()
        t.mSampleTime = Double(at); t.mFlags = .sampleTimeValid
        l.withUnsafeMutableBufferPointer { lp in r.withUnsafeMutableBufferPointer { rp in
            let list = AudioBufferList.allocate(maximumBuffers: 2)
            list[0] = AudioBuffer(mNumberChannels: 1, mDataByteSize: UInt32(block * 4), mData: lp.baseAddress! + at)
            list[1] = AudioBuffer(mNumberChannels: 1, mDataByteSize: UInt32(block * 4), mData: rp.baseAddress! + at)
            AudioUnitRender(u, &flags, &t, 0, UInt32(block), list.unsafeMutablePointer)
            free(list.unsafeMutablePointer)
        } }
    }
    AudioComponentInstanceDispose(u)
    return (l, r, lat)
}
// Loudness in bands: 250-1000, 1000-4000, 4000-7000, 7000-10000, 10000-16000 Hz
let edges = [250.0, 1000, 4000, 7000, 10000, 16000]
func bands(_ x: [Float]) -> [Double] {
    let size = 2048
    var sum = [Double](repeating: 0, count: 5)
    let dft = FFT(size)
    for at in stride(from: 8192, to: n - size - block, by: size) {
        for (k, p) in dft.power(Array(x[at..<at + size])).enumerated() { let hz = Double(k) * 48000 / Double(size); for b in 0..<5 where hz >= edges[b] && hz < edges[b + 1] { sum[b] += p } }
    }
    return sum.map { 10 * log10($0 + 1e-12) }
}
import Accelerate
final class FFT {
    let n: Int, setup: vDSP.FFT<DSPSplitComplex>, win: [Float]
    init(_ n: Int) { self.n = n; setup = vDSP.FFT(log2n: vDSP_Length(log2(Double(n))), radix: .radix2, ofType: DSPSplitComplex.self)!; win = vDSP.window(ofType: Float.self, usingSequence: .hanningDenormalized, count: n, isHalfWindow: false) }
    func power(_ x: [Float]) -> [Double] {
        let y = vDSP.multiply(x, win)
        var a = (0..<n / 2).map { y[2 * $0] }, b = (0..<n / 2).map { y[2 * $0 + 1] }
        return a.withUnsafeMutableBufferPointer { ap in b.withUnsafeMutableBufferPointer { bp in
            var s = DSPSplitComplex(realp: ap.baseAddress!, imagp: bp.baseAddress!)
            setup.forward(input: s, output: &s)
            return (0..<n / 2).map { Double(s.realp[$0] * s.realp[$0] + s.imagp[$0] * s.imagp[$0]) / Double(n) }
        } }
    }
}
// How much later the right ear hears it, in samples
func lag(_ l: [Float], _ r: [Float]) -> Int {
    (-60...60).max { a, b in
        func c(_ d: Int) -> Float { var s: Float = 0; for i in stride(from: 9000, to: 30000, by: 1) { s += l[i] * r[i + d] }; return abs(s) }
        return c(a) < c(b)
    }!
}
for (label, type) in [("headphones", UInt32(1)), ("built-in speakers", 2), ("external speakers", 3)] {
    for (an, algo) in [("use output type", UInt32(7)), ("HRTFHQ", 6)] where type == 1 || algo == 7 {
        print(label, "-", an)
        for (dir, az, el) in [("front", Float(0), Float(0)), ("front left 30", -30, 0), ("left 90", -90, 0), ("behind left 135", -135, 0), ("behind", 180, 0), ("above front left 45/45", -45, 45), ("above 90", 0, 90), ("above behind left 135/45", -135, 45)] {
            guard let (l, r, lat) = render(type, algo, az, el) else { break }
            let a = bands(l), b = bands(r)
            print(String(format: "  %-26@ L %@ | R %@ | right ear later by %d samples, latency %.1f ms", dir as NSString, a.map { String(format: "%5.1f", $0) }.joined(separator: " "), b.map { String(format: "%5.1f", $0) }.joined(separator: " "), lag(l, r), lat * 1000))
        }
    }
}
