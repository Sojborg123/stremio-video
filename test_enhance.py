"""Checks what enhance.vpy makes of a video, with a stand-in for the engine on the graphics card: C:/workspace/HyperMPV/python.exe test_enhance.py"""
import ctypes, gc, os, sys, tempfile, threading, time, types
import numpy as np
import vapoursynth as vs
from vapoursynth import core
vpy = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'enhance.vpy')
sys.path.insert(0, os.path.dirname(vpy))
import janai
with open(vpy, encoding='utf-8') as file:
    script = compile(file.read(), vpy, 'exec')
LENGTH, made = 9, []


class Engine:
    """Writes into a picture which one it is, times 1000, or times 10 where a picture has only 8 bits."""
    def __init__(self, *how):
        self.how, self.width, self.height = how, how[0] * (1 + how[5]), how[1] * (1 + how[5])
        self.numbers, self.begun, self.past, self.asked, self.closed = [1, 2], [(1, 0), (1, 0.5)], 0, [], False
        made.append(self)

    def make(self, wanted, then, frames, scene, out):
        n, part = wanted
        needed = [n, n + 1, n + 2][:3 - self.how[5]]   # without upscaling, the next one needs yet another picture of the video
        assert [np.asarray(f[0])[0, 0] for f in frames] == [min(i, LENGTH - 1) * (1 if self.how[7] == 8 else 256) for i in needed] and then > wanted and scene == 1
        np.asarray(out[0])[:] = round((n + part) * (10 if self.how[7] == 8 else 1000))
        self.asked.append(wanted)

    def close(self):
        self.closed = True


def video(w, h, times=range(LENGTH), format=vs.YUV420P10, fps=24.0, **props):   # times: when each picture is shown, in pictures
    def fill(n, f):
        out = f.copy()
        for plane in range(3):
            np.asarray(out[plane])[:] = n * 4 if format == vs.YUV420P10 else n   # both are n * 256 in 16 bits
        out.props['_MP_IMAGE'] = np.array([7, times[n] / 24, n / 24, 1 / 24, fps, 9], 'f8').tobytes()   # among them the time and the frames per second
        return out
    clip = core.std.SetFrameProps(core.std.BlankClip(width=w, height=h, format=format, length=LENGTH, fpsnum=24), _ColorRange=1, **props)
    return core.std.ModifyFrame(clip, clip, fill)


def improved(clip, user_data, at_once=1):
    """The brightness of each picture, the size and the bits, and what the engine was asked for."""
    global lasting
    made.clear()
    exec(script, {'video_in': clip, 'container_fps': 24.0, 'user_data': user_data, '__file__': os.path.join(folder, 'enhance.vpy')})
    out = vs.get_output().clip
    frames = [(int(np.asarray(f[0])[0, 0]), f.props['_DurationNum'] / f.props['_DurationDen'] * 24) for f in out.frames(prefetch=at_once)]
    lasting = [round(length, 3) for _, length in frames]
    return [light for light, _ in frames], (out.width, out.height, out.format.bits_per_sample), made[0]


Real, janai.Engine = janai.Engine, Engine
with tempfile.TemporaryDirectory() as folder:
    os.mkdir(os.path.join(folder, 'extra'))   # where the real one would be
    whole, halves = [n * 1000 for n in range(LENGTH)], [n * 1000 + 500 for n in range(LENGTH)]
    together = lambda *lists: [x for one in zip(*lists) for x in one]
    own = [n * 256 for n in range(LENGTH)]
    for w, h, user_data, how, pictures, size in [
            (1920, 1080, 'multi=2,scene=1,film=1', (1920, 1080, 1, 1, 2, False, False, 16), together(own, halves), (1920, 1080, 16)),
            (1440, 1080, 'upscale=1', (1440, 1080, 1, 1, 1, True, True, 16), whole, (2880, 2160, 16)),
            (1920, 800, 'multi=2,scene=1,upscale=1', (1920, 800, 1, 1, 2, True, True, 16), together(whole, halves), (3840, 1600, 16)),
            (1920, 800, 'multi=2,scene=1,upscale=1,ten=1', (1920, 800, 1, 1, 2, True, True, 16), [round(x / 64) for x in together(whole, halves)], (3840, 1600, 10)),
            (3840, 2160, 'multi=2,scene=1,size=1080', (1920, 1080, 1, 1, 2, False, True, 16), together(own, halves), (1920, 1080, 16))]:
        for name in '_Matrix', '_ColorSpace':   # VapourSynth's name, and the player's
            if user_data == 'upscale=1':
                user_data = 'scene=1,upscale=1'   # the stand-in expects it
            got = improved(video(w, h, **{name: 1}), user_data)
            assert (got[0], got[1], got[2].how) == (pictures, size, how), (user_data, got[:2], got[2].how)
    # A video with 8 bits keeps them for smooth motion: 16 are twice as much to copy, and nothing looks better. Larger pictures do get finer steps.
    for user_data, bits, pictures in ('multi=2,scene=1', 8, together(list(range(LENGTH)), [n * 10 + 5 for n in range(LENGTH)])), ('multi=2,scene=1,upscale=1', 16, together(whole, halves)):
        got = improved(video(1920, 1080, format=vs.YUV420P8, _Matrix=1), user_data)
        assert (got[0], got[1][2], got[2].how[7]) == (pictures, bits, bits), (user_data, got[:2], got[2].how)
    # After a jump, what comes before the wanted spot is passed on as it is.
    ctypes.windll.kernel32.SetEnvironmentVariableA(b'STREMIO_VIDEO_JUMP', b'0.200')   # between the pictures 4 and 5
    shown, _, engine = improved(video(1920, 1080, _Matrix=1), 'multi=2,scene=1,upscale=1')
    assert shown == [n * 256 for n in range(5) for _ in range(2)] + together(whole, halves)[10:] and {n for n, _ in engine.asked} == {5, 6, 7, 8}, (shown, engine.asked)
    # Those in a certain part as well, while the graphics card is late.
    tell = lambda name, value: ctypes.windll.kernel32.SetEnvironmentVariableA(b'STREMIO_VIDEO_' + name, value)
    tell(b'JUMP', b'-1.000'), tell(b'REST', b'0.100 0.200')   # the pictures 3 and 4
    shown, _, engine = improved(video(1920, 1080, _Matrix=1), 'multi=2,scene=1,upscale=1')
    assert shown[6:10] == [768, 768, 1024, 1024] and shown[:6] + shown[10:] == together(whole, halves)[:6] + together(whole, halves)[10:], shown
    tell(b'REST', None)
    # The first pictures after a jump come from before its target, until the player can leave those out. Only one is passed on for all of them. It must be made
    # from the newest one: the player reads what it noted about that picture once more, and crashes when it has thrown it away by then.
    tell(b'TARGET', b'2.060')
    LENGTH = 48
    whole, halves = [n * 1000 for n in range(LENGTH)], [n * 1000 + 500 for n in range(LENGTH)]
    for at_once in 1, 12:
        for before in 1, 4, 8, 9, 30:   # so many of them. They are 1/24 s apart, then comes the target at 50/24 s
            times = [*range(before), *range(50, 98 - before)]
            tell(b'JUMP', b'0.030')   # the first one there stays plain as well
            shown, _, engine = improved(video(1920, 1080, times, _Matrix=1), 'multi=2,scene=1,upscale=1', at_once)
            count = 1 + (LENGTH - before) * 2
            assert shown[:count] == [before * 256] * 3 + together(whole, halves)[(before + 1) * 2:], (at_once, before, shown)
            assert lasting[:count] == [50] + [0.5] * (count - 1) and all(n > before for n, _ in engine.asked), (at_once, before, lasting, engine.asked)
    LENGTH = 9
    tell(b'TARGET', b'-1.000')
    shown, _, _ = improved(video(1920, 1080, _Matrix=1), 'multi=2,scene=1,upscale=1', 12)
    assert len(shown) == LENGTH * 2 and lasting == [0.5] * LENGTH * 2, (shown, lasting)
    tell(b'TARGET', None), tell(b'JUMP', None)

# The best noise removal takes 0.2 s to be made and 0.4 s for its first picture. So it is made shortly before the first one that needs it, and begins there.
made, now, LENGTH = [], [0], 210


def slowly(clip, **how):
    made.append((now[0], LENGTH - clip.num_frames))   # when, and with which picture it begins
    clip.get_frame(0)   # as the real one does

    def note(n, f):
        out = f.copy()
        out.props['calm'] = 1
        return out
    return core.std.ModifyFrame(clip, clip, note)


sys.modules['vsavd'] = types.SimpleNamespace(Nl4d=slowly)
tell = lambda name, value: ctypes.windll.kernel32.SetEnvironmentVariableA(b'STREMIO_VIDEO_' + name, value)


def prepared():
    made.clear()
    exec(script, {'video_in': video(1280, 720, range(LENGTH), vs.YUV420P8), 'container_fps': 24.0, 'user_data': 'noise=2', '__file__': vpy})
    return vs.get_output().clip


def watch(*numbers):
    """Which of these pictures come without noise."""
    calm = []
    for now[0] in range(*numbers):
        frame = out.get_frame(now[0])
        assert np.asarray(frame[0])[0, 0] == now[0]
        calm += [now[0]] if 'calm' in frame.props else []
        time.sleep(0.005)   # what is done ahead comes meanwhile
    return calm


tell(b'JUMP', b'%.3f' % (35.9 / 24))   # the first 36 pictures stay plain
out = prepared()
assert watch(60) == [*range(36, 60)] and made == [(27, 36)], made
tell(b'JUMP', b'3.000')   # for the next jump: this chain has no use for that any more
assert watch(60, 80) == [*range(60, 80)] and len(made) == 1, made
tell(b'REST', b'%.3f %.3f' % (79.9 / 24, 129.9 / 24))   # the graphics card was late: a stretch without improvements
assert watch(80, 145) == [*range(130, 145)] and made[1:] == [(121, 130)], made
# Once it is on its way, all before that stays plain, whatever is said meanwhile: the player threw away what improved ones there would need.
tell(b'REST', b'%.3f %.3f' % (144.9 / 24, 179.9 / 24)), watch(145, 173), tell(b'REST', b'-1 -1')
assert watch(173, 190) == [*range(180, 190)] and made[2:] == [(171, 180)], made
# A paused video shows an improved picture at once. And one that is prepared, outside of Stremio, has no plain ones either.
for jump in b'0.000', None:
    tell(b'REST', None), tell(b'JUMP', jump)
    out = prepared()
    assert not made and all('calm' in frame.props for frame in out.frames(prefetch=12)) and [first for _, first in made] == [0], (jump, made)
# Once a video is closed, nothing of its script may wait for Python's clean-up: with that waits VapourSynth's core, and 2 GB of pictures until the next one closes.
parts = lambda: [o for o in gc.get_objects() if isinstance(o, types.FunctionType) and o.__qualname__.startswith(('hurry.', 'calmest.'))]
for user_data in 'noise=2', 'noise=2,quick=1':
    tell(b'JUMP', b'0.200')
    space = {'video_in': video(1280, 720, range(LENGTH), vs.YUV420P8), 'container_fps': 24.0, 'user_data': user_data, '__file__': vpy}
    sys.modules['k7sfunc'] = types.SimpleNamespace(DFTT_NV=lambda clip, **how: core.resize.Point(clip))
    gc.collect(), gc.disable()
    before = parts()
    exec(script, space)
    for n in range(20):
        vs.get_output().clip.get_frame(n)
    vs.clear_outputs(), space.clear()
    left = [o.__qualname__ for o in parts() if not any(o is old for old in before)]
    gc.enable()
    assert not left, (user_data, left)
del sys.modules['k7sfunc']
# Without the frames per second, nobody can tell when a picture is shown. Then none is plain.
tell(b'JUMP', b'0.500')
exec(script, {'video_in': video(1280, 720, range(LENGTH), vs.YUV420P8, fps=0.0), 'container_fps': 0.0, 'user_data': 'noise=2', '__file__': vpy})
assert all('calm' in frame.props for frame in vs.get_output().clip.frames(prefetch=12))
tell(b'JUMP', None)
space = {'video_in': video(1280, 720, range(LENGTH), vs.YUV420P8), 'container_fps': 24.0, 'user_data': 'noise=2', '__file__': vpy}
for _ in range(2):
    exec(script, space)
    assert sys.path.count(os.path.join(os.path.dirname(vpy), 'extra')) == 1
    requested = []
    fetch = next(c.cell_contents for c in space['begin'].__closure__ if callable(c.cell_contents) and c.cell_contents.__name__ == 'fetch')
    fetch(types.SimpleNamespace(result=lambda: 'filter error'), 0, 12)
    fetch(types.SimpleNamespace(result=lambda: types.SimpleNamespace(num_frames=3, get_frame=requested.append)), 1, 12)
    assert requested == [1, 2]
    space['wait'].closing.set()
    fetch(types.SimpleNamespace(result=lambda: types.SimpleNamespace(num_frames=3, get_frame=requested.append)), 0, 3)
    assert requested == [1, 2]
    vs.clear_outputs()
    del space['wait']
LENGTH = 9

# The real one begins with the next picture while it fetches this one, or it would be too slow for 4K next to other programs.
real, meet, done = Real.__new__(Real), threading.Barrier(2), []


def card(name, *args):
    if name == 'cuStreamSynchronize':
        meet.wait(5)   # breaks unless the next picture is begun meanwhile
        done.append('fetched')


def begin(i, wanted, first, frames, scene):
    real.begun[i] = wanted
    if wanted != (4, 0.5):   # that is the first one, and nothing is there to be fetched yet
        meet.wait(5)
    done.append(wanted)


real.gpu, real.begin, real.engine, real.context, real.fetching = card, begin, True, None, None
real.turn, real.begun, real.done, real.results = threading.Lock(), [None, None], [None, None], [janai.Picture(width=4, height=2, plane=(1, 1), stride=(8, 8))] * 2
real.helper = janai.ThreadPoolExecutor(1)
out = core.create_video_frame(vs.GRAY16, 16, 3)
for n in 4, 5, 6:
    real.make((n, 0.5), (n + 1, 0.5), [None] * 3, 1, out)
assert done[0] == (4, 0.5) and done.count('fetched') == 3 and {x for x in done if x != 'fetched'} == {(n, 0.5) for n in (4, 5, 6, 7)}, done

# VapourSynth does not always ask in order. Both pictures that one in between needs must be there, and what is on its way to the card stays as it is until then.
class Card:
    """Does what it is told later, one after the other, like the real one."""
    def __init__(self):
        self.jobs, self.memory, self.seen = [], {}, []

    def gpu(self, name, *args):
        if name == 'cuMemcpyHtoDAsync_v2':
            at, rows = args[0].value, args[1]
            self.jobs.append((None, lambda: self.memory.update({at: int(rows[0, 0])})))
        elif name == 'cuEventRecord':
            self.jobs.append((args[0], lambda: None))
        elif name == 'cuEventSynchronize':
            while any(event is args[0] for event, _ in self.jobs):
                self.jobs.pop(0)[1]()

    def ask(self, name, before, _, after, *rest):
        self.jobs.append((None, lambda: self.seen.append((self.memory[before._obj.plane[0]], self.memory[after._obj.plane[0]]))))
        return 0


class Shot:
    width, height = 4, 2

    def __init__(self, n):
        self.n = n

    def __getitem__(self, plane):
        return np.full((1, 2) if plane else (2, 4), self.n)


card, some = Card(), lambda at: janai.Picture(width=4, height=2, plane=(at, at), stride=(8, 8))
real = Real.__new__(Real)
real.gpu, real.ask, real.stream, real.width, real.between, real.past = card.gpu, card.ask, None, 4, some(9), 0
real.sources, real.results, real.numbers, real.begun = [some(1), some(2)], [some(3), some(4)], [None, None], [None, None]
real.done, real.sent = ([ctypes.c_void_p(), ctypes.c_void_p()] for _ in range(2))
real.rooms = [(rows, rows) for rows in (np.zeros((3, 4), 'u2'), np.zeros((3, 4), 'u2'))]
order = [2, 0, 1, 2, 3, 5, 4, 5, 9, 8, 7, 8]
for turn, n in enumerate(order):
    real.begin(turn % 2, (n, 0.5), n, [Shot(n), Shot(n + 1)], 1)
for _, job in card.jobs:
    job()
assert card.seen == [(n, n + 1) for n in order], card.seen

# One engine waits for a minute after the last use, for the next jump.
how = 1920, 1080, 1, 1, 2, True, True, 16
janai.ready.clear()
first = janai.lend(*how)
janai.keep(first, how)
assert janai.lend(*how) is first and first.numbers == [None, None] and first.past == 1 << 32   # none of its pictures counts any more
second = janai.lend(*how)
assert second is not first
janai.keep(first, how), janai.keep(second, how)
assert (first.closed, second.closed) == (False, True)
end = janai.ready[how][1]
assert end.interval == 60
end.cancel(), end.function()
assert first.closed and not janai.ready

# Which pictures count as repeats of a drawing. Compression changes a few spots of those, but a slow pan or fade changes all of them a little.
TOTAL, soft = 48, np.kron(np.random.default_rng(1).random((28, 49)), np.ones((20, 20)))[:540]
for axis in 0, 1:
    soft = np.apply_along_axis(np.convolve, axis, soft, np.ones(5) / 5, 'same')


def drawing(shift=0.0, x=None, much=60, size=30):
    """A background that moved this far, with a square on it at x."""
    left, part = int(shift), shift % 1
    out = 40 + 160 * (soft[:, left:left + 960] * (1 - part) + soft[:, left + 1:left + 961] * part)
    if x is not None:
        out[250:250 + size, 300 + x:300 + x + size] -= much
    return out


def new_ones(show):
    """The pictures that are no repeats, of those that show(n) draws, and when each picture begins."""
    def fill(n, f):
        out, rng = f.copy(), np.random.default_rng(n)
        spots = rng.normal(size=(270, 480)) * (rng.random((270, 480)) < 0.03) * 1.5
        np.asarray(out[0])[:] = (show(min(n, TOTAL - 1)) + np.kron(spots, np.ones((2, 2)))).round().clip(0, 255)
        return out
    clip = core.std.SetFrameProps(core.std.BlankClip(width=960, height=540, format=vs.YUV420P8, length=TOTAL + 4), _DurationNum=1, _DurationDen=24)
    exec(script, {'video_in': core.std.ModifyFrame(clip, clip, fill), 'container_fps': 24, 'user_data': 'once=1', '__file__': vpy})
    begins = [0, *np.cumsum([frame.props['_DurationNum'] for frame in vs.get_output().clip.frames(prefetch=1)])]
    return [n for n in range(TOTAL) if n == 0 or begins[n] > begins[n - 1]], begins


for name, show, expected in [
        ('new on every picture', lambda n: drawing(x=n * 5), range(48)), ('on every second', lambda n: drawing(x=n // 2 * 5), range(0, 48, 2)),
        ('on every third', lambda n: drawing(x=n // 3 * 5), range(0, 48, 3)), ('only a small mouth moves', lambda n: drawing(x=0, much=n // 4 % 2 * 40, size=4), range(0, 48, 4)),
        ('nothing moves', lambda n: drawing(), range(0, 48, 6)), ('a slow pan', lambda n: drawing(n * 0.15), range(48)),
        ('a slow fade', lambda n: drawing() * (1 - n / 300), range(48))]:
    found, begins = new_ones(show)
    assert found == [*expected], (name, found)
    assert all(begins[n] == n for n in found), (name, begins)   # each is shown from the right time on

# The same in the player, but with nothing in the place of the noise remover: that gets every drawing once, and afterwards each picture is back at its time.
# What was cut out stays out, also when that is longer than the half minute from which on the player closes a gap by itself.
import shutil, subprocess
from pathlib import Path
import prepare
here, FPS = Path(tempfile.mkdtemp(prefix='enhance-test')), 24000 / 1001


def play(source, filters, target, *more):
    subprocess.run([*prepare.PLAYER, '--no-config', source, f'--vf={filters}', f'--o={target}', *more], check=True, stdout=subprocess.DEVNULL)


def pictures(filters):
    """The checksum of each picture, by its number in the video."""
    play(here / 'twos.mkv', filters, here / 'list.txt', '--of=framemd5', '--ovc=rawvideo')
    lines = (here / 'list.txt').read_text().splitlines()
    part, whole = next(line for line in lines if line.startswith('#tb 0')).split()[-1].split('/')
    rows = [line.replace(',', ' ').split() for line in lines if line[0] != '#']
    return [(round(int(row[2]) * int(part) / int(whole) * FPS, 1), row[-1]) for row in rows]


try:
    play('av://lavfi:testsrc2=size=480x270:rate=12000/1001:duration=39.039,fps=24000/1001', "lavfi=[select='not(between(n,49,863))']", here / 'twos.mkv', '--ovc=ffv1')
    filters = prepare.cleaning('1', True, FPS, [(48 / FPS, 864 / FPS)]).replace('noise=1', 'quick=1')
    before, after = pictures('lavfi=[format=yuv420p10]'), pictures(filters)
    assert after == before[:-1] and [n for n, _ in before] == [*range(49), *range(864, 936)], (before, after)   # only the repeats at the very end are missing, at most 0.2 s
    assert len(pictures(filters.rpartition(',lavfi=[setpts')[0])) == 25 + 36 + 19   # the drawings, and the last one so many times more
    # An engine is given back when VapourSynth says that a video ended. It must say so in a player without a console too, as Stremio is.
    (here / 'ends.vpy').write_text(f'''import vapoursynth
vapoursynth.register_on_destroy(lambda: open({str(here / 'ended.txt')!r}, 'w').close())
__file__ = {vpy!r}
exec(open(__file__, encoding='utf-8').read())''')
    subprocess.run([prepare.PLAYER[0].with_suffix('.exe'), '--no-config', '--player-operation-mode=cplayer', '--vo=null', '--frames=2', f'--vf=vapoursynth=[{here / "ends.vpy"}]:user-data=[ten=1]', here / 'twos.mkv'],
                   creationflags=subprocess.DETACHED_PROCESS, timeout=30)
    assert (here / 'ended.txt').exists()
    # The next jump can come while the best noise removal is made. Everything is closed then, and the player crashes if some of that is still in use.
    (here / 'vsavd.py').write_text(f'''import os, time
import vapoursynth as vs


def Nl4d(clip, **how):
    core, went = vs.core.core, 'well'
    time.sleep(0.15)
    try:
        clip.get_frame(0)   # as the real one does
    except vs.Error:
        went = 'closed'
        raise
    finally:
        time.sleep(0.15)
        with open({str(here / 'went')!r} + str(os.getpid()), 'a') as file:   # each player its own
            file.write((went if vs.core.core is core else 'another core') + ' ')

    def wait(n, f):
        time.sleep(0.05)
        return f
    return vs.core.std.ModifyFrame(clip, clip, wait)''')
    (here / 'slow.vpy').write_text(f'''import sys
sys.path.insert(0, {str(here)!r})
__file__ = {vpy!r}
exec(open(__file__, encoding='utf-8').read())''')
    hopping = []
    for rest in 0.2, 0.3, 0.4, 0.5:
        (here / f'{rest}.lua').write_text(f'''local spots = {{14, 5, 12, 2, 9, 4}}
mp.add_periodic_timer({rest}, function()
    if #spots > 0 then mp.commandv('seek', table.remove(spots), 'absolute+exact') else mp.command('quit') end
end)''')
        hopping.append(subprocess.Popen([prepare.PLAYER[0].with_suffix('.exe'), '--no-config', '--player-operation-mode=cplayer', '--vo=null', '--container-fps-override=23.976', f'--script={here / f"{rest}.lua"}',
                                         f'--vf=vapoursynth=[{here / "slow.vpy"}]:6:12:user-data=[noise=2]', here / 'twos.mkv'], creationflags=subprocess.DETACHED_PROCESS, env={**os.environ, 'STREMIO_VIDEO_JUMP': '1.0'}))
    assert [player.wait(30) for player in hopping] == [0] * 4, [player.returncode for player in hopping]
    went = ''.join(file.read_text() for file in here.glob('went*'))
    assert 'closed' in went and 'another' not in went, went
finally:
    shutil.rmtree(here)
print('all good')
