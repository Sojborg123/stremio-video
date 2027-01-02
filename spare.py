"""Keeps a program, and all that it starts, off processors that are known to be faulty, because those can crash the PC under load.
settings.json names them, for a PC that counts so many: {"faulty": {"16": [3]}}"""
import ctypes, json, os, socket, subprocess, tempfile, time
from contextlib import contextmanager
from ctypes import wintypes
from pathlib import Path

WINDOWS = os.name == 'nt'
HIDDEN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
BELOW_NORMAL = HIDDEN | getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
IDLE = HIDDEN | getattr(subprocess, 'IDLE_PRIORITY_CLASS', 0)
CURL = Path(os.environ.get('SYSTEMROOT', r'C:\Windows'), 'System32/curl.exe') if WINDOWS else Path('/usr/bin/curl')
TLS_FLAGS = ['--ssl-revoke-best-effort'] if WINDOWS else []
FFPROBE = 'ffprobe.exe' if WINDOWS else 'ffprobe'


def lock_file(file):
    if WINDOWS:
        import msvcrt
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def preview_player(args):
    if not WINDOWS:
        # mpv exits when the helper drops the other end, even on a forced stop.
        local, child = socket.socketpair()
        with local, child:
            fd = child.fileno()
            job = subprocess.Popen([*args, f'--input-ipc-client=fd://{fd}'], stdin=subprocess.DEVNULL, pass_fds=(fd,))
            return job, local.makefile('rwb', buffering=0)
    pipe = rf'\\.\pipe\stremio-video-pictures-{os.getpid()}'
    job = subprocess.Popen([*args, f'--input-ipc-server={pipe}'], stdin=subprocess.DEVNULL, creationflags=IDLE)
    for _ in range(100):
        try:
            return job, open(pipe, 'r+b', buffering=0)
        except OSError:
            if job.poll() is not None:
                break
            time.sleep(0.05)
    raise EOFError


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
    if not WINDOWS:
        return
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
    if not WINDOWS:
        return lambda: None
    class Limits(ctypes.Structure):
        _fields_ = [('times', ctypes.c_int64 * 2), ('flags', wintypes.DWORD), ('rest', ctypes.c_size_t * 15)]
    kernel = ctypes.WinDLL('kernel32')
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    limits, job = Limits(flags=0x2000), ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
    kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    kernel.AssignProcessToJobObject(job, ctypes.c_void_p(-1))
    return lambda: kernel.SetInformationJobObject(job, 9, ctypes.byref(Limits()), ctypes.sizeof(limits))
