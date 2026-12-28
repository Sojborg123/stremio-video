"""Checks prepare.py without the internet and the graphics card: made-up episodes, a stand-in for the user's add-on and ones for the programs
that improve them. The worker is killed halfway twice, as in a crash of the PC. Takes a minute: python test_prepare.py"""
import ctypes, http.server, json, os, re, shutil, subprocess, sys, tempfile, threading, time, wave, winreg
from pathlib import Path
import numpy as np
HERE, T = Path(__file__).resolve().parent, Path(tempfile.mkdtemp(prefix='prepare-test'))
sys.path.insert(0, str(HERE))
import prepare as p

GB, tools = 1e9, {name: str(p.EXTRA / f'{name}.exe') if (p.EXTRA / f'{name}.exe').exists() else shutil.which(name) for name in ('ffmpeg', 'ffprobe')}

# The version to start from.
offer = lambda url, text, size=0, group=None, **more: {'url': url, 'title': text, 'behaviorHints': {'videoSize': size, 'bingeGroup': group}} | more
picked = lambda group, *streams: [link for link, _ in p.choose(streams, group, 1440)]
kind = p.versions.group(offer('', '', 0, 'mine'))
assert picked(kind, offer('http://a/large', '1080p', 3.6 * GB), offer('http://a/mine', '1080p', 1 * GB, 'mine'), offer('http://a/small', '1080p', 0.5 * GB),
              offer('http://a/720', '720p', 3.6 * GB)) == ['http://a/mine', 'http://a/large', 'http://a/small', 'http://a/720']
assert picked(None, offer('http://a/4k', '2160p', 3 * GB), offer('http://a/hdr', '1080p HDR10+', 3 * GB), offer('http://a/dv', '1080p DV', 3 * GB), offer('http://a/season', '1080p', 40 * GB),
              offer('', '1080p', 3 * GB, infoHash='a' * 40), offer('http://127.0.0.1:11470/' + 'c' * 40 + '/0', '1080p', 3 * GB), offer('http://a/wait', '1080p', 3 * GB, name='uncached'),
              offer('http://a/long', '1080p ⏱️ 50m:00s', 3 * GB), offer('http://a/good', '1080p ⏱️ 24m:00s', 3 * GB), offer('http://a/also', '1080p ⏱️ 24m:10s', 1 * GB)) == ['http://a/good', 'http://a/also']
assert (p.reached(50, [(30, 120), (1300, 1400)]), p.reached(1250, [(30, 120), (1300, 1400)])) == (140, 1440)

# Whose turn it is. The video that plays comes first.
p.LATER = p.HERE = T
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
subprocess.run([FFMPEG, '-v', 'error', '-y', '-i', output, '-c', 'copy', '-copyts', output + '.done.mkv'], check=True)   # a file that says how long it is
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
p.NEAR, p.ON_START, p.in_front, p.start = 1e5, r'Software\\StremioVideoTest', lambda: (0, 'stremio'), lambda: None
p.ROOM, p.unused = p.parse(p.HERE / 'room.json') or 0, lambda: p.parse(p.HERE / 'unused.json') or 0
p.identify = lambda title, duration: ('series', 'tt1:1:1', {{'genres': ['Animation'], 'videos': [{{'id': f'tt1:1:{{n}}', 'season': 1, 'episode': n, 'name': f'Part {{n}}', 'released': '2020'}} for n in (1, 2, 3)]}}) if '(' in title else ('movie', 'tt2', {{'genres': ['Drama']}})
offer = lambda file, size: {{'url': f'http://127.0.0.1:{service.server_port}/to/{{file}}.mkv', 'title': '1080p', 'behaviorHints': {{'videoSize': size, 'bingeGroup': 'g'}}}}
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
    assert list(listed()) == [second, third] and not any(e['early'] or e['away'] for e in listed().values()) and all((e['state'], e['show'], e['group']) == ('waiting', 'The Show', p.versions.group(offer('', '', 0, 'g'))) for e in listed().values())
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
