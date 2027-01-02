// Dolby Atmos on a Mac: every sound of a film at its place, on headphones and on the Mac's own loudspeakers.
//   atmos INPUT [--to headphones|speakers] [--headphones DEVICE] [--wav OUT.wav] [--tape OUT.wav] [--ipc SOCKET] [--cushion SECONDS]
// --headphones: this device is headphones, whatever it says. Many USB adapters call themselves loudspeakers.
// --cushion: how much sound waits, 0.2 if not said. mpv hands it out in portions up to 0.18 apart.
// INPUT: TrueHD or E-AC-3, as a file or as the pipe into which mpv writes it undecoded (ao=pcm). --wav: as a file instead of aloud. --tape: also keep what went to the device.
import AudioToolbox
import CoreAudio
import Foundation
import Synchronization

setvbuf(stdout, nil, _IOLBF, 0)
signal(SIGPIPE, SIG_IGN)
func option(_ name: String) -> String? { CommandLine.arguments.firstIndex(of: name).flatMap { $0 + 1 < CommandLine.arguments.count ? CommandLine.arguments[$0 + 1] : nil } }
func fail(_ why: String) -> Never { FileHandle.standardError.write(Data("atmos: \(why)\n".utf8)); exit(1) }
guard CommandLine.arguments.count > 1 else { fail("atmos INPUT [--to headphones|speakers] [--wav FILE] [--tape FILE] [--ipc SOCKET] [--cushion SECONDS]") }
let input = CommandLine.arguments[1]
var about = stat()
if stat(input, &about) != 0 && option("--ipc") != nil { mkfifo(input, 0o600) }
guard stat(input, &about) == 0 else { fail("cannot find \(input)") }
let live = about.st_mode & S_IFMT == S_IFIFO
let sound: Sound = Sound(cushion: live ? Int((option("--cushion").flatMap(Double.init) ?? 0.2) * Double(rate)) : nil) ?? { () -> Sound in fail("this Mac has no spatial mixer") }()

// MARK: What is listened with

final class Tape { var x: UnsafeMutablePointer<Float>?, n = 0, times = [(Int, UInt64, UInt64, Int)](); let most = 600 * rate * 2, ahead = Atomic(Int64(0)) }
let tape = Tape()
var ticks = mach_timebase_info(); mach_timebase_info(&ticks)
func nanoseconds(_ t: UInt64) -> UInt64 { t * UInt64(ticks.numer) / UInt64(ticks.denom) }

@Sendable func get<T>(_ id: AudioObjectID, _ what: AudioObjectPropertySelector, _ start: T, _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> T {
    var value = start, size = UInt32(MemoryLayout<T>.size), at = AudioObjectPropertyAddress(mSelector: what, mScope: scope, mElement: kAudioObjectPropertyElementMain)
    withUnsafeMutablePointer(to: &value) { _ = AudioObjectGetPropertyData(id, &at, 0, nil, &size, $0) }
    return value
}

func current() -> (Output?, String) {
    let device = get(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyDefaultOutputDevice, AudioObjectID(0))
    let name = get(device, kAudioObjectPropertyName, "" as CFString) as String
    let stream = get(device, kAudioDevicePropertyStreams, AudioObjectID(0), kAudioDevicePropertyScopeOutput)
    return (output(transport: get(device, kAudioDevicePropertyTransportType, UInt32(0)), source: get(device, kAudioDevicePropertyDataSource, UInt32(0), kAudioDevicePropertyScopeOutput),
                   terminal: get(stream, kAudioStreamPropertyTerminalType, UInt32(0))), name)
}

/// Another device, or headphones in the same one.
func choose() {
    let (found, name) = current()
    let use = option("--to").map { $0 == "speakers" ? Output.speakers : .headphones } ?? (name == option("--headphones") ? .headphones : found)
    if let use { sound.output.store(use.rawValue, ordering: .relaxed) }
    print("output: \(name), \(use.map { "\($0)" } ?? "left to the player")")
    mpv?.report(use)
    DispatchQueue.global().asyncAfter(deadline: .now() + 0.5) { tellDelay() }
}

/// From the pipe to the ear, in seconds. The player has to send the sound that much earlier (audio-delay). Bluetooth alone can be 0.2.
func tellDelay() {
    let device = get(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyDefaultOutputDevice, AudioObjectID(0))
    let stream = get(device, kAudioDevicePropertyStreams, AudioObjectID(0), kAudioDevicePropertyScopeOutput)
    let inside = Double(get(device, kAudioDevicePropertyLatency, UInt32(0), kAudioDevicePropertyScopeOutput) + get(stream, kAudioStreamPropertyLatency, UInt32(0)))
    let sent = 0.03   // that much later than due mpv sends its sound, measured with probe/live.py
    let late = sent + Double(sound.cushion ?? 0) / Double(rate) + Double(tape.ahead.load(ordering: .relaxed)) / 1e9 + inside / max(get(device, kAudioDevicePropertyNominalSampleRate, Double(rate)), 1)
    print(String(format: "late: %.4f s", late))
    mpv?.send(["set_property", "user-data/atmosbridge-late", late])
}

// MARK: mpv

/// Follows pause, jumps and the volume of the player, and tells it what is heard.
final class Mpv: @unchecked Sendable {
    let file: Int32
    private var kind = "", use: Output?
    private let lock = NSLock()

    init?(_ path: String) {
        file = socket(AF_UNIX, SOCK_STREAM, 0)
        var a = sockaddr_un(); a.sun_family = sa_family_t(AF_UNIX)
        guard path.utf8.count < MemoryLayout.size(ofValue: a.sun_path) else { return nil }
        withUnsafeMutableBytes(of: &a.sun_path) { $0.copyBytes(from: path.utf8) }
        guard withUnsafePointer(to: &a, { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(file, $0, socklen_t(MemoryLayout<sockaddr_un>.size)) } }) == 0 else { return nil }
        for (i, name) in ["pause", "paused-for-cache", "volume", "mute"].enumerated() { send(["observe_property", i + 1, name]) }
        Thread.detachNewThread { self.listen() }
    }

    func send(_ command: [Any]) {
        guard var line = try? JSONSerialization.data(withJSONObject: ["command": command]) else { return }
        line.append(10)
        line.withUnsafeBytes { _ = Darwin.write(file, $0.baseAddress!, $0.count) }
    }

    func report(_ use: Output?) { lock.lock(); self.use = use; lock.unlock(); tell() }
    func report(kind: String) { lock.lock(); self.kind = kind; lock.unlock(); tell() }
    private func tell() {
        lock.lock(); let (kind, use) = (kind, use); lock.unlock()
        send(["set_property", "user-data/atmosbridge-ready", use != nil])
        if let use, !kind.isEmpty { send(["set_property", "user-data/atmosbridge", "\(kind) → \(use == .headphones ? "headphones" : "this Mac's speakers")"]) }
    }

    private func listen() {
        var held = Data(), block = [UInt8](repeating: 0, count: 65536), stops = [false, false], volume = 100.0, mute = false
        while true {
            let n = Darwin.read(file, &block, block.count)
            if n <= 0 { finish() }
            held.append(contentsOf: block[0..<n])
            while let end = held.firstIndex(of: 10) {
                let line = held[held.startIndex..<end]
                held = held[(end + 1)...]
                guard let m = try? JSONSerialization.jsonObject(with: line) as? [String: Any], let event = m["event"] as? String else { continue }
                switch (event, m["name"] as? String) {
                case ("seek", _): sound.flush.store(true, ordering: .releasing); jumping.store(true, ordering: .releasing)
                case ("playback-restart", _): jumping.store(false, ordering: .releasing)
                case ("property-change", "pause"): stops[0] = m["data"] as? Bool ?? false
                case ("property-change", "paused-for-cache"): stops[1] = m["data"] as? Bool ?? false
                case ("property-change", "volume"): volume = m["data"] as? Double ?? 100
                case ("property-change", "mute"): mute = m["data"] as? Bool ?? false
                default: break
                }
                sound.paused.store(stops[0] || stops[1], ordering: .relaxed)
                sound.volume.store(Float(mute ? 0 : pow(volume / 100, 3)).bitPattern, ordering: .relaxed)   // the player's own curve
            }
        }
    }
}
let jumping = Atomic(false)
let mpv = option("--ipc").map { path in Mpv(path) ?? { () -> Mpv in fail("no player at \(path)") }() }

// MARK: Reading

let kinds = ["nothing", "TrueHD", "TrueHD Atmos", "E-AC-3 Atmos", "nothing that can be placed"]
func read() {
    var block = [UInt8](repeating: 0, count: 16384)
    repeat {
        let file = open(input, O_RDONLY)
        guard file >= 0 else { fail("cannot open \(input)") }
        let decoder = atmos_new()
        var last: Int32 = 0
        while true {
            let n = Darwin.read(file, &block, block.count)
            if n <= 0 { break }
            let found = atmos_push(decoder, block, n, { _, places, count, samples, each, r in
                guard r == UInt32(rate), count > 0, each > 0, !jumping.load(ordering: .acquiring) else { return }
                while sound.waiting + Int(each) > room - 2 * piece { usleep(5000) }
                sound.write(places!, Int(count), samples!, Int(each))
            }, nil)
            if found != last {
                last = found
                print("found: \(kinds[Int(found)])")
                mpv?.report(kind: kinds[Int(found)])
                if found == 4 { mpv?.send(["script-message", "atmosbridge-decode", "eac3"]) }
            }
        }
        close(file)
        atmos_free(decoder)
    } while mpv != nil   // the player opens its pipe again for every film
    sound.ended.store(true, ordering: .relaxed)
}

// MARK: Listening

func save(_ path: String, _ x: [Float]) {
    var d = Data()
    func put<T>(_ v: T) { withUnsafeBytes(of: v) { d.append(contentsOf: $0) } }
    d.append(contentsOf: "RIFF".utf8); put(UInt32(36 + x.count * 4)); d.append(contentsOf: "WAVEfmt ".utf8)
    put(UInt32(16)); put(UInt16(3)); put(UInt16(2)); put(UInt32(rate)); put(UInt32(rate * 8)); put(UInt16(8)); put(UInt16(32))
    d.append(contentsOf: "data".utf8); put(UInt32(x.count * 4)); x.withUnsafeBytes { d.append(contentsOf: $0) }
    do { try d.write(to: URL(fileURLWithPath: path)) } catch { fail("cannot write \(path)") }
}

var device: AudioUnit?

func finish() -> Never {
    if let device { AudioOutputUnitStop(device) }
    var used = rusage(); getrusage(RUSAGE_SELF, &used)
    let cpu = Double(used.ru_utime.tv_sec + used.ru_stime.tv_sec) + Double(used.ru_utime.tv_usec + used.ru_stime.tv_usec) / 1e6
    print(String(format: "played %.2f s, ran dry %d times, processor %.2f s", Double(sound.played.load(ordering: .relaxed)) / Double(rate), sound.dry.load(ordering: .relaxed), cpu))
    if let path = option("--tape"), let x = tape.x {
        // per call of the device: which sample, for which time of the Mac's clock, when it asked, how many samples waited
        try? tape.times.map { "\($0.0) \(Double($0.1) / 1e9) \(Double($0.2) / 1e9) \($0.3)" }.joined(separator: "\n").write(toFile: path + ".times", atomically: true, encoding: .utf8)
        save(path, Array(UnsafeBufferPointer(start: x, count: tape.n)))
    }
    exit(0)
}

choose()
Thread.detachNewThread { read() }
if let path = option("--wav") {
    var x = [Float](), l = [Float](repeating: 0, count: piece), r = l
    while !(sound.ended.load(ordering: .acquiring) && sound.waiting <= 1) {
        if sound.waiting < 2 * piece && !sound.ended.load(ordering: .acquiring) { usleep(1000); continue }
        sound.render(&l, &r, piece)
        for i in 0..<piece { x.append(l[i]); x.append(r[i]) }
    }
    save(path, x)
    finish()
}

var d = AudioComponentDescription(componentType: kAudioUnitType_Output, componentSubType: kAudioUnitSubType_DefaultOutput, componentManufacturer: kAudioUnitManufacturer_Apple, componentFlags: 0, componentFlagsMask: 0)
guard let c = AudioComponentFindNext(nil, &d), AudioComponentInstanceNew(c, &device) == 0, let out = device else { fail("no sound device") }
if option("--tape") != nil { tape.x = .allocate(capacity: tape.most); tape.times.reserveCapacity(200_000) }
var format = pcm(2)
var callback = AURenderCallbackStruct(inputProc: { _, _, time, _, count, into in
    let both = UnsafeMutableAudioBufferListPointer(into!), count = Int(count)
    let l = both[0].mData!.assumingMemoryBound(to: Float.self), r = both[1].mData!.assumingMemoryBound(to: Float.self)
    let asked = nanoseconds(mach_absolute_time()), waited = sound.waiting
    for at in stride(from: 0, to: count, by: piece) { sound.render(l + at, r + at, min(piece, count - at)) }
    let due = nanoseconds(time.pointee.mHostTime)
    tape.ahead.store(Int64(due) - Int64(asked), ordering: .relaxed)
    if let x = tape.x, tape.n + 2 * count <= tape.most {
        tape.times.append((tape.n / 2, due, asked, waited))
        for i in 0..<count { x[tape.n + 2 * i] = l[i]; x[tape.n + 2 * i + 1] = r[i] }
        tape.n += 2 * count
    }
    return 0
}, inputProcRefCon: nil)
guard AudioUnitSetProperty(out, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Input, 0, &format, UInt32(MemoryLayout.size(ofValue: format))) == 0,
      AudioUnitSetProperty(out, kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input, 0, &callback, UInt32(MemoryLayout.size(ofValue: callback))) == 0,
      AudioUnitInitialize(out) == 0, AudioOutputUnitStart(out) == 0 else { fail("the sound device does not start") }

let queue = DispatchQueue(label: "output")
var at = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &at, queue) { _, _ in follow(); choose() }
/// Older Macs have one device for both, only its source changes.
func follow() {
    var at = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyDataSource, mScope: kAudioDevicePropertyScopeOutput, mElement: kAudioObjectPropertyElementMain)
    AudioObjectAddPropertyListenerBlock(get(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyDefaultOutputDevice, AudioObjectID(0)), &at, queue) { _, _ in choose() }
}
follow()
while !(sound.ended.load(ordering: .relaxed) && sound.waiting <= 1) { usleep(50000) }
usleep(100_000)
finish()
