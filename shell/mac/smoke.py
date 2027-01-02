"""Play a generated clip from a local Stremio add-on, using a fresh runner profile. All that the player, the page and the shell say goes into work/logs."""
import json, os, re, subprocess, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

os.chdir(Path(__file__).resolve().parent)
app = Path('work/disk/Stremio Custom.app')
resources = app / 'Contents/Resources'
home = Path.home() / 'Library/Application Support/Stremio Custom'
shots, logs, raw = Path('work/shots'), Path('work/logs'), Path('work/raw')
for folder in (shots, logs, raw):
    folder.mkdir(exist_ok=True)
clip = Path('work/clip.mp4')
NEEDED = {'home', 'find', 'title', 'playing', 'paused', 'jumped', 'subtitles', 'broken'}
run = subprocess.check_call
srt = Path('work/clip.srt')
srt.write_text(''.join(f'{n + 1}\n00:{n // 60:02}:{n % 60:02},000 --> 00:{n // 60:02}:{n % 60:02},999\nSecond {n}\n\n' for n in range(180)))
run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=24', '-f', 'lavfi', '-i', 'anullsrc', '-i', str(srt),
     '-t', '180', '-c:v', 'libx264', '-c:a', 'aac', '-c:s', 'mov_text', '-metadata:s:s:0', 'language=eng', '-movflags', '+faststart', str(clip)])
with (resources / 'page.js').open('a') as f:
    f.write('\n' + Path('smoke.js').read_text())
video = resources / 'scripts/video.lua'
english = resources / 'scripts/english.lua'
original, second = video.read_text(), english.read_text()
done, attempt = set(), ''


def capture(name):
    run(['screencapture', '-x', str(shots / (attempt + name + '.png'))])
    done.add(name.split('-')[0])
    print('Captured', attempt + name, flush=True)


def clean(text):
    text = re.sub(r'https?(?:://|%3A%2F%2F)(?!127\.0\.0\.1)[^\s"\']+', '[link]', text)
    return re.sub(r'\b(?=\w*\d)[\w-]{40,}\b', '[long]', text)


class Local(BaseHTTPRequestHandler):
    def log_message(self, *args):
        with (raw / (attempt + 'requests.log')).open('a') as f:
            f.write(f'{time.time():.1f} {self.command} {self.path} {self.headers.get("Range", "")} {args[1:]}\n')

    def do_POST(self):
        with (raw / (attempt + 'page.log')).open('ab') as f:
            f.write(self.rfile.read(int(self.headers['Content-Length'])))
        self.answer({})

    def do_GET(self):
        path = self.path.split('?')[0]
        if path == '/manifest.json':
            self.answer(dict(id='org.local.smoke', name='Local test', version='1.0.0',
                             description='Test pattern', types=['movie'], resources=['stream'], catalogs=[]))
        elif path.startswith('/stream/'):
            self.answer(dict(streams=[dict(name='Local test', title='Colour chart', url=f'http://127.0.0.1:9378/{name}.mp4',
                                           behaviorHints=dict(filename=f'{name}.mp4')) for name in ('clip', 'missing')]))
        elif path == '/clip.mp4':
            self.answer(clip.read_bytes())
        elif re.fullmatch('/(failed-)?[a-z]+', path):
            capture(path[1:])
            self.answer({})
        else:
            self.send_error(404)

    def answer(self, data):
        movie = isinstance(data, bytes)
        body = data if movie else json.dumps(data).encode()
        requested = re.match(r'bytes=(\d+)-(\d*)', self.headers.get('Range', ''))
        self.send_response(206 if requested else 200)
        if requested:
            a = int(requested[1])
            b = min(int(requested[2] or len(body)), len(body) - 1)
            self.send_header('Content-Range', f'bytes {a}-{b}/{len(body)}')
            body = body[a:b+1]
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Content-Type', 'video/mp4' if movie else 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):   # the player closes it to jump
            pass


def play(name, script, settings, needed=NEEDED):
    """Start the app once. True when each step was reached."""
    global attempt
    attempt = name
    done.clear()
    log = (raw / (name + 'mpv.log')).resolve()
    video.write_text(f"mp.set_property('log-file', '{log}')\n{script}")
    english.write_text(script and second)
    run(['codesign', '--force', '--sign', '-', str(app)])
    (home / 'settings.json').unlink(missing_ok=True)
    if settings:
        home.mkdir(parents=True, exist_ok=True)
        (home / 'settings.json').write_text(json.dumps(settings))
    env = dict(os.environ, NODE_OPTIONS='--require=' + str(Path('loopback.cjs').resolve()), PATH='/usr/bin:/bin:/usr/sbin:/sbin')
    with (raw / (name + 'app.log')).open('w') as out:
        proc = subprocess.Popen([str(app / 'Contents/MacOS/stremio-enhanced-ng')], env=env, stdout=out, stderr=subprocess.STDOUT)
        try:
            end = time.monotonic() + 300
            while proc.poll() is None and time.monotonic() < end and not needed <= done and 'failed' not in done:
                time.sleep(0.5)
            if needed <= done:
                return True
            print('Not reached:', needed - done, 'exit code:', proc.poll(), flush=True)
            capture('end')
            with (raw / (name + 'threads.log')).open('w') as f:
                subprocess.run(['sudo', '-n', 'sample', str(proc.pid), '3', '-mayDie'], stdout=f, stderr=f, timeout=60)
            return False
        finally:
            try:
                subprocess.run(['osascript', '-e', 'quit app "Stremio Custom"'], timeout=10)
                proc.wait(timeout=10)
                time.sleep(3)
                print('Still running after quitting:', subprocess.run(['pgrep', '-fl', 'Stremio Custom'], capture_output=True, text=True).stdout or 'nothing', flush=True)
            except subprocess.TimeoutExpired:
                print('It did not quit when asked', flush=True)
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            subprocess.run(['pkill', '-f', 'Stremio Custom'])
            time.sleep(2)


server = ThreadingHTTPServer(('127.0.0.1', 9378), Local)
server.daemon_threads = True
Thread(target=server.serve_forever, daemon=True).start()
try:
    # GitHub's Macs have no graphics card. Sharpening there keeps the page waiting for a minute, so it gets a start of its own, which only has to show the picture.
    plain = dict(json.loads((resources / 'scripts/recommended.json').read_text()), mode='off')
    good = play('', original, plain)
    if good:
        good = play('sharpened-', original, None, {'playing'})
    else:   # is it the player or our scripts?
        subprocess.run([str(resources / 'mpv'), '--no-config', '--vo=null', '--ao=null', '--length=2', '--msg-level=all=v', 'http://127.0.0.1:9378/clip.mp4'],
                       stdout=(raw / 'mpv-alone.log').open('w'), stderr=subprocess.STDOUT, timeout=60)
        play('no-scripts-', '', plain)
finally:
    for file in raw.iterdir():
        text = file.read_text(errors='replace')
        (logs / file.name).write_text(text if 'threads' in file.name else clean(text))
if not good:
    raise SystemExit('The clip did not play through all steps')
