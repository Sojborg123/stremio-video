# Noise removal, AI smooth motion (RIFE) and AI upscaling (AnimeJaNai), driven by video.lua.
# user_data: "multi=2,scene=1", with ",size=1080" for less work in 4K and ",film=1" for the model that is best on films;
# "noise=1" (light) or 2 (strong), with ",quick=1" to leave power for the rest; "upscale=1"; "once=1" marks repeated drawings;
# "ten=1" when a filter of the graphics card comes next: those cannot read 16 bits.
import os
import sys
import vapoursynth as vs
from vapoursynth import core

opt = {k: int(v) for k, v in (p.split('=') for p in user_data.split(','))}
HERE = os.path.dirname(os.path.abspath(__file__))
EXTRA = os.path.join(HERE, 'extra')   # models and plugins that HyperMPV lacks


def calm(clip):
    """Removes noise and film grain."""
    strong = opt['noise'] > 1
    if 'quick' in opt:
        import k7sfunc as k7f
        # An RTX 4080 manages 28 fps for all of a 4K picture, 60 for its brightness alone.
        large = clip.width * clip.height > 1920 * 1088
        out = k7f.DFTT_NV(clip, plane=[0] if large else [0, 1, 2], nr_lv=160.0 if strong else 40.0, gpu_t=1 if large else 4)
        return core.resize.Point(out, format=clip.format)
    sys.path.append(EXTRA)
    import vsavd
    # For every picture it asks for dozens of neighbours, and for more of them with more threads. Kept here, they are not copied from the player each time,
    # which makes it twice as fast.
    core.num_threads = min(core.num_threads, 8)
    clip.std.SetVideoCache(mode=1, fixedsize=1, maxsize=60, maxhistory=60)
    # Without tune, it first measures for a minute what is a hair faster on this graphics card.
    clip = vsavd.Nl4d(clip, sigma_scale=2.3 if strong else 1.4, stabilize_strength='low', tune='cached')
    core.clear_cache()   # it already asked for the first picture, when the player still had none and gave it a black one
    return clip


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


def hurry(clip, times):
    """Leaves out all work on pictures before the spot that the player jumps to: nobody sees those. video.lua says where it is, in a variable of the
    player's process, because a message through the player itself comes too late."""
    import ctypes
    import numpy as np
    spot = ctypes.create_unicode_buffer(32)
    read = lambda: ctypes.windll.kernel32.GetEnvironmentVariableW('STREMIO_VIDEO_JUMP', spot, 32)
    if not read():   # not in Stremio's player
        return clip
    plain, times = (core.std.Interleave([c] * times) for c in (core.resize.Bilinear(video_in, clip.width, clip.height, format=clip.format), video_in))

    def choose(n, f):
        read()
        # What the player notes about this picture ends with when it is shown, when it was decoded, for how long, and the frames per second.
        notes = np.frombuffer(f.props['_MP_IMAGE'], 'f8')
        at = np.flatnonzero(notes == container_fps)
        return plain if len(at) and notes[at[0] - 3] < float(spot.value) else clip
    return core.std.FrameEval(clip, choose, prop_src=times)


clip = video_in
if 'once' in opt:
    clip = once(clip)
if 'noise' in opt:
    clip = calm(clip)
if 'size' in opt:   # smooth motion with less work, for a graphics card that is busy with something else as well
    part = min(1, 1920 / clip.width, 1088 / clip.height)
    clip = core.resize.Spline36(clip, round(clip.width * part / 2) * 2, round(clip.height * part / 2) * 2)
if ('multi' in opt or 'upscale' in opt) and os.path.isdir(EXTRA):
    sys.path.append(HERE)
    import janai
    clip = janai.improve(clip, video_in.get_frame(0).props, opt.get('multi', 1), opt.get('scene', 0), 'upscale' in opt, 'film' not in opt)
    core.clear_cache()
elif 'multi' in opt:
    clip = any_card(clip)
if 'ten' in opt:
    clip = core.resize.Point(clip, format=vs.YUV420P10)
hurry(clip, opt.get('multi', 1)).set_output()
