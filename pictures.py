"""Small pictures of a video for the timeline, made by a hidden player that only looks at key frames.
    python pictures.py PLAYER SOURCE SECONDS FOLDER
Writes 123.jpg for the 123rd second into the folder: first few over the whole length, then more in between, and before all others one near the number in the
folder's file "want". Waits while the video that plays has too little loaded ahead. Keeps the folders of the last videos."""
import json, os, shutil, subprocess, sys, time
from pathlib import Path
from itertools import count
from queue import Empty, Queue
from threading import Thread
sys.path.insert(0, str(Path(__file__).parent))   # the bundled Python does not look next to the script
from spare import end_together, spare

WIDTH, KEEP = 384, 40
# HDR becomes normal video, as bright as the player shows that. Dolby Vision without a normal picture underneath needs the graphics card for it.
PLAIN = f'lavfi=[scale={WIDTH}:-2:flags=area]'
HDR = f'lavfi=[scale={WIDTH}:-2:flags=area,zscale=transfer=linear:npl=203,tonemap=mobius:desat=0,zscale=primaries=bt709:transfer=bt709:matrix=bt709:range=tv,format=yuv420p]'
VISION = f'lavfi=[libplacebo=w={WIDTH}:h=-2:format=yuv420p:colorspace=bt709:color_primaries=bt709:color_trc=bt709:tonemapping=bt.2390:apply_dolbyvision=1]'


def order(count):
    """0 to count - 1, so that the first ones are spread over all of it."""
    bits = max(1, (count - 1).bit_length())
    return [n for n in (int(f'{i:0{bits}b}'[::-1], 2) for i in range(1 << bits)) if n < count]


def places(seconds):
    """The seconds to look at: every ten of an episode, and not more than 150 of a film."""
    count = max(20, min(150, round(seconds / 10)))
    return [int((i + 0.5) * seconds / count) for i in range(count)]


class Player:
    def __init__(self, program):
        pipe = rf'\\.\pipe\stremio-video-pictures-{os.getpid()}'
        self.job = subprocess.Popen([program, '--no-config', '--no-terminal', '--idle=yes', '--pause', '--vo=null', '--ao=null', '--aid=no', '--sid=no', '--hr-seek=no', '--hwdec=no', '--ytdl=no', '--load-scripts=no',
                                     '--demuxer-readahead-secs=0', '--demuxer-max-bytes=16MiB', '--demuxer-max-back-bytes=0', '--demuxer-seekable-cache=no', '--vd-lavc-threads=4', '--vd-lavc-skiploopfilter=all', '--screenshot-jpeg-quality=72',
                                     '--media-controls=no', '--input-media-keys=no', f'--input-ipc-server={pipe}'], stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.IDLE_PRIORITY_CLASS)
        for _ in range(100):
            try:
                self.pipe = open(pipe, 'r+b', buffering=0)
                break
            except OSError:
                if self.job.poll() is not None:
                    break
                time.sleep(0.05)
        if not hasattr(self, 'pipe'):
            raise EOFError
        self.commands, self.answers, self.rest = Queue(), Queue(), b''
        Thread(target=self.exchange, daemon=True).start()

    def hear(self):
        while b'\n' not in self.rest:
            chunk = self.pipe.read(1 << 16)
            if not chunk:
                raise EOFError
            self.rest += chunk
        line, _, self.rest = self.rest.partition(b'\n')
        return json.loads(line)

    def exchange(self):
        try:
            for id_ in count(1):
                command, until = self.commands.get()
                self.pipe.write(json.dumps({'command': command, 'request_id': id_}).encode() + b'\n')
                self.answers.put((True, self.reply(id_, until)))
        except (EOFError, OSError, ValueError):
            self.answers.put((False, None))

    def do(self, *command, until=None, timeout=60):
        """Its answer, or what comes with the event to wait for. Errors give None."""
        self.commands.put((command, until))
        try:
            alive, answer = self.answers.get(timeout=timeout)
        except Empty:
            raise TimeoutError from None
        if not alive:
            raise EOFError
        return answer

    def reply(self, id_, until):
        answer = ...
        while True:
            said = self.hear()
            if said.get('request_id') == id_ and 'error' in said:
                answer = said.get('data') if said['error'] == 'success' else None
                if until is None or said['error'] != 'success':
                    return answer
            elif until and said.get('event') in (until, 'end-file') and answer is not ...:
                return said['event'] == until


def busy():
    """Does the video that plays need the connection for itself?"""
    try:
        return (json.loads(Path(__file__).with_name('status.json').read_text('utf-8')).get('playing') or {}).get('short') is True
    except (OSError, ValueError, AttributeError):
        return False


def main(program, source, seconds, folder):
    end_together()
    spare(Path(__file__).parent)
    folder, seconds = Path(folder), float(seconds)
    folder.mkdir(parents=True, exist_ok=True)
    os.utime(folder)
    for old in sorted((f for f in folder.parent.iterdir() if f.is_dir()), key=lambda f: f.stat().st_mtime)[:-KEEP]:
        shutil.rmtree(old, ignore_errors=True)
    spots = places(seconds)
    left = [spots[i] for i in order(len(spots)) if not (folder / f'{spots[i]}.jpg').exists()]
    if not left:
        return
    player = Player(program)
    if not player.do('loadfile', source, until='file-loaded'):
        return
    gamma, track = player.do('get_property', 'video-params/gamma'), player.do('get_property', 'current-tracks/video') or {}
    player.do('vf', 'set', VISION if track.get('dolby-vision-profile') == 5 else HDR if gamma in ('pq', 'hlg') else PLAIN)
    while left:
        while busy():
            time.sleep(0.5)
        try:
            wish = float((folder / 'want').read_text())
            (folder / 'want').unlink()
            at = min(left, key=lambda s: abs(s - wish))
        except (OSError, ValueError):
            at = left[0]
        left.remove(at)
        moved = player.do('seek', at, 'absolute+keyframes', until='playback-restart')
        if moved is False:
            return
        if moved is None:
            continue
        draft = folder / 'next.jpg'
        draft.unlink(missing_ok=True)
        player.do('screenshot-to-file', str(draft), 'video')
        if draft.exists():
            draft.replace(folder / f'{at}.jpg')


if __name__ == '__main__':
    try:
        main(*sys.argv[1:])
    except (EOFError, TimeoutError):
        pass
