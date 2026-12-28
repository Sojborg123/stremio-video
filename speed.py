"""How many pictures in between this PC's graphics card could make per second for smooth motion in 1080p, with nothing else to do.
"Stremio Video.exe" recommends settings with it. Takes about 12 seconds: engine/python.exe speed.py"""
import ctypes, os, re, time
from ctypes import wintypes
from vapoursynth import RGBS, core
MODEL = os.path.join(os.path.dirname(core.rife.plugin_path), 'models', 'rife-v4.15_lite_ensembleFalse')   # as in enhance.vpy
pdh, query, counter = ctypes.WinDLL('pdh'), ctypes.c_void_p(), ctypes.c_void_p()


class Share(ctypes.Structure):
    _fields_ = [('name', wintypes.LPWSTR), ('status', wintypes.DWORD), ('percent', ctypes.c_double)]


def others():
    """Which part of the graphics card other programs used since the last look."""
    size, count = wintypes.DWORD(), wintypes.DWORD()
    pdh.PdhCollectQueryData(query)
    pdh.PdhGetFormattedCounterArrayW(counter, 0x200, ctypes.byref(size), ctypes.byref(count), None)   # says how much room it needs
    shares = (Share * (size.value // ctypes.sizeof(Share) + 1))()
    pdh.PdhGetFormattedCounterArrayW(counter, 0x200, ctypes.byref(size), ctypes.byref(count), shares)
    used = [(re.match(r'pid_(\d+)_luid_(\w+?_\w+?)_.*engtype_(3D|Compute|Graphics)', share.name), share.percent) for share in shares[:count.value]]
    used = [(int(said[1]) == os.getpid(), said[2], percent) for said, percent in used if said]
    card = max(used, key=lambda one: (one[0], one[2]), default=(0, None))[1]   # a PC can have several
    return min(0.7, sum(percent for mine, on, percent in used if not mine and on == card) / 100)


def speed(width, height, seconds):
    """In the best second of so many, because other programs get in the way now and then. Leaves out what the processor does around it: that took a third
    longer while other programs kept it busy, although the card had time to spare."""
    clip = core.std.BlankClip(None, width, height, RGBS, 100000, 24, 1, keep=True)
    clip = core.rife.RIFE(clip, model_path=MODEL, factor_num=2, gpu_thread=4)[1::2]
    found, begun, first = [], 0, 0
    for n, _ in enumerate(clip.frames(prefetch=12, close=True)):
        now = time.perf_counter()
        if n < 12 or now - begun < 1:   # the first ones wait for the graphics card to get ready
            continue
        free = 1 - others()
        if begun:
            found.append((n - first) / (now - begun) / free)
        if len(found) == seconds:
            return max(found)
        begun, first = now, n


pdh.PdhOpenQueryW(None, 0, ctypes.byref(query))
pdh.PdhAddEnglishCounterW(query, r'\GPU Engine(*)\Utilization Percentage', 0, ctypes.byref(counter))
# A small picture first: Windows restarts the driver of a graphics card that takes seconds for a single one.
found = speed(480, 272, 1) * (480 * 272) / (1920 * 1080)
if found > 3:
    found = speed(1920, 1080, 8)
print(f'{found:.1f}', flush=True)
ctypes.windll.kernel32.TerminateProcess(ctypes.c_void_p(-1), 0)   # the plugin crashes when it is cleaned up
