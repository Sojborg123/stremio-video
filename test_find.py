"""Checks how titles.py looks up titles, find_english.py picks versions and songs.py finds openings, without the internet: python test_find.py"""
import json, os, subprocess, sys, tempfile, time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent))
import find_english as f
import numpy as np
import songs
import spare
import titles

SHOWS = {'tt1': [('Extra', 0, 1), ('Pilot', 1, 1), ('Two', 1, 2), ('Back', 2, 1), ('Later', 2, 2)], 'tt2': [('Other start', 1, 1)], 'tt3': [('Pilot', 1, 1)]}
LENGTHS = {'tt1': '60 min', 'tt2': '24 min', 'tt3': '24 min', 'tt4': '2h 17min', 'tt5': '155 min'}


TIMES = {}   # what TheIntroDB says about the episode asked for
VERSIONS = []


def answer(url):
    if url.startswith(titles.TIMES):
        return TIMES
    if '/stream/' in url:
        return {'streams': VERSIONS} if url in ('https://addon/KEY/stream/series/tt1%3A1%3A2.json', 'https://addon/KEY/stream/series/tt1%3A1%3A1.json') else {}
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

TIMES = {'intro': [{'start_ms': None, 'end_ms': 90000}, {'start_ms': 200000, 'end_ms': 203000}, {'start_ms': 300000, 'end_ms': 390000}],
         'credits': [{'start_ms': 1400000, 'end_ms': None}, {'start_ms': 100000, 'end_ms': 200000}]}
times = lambda duration, drawn=False: titles.parts('tt1:1:1', 'The Show - Pilot (1x01)', duration, drawn)
# Not the one of 3 seconds, nor an ending at the start. Two openings cannot both be right, so neither is trusted.
assert times(1500) == {'intro': [], 'ending': [(1400, 1500)], 'maybe': {'intro': [(0, 90), (300, 390)]}}
assert times(392) == {'intro': [(0, 90)], 'ending': [], 'maybe': {}}               # nor one that runs to the end
TIMES = {'intro': [{'start_ms': 65000, 'end_ms': 195000}]}
assert times(1500)['intro'] == [(65, 195)] and times(1500, True) == {'intro': [], 'ending': [], 'maybe': {'intro': [(65, 195)]}}   # too long for an anime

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

# Compared is the track in the language of the playing video, which fits everywhere. With the dub only if the version lacks that one.
sound = [{'index': 1, 'tags': {'language': 'rus'}}, {'index': 2, 'tags': {'language': 'ja', 'title': 'Commentary'}}, {'index': 3, 'tags': {'language': 'ja'}}, {'index': 4, 'tags': {'LANGUAGE': 'eng'}}, {'index': 5}]
assert [f.tongue(t) for t in sound] == ['rus', None, 'jpn', 'eng', None]
version = {'track': 4, 'spoken': {'rus': 1, 'jpn': 3, 'eng': 4}}
assert [f.comparable(version, language) for language in ('jpn', 'rus', 'kor', None)] == [3, 1, 4, 4] and f.comparable({'track': 4}, 'jpn') == 4

# Ahead of time: the version for the next episode, whose length only the add-on knows.
INSIDE = {'http://a/20': (4200, 6, 0), 'http://a/21': (2990, 2, 0.2), 'http://a/22': (2995, 6, 0)}   # length, channels, seconds to open
# Pieces of the English version that were saved ahead line up the same way, also when ffmpeg gives one a few samples less.
m, prepare = f.match_audio, f.match_audio.prepare
noise, m.READY = np.random.default_rng(1).normal(size=(2, 1500 * m.RATE)), Path(tempfile.gettempdir(), 'stremio-video-test.npy')
def load(url, track, start, length):   # the English version runs 2.5 s behind
    first = round((start - (2.5 if url == 'english' else 0)) * m.RATE)
    return noise[:, first:first + length * m.RATE - (3 if start > 750 else 0)]
real, m.load = m.load, load
prepare('english', 1, 1500)
assert m.main('video', 0, 'english', 1, 1500, (m.QUICK,), np.load(m.READY)) == 'ok -2.500' == m.main('video', 0, 'english', 1, 1500)
assert m.take_ready().shape[:2] == (2, 2) and not m.READY.exists()
m.READY.write_bytes(b'\x93NUMPY')
assert m.take_ready() is None and not m.READY.exists() and m.take_ready() is None
with tempfile.TemporaryDirectory() as folder:
    cache = Path(folder) / 'worked.json'
    cache.write_text('{"saved":"before"}')
    with patch.object(f, 'WORKED', cache), patch.object(Path, 'replace', side_effect=OSError('disk full')):
        f.remember('new', [{'url': 'local', 'behaviorHints': {'bingeGroup': 'kind'}}], 'local')
        assert f.worked() == {'saved': 'before'} and not list(cache.parent.glob('*.tmp'))
    cache.write_text('[]')
    with patch.object(f, 'WORKED', cache):
        assert f.worked() == {}
    settings = Path(folder) / 'settings.json'
    settings.write_text('{')

    def affinity(_, current, _system):
        current._obj.value = 7

    def synced(_):
        settings.write_text(json.dumps({'faulty': {str(os.cpu_count()): [1, 1]}}))

    with patch.object(spare, 'WINDOWS', True), patch.object(spare.ctypes, 'WinDLL', create=True) as windows, patch.object(spare.time, 'sleep', synced):
        kernel = windows.return_value
        kernel.GetProcessAffinityMask.side_effect = affinity
        spare.spare(folder)
        assert kernel.SetProcessAffinityMask.call_args.args[1].value == 5
# A dub has only music and noises in common with the original. Where people just talk, nothing fits: then other spots decide. Not for another cut, or another film.
fetched, other = [], np.random.default_rng(2).normal(size=(2, 1500 * m.RATE))


def load(url, track, start, length):
    fetched.append((url, start))
    talk = 1500 * 0.25 < start < 1500 * 0.35
    late = 0 if url == 'video' else 4 if url == 'cut' and start > 750 else 2.5
    first = round((start - late) * m.RATE)
    return (other if url == 'film' or url in ('dub', 'cut') and talk else noise)[:, first:first + length * m.RATE]


m.load = load
assert m.main('video', 0, 'dub', 1, 1500, (m.QUICK,)) == 'ok -2.500'
assert m.main('video', 0, 'dub', 1, 1500, (m.QUICK,), [m.load('dub', 1, 1500 * spot - 8, 24) for spot in m.SPOTS[:2]]) == 'ok -2.500'   # also if two were saved ahead
assert m.main('video', 0, 'cut', 1, 1500, (m.QUICK,)).startswith('no ')
fetched.clear()
assert m.main('video', 0, 'film', 1, 1500, (m.QUICK,)).startswith('no ') and len(fetched) == 4, fetched   # nothing fits at both: no more is loaded
m.load = real

# Four episodes with the same opening and ending, all at other times. The first lacks the opening, the fourth only has half of it.
# In the next two, people talk during the opening, and in one of those it is silent after it. Speech is in the middle: only the first of the two sounds has it.
# The last ones are of another season, with another ending.
made = lambda seed, seconds: np.random.default_rng(seed).standard_normal((2, seconds * m.RATE), 'f4') * [[2000], [500]]
def made_up(seed, opening, ending, played=90, talk=None, last=99):
    sound = made(seed, 1400)
    for song, at in (made(98, 90)[:, :played * m.RATE], opening), (made(last, 60), ending):
        if at is not None:
            sound[:, round(at * m.RATE):][:, :song.shape[1]] = song
    if talk:
        first, till = (round((opening + t) * m.RATE) for t in talk)
        sound[0, first:till] += made(seed + 10, 100)[0, :till - first] * 2
        first = round(opening * m.RATE)
        sound[:, first + 90 * m.RATE:first + (92 if seed == 5 else 90) * m.RATE] = 0
    return sound
EPISODES, heard = {'1': made_up(1, None, 1300), '2': made_up(2, 61.4, 1310.2), '3': made_up(3, 203.5, 1290), '4': made_up(4, 100, 1310.2, 45),
                   '5': made_up(5, 30.3, 1300, talk=(5, 40)), '6': made_up(6, 150.7, 1300, talk=(10, 45)), '7': made_up(7, 80, 1300, 20), '8': made_up(8, 90, 1300, 20),
                   '2x1': made_up(21, 61.4, 1335, last=97), '2x2': made_up(22, 61.4, 1320, last=97)}, []
TALK, now, sings = {'5': (35.3, 70.3), '6': (160.7, 195.7)}, [''], [1]
def listen(url, track, start, length, patience=90):
    heard.append(length)
    now[0] = url
    middle, sides = EPISODES[url][:, round(start * m.RATE):][:, :length if length > 1400 else round(length * m.RATE)] * 2
    return sides, middle
def hear(sound):   # in place of the network: it knows when they talk, and finds out what it was given
    ours, (a, b) = EPISODES[now[0]][0], TALK.get(now[0], (0, 0))
    start, long = np.flatnonzero((ours[:-1] == sound[0]) & (ours[1:] == sound[1]))[0] / m.RATE, len(sound) / m.RATE
    return [(a - start, b - start)] if a < start + long and b > start else [], np.full(int(long), sings[0])
def watch(number, what, kinds='intro,ending', listed='{"intro": [], "ending": []}', bytes_=1.4e9):
    heard.clear()
    return songs.main(what, kinds, number, 1, 1400, bytes_, f'The Show - Name ({number})' if 'x' in number else f'The Show - Name (1x0{number})', listed)
def same(found, **expected):   # to a quarter of a second
    return found.keys() == expected.keys() and all(k == 'new' or np.allclose(found[k], [expected[k]], atol=0.25) for k in found)
nothing, songs.load, network, songs.speech.hear = {'intro': [], 'ending': []}, listen, songs.speech.hear, hear
with tempfile.TemporaryDirectory() as folder:
    songs.SONGS = Path(folder, 'songs')
    assert watch('1', 'find') == nothing | {'new': True} and not heard
    assert watch('1', 'learn') == {} == watch('1', 'learn')              # nothing to compare with, and not with itself either
    assert same(watch('2', 'learn'), ending=(1310.2, 1370.2))
    assert same(watch('3', 'find', 'ending'), ending=(1290, 1350)) and watch('3', 'find', 'intro') == {'intro': [], 'new': True}
    assert same(watch('3', 'learn', 'intro'), intro=(203.5, 293.5))
    assert same(watch('3', 'find'), intro=(203.5, 293.5), ending=(1290, 1350)) and sum(heard) == 16 + 90 + 60   # seconds: where they were last time, and if someone speaks
    assert same(watch('2', 'find'), intro=(61.4, 151.4), ending=(1310.2, 1370.2))
    assert watch('4', 'find', 'intro') == {'intro': [], 'new': True}     # half an opening is not it
    # Another season has another ending, which is learned as well, also after a season without any. Those of the first season are still known.
    songs.remember('The Show', songs.recall('The Show') | {'ending_misses': songs.TRIES})
    assert songs.missed(songs.recall('The Show'), 'ending', 1) == songs.TRIES and watch('2x1', 'find', 'ending') == {'ending': [], 'new': True}
    assert watch('2x1', 'learn', 'ending') == {} and same(watch('2x2', 'learn', 'ending'), ending=(1320, 1380))
    assert same(watch('2x1', 'find', 'ending'), ending=(1335, 1400)) and same(watch('3', 'find', 'ending'), ending=(1290, 1350))   # what little comes after it goes with it
    # Nobody misses what is said during a song.
    songs.SONGS = Path(folder, 'talk')
    assert watch('5', 'learn', 'intro') == {} and same(watch('6', 'learn', 'intro'), intro=(195.7, 240.7))   # the silence after it is no part of it
    assert same(watch('5', 'find', 'intro'), intro=(70.3, 120.3))
    TALK['2'] = 80, 125
    assert watch('2', 'find', 'intro') == {'intro': []}                                                       # what is left is too short to jump over
    assert songs.recall('The Show')['intro_told'].shape == (0, 2)
    TALK['5'], TALK['6'] = (30.3, 60), (150.7, 180.4)                                                         # but a narrator who always says the same is part of it
    EPISODES['5'], EPISODES['6'] = made_up(5, 30.3, 1300), made_up(6, 150.7, 1300)
    songs.SONGS = Path(folder, 'narrator')
    assert watch('5', 'learn', 'intro') == {} and same(watch('6', 'learn', 'intro'), intro=(150.7, 240.7)) and same(watch('5', 'find', 'intro'), intro=(30.3, 120.3))
    songs.SONGS = Path(folder, 'short')
    assert watch('7', 'learn', 'intro') == {} == watch('8', 'learn', 'intro')                                 # music that two scenes share is no opening
    listed = '{"intro": [], "ending": [], "maybe": {"intro": [[88, 111], [400, 480]]}}'
    assert same(watch('7', 'learn', 'intro', listed.replace('88, 111', '79, 99')), intro=(80, 100))           # unless it is listed there
    heavy = '{"intro": [[60.0, 150.0]], "ending": []}'
    assert songs.places(1400, 1.4e10, {}) == {} and songs.places(1400, 4e9, json.loads(heavy)) == {'intro': (45, 165)}
    # Without a known song, the list only counts where someone sings. What is less certain is offered.
    songs.SONGS = Path(folder, 'list')
    assert same(watch('1', 'find', 'intro', heavy), intro=(60, 150), new=True)
    sings[0] = 0
    assert watch('1', 'find', 'intro', heavy) == {'intro': [], 'offer': {'intro': [[60, 150]]}, 'new': True}
    assert watch('1', 'find', 'intro', heavy[:-1] + ', "drawn": true}') == {'intro': [], 'new': True}
    assert watch('1', 'find', 'intro', heavy[:-1] + ', "named": {"intro": true}}') == {'intro': [[60, 150]]}
    assert watch('1', 'find', 'intro', heavy, 1.4e10) == {'offer': {'intro': [[60, 150]]}}                    # too much to download
    songs.load = lambda *a, **k: np.zeros((2, 0))
    assert watch('1', 'find', 'intro', heavy) == {'offer': {'intro': [[60, 150]]}, 'new': True}

# The network itself: Windows says something over some chords, which are as loud.
with tempfile.TemporaryDirectory() as folder:
    file = Path(folder, 'voice.wav')
    say = ("Add-Type -AssemblyName System.Speech; $voice = New-Object System.Speech.Synthesis.SpeechSynthesizer; $voice.SetOutputToWaveFile("
           f"'{file}', (New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(8000, 'Sixteen', 'Mono'))); $voice.Speak('Where have you been all this time?'); $voice.Dispose()")
    if sys.platform == 'darwin':
        subprocess.run(['say', '-o', str(file), '--file-format=WAVE', '--data-format=LEI16@8000', 'Where have you been all this time?'], check=True)
        import wave
        with wave.open(str(file), 'rb') as audio:
            voice = np.frombuffer(audio.readframes(audio.getnframes()), np.int16).astype('f4')
    else:
        subprocess.run(['powershell', '-NoProfile', '-Command', say], check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        voice = np.frombuffer(file.read_bytes()[44:], np.int16).astype('f4')
clock = np.arange(24 * m.RATE) / m.RATE
chords = np.array([(220, 277, 330), (196, 247, 294), (175, 220, 262), (165, 208, 247)])[(clock // 2 % 4).astype(int)].T
music = sum(np.sin(2 * np.pi * tone * k * clock) / k for tone in chords for k in range(1, 7)) * np.exp(-1.2 * (clock % 2)) * 2000
both = music.copy()
both[10 * m.RATE:][:len(voice)] += voice * music.std() / voice.std()
[(a, b)], _ = network(both)
assert network(music)[0] == [] and 9 < a < 10.5 and -0.5 < b - 10 - len(voice) / m.RATE < 1

compared = []
f.match_audio.prepare, f.match_audio.begin = lambda path, track, length: compared.append(track), lambda *video: (None,) * 3
f.match_audio.main = lambda video, own, path, track, *more, **begun: compared.append(track) or 'ok 0.500'
f.language = lambda video, track: 'jpn'
asked = []


def look_inside(link):
    asked.append(link)
    length, channels, delay = INSIDE[link]
    time.sleep(delay)
    return bool(channels) and {'path': link + '/direct', 'link': link, 'track': 1, 'duration': length, 'channels': channels, 'spoken': {'eng': 1, 'jpn': 2}}


f.look_inside = look_inside
f.ADDON, f.WORKED = Path(__file__).with_name('test-addon.tmp'), Path(__file__).with_name('test-found.tmp')
f.ADDON.write_text('https://addon/KEY/manifest.json')
try:
    VERSIONS = [dict(url='http://a/20', title='English ⏱️ 70m:00s 💾 2 GB'), dict(url='http://a/21', title='English ⏱️ 50m:00s 💾 2 GB'),
                dict(url='http://a/22', title='English 5.1 ⏱️ 49m:55s 💾 2 GB', behaviorHints=dict(bingeGroup='good kind'))]
    ready = f.find('http://playing/1.mkv', 1, 1500, 'The Show - Pilot (1x01)', ahead=True)
    assert (ready['link'], ready['episode']) == ('http://a/22', '1x2')   # not the one of another length, and surround sound first
    assert 'http' not in f.WORKED.read_text() and list(f.worked()) == ['The Show']
    # The kind of release that had English is opened first for the next episode, here together with one that takes long.
    VERSIONS = [dict(url=f'http://b/{i}', title='English 5.1 💾 0.9 GB') for i in range(3)] + [
        dict(url='http://b/3', title='💾 40 GB', behaviorHints=dict(bingeGroup='good kind'))]
    INSIDE = {'http://b/0': (1500, 2, 1), 'http://b/1': (1500, 0, 0), 'http://b/2': (1500, 6, 0), 'http://b/3': (1500, 0, 0)}
    found = f.find('http://playing/1.mkv', 1, 1500, 'The Show - Pilot (1x01)')
    assert asked[-4:] == ['http://b/3', 'http://b/0', 'http://b/1', 'http://b/2'], asked
    assert (found['link'], found['path'], found['shift'], found['track']) == ('http://b/2', 'http://b/2/direct', 0.5, 1)   # without waiting for the slow one
    assert compared == [2, 2], compared   # both times with the Japanese track, and yet the English one is what gets added
finally:
    f.ADDON.unlink()
    f.WORKED.unlink(missing_ok=True)
print('all good')
