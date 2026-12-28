"""Checks what enhance.vpy makes of a video, with a stand-in for the engine on the graphics card: C:/workspace/HyperMPV/python.exe test_enhance.py"""
import ctypes, os, sys, tempfile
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
    """Writes into a picture which one it is, times 1000."""
    def __init__(self, *how):
        self.how, self.width, self.height = how, how[0] * (1 + how[5]), how[1] * (1 + how[5])
        self.numbers, self.begun, self.past, self.asked, self.closed = [1, 2], [(1, 0), (1, 0.5)], 0, [], False
        made.append(self)

    def make(self, wanted, then, frames, scene, out):
        (n, part), next_ = wanted, min(wanted[0] + 1, LENGTH - 1)
        assert [np.asarray(f[0])[0, 0] for f in frames] == [n * 256, next_ * 256] and then > wanted and scene == 1
        np.asarray(out[0])[:] = round((n + part) * 1000)
        self.asked.append(wanted)

    def close(self):
        self.closed = True


def video(w, h, **props):
    def fill(n, f):
        out = f.copy()
        for plane in range(3):
            np.asarray(out[plane])[:] = n * 4
        out.props['_MP_IMAGE'] = np.array([7, n / 24, n / 24, 1 / 24, 24.0, 9], 'f8').tobytes()   # among them the time and the frames per second
        return out
    clip = core.std.SetFrameProps(core.std.BlankClip(width=w, height=h, format=vs.YUV420P10, length=LENGTH, fpsnum=24), _ColorRange=1, **props)
    return core.std.ModifyFrame(clip, clip, fill)


def improved(clip, user_data):
    """The brightness of each picture, the size and the bits, and what the engine was asked for."""
    made.clear()
    exec(script, {'video_in': clip, 'container_fps': 24.0, 'user_data': user_data, '__file__': os.path.join(folder, 'enhance.vpy')})
    out = vs.get_output().clip
    return [int(np.asarray(f[0])[0, 0]) for f in out.frames(prefetch=1)], (out.width, out.height, out.format.bits_per_sample), made[0]


janai.Engine = Engine
with tempfile.TemporaryDirectory() as folder:
    os.mkdir(os.path.join(folder, 'extra'))   # where the real one would be
    whole, halves = [n * 1000 for n in range(LENGTH)], [n * 1000 + 500 for n in range(LENGTH)]
    together = lambda *lists: [x for one in zip(*lists) for x in one]
    own = [n * 256 for n in range(LENGTH)]
    for w, h, user_data, how, pictures, size in [
            (1920, 1080, 'multi=2,scene=1,film=1', (1920, 1080, 1, 1, 2, False, False), together(own, halves), (1920, 1080, 16)),
            (1440, 1080, 'upscale=1', (1440, 1080, 1, 1, 1, True, True), whole, (2880, 2160, 16)),
            (1920, 800, 'multi=2,scene=1,upscale=1', (1920, 800, 1, 1, 2, True, True), together(whole, halves), (3840, 1600, 16)),
            (1920, 800, 'multi=2,scene=1,upscale=1,ten=1', (1920, 800, 1, 1, 2, True, True), [round(x / 64) for x in together(whole, halves)], (3840, 1600, 10)),
            (3840, 2160, 'multi=2,scene=1,size=1080', (1920, 1080, 1, 1, 2, False, True), together(own, halves), (1920, 1080, 16))]:
        for name in '_Matrix', '_ColorSpace':   # VapourSynth's name, and the player's
            if user_data == 'upscale=1':
                user_data = 'scene=1,upscale=1'   # the stand-in expects it
            got = improved(video(w, h, **{name: 1}), user_data)
            assert (got[0], got[1], got[2].how) == (pictures, size, how), (user_data, got[:2], got[2].how)
    # After a jump, what comes before the wanted spot is passed on as it is.
    ctypes.windll.kernel32.SetEnvironmentVariableA(b'STREMIO_VIDEO_JUMP', b'0.200')   # between the pictures 4 and 5
    shown, _, engine = improved(video(1920, 1080, _Matrix=1), 'multi=2,scene=1,upscale=1')
    assert shown == [n * 256 for n in range(5) for _ in range(2)] + together(whole, halves)[10:] and {n for n, _ in engine.asked} == {5, 6, 7, 8}, (shown, engine.asked)
    ctypes.windll.kernel32.SetEnvironmentVariableA(b'STREMIO_VIDEO_JUMP', None)

# One engine waits for a minute after the last use, for the next jump.
how = 1920, 1080, 1, 1, 2, True, True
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
# What was cut out stays out.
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
    play('av://lavfi:testsrc2=size=480x270:rate=12000/1001:duration=6,fps=24000/1001', "lavfi=[select='not(between(n,49,71))']", here / 'twos.mkv', '--ovc=ffv1')
    filters = prepare.cleaning('1', True, FPS, [(48 / FPS, 72 / FPS)]).replace('noise=1', 'quick=1')
    before, after = pictures('lavfi=[format=yuv420p10]'), pictures(filters)
    assert after == before[:-1] and [n for n, _ in before] == [*range(49), *range(72, 144)], (before, after)   # only the repeats at the very end are missing, at most 0.2 s
    assert len(pictures(filters.rpartition(',lavfi=[setpts')[0])) == 25 + 36 + 19   # the drawings, and the last one so many times more
finally:
    shutil.rmtree(here)
print('all good')
