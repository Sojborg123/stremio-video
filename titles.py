"""Looks the playing title up: is it animated, and when do its intro and ending run?
Usage: titles.py TITLE DURATION [skip]   (TITLE as Stremio gives it: "Show - Episode (1x02)", or a film's name)
Prints {"animated": true, "parts": {"intro": [[85.0, 173.0]], "ending": [], "maybe": {}}} or "no REASON". Without "skip", TheIntroDB is not asked."""
import json, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

CATALOGUE = 'https://v3-cinemeta.strem.io'   # Stremio's own list of titles
TIMES = 'https://api.theintrodb.org/v4/media'
CURL = Path(os.environ['SYSTEMROOT'], 'System32/curl.exe')


class Failed(Exception):
    pass


def curl(url, *options):
    # Windows' own curl, because Python lacks certificates that a fresh Windows has not fetched yet. The address goes in through
    # stdin, so that an account key in it does not show in the list of processes.
    return subprocess.run([CURL, '-sfL', '--ssl-revoke-best-effort', *options, '-K', '-'], input=f'url = {json.dumps(url)}'.encode(),
                          capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


def get(url):
    try:
        return json.loads(curl(url, '-m', '40').stdout)
    except ValueError:
        raise Failed('no answer')


def plain(name):
    return ''.join(c for c in name.casefold() if c.isalnum())


def minutes(runtime):
    hours, mins = re.search(r'(\d+) ?h', runtime or ''), re.search(r'(\d+) ?m', runtime or '')
    return (int(hours[1]) * 60 if hours else 0) + (int(mins[1]) if mins else 0)


def number(video):
    return video.get('season') or 0, video.get('episode', video.get('number')) or 0


def identify(title, duration):
    """The type and id Stremio's add-ons know a title by, and all that the catalogue says about the show or film."""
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
            fits.append((True, -gap, m['id'], m))
        for v in m.get('videos') or [] if episode else []:
            if number(v) == (int(episode[3]), int(episode[4])):
                fits.append((plain(v.get('name') or v.get('title') or '') == plain(episode[2]), -gap, v['id'], m))
    if not fits:
        raise Failed("this title is not in Stremio's own catalogue")
    return kind, *max(fits, key=lambda f: f[:2])[2:]


def following(meta, id_):
    """The next episode, if it is out: its id, and its number as titles show it."""
    episodes = sorted((v for v in meta.get('videos') or [] if number(v)[0]), key=number)
    after = [v['id'] for v in episodes].index(id_) + 1 if any(v['id'] == id_ for v in episodes) else len(episodes)
    if after == len(episodes) or (episodes[after].get('released') or '9') > datetime.now(timezone.utc).isoformat():
        raise Failed('there is no next episode yet')
    return episodes[after]['id'], '%dx%d' % number(episodes[after])


def parts(id_, title, duration, drawn):
    show, season, episode = id_.split(':')
    asked = {'imdb_id': show, 'season': season, 'episode': episode, 'duration_ms': round(duration * 1000),
             'episode_name': title.partition(' - ')[2].rpartition(' (')[0]}
    try:
        known = get(f'{TIMES}?{urlencode(asked)}')
    except Failed:
        known = {}   # nobody has sent in the times of this episode yet
    times = lambda kind, end: [((p.get('start_ms') or 0) / 1000, min(duration, (p.get('end_ms') or end) / 1000)) for p in known.get(kind) or []]
    found, maybe = {'intro': [(a, b) for a, b in times('intro', 0) if 10 <= b - a <= 240 and b < duration - 5],
                    'ending': [(a, b) for a, b in times('credits', duration * 1000) if 10 <= b - a <= 600 and a > duration / 2]}, {}
    # Anyone can send in times, and some send those of another episode or too long ones. An episode has one opening, and in an anime that lasts a minute
    # and a half. What does not fit that is only skipped when the video itself agrees: its chapters, or the song.
    for kind, listed in found.items():
        if len(listed) > 1 or drawn and any(b - a > 100 for a, b in listed):
            found[kind], maybe[kind] = [], listed
    return found | {'maybe': maybe}


if __name__ == '__main__':
    title, duration = sys.argv[1], float(sys.argv[2])
    try:
        kind, id_, meta = identify(title, duration)
        drawn = 'Animation' in (meta.get('genres') or meta.get('genre') or [])
        times = parts(id_, title, duration, drawn) if 'skip' in sys.argv[3:] and kind == 'series' else {}
        print(json.dumps({'animated': drawn, 'parts': times}))
    except Failed as why:
        print('no', why)
