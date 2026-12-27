"""Looks the playing title up: is it animated, and when does its intro run?
Usage: titles.py TITLE DURATION [skip]   (TITLE as Stremio gives it: "Show - Episode (1x02)", or a film's name)
Prints {"animated": true, "intros": [[85.0, 173.0]]} or "no REASON". Without "skip", TheIntroDB is not asked."""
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


def intros(id_, title, duration):
    show, season, episode = id_.split(':')
    asked = {'imdb_id': show, 'season': season, 'episode': episode, 'duration_ms': round(duration * 1000),
             'episode_name': title.partition(' - ')[2].rpartition(' (')[0]}
    try:
        known = get(f'{TIMES}?{urlencode(asked)}')
    except Failed:
        return []   # nobody has sent in the times of this episode yet
    found = [((p.get('start_ms') or 0) / 1000, (p.get('end_ms') or 0) / 1000) for p in known.get('intro') or []]
    return [(start, end) for start, end in found if 10 <= end - start <= 240 and end < duration - 5]


if __name__ == '__main__':
    title, duration = sys.argv[1], float(sys.argv[2])
    try:
        kind, id_, meta = identify(title, duration)
        times = intros(id_, title, duration) if 'skip' in sys.argv[3:] and kind == 'series' else []
        print(json.dumps({'animated': 'Animation' in (meta.get('genres') or meta.get('genre') or []), 'intros': times}))
    except Failed as why:
        print('no', why)
