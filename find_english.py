"""Finds an English version of the playing video with the user's own Stremio add-on, and how far its soundtrack is shifted.
Usage: find_english.py FFMPEG VIDEO_URL VIDEO_TRACK DURATION TITLE   (TITLE as Stremio gives it: "Show - Episode (1x02)", or a film's name)
Prints {"path", "track", "subtitles", "duration", "shift"} or "no REASON". The add-on's link is in add-on.txt next to this script.
Links can contain account keys, so they are never stored or logged."""
import json, math, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, urlencode
sys.path.insert(0, str(Path(__file__).parent))   # the bundled Python does not look next to the script
import match_audio

ADDON = Path(__file__).with_name('add-on.txt')
CATALOGUE = 'https://v3-cinemeta.strem.io'   # Stremio's own list of titles
CURL = Path(os.environ['SYSTEMROOT'], 'System32/curl.exe')
IDEAL = 5e6 / 8                              # bytes per second: small enough to compare quickly, large enough for surround sound
ENGLISH = re.compile(r'\b(english|eng|en|dual)\b|🇬🇧|🇺🇸', re.I)
SEVERAL = re.compile(r'\bmulti\b', re.I)   # often with English, but French releases use it without
FOREIGN = re.compile(r'[🇦-🇿]{2}|\b(ita|italian|(true)?french|vff|vostfr|ger|german|lat|latino|castellano|esp|spanish|rus|russian|ukr|pol|polish|'
                     r'tur|turkish|hin|hindi|tam|tamil|tel|telugu|por|portuguese|dublado|jpn|japanese|kor|korean|chi|chinese)\b', re.I)
CINEMA = re.compile(r'\b(hd)?(cam|ts|tc)(rip)?\b|telesync|telecine', re.I)
LENGTH = re.compile(r'⏱\ufe0f? ?(?:(\d+)h:?)? ?(\d+)m(?::?(\d+)s)?')
SEEDERS = re.compile(r'(?:👤|👥|🌱|seed\w*:?) ?(\d+)', re.I)
# Stremio plays torrents through its own server: http://127.0.0.1:11470/INFOHASH/FILE. That server stops sharing one that is no longer read.
TORRENT = re.compile(r'(https?://[^/]+)/[0-9a-f]{40}/-?\d+/?(?:\?|$)', re.I)
NOT_READY = re.compile(r'download|uncached|⏳|⬇', re.I)   # opening these makes a download service fetch them first


class Failed(Exception):
    pass


def get(url):
    # Windows' own curl, because Python lacks certificates that a fresh Windows has not fetched yet. The address goes in through
    # stdin, so that an account key in it does not show in the list of processes.
    done = subprocess.run([CURL, '-sfL', '--ssl-revoke-best-effort', '-m', '40', '-K', '-'], input=f'url = {json.dumps(url)}'.encode(),
                          capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise Failed('no answer')


def plain(name):
    return ''.join(c for c in name.casefold() if c.isalnum())


def minutes(runtime):
    hours, mins = re.search(r'(\d+) ?h', runtime or ''), re.search(r'(\d+) ?m', runtime or '')
    return (int(hours[1]) * 60 if hours else 0) + (int(mins[1]) if mins else 0)


def identify(title, duration):
    """The type and id Stremio's add-ons know a title by."""
    episode = re.fullmatch(r'(.+?) - (.*) \((\d+)x(\d+)\)', title)
    kind, name = ('series', episode[1]) if episode else ('movie', title)
    try:
        # shortcut: only titles from Stremio's own catalogue, look in others too if people miss them (such as Kitsu's anime names)
        found = get(f'{CATALOGUE}/catalog/{kind}/top/search={quote(name, safe="")}.json').get('metas') or []
        ids = [m['id'] for m in found if plain(m['name']) == plain(name)][:4]
        with ThreadPoolExecutor(4) as pool:
            metas = [m['meta'] for m in pool.map(lambda i: get(f'{CATALOGUE}/meta/{kind}/{i}.json'), ids) if m.get('meta')]
    except Failed:
        raise Failed("Stremio's list of titles did not answer")
    # Several shows and films can share a name: the episode's name settles it, or else the length.
    fits = []
    for m in metas:
        gap = abs(minutes(m.get('runtime')) - duration / 60)
        if not episode:
            fits.append((True, -gap, m['id']))
        for v in m.get('videos') or [] if episode else []:
            if (v.get('season'), v.get('episode', v.get('number'))) == (int(episode[3]), int(episode[4])):
                fits.append((plain(v.get('name') or v.get('title') or '') == plain(episode[2]), -gap, v['id']))
    if not fits:
        raise Failed("this title is not in Stremio's own catalogue")
    return kind, max(fits, key=lambda f: f[:2])[2]


def size(text):
    said = re.search(r'(\d+(?:\.\d+)?) ?([GM])i?B', text)
    return float(said[1]) * {'G': 1e9, 'M': 1e6}[said[2]] if said else 0


def rank(streams, duration, server=None):
    """The links worth opening, the most promising first. Torrents only with Stremio's server, see find()."""
    ranked, seen = {}, set()
    for s in streams:
        name, url, hints = s.get('name') or '', s.get('url') or '', s.get('behaviorHints') or {}
        if server and not url and re.fullmatch('[0-9a-fA-F]{40}', s.get('infoHash') or ''):
            file = s.get('fileIdx')
            url = f"{server}/{s['infoHash']}/{-1 if file is None else int(file)}?{urlencode([('tr', t) for t in s.get('sources') or []])}"
        torrent = bool(TORRENT.match(url))
        text = ' '.join((name, s.get('title') or '', s.get('description') or '', hints.get('filename') or '')).replace('_', ' ')
        text = re.sub('📝.*', '', text)   # languages of the subtitles
        if not re.match('https?://', url) or torrent and not server or NOT_READY.search(name) or CINEMA.search(text):
            continue
        length = LENGTH.search(text)
        if length and abs(sum(int(n or 0) * unit for n, unit in zip(length.groups(), (3600, 60, 1))) - duration) > 60:
            continue
        exact = hints.get('videoSize')
        same = {v for v in (exact, hints.get('filename')) if v}
        if same & seen:
            continue   # the same file from another source
        seen |= same
        language = 0 if ENGLISH.search(text) else 1 if SEVERAL.search(text) else 3 if FOREIGN.search(text) else 2
        bytes_ = exact or size(text)
        seeders = SEEDERS.search(text)
        slow = torrent and int(seeders[1] if seeders else 0) < 5
        ranked.setdefault(url, (language, torrent, slow, abs(math.log(bytes_ / duration / IDEAL)) if bytes_ else 1))
    return sorted(ranked, key=ranked.get)


def english(tracks):
    """The first full English track, not one with only comments or signs. The same choice as pick() in english.lua."""
    for t in tracks:
        tags = {k.lower(): v.lower() for k, v in t.get('tags', {}).items()}
        partial = t.get('disposition', {}).get('forced') or re.search('comment|forced|sign', tags.get('title', ''))
        if not partial and re.match('(en|eng)$|en-', tags.get('language', '')):
            return t


def look_inside(url):
    probe = Path(match_audio.FFMPEG).with_name('ffprobe.exe')
    patience = 45 if TORRENT.match(url) else 15   # a torrent first has to find others who have it
    try:
        out = subprocess.run([probe, '-v', 'quiet', '-rw_timeout', f'{patience}000000', '-show_entries',
                              'stream=index,codec_type,channels:stream_tags=language,title:stream_disposition=forced:format=duration', '-of', 'json', url],
                             capture_output=True, timeout=patience * 2, creationflags=subprocess.CREATE_NO_WINDOW).stdout
        info = json.loads(out)
        length = float(info['format']['duration'])
    except (ValueError, KeyError, subprocess.TimeoutExpired):
        return None
    audio, subtitles = (english([s for s in info['streams'] if s.get('codec_type') == kind]) for kind in ('audio', 'subtitle'))
    return audio and {'path': url, 'track': audio['index'], 'channels': audio.get('channels', 0), 'duration': length,
                      'subtitles': subtitles and subtitles['index']}


def find(video, track, duration, title):
    kind, id_ = identify(title, duration)
    base = ADDON.read_text('utf-8').strip().partition('/manifest.json')[0]
    try:
        streams = get(f'{base}/stream/{kind}/{quote(id_, safe="")}.json').get('streams') or []
    except Failed:
        raise Failed('your addon did not answer')
    # Opening a torrent shares it with strangers from this PC's own address. So only when the playing video is a torrent already,
    # never for someone who watches through a service that keeps them out of that.
    playing = TORRENT.match(video)
    links = rank(streams, duration, playing and playing[1])
    if not links:
        raise Failed('your addon only has torrents, and this video is not one' if any(s.get('infoHash') for s in streams)
                     else 'your addon has nothing for this')
    opened, fitting = [], []
    # Two at a time and never more than eight, because a download service puts each one it opens on the user's list.
    for start in range(0, 8, 2):
        with ThreadPoolExecutor(2) as pool:
            new = [v for v in pool.map(look_inside, links[start:start + 2]) if v]
        opened += new
        for version in sorted((v for v in new if abs(v['duration'] - duration) <= 60), key=lambda v: v['channels'] < 6):
            fitting.append(version)
            if found := line_up(video, track, version, duration, match_audio.QUICK):
                return found
    if not fitting:
        raise Failed('the English versions have a different length' if opened else 'none of the versions has English audio')
    found = line_up(video, track, fitting[0], duration, match_audio.THOROUGH)
    if not found:
        raise Failed('the English versions are a different cut')
    return found


def line_up(video, track, version, duration, effort):
    result = match_audio.main(video, track, version['path'], version['track'], duration, [effort])
    return version | {'shift': float(result[3:])} if result.startswith('ok ') else None


if __name__ == '__main__':
    match_audio.FFMPEG = sys.argv[1]
    try:
        print(json.dumps(find(sys.argv[2], sys.argv[3], float(sys.argv[4]), sys.argv[5])))
    except Failed as why:
        print('no', why)
