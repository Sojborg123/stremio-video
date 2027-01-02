"""Finds an English version of the playing video with the user's own Stremio add-on, and how far its soundtrack is shifted.
Usage: find_english.py FFMPEG VIDEO_URL VIDEO_TRACK DURATION TITLE [next]   (TITLE as Stremio gives it: "Show - Episode (1x02)", or a film's name)
Prints {"path", "link", "track", "subtitles", "signs", "duration", "shift"} or "no REASON". "path" is where the add-on's "link" leads.
With "next" it looks for the episode after this one instead, and prints "episode" ("1x3") instead of "shift".
The address of the add-on itself is in add-on.txt next to this script.
Links can contain account keys, so they are never stored or logged."""
import hashlib, json, math, os, re, subprocess, sys
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from itertools import islice
from pathlib import Path
from urllib.parse import quote, urlencode
sys.path.insert(0, str(Path(__file__).parent))   # the bundled Python does not look next to the script
import match_audio
from spare import end_together, spare, writing
from titles import Failed, curl, following, get, identify

ADDON = Path(__file__).with_name('add-on.txt')
WORKED = Path(__file__).with_name('english-found.json')   # for each show, a fingerprint of the kind of release that had English
IDEAL = 5e6 / 8                              # bytes per second: small enough to compare quickly, large enough for surround sound
ENGLISH = re.compile(r'\b(english|eng|en|dual)\b|🇬🇧|🇺🇸', re.I)
SEVERAL = re.compile(r'\bmulti\b', re.I)   # often with English, but French releases use it without
FOREIGN = re.compile(r'[🇦-🇿]{2}|\b(ita|italian|(true)?french|vff|vostfr|ger|german|lat|latino|castellano|esp|spanish|rus|russian|ukr|pol|polish|'
                     r'tur|turkish|hin|hindi|tam|tamil|tel|telugu|por|portuguese|dublado|jpn|japanese|kor|korean|chi|chinese)\b', re.I)
CINEMA = re.compile(r'\b(hd)?(cam|ts|tc)(rip)?\b|telesync|telecine', re.I)
LENGTH = re.compile(r'⏱\ufe0f? ?(?:(\d+)h:?)? ?(\d+)m(?::?(\d+)s)?')
SURROUND = re.compile(r'(?<!\d)[57][. ]1(?!\d)|\b(atmos|dts|truehd)\b', re.I)
SEEDERS = re.compile(r'(?:👤|👥|🌱|seed\w*:?) ?(\d+)', re.I)
# Stremio plays torrents through its own server: http://127.0.0.1:11470/INFOHASH/FILE. That server stops sharing one that is no longer read.
TORRENT = re.compile(r'(https?://(?:127\.0\.0\.1|localhost)(?::\d+)?(?=/[0-9a-f]{40}/)|https?://[^/]+(?=/[0-9a-f]{40}/-?\d+/?(?:\?|$)))', re.I)
NOT_READY = re.compile(r'download|uncached|⏳|⬇', re.I)   # opening these makes a download service fetch them first


def size(text):
    said = re.search(r'(\d+(?:\.\d+)?) ?([GM])i?B', text)
    return float(said[1]) * {'G': 1e9, 'M': 1e6}[said[2]] if said else 0


def described(stream):
    """All that an add-on says about a version, without the languages of its subtitles."""
    hints = stream.get('behaviorHints') or {}
    text = ' '.join((stream.get('name') or '', stream.get('title') or '', stream.get('description') or '', hints.get('filename') or ''))
    return re.sub('📝.*', '', text.replace('_', ' '))


def seconds(text):
    said = LENGTH.search(text)
    return sum(int(n or 0) * unit for n, unit in zip(said.groups(), (3600, 60, 1))) if said else None


def group(stream):
    """Releases of a kind share this name across the episodes of a show. Stremio uses it to go on with the same kind."""
    name = (stream.get('behaviorHints') or {}).get('bingeGroup')
    return name and hashlib.sha1(name.encode()).hexdigest()[:12]


def worked():
    try:
        data = json.loads(WORKED.read_text('utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def rank(streams, duration, server=None, best=None):
    """The links worth opening, the most promising first: those of the group "best". Torrents only with Stremio's server, see find()."""
    ranked, seen = {}, set()
    for s in streams:
        name, url, hints = s.get('name') or '', s.get('url') or '', s.get('behaviorHints') or {}
        if server and not url and re.fullmatch('[0-9a-fA-F]{40}', s.get('infoHash') or ''):
            file = s.get('fileIdx')
            url = f"{server}/{s['infoHash']}/{-1 if file is None else int(file)}?{urlencode([('tr', t) for t in s.get('sources') or []])}"
        torrent = bool(TORRENT.match(url))
        text = described(s)
        if not re.match('https?://', url) or torrent and not server or NOT_READY.search(name) or CINEMA.search(text):
            continue
        length = seconds(text)
        if length and abs(length - duration) > 60:
            continue
        exact = hints.get('videoSize')
        same = {v for v in (exact, hints.get('filename')) if v}
        if same & seen:
            continue   # the same file from another source
        seen |= same
        language = -1 if best and group(s) == best else 0 if ENGLISH.search(text) else 1 if SEVERAL.search(text) else 3 if FOREIGN.search(text) else 2
        bytes_ = exact or size(text)
        seeders = SEEDERS.search(text)
        slow = torrent and int(seeders[1] if seeders else 0) < 5
        size_off = abs(math.log(bytes_ / duration / IDEAL)) if bytes_ else 1
        ranked.setdefault(url, (language, torrent, slow, size_off + (0 if SURROUND.search(text) else 0.2)))
    return sorted(ranked, key=ranked.get)


def english(tracks, signs=False):
    """The first full English track, not one with only comments or signs. Or the first with only signs. The same choice as pick() in english.lua."""
    for t in tracks:
        tags = {k.lower(): v.lower() for k, v in t.get('tags', {}).items()}
        title = tags.get('title', '')
        only_signs = t.get('disposition', {}).get('forced') or 'forced' in title or 'sign' in title and not re.search('full|dialog', title)
        if re.match('(en|eng)$|en-', tags.get('language', '')) and 'comment' not in title and bool(only_signs) == signs:
            return t


def tongue(track):
    """The language of a track. None if it does not say, and for comments."""
    tags = {k.lower(): v.lower() for k, v in track.get('tags', {}).items()}
    language = tags.get('language', 'und')
    return None if language == 'und' or 'comment' in tags.get('title', '') else 'jpn' if language[:2] in ('ja', 'jp') else language


def language(video, track):
    """What the playing video speaks."""
    seen = inspect(video, 5)
    return next((tongue(s) for s in seen[0] if s['index'] == int(track)), None) if seen else None


def comparable(version, language):
    """The track to compare with. In the same language, it is the same recording, and fits everywhere. A dub only has the music and the noises in common."""
    return version.get('spoken', {}).get(language, version['track'])


def direct(link):
    """Where a link leads. Services look it up again whenever it is opened. That takes a second or so, and here it happens five times."""
    if TORRENT.match(link):
        return link
    done = curl(link, '-r', '0-0', '--max-filesize', '1000000', '-m', '15', '-o', 'NUL', '-w', '%{url_effective}')
    return done.stdout.decode() if done.returncode in (0, 63) else link   # 63: it would have sent the whole file


def look_inside(link):
    url = direct(link)
    version = probe(url)
    if version is None and url != link:   # some services only let in who comes through their own link
        version = probe(link)
    return version and version | {'link': link}


def inspect(url, patience):
    """The tracks of a file and its length. None if it does not open within so many seconds."""
    ffprobe = Path(match_audio.FFMPEG).with_name('ffprobe.exe')
    try:
        out = subprocess.run([ffprobe, '-v', 'quiet', '-rw_timeout', f'{patience}000000', '-show_entries',
                              'stream=index,codec_type,channels:stream_tags=language,title:stream_disposition=forced:format=duration', '-of', 'json', url],
                             capture_output=True, timeout=patience * 2, creationflags=subprocess.CREATE_NO_WINDOW).stdout
        info = json.loads(out)
        return info['streams'], float(info['format']['duration'])
    except (ValueError, KeyError, subprocess.TimeoutExpired):
        return None


def probe(url):
    """None if it does not open, False if it has no English audio."""
    seen = inspect(url, 45 if TORRENT.match(url) else 15)   # a torrent first has to find others who have it
    if not seen:
        return None
    streams, length = seen
    sound, text = ([s for s in streams if s.get('codec_type') == kind] for kind in ('audio', 'subtitle'))
    audio, subtitles, signs = english(sound), english(text), english(text, signs=True)
    return bool(audio) and {'path': url, 'track': audio['index'], 'channels': audio.get('channels', 0), 'duration': length,
                      'subtitles': subtitles and subtitles['index'], 'signs': signs and signs['index'],
                      'spoken': {tongue(s): s['index'] for s in reversed(sound) if tongue(s)}}   # the first in each language


def find(video, track, duration, title, ahead=False):
    """For the playing video. Or, ahead of time, for the episode after it: that one still has to be lined up once it plays."""
    if not 0 < duration < math.inf:
        raise Failed('the length is unknown')
    speaks = ThreadPoolExecutor(1).submit(language, video, track)
    kind, id_, meta = identify(title, duration)
    if ahead:
        id_, episode = following(meta, id_)
    base = ADDON.read_text('utf-8').strip().partition('/manifest.json')[0]
    try:
        streams = get(f'{base}/stream/{kind}/{quote(id_, safe="")}.json').get('streams') or []
    except Failed:
        raise Failed('your addon did not answer')
    # Opening a torrent shares it with strangers from this PC's own address. So only when the playing video is a torrent already,
    # never for someone who watches through a service that keeps them out of that.
    playing = TORRENT.match(video)
    if ahead:   # how long is it? What most versions say, or else about as long as this one
        said = sorted(filter(None, map(seconds, map(described, streams))))
        duration = said[len(said) // 2] if said else duration
    show = title.rpartition(' (')[0].partition(' - ')[0] if kind == 'series' else None
    links = rank(streams, duration, playing and playing[1], worked().get(show))
    if not links:
        raise Failed('your addon only has torrents, and this video is not one' if any(s.get('infoHash') for s in streams)
                     else 'your addon has nothing for this')
    begun = None if ahead else match_audio.begin(video, track, duration)
    opened, fitting = [], []
    # Two at a time and never more than eight, because a download service puts each one it opens on the user's list.
    pool, links = ThreadPoolExecutor(2), iter(links[:4 if ahead else 8])
    looking = {pool.submit(look_inside, link) for link in islice(links, 2)}
    while looking:
        done, looking = wait(looking, return_when=FIRST_COMPLETED)
        new = [v for v in (look.result() for look in done) if v]
        opened += new
        for version in sorted((v for v in new if abs(v['duration'] - duration) <= 60), key=lambda v: v['channels'] < 6):
            if ahead:
                match_audio.prepare(version['path'], comparable(version, speaks.result()), version['duration'])
                found = version | {'episode': episode}
            else:
                fitting.append(version)
                found = line_up(video, track, version, speaks.result(), duration, match_audio.QUICK, begun)
            if found:
                remember(show, streams, version['link'])
                return found
        looking |= {pool.submit(look_inside, link) for link in islice(links, len(done))}
    if not fitting:
        raise Failed('the English versions have a different length' if opened else 'none of the versions has English audio')
    found = line_up(video, track, fitting[0], speaks.result(), duration, match_audio.THOROUGH)
    if not found:
        raise Failed('the English versions are a different cut')
    return found


def remember(show, streams, link):
    """So that the next episode starts with the right kind of release."""
    best = next((group(s) for s in streams if s.get('url') == link), None)
    if show and best:
        try:
            with writing(WORKED) as draft:
                draft.write_text(json.dumps(worked() | {show: best}), 'utf-8')
        except OSError:
            pass


def line_up(video, track, version, speaks, duration, effort, begun=(None,) * 3):
    result = match_audio.main(video, track, version['path'], comparable(version, speaks), duration, [effort], begun=begun)
    return version | {'shift': float(result[3:])} if result.startswith('ok ') else None


if __name__ == '__main__':
    end_together()
    spare(Path(__file__).parent)
    match_audio.FFMPEG = sys.argv[1]
    try:
        print(json.dumps(find(sys.argv[2], sys.argv[3], float(sys.argv[4]), sys.argv[5], 'next' in sys.argv[6:])))
    except Failed as why:
        print('no', why)
    sys.stdout.flush()
    os._exit(0)   # without waiting for versions that are still being opened
