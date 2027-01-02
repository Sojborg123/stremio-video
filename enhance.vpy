# Noise removal, AI smooth motion (RIFE) and AI upscaling (AnimeJaNai), driven by video.lua.
# user_data: "multi=2,scene=1", with ",size=1080" for less work in 4K and ",film=1" for the model that is best on films;
# "noise=1" (light) or 2 (strong), with ",quick=1" to leave power for the rest; "upscale=1"; "once=1" marks repeated drawings;
# "ten=1" when a filter of the graphics card comes next: those cannot read 16 bits.
import os
import sys
import vapoursynth as vs
from vapoursynth import core

# Stremio has no console, so Python has no place to print to there. When a video ends, and with every jump, VapourSynth clears that place, fails without a
# word, and never says that the video ended. janai.py waits for that to take its engine back: each one lost is up to 2 GB of the graphics card's memory.
sys.stdout, sys.stderr = (place or open(os.devnull, 'w') for place in (sys.stdout, sys.stderr))

os.environ.setdefault('OPENBLAS_NUM_THREADS', '1')   # numpy's mathematics library takes 32 MB of memory for each of 24 threads, and nothing here uses it

opt = {k: int(v) for k, v in (p.split('=') for p in user_data.split(','))}
HERE = os.path.dirname(os.path.abspath(__file__))
EXTRA = os.path.join(HERE, 'extra')   # models and plugins that HyperMPV lacks


def calm(clip):
    """Removes noise and film grain, with little work."""
    sigma = 160.0 if opt['noise'] > 1 else 40.0
    if clip.width * clip.height > 1920 * 1088:
        # k7sfunc's way takes 8 GB of the graphics card's memory for 4K. This one takes 0.6 GB, and reads nothing but 16 bits.
        from k7sfunc._external import dfttest2
        out = dfttest2.DFTTest2(core.resize.Point(clip, format=vs.YUV420P16), planes=[0, 1, 2], sigma=sigma, sosize=8,
                                backend=dfttest2.Backend.NVRTC(num_streams=1))
    else:
        import k7sfunc as k7f
        out = k7f.DFTT_NV(clip, plane=[0, 1, 2], nr_lv=sigma, gpu_t=4)
    return core.resize.Point(out, format=clip.format)


class Wait:
    """The best noise removal is made next to the pictures. If the player closes everything then, for the next jump, it crashes. It asks VapourSynth to do that,
    which forgets the variables of this script first. If this is one of them, that takes until the work is done."""
    def __init__(self, helper, closing):
        self.helper, self.closing = helper, closing

    def __del__(self):
        self.closing.set()
        self.helper.shutdown(cancel_futures=True)


def calmest(clip):
    """Removes noise and film grain as well as possible. Also gives the function that begins with that, from a certain picture on.
    It looks at 34 pictures before each one and at 19 after it. So it takes 0.2 s to be made and 0.8 s for its first picture, and half of that if it begins there.
    After a jump, this happens while plain ones are shown, and not at all if the next jump comes soon."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    if EXTRA not in sys.path:
        sys.path.append(EXTRA)
    # For every picture it asks for all of those, and for more of them with more threads. Kept here, they are not copied from the player each time, which makes
    # it twice as fast.
    core.num_threads = min(core.num_threads, 8)
    clip.std.SetVideoCache(mode=1, fixedsize=1, maxsize=60, maxhistory=60)
    global wait
    here, helper, made = vs.get_current_environment(), ThreadPoolExecutor(1), None
    closing = Event()
    wait = Wait(helper, closing)

    def make(first):
        with here.use():
            try:
                import vsavd
                # Without tune, it first measures for a minute what is a hair faster on this graphics card.
                out = vsavd.Nl4d(clip[first:], sigma_scale=2.3 if opt['noise'] > 1 else 1.4, stabilize_strength='low', tune='cached')
                out = clip[:first] + out if first else out
                out.std.SetVideoCache(mode=1, fixedsize=1, maxsize=16, maxhistory=16)
                return out
            except Exception as error:
                return str(error)   # as text, because an error that is kept holds on to what the player is closing just now, and that crashes it

    def fetch(future, first, ahead):
        out = future.result()
        if isinstance(out, str):
            return
        for n in range(first, min(first + ahead, out.num_frames)):
            if closing.is_set():
                break
            out.get_frame(n)

    def begin(first, ahead=12):
        nonlocal made
        made = helper.submit(make, first)
        if ahead:
            helper.submit(fetch, made, first, ahead)

    def improved(n):
        if not made:
            begin(max(0, n - 14), 0)   # the player asks for 12 at once, and VapourSynth not always for the first of them first
        out = made.result()
        if isinstance(out, str):
            raise vs.Error(out)
        return out
    return core.std.FrameEval(clip, improved), begin


def once(clip):
    """Marks drawings that are shown for several pictures: all of those get the time of the first one, so that the player can leave the others out.
    Compression changes a repeated drawing about as much as a slow pan or fade does from one picture to the next. But those go on in the same
    direction, so each picture brings its share of the change over seven of them."""
    import numpy as np
    small = core.resize.Bilinear(clip, 480, 270, format=vs.GRAYS)
    tiles = lambda x: x.reshape(27, 10, 48, 10).sum((1, 3))
    first, repeats, time = None, 0, 0

    def mark(n, f):   # does the next picture repeat this one? Works only when the player asks for one after the other: concurrent-frames=1
        nonlocal first, repeats, time
        out = f[0].copy()
        now, next_, before, after = (np.asarray(frame[0]) * 219 for frame in f[1:])
        first = now if first is None else first
        whole, step = tiles((after - before) ** 2), tiles((after - before) * (next_ - now))
        lively = whole > 100
        moves = (lively & (step > 0.07 * whole) & (step < 0.4 * whole)).sum() > 0.1 * max(20, lively.sum())
        time += out.props['_DurationNum']
        if repeats < 5 and not moves and np.abs(next_ - first).max() < 8:   # one in six is always kept, for what changes more slowly than that
            repeats += 1
            out.props['_DurationNum'] = 0
        else:
            out.props['_DurationNum'] = time
            first, repeats, time = next_, 0, 0
        return out
    return core.std.ModifyFrame(clip, [clip, small, small[1:], small[0] * 3 + small, small[4:]], mark)


def any_card(clip):
    """The installer's Vulkan engine. 2x at 1080p takes about 40% of an RTX 4080."""
    model = os.path.join(os.path.dirname(core.rife.plugin_path), 'models', 'rife-v4.15_lite_ensembleFalse')
    full = clip.get_frame(0).props.get('_ColorRange', 1) == 0
    if opt['scene']:
        clip = core.misc.SCDetect(clip, threshold=0.15)
    rgb = core.resize.Bicubic(clip, format=vs.RGBS, matrix_in_s='709')
    rgb = core.rife.RIFE(rgb, model_path=model, factor_num=opt['multi'], gpu_thread=4, sc=opt['scene'])
    return core.resize.Bicubic(rgb, format=clip.format, matrix_s='709', range_s='full' if full else 'limited')


def hurry(clip, times, begin):
    """Leaves out work on pictures that nobody sees, on the first ones after a jump, and on some while the graphics card is late. jump.lua and video.lua say which
    those are, in variables of the player's process, because a message through the player itself comes too late."""
    import ctypes
    import numpy as np

    def told(what):
        text = ctypes.create_unicode_buffer(32)
        return [float(x) for x in text.value.split()] if ctypes.windll.kernel32.GetEnvironmentVariableW('STREMIO_VIDEO_' + what, text, 32) else [-1.0, -1.0]
    # Not in Stremio's player, or without the frames per second, by which shown() finds the time.
    if not container_fps or not ctypes.windll.kernel32.GetEnvironmentVariableW('STREMIO_VIDEO_JUMP', None, 0):
        return clip

    def shown(f):   # when? What the player notes about a picture ends with that, when it was decoded, for how long, and the frames per second
        notes = np.frombuffer(f.props['_MP_IMAGE'], 'f8')
        at = np.flatnonzero(notes == container_fps)
        return notes[at[0] - 3] if len(at) else float('inf')

    # The best noise removal begins 0.9 s before its first picture is shown. The player asks for 12 at once, so some improved ones from before can still be in
    # the works. It keeps 72 of the video: any earlier, and it throws away what those need. For the same reason all before that first picture stays plain.
    soon, begun, last, until = min(28, container_fps * 0.9 - 12 / times), 0, -12, 0

    def usually(n, f):   # plain, or improved?
        nonlocal begun, last
        at, stop, (rest, end) = shown(f), until, told('REST')
        if rest <= at < end:
            stop = end
        if n >= begun * times:
            if at >= stop:
                last = max(last, n)
                return clip
            left = int((stop - at) * container_fps) + 1
            if begin and left <= soon and n - last >= 12:
                begun = n // times + left
                begin(begun)
        return plain
    same = core.resize.Bicubic(video_in, clip.width, clip.height, format=clip.format)
    plain, twice = (core.std.Interleave([c] * times) for c in (same, video_in))
    usual = core.std.FrameEval(clip, usually, prop_src=twice)

    # After a jump, a dozen pictures from before its target come through here, until the player listens and leaves them out. To pass on one of them takes 8 ms
    # in 4K. So only one is, for all of them, and lasts until the target. What comes from there on counts from then on. It is made from the newest picture:
    # the player reads its own notes about that one again when it gets it back, and crashes if it has thrown it away by then.
    began, after = 0, None

    def search(k, again):   # is picture k of the video the first one from the target on? "again" is this function: one that knows itself is freed too late
        def look(n, f):
            nonlocal began, after, until
            at = shown(f)
            began = began if k else at
            if at < told('TARGET')[0] and k < 200:
                return again(k + 1, again)
            until = at + told('JUMP')[0]
            after = usual[k * times - 1:] if k else usual
            return core.std.SetFrameProps(same[k], _DurationNum=round((at - began) * 1e6), _DurationDen=1000000) if k else usual
        return core.std.FrameEval(clip, look, prop_src=core.std.Loop(video_in[k], 0))
    first = search(0, search)[0]
    first.std.SetVideoCache(mode=1, fixedsize=1, maxsize=1, maxhistory=1)   # the player gives its first picture only once
    waiting = core.std.FrameEval(clip, lambda n, f: after if n else first, prop_src=core.std.Loop(first, 0))
    return core.std.FrameEval(clip, lambda n: after if n and after else waiting)


clip, begin = video_in, None
if 'once' in opt:
    clip = once(clip)
if 'noise' in opt:
    clip, begin = (calm(clip), None) if 'quick' in opt else calmest(clip)
if 'size' in opt:   # smooth motion with less work, for a graphics card that is busy with something else as well
    part = min(1, 1920 / clip.width, 1088 / clip.height)
    clip = core.resize.Spline36(clip, round(clip.width * part / 2) * 2, round(clip.height * part / 2) * 2)
if ('multi' in opt or 'upscale' in opt) and os.path.isdir(EXTRA):
    if HERE not in sys.path:
        sys.path.append(HERE)
    import janai
    clip = janai.improve(clip, video_in.get_frame(0).props, opt.get('multi', 1), opt.get('scene', 0), 'upscale' in opt, 'film' not in opt)
    core.clear_cache()
elif 'multi' in opt:
    clip = any_card(clip)
if 'ten' in opt and clip.format.bits_per_sample > 10:
    clip = core.resize.Point(clip, format=vs.YUV420P10)
hurry(clip, opt.get('multi', 1), begin).set_output()
