"""Checks prepare.py without the internet and the graphics card: made-up episodes, a stand-in for the user's add-on and ones for the programs
that improve them. The worker is killed halfway twice, as in a crash of the PC. Takes a minute: python test_prepare.py"""
import ctypes, errno, http.server, json, os, re, shutil, subprocess, sys, tempfile, threading, time, wave, winreg
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
HERE, T = Path(__file__).resolve().parent, Path(tempfile.mkdtemp(prefix='prepare-test'))
os.environ['APP_PATH'] = str(T)   # where Stremio's server would keep its downloads. Never the user's own
(T / 'add-on.txt').write_text('http://127.0.0.1:1/manifest.json')
sys.path.insert(0, str(HERE))
import prepare as p

with tempfile.TemporaryDirectory() as isolated:
    folder = Path(isolated)
    with patch.multiple(p, HERE=folder, LATER=folder, LIST=folder / 'list.json'):
        completed = folder / 'tt1.mkv'
        completed.write_bytes(b'finished')
        p.LIST.write_text('{"episodes": [')
        with patch.object(p.time, 'sleep'):
            try:
                p.tidy()
            except ValueError:
                pass
        assert completed.read_bytes() == b'finished' and p.LIST.read_text() == '{"episodes": ['
        p.LIST.write_text('{"episodes": [{"name": "tt1", "state": "ready"}]}')
        old = p.LIST.read_bytes()
        with patch.object(Path, 'replace', side_effect=PermissionError('file open')), patch.object(p.time, 'sleep'):
            try:
                p.tell('tt1', title='change')
            except PermissionError:
                pass
            else:
                raise AssertionError('the failed write was hidden')
        assert p.LIST.read_bytes() == old
        (folder / 'tt1-partly.mkv').touch()
        (folder / 'tt1-picture.tmp').touch()
        p.clear_work('tt1')
        assert not list(folder.glob('tt1-*')) and completed.read_bytes() == b'finished'
        with patch.object(p.msvcrt, 'locking', side_effect=[OSError(errno.EACCES, 'locked'), None]) as lock, patch.object(p.time, 'sleep'):
            with p.list_lock():
                assert lock.call_count == 2

        # A failed episode keeps the expensive steps, even when the list is briefly busy.
        completed_step = folder / 'tt1-picture.mkv'
        completed_step.write_bytes(b'finished step')
        p.LIST.write_text(json.dumps({'episodes': [{'name': 'tt1', 'id': 'tt1', 'state': 'waiting', 'early': False}]}))
        real_tell = p.tell
        failures = iter([OSError('busy'), None, ValueError('temporarily unreadable')])

        def sometimes_locked(name, **news):
            problem = next(failures, None)
            if problem:
                raise problem
            return real_tell(name, **news)

        with patch.multiple(p, tidy=lambda: None, stored=lambda: {}, end_together=lambda: None, on_start=lambda _: None,
                            tell=sometimes_locked), patch.object(p.turns, 'why_wait', return_value=None), patch.object(p, 'make', side_effect=p.Failed('later')) as make, patch.object(p.time, 'sleep'):
            p.work()
        assert make.call_count == 1 and p.read_list()['episodes'][0]['state'] == 'failed'
        assert completed_step.read_bytes() == b'finished step'
        completed_step.unlink()

        # Windows refuses to replace the target while this player-style handle is open.
        draft = folder / 'tt1-partly.mkv'
        draft.write_bytes(b'new')
        p.kernel.CreateFileW.restype = ctypes.c_void_p
        handle = p.kernel.CreateFileW(str(completed), 0x80000000, 7, None, 3, 0, None)
        assert handle not in (None, ctypes.c_void_p(-1).value)
        try:
            with patch.object(p.time, 'sleep'):
                p.finish_video(draft, completed)
            assert completed.read_bytes() == b'new' and not draft.exists()
        finally:
            p.kernel.CloseHandle(ctypes.c_void_p(handle))
        draft.write_bytes(b'next')
        with patch.object(p, 'finish', side_effect=[PermissionError('open'), OSError('disk error')]):
            try:
                p.finish_video(draft, completed)
            except OSError:
                pass
        assert completed.read_bytes() == b'new' and draft.read_bytes() == b'next'

        seen, sources = [], []

        def candidate(*_):
            source = SimpleNamespace(closed=threading.Event())
            source.close = source.closed.set
            sources.append(source)
            return source, {'sound': 0}

        def listen(source, *_):
            seen.append(source)
            assert source.closed.wait(2)
            seen.append(None)

        def broken(*_):
            raise p.Broken

        with patch.multiple(p, arrive=candidate, listen=listen, improve=broken):
            try:
                p.make({'name': 'tt1', 'gaps': [], 'length': 10})
            except p.Failed:
                pass
        assert len(sources) == 3 and seen == [item for source in sources for item in (source, None)]

    def timed_out(*_, timeout, **_kwargs):
        assert timeout > 0
        raise subprocess.TimeoutExpired('ffprobe', timeout)

    with patch.object(p.subprocess, 'run', timed_out):
        assert p.inside('local') is None
        for check, args, expected in ((p.borders, ('local', []), p.Broken), (p.in_time, ('local', [], 10), p.Failed)):
            try:
                check(*args)
            except expected:
                pass
            else:
                raise AssertionError('the stalled probe was accepted')

    job = SimpleNamespace(pid=1, poll=iter([None, 0]).__next__, wait=lambda *_: 0)
    with patch.multiple(p, family=lambda _: [], each=lambda *_: None), patch.object(p.turns, 'why_wait', return_value=None), patch.object(p, 'tell', side_effect=PermissionError('busy')) as tell:
        assert p.follow({'name': 'tt1'}, [job], 'Improving', lambda: 0.1) == 0
        assert tell.call_count == 1

    job = subprocess.Popen([sys.executable, '-B', '-c', 'import time; time.sleep(60)'], creationflags=p.QUIET)
    try:
        with patch.object(p.turns, 'why_wait', side_effect=RuntimeError('unexpected')):
            try:
                p.follow({}, [job], 'Improving', lambda: 0)
            except RuntimeError:
                pass
        assert job.poll() is not None
    finally:
        job.kill()
        job.wait()

GB, tools = 1e9, {name: str(p.EXTRA / f'{name}.exe') if (p.EXTRA / f'{name}.exe').exists() else shutil.which(name) for name in ('ffmpeg', 'ffprobe')}

# The version to start from: in the order of the add-on, but 1080p first and nothing that cannot be improved.
offer = lambda url, text, size=0, group=None, **more: {'url': url, 'title': text, 'behaviorHints': {'videoSize': size, 'bingeGroup': group}} | more
picked = lambda *streams: [link for link, _ in p.choose(streams, 1440)]
assert picked(offer('http://a/720', '720p', 3.6 * GB), offer('http://a/large', '1080p', 3.6 * GB), offer('http://a/mine', '1080p', 1 * GB, 'mine'), offer('http://a/small', '1080p', 0.5 * GB)) == ['http://a/large', 'http://a/mine', 'http://a/small', 'http://a/720']
assert picked(offer('http://a/4k', '2160p', 3 * GB), offer('http://a/hdr', '1080p HDR10+', 3 * GB), offer('http://a/dv', '1080p DV', 3 * GB), offer('http://a/season', '1080p', 40 * GB),
              offer('', '1080p', 3 * GB, infoHash='a' * 40), offer('http://127.0.0.1:11470/' + 'c' * 40 + '/0', '1080p', 3 * GB), offer('http://a/wait', '1080p', 3 * GB, name='uncached'),
              offer('http://a/long', '1080p ⏱️ 50m:00s', 3 * GB), offer('http://a/good', '1080p ⏱️ 24m:00s', 3 * GB), offer('http://a/also', '1080p ⏱️ 24m:10s', 1 * GB)) == ['http://a/good', 'http://a/also']
assert (p.reached(50, [(30, 120), (1300, 1400)]), p.reached(1250, [(30, 120), (1300, 1400)])) == (140, 1440)

# Only what the player skips is left out: there is a switch for each kind, and until 1.3.0 there was one for both.
p.LATER = p.HERE = T
real_songs, p.parts, one = p.songs.main, lambda *_: {}, {'id': 'tt1:1:1', 'show': 'S', 'called': 'One', 'season': 1, 'episode': 1, 'drawn': True}
p.songs.main = lambda what, kind, *_: {'find intro': {'intro': [[10, 50], [60, 99]], 'offer': {'intro': [[50, 60]]}}, 'find ending': {'ending': [], 'new': True},
                                       'learn ending': {'ending': [[900, 990]]}}[f'{what} {kind}']
for settings, wanted in ({}, [10, 60, 900]), ({'skip': False}, []), ({'skip_ending': False}, [10, 60]), ({'skip': False, 'skip_ending': True}, [900]):
    (T / 'settings.json').write_text(json.dumps(settings))
    assert [at for at, _ in p.breaks(one, None, {'sound': 1, 'duration': 1000})] == wanted, settings
p.songs.main = real_songs
(T / 'settings.json').unlink()

# What the page of a show asks for, what Stremio downloaded itself, and new episodes of a show that is followed.
p.LIST, p.versions.ADDON, real_offers, real_get = T / 'list.json', T / 'add-on.txt', p.offers, p.get
entries = lambda: {e['id']: e for e in p.parse(p.LIST)['episodes']}
p.these({'show': 'The Show', 'drawn': True, 'length': 1440, 'videos': [{'id': 'tt1:1:2', 'season': 1, 'episode': 2, 'called': 'Two'}, {'id': 'kitsu:7:3', 'season': 1, 'episode': 3}]}, 'janai', '2', 'auto')
p.these({'show': 'A Film', 'drawn': False, 'length': 0, 'videos': [{'id': 'tt2'}]}, 'janai', 'best', '1')
assert [(e['name'], e['show'], e.get('episode'), e['length'], e['upscaler'], e['motion'], e['noise'], e['state']) for e in entries().values()] == [
    ('tt1-1-2', 'The Show', 2, 1440, 'janai', '2', 'auto', 'waiting'), ('kitsu-7-3', 'The Show', 3, 1440, 'janai', '2', 'auto', 'waiting'), ('tt2', 'A Film', None, 2700, 'sharp', '2', '1', 'waiting')], entries()
later = {'later': {'drawn': {'upscaler': 'janai', 'motion': '2', 'noise': '1'}, 'live': {'upscaler': 'rtx', 'motion': '1', 'noise': '0'}}}
(T / 'settings.json').write_text(json.dumps(later)), (T / 'downloads').mkdir(), (T / 'downloads/three.mkv').write_text('x')
def stremio(id_, number, status='finished', kind='series', genre='Animation', said='1080p', file='three.mkv'):
    season, episode = (int(n) for n in number.split(':'))
    return {'id': id_, 'status': status, 'fileName': file, 'total': 1, 'url': 'secret', 'package': {'streamRequest': {'path': {'id': f'tt3:{number}'}}, 'stream': {'name': said}, 'video': {'title': 'V', 'season': season, 'episode': episode},
            'meta': {'name': 'Stored', 'type': kind, 'runtime': '24 min', 'links': [{'category': 'Genres', 'name': genre}]}}}
index = {d['id']: d for d in (stremio('a', '1:3'), stremio('b', '1:4', 'running'), stremio('c', '1:5', 'error'), stremio('d', '1:6', said='2160p HDR'), stremio('e', '1:7', genre='Drama'), stremio('f', '1:8', file='away.mkv'), {'id': 'old', 'status': 'error'})}
(T / 'downManager.json').write_text(json.dumps(index))
p.downloads()
assert [e['id'] for e in entries().values() if e['show'] == 'Stored'] == ['tt3:1:3', 'tt3:1:4'] and entries()['tt3:1:3']['length'] == 1440, entries()   # not what failed, is 4K, works live anyway or is gone
assert p.stored()['tt3:1:3']['state'] == 'finished' and p.stored()['tt3:1:8']['state'] == 'gone' and 'secret' not in p.LIST.read_text()
with p.changing() as data:
    data['episodes'] = [e for e in data['episodes'] if e['show'] != 'Stored']
p.downloads()
assert not any(e['show'] == 'Stored' for e in entries().values())   # whoever removes it does not get it again
there, out = set(), lambda days: time.strftime('%Y-%m-%dT00:00:00Z', time.gmtime(time.time() + days * 86400))
p.offers = lambda id_: [offer(f'http://a/{id_}', '1080p', 1 * GB)] if id_ in there else []
p.get = lambda url: {'meta': {'videos': [{'id': f'tt9:1:{n}', 'season': 1, 'number': n, 'name': f'E{n}', 'released': out(days)} for n, days in ((1, -30), (2, -1), (3, 5))]}}
(T / 'settings.json').write_text(json.dumps(later | {'follow': {'tt9': {'show': 'Followed', 'drawn': True, 'since': out(-7)}}}))
p.news()
assert 'tt9:1:2' not in entries()   # no version yet
there |= {'tt9:1:1', 'tt9:1:2', 'tt9:1:3'}
p.news(), p.news()
assert [(e['id'], e['away'], e['episode']) for e in entries().values() if e['show'] == 'Followed'] == [('tt9:1:2', True, 2)], entries()   # only what came out since then
p.offers, p.get = real_offers, real_get
for left in ('list.json', 'settings.json', 'downManager.json'):
    (T / left).unlink()

# Whose turn it is. The video that plays comes first.
p.LIST, p.ROOM, p.in_front, real_time = T / 'list.json', 0, lambda: (0, 'stremio'), time.time
def turn(early, seconds=0, how='22', **playing):   # so many seconds later
    (T / 'status.json').write_text(json.dumps({'playing': playing}))
    p.time.time = lambda now=p.time.time() + seconds: now
    os.utime(T / 'status.json', (p.time.time(),) * 2)
    return p.turns.why_wait({'early': early, 'show': 'The Show', 'season': 1, 'episode': 2, 'motion': how[0], 'noise': how[1]})
assert turn(False, title='A', live=False) is None and turn(False, title='A', live=True, paused=True) is None
assert turn(False, title='A', live=True, drops=30) and turn(True, title='A', live=True, drops=30) is None   # only the early next one works next to it
assert turn(True, title='A', live=False, short=True) and turn(True, title='A', live=False, short=False) is None   # its buffer comes first as well
assert turn(True, 2, title='A', live=True, drops=50) and turn(True, 30, title='A', live=True, drops=50) and turn(True, 40, title='A', live=True, drops=50) is None   # a minute of rest
for _ in range(2):
    turn(True, 70, title='A', live=True, drops=p.turns.drops + 10)
assert turn(True, 5000, title='A', live=True, drops=70) and turn(True, title='B', live=True, drops=0) is None   # three times is enough for this video
now = {'title': 'The Show - Part - 2 (1x02)', 'live': True}
assert turn(False, **now) is None and turn(False, how='b0', **now | {'title': 'The Show - Part 3 (1x03)'}) and turn(False, how='22', title='The Show', live=True)   # the one that plays itself also may
assert p.turns.why_wait({'early': False, 'show': 'The Show', 'season': 1, 'episode': 2, 'motion': 'best', 'noise': '0'}) and p.plays({'show': 'A Film'}, 'A Film') and not p.plays({'show': 'A Film'}, None)
unused, episode = p.unused, {'early': True, 'away': True, 'show': 'The Show', 'season': 1, 'episode': 5, 'motion': '2', 'noise': '2'}
assert 0 <= unused() < 1e6
for seconds, playing, goes in (10, {}, False), (400, {}, True), (400, {'title': 'A', 'live': False}, False), (400, {'title': 'A', 'live': True, 'paused': True}, True):
    p.unused = lambda: seconds
    turn(True, **playing)
    assert (p.turns.why_wait(episode) is None) == goes, (seconds, playing)   # what comes after the next one waits until nobody uses the PC
p.in_front, p.turns.needs_the_card = lambda: (1, 'a game'), lambda pid: True
assert 'graphics card' in turn(False, title='A', live=False) and 'graphics card' in turn(True)
p.in_front = lambda: (1, 'robloxstudiobeta')
assert turn(False) is None and p.turns.shy, 'a tool is no game, but should stay smooth'
p.turns.needs_the_card = lambda pid: False
assert [turn(False, **playing) or p.turns.shy for playing in ({}, {'title': 'A', 'live': False}, {'title': 'A', 'live': True, 'paused': True})] == [False, True, False]
p.time.time = real_time
(T / 'status.json').unlink()
real = p.Turns()
for _ in range(2):   # asks Windows about this very program, which does not use the graphics card
    real.looked = 0
    real.needs_the_card(os.getpid())
assert (real.front, real.load) == (os.getpid(), 0) and real.looked

# Three episodes of two minutes, with the same opening at another time. In the last one, the picture begins a bit later than the sound.
RATE = 48000
noise = lambda seed, seconds: np.random.default_rng(seed).normal(size=seconds * RATE) * 3000
for number, opening in ((1, 5), (2, 10), (3, 22.8)):
    sound = noise(number, 120)
    sound[round(opening * RATE):][:20 * RATE] = noise(99, 20)
    with wave.open(str(T / 'sound.wav'), 'wb') as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(RATE)
        f.writeframes(sound.astype(np.int16).tobytes())
    subprocess.run([tools['ffmpeg'], '-v', 'error', '-itsoffset', '0.2' if number == 3 else '0', '-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=24:duration=120', '-i', T / 'sound.wav',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-g', '24', '-c:a', 'aac', T / f'{number}.mkv'], check=True)
asked = []


class Service(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path.startswith('/to/'):   # leads on to the real place, as the links of add-ons do
            self.send_response(302)
            self.send_header('Location', f'http://127.0.0.1:{service.server_port}/{self.path[4:]}')
            self.send_header('Content-Length', '5')
            self.end_headers()
            return self.wfile.write(b'moved')
        if not (T / self.path[1:]).exists():
            return self.send_error(404)
        data, start = (T / self.path[1:]).read_bytes(), int((re.match(r'bytes=(\d+)-', self.headers.get('Range') or '') or [0, 0])[1])
        asked.append((self.path, start))
        self.send_response(206 if start else 200)
        self.send_header('Content-Length', str(len(data) - start))
        self.send_header('Content-Range', f'bytes {start}-{len(data) - 1}/{len(data)}')
        self.end_headers()
        try:
            at, half = start, len(data) // 2
            while at < len(data):   # takes a second or two
                if at == half and (T / 'hold').exists():   # gets stuck halfway, but what comes after that can be asked for
                    time.sleep(0.05)
                    continue
                if at > half and (T / 'break').exists():
                    return (T / 'break').unlink()
                end = min(at + len(data) // 20, len(data) if at >= half else half)
                self.wfile.write(data[at:end])
                at = end
                time.sleep(0 if (T / 'quick').exists() else 0.1)
        except OSError:
            pass


service = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Service)
threading.Thread(target=service.serve_forever, daemon=True).start()
(T / 'improve.py').write_text('''
import ctypes, json, pathlib, subprocess, sys, time
value, here = lambda name: sys.argv[sys.argv.index(name) + 1], pathlib.Path(sys.argv[0]).parent
mine, all_ = ctypes.c_size_t(), ctypes.c_size_t()
ctypes.windll.kernel32.GetProcessAffinityMask(ctypes.c_void_p(-1), ctypes.byref(mine), ctypes.byref(all_))
(here / 'processors.json').write_text(str(all_.value & ~mine.value))
(here / 'asked.json').write_text(json.dumps([*sys.argv[1:], *pathlib.Path(value('--conf')).read_text().split()]))
piped, quick, n = value('--input') == 'pipe:0', (here / 'quick').exists(), 0
size, output = (here / '2.mkv').stat().st_size, value('--output')
with (sys.stdin.buffer if piped else open(value('--input'), 'rb')) as source, open(output, 'wb') as f:
    while data := source.read1(size // 40 + 1) if piped else source.read(size // 40 + 1):
        n += len(data)
        f.write(data), f.flush()
        print(f'PROGRESS phase=encode frame={n * 24 * 2 * 100 // size} total=0', flush=True), time.sleep(0 if quick else 0.15 * len(data) / (size // 40 + 1))
closes = ['-bsf:v', "setts=ts='if(gt(TS*TB,40),TS-19/TB,TS)'"] if (here / 'closes').exists() and '1-1-3' in output else []
(here / 'closes').unlink(missing_ok=True) if closes else None
subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', output, '-c', 'copy', '-copyts', *closes, output + '.done.mkv'], check=True)   # a file that says how long it is
pathlib.Path(output + '.done.mkv').replace(output)
'''.replace('FFMPEG', repr(tools['ffmpeg'])))
(T / 'player.py').write_text('''
import json, pathlib, shutil, sys
here, target = pathlib.Path(sys.argv[0]).parent, next(a[4:] for a in sys.argv if a.startswith('--o='))
(here / 'cleaned.json').write_text(json.dumps(sys.argv[1:]))
if target == '-':
    shutil.copyfileobj(sys.stdin.buffer, sys.stdout.buffer, 1 << 16)
else:
    shutil.copy(sys.argv[-2], target)
if (here / 'broken').exists():
    print('[vf] Disabling filter vapoursynth.00 because it has failed.', file=sys.stderr)
''')
(T / 'slow.py').write_text('''
import shutil, sys, time
from pathlib import Path
parts = Path(sys.argv[2] + '.parts'); parts.mkdir(exist_ok=True)
Path(sys.argv[0]).with_name('slow.json').write_text(__import__('json').dumps(sys.argv[1:]))
for i in range(12):
    if not (parts / f'{i}.mkv').exists():
        print(f'AT {i * 10}', flush=True), time.sleep(0.3), (parts / f'{i}.mkv').write_text(str(time.time()))
shutil.copy(sys.argv[1], sys.argv[2])
''')
(T / 'run.py').write_text(f'''
import sys; sys.path.insert(0, {str(HERE)!r})
from pathlib import Path
import prepare as p, songs
p.HERE = p.LATER = Path({str(T)!r}); p.LIST, songs.SONGS = p.LATER / 'list.json', p.LATER / 'songs'
p.FFMPEG, p.FFPROBE, p.JANAI, p.TORCH = {tools['ffmpeg']!r}, {tools['ffprobe']!r}, [sys.executable, p.HERE / 'improve.py'], [sys.executable, p.HERE / 'slow.py']
p.PLAYER = [sys.executable, p.HERE / 'player.py']
p.versions.ADDON = p.HERE / 'add-on.txt'
p.NEAR, p.ON_START, p.in_front, p.start = 1e5, r'Software\\StremioVideoTest', lambda: (0, 'stremio'), lambda: (p.HERE / 'started').touch()
p.ROOM, p.unused = p.parse(p.HERE / 'room.json') or 0, lambda: p.parse(p.HERE / 'unused.json') or 0
p.identify = lambda title, duration: ('series', 'tt1:1:1', {{'genres': ['Animation'], 'videos': [{{'id': f'tt1:1:{{n}}', 'season': 1, 'episode': n, 'name': f'Part {{n}}', 'released': '2020'}} for n in (1, 2, 3)]}}) if '(' in title else ('movie', 'tt2', {{'genres': ['Drama']}})
offer = lambda file, size: {{'url': f'http://127.0.0.1:{service.server_port}/to/{{file}}.mkv', 'title': '1080p', 'behaviorHints': {{'videoSize': size, 'bingeGroup': 'g'}}}}
p.parts = lambda id_, *_: {{'intro': [[int(id_[-1]) * 12 - 13, int(id_[-1]) * 12 + 7]]}}   # an opening this short only counts when it is listed
p.offers = lambda id_: [offer(id_[-1], (p.HERE / f'{{id_[-1]}}.mkv').stat().st_size), *(offer(*other) for other in p.parse(p.HERE / 'others.json') or [])]
p.main(*sys.argv[1:])
''')
winreg.CreateKey(winreg.HKEY_CURRENT_USER, r'Software\StremioVideoTest').Close()
run = lambda *args: subprocess.run([sys.executable, '-B', T / 'run.py', *map(str, args)], check=True)
listed = lambda: {e['name']: e for e in p.parse(T / 'list.json')['episodes']}
said = lambda program: json.loads((T / f'{program}.json').read_text())


def until(done, seconds=30):
    end = time.time() + seconds
    while not done():
        assert time.time() < end, (listed(), [f.name for f in T.iterdir()])
        time.sleep(0.05)


worker = None
def work():
    global worker
    worker = subprocess.Popen([sys.executable, '-B', T / 'run.py', 'work'])
def crash():
    worker.kill()
    worker.wait()
    time.sleep(0.5)
def goes_on_after_restart():
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\StremioVideoTest') as key:
        return winreg.QueryInfoKey(key)[1] == 1


# On this PC one processor is faulty, and on another one a different one. This program itself may have been kept off others.
mine, all_ = ctypes.c_size_t(), ctypes.c_size_t()
ctypes.windll.kernel32.GetProcessAffinityMask(ctypes.c_void_p(-1), ctypes.byref(mine), ctypes.byref(all_))
left_out = all_.value & ~mine.value
def choose(**settings):
    (T / 'settings.json').write_text(json.dumps({'faulty': {str(os.cpu_count()): [1], '1000': [0]}} | settings))
choose()
try:
    second, third = 'tt1-1-2', 'tt1-1-3'
    open_now, recipe = ('The Show - Part 1 (1x01)', 120, (T / '1.mkv').stat().st_size), lambda e: ' '.join(e[key] for key in p.HOW)
    run('add', *open_now, 3, 'fast', 0, 'this')
    assert not listed() and 'updated' in p.parse(T / 'list.json')['problem']   # what the window of an earlier version asked
    run('early', *open_now, 'sharp', 'best', 'best')
    assert [(e['name'], e['early'], recipe(e)) for e in listed().values()] == [(second, True, 'sharp 2 2')]   # only the next one, without what takes an hour
    choose(away=True)
    run('early', *open_now, 'sharp', 'best', 'best')
    assert [(e['name'], e['early'], e['away']) for e in listed().values()] == [(second, True, False), (third, True, True)]
    choose()
    run('add', *open_now, 5, 'janai', 2, 1)
    assert recipe(listed()[second]) == 'janai 2 1'
    assert list(listed()) == [second, third] and not any(e['early'] or e['away'] for e in listed().values()) and all((e['state'], e['show']) == ('waiting', 'The Show') for e in listed().values())
    begun, partly = T / f'{second}-source.part', T / f'{second}-partly.mkv'
    work()
    until(lambda: begun.exists() and begun.stat().st_size > 100000)
    assert goes_on_after_restart()
    crash()   # while it downloads
    size = p.solid(begun)
    with open(begun, 'ab') as f:
        f.write(bytes(3000000))   # what Windows had not written yet when the PC crashed
    asked.clear()
    (T / 'hold').touch()
    work()
    until(lambda: listed()[second].get('done', 0) > 20)
    whole = (T / '2.mkv').stat().st_size
    assert asked[0] == ('/2.mkv', size) and any(at > whole * 0.5 for _, at in asked[1:]) and 0 <= whole // 2 - begun.stat().st_size < 1e5, asked   # it improves while it downloads, and has heard the end already
    assert (T / listed()[second]['file']) == partly and listed()[second]['gaps'] == [] and not (T / f'{second}.flac').exists()
    (T / 'break').touch(), (T / 'hold').unlink()
    until(lambda: (T / f'{second}.flac').exists())
    assert begun.read_bytes() == (T / '2.mkv').read_bytes() and whole // 2 < asked[-1][1] < whole   # the connection broke, and it went on from there
    asked.clear()
    assert said('processors') & ~left_out == 1 << 1   # what it starts leaves the faulty one alone too
    assert said('asked')[1] == 'pipe:0' and all(f'user-data="{what}"' in ' '.join(said('cleaned')) for what in ('once=1', 'noise=1'))   # the noise is removed at the same time, once for each drawing
    crash()   # while it improves
    size = partly.stat().st_size
    time.sleep(0.5)
    assert partly.stat().st_size == size   # what it had started ended with it
    work()
    until(lambda: listed()[second]['state'] == 'ready')
    assert not asked and len(p.parse(T / 'list.json')['stops']) == 2
    until(lambda: listed()[third].get('done', 0) > 5)
    run('pause')
    until(lambda: listed()[third]['text'] == 'Paused')
    part = listed()[third]['part']
    time.sleep(3)
    assert listed()[third]['part'] == part
    run('go')
    worker.wait(30)
    done = listed()[third]
    assert done['state'] == 'ready' and len(done['gaps']) == 1 and np.allclose(done['gaps'][0], (23, 42), atol=0.01) and not goes_on_after_restart(), done
    assert abs(done['start'] - 0.2 - listed()[second]['start']) < 0.01 and abs(done['duration'] - 120) < 0.05, done   # times are counted from the first picture
    times = subprocess.run([tools['ffprobe'], '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time', '-of', 'csv=p=0', T / done['file']], capture_output=True, text=True).stdout.split()
    times = sorted(float(t.strip(',')) - 0.2 - listed()[second]['start'] for t in times)
    assert len(times) == 101 * 24 + 1 and not any(23.01 < t < 41.99 for t in times)   # the picture of the opening is gone, the rest is where it was
    assert sorted(f.name for f in T.glob('tt*')) == [f'{name}{end}' for name in (second, third) for end in ('.flac', '.mkv')]
    run('add', *open_now, 5, 'janai', 2, 1)
    assert [e['state'] for e in listed().values()] == ['ready', 'ready'], listed()   # asked for again, what is there stays
    # Watched ones: as many as the user keeps, and only while the disk has room.
    choose(keep=1, away=True)
    before = (T / 'list.json').stat().st_mtime_ns
    run('watched')
    assert (T / 'list.json').stat().st_mtime_ns == before and list(listed()) == [second, third]   # nothing new to write down
    run('watched', second)
    assert 'watched' in listed()[second] and 'watched' not in listed()[third]
    run('watched', third)
    assert list(listed()) == [third] and not list(T.glob(second + '*'))   # the one that was seen first goes
    choose()
    run('early', *open_now, 'janai', 2, 1)
    run('watched', second)
    assert list(listed()) == []   # none, and what is not made yet need not be
    for name in 'mkv', 'flac':
        assert not (T / f'{third}.{name}').exists()
    # What comes after the next one is made once nobody uses the PC, and then finished.
    choose(away=True, keep=5)
    run('early', *open_now, 'janai', 2, 1)
    run('remove', second)
    work()
    until(lambda: listed()[third]['text'] == 'Waiting until nobody uses the PC')
    (T / 'unused.json').write_text('1000')
    until(lambda: listed()[third].get('done', 0) > 5)
    (T / 'unused.json').write_text('0')
    worker.wait(40)
    assert listed()[third]['state'] == 'ready' and not listed()[third]['away'], listed()
    run('watched', third)
    run('early', *open_now, 'janai', 2, 1)
    assert 'watched' not in listed()[third] and listed()[third]['state'] == 'ready'   # it is the next one again
    run('watched', third), run('remove', second)
    (T / 'room.json').write_text('1e18')
    run('watched')
    assert listed() == {}
    (T / 'room.json').unlink(), choose()
    done['name'] = 'tt1-1-9'   # stands for one that is ready, and stays
    (T / 'list.json').write_text(json.dumps({'episodes': [done]}))
    third = done['name']
    # If what follows a part that is left out ends up at the wrong time, it is made once more without leaving anything out.
    run('watched', second)
    run('early', *open_now, 'janai', 2, 1)
    choose(away=True, keep=5), (T / 'unused.json').write_text('1000'), (T / 'closes').touch()
    run('early', *open_now, 'janai', 2, 1)
    run('remove', second)
    work()
    worker.wait(60)
    one = listed()['tt1-1-3']
    assert not (T / 'closes').exists() and one['state'] == 'ready' and one['gaps'] == [], one
    run('remove', 'tt1-1-3'), choose(), (T / 'unused.json').write_text('0')
    # After an update, the worker makes room for one with the new code.
    run('add', *open_now, 1, 'none', 2, 0)
    (T / 'started').unlink(missing_ok=True)
    work()
    until(lambda: listed()[second].get('done', 0) > 5)
    os.utime(T / 'player.py')
    worker.wait(40)
    assert listed()[second]['state'] == 'ready' and (T / 'started').exists() and goes_on_after_restart()
    # The slow way goes on where it was after a crash.
    run('add', *open_now, 1, 'janai', 'best', 'best')
    pieces = lambda: {f.name: f.read_text() for f in T.glob(f'{second}-bestbest.mkv.parts/*')}
    work()
    until(lambda: len(pieces()) > 3)
    assert listed()[second]['text'] == 'Making it smooth'
    crash()
    before = pieces()
    work()
    until(lambda: len(pieces()) == 12)
    assert before.items() <= pieces().items() and len(p.parse(T / 'list.json')['stops']) == 1
    worker.wait(30)
    assert listed()[second]['state'] == 'ready' and sorted(f.name for f in T.glob(second + '*')) == [f'{second}.flac', f'{second}.mkv']
    assert said('slow')[2:] == ['noise', 'smooth'] and {'--reuse-held-frames-rife', 'chain_1_rife=no', 'chain_2_model_1_name=' + p.SMALL} <= {*said('asked')}
    (T / 'quick').touch()
    # What Stremio itself downloaded is taken from there, and stays. While that still goes on, it waits.
    run('remove', second)
    shutil.copy(T / '2.mkv', T / 'downloads/two.mkv'), choose(**later)
    mine = stremio('g', '1:2', file='two.mkv')
    mine['package']['streamRequest']['path']['id'] = 'tt1:1:2'
    (T / 'downManager.json').write_text(json.dumps({'g': mine | {'status': 'running'}}))
    asked.clear()
    run('downloads')
    work()
    until(lambda: listed()[second]['text'] == "Waiting for Stremio's download")
    (T / 'downManager.json').write_text(json.dumps({'g': mine}))
    worker.wait(40)
    assert listed()[second]['state'] == 'ready' and listed()[second]['bytes'] == (T / '2.mkv').stat().st_size and not asked and (T / 'downloads/two.mkv').exists(), (listed()[second], asked)
    run('add', *open_now, 1, 'janai', 'best', 2)   # the slow way deletes what it downloaded, but not this
    work()
    worker.wait(40)
    assert listed()[second]['state'] == 'ready' and not asked and (T / 'downloads/two.mkv').exists()
    (T / 'downManager.json').unlink(), choose()
    # Films, and each choice on its own. The player adds the upscalers that work live, so the picture keeps its size for those.
    run('remove', second)
    for how, model, times in ('janai 2 0', True, 2), ('rtx 3 1', False, 3):
        run('add', 'A Film', 120, 5, 3, *how.split())
        film = listed()['tt2']
        assert (film['show'], film['drawn'], film['state'], 'season' in film) == ('A Film', False, 'waiting', False) and list(listed()) == [third, 'tt2'], listed()
        work()
        worker.wait(30)
        asks = said('asked')
        assert listed()['tt2']['state'] == 'ready' and {'chain_1_rife=yes', 'chain_1_rife_model=418', f'chain_1_rife_factor_numerator={times}'} <= {*asks} and '--reuse-held-frames-rife' not in asks, asks
        assert ('chain_1_model_1_name=liveaction-span' in asks) == model == any('-cq 27 ' in a for a in asks), asks
        assert asks[1] == 'pipe:0' and 'once=1' not in ' '.join(said('cleaned') if how[-1] == '1' else []), asks   # a film has no drawings
    run('add', 'A Film', 120, 5, 3, 'rtx', 3, 1)
    assert listed()['tt2']['state'] == 'ready'   # nothing new to make
    run('add', 'A Film', 120, 5, 3, 'rtx', 1, 0)
    assert p.parse(T / 'list.json')['problem'] == 'these choices already work while you watch'
    run('pause')
    run('remove', 'tt2')
    assert not p.parse(T / 'list.json')['paused']   # nothing is left to go on with
    (T / 'slow.json').unlink()
    run('add', *open_now, 1, 'none', 1, 'best')
    work()
    worker.wait(30)
    assert said('slow')[2:] == ['noise'] and 'model_1_name' not in ' '.join(said('asked')) and said('asked')[1].endswith('-1best.mkv')
    run('add', *open_now, 1, 'none', 'best', 2)   # noise the fast way, but the rest slowly
    work()
    worker.wait(30)
    assert listed()[second]['state'] == 'ready' and said('slow')[0].endswith('-clean2.mkv') and said('slow')[2:] == ['smooth'] and said('asked')[1].endswith('-best2.mkv')
    # What only looks like the episode: a link that does not work any more, and a clip that says what went wrong.
    run('remove', second)
    subprocess.run([tools['ffmpeg'], '-v', 'error', '-t', '4', '-i', T / '1.mkv', '-c', 'copy', T / 'clip.mkv'], check=True)
    (T / 'others.json').write_text(json.dumps([['gone', 3], ['clip', 4]]))
    (T / '2.mkv').rename(T / 'away.mkv'), (T / '2.mkv').write_text('no video' * 99)
    run('add', *open_now, 1, 'none', 2, 0)
    work()
    worker.wait(30)
    assert (listed()[second]['state'], listed()[second]['text']) == ('failed', 'no version could be downloaded'), listed()
    assert {path for path, _ in asked} >= {'/2.mkv', '/clip.mkv'} and not [f.name for f in T.glob(second + '*') if f.suffix != '.log']
    (T / 'away.mkv').replace(T / '2.mkv')
    # A filter that the player switched off does not count as done.
    (T / 'broken').touch()
    run('remove', second)
    for how, text in (('janai', 'best', 1), 'removing noise did not work'), (('janai', 2, 1), 'improving did not work'):
        run('add', *open_now, 1, *how)
        work()
        worker.wait(30)
        assert (listed()[second]['state'], listed()[second]['text']) == ('failed', text)
    # A PC that crashes again and again stops trying, but one that was only shut down while the work waited goes on.
    run('go')
    for text, stops in ('Improving', 1), ('Waiting until nothing is being improved live', 1), ('Improving', 2), ('Improving', 0):
        (T / 'list.json').write_text(json.dumps(p.parse(T / 'list.json') | {'episodes': [done | {'state': 'working', 'text': text}], 'paused': False}))
        T.joinpath('status.json').write_text('{"playing": {"live": true, "title": "A"}}')
        work()
        time.sleep(1.5)
        crash()
        assert len(p.parse(T / 'list.json')['stops']) == stops, (text, stops, p.parse(T / 'list.json'))
    assert p.parse(T / 'list.json')['paused'] and 'three times' in p.parse(T / 'list.json')['problem']
finally:
    if worker:
        worker.kill()
    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r'Software\StremioVideoTest')
    time.sleep(0.3)
    shutil.rmtree(T, ignore_errors=True)
print('all good')
