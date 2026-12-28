"""Finds exactly when the opening and the ending of a show run in an episode, by their songs.
Usage: songs.py find|learn intro|ending|intro,ending FFMPEG VIDEO_URL TRACK DURATION BYTES TITLE LISTED
TITLE is as Stremio gives it, "Show - Episode (1x02)". LISTED is what titles.py said: {"intro": [[85.0, 173.0]], "ending": []}.
"find" looks for a song that is known already, which takes seconds. It prints {"intro": [[84.3, 174.2]]}, or {"new": true} if it can be
learned. "learn" listens to the start or the end of the episode and compares it with an earlier episode: the longest stretch that both
share is the song. Only sound is kept, in the folder "songs"."""
import hashlib, json, os, sys, time, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))   # the bundled Python does not look next to the script
import match_audio
from match_audio import RATE, load, shift

SONGS = Path(__file__).with_name('songs')
# Listening means downloading that part, picture included. Bytes per second up to which that is done for all of the start and the end,
# and up to which only around the listed times.
LIGHT, HEAVY = 1.8e6, 8e6
TRIES = 3   # episodes in a row without a shared song, after which a show is taken to have none
ENOUGH = 45   # seconds to look for a known song: a connection that is slower than that has nothing to spare


def places(duration, bytes_, listed):
    """The part of the episode to listen to for each song."""
    rate = bytes_ / duration
    if rate <= LIGHT:
        return {'intro': (0, min(480, duration * 0.45)), 'ending': (duration - min(270, duration * 0.45), duration)}
    return {kind: (max(0, times[0][0] - 15), min(duration, times[0][1] + 15)) for kind, times in listed.items() if times and rate <= HEAVY}


def file(show):
    return SONGS / f'{hashlib.sha1(show.encode()).hexdigest()[:16]}.npz'


def recall(show):
    try:
        with np.load(file(show)) as known:
            return dict(known)
    except (OSError, ValueError, zipfile.BadZipFile):
        return {}


def remember(show, known):
    SONGS.mkdir(exist_ok=True)
    np.savez(file(show), **known)
    for old in SONGS.glob('*.npz'):
        if time.time() - old.stat().st_mtime > 90 * 86400:
            old.unlink()


def sound(url, track, start, length, patience=90):
    return load(url, track, start, length, patience)[1] / 2   # half the sum of left and right


def locate(song, url, track, near, everywhere):
    """Where a known song starts. First tried near the times given, then everywhere between two times, with four-second pieces."""
    length, end = len(song) / RATE, time.time() + ENOUGH

    def start_by(spot):   # as far as the four seconds at this spot tell
        spot, left = max(0, spot), end - time.time()
        piece = sound(url, track, spot, 4, left) if left > 0 else ()
        at, strength = shift(piece, song) if len(piece) >= 3 * RATE else (0, 0)
        return spot - at / RATE if strength >= 2 else None

    def whole(at):   # its beginning and its end are both there: some episodes only play a part of it
        with ThreadPoolExecutor(2) as pair:
            first, last = pair.map(start_by, (at + length * 0.1, at + length * 0.9 - 4))
        return first if None not in (first, last) and abs(first - last) < 0.1 else None

    for at in near:
        start = whole(at)
        if start is not None:
            return start
    pool, step = ThreadPoolExecutor(2), max(8, (length - 4) / 2)
    for at in pool.map(start_by, np.arange(*everywhere, step if everywhere[0] < everywhere[1] else -step) if everywhere else []):
        start = whole(at) if at is not None else None
        if start is not None:
            pool.shutdown(wait=False, cancel_futures=True)
            return start


def shared(a, b):
    """The longest stretch that two sounds share: (start in a, start in b, length) in seconds. None if that is shorter than 12 seconds."""
    if min(len(a), len(b)) < 12 * RATE:
        return None
    n = 1 << (len(a) + len(b)).bit_length()
    cross = np.fft.rfft(a, n) * np.conj(np.fft.rfft(b, n))
    cross /= np.abs(cross) + 1e-3 * np.abs(cross).max() + 1e-9
    lag = int(np.fft.irfft(cross, n).argmax())
    lag -= n if lag > n // 2 else 0
    first_a, first_b = max(lag, 0), max(-lag, 0)
    size = min(len(a) - first_a, len(b) - first_b)
    if size < 12 * RATE:
        return None
    x, y = (np.asarray(s[first:first + size], np.float64) for s, first in ((a, first_a), (b, first_b)))
    # How alike each fifth of a second is, twenty times per second. Two releases can differ by a few samples.
    window, hop = RATE // 5, RATE // 20
    total = lambda s: (lambda c: c[window::hop] - c[:-window:hop])(np.concatenate(([0.0], np.cumsum(s))))
    power = np.sqrt(total(x * x) * total(y * y)) + 1e-9
    alike = np.max([total(x * np.roll(y, d)) / power for d in range(-2, 3)], axis=0) > 0.8
    silent = power / window < 30 ** 2   # below -60 dB
    best, start, last, gap = (0, 0), None, 0, 0
    for i, (same, quiet) in enumerate(zip([*alike, False], [*silent, False])):
        if same and not quiet:
            start, last, gap = i if start is None else start, i, 0
        elif quiet and start is not None and not gap:
            last = i   # the silence after a song belongs to it
        elif start is not None:
            gap += 1
            if gap > 20 or i == len(alike):   # a second of something else
                best, start, gap = max(best, (last - start, start)), None, 0
    length = (best[0] * hop + window) / RATE
    return (first_a / RATE + best[1] * hop / RATE, first_b / RATE + best[1] * hop / RATE, length) if length >= 12 else None


def find(kind, url, track, duration, bytes_, show, listed):
    known = recall(show)
    if kind in known:
        at, long = float(known[kind + '_at']), min(duration * 0.45, 600 if kind == 'intro' else 400)
        everywhere = (0, long) if kind == 'intro' else (duration - 5, duration - long)
        near = [at if kind == 'intro' else duration - at] + [times[0] for times in listed.get(kind) or []]
        start = locate(known[kind], url, track, near, bytes_ / duration <= HEAVY and everywhere)
        if start is not None:
            remember(show, known | {kind + '_at': start if kind == 'intro' else duration - start, kind + '_tries': 0})
            return {kind: [[round(max(0, start), 2), round(min(duration, start + len(known[kind]) / RATE), 2)]]}
    return {'new': True} if kind in places(duration, bytes_, listed) and known.get(kind + '_tries', 0) < TRIES else {}


def learn(kind, url, track, duration, bytes_, show, listed, episode):
    known, (start, end) = recall(show), places(duration, bytes_, listed)[kind]
    heard, before = sound(url, track, start, end - start, 600), known.get(kind + '_heard')
    if str(known.get(kind + '_in')) == episode or len(heard) < (end - start) * RATE * 0.9:
        return {}   # the same episode again, or it did not load
    both = shared(before, heard) if before is not None else None
    if not both or both[2] > 240:
        tries = known.get(kind + '_tries', 0) + (before is not None)
        remember(show, known | {kind + '_heard': heard.astype(np.int16), kind + '_in': episode, kind + '_tries': tries})
        return {}
    at, length = both[1], both[2]
    song = {kind: heard[round(at * RATE):round((at + length) * RATE)].astype(np.int16), kind + '_tries': 0,
            kind + '_at': start + at if kind == 'intro' else duration - start - at}
    remember(show, {k: v for k, v in known.items() if k not in (kind + '_heard', kind + '_in')} | song)
    return {kind: [[round(start + at, 2), round(start + at + length, 2)]]}


def main(what, kinds, url, track, duration, bytes_, title, listed):
    show, episode = title.rpartition(' (')[0].partition(' - ')[0], hashlib.sha1(title.encode()).hexdigest()
    asked, found = (url, track, float(duration), float(bytes_), show, json.loads(listed)), {}
    for kind in kinds.split(','):
        found |= find(kind, *asked) if what == 'find' else learn(kind, *asked, episode)
    return found


if __name__ == '__main__':
    what, kinds, match_audio.FFMPEG, *rest = sys.argv[1:]
    print(json.dumps(main(what, kinds, *rest)), flush=True)
    os._exit(0)   # without waiting for pieces that are no longer needed
