"""Finds what to skip of the opening and the ending of an episode: when they run, by the songs of the show, and where nobody speaks meanwhile.
Usage: songs.py find|learn intro|ending|intro,ending FFMPEG VIDEO_URL TRACK DURATION BYTES TITLE LISTED
TITLE is as Stremio gives it, "Show - Episode (1x02)". LISTED is what titles.py said: {"intro": [[85.0, 173.0]], "ending": [], "maybe": {}}, or what chapters of
the video call so: then "named" has that kind as well, {"named": {"intro": true}}. "drawn" says that it is an anime, whose songs always have a singer.
"find" looks for the songs that are known already, or else trusts the list where someone sings, which takes seconds. It prints {"intro": [[84.3, 174.2]]}, and with
{"offer": {"intro": [[84.3, 174.2]]}} what is less certain, for the user to decide: nobody sings there, or it could not listen. {"new": true} says that a song can be
learned. "learn" listens to the start or the end of the episode and compares it with an earlier episode: the longest stretch that both share is the song.
Only sound is kept, in the folder "songs"."""
import hashlib, json, os, re, sys, time, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
os.environ.setdefault('OPENBLAS_NUM_THREADS', '3')   # the player needs the rest
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))   # the bundled Python does not look next to the script
import match_audio, speech
from match_audio import RATE, load, shift
from spare import spare

SONGS = Path(__file__).with_name('songs')
# Listening means downloading that part, picture included. Bytes per second up to which that is done for all of the start and the end,
# and up to which only around the listed times.
LIGHT, HEAVY = 1.8e6, 8e6
TRIES = 5   # episodes of a season in a row without a shared song, after which it is taken to have none
KEPT = 4    # songs of each kind to remember for a show: most change them every season, and a rewatch brings the old ones back
SONG = 45   # seconds from which on a shared stretch is a song. A shorter one can be music that a scene of both has, so then it has to be listed
ENOUGH = 45   # seconds to look for a known song: a connection that is slower than that has nothing to spare
QUIET = 30    # seconds without speech from which on a jump is worth it. In a part that is shorter than twice that, half of it
SUNG = 0.4    # share of the time that someone has to sing in, where only a list says that this is an opening or an ending. In real ones it is 0.7 to 1
TAIL = 10     # seconds after an ending that go with it, if nobody speaks there either


def places(duration, bytes_, listed):
    """The part of the episode to listen to for each song."""
    rate = bytes_ / duration
    if rate <= LIGHT:
        return {'intro': (0, min(480, duration * 0.45)), 'ending': (duration - min(270, duration * 0.45), duration)}
    times = {kind: said(kind, listed) for kind in ('intro', 'ending')}
    return {kind: (max(0, t[0][0] - 15), min(duration, t[0][1] + 15)) for kind, t in times.items() if t and rate <= HEAVY}


def said(kind, listed):
    """All times that the list has for this kind, also those that titles.py does not trust."""
    return [*(listed.get(kind) or []), *((listed.get('maybe') or {}).get(kind) or [])]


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
    """What left and right share, and how they differ. Speech is in the middle, so the difference is nearly free of it: there, a song stays the same
    while someone talks."""
    sides, middle = load(url, track, start, length, patience)
    return [middle / 2, sides / 2]


def kept(known, name):
    """The same two of a sound that was remembered. Older ones lack the difference."""
    return [known[key] for key in (name, name + '_sides') if key in known]


def keep(name, sounds):
    return dict(zip((name, name + '_sides'), (s.astype(np.int16) for s in sounds)))


def names(kind):
    """What the songs of a show are remembered as, the newest first."""
    return [kind, *(f'{kind}.{n}' for n in range(1, KEPT))]


def missed(known, kind, season):
    return int(known.get(kind + '_misses', 0)) if known.get(kind + '_season') == season else 0


def piece(sounds, first, last):
    return [s[round(max(0, first) * RATE):round(last * RATE)] for s in sounds]


def told(now, before):
    """When a voice belongs to the song itself, a narrator for example: another episode has exactly the same there."""
    def same(x, y):
        n, x = min(len(x), len(y)) - 8, x[4:]   # one of them may begin a few samples later
        return n > 0 and max(np.dot(x[:n], y[d:d + n]) / (np.linalg.norm(x[:n]) * np.linalg.norm(y[d:d + n]) + 1) for d in range(9)) > 0.9
    return [(a, b) for a, b in speech.hear(now[0])[0] if same(piece(now, a, b)[0], piece(before, a, b)[0])]


def cut(at, end, sure, sounds, voices=()):
    """What to skip between two times, because nobody speaks there: (for certain, only maybe). sounds is what sound() gave for exactly that part, and voices are
    those of the song itself. Lists can be wrong, and a fight or a landscape belongs to the story: unless the part is sure, someone has to sing."""
    spoken, singing = speech.hear(sounds[0])
    first, long, ways = 0, end - at, ([], [])
    for a, b in [*spoken, (long, long)]:
        if any(c - 0.5 < a and b < d + 0.5 for c, d in voices) and a < long:
            continue
        a = min(a, long)
        if a - first >= min(QUIET, long / 2):
            certain = sure or np.mean(singing[int(first):int(a)] > 0.1) >= SUNG
            ways[not certain].append([round(float(at + first), 2), round(float(at + a), 2)])
        first = max(first, b)
    return ways


def last(kind, end, duration):
    return duration if kind == 'ending' and duration - end < TAIL else end


def locate(song, four, until, near, everywhere):
    """Where a known song starts. First tried near the times given, then everywhere between two times, with four-second pieces.
    None if it is not there, False if that is not certain."""
    length, unheard = len(song[0]) / RATE, []

    def start_by(spot):   # as far as the four seconds at this spot tell
        spot, left = max(0, spot), until - time.time()
        heard = four(spot, left) if left > 0 else [()]
        if len(heard[0]) < 3 * RATE:
            unheard.append(spot)
            return None
        at, strength = max((shift(p, s) for p, s in zip(heard, song)), key=lambda found: found[1])
        return spot - at / RATE if strength >= 2 else None

    def whole(at):   # its beginning and its end are both there: some episodes only play a part of it
        with ThreadPoolExecutor(2) as pair:
            first, last = pair.map(start_by, (at + length * 0.1, at + length * 0.9 - 4))
        return first if None not in (first, last) and abs(first - last) < 0.1 else None

    for at in near:
        start = whole(at)
        if start is not None:
            return start
    if not everywhere:
        return False
    pool, step = ThreadPoolExecutor(2), max(8, (length - 4) / 2)
    unheard.clear()
    for at in pool.map(start_by, np.arange(*everywhere, step if everywhere[0] < everywhere[1] else -step)):
        start = whole(at) if at is not None else None
        if start is not None:
            pool.shutdown(wait=False, cancel_futures=True)
            return start
    return False if unheard else None


def shared(a, b):
    """The longest stretch that two sounds share: (start in a, start in b, length) in seconds. None if that is shorter than 12 seconds. Each sound is what
    sound() gives."""
    long_a, long_b = len(a[0]), len(b[0])
    if min(long_a, long_b) < 12 * RATE:
        return None
    n, lag, clearest = 1 << (long_a + long_b).bit_length(), 0, 0
    for x, y in zip(a, b):
        cross = np.fft.rfft(x, n) * np.conj(np.fft.rfft(y, n))
        cross /= np.abs(cross) + 1e-3 * np.abs(cross).max() + 1e-9
        fits = np.fft.irfft(cross, n)
        clear = fits.max() / (fits.std() + 1e-9)
        if clear > clearest:
            lag, clearest = int(fits.argmax()), clear
    lag -= n if lag > n // 2 else 0
    first_a, first_b = max(lag, 0), max(-lag, 0)
    size = min(long_a - first_a, long_b - first_b)
    if size < 12 * RATE:
        return None
    # How alike each fifth of a second is, twenty times per second. Two releases can differ by a few samples.
    window, hop, likeness = RATE // 5, RATE // 20, []
    total = lambda s: (lambda c: c[window::hop] - c[:-window:hop])(np.concatenate(([0.0], np.cumsum(s))))
    for a_part, b_part in zip(a, b):
        x, y = np.asarray(a_part[first_a:first_a + size], np.float64), np.asarray(b_part[first_b:first_b + size], np.float64)
        power = np.sqrt(total(x * x) * total(y * y)) + 1e-9
        likeness.append(np.max([total(x * np.roll(y, d)) / power for d in range(-2, 3)], axis=0) * (power / window > 30 ** 2))   # silence, below -60 dB, is not alike
    likeness = [*np.max(likeness, axis=0), 0]
    best, start, last, gap = (0, 0), None, 0, 0
    for i, alike in enumerate(likeness):
        if alike > 0.8:
            start, last, gap = i if start is None else start, i, 0
        elif start is not None:
            gap += alike < 0.25   # speech and noises on top of a song make it less alike, but outside of it nothing is
            if gap > 20 or i == len(likeness) - 1:   # a second of something else
                best, start, gap = max(best, (last - start, start)), None, 0
    length = (best[0] * hop + window) / RATE
    return (first_a / RATE + best[1] * hop / RATE, first_b / RATE + best[1] * hop / RATE, length) if length >= 12 else None


def find(kind, url, track, duration, bytes_, show, season, listed):
    parts, sure, voices = listed.get(kind) or [], (listed.get('named') or {}).get(kind), ()
    found, heavy = {}, bytes_ / duration > HEAVY
    if not sure:
        known, pieces, until = recall(show), {}, time.time() + ENOUGH

        def four(spot, patience):   # seconds. Another song is looked for in the same ones
            if spot not in pieces:
                pieces[spot] = sound(url, track, spot, 4, patience)
            return pieces[spot]

        long = min(duration * 0.45, 600 if kind == 'intro' else 400)
        everywhere = not heavy and ((0, long) if kind == 'intro' else (duration - 5, duration - long))
        for name in names(kind):
            if name not in known:
                continue
            tried, at = kept(known, name), float(known[name + '_at'])
            near = [at if kind == 'intro' else duration - at] + [times[0] for times in said(kind, listed)]
            start = locate(tried, four, until, near, everywhere)
            if start is not None and start is not False:
                remember(show, known | {name + '_at': start if kind == 'intro' else duration - start, kind + '_misses': 0, kind + '_season': season})
                voices = known.get(name + '_told', np.zeros((0, 2))) + min(0, start)
                parts, sure = [[max(0, start), min(duration, start + len(tried[0]) / RATE)]], True
                break
        else:
            if missed(known, kind, season) < TRIES and kind in places(duration, bytes_, listed):
                found['new'] = True
    skip, offer = [], []
    for at, end in parts:
        end = last(kind, end, duration)
        heard = [()] if heavy else sound(url, track, at, end - at, ENOUGH)
        if len(heard[0]) < (end - at) * RATE * 0.9:
            return found | {'offer': {kind: parts}}
        certain, maybe = cut(at, end, sure, heard, voices)
        skip, offer = skip + certain, offer + maybe
    return found | {kind: skip} | ({'offer': {kind: offer}} if offer and not listed.get('drawn') else {})


def learn(kind, url, track, duration, bytes_, show, season, listed, episode):
    known, (start, end) = recall(show), places(duration, bytes_, listed)[kind]
    heard, before = sound(url, track, start, end - start, 600), kept(known, kind + '_heard')
    if str(known.get(kind + '_in')) == episode or len(heard[0]) < (end - start) * RATE * 0.9:
        return {}   # the same episode again, or it did not load
    then, now, length = before and shared(before, heard) or (0, 0, 0)
    at = now + start
    if not 12 <= length <= 240 or length < SONG and not any(min(b, at + length) - max(a, at) > length / 2 for a, b in said(kind, listed)):
        remember(show, known | keep(kind + '_heard', heard) | {kind + '_in': episode, kind + '_season': season, kind + '_misses': missed(known, kind, season) + bool(before)})
        return {}
    song = piece(heard, now, now + length)
    voices = told(song, piece(before, then, then + length))
    kinds, parts = names(kind), ('', '_sides', '_at', '_told')
    older = {new + part: known[old + part] for old, new in zip(kinds, kinds[1:]) for part in parts if old + part in known}
    remember(show, {k: v for k, v in known.items() if not k.startswith((kind + '_heard', kind + '_in'))} | older | keep(kind, song) |
             {kind + '_at': at if kind == 'intro' else duration - at, kind + '_told': np.reshape(voices, (-1, 2)), kind + '_season': season, kind + '_misses': 0})
    till = last(kind, at + length, duration)
    return {kind: cut(at, till, True, piece(heard, now, till - start), voices)[0]}


def main(what, kinds, url, track, duration, bytes_, title, listed):
    show, episode = title.rpartition(' (')[0].partition(' - ')[0], hashlib.sha1(title.encode()).hexdigest()
    season = int((re.search(r'\((\d+)x\d+\)$', title) or [0, 0])[1])
    asked, found, offer = (url, track, float(duration), float(bytes_), show, season, json.loads(listed)), {}, {}
    for kind in kinds.split(','):
        found |= find(kind, *asked) if what == 'find' else learn(kind, *asked, episode)
        offer |= found.pop('offer', {})
    return found | ({'offer': offer} if offer else {})


if __name__ == '__main__':
    spare(Path(__file__).parent)
    what, kinds, match_audio.FFMPEG, *rest = sys.argv[1:]
    print(json.dumps(main(what, kinds, *rest)), flush=True)
    os._exit(0)   # without waiting for pieces that are no longer needed
