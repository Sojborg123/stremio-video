// Can AVPlayer be kept in step with another player's clock?   follow FILM UID-OF-A-LOOPBACK-DEVICE SECONDS-TO-ASK-AHEAD
// It is told at which moment to be where: start, pause, jump, go on. Writes what came out (follow.f32, its times) and what was wanted (follow.wanted).
import AVFoundation
import CoreAudio

setvbuf(stdout, nil, _IOLBF, 0)
let a = CommandLine.arguments, ahead = Double(a[3])!
var uid = a[2] as CFString, dev = AudioObjectID(0), n = UInt32(4)
var at = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyTranslateUIDToDevice, mScope: kAudioObjectPropertyScopeGlobal, mElement: 0)
AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &at, UInt32(MemoryLayout<CFString>.size), &uid, &n, &dev)
final class Tape { var x = [Float](), times = [(Int, Double)]() }
let tape = Tape(); tape.x.reserveCapacity(48000 * 120); tape.times.reserveCapacity(100_000)
func seconds(_ t: UInt64) -> Double { CMClockMakeHostTimeFromSystemUnits(t).seconds }
var proc: AudioDeviceIOProcID?
AudioDeviceCreateIOProcIDWithBlock(&proc, dev, nil) { _, input, time, _, _ in
    let b = input.pointee.mBuffers
    guard let m = b.mData?.assumingMemoryBound(to: Float.self) else { return }
    let ch = Int(b.mNumberChannels)
    tape.times.append((tape.x.count, seconds(time.pointee.mHostTime)))
    for i in 0..<Int(b.mDataByteSize) / 4 / ch { var v: Float = 0; for c in 0..<ch where c != 3 { v += m[i * ch + c] }; tape.x.append(v) }
}
print("record", AudioDeviceStart(dev, proc))
let p = AVPlayer(playerItem: AVPlayerItem(asset: AVURLAsset(url: URL(fileURLWithPath: a[1]))))
p.automaticallyWaitsToMinimizeStalling = false; p.audioOutputDeviceUniqueID = a[2]
while p.status != .readyToPlay || p.currentItem?.status != .readyToPlay { try await Task.sleep(for: .milliseconds(10)) }
var wanted = [String]()
func now() -> Double { CMClockGetHostTimeClock().time.seconds }
func go(_ what: String, _ from: Double, _ seconds: Double) async throws {
    let t = now() + ahead
    p.setRate(1, time: CMTime(seconds: from, preferredTimescale: 48000), atHostTime: CMTime(seconds: t, preferredTimescale: 1_000_000_000))
    wanted.append("\(t) \(from) \(t + seconds) \(what)")
    try await Task.sleep(for: .seconds(ahead + seconds)); p.pause()
}
func jump(_ to: Double) async -> Double { let t = now(); _ = await p.seek(to: CMTime(seconds: to, preferredTimescale: 48000), toleranceBefore: .zero, toleranceAfter: .zero); _ = await p.preroll(atRate: 1); return now() - t }
_ = await jump(0)
try await go("start", 0, 10)
try await Task.sleep(for: .seconds(1)); try await go("after-a-pause", 10, 6)
print("jump took", await jump(32)); try await go("after-a-jump", 32, 8)
print("jump took", await jump(6)); try await go("a-minute", 6, 62)
AudioDeviceStop(dev, proc)
print("status", p.status.rawValue, p.currentItem?.error as Any)
try tape.x.withUnsafeBytes { Data($0) }.write(to: URL(fileURLWithPath: "follow.f32"))
try tape.times.map { "\($0.0) \($0.1)" }.joined(separator: "\n").write(toFile: "follow.times", atomically: true, encoding: .utf8)
try wanted.joined(separator: "\n").write(toFile: "follow.wanted", atomically: true, encoding: .utf8)
exit(0)
