"""Finds how far the English soundtrack is shifted from this video's own soundtrack.
Usage: match_audio.py FFMPEG VIDEO_URL VIDEO_TRACK ENGLISH_URL ENGLISH_TRACK DURATION   (tracks are ffmpeg stream indexes)
Prints "ok SECONDS" (add to the English audio's timestamps) or "no REASON"."""
import subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import numpy as np

RATE, CLIP, REACH = 8000, 20, 40     # Hz, seconds compared, largest shift searched in seconds
SPOTS = (0.3, 0.5, 0.7)              # away from openings and endings, which episodes of a series share


def load(url, track, start, length):
    """Stereo difference and sum. Dialogue sits in the centre, so the difference is mostly music and effects."""
    cmd = [FFMPEG, '-nostdin', '-v', 'error', '-ss', f'{start:.3f}', '-i', url, '-map', f'0:{track}', '-t', str(length),
           '-ac', '2', '-ar', str(RATE), '-f', 's16le', '-']
    raw = subprocess.run(cmd, capture_output=True, timeout=90, creationflags=subprocess.CREATE_NO_WINDOW).stdout
    pcm = np.frombuffer(raw[:len(raw) // 4 * 4], np.int16).reshape(-1, 2).astype(np.float32)
    return pcm[:, 0] - pcm[:, 1], pcm[:, 0] + pcm[:, 1]


def shift(needle, hay):
    """(position in samples, how many times stronger than the next best position)"""
    n = 1 << (len(needle) + len(hay)).bit_length()
    a, b = np.fft.rfft(hay, n), np.fft.rfft(needle, n)
    cross = a * np.conj(b)
    cross /= np.abs(cross) + 1e-3 * np.abs(cross).max() + 1e-9
    corr = np.fft.irfft(cross, n)[:max(1, len(hay) - len(needle))]
    best = int(corr.argmax())
    rest = np.concatenate((corr[:max(0, best - RATE // 20)], corr[best + RATE // 20:]))
    return best, float(corr[best] / (rest.max() + 1e-9))


def compare(video, vtrack, english, etrack, at):
    hay_start = max(0, at - REACH)
    with ThreadPoolExecutor(2) as pool:
        needle = pool.submit(load, video, vtrack, at, CLIP)
        hay = pool.submit(load, english, etrack, hay_start, CLIP + 2 * REACH)
        pairs = list(zip(needle.result(), hay.result()))
    if min(len(pairs[0][0]), len(pairs[0][1]) - RATE * CLIP) < RATE * CLIP // 2:
        return 0.0, 0.0
    pos, strength = max((shift(n, h) for n, h in pairs), key=lambda r: r[1])
    return at - (hay_start + pos / RATE), strength


def main(video, vtrack, english, etrack, duration):
    results = [compare(video, vtrack, english, etrack, float(duration) * s) for s in SPOTS]
    print(' '.join(f'{d:+.3f}s x{c:.1f}' for d, c in results), file=sys.stderr)
    sure = [d for d, c in results if c >= 2.0]
    if len(sure) < 2:
        return 'no soundtracks do not match'
    if max(sure) - min(sure) > 0.06:
        return 'no different cut or speed'
    return f'ok {float(np.median(sure)):.3f}'


if __name__ == '__main__':
    FFMPEG = sys.argv[1]
    print(main(*sys.argv[2:7]))
