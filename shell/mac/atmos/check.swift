// check: tests the placing, pausing, jumping, changing over and keeping in step, without a film and without a sound device.
// check plain IN.f32 OUT.f32 headphones|speakers: ordinary 5.1 (FFmpeg's order) through the same mixer, to compare with.
import Accelerate
import CoreAudio
import Foundation

setvbuf(stdout, nil, _IOLBF, 0)
func at(_ x: Float, _ y: Float, _ z: Float) -> Place { Place(x: x, y: y, z: z, gain: 1, bass: false) }
typealias Ears = (l: [Float], r: [Float])
func listen(_ s: Sound, _ pieces: Int) -> Ears {
    var e: Ears = ([], []), l = [Float](repeating: 0, count: piece), r = l
    for _ in 0..<pieces { s.render(&l, &r, piece); e.l += l; e.r += r }
    return e
}

let a = CommandLine.arguments
if a.count == 5, a[1] == "plain" {
    let s = Sound(cushion: nil)!, x = try Data(contentsOf: URL(fileURLWithPath: a[2])).withUnsafeBytes { Array($0.bindMemory(to: Float.self)) }
    s.output.store(a[4] == "speakers" ? 1 : 0, ordering: .relaxed)
    let places = [at(-1, 1, 0), at(1, 1, 0), at(0, 1, 0), Place(x: 0, y: 0, z: 0, gain: 1, bass: true), at(-1, -0.364, 0), at(1, -0.364, 0)]
    var out = [Float]()
    for from in stride(from: 0, to: x.count / 6 - 1536, by: 1536) {
        x.withUnsafeBufferPointer { s.write(places, 6, $0.baseAddress! + from * 6, 1536) }
        let e = listen(s, 3)
        for i in 0..<e.l.count { out += [e.l[i], e.r[i]] }
    }
    try out.withUnsafeBytes { Data($0) }.write(to: URL(fileURLWithPath: a[3]))
    exit(0)
}

var failed = false
func check(_ ok: Bool, _ what: String) { print(ok ? "ok    " : "FAILED", what); if !ok { failed = true } }
var seed: UInt32 = 1
func noise() -> Float { seed = seed &* 1664525 &+ 1013904223; return Float(Int32(bitPattern: seed)) / 2147483648 * 0.3 }
func feed(_ s: Sound, _ each: Int, _ p: Place, _ x: () -> Float = noise) { s.write([p], 1, (0..<each).map { _ in x() }, each) }
func db(_ x: ArraySlice<Float>) -> Float { 10 * log10(max(vDSP.meanSquare(x), 1e-12)) }
func d(_ v: Float) -> String { String(format: "%.1f", v) }

/// Levels in octaves from 500 Hz to 16 kHz.
func octaves(_ x: [Float]) -> [Float] {
    let n = 4096, dft = try! vDSP.DiscreteFourierTransform(count: n, direction: .forward, transformType: .complexComplex, ofType: Float.self), zero = [Float](repeating: 0, count: n)
    var power = [Float](repeating: 0, count: n)
    for from in stride(from: 4096, to: x.count - n, by: n) { let (re, im) = dft.transform(real: Array(x[from..<from + n]), imaginary: zero); for i in 0..<n { power[i] += re[i] * re[i] + im[i] * im[i] } }
    func line(_ k: Int) -> Int { let hertz: Double = 500 * pow(2, Double(k) / 2); return Int(hertz * Double(n) / 48000) }
    return (0..<10).map { k -> Float in let sum: Float = vDSP.sum(power[line(k)..<line(k + 1)]); return 10 * log10(sum + 1e-12) }
}
func ears(_ p: Place, _ o: Output) -> Ears { seed = 1; let s = Sound(cushion: nil)!; s.output.store(o.rawValue, ordering: .relaxed); feed(s, 48640, p); return listen(s, 95) }
func apart(_ a: Ears, _ b: Ears) -> Float {
    let one: [Float] = octaves(a.l) + octaves(a.r), other: [Float] = octaves(b.l) + octaves(b.r)
    return vDSP.meanMagnitude(vDSP.subtract(one, other))
}

for o in [Output.headphones, .speakers] {
    let left = ears(at(-1, 0, 0), o), right = ears(at(1, 0, 0), o)
    check(db(left.l[9600...]) > db(left.r[9600...]) + 3 && db(right.r[9600...]) > db(right.l[9600...]) + 3, "\(o): left is left and right is right, by \(d(db(left.l[9600...]) - db(left.r[9600...]))) dB")
    let front = ears(at(-1, 1, 0), o), up = ears(at(-1, 1, 1), o), behind = ears(at(-1, -1, 0), o), above = ears(at(0, 0, 1), o), centre = ears(at(0, 1, 0), o)
    let words = "\(o): front and above front differ by \(d(apart(front, up))) dB per half octave and ear, front and behind by \(d(apart(front, behind))), centre and right above by \(d(apart(centre, above)))"
    if o == .headphones { check(min(apart(front, up), apart(front, behind), apart(centre, above)) > 1, words) } else { print("      ", words) }
    check(abs(db(above.l[9600...]) - db(above.r[9600...])) < 1.5 && abs(db(above.l[9600...]) - db(centre.l[9600...])) < 6, "\(o): right above is in the middle and as loud as the centre, \(d(db(above.l[9600...]))) and \(d(db(centre.l[9600...]))) dB")
    print("       \(o): loudness front \(d(db(front.l[9600...]))) \(d(db(front.r[9600...]))), above \(d(db(up.l[9600...]))) \(d(db(up.r[9600...]))) dB")
}

do {   // flies from left to right over the head
    let s = Sound(cushion: nil)!; var sides = [Float]()
    for i in 0..<100 { let x = -1 + Float(i) / 49.5; feed(s, 512, at(x, 0, 1 - abs(x))); let e = listen(s, 1); if i % 10 == 9 { sides.append(db(e.l[...]) - db(e.r[...])) } }
    check(sides[0] > 3 && sides[9] < -3 && zip(sides, sides.dropFirst()).allSatisfy { $0 > $1 - 2 }, "flies over: left minus right \(sides.map { d($0) }.joined(separator: " "))")
}

do {   // a tone, so that a click can be seen
    let s = Sound(cushion: nil)!; var t: Float = 0
    func tone(_ n: Int) { feed(s, n, at(0, 1, 0)) { t += 1; return sin(t * 2 * .pi * 400 / 48000) * 0.3 } }
    func step(_ x: [Float]) -> Float { zip(x, x.dropFirst()).map { abs($0 - $1) }.max()! }
    tone(51200); let before = listen(s, 20), usual = step(Array(before.l[4096...]))
    s.output.store(1, ordering: .relaxed); let change = listen(s, 20)
    let quiet = stride(from: 0, to: change.l.count, by: 480).filter { db(change.l[$0..<min($0 + 480, change.l.count)]) < db(before.l[4096...]) - 20 }.count
    check(step(change.l) < usual * 3 && quiet <= 2, "headphones to loudspeakers while it plays: no click (step \(step(change.l)), usual \(usual)), \(quiet * 10) ms quiet")
    s.paused.store(true, ordering: .relaxed); let waits = s.waiting; let held = listen(s, 20)
    check(db(held.l[1024...]) < -100 && waits - s.waiting == piece, "pause: silent, and nothing is lost")
    s.paused.store(false, ordering: .relaxed); check(db(listen(s, 4).l[512...]) > -36, "goes on")
    s.flush.store(true, ordering: .relaxed); check(db(listen(s, 4).l[...]) < -100 && s.waiting <= 1, "jump: the old sound is gone")
}

do {   // the player is a little fast, sends in portions, and once a piece is missing
    let s = Sound(cushion: 4800)!; var due = 0.0, level = [Int]()
    for i in 0..<9000 {
        due += 512 * 1.0005
        if i == 4500 { due -= 5000 }
        while due >= 1536 { feed(s, 1536, at(0, 1, 0)); due -= 1536 }
        _ = listen(s, 1)
        if i % 1500 == 1499 { level.append(s.waiting / 48) }
    }
    check(level.allSatisfy { abs($0 - 100) < 45 }, "keeps in step for 96 s, ms that wait: \(level)")
}

for o in [Output.headphones, .speakers] {   // 16 sounds for 20 seconds
    let s = Sound(cushion: nil)!; s.output.store(o.rawValue, ordering: .relaxed)
    let places = (0..<16).map { at(sin(Float($0)), cos(Float($0)), Float($0 % 2)) }, x = (0..<1536 * 16).map { _ in noise() * 0.2 }, began = clock()
    for _ in 0..<625 { s.write(places, 16, x, 1536); _ = listen(s, 3) }
    print(String(format: "       %@: placing 16 sounds takes %.1f %% of one processor core", "\(o)", Double(clock() - began) / Double(CLOCKS_PER_SEC) / 20 * 100))
}

let built = kAudioDeviceTransportTypeBuiltIn, none: UInt32 = 0
check(output(transport: built, source: 0x6973706b, terminal: none) == .speakers && output(transport: built, source: 0x6864706e, terminal: none) == .headphones && output(transport: built, source: none, terminal: kAudioStreamTerminalTypeHeadphones) == .headphones
    && output(transport: kAudioDeviceTransportTypeBluetooth, source: none, terminal: none) == .headphones && output(transport: kAudioDeviceTransportTypeHDMI, source: none, terminal: none) == nil
    && output(transport: kAudioDeviceTransportTypeUSB, source: none, terminal: kAudioStreamTerminalTypeSpeaker) == nil, "picks by the device")
exit(failed ? 1 : 0)
