"""How loud do people speak in a video? So that films and shows can play equally loud, and explosions stay as much louder as they were made.
    python loudness.py FFMPEG SOURCE SECONDS TRACK CHANNELS BYTES
Listens at some places, only to moments when someone speaks, and prints {"speech": -25.3, "heard": 31.0}: LUFS and seconds. Where nobody speaks, all sound counts."""
import json, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))   # the bundled Python does not look next to the script
import speech
from spare import spare

QUIET = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
RATE, SPOTS = 48000, (0.1, 0.2, 0.31, 0.42, 0.53, 0.64, 0.75, 0.86)   # not the songs and names at both ends
BUDGET = 160e6   # bytes: in a large file, the picture between the sound has to be fetched as well


def weights(count):
    """How much each pitch counts for the ear, as ITU-R BS.1770 has it: the answer of its two filters to a spectrum of so many samples."""
    z = np.exp(-2j * np.pi * np.fft.rfftfreq(count))
    shelf = (1.53512485958697 - 2.69169618940638 * z + 1.19839281085285 * z**2) / (1 - 1.69065929318241 * z + 0.73248077421585 * z**2)
    low = (1 - 2 * z + z**2) / (1 - 1.99004745483398 * z + 0.99007225036621 * z**2)
    return abs(shelf * low) ** 2


def blocks(sound):
    """The power of every 0.4 seconds, a tenth of a second apart, over all channels."""
    size, step = RATE * 2 // 5, RATE // 10
    if len(sound) < size:
        return np.zeros(0)
    parts = np.lib.stride_tricks.sliding_window_view(sound, size, axis=0)[::step]           # times, channels, samples
    power = abs(np.fft.rfft(parts, axis=-1)) ** 2 * weights(size)
    return (power[..., 0] + 2 * power[..., 1:-1].sum(-1) + power[..., -1]).sum(-1) / size**2   # Parseval: the mean of the squares


def lufs(power):
    return -0.691 + 10 * np.log10(np.maximum(power, 1e-12))


def gated(power):
    """Without silence, and then without what is ten units below the rest. None if nothing is left."""
    power = power[lufs(power) > -70]
    if not len(power):
        return None
    return float(lufs(power[lufs(power) > lufs(power.mean()) - 10].mean()))


def listen(ffmpeg, source, at, seconds, track, channels):
    """The sound there, in which speech is as loud as in the headphones: in surround sound, the voices are in the middle."""
    ways = 'pan=mono|c0=FC' if channels >= 5 or channels == 3 else 'anull'
    out = subprocess.run([ffmpeg, '-v', 'error', '-ss', f'{at:.1f}', '-t', f'{seconds:.1f}', '-i', source, '-map', f'0:{track}', '-vn', '-af', ways, '-ar', str(RATE), '-f', 'f32le', '-'],
                         capture_output=True, stdin=subprocess.DEVNULL, creationflags=QUIET, timeout=60).stdout
    count = 1 if ways != 'anull' else min(channels, 2)
    return np.frombuffer(out[:len(out) // (4 * count) * 4 * count], np.float32).reshape(-1, count)


def spoken(sound):
    """For each block, whether someone speaks in the middle of it."""
    mono = sound.mean(1)[:len(sound) // 6 * 6].reshape(-1, 6).mean(1) * 32768   # 8000 samples a second, which is enough to tell
    if len(mono) < 8000 or not mono.any():
        return np.zeros(0, bool)
    times = np.arange(max(0, (len(sound) - RATE * 2 // 5) // (RATE // 10) + 1)) / 10 + 0.2
    return np.any([(times >= a) & (times <= b) for a, b in speech.hear(mono)[0]] or [np.zeros(len(times), bool)], axis=0)


def measure(sounds):
    """(loudness, seconds of speech)"""
    power, talk = zip(*((blocks(s), spoken(s)) for s in sounds if len(s) > RATE)) if any(len(s) > RATE for s in sounds) else ((), ())
    voices = [p[:len(t)][t[:len(p)]] for p, t in zip(power, talk)]
    heard = sum(map(len, voices)) / 10
    if heard >= 4:
        return gated(np.concatenate(voices)), heard
    return (gated(np.concatenate(power)) if power else None), 0.0


def main(ffmpeg, source, seconds, track, channels, bytes_):
    seconds, channels = float(seconds), int(channels)
    if not 0 < seconds < float('inf') or channels <= 0:
        print(json.dumps({'speech': None, 'heard': 0.0}))
        return
    spare(Path(__file__).parent)
    length = min(10, max(3, BUDGET / max(float(bytes_) / seconds, 1) / len(SPOTS)))
    with ThreadPoolExecutor(2) as pool:
        sounds = list(pool.map(lambda spot: listen(ffmpeg, source, spot * seconds, length, track, channels), SPOTS))
    loud, heard = measure(sounds)
    print(json.dumps({'speech': None if loud is None else round(loud, 1), 'heard': heard}))


if __name__ == '__main__':
    main(*sys.argv[1:])
