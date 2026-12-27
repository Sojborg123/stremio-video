"""Checks how find_english.py picks titles and versions, without the internet: python test_find.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import find_english as f

SHOWS = {'tt1': [('Pilot', 1, 1), ('Two', 1, 2)], 'tt2': [('Other start', 1, 1)], 'tt3': [('Pilot', 1, 1)]}
LENGTHS = {'tt1': '60 min', 'tt2': '24 min', 'tt3': '24 min', 'tt4': '2h 17min', 'tt5': '155 min'}


def answer(url):
    if '/catalog/series/' in url:
        return {'metas': [{'id': 'tt3', 'name': 'The Show: Reloaded'}, {'id': 'tt2', 'name': 'The Show'}, {'id': 'tt1', 'name': 'The show!'}]}
    if '/catalog/movie/' in url:
        return {'metas': [{'id': i, 'name': 'Dune'} for i in ('tt4', 'tt5')]}
    i = url.split('/')[-1][:-5]
    videos = [{'name': n, 'season': s, 'episode': e, 'id': f'{i}:{s}:{e}'} for n, s, e in SHOWS.get(i, [])]
    return {'meta': {'id': i, 'runtime': LENGTHS[i], 'videos': videos}}


f.get = answer
assert f.identify('The Show - Pilot (1x01)', 1500) == ('series', 'tt1:1:1')         # the episode's name settles which show
assert f.identify('The Show - Renamed (1x02)', 1500) == ('series', 'tt1:1:2')
assert f.identify('The Show - Renamed (1x01)', 1500) == ('series', 'tt2:1:1')       # or else the length does
assert f.identify('Dune', 154 * 60) == ('movie', 'tt5')                             # the length settles which film
for unknown in ('The Show - Pilot (9x09)', 'Another Show - Pilot (1x01)'):
    try:
        raise SystemExit(f'{unknown}: {f.identify(unknown, 1500)}')
    except f.Failed:
        pass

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
print('all good')
