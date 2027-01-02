"""Improves whole episodes and films before they are watched, one at a time.
Usage: prepare.py add TITLE DURATION BYTES COUNT UPSCALER MOTION NOISE [this]   the COUNT episodes after this one, or with "this" from this one on
       prepare.py these JSON UPSCALER MOTION NOISE                              what was chosen on the page of a show or film, see these()
       prepare.py news | downloads | follow yes|no                              new episodes of the shows that are followed; what Stremio itself downloaded
       prepare.py early TITLE DURATION BYTES UPSCALER MOTION NOISE              only the next one, while this one plays. More once nobody uses the PC
       prepare.py watched NAME ...                                              the user has seen these. Deletes what is more than they keep
       prepare.py remove NAME ... | pause | go
       prepare.py work                                                          works on the list until it is done
TITLE, DURATION and BYTES are those of the video that is open in Stremio.
UPSCALER is janai or sharp, or one that the player adds while the video plays: none, fsrcnnx, rtx or artcnn.
MOTION is 1 (as it is), 2 or 3 (times as many pictures, RIFE) or best (twice, GMFSS). NOISE is 0, 1 (light), 2 (strong), best (SCUNet) or auto (what grain.py finds).
The list is later/list.json: later.lua shows what is ready in the player, and the settings window shows the list. It holds names and numbers, never links."""
import ctypes, errno, http.server, json, math, msvcrt, os, re, secrets, shutil, subprocess, sys, threading, time, winreg
from contextlib import contextmanager
from ctypes import wintypes
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from urllib.parse import quote
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))   # the bundled Python does not look next to the script
import find_english as versions
import songs, match_audio, grain   # in this order, because songs.py says how many processors numpy may use
from spare import end_together, spare
from titles import CATALOGUE, CURL, Failed, following, get, identify, minutes, number, parts

LATER, EXTRA = HERE / 'later', HERE / 'extra'
LIST = LATER / 'list.json'
FFMPEG, FFPROBE = EXTRA / 'ffmpeg.exe', EXTRA / 'ffprobe.exe'
# The engine inside VideoJaNai. That program itself cannot read what another one is still making, nor reuse held drawings with smooth motion.
JANAI, TORCH = [EXTRA / 'videojanai/animejanai/inference/aji_encode.exe'], [EXTRA / 'torch/python.exe', HERE / 'best.py']
MODELS = EXTRA / 'videojanai/animejanai'
# Windows gives the keys for play and pause to whatever program plays something, and nobody wants to pause this one with them.
# Without raw times it closes a part that is left out, if that is longer than half a minute, and all that follows comes too early.
PLAYER = [Path(sys.executable).with_name('mpv.com'), '--media-controls=no', '--input-media-keys=no', '--orawts']
PYTHONW = Path(sys.executable).with_name('pythonw.exe')
# They use the graphics card a lot, but are no games. shortcut: add others when they turn up
TOOLS = 'stremio', 'robloxstudio', 'blender', 'discord', 'zen', 'chrome', 'msedge', 'firefox', 'brave', 'opera'
ROOM = 20e9          # bytes that stay free on the disk
AWAY = 300           # seconds without a touch of the mouse or the keyboard after which nobody uses the PC
NEAR = 30e6          # as many bytes ahead of a download, waiting is quicker than asking for them separately
HOW = {'upscaler': ('none', 'fsrcnnx', 'rtx', 'artcnn', 'sharp', 'janai'), 'motion': ('1', '2', '3', 'best'), 'noise': ('0', '1', '2', 'best', 'auto')}
# The upscalers that work ahead, for drawings and for the rest: the size from which on they are meant, the first that fits. The player does the
# others itself, on top of the prepared picture.
HD, SMALL, LIVE = '2x_AnimeJaNai_HD_V3.1%s_Balanced_SPANF3_b8f64_unshuffle_fp16', '2x_AnimeJaNai_SD_V1beta34_Compact_1x3xHxW_dyn-HW_strong_fp16_op21_dynamo', 'liveaction-span'
BAKED = {name: [{'1280x720': HD % kind, '0x0': SMALL}, {'0x0': LIVE}] for name, kind in (('janai', ''), ('sharp', 'Sharp1'))}
MARGIN = 10          # seconds that the improved file may lag behind what the program says
QUIET = subprocess.CREATE_NO_WINDOW | subprocess.IDLE_PRIORITY_CLASS
ON_START = r'Software\Microsoft\Windows\CurrentVersion\RunOnce'
kernel, user, nt, gdi, pdh = (ctypes.WinDLL(name) for name in ('kernel32', 'user32', 'ntdll', 'gdi32', 'pdh'))
for give in (kernel.OpenProcess, kernel.CreateToolhelp32Snapshot, kernel.CreateJobObjectW, kernel.GetCurrentProcess, user.GetForegroundWindow):
    give.restype = ctypes.c_void_p


# --- the list

def parse(file, *, strict=False):
    for attempt in range(50):
        try:
            return json.loads(file.read_text('utf-8'))
        except FileNotFoundError:
            break
        except (OSError, ValueError):   # someone is writing it at this very moment
            if strict and attempt == 49:
                raise
            time.sleep(0.02)
    return {}


def finish(draft, file):
    """Gives a file its name once all of it is on the disk, because the PC may crash at any time."""
    with open(draft, 'r+b') as f:
        os.fsync(f.fileno())
    for _ in range(100):   # someone may be reading the old one at this very moment, which blocks replacing it
        try:
            return draft.replace(file)
        except PermissionError:
            time.sleep(0.02)
    return draft.replace(file)


def recover_video(file):
    previous = file.with_suffix('.previous.mkv')
    if previous.exists() and not file.exists():
        previous.rename(file)   # a crash interrupted a replacement
    return previous


def finish_video(draft, file):
    """Windows can move an open video out of the way even when replacing it is refused."""
    previous = recover_video(file)
    try:
        finish(draft, file)
    except PermissionError:
        if not file.exists():
            raise
        previous.unlink(missing_ok=True)
        file.rename(previous)
        try:
            finish(draft, file)
        except BaseException:
            if not file.exists():
                previous.rename(file)
            raise
    try:
        previous.unlink(missing_ok=True)
    except OSError:
        pass   # a player can still be using it


@contextmanager
def list_lock():
    LATER.mkdir(exist_ok=True)
    with open(LATER / 'lock', 'a+b') as lock:
        lock.seek(0)
        until = time.monotonic() + 60
        while True:
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError as error:
                if error.errno != errno.EACCES or time.monotonic() >= until:
                    raise
                time.sleep(0.05)
        yield


def read_list():
    data = parse(LIST, strict=True)
    if not data and not LIST.exists():
        return {'episodes': []}
    if not isinstance(data, dict) or not isinstance(data.get('episodes'), list) or not all(
        isinstance(e, dict) and isinstance(e.get('name'), str) and e['name'] for e in data['episodes']
    ):
        raise ValueError('the episode list could not be read')
    return data


@contextmanager
def changing():
    """The list, to change it. The worker, the settings window's calls and the player's take turns."""
    with list_lock():
        data = read_list()
        before = json.dumps(data)
        yield data
        if json.dumps(data) != before:   # what waits for hours looks every two seconds
            draft = LIST.with_suffix('.tmp')
            draft.write_text(json.dumps(data), 'utf-8')
            finish(draft, LIST)


def tell(name, **news):
    """Notes something about an episode. False if it is no longer on the list."""
    with changing() as data:
        for episode in data['episodes']:
            if episode['name'] == name:
                episode.update(news)
                return True
    return False


def tell_worker(name, **news):
    while True:
        try:
            return tell(name, **news)
        except (OSError, ValueError):
            time.sleep(2)


def possible(how, drawn, early=False):
    """The choices, as far as they go together with this video."""
    if len(how) != 3 or any(way not in ways for way, ways in zip(how, HOW.values())):   # a window from before an update asks differently
        raise Failed('close this window and open it again, because it was updated')
    # What takes an hour is never done in time for the next episode, and was made for drawings.
    how = ['2' if way == 'best' and (early or not drawn) else way for way in how]
    if not drawn and how[0] == 'janai':
        how = ['sharp', *how[1:]]
    if how[0] not in BAKED and how[1:] == ['1', '0']:
        raise Failed('these choices already work while you watch')
    if not versions.ADDON.exists():
        raise Failed('insert the link of your addon first')
    return how


def enlist(entries, how, early=False):
    """Puts episodes on the list, or keeps them there if they are made that way already."""
    with changing() as data:
        for entry in entries:
            entry = {'early': early, 'away': False, 'state': 'waiting', 'text': 'Waiting'} | entry | dict(zip(HOW, how))
            old = next((e for e in data['episodes'] if e['name'] == entry['name']), None)
            if old and (early or old['state'] == 'working' or old['state'] == 'ready' and [old[key] for key in HOW] == how):
                old |= {'early': old['early'] and early, 'away': old.get('away', False) and entry['away']}
                if old.pop('watched', None):   # it is about to be seen again
                    old['finished'] = time.time()
            else:
                data['episodes'] = [e for e in data['episodes'] if e is not old] + [entry]


def named(asked, video):
    """An entry for the list, from what Stremio's page knows: {"show", "drawn", "length"} and {"id", "season", "episode", "called"}."""
    entry = {'name': re.sub(r'[^\w.-]', '-', video['id']), 'id': video['id'], 'show': asked['show'], 'drawn': bool(asked.get('drawn')), 'length': asked.get('length') or (1440 if asked.get('drawn') else 2700)}
    return entry | ({'season': int(video['season']), 'episode': int(video['episode']), 'called': video.get('called') or ''} if video.get('season') is not None else {})


def these(asked, *how):
    """{"show": "My Show", "drawn": true, "length": 1440, "videos": [{"id": "tt1:1:2", "season": 1, "episode": 2, "called": "Two"}]}"""
    enlist([named(asked, video) for video in asked['videos']], possible(how, asked.get('drawn')))


def mix(drawn):
    """What the user chose for episodes to watch later."""
    how = (parse(HERE / 'settings.json').get('later') or {}).get('drawn' if drawn else 'live') or {}
    return [str(how.get(key)) for key in HOW]


def stored():
    """What Stremio itself downloaded, or is downloading: {episode: {"state", "file", "total", "id", "package"}}. Its server writes that down, with links, so nothing of it is shown."""
    home, found = Path(os.environ.get('APP_PATH') or Path(os.environ['APPDATA'], 'stremio/stremio-server')), {}
    for d in parse(home / 'downManager.json').values():
        about = d.get('package') or {}
        id_ = ((about.get('streamRequest') or {}).get('path') or {}).get('id')
        file = home / 'downloads' / (d.get('fileName') or '-')
        if id_ and (found.get(id_) or {}).get('state') != 'finished':
            state = d.get('status') if d.get('status') != 'finished' or file.is_file() else 'gone'
            found[id_] = {'state': state, 'file': file, 'total': d.get('total'), 'id': d.get('id'), 'package': about}
    return found


def downloads():
    """Improves what Stremio's own button downloaded, without downloading it again. Each download once: whoever removes it from the list does not want it."""
    if parse(HERE / 'settings.json').get('stored') is False:
        return
    with changing() as data:
        done = data.setdefault('stored', [])
        known = {e['id'] for e in data['episodes']}
    for id_, d in stored().items():
        about, video = d['package'].get('meta') or {}, d['package'].get('video') or {}
        if d['id'] in done or d['state'] not in ('running', 'finished') or about.get('type') not in ('movie', 'series') or not about.get('name'):
            continue
        drawn = any(link.get('category') == 'Genres' and link.get('name') in ('Animation', 'Anime') for link in about.get('links') or [])
        try:
            if id_ not in known and improvable(versions.described(d['package'].get('stream') or {})):
                enlist([named({'show': about['name'], 'drawn': drawn, 'length': minutes(about.get('runtime')) * 60}, {'called': video.get('title')} | video | {'id': id_})], possible(mix(drawn), drawn))
        except Failed:   # all of that works while they watch
            pass
        with changing() as data:
            data['stored'] = [*data['stored'], d['id']][-500:]


def every_night(wanted):
    """Windows looks for new episodes every three hours, also when Stremio is closed."""
    task = 'Stremio Video new episodes'
    order = ['/Create', '/F', '/SC', 'HOURLY', '/MO', '3', '/TN', task, '/TR', f'"{PYTHONW}" "{HERE / "prepare.py"}" news'] if wanted else ['/Delete', '/F', '/TN', task]
    subprocess.run([Path(os.environ['SYSTEMROOT'], 'System32/schtasks.exe'), *order], creationflags=QUIET, capture_output=True)


def news():
    """New episodes of the shows that are followed, as soon as there is a version that can be improved. They are made while nobody uses the PC."""
    for of, show in (parse(HERE / 'settings.json').get('follow') or {}).items():
        try:
            videos, now = get(f'{CATALOGUE}/meta/series/{quote(of, safe="")}.json')['meta'].get('videos') or [], datetime.now(timezone.utc).isoformat()
            with changing() as data:
                known = {e['id'] for e in data['episodes']} | set(data.setdefault('news', []))
            for v in videos:
                if number(v)[0] and show.get('since', now) < (v.get('released') or '9') <= now and v['id'] not in known:
                    entry = named(show, {'id': v['id'], 'season': number(v)[0], 'episode': number(v)[1], 'called': v.get('name') or v.get('title')})
                    if choose(offers(v['id']), entry['length']):   # or it is not there yet: the next time
                        enlist([entry | {'away': True}], possible(mix(show.get('drawn')), show.get('drawn')))
                        with changing() as data:   # once: whoever removes it does not want it again
                            data['news'] = [*data['news'], v['id']][-500:]
        except (Failed, KeyError, TypeError):
            pass


def add(title, duration, bytes_, count, *how, this=False, early=False):
    kind, id_, meta = identify(title, duration)
    drawn = 'Animation' in (meta.get('genres') or meta.get('genre') or [])
    how = possible(how, drawn, early)
    new = [id_] if this or kind == 'movie' else []
    while len(new) < count and kind == 'series':
        try:
            new.append(following(meta, new[-1] if new else id_)[0])
        except Failed:   # that was the last one
            break
    if not new:
        raise Failed('there is no next episode yet')
    videos = {v['id']: v for v in meta.get('videos') or []}
    about = {'show': title.rpartition(' (')[0].partition(' - ')[0] if kind == 'series' else title, 'drawn': drawn, 'length': duration}
    entries = []
    for i in new:
        season = dict(zip(('season', 'episode'), i.split(':')[1:])) | {'called': videos[i].get('name') or videos[i].get('title')} if kind == 'series' else {}
        entries.append(named(about, {'id': i} | season) | {'away': early and i != new[0]})
    enlist(entries, how, early)


# --- one episode

def offers(id_):
    """All versions that the user's add-on has."""
    try:
        base = versions.ADDON.read_text('utf-8').strip().partition('/manifest.json')[0]
        return get(f'{base}/stream/{"series" if ":" in id_ else "movie"}/{quote(id_, safe="")}.json').get('streams') or []
    except OSError:
        raise Failed('insert the link of your addon first')
    except Failed:
        raise Failed('your addon did not answer')


def improvable(text):
    """Is it in normal 1080p or less? 4K and HDR cannot be improved this way."""
    return not versions.CINEMA.search(text) and not re.search(r'2160p|\b(4k|uhd|hdr\d*\+?|dv|dovi)\b|dolby.?vision', text, re.I)


def choose(streams, duration):
    """The versions worth starting from, in the order of the add-on, which has the best ones first: those in 1080p, then smaller ones. [(link, bytes)]"""
    said = sorted(filter(None, (versions.seconds(versions.described(s)) for s in streams)))
    duration, ranked = said[len(said) // 2] if said else duration, []
    for place, s in enumerate(streams):
        text, url = versions.described(s), s.get('url') or ''
        length, bytes_ = versions.seconds(text), (s.get('behaviorHints') or {}).get('videoSize') or versions.size(text)
        # Never a torrent: that would share it with strangers.
        if not re.match('https?://', url) or versions.TORRENT.match(url) or versions.NOT_READY.search(s.get('name') or '') or not improvable(text) or length and abs(length - duration) > 60:
            continue
        rate = bytes_ / duration
        if 0 < rate < 7e6:   # more is the size of a whole season
            ranked.append(('1080' not in text, place, url, bytes_))
    return [link[2:] for link in sorted(ranked)]


def inside(file):
    try:
        out = subprocess.run([FFPROBE, '-v', 'quiet', '-show_entries', 'stream=index,codec_type,width,height,avg_frame_rate,r_frame_rate,color_transfer:format=duration,start_time', '-of', 'json', file],
                             capture_output=True, creationflags=QUIET, timeout=90).stdout
        info = json.loads(out)
        picture = next(s for s in info['streams'] if s['codec_type'] == 'video')
        fps, finest = (float(Fraction(picture[key])) for key in ('avg_frame_rate', 'r_frame_rate'))
        return {'duration': float(info['format']['duration']), 'zero': float(info['format'].get('start_time') or 0), 'fps': fps, 'steady': abs(finest / fps - 1) < 0.001, 'sound': next((s['index'] for s in info['streams'] if s['codec_type'] == 'audio'), None),
                'shape': (picture['width'], picture['height']), 'fits': picture['width'] <= 1920 and picture['height'] <= 1088 and picture.get('color_transfer') not in ('smpte2084', 'arib-std-b67')}
    except (ValueError, KeyError, StopIteration, ZeroDivisionError, subprocess.TimeoutExpired):
        return None


class Broken(Exception):
    """The download ended too early."""


def loading(url, *options):
    """Windows' own curl, see titles.py. The link goes in through stdin, so that a key in it does not show in the list of processes."""
    job = subprocess.Popen([CURL, '-sfL', '--ssl-revoke-best-effort', '--connect-timeout', '20', *options, '-K', '-'],
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=QUIET)
    try:
        with job.stdin:
            job.stdin.write(f'url = {json.dumps(url)}'.encode())
    except BaseException:
        job.kill()
        job.wait()
        job.stdout.close()
        raise
    return job


class Arriving(threading.Thread):
    """A file while it is downloaded. At its address it can be read as if all of it were there: programs wait there for what comes next, and what is still
    far off, such as the sound of the ending, comes straight from the source. So the work starts with the first seconds of an episode."""

    def __init__(self, url, file, total=None):   # without a link, all of it is there already
        super().__init__(daemon=True)
        self.url, self.file, self.total, self.job, self.whole, self.ended = url, file, total, None, url is None, url is None
        self.place = url   # where the link leads to
        self.closed, self.ranges, self.lock = threading.Event(), set(), threading.Lock()
        outer, word = self, '/' + secrets.token_hex(8)   # which no other program can guess

        class Door(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.give(self) if self.path == word else self.send_error(404)

            def log_message(self, *_):
                pass
        self.door = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Door)
        self.address = f'http://127.0.0.1:{self.door.server_port}{word}'
        threading.Thread(target=self.door.serve_forever, daemon=True).start()
        self.start()

    def there(self):
        return self.file.stat().st_size if self.file.exists() else 0

    def run(self):
        """Downloads it, and goes on where that was when the connection breaks."""
        try:
            self.download()
        except OSError:
            pass
        finally:
            if self.job:
                if self.job.poll() is None:
                    self.job.kill()
                self.job.wait()
                self.job.stdout.close()
            self.ended = True

    def download(self):
        for _ in range(5):
            if self.ended:
                return
            room = ['--limit-rate', '40M'] if watching() else []   # for a video that plays
            self.job, head = loading(self.url, *room, '-C', '-', '--speed-limit', '1000', '--speed-time', '60', '-D', '-', '-o', self.file), b''
            if self.ended:   # closed at this very moment
                self.job.kill()
            for line in self.job.stdout:
                head += line
                if not line.strip():   # the end of an answer: one says where the link leads to, and the last one how large the file is
                    said = lambda what: re.search(what, head, re.I | re.M)
                    leads, size = said(rb'^location: *(https?://\S+)'), said(rb'^content-range:.*/(\d+)') or said(rb'^content-length: *(\d+)')
                    if leads:
                        self.place = leads[1].decode()
                    elif size:
                        self.total = int(size[1])
                    head = b''
            code = self.job.wait()
            self.job.stdout.close()
            if code == 0:
                self.total, self.whole = self.there(), True
            if code in (0, 22, 33, 36):   # done, refused, or not the file it was
                break
            self.closed.wait(5)

    def give(self, asked):
        """Answers a program that reads from the address."""
        at = int((re.match(r'bytes=(\d+)-', asked.headers.get('Range') or '') or (0, 0))[1])
        while not self.ended and not (self.total and self.there()):
            time.sleep(0.05)
        if at >= (self.total or 0):
            return asked.send_error(416)
        asked.send_response(206)
        asked.send_header('Content-Range', f'bytes {at}-{self.total - 1}/{self.total}')
        asked.send_header('Content-Length', str(self.total - at))
        asked.end_headers()
        try:
            if at > self.there() + NEAR:
                with self.lock:
                    if self.closed.is_set():
                        return
                    far = loading(self.place, '-C', str(at), '--speed-limit', '1000', '--speed-time', '60')
                    self.ranges.add(far)
                try:
                    return shutil.copyfileobj(far.stdout, asked.wfile)
                finally:
                    far.kill()
                    far.wait()
                    far.stdout.close()
                    with self.lock:
                        self.ranges.discard(far)
            with open(self.file, 'rb', buffering=0) as file:
                file.seek(at)
                while at < self.total:
                    last, piece = self.ended, file.read(1 << 18)
                    asked.wfile.write(piece)
                    at += len(piece)
                    if not piece:
                        if last:
                            return   # it broke off, which the program that reads it does not notice: improve() looks
                        time.sleep(0.1)
        except OSError:   # the program has read enough
            pass

    def close(self):
        if self.closed.is_set():
            return
        self.ended = True
        self.closed.set()
        with self.lock:
            for far in self.ranges:
                far.kill()
        if self.job:
            self.job.kill()
        self.join()
        self.door.shutdown()
        self.door.server_close()


def solid(file):
    """The size of what was downloaded before, without what a crash of the PC left empty at its end."""
    if not file.exists():
        return 0
    with open(file, 'r+b') as f:
        end, full = f.seek(0, 2), 0
        while end and not full:
            at = max(0, end - (1 << 20))
            f.seek(at)
            full = len(f.read(end - at).rstrip(b'\0'))
            end = at + full
        f.truncate(end)
    return end


def delete(file):
    for _ in range(100):   # a program that was just ended may still hold it
        try:
            return file.unlink(missing_ok=True)
        except PermissionError:
            time.sleep(0.02)


def arrive(episode, file):
    """Starts to download the best version that works, or goes on with that. Returns it, and what is inside."""
    name, kept, unfit = episode['name'], stored().get(episode['id']) or {}, False
    if kept.get('state') == 'finished':   # all of it is on this PC already
        source = Arriving(None, kept['file'], kept['file'].stat().st_size)
        try:
            video = inside(source.address)
            if video and video['fits']:
                if episode.get('bytes') != source.total:
                    new = {'bytes': source.total, 'total': source.total, 'gaps': None}
                    episode |= new
                    for old in (file, LATER / f'{name}.flac', LATER / f'{name}-picture.mkv'):
                        delete(old)
                    tell(name, **new)
                return source, video
        except BaseException:
            source.close()
            raise
        source.close()
    have = solid(file)
    if have and have == episode.get('total'):
        links = [(None, episode['bytes'])]
    else:   # the add-on is asked each time, because links stop working after a while
        links = choose(offers(episode['id']), episode['length'])
        links.sort(key=lambda link: link[1] != episode.get('bytes'))   # what was begun already comes first
    for url, bytes_ in links[:4]:
        if bytes_ != episode.get('bytes'):
            new = {'bytes': bytes_, 'total': None, 'gaps': None}
            episode |= new
            for old in (file, LATER / f'{name}.flac'):
                delete(old)
            tell(name, **new)
        source = Arriving(url, file, episode.get('total'))
        try:
            video = inside(source.address)
            if video and video['fits'] and video['duration'] > episode['length'] / 2:   # a clip that only says what went wrong is shorter
                episode['total'] = source.total
                tell(name, total=source.total)
                return source, video
        except BaseException:
            source.close()
            raise
        unfit = unfit or bool(video) and not video['fits']
        source.close()
        delete(file)
        episode['bytes'] = None
    raise Failed('this version cannot be improved' if unfit else 'no version could be downloaded' if links else 'your addon has no fitting 1080p version')


def breaks(episode, source, video):
    """What the player will skip of the opening and the ending. That needs no improving."""
    settings = parse(HERE / 'settings.json')
    kinds = [kind for kind in ('intro', 'ending') if settings.get(f'skip_{kind}', settings.get('skip')) is not False]
    if video['sound'] is None or 'season' not in episode:
        return []
    match_audio.FFMPEG = str(FFMPEG)
    title = f"{episode['show']} - {episode['called']} ({episode['season']}x{episode['episode']:02})"
    # One byte, because listening costs nothing here.
    asked = source, video['sound'], video['duration'], 1, title, json.dumps(parts(episode['id'], title, video['duration'], episode['drawn']))
    times = []
    for kind in kinds:
        found = songs.main('find', kind, *asked)
        if 'new' in found:
            found |= songs.main('learn', kind, *asked)
        times += found.get(kind, [])
    return sorted(times)


def borders(source, gaps):
    """The parts that can be left out there, from key frame to key frame, and when the picture begins."""
    near = 15   # seconds within which a key frame comes
    spans = ['%+#50', *(f'{at:.3f}%{at + near:.3f}' for start, end in gaps for at in (start, max(start, end - near)))]
    try:
        out = subprocess.run([FFPROBE, '-v', 'quiet', '-select_streams', 'v:0', '-read_intervals', ','.join(spans), '-show_entries', 'packet=pts_time,flags', '-of', 'csv=p=0', source],
                             capture_output=True, text=True, creationflags=QUIET, timeout=180).stdout
    except subprocess.TimeoutExpired:
        raise Broken from None
    times = sorted((float(at), kind) for at, _, kind in (line.partition(',') for line in out.splitlines()) if at not in ('', 'N/A'))
    keys, left_out = [at for at, kind in times if 'K' in kind], []
    for start, end in gaps:
        within = [k for k in keys if start <= k <= end]
        if len(within) > 1 and within[-1] - within[0] > 10:
            left_out.append((within[0], within[-1]))
    return left_out, times[0][0]


def listen(source, track, file):
    """Keeps the sound, to line the picture up with other versions."""
    draft = file.with_suffix('.tmp')
    try:
        with subprocess.Popen([FFMPEG, '-v', 'error', '-y', '-i', source.address, '-map', f'0:{track}', '-af', 'aresample=async=1:first_pts=0', '-ac', '2', '-ar', '8000', '-sample_fmt', 's16',
                               '-f', 'flac', draft], stdin=subprocess.DEVNULL, creationflags=QUIET) as job:
            deadline = None
            while not source.closed.is_set() and not (source.ended and not source.whole):
                if source.whole and deadline is None:
                    deadline = time.monotonic() + 180
                if deadline is not None and time.monotonic() >= deadline:
                    break
                try:
                    if job.wait(1) == 0:
                        while not source.ended and not source.closed.is_set():
                            source.join(1)
                        if source.whole and not source.closed.is_set():
                            finish(draft, file)
                    break
                except subprocess.TimeoutExpired:
                    pass
            if job.poll() is None:
                job.kill()
    except OSError:
        pass   # the picture can still be prepared without this extra copy of the sound
    finally:
        delete(draft)


def reached(seconds, gaps):
    """The time in the episode, after so many seconds of picture."""
    for start, end in gaps:
        if seconds >= start:
            seconds += end - start
    return seconds


def in_time(file, gaps, duration):
    """Are its pictures where they belong: nothing after the end, and nothing where a part is left out, but for one that smooth motion puts in its middle?"""
    try:
        out = subprocess.run([FFPROBE, '-v', 'quiet', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time', '-of', 'csv=p=0', file],
                             capture_output=True, text=True, creationflags=QUIET, timeout=180).stdout
    except subprocess.TimeoutExpired:
        raise Failed('checking the finished picture took too long') from None
    times = [float(at) for at in out.replace(',', ' ').split() if at != 'N/A']
    last = max(times, default=0)
    return duration * 0.95 < last < duration + 1 and all(last > b - 0.1 and sum(a + 1 < t < b - 1 for t in times) < 3 for a, b in gaps)


def settings(models, times, drawn):
    """The engine's settings file: the models with the size from which on they are meant, and how many times as many pictures."""
    lines = ['[global]', 'config_version=2', 'logging=yes', 'backend=CUDA', '[slot_1]', 'profile_name=encode']
    for n, (size, model) in enumerate((models or {'0x0': None}).items(), 1):
        rows = {'min_resolution': size, 'max_resolution': '0x0', 'min_fps': 0, 'max_fps': 0}
        if model:
            rows |= {'model_1_resize_height_before_upscale': 0, 'model_1_resize_factor_before_upscale': 100, 'model_1_name': model}
        rows |= {'rife': 'yes' if times > 1 else 'no', 'rife_model': 426 if drawn else 418, 'rife_factor_numerator': times, 'rife_factor_denominator': 1,
                 'rife_scene_detect_threshold': 0.15, 'rife_ensemble': 'no', 'rife_before_upscale': 'yes'}
        lines += [f'chain_{n}_{key}={value}' for key, value in rows.items()]
    return '\n'.join(lines) + '\n'


def cleaning(noise, once, fps, gaps):
    """The player's filters that remove noise. With once, a drawing that is shown for several pictures is cleaned once, and then shown as long as before."""
    vpy = (HERE / 'enhance.vpy').as_posix()
    script = lambda data, ahead, together: f'vapoursynth=file=%{len(vpy.encode())}%{vpy}:buffered-frames={ahead}:concurrent-frames={together}:user-data="{data}"'
    # It looks 19 pictures ahead, so the last one is there so many times more. With 10 bits, soft transitions do not turn into stripes.
    ahead, remove = 'format=yuv420p10,tpad=stop=19:stop_mode=clone', script(f'noise={noise}', 8, 8)
    if not once:
        return f'lavfi=[{ahead}],{remove}'
    # The player starts a filter anew whenever the time between two pictures changes, unless nothing says how long that is.
    timeless = 'lavfi=[setpts=PTS:strip_fps=1]'
    left_out = ''.join(f'*not(between(t,{a + 0.5 / fps:.3f},{b - 0.5 / fps:.3f}))' for a, b in gaps)
    return ','.join(['lavfi=[tpad=stop=4:stop_mode=clone]', script('once=1', 16, 1), timeless, f"lavfi=[select='isnan(prev_selected_t)+gt(t,prev_selected_t)',{ahead}]",
                     remove, timeless, f"lavfi=[fps={Fraction(fps).limit_denominator(1001)}:eof_action=pass,select='1{left_out}']"])


def make(episode):
    """Improves an episode while it is downloaded."""
    name = episode['name']
    recover_video(LATER / f'{name}.mkv')
    file, picture, sound = (LATER / f'{name}{end}' for end in ('-source.part', '-picture.mkv', '.flac'))
    for _ in range(3):
        source, listening = None, None
        try:
            if episode.get('gaps') is None or not picture.exists():
                delete(picture)
                source, video = arrive(episode, file)
                if video['sound'] is not None and not sound.exists():
                    listening = threading.Thread(target=listen, args=(source, video['sound'], sound), daemon=True)
                    listening.start()
                if episode.get('gaps') is None:
                    tell(name, text='Looking for the opening and the ending')
                    gaps, first = borders(source.address, breaks(episode, source.address, video))
                    # In the improved file, the first picture is at zero. Its sound can begin earlier, so all times on the list are counted from there.
                    start = first - video['zero']
                    news = {'gaps': [(round(a - first, 3), round(b - first, 3)) for a, b in gaps], 'start': round(start, 3), 'duration': round(video['duration'] - start, 3),
                            'fps': video['fps'], 'steady': video['steady'], 'first': first, 'shape': video['shape']}
                    episode |= news
                    tell(name, **news)
            improve(episode, source)
            if listening:
                listening.join()
        except Broken:
            continue
        finally:
            if source:
                source.close()
            if listening:
                listening.join()
        return
    raise Failed('no version could be downloaded')


def improve(episode, source):
    name, drawn = episode['name'], episode['drawn']
    gaps, duration, fps = episode['gaps'], episode['duration'], episode['fps']
    if episode['noise'] == 'auto':
        tell(name, text='Looking for noise')
        whole = LATER / f'{name}-picture.mkv'
        episode['noise'] = str(grain.level(grain.grain(FFMPEG, source.address if source else whole, duration, tuple(episode.get('shape') or (1920, 1080)))))
        tell(name, noise=episode['noise'])
    upscaler, motion, noise = (episode[key] for key in HOW)
    picture, clean, better, target = (LATER / f'{name}{end}.mkv' for end in ('-picture', f'-clean{noise}', f'-{motion}{noise}', ''))
    seconds, times = duration - sum(b - a for a, b in gaps), {'1': 1, '3': 3}.get(motion, 2) if fps <= 30.1 else 1

    def run(steps, text, pattern, total, result, watch=False):
        """Runs programs that hand their work on to the next one. The last one writes how far it is: the last number that fits the pattern, out of the
        total. Without a pattern, it is as far as the download. With watch, the result can be watched before it is complete."""
        log = LATER / f'{name}.log'
        jobs, last = [], None
        try:
            with open(log, 'w') as out:
                for step in steps:
                    jobs.append(subprocess.Popen([str(c) for c in step], stdin=last or subprocess.DEVNULL, stdout=out if step is steps[-1] else subprocess.PIPE, stderr=out, creationflags=QUIET))
                    if last is not None:
                        last.close()   # only the next program holds it now, so each one ends when the one after it does
                    last = jobs[-1].stdout
        except BaseException:
            if last is not None:
                last.close()
            end_jobs(jobs)
            raise

        def part():
            if not pattern:
                return min(1, source.there() / source.total) if source.total else 0
            said = re.findall(pattern, log.read_text('utf-8', 'replace')[-4000:])
            return min(1, float(said[-1]) / total) if said else 0
        code = follow(episode, jobs, text, part, watch and (lambda p: {'file': result.name, 'done': round(max(0, reached(p * seconds, gaps) - MARGIN), 1)}), source)
        if source and code == 0:
            source.join(60)   # its last bytes hold no picture
        if source and source.ended and not source.whole:
            raise Broken
        made = inside(result)
        # The player goes on without a filter that fails, so that has to be looked up.
        failed = code != 0 or source and not source.whole or not made or 'Disabling filter' in log.read_text('utf-8', 'replace')
        if failed or not in_time(result, gaps, duration):
            if failed or not gaps:
                raise Failed(f'{text.lower()} did not work')
            episode['gaps'] = []   # once more, with nothing left out
            tell(name, gaps=[])
            for left in (picture, clean, better):
                shutil.rmtree(left) if left.is_dir() else delete(left)
            raise Broken

    begun, steps, slow = picture, [], ['noise'] * (noise == 'best') + ['smooth'] * (motion == 'best' and times > 1)
    if not picture.exists():
        # Not the first key frame of a part that is left out, because the pictures just before it may need it.
        drop = '+'.join(f"between(pts*tb,{a + episode['first'] + 0.002:.3f},{b + episode['first'] - 0.002:.3f})" for a, b in gaps)
        cut = [FFMPEG, '-v', 'error', '-y', '-copyts', '-i', source.address, '-map', '0:v:0', '-c', 'copy', *(['-bsf:v', f"noise=drop='{drop}'"] if drop else []), '-f', 'matroska']
        if slow:   # this goes on where it was after a restart, so it needs all of the picture in a file
            draft = picture.with_suffix('.tmp')
            run([[*cut, draft]], 'Downloading', None, None, draft)
            finish(draft, picture)
            if source.file.parent == LATER:   # not what Stremio keeps
                delete(source.file)   # that of a film can be 25 GB
        else:
            begun, steps = 'pipe:0', [[*cut, 'pipe:1']]
    if noise in ('1', '2') and not (slow and better.exists()):
        draft = clean.with_suffix('.tmp')
        clear = [*PLAYER, '--no-config', '--no-audio', '--no-sub', '--term-status-msg=AT ${=time-pos}\\n', f"--vf={cleaning(noise, drawn and episode.get('steady'), fps, gaps)}",
                 '--ovc=hevc_nvenc', '--ovcopts=preset=p4,tune=hq,rc=constqp,qp=12', '--of=matroska', '-' if steps else picture]
        if not slow:   # hands each picture over as soon as it is clean
            begun, steps = 'pipe:0', [*steps, [*clear, '--o=-']]
        else:
            begun = clean
            if not clean.exists():
                run([[*clear, f'--o={draft}']], 'Removing noise', r'AT ([\d.]+)', duration, draft)
                finish(draft, clean)
    if slow:
        if not better.exists():
            run([[*TORCH, begun, better, *slow]], 'Making it smooth' if 'smooth' in slow else 'Removing noise', r'AT ([\d.]+)', duration, better)
        begun = better
    partly, engine = LATER / f'{name}-partly.mkv', LATER / f'{name}-engine.conf'
    engine.write_text(settings(BAKED[upscaler][not drawn] if upscaler in BAKED else None, 1 if motion == 'best' else times, drawn))
    # Both encoders of the graphics card share each picture, which is twice as fast in 4K. A key frame every two seconds, for quick jumps. What the
    # player still has to enlarge is kept finer. With a limit, or the grain of a film would fill the disk.
    quality = f'-preset p4 -tune hq -split_encode_mode 2 -rc vbr -cq {27 if upscaler in BAKED else 22} -b:v 0 -maxrate 50M -bufsize 100M -g {round(fps * times * 2)}'
    run([*steps, [*JANAI, '--input', begun, '--output', partly, '--conf', engine, '--slot', 1, '--model-dir', MODELS / 'onnx', '--rife-model-dir', MODELS / 'rife', '--backend', 'cuda',
                  '--overwrite', '--on-damage', 'continue', *(['--reuse-held-frames-rife'] if drawn else []), '--vcodec', 'hevc_nvenc', '--vquality', quality, '--pix-fmt', 'yuv420p10',
                  '--progress', 'line']], 'Improving', r'phase=encode frame=(\d+)', seconds * fps * times, partly, watch=True)
    finish_video(partly, target)
    tell_worker(name, state='ready', text='Ready', part=1, file=target.name, done=duration, size=target.stat().st_size, finished=time.time())


def clear_work(name):
    """Only intermediate files, whose names cannot include another episode's finished video."""
    with list_lock():
        episodes = read_list()['episodes']
        videos = {f"{e['name']}.mkv" for e in episodes}
        for left in LATER.glob(f'{name}-*'):
            if left.name in videos or not re.fullmatch(r'-(source\.part|engine\.conf|(picture|partly|clean[12]|([123]|best)([012]|best))\.(mkv(\.parts)?|tmp))', left.name[len(name):]):
                continue
            try:
                shutil.rmtree(left) if left.is_dir() else delete(left)
            except OSError:
                pass   # it can still be open in the player
    delete(LATER / f'{name}.tmp')


# --- while it works

class Entry(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('usage', wintypes.DWORD), ('pid', wintypes.DWORD), ('heap', ctypes.c_size_t), ('module', wintypes.DWORD), ('threads', wintypes.DWORD),
                ('parent', wintypes.DWORD), ('priority', wintypes.LONG), ('flags', wintypes.DWORD), ('name', wintypes.WCHAR * 260)]


def family(pid):
    """A process and the ones it started."""
    snapshot, entry, parents = ctypes.c_void_p(kernel.CreateToolhelp32Snapshot(2, 0)), Entry(), []
    entry.size = ctypes.sizeof(entry)
    more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
    while more:
        parents.append((entry.pid, entry.parent))
        more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    kernel.CloseHandle(snapshot)
    found = [pid]
    for one in found:
        found += [child for child, parent in parents if parent == one and child not in found]
    return found


ACTIONS = {'stop': lambda h: nt.NtSuspendProcess(h), 'go': lambda h: nt.NtResumeProcess(h), 'end': lambda h: kernel.TerminateProcess(h, 1),
           # Other programs may use the graphics card first. The shyest level costs a quarter of the speed, even when nothing else needs the card.
           'shy': lambda h: gdi.D3DKMTSetProcessSchedulingPriorityClass(h, 0), 'polite': lambda h: gdi.D3DKMTSetProcessSchedulingPriorityClass(h, 1)}


def each(pids, action):
    for pid in pids:
        handle = ctypes.c_void_p(kernel.OpenProcess(0x0A01, False, pid))   # to end it, to suspend it and to set how urgent it is
        if handle:
            ACTIONS[action](handle)
            kernel.CloseHandle(handle)


def in_front():
    """The number and the name of the program whose window is in front."""
    pid, name, size = wintypes.DWORD(), ctypes.create_unicode_buffer(1000), wintypes.DWORD(1000)
    user.GetWindowThreadProcessId(ctypes.c_void_p(user.GetForegroundWindow()), ctypes.byref(pid))
    handle = ctypes.c_void_p(kernel.OpenProcess(0x1000, False, pid))
    if handle:
        kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size))
        kernel.CloseHandle(handle)
    return pid.value, Path(name.value).stem


def watching():
    """What plays in Stremio right now. video.lua writes it every 2 seconds."""
    status = HERE / 'status.json'
    try:
        return time.time() - status.stat().st_mtime < 6 and parse(status).get('playing') or {}
    except OSError:
        return {}


def plays(episode, title):
    """Is it the one that is open in Stremio?"""
    said = re.fullmatch(r'(.*?) - .* \((\d+)x(\d+)\)', title or '')
    return (episode['show'], episode.get('season'), episode.get('episode')) == ((said[1], int(said[2]), int(said[3])) if said else (title, None, None))


def unused():
    """Seconds since someone last touched the mouse or the keyboard."""
    last = (wintypes.DWORD * 2)(8)   # its own size, and the time
    user.GetLastInputInfo(last)
    return (kernel.GetTickCount() - last[1]) % 2**32 / 1000


class Share(ctypes.Structure):
    _fields_ = [('name', wintypes.LPWSTR), ('status', wintypes.DWORD), ('percent', ctypes.c_double)]


class Turns:
    """Whose turn it is. Next to a video that is improved live only that one itself and the early next episode may be made, if it does not take that long,
    and only as long as the video plays without a hitch."""
    video, drops, strikes, rest = None, 0, 0, 0
    front, looked, load, query, counter = None, 0, 0, ctypes.c_void_p(), ctypes.c_void_p()
    shy = True   # is there a video or another program next to it that has to stay smooth?

    def why_wait(self, episode):
        if parse(LIST).get('paused'):
            return 'Paused'
        video = watching()
        if episode.get('away') and (unused() < AWAY or video and not video.get('paused')):
            return 'Waiting until nobody uses the PC'
        if video.get('short'):   # its buffer runs low, and a download would slow it down
            return 'Waiting for the video that plays to load'
        if video.get('live') and not video.get('paused'):
            drops = video.get('drops', 0)
            if video.get('title') != self.video:
                self.video, self.drops, self.strikes, self.rest = video.get('title'), drops, 0, 0
            if drops > self.drops + 5 and time.time() > self.rest:
                self.strikes, self.rest = self.strikes + 1, time.time() + 60
            self.drops = drops
            beside = episode['early'] or plays(episode, video.get('title')) and 'best' not in (episode['motion'], episode['noise'])
            if not beside or self.strikes > 2 or time.time() < self.rest:
                return 'Waiting until nothing is being improved live'
        pid, name = in_front()
        busy = self.needs_the_card(pid)
        if busy and not any(tool in name.lower() for tool in TOOLS):
            return f'Waiting while {name or "another program"} needs the graphics card'
        self.shy = busy or bool(video) and not video.get('paused')
        if shutil.disk_usage(LATER).free < ROOM:
            return 'Waiting for 20 GB of free space on the disk'

    def needs_the_card(self, pid):
        """Does the program in front fill the screen, or use the graphics card like a game does? Windows does not count a game in a window as the first."""
        state = ctypes.c_int()
        ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
        if pid != self.front:
            pdh.PdhCloseQuery(self.query)
            pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.query))
            pdh.PdhAddEnglishCounterW(self.query, f'\\GPU Engine(pid_{pid}_*_engtype_3D)\\Utilization Percentage', 0, ctypes.byref(self.counter))
            self.front, self.looked, self.load = pid, 0, 0
        if time.time() - self.looked >= 5:   # always what it used since the last look
            self.looked, size, count = time.time(), wintypes.DWORD(), wintypes.DWORD()
            pdh.PdhCollectQueryData(self.query)
            pdh.PdhGetFormattedCounterArrayW(self.counter, 0x200, ctypes.byref(size), ctypes.byref(count), None)   # says how much room it needs
            shares = (Share * (size.value // ctypes.sizeof(Share) + 1))()
            pdh.PdhGetFormattedCounterArrayW(self.counter, 0x200, ctypes.byref(size), ctypes.byref(count), shares)
            self.load = sum(share.percent for share in shares[:count.value])
        return state.value in (2, 3) or self.load > 10


turns = Turns()


class Removed(Exception):
    pass


def end_jobs(jobs):
    for job in reversed(jobs):
        if job.poll() is None:
            each(reversed(family(job.pid)), 'end')
            job.kill()
    for job in jobs:
        job.wait()


def follow(episode, jobs, text, part, more=None, source=None):
    """Waits for the last of these programs, which the others feed, and notes how far it is. Suspends them and the download while something else needs the graphics card.
    Returns 0, or the exit code of one that failed."""
    try:
        return following_jobs(episode, jobs, text, part, more, source)
    except BaseException:
        end_jobs(jobs)
        raise
    finally:
        kernel.SetThreadExecutionState(0x80000000)


def following_jobs(episode, jobs, text, part, more, source):
    stopped, worked, since, first, told = False, 0.0, time.time(), 0, 0
    while jobs[-1].poll() is None:
        if source and source.ended and not source.whole:
            raise Broken
        reason, running = turns.why_wait(episode), [pid for job in (*jobs, source and source.job) if job for pid in family(job.pid)]
        each(running, 'shy' if turns.shy else 'polite')
        if bool(reason) != stopped:
            stopped = bool(reason)
            each(running, 'stop' if stopped else 'go')
            kernel.SetThreadExecutionState(0x80000000 if stopped else 0x80000001)   # the PC stays awake while there is work, its screen need not
        now, done = time.time(), part()
        worked, since = worked + (0 if stopped else now - since), now
        if not first:   # what was there already does not count
            first, worked = done, 0.0
        if now - told >= 2:
            told = now
            news = {'left': round((1 - done) * worked / (done - first)) if worked > 20 and done > first else None}
            if more:
                news |= more(done) | {'speed': round((done - first) * episode['duration'] / worked, 3) if worked > 20 else None}
            try:
                if not tell(episode['name'], state='working', text=reason or text, part=round(done, 4), **news):
                    raise Removed
            except (OSError, ValueError):
                pass   # keep encoding and try the next progress update
        try:
            jobs[-1].wait(1)
        except subprocess.TimeoutExpired:
            pass
    for job in jobs[:-1]:
        try:
            job.wait(5)
        except subprocess.TimeoutExpired:   # nobody takes what it makes any more
            each(family(job.pid), 'end')
    return next(filter(None, (job.wait() for job in jobs)), 0)


def tidy():
    """Forgets early episodes that nobody watched for a week, and watched ones that are more than the user keeps or the disk has room for. Deletes the files
    of episodes that are no longer on the list."""
    if not LIST.exists():
        return
    try:
        keep = parse(HERE / 'settings.json', strict=True).get('keep') or 0
    except (OSError, ValueError, AttributeError):
        return   # a broken settings file must not turn into a request to delete episodes
    free = shutil.disk_usage(LATER).free
    with changing() as data:
        if not any(e['state'] in ('waiting', 'working') for e in data['episodes']):
            data['paused'] = False   # or what is added next would never start
        watched = sorted((e for e in data['episodes'] if 'watched' in e), key=lambda e: e['watched'])
        gone = [e for e in data['episodes'] if e['early'] and 'watched' not in e and time.time() - e.get('finished', time.time()) > 7 * 86400]
        while watched and (len(watched) > keep or free < ROOM):
            free += watched[0].get('size', 0)
            gone.append(watched.pop(0))
        data['episodes'] = [e for e in data['episodes'] if e not in gone]
    with list_lock():   # only delete once the updated list is on disk, and no caller can add an episode meanwhile
        if not LIST.exists():
            return
        names = [e['name'] for e in read_list()['episodes']]
        for file in LATER.iterdir():   # named after episodes, such as tt1-1-2.mkv or kitsu-1-2
            if re.match(r'(tt|[a-z]+-)\d', file.name) and not any(re.match(re.escape(name) + '[.-]', file.name) for name in names):
                try:
                    shutil.rmtree(file) if file.is_dir() else file.unlink()
                except OSError:   # still open: the next time
                    pass


def on_start(wanted):
    """Goes on after a restart of the PC, also after a crash."""
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ON_START, 0, winreg.KEY_SET_VALUE) as key:
        if wanted:
            winreg.SetValueEx(key, 'Stremio Video', 0, winreg.REG_SZ, f'"{PYTHONW}" "{HERE / "prepare.py"}" work')
        else:
            try:
                winreg.DeleteValue(key, 'Stremio Video')
            except FileNotFoundError:
                pass


def work():
    LATER.mkdir(exist_ok=True)
    alone = open(LATER / 'working', 'w')
    try:
        msvcrt.locking(alone.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return   # another one is at it already
    spare(HERE)
    let_go, code = end_together(), lambda: [file.stat().st_mtime for file in HERE.glob('*.py')]
    begun = code()
    on_start(True)
    while True:
        try:
            with changing() as data:
                if any(e['state'] == 'working' and not e['text'].startswith(('Waiting', 'Paused')) for e in data['episodes']):   # it was stopped halfway
                    data['stops'] = [t for t in data.get('stops', []) if time.time() - t < 86400] + [time.time()]
                    if len(data['stops']) >= 3:   # in case it is this work that makes the PC crash
                        data |= {'paused': True, 'stops': [], 'problem': 'the PC stopped three times in a day during this work. Go on to try again'}
            break
        except (OSError, ValueError):
            time.sleep(2)
    while True:
        try:
            tidy()
            if code() != begun:   # after an update, a new one goes on with the new code
                let_go()
                alone.close()
                return start()
            todo = [e for e in read_list()['episodes'] if e['state'] in ('waiting', 'working')]
            if not todo:
                break
            arriving = {id_ for id_, d in stored().items() if d['state'] in ('running', 'paused')}
            episode = min(todo, key=lambda e: (e['id'] in arriving, e['state'] != 'working', e.get('away', False), not e['early']))   # first what was begun before a restart
            reason = "Waiting for Stremio's download" if episode['id'] in arriving else turns.why_wait(episode)
            if reason:
                tell(episode['name'], text=reason)
                time.sleep(2)
                continue
            episode['away'] = False   # what was begun is finished, also when the user comes back
            if not tell(episode['name'], state='working', text='Starting', part=0, away=False):
                continue
        except (OSError, ValueError):
            time.sleep(2)
            continue
        try:
            make(episode)
        except Removed:
            pass
        except Failed as why:
            tell_worker(episode['name'], state='failed', text=str(why))
            continue
        except Exception as error:   # the next one may work
            tell_worker(episode['name'], state='failed', text=f'{type(error).__name__}: {error}'[:200])
            continue
        else:
            try:
                delete(LATER / f"{episode['name']}.log")
            except OSError:
                pass
        try:
            clear_work(episode['name'])
        except (OSError, ValueError):
            pass   # later work and the saved list are more important than temporary files
    on_start(False)
    alone.close()


def start():
    """The worker, in a process of its own that lives on when Stremio closes."""
    for flag in (subprocess.CREATE_BREAKAWAY_FROM_JOB, 0):
        try:
            return subprocess.Popen([PYTHONW, HERE / 'prepare.py', 'work'], creationflags=flag | subprocess.IDLE_PRIORITY_CLASS, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
        except OSError:   # it may not leave the group of the program that started it
            pass


def main(what, *args):
    if what == 'work':
        return work()
    problem = None
    try:
        if what == 'add':
            add(args[0], float(args[1]), int(float(args[2])), int(args[3]), *args[4:7], this='this' in args[7:])
        elif what == 'early':
            add(args[0], float(args[1]), int(float(args[2])), 3 if parse(HERE / 'settings.json').get('away') else 1, *args[3:6], early=True)
        elif what == 'these':
            these(json.loads(args[0]), *args[1:4])
        elif what == 'news':
            news()
            try:
                import notices
                notices.run_check(HERE)
            except ImportError:
                pass
        elif what == 'downloads':
            downloads()
        elif what == 'follow':
            keep_task = args[0] == 'yes' or (parse(HERE / 'settings.json').get('notices', True) is not False and (HERE / 'notices.py').exists())
            every_night(keep_task)
            news()
    except Failed as why:
        problem = str(why)
    with changing() as data:
        if what == 'remove':
            data['episodes'] = [e for e in data['episodes'] if e['name'] not in args]
        elif what == 'watched':
            data['episodes'] = [e for e in data['episodes'] if e['name'] not in args or e['state'] == 'ready']
            for episode in data['episodes']:
                if episode['name'] in args:
                    episode['watched'] = time.time()
        elif what in ('pause', 'go'):
            data |= {'paused': what == 'pause', 'stops': []}
        if what in ('add', 'these', 'remove', 'pause', 'go'):   # what the user asked for
            data['problem'] = problem
    tidy()
    if what not in ('news', 'downloads', 'follow') or any(e['state'] in ('waiting', 'working') for e in parse(LIST).get('episodes', [])):
        start()


if __name__ == '__main__':
    main(*sys.argv[1:])
