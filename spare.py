"""Keeps a program, and all that it starts, off processors that are known to be faulty, because those can crash the PC under load.
settings.json names them, for a PC that counts so many: {"faulty": {"16": [3]}}"""
import ctypes, json, os, tempfile, time
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path


@contextmanager
def writing(file):
    """Only publish a complete file, even when two helpers write at once."""
    fd, name = tempfile.mkstemp(dir=file.parent, prefix=file.name + '.', suffix='.tmp')
    os.close(fd)
    draft = Path(name)
    try:
        yield draft
        draft.replace(file)
    finally:
        draft.unlink(missing_ok=True)


def spare(folder):
    for attempt in range(5):
        try:
            with open(os.path.join(folder, 'settings.json'), encoding='utf-8') as f:
                faulty = json.load(f)['faulty'][str(os.cpu_count())]
            break
        except (FileNotFoundError, KeyError):   # none on this PC
            return
        except (OSError, ValueError, TypeError):
            if attempt == 4:
                return
            time.sleep(0.02)
    if not isinstance(faulty, list) or not all(type(n) is int and 0 <= n < ctypes.sizeof(ctypes.c_size_t) * 8 for n in faulty):
        return
    kernel, this, now, all_ = ctypes.WinDLL('kernel32'), ctypes.c_void_p(-1), ctypes.c_size_t(), ctypes.c_size_t()
    kernel.GetProcessAffinityMask(this, ctypes.byref(now), ctypes.byref(all_))
    allowed = now.value & ~sum(1 << n for n in set(faulty))
    if allowed and allowed != now.value:
        kernel.SetProcessAffinityMask(this, ctypes.c_size_t(allowed))


def end_together():
    """Windows then ends the programs that this one started when it ends itself, however that happens. Returns what undoes that."""
    class Limits(ctypes.Structure):
        _fields_ = [('times', ctypes.c_int64 * 2), ('flags', wintypes.DWORD), ('rest', ctypes.c_size_t * 15)]
    kernel = ctypes.WinDLL('kernel32')
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    limits, job = Limits(flags=0x2000), ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
    kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    kernel.AssignProcessToJobObject(job, ctypes.c_void_p(-1))
    return lambda: kernel.SetInformationJobObject(job, 9, ctypes.byref(Limits()), ctypes.sizeof(limits))
