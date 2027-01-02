"""Finds how far the English soundtrack is shifted from this video's own soundtrack.
Usage: match_audio.py FFMPEG VIDEO_URL VIDEO_TRACK ENGLISH_URL ENGLISH_TRACK DURATION [ready]   (tracks are ffmpeg stream indexes)
Prints "ok SECONDS" (add to the English audio's timestamps) or "no REASON". With "ready" it uses the pieces of the English version that
prepare() saved, and DURATION is that of the English version."""
import subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))   # the bundled Python does not look next to the script
from spare import end_together, spare, writing

RATE = 8000                          # Hz
SPOTS = (0.3, 0.7, 0.5, 0.42, 0.6)   # away from openings and endings, which episodes of a series share
# Seconds compared, and the largest shift searched. Nearly all the time goes to downloading these pieces, picture included.
# With real dubs, 8 seconds line up as surely as 12.
QUICK, THOROUGH = (8, 8), (20, 40)
READY = Path(tempfile.gettempdir(), 'stremio-video-next.npy')   # only sound, no link


def load(url, track, start, length, patience=90):
    """Stereo difference and sum. Dialogue sits in the centre, so the difference is mostly music and effects."""
    # Without the two limits, ffmpeg downloads up to 5 MB more just to inspect tracks that are not used here.
    cmd = [FFMPEG, '-nostdin', '-v', 'error', '-probesize', '1000000', '-analyzeduration', '500000', '-ss', f'{start:.3f}', '-i', url,
           '-map', f'0:{track}', '-t', str(length), '-ac', '2', '-ar', str(RATE), '-f', 's16le', '-']
    try:
        raw = subprocess.run(cmd, capture_output=True, timeout=patience, creationflags=subprocess.CREATE_NO_WINDOW).stdout
    except subprocess.TimeoutExpired:
        raw = b''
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


def prepare(english, etrack, duration):
    """Fetches the pieces of the English version that a quick look needs, before the video they are for plays."""
    clip, reach = QUICK
    with ThreadPoolExecutor(2) as pool:
        pieces = list(pool.map(lambda spot: load(english, etrack, duration * spot - reach, clip + 2 * reach), SPOTS[:2]))
    length = min(len(side) for piece in pieces for side in piece)   # they can differ by a few samples
    try:
        with writing(READY) as draft, draft.open('wb') as file:
            np.save(file, np.array([[side[:length] for side in piece] for piece in pieces]))
    except OSError:
        pass   # it can still be fetched when the episode plays


def take_ready():
    """Take this copy without deleting a newer preload that arrives while it is being read."""
    try:
        with tempfile.TemporaryDirectory(dir=READY.parent) as folder:
            file = READY.replace(Path(folder) / READY.name)
            pieces = np.load(file)
            if not isinstance(pieces, np.ndarray):
                pieces.close()
            elif pieces.ndim == 3 and pieces.shape[:2] == (2, 2) and pieces.dtype.kind == 'f' and pieces.shape[2] >= RATE * QUICK[0] * 3 // 2:
                return pieces
    except (OSError, ValueError, EOFError):
        pass


def begin(video, vtrack, duration):
    """Starts fetching the pieces of the playing video that a quick look needs, while an English version is still being found."""
    pool = ThreadPoolExecutor(2)
    return [pool.submit(load, video, vtrack, duration * spot, QUICK[0]) for spot in SPOTS[:2]]


def compare(video, vtrack, english, etrack, at, clip, reach, ready=None, needle=None):
    hay_start = max(0, at - reach)
    with ThreadPoolExecutor(2) as pool:
        needle = needle or pool.submit(load, video, vtrack, at, clip)
        hay = pool.submit(load, english, etrack, hay_start, clip + 2 * reach) if ready is None else None
        pairs = list(zip(needle.result(), hay.result() if hay else ready))
    if min(len(pairs[0][0]), len(pairs[0][1]) - RATE * clip) < RATE * clip // 2:
        return 0.0, 0.0
    pos, strength = max((shift(n, h) for n, h in pairs), key=lambda r: r[1])
    return at - (hay_start + pos / RATE), strength


def certain(results):
    return [d for d, c in results if c >= 2.0]


def judge(results):
    print(' '.join(f'{d:+.3f}s x{c:.1f}' for d, c in results), file=sys.stderr)
    sure = certain(results)
    if len(sure) < 2:
        return 'no soundtracks do not match'
    if max(sure) - min(sure) > 0.06:
        return 'no different cut or speed'
    return f'ok {float(np.median(sure)):.3f}'


def main(video, vtrack, english, etrack, duration, efforts=(QUICK, THOROUGH), ready=(None,) * 3, begun=(None,) * 3):
    """Two short pieces at once settle nearly every video. Where people only talk, a dub has nothing in common with the original: if just one of the pieces fits,
    others are tried. Only when they disagree or are too quiet: longer pieces, a wider search."""
    look = lambda effort, spot, *pieces: compare(video, vtrack, english, etrack, float(duration) * spot, *effort, *pieces)
    for effort in efforts:
        spots, at_once = (SPOTS[:2], 2) if effort is QUICK else (SPOTS[:3], 1)
        with ThreadPoolExecutor(at_once) as pool:
            results = list(pool.map(lambda *pieces: look(effort, *pieces), spots, ready, begun if effort is QUICK else (None,) * 3))
        for spot in SPOTS[2:] if effort is QUICK else ():
            if len(certain(results)) == 1:
                results.append(look(effort, spot))
        result = judge(results)
        if result.startswith('ok'):
            break
    return result


if __name__ == '__main__':
    end_together()
    spare(Path(__file__).parent)
    FFMPEG = sys.argv[1]
    pieces = take_ready() if 'ready' in sys.argv[7:] else None
    if pieces is not None:
        print(main(*sys.argv[2:7], (QUICK,), pieces))
    else:
        print(main(*sys.argv[2:7]))
