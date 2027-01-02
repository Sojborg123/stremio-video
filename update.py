"""New versions of Stremio Custom: looks for them on GitHub, loads and checks the installer, and runs it once Stremio has closed. update.lua starts this.
Usage: update.py look [now]        prints what is known as JSON. now: the user asked, so a problem is told too
       update.py update PID RUN    loads and installs the newest version. PID: the Stremio that is open. RUN: comes back in update.json, where update.lua reads how far it is
This downloads a program and runs it. So the address is fixed here, only the version comes from GitHub's answer, and nothing runs whose SHA-256 is not the published one."""
import contextlib, errno, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

MAC = sys.platform == 'darwin'
if MAC:
    import fcntl
else:
    import ctypes, msvcrt
    from ctypes import wintypes

SCRIPT = Path(__file__).resolve()
HERE = SCRIPT.parent
API = 'https://api.github.com/repos/Sojborg123/stremio-video/releases/latest'   # never a draft or a pre-release
FILES = 'https://github.com/Sojborg123/stremio-video/releases/download'
SCHEME, HOSTS = 'https', re.compile(r'github\.com|[a-z0-9-]+\.githubusercontent\.com')   # where the file may come from
NAME = 'Stremio-Custom.dmg' if MAC else 'Stremio-Custom-Setup.exe'
LIMIT = 1_000_000_000
PATIENCE = 900   # seconds for the installer, a slow disk needs a few minutes
# Only the user can write there, which is not sure for the folder of the program
PLACE = Path.home() / 'Library/Caches/Stremio Custom/updates' if MAC else Path(os.environ['LOCALAPPDATA'], 'Stremio Custom/updates')
# Windows' own curl, because Python lacks certificates that a fresh Windows has not fetched yet
CURL = '/usr/bin/curl' if MAC else str(Path(os.environ['SYSTEMROOT'], 'System32/curl.exe'))
HIDDEN = {} if MAC else {'creationflags': subprocess.CREATE_NO_WINDOW}
SILENT = {'stdin': subprocess.DEVNULL, 'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL}
OFFLINE, FULL = 'GitHub did not answer', 'there is not enough room on the disk'


class Failed(Exception):
    """Why it did not work, as the end of a sentence"""


class Gone(Exception):
    """Stremio was closed while the update was still loading"""


# ---------------------------------------------------------------- what is known, for update.lua
def installed():
    try:
        found = re.fullmatch(r'[0-9]{1,5}(\.[0-9]{1,5}){2}', (HERE / 'version.txt').read_text('utf-8').strip())
    except (OSError, ValueError):
        found = None
    if not found:
        raise Failed('the file version.txt is missing')
    return found[0]


def newer(a, b):
    return [int(n) for n in a.split('.')] > [int(n) for n in b.split('.')]


def known():
    try:
        state = json.loads((HERE / 'update.json').read_text('utf-8'))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save(state):
    draft = HERE / 'update.json.tmp'
    for _ in range(20):   # the player may be reading it just now
        try:
            draft.write_text(json.dumps(state), 'utf-8')
            return os.replace(draft, HERE / 'update.json')
        except PermissionError:
            time.sleep(0.05)
        except OSError:
            return   # a full disk must not stop Stremio from opening again


@contextlib.contextmanager
def alone(wait):
    """One of us at a time. The system lets go of this also when we are killed."""
    PLACE.mkdir(parents=True, exist_ok=True)
    with open(PLACE / 'lock', 'ab') as f:
        end = time.monotonic() + wait
        while True:
            try:
                f.seek(0)
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB) if MAC else msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > end:
                    raise Failed('another update is running')
                time.sleep(0.2)
        yield


def clean():
    for old in PLACE.glob('run-*'):   # of a run that was cut off. A new one may be getting ready just now
        with contextlib.suppress(OSError):
            if time.time() - old.stat().st_mtime > 600:
                shutil.rmtree(old, ignore_errors=True)


# ---------------------------------------------------------------- GitHub
def ask(url, hosts, sink, limit, *options):
    """One request, without following it to another address. The body goes to sink(bytes). Returns the status and the headers."""
    parts = urlsplit(url)
    if parts.scheme != SCHEME or not hosts.fullmatch(parts.netloc):
        raise Failed('GitHub sent us to an address that is not its own')
    # -q: no settings of the user's own curl. -i: the headers come first, also from an old curl
    order = [CURL, '-q', '-sgi', '--suppress-connect-headers', '--proto', '=' + SCHEME, '-A', 'Stremio-Custom', '--connect-timeout', '20', '-y', '30', '-Y', '1000',
             *([] if MAC else ['--ssl-revoke-best-effort']), *options, '--url', url]
    with subprocess.Popen(order, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **HIDDEN) as job:
        try:
            status = 100
            while status < 200:   # "103 Early Hints" and such come before the answer
                first = re.match(rb'HTTP/\S+ ([1-5][0-9][0-9])', job.stdout.readline(65536))
                if not first:
                    raise Failed(OFFLINE)
                status, headers = int(first[1]), {}
                while line := job.stdout.readline(65536).strip():
                    key, _, value = line.decode('latin-1').partition(':')
                    headers[key.lower()] = value.strip()
            got = 0
            while chunk := job.stdout.read1(1 << 18):
                got += len(chunk)
                if got > limit:
                    raise Failed('the file is larger than it should be')
                sink(chunk)
        except BaseException:
            job.kill()
            raise
    if job.returncode:
        raise Failed('the connection broke off')
    return status, headers


def plain(text):
    """What is new, without the marks of Markdown"""
    text = re.sub(r'```.*?(```|\Z)|<[^<>]*>|!\[[^\[\]]*\]\([^()]*\)', '', text[:20000].replace('\r', ''), flags=re.S)
    text = re.sub(r'\[([^\[\]]*)\]\([^()]*\)', r'\1', text)
    text = re.sub(r'^#+ *|\*\*|`', '', text, flags=re.M)
    text = re.sub(r'\n{3,}', '\n\n', re.sub(r'^[-*] +', '• ', text, flags=re.M)).strip()
    return text if len(text) <= 3000 else text[:3000] + '…'


def release(etag=None):
    """The newest release, None if it is still the one with this etag. Its version is None when there is no file in it that we may install."""
    body = bytearray()
    options = ['-H', f'If-None-Match: {etag}'] if re.fullmatch(r'(W/)?"[\w+/=.-]+"', str(etag)) else []
    status, headers = ask(API, re.compile(re.escape(urlsplit(API).netloc)), body.extend, 5_000_000, '-m', '40', '-H', 'Accept: application/vnd.github+json', *options)
    if status == 304 and options:
        return None
    if status != 200:
        raise Failed('GitHub is busy, try again in an hour' if status in (403, 429) else OFFLINE)
    try:
        r = json.loads(body)
        version = re.fullmatch(r'v([0-9]{1,5}(\.[0-9]{1,5}){2})', r['tag_name'])
        file = next((a for a in r['assets'] if a['name'] == NAME and a['state'] == 'uploaded'), {})
        sha, size = re.fullmatch(r'sha256:([0-9a-f]{64})', file.get('digest') or ''), file.get('size')
        good = version and sha and type(size) is int and 0 < size <= LIMIT and not r['draft'] and not r['prerelease']
        return {'etag': headers.get('etag'), 'version': version[1] if good else None, 'news': plain(r['body'] or ''), 'sha': sha and sha[1], 'size': size}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Failed(OFFLINE)


def look(now):
    with alone(30):   # an update that just ended may still be writing down how it went
        clean()
        state = known()
        state.update(version=installed(), run=None, doing=None, part=None, problem=None)
        say = state.pop('say', None)
        try:
            new = release(state.get('etag'))
            if new:
                state.update(etag=new['etag'], latest=new['version'], news=new['news'])
        except Failed as why:
            if now:
                state['problem'] = f'{why}.'
        state['ready'] = state.get('latest') if state.get('latest') and newer(state['latest'], state['version']) else None
        save(state)
    print(json.dumps({**state, 'say': say}))


# ---------------------------------------------------------------- the file
def load(new, folder, step):
    """Loads the installer of this version into a new folder. step(part) hears how far it is."""
    folder.mkdir()
    for place in (folder, HERE):   # the file, and what comes out of it
        if shutil.disk_usage(place).free < 4 * new['size']:
            raise Failed(FULL)
    file, url = folder / NAME, f"{FILES}/v{new['version']}/{NAME}"
    for _ in range(5):
        with open(file, 'wb') as f:
            def sink(chunk):
                f.write(chunk)
                step(f.tell() / new['size'])
            status, headers = ask(url, HOSTS, sink, new['size'])
        if status not in (301, 302, 303, 307, 308):
            if status != 200:
                raise Failed(f'GitHub answered with error {status}')
            return file
        url = urljoin(url, headers.get('location', ''))
    raise Failed('GitHub sent us from one address to the next')


def checked(file, new):
    """The file, open so that nobody can write, move or delete it, if it is the published one"""
    if MAC:
        f = open(file, 'rb')
    else:
        create = ctypes.WinDLL('kernel32', use_last_error=True).CreateFileW
        create.restype, create.argtypes = wintypes.HANDLE, [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        handle = create(str(file), 0x80000000, 1, None, 3, 0, None)   # to read, others may only read, must exist
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        f = os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), 'rb')
    # It is started by its name: no link may lead that name to another file later. What is open can't be moved, nor can its folders.
    same = os.path.realpath(file) == str(file) and os.path.samestat(os.fstat(f.fileno()), os.stat(file))
    if not same or hashlib.file_digest(f, 'sha256').hexdigest() != new['sha'] or os.listdir(file.parent) != [file.name]:
        f.close()
        raise Failed('the file is not the one that was published')
    return f


# ---------------------------------------------------------------- Stremio
class Stremio:
    """The one that is open, and how to open it again"""
    def __init__(self, pid):
        self.pid = int(pid)
        if MAC:
            self.program = next((p for p in Path(sys.executable).parents if p.suffix == '.app'), None)
        else:
            self.k = ctypes.WinDLL('kernel32', use_last_error=True)
            self.k.OpenProcess.restype, self.k.WaitForSingleObject.argtypes = wintypes.HANDLE, [wintypes.HANDLE, wintypes.DWORD]
            self.k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
            self.handle = self.k.OpenProcess(0x00100000 | 0x1000, False, self.pid)   # to wait for it, and to see which program it is
            path, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
            self.program = Path(path.value) if self.handle and self.k.QueryFullProcessImageNameW(self.handle, 0, path, ctypes.byref(size)) else None
        if not self.program or not MAC and self.program.name.lower() != 'stremio.exe':
            raise Failed('Stremio was not found')

    def closed(self):
        if not MAC:
            return self.k.WaitForSingleObject(self.handle, 0) == 0
        try:
            os.kill(self.pid, 0)
            return False
        except OSError:
            return True

    def open(self):
        subprocess.Popen(['/usr/bin/open', self.program] if MAC else [self.program], cwd=self.program.parent, **SILENT)


def shutting_down():
    return not MAC and ctypes.windll.user32.GetSystemMetrics(0x2000) != 0


def install(file, new):
    """Windows: the installer is also the update, see what installer/setup.iss does with /UPDATE=1. It opens Stremio again itself."""
    line = f'"{file}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOCANCEL /DIR="{HERE}" /UPDATE=1 /LOG="{HERE / "update.log"}"'
    setup = subprocess.Popen(line, executable=str(file), cwd=file.parent, **SILENT)
    try:
        code = setup.wait(PATIENCE)
    except subprocess.TimeoutExpired:   # or Stremio would stay closed
        subprocess.run([Path(os.environ['SYSTEMROOT'], 'System32/taskkill.exe'), '/F', '/T', '/PID', str(setup.pid)], **SILENT)
        setup.wait(30)
        raise Failed('the installer did not finish') from None
    if code:
        raise Failed(f'the installer stopped with error {code}')
    if installed() != new['version']:
        raise Failed('the new files did not arrive')


# Mac: the whole app is swapped. Not tried on a real Mac yet: test_update.py only walks through it with stand-ins.
def mac_copy(file, new, app, run=subprocess.run):
    """Puts the new app next to the one that runs, if it is ours. Returns where."""
    import plistlib   # needs a part of Python that begin() does not copy on Windows
    disk, fresh = file.parent.parent / 'disk', app.with_name('.Stremio Custom new.app')
    disk.mkdir()
    try:
        run(['/usr/bin/hdiutil', 'attach', '-quiet', '-nobrowse', '-readonly', '-mountpoint', disk, file], check=True, **SILENT)
        try:
            inside = disk / 'Stremio Custom.app'
            ours, theirs = (plistlib.loads((a / 'Contents/Info.plist').read_bytes()) for a in (app, inside))
            if inside.is_symlink() or theirs['CFBundleIdentifier'] != ours['CFBundleIdentifier'] or theirs['CFBundleShortVersionString'] != new['version']:
                raise Failed('there is another program in the file')
            run(['/usr/bin/codesign', '--verify', '--deep', '--strict', inside], check=True, **SILENT)
            shutil.rmtree(fresh, ignore_errors=True)
            run(['/usr/bin/ditto', inside, fresh], check=True, **SILENT)
        finally:
            run(['/usr/bin/hdiutil', 'detach', '-quiet', '-force', disk], **SILENT)
    except (subprocess.CalledProcessError, ValueError, KeyError):
        shutil.rmtree(fresh, ignore_errors=True)
        raise Failed('the new app could not be put next to the old one')
    return fresh


def mac_swap(fresh, app):
    old = app.with_name('.Stremio Custom old.app')
    shutil.rmtree(old, ignore_errors=True)
    app.rename(old)
    try:
        fresh.rename(app)
    except OSError:
        old.rename(app)
        raise
    shutil.rmtree(old, ignore_errors=True)


# ---------------------------------------------------------------- the update
def begin(pid, run):
    """Goes on in a process of its own, which lives on when Stremio closes. With a copy of Python, as the installer replaces the one in the program's folder."""
    try:
        PLACE.mkdir(parents=True, exist_ok=True)
        place = Path(tempfile.mkdtemp(prefix='run-', dir=PLACE))
        shutil.copy(SCRIPT, place / 'update.py')
        python, how = sys.executable, {'start_new_session': True}
        if not MAC:
            for part in ('python.exe', 'python3*.dll', 'python3*.zip', 'vcruntime140*.dll', '_ctypes.pyd', 'libffi*.dll'):
                for file in Path(sys.executable).parent.glob(part):
                    shutil.copy(file, place)
                    if file.suffix == '.zip':   # or it would also look in a Python that the user has
                        (place / f'{file.stem}._pth').write_text(f'{file.name}\n.\n')
            python = place / 'python.exe'
            how = {'creationflags': subprocess.CREATE_BREAKAWAY_FROM_JOB | subprocess.CREATE_NO_WINDOW}
        subprocess.Popen([python, '-I', '-B', place / 'update.py', 'go', HERE, pid, run], cwd=place, **SILENT, **how)
    except OSError as why:
        save({**known(), 'run': run, 'doing': None, 'problem': f'The update did not work: {reason(why)}.'})


def reason(why):
    if isinstance(why, OSError):
        return FULL if why.errno == errno.ENOSPC or getattr(why, 'winerror', None) in (39, 112) else why.strerror or 'a file could not be written'
    return str(why)


def go(here, pid, run):
    global HERE
    HERE = Path(here)
    place, state = SCRIPT.parent, {**known(), 'run': run, 'problem': None, 'say': None}
    stremio, closed, failed, fresh, last = None, False, False, None, 0

    def step(part):
        nonlocal last
        if time.monotonic() - last > 0.5:
            last = time.monotonic()
            if stremio.closed():
                raise Gone
            save({**state, 'doing': 'loading', 'part': round(part, 3)})
    try:
        with alone(30):
            try:
                stremio, old = Stremio(pid), installed()
                step(0)
                new = release()
                if not new['version'] or not newer(new['version'], old):
                    raise Failed('there is no newer version')
                file = Path(os.path.realpath(load(new, place / 'file', step)))
                with checked(file, new):
                    if MAC:
                        fresh = mac_copy(file, new, stremio.program)
                    while not stremio.closed():   # now the page closes it, or the user does
                        if known().get('run') != run or known().get('doing') != 'ready':   # also when a second update wrote that it has to give up
                            save({**state, 'doing': 'ready'})
                        time.sleep(1)   # longer than update.lua takes to read what the second one wrote
                    if shutting_down():   # Windows closed Stremio, not the user
                        raise Gone
                    closed = True
                    mac_swap(fresh, stremio.program) if MAC else install(file, new)
                state.update(say=f"Updated to {new['version']}", ready=None)
            except Gone:
                pass
            except Exception as why:   # whatever it was: the old version has to open again
                failed = True
                state['say' if closed else 'problem'] = f'The update did not work: {reason(why)}.'
            save({**state, 'doing': None, 'part': None})
            if closed and (MAC or failed):
                stremio.open()
            if fresh:
                shutil.rmtree(fresh, ignore_errors=True)
            shutil.rmtree(place / 'file', ignore_errors=True)
    except Failed as why:
        save({**known(), 'run': run, 'doing': None, 'problem': f'The update did not work: {why}.'})
    shutil.rmtree(place, ignore_errors=True)   # all but what runs just now. The rest goes with the next look


def main(what='look', *args):
    if what == 'look':
        try:
            look('now' in args)
        except Failed as why:   # an update runs, or this is not an installed copy
            print(json.dumps({'problem': f'{why}.'}))
    elif what == 'update':
        begin(*args)
    elif what == 'go':
        go(*args)


if __name__ == '__main__':
    main(*sys.argv[1:])
