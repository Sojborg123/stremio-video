"""Keeps a program, and all that it starts, off processors that are known to be faulty, because those can crash the PC under load.
settings.json names them, for a PC that counts so many: {"faulty": {"32": [10, 11]}}"""
import ctypes, json, os


def spare(folder):
    try:
        with open(os.path.join(folder, 'settings.json'), encoding='utf-8') as f:
            faulty = json.load(f)['faulty'][str(os.cpu_count())]
    except (OSError, ValueError, KeyError):   # none on this PC
        return
    kernel, this, now, all_ = ctypes.WinDLL('kernel32'), ctypes.c_void_p(-1), ctypes.c_size_t(), ctypes.c_size_t()
    kernel.GetProcessAffinityMask(this, ctypes.byref(now), ctypes.byref(all_))
    kernel.SetProcessAffinityMask(this, ctypes.c_size_t(now.value & ~sum(1 << n for n in faulty)))
