"""Checks how titles.py looks up titles and find_english.py picks versions, without the internet: python test_find.py"""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import find_english as f
import numpy as np
import titles

SHOWS = {'tt1': [('Extra', 0, 1), ('Pilot', 1, 1), ('Two', 1, 2), ('Back', 2, 1), ('Later', 2, 2)], 'tt2': [('Other start', 1, 1)], 'tt3': [('Pilot', 1, 1)]}
LENGTHS = {'tt1': '60 min', 'tt2': '24 min', 'tt3': '24 min', 'tt4': '2h 17min', 'tt5': '155 min'}


TIMES = {}   # what TheIntroDB says about the episode asked for
VERSIONS = []


def answer(url):
    if url.startswith(titles.TIMES):
        return TIMES
    if '/stream/' in url:
        return {'streams': VERSIONS} if url == 'https://addon/KEY/stream/series/tt1%3A1%3A2.json' else {}
    if '/catalog/series/' in url:
        return {'metas': [{'id': 'tt3', 'name': 'The Show: Reloaded'}, {'id': 'tt2', 'name': 'The Show'}, {'id': 'tt1', 'name': 'The show!'}]}
    if '/catalog/movie/' in url:
        return {'metas': [{'id': i, 'name': 'Dune'} for i in ('tt4', 'tt5')]}
    i = url.split('/')[-1][:-5]
    videos = [{'name': n, 'season': s, 'episode': e, 'id': f'{i}:{s}:{e}', 'released': '2999' if n == 'Later' else '2020-01-02T00:00:00.000Z'}
              for n, s, e in SHOWS.get(i, [])]
    return {'meta': {'id': i, 'runtime': LENGTHS[i], 'videos': videos}}


f.get = titles.get = answer
found = lambda title, duration: titles.identify(title, duration)[:2]
assert found('The Show - Pilot (1x01)', 1500) == ('series', 'tt1:1:1')         # the episode's name settles which show
assert found('The Show - Renamed (1x02)', 1500) == ('series', 'tt1:1:2')
assert found('The Show - Renamed (1x01)', 1500) == ('series', 'tt2:1:1')       # or else the length does
assert found('Dune', 154 * 60) == ('movie', 'tt5')                             # the length settles which film


def refused(what, *args):
    try:
        raise SystemExit(f'{args}: {what(*args)}')
    except titles.Failed as why:
        return str(why)


for unknown in ('The Show - Pilot (9x09)', 'Another Show - Pilot (1x01)'):
    refused(titles.identify, unknown, 1500)
show = titles.identify('The Show - Pilot (1x01)', 1500)[2]
assert titles.following(show, 'tt1:1:1') == ('tt1:1:2', '1x2')
assert titles.following(show, 'tt1:1:2') == ('tt1:2:1', '2x1')                      # on to the next season
assert refused(titles.following, show, 'tt1:2:1') == 'there is no next episode yet'   # not out yet
assert refused(titles.following, show, 'tt1:2:2') == 'there is no next episode yet'   # the last one

TIMES = {'intro': [{'start_ms': None, 'end_ms': 90000}, {'start_ms': 200000, 'end_ms': 203000}, {'start_ms': 300000, 'end_ms': 390000}]}
times = lambda duration: titles.intros('tt1:1:1', 'The Show - Pilot (1x01)', duration)
assert times(1500) == [(0, 90), (300, 390)]   # not the one of 3 seconds
assert times(392) == [(0, 90)]                # nor one that runs to the end

GB = 1e9
versions = [
    ('torrent', dict(infoHash='A' * 40, fileIdx=2, sources=['tracker:udp://t:1/a', 'dht:x'], title='English 1080p 👤 90 💾 2.2 GB')),
    ('slow torrent', dict(infoHash='b' * 40, title='English 1080p 👤 2 💾 2.2 GB')),
    ('served torrent', dict(url='http://127.0.0.1:11470/' + 'c' * 40 + '/0', title='English 👤 9')),
    ('not ready', dict(url='http://a/1', name='[XX download] 1080p', title='English 💾 1 GB')),
    ('other length', dict(url='http://a/8', title='English ⏱️ 1h:12m:26s 📦 2.2 GB')),
    ('cinema', dict(url='http://a/2', title='Film.2021.HDTS.English.mkv')),
    ('odd link', dict(url='file:///C:/x.mkv', title='English')),
    ('5th', dict(url='http://a/5', title='Film ITA 1080p 💾 2.3 GB')),
    ('4th', dict(url='http://a/4', title='Film 1080p WEB-DL DTS ⏱️ 59m:40s 💾 2.3 GB\n📝 English | German')),
    ('2nd', dict(url='http://a/3', title='Film 2160p\n🇬🇧 / 🇮🇹 💾 40 GB')),
    ('1st', dict(url='http://a/6', title='Film', behaviorHints=dict(filename='Film_Dual_Audio.mkv', videoSize=1.2 * GB))),
    ('same file', dict(url='http://a/9', title='English', behaviorHints=dict(videoSize=1.2 * GB))),
    ('same name', dict(url='http://a/10', title='English', behaviorHints=dict(filename='Film_Dual_Audio.mkv', videoSize=1.3 * GB))),
    ('3rd', dict(url='http://a/7', title='Film.MULTi.FRENCH.1080p 💾 2.2 GB')),
]
streams = [v for _, v in versions]
assert f.rank(streams, 3600) == [f'http://a/{n}' for n in (6, 3, 7, 4, 5)]          # no torrents unless one is playing already
ranked = f.rank(streams, 3600, 'http://127.0.0.1:11470')
assert ranked[:2] == [f'http://a/{n}' for n in (6, 3)] and ranked[5:] == [f'http://a/{n}' for n in (7, 4, 5)]
assert ranked[2:5] == ['http://127.0.0.1:11470/' + 'A' * 40 + '/2?tr=tracker%3Audp%3A%2F%2Ft%3A1%2Fa&tr=dht%3Ax',
                       'http://127.0.0.1:11470/' + 'c' * 40 + '/0', 'http://127.0.0.1:11470/' + 'b' * 40 + '/-1?']
assert f.TORRENT.match('http://127.0.0.1:11470/' + 'c' * 40 + '/0?tr=x')[1] == 'http://127.0.0.1:11470'
assert not f.TORRENT.match('https://service/' + 'c' * 40 + '/film.mkv')
assert f.english([{'index': 1, 'tags': {'language': 'eng', 'title': 'Commentary'}}, {'index': 2, 'tags': {'language': 'eng'}}])['index'] == 2
assert f.english([{'index': 1, 'tags': {'language': 'jpn'}}, {'index': 2}]) is None
subtitles = [{'index': 3, 'tags': {'language': 'eng', 'title': 'Signs & Songs'}}, {'index': 4, 'tags': {'language': 'eng', 'title': 'Full (Dialogue + Signs)'}}]
assert (f.english(subtitles)['index'], f.english(subtitles, signs=True)['index']) == (4, 3)
assert f.english([{'index': 5, 'tags': {'language': 'eng'}, 'disposition': {'forced': 1}}], signs=True)['index'] == 5

# Ahead of time: the version for the next episode, whose length only the add-on knows.
INSIDE = {'http://a/20': (3000, 6), 'http://a/21': (2990, 2), 'http://a/22': (2995, 6)}
# Pieces of the English version that were saved ahead line up the same way, also when ffmpeg gives one a few samples less.
m, prepare = f.match_audio, f.match_audio.prepare
noise, m.READY = np.random.default_rng(1).normal(size=(2, 1500 * m.RATE)), Path(tempfile.gettempdir(), 'stremio-video-test.npy')
def load(url, track, start, length):   # the English version runs 2.5 s behind
    first = round((start - (2.5 if url == 'english' else 0)) * m.RATE)
    return noise[:, first:first + length * m.RATE - (3 if start > 750 else 0)]
real, m.load = m.load, load
prepare('english', 1, 1500)
assert m.main('video', 0, 'english', 1, 1500, (m.QUICK,), np.load(m.READY)) == 'ok -2.500' == m.main('video', 0, 'english', 1, 1500)
m.READY.unlink()
m.load = real

f.match_audio.prepare = lambda *version: None
f.look_inside = lambda url: {'path': url, 'track': 1, 'duration': INSIDE[url][0], 'channels': INSIDE[url][1]}
VERSIONS = [dict(url='http://a/20', title='English ⏱️ 70m:00s 💾 2 GB'), dict(url='http://a/21', title='English ⏱️ 50m:00s 💾 2 GB'),
            dict(url='http://a/22', title='English ⏱️ 49m:55s 💾 3 GB')]
f.ADDON = Path(__file__).with_name('test-addon.tmp')
f.ADDON.write_text('https://addon/KEY/manifest.json')
try:
    ready = f.find('http://playing/1.mkv', 1, 1500, 'The Show - Pilot (1x01)', ahead=True)
finally:
    f.ADDON.unlink()
assert (ready['path'], ready['episode']) == ('http://a/22', '1x2')   # not the one of another length, and surround sound first
print('all good')
