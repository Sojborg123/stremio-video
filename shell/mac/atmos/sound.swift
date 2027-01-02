// Sounds with places in, two ears or two loudspeakers out. Apple's spatial mixer does the placing: one for headphones and one for the loudspeakers of this Mac, both always ready.
import AudioToolbox
import CoreAudio
import Synchronization

enum Output: Int { case headphones = 0, speakers = 1 }

let most = 16, rate = 48000, piece = 512, room = 1 << 17   // sounds, samples a second, samples per step, samples that wait at most
let placed = 32                                            // a sound can be somewhere else every so many samples

/// Nothing: a receiver, a television or other loudspeakers. They get the sound from the player as before.
func output(transport: UInt32, source: UInt32, terminal: UInt32) -> Output? {
    let headphones = source == 0x6864706e /* hdpn */ || terminal == kAudioStreamTerminalTypeHeadphones
    switch transport {
    case kAudioDeviceTransportTypeBuiltIn: return headphones ? .headphones : .speakers
    case kAudioDeviceTransportTypeHDMI, kAudioDeviceTransportTypeDisplayPort, kAudioDeviceTransportTypeAirPlay: return nil
    default: return terminal == kAudioStreamTerminalTypeSpeaker ? nil : .headphones
    }
}

/// One of Apple's mixers with 16 inputs.
final class Mixer {
    let unit: AudioUnit
    let feed: UnsafeMutablePointer<Float>   // 16 x piece

    init?(_ output: Output) {
        feed = .allocate(capacity: most * piece); feed.initialize(repeating: 0, count: most * piece)
        var d = AudioComponentDescription(componentType: kAudioUnitType_Mixer, componentSubType: kAudioUnitSubType_SpatialMixer, componentManufacturer: kAudioUnitManufacturer_Apple, componentFlags: 0, componentFlagsMask: 0)
        var made: AudioUnit?
        guard let c = AudioComponentFindNext(nil, &d), AudioComponentInstanceNew(c, &made) == 0, let made else { return nil }
        unit = made
        func set<T>(_ id: AudioUnitPropertyID, _ scope: AudioUnitScope, _ bus: Int, _ value: T) -> Bool {
            withUnsafePointer(to: value) { AudioUnitSetProperty(made, id, scope, UInt32(bus), $0, UInt32(MemoryLayout<T>.size)) } == 0
        }
        var ok = set(kAudioUnitProperty_ElementCount, kAudioUnitScope_Input, 0, UInt32(most))
            && set(kAudioUnitProperty_StreamFormat, kAudioUnitScope_Output, 0, pcm(2))
            && set(kAudioUnitProperty_SpatialMixerOutputType, kAudioUnitScope_Global, 0, output == .headphones ? AUSpatialMixerOutputType.spatialMixerOutputType_Headphones : .spatialMixerOutputType_BuiltInSpeakers)
            && set(kAudioUnitProperty_MaximumFramesPerSlice, kAudioUnitScope_Global, 0, UInt32(piece))
        for bus in 0..<most {
            ok = ok && set(kAudioUnitProperty_StreamFormat, kAudioUnitScope_Input, bus, pcm(1))
                && set(kAudioUnitProperty_SpatializationAlgorithm, kAudioUnitScope_Input, bus, AUSpatializationAlgorithm.spatializationAlgorithm_UseOutputType)
                && set(kAudioUnitProperty_SpatialMixerSourceMode, kAudioUnitScope_Input, bus, AUSpatialMixerSourceMode.spatialMixerSourceMode_PointSource)
                && set(kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input, bus, AURenderCallbackStruct(inputProc: { from, _, _, bus, count, into in
                    let to = UnsafeMutableAudioBufferListPointer(into!)[0]
                    memcpy(to.mData!, from.assumingMemoryBound(to: Float.self) + Int(bus) * piece, Int(count) * 4)
                    return 0
                }, inputProcRefCon: UnsafeMutableRawPointer(feed)))
        }
        guard ok, AudioUnitInitialize(made) == 0 else { return nil }
        for bus in 0..<most { AudioUnitSetParameter(made, kSpatialMixerParam_Distance, kAudioUnitScope_Input, UInt32(bus), 1, 0) }
    }

    func place(_ bus: Int, _ p: Place) {
        // The corners of the room's cube are where loudspeakers stand: 30 degrees in front, not 45.
        let flat: Float = hypot(p.x, p.y), straight: Float = flat < 0.05 ? 0 : atan2(p.x, p.y) * 180 / .pi, a = abs(straight)
        let moved: Float = a < 45 ? a * 30 / 45 : a < 90 ? 30 + (a - 45) * 60 / 45 : a
        let azimuth = straight < 0 ? -moved : moved
        AudioUnitSetParameter(unit, kSpatialMixerParam_Azimuth, kAudioUnitScope_Input, UInt32(bus), azimuth, 0)
        AudioUnitSetParameter(unit, kSpatialMixerParam_Elevation, kAudioUnitScope_Input, UInt32(bus), flat < 0.05 && p.z < 0.05 ? 0 : min(atan2(p.z, flat) * 180 / .pi, 89.9), 0)   // a hair above 90 is silence
    }
}

func pcm(_ channels: UInt32) -> AudioStreamBasicDescription {
    AudioStreamBasicDescription(mSampleRate: Double(rate), mFormatID: kAudioFormatLinearPCM, mFormatFlags: kAudioFormatFlagsNativeFloatPacked | kAudioFormatFlagIsNonInterleaved,
        mBytesPerPacket: 4, mFramesPerPacket: 1, mBytesPerFrame: 4, mChannelsPerFrame: channels, mBitsPerChannel: 32, mReserved: 0)
}

/// Keeps the decoded sounds until it is their time. One thread writes, the sound device's thread reads.
final class Sound: @unchecked Sendable {
    let samples = UnsafeMutablePointer<Float>.allocate(capacity: most * room)   // per sound, one after the other
    let places = UnsafeMutablePointer<Place>.allocate(capacity: most * room / placed)
    let written = Atomic(0), read = Atomic(0)      // samples since the start
    let paused = Atomic(false), flush = Atomic(false), ended = Atomic(false), output = Atomic(0)
    let volume = Atomic(Float(1).bitPattern)
    let played = Atomic(0), dry = Atomic(0)        // samples, and how often there were none
    let cushion: Int?                              // how many samples should wait, when the player sets the pace

    private let mixers: [Mixer]
    private var gains = [Float](repeating: 0, count: most)
    private var at = 0.0, level = 0.0, filling = true, active = 0, loud: Float = 0, limit: Float = 1, clock = 0.0

    init?(cushion: Int?) {
        self.cushion = cushion
        guard let a = Mixer(.headphones), let b = Mixer(.speakers) else { return nil }
        mixers = [a, b]
        samples.initialize(repeating: 0, count: most * room)
        places.initialize(repeating: Place(), count: most * room / placed)
    }

    var waiting: Int { written.load(ordering: .acquiring) - read.load(ordering: .acquiring) }

    func write(_ from: UnsafePointer<Place>, _ count: Int, _ x: UnsafePointer<Float>, _ each: Int) {
        let start = written.load(ordering: .relaxed), count = min(count, most)
        for s in 0..<most {
            let goal = s < count ? from[s].gain : 0, step = (goal - gains[s]) / Float(each), line = samples + s * room
            for i in 0..<each { gains[s] += step; line[(start + i) % room] = s < count ? x[i * count + s] * gains[s] : 0 }
            gains[s] = goal
        }
        for slot in start / placed...(start + each - 1) / placed { for s in 0..<count { places[slot % (room / placed) * most + s] = from[s] } }
        written.store(start + each, ordering: .releasing)
    }

    /// `count` samples for the left and right side, at most `piece`.
    func render(_ left: UnsafeMutablePointer<Float>, _ right: UnsafeMutablePointer<Float>, _ count: Int) {
        memset(left, 0, count * 4); memset(right, 0, count * 4)
        let end = written.load(ordering: .acquiring)
        if flush.exchange(false, ordering: .acquiringAndReleasing) { at = Double(end); read.store(end, ordering: .releasing); filling = true; loud = 0 }
        let have = Double(end) - at, stop = paused.load(ordering: .relaxed), last = ended.load(ordering: .relaxed)
        if filling {
            if have < Double(cushion ?? piece) && !(last && have > 0) { return }
            filling = false; level = have
        }
        if stop && loud == 0 { return }
        var speed = 1.0
        if let cushion, !stop {
            level += (have - level) * Double(count) / Double(rate * 3)     // over three seconds: the sound comes in uneven portions
            let off = level - Double(cushion)
            // More than can be caught up with unheard: another device took its time, or something was lost on the way.
            if off > Double(rate) * 0.06 || have - Double(cushion) > Double(rate) * 0.2 { at += max(0, have - Double(cushion)); level = Double(cushion) }
            if off < Double(rate) * -0.08 { filling = true; loud = 0; dry.add(1, ordering: .relaxed); return }
            speed += max(-0.004, min(0.004, off / Double(rate) * 0.2))
        }
        if Double(end) - at < Double(count) * speed + 3 {
            if last { at = Double(end); read.store(end, ordering: .releasing); return }
            filling = true; loud = 0; dry.add(1, ordering: .relaxed); return
        }
        let to = output.load(ordering: .relaxed), leaving = to != active, goal: Float = stop || leaving ? 0 : 1
        let mixer = mixers[active], first = Int(at), here = places + first / placed % (room / placed) * most
        let whole = speed == 1 && at == Double(first)
        for s in 0..<most {
            let line = samples + s * room, into = mixer.feed + s * piece
            if whole { for i in 0..<count { into[i] = line[(first + i) % room] } } else {
                for i in 0..<count {
                    let p = at + Double(i) * speed, k = Int(p), t = Float(p - Double(k))
                    let a = line[(k + room - 1) % room], b = line[k % room], c = line[(k + 1) % room], d = line[(k + 2) % room]
                    let third: Float = 3 * (b - c) + d - a, second: Float = 2 * a - 5 * b + 4 * c - d
                    into[i] = b + 0.5 * t * (c - a + t * (second + t * third))
                }
            }
            if here[s].bass {
                for i in 0..<count { left[i] += into[i]; right[i] += into[i]; into[i] = 0 }
            } else { mixer.place(s, here[s]) }
        }
        at += Double(count) * speed
        read.store(Int(at) - 1, ordering: .releasing)
        played.add(count, ordering: .relaxed)

        var flags = AudioUnitRenderActionFlags(), now = AudioTimeStamp()
        now.mSampleTime = clock; now.mFlags = .sampleTimeValid; clock += Double(count)
        withUnsafeTemporaryAllocation(byteCount: MemoryLayout<AudioBufferList>.size + MemoryLayout<AudioBuffer>.size, alignment: 16) { raw in
            withUnsafeTemporaryAllocation(of: Float.self, capacity: 2 * piece) { out in
                let list = raw.baseAddress!.assumingMemoryBound(to: AudioBufferList.self), both = UnsafeMutableAudioBufferListPointer(list)
                list.pointee.mNumberBuffers = 2
                for c in 0..<2 { both[c] = AudioBuffer(mNumberChannels: 1, mDataByteSize: UInt32(count * 4), mData: out.baseAddress! + c * piece) }
                guard AudioUnitRender(mixer.unit, &flags, &now, 0, UInt32(count), list) == 0 else { return }
                let l = both[0].mData!.assumingMemoryBound(to: Float.self), r = both[1].mData!.assumingMemoryBound(to: Float.self)
                for i in 0..<count { left[i] += l[i]; right[i] += r[i] }
            }
        }
        var peak: Float = 0
        // Half: 16 sounds together are louder than one, and loud scenes should not lean on the limit below.
        let v = 0.5 * Float(bitPattern: volume.load(ordering: .relaxed)), step = (goal - loud) / Float(count)
        for i in 0..<count { loud += step; left[i] *= loud * v; right[i] *= loud * v; peak = max(peak, abs(left[i]), abs(right[i])) }
        loud = goal
        // Too loud together: lower at once, back within half a second.
        limit = min(limit + (1 - limit) * Float(count) / Float(rate / 2), peak > 0.98 ? 0.98 / peak : 1)
        if limit < 0.999 { for i in 0..<count { left[i] *= limit; right[i] *= limit } }
        if leaving { active = to }
    }
}
