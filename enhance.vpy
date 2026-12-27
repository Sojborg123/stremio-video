# AI smooth motion (RIFE), driven by video.lua. user_data: "multi=2,scene=1", with ",size=1080" for less work in 4K
import os
import vapoursynth as vs
from vapoursynth import core

opt = {k: int(v) for k, v in (p.split('=') for p in user_data.split(','))}


def nvidia(clip):
    """HyperMPV's TensorRT engine."""
    import k7sfunc as k7f
    clip = k7f.FMT_CTRL(clip)
    # An RTX 4080 manages 31 fps at full 4K, 48 are needed: work at 1440p instead, or at 1080p when other programs use the card too.
    most = (1920, 1088) if 'size' in opt else (2560, 1472)
    shrink = min(1, most[0] / clip.width, most[1] / clip.height)
    if shrink < 1:
        clip = core.resize.Spline36(clip, round(clip.width * shrink / 2) * 2, round(clip.height * shrink / 2) * 2)
    # RIFE compiles an engine per frame size (minutes). Pad to three fixed sizes so new crops never stall playback.
    w, h = clip.width, clip.height
    cw, ch = next(c for c in ((1920, 1088), (2560, 1088), (2560, 1472)) if w <= c[0] and h <= c[1])
    s = clip.format.bits_per_sample - 8
    clip = core.std.AddBorders(clip, right=cw - w, bottom=ch - h, color=[16 << s, 128 << s, 128 << s])
    clip = k7f.RIFE_NV(clip, model=426, turbo=True, fps_in=container_fps, fps_num=opt['multi'], sc_mode=opt['scene'], gpu_t=2)
    return core.std.Crop(clip, right=cw - w, bottom=ch - h)


def any_card(clip):
    """The installer's Vulkan engine. 2x at 1080p takes about 40% of an RTX 4080."""
    model = os.path.join(os.path.dirname(core.rife.plugin_path), 'models', 'rife-v4.15_lite_ensembleFalse')
    full = clip.get_frame(0).props.get('_ColorRange', 1) == 0
    if opt['scene']:
        clip = core.misc.SCDetect(clip, threshold=0.15)
    rgb = core.resize.Bicubic(clip, format=vs.RGBS, matrix_in_s='709')
    rgb = core.rife.RIFE(rgb, model_path=model, factor_num=opt['multi'], gpu_thread=4, sc=opt['scene'])
    return core.resize.Bicubic(rgb, format=clip.format, matrix_s='709', range_s='full' if full else 'limited')


(nvidia if hasattr(core, 'trt') else any_card)(video_in).set_output()
