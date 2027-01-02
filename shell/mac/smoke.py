"""Play a generated clip from a local Stremio add-on, using a fresh runner profile."""
import json, os, re, subprocess, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

os.chdir(Path(__file__).resolve().parent)
app = Path('work/disk/Stremio Custom.app')
shots = Path('work/shots')
shots.mkdir(exist_ok=True)
clip = Path('work/clip.mp4')
run = subprocess.check_call
run(['ffmpeg', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=640x360:rate=24',
     '-t', '45', '-c:v', 'libx264', '-movflags', '+faststart', str(clip)])
pages = app / 'Contents/Resources/page.js'
with pages.open('a') as f:
    f.write('\n' + Path('smoke.js').read_text())
run(['codesign', '--force', '--sign', '-', str(app)])
done = set()

def capture(name):
    run(['screencapture', '-x', str(shots / (name + '.png'))])
    done.add(name.split('-')[0])
    print('Captured', name, flush=True)

class Local(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = self.path.split('?')[0]
        if path == '/manifest.json':
            data = dict(id='org.local.smoke', name='Local test', version='1.0.0',
                        description='Test pattern', types=['movie'], resources=['stream'], catalogs=[])
        elif path.startswith('/stream/'):
            data = dict(streams=[dict(name='Local test', title='Colour chart',
                                      url='http://127.0.0.1:9378/clip.mp4',
                                      behaviorHints=dict(filename='clip.mp4'))])
        elif path == '/clip.mp4':
            data = clip.read_bytes()
        elif path in ('/home', '/title', '/playing', '/failed-startup', '/failed-discovery', '/failed-details', '/failed-playback', '/find'):
            capture(path[1:])
            data = {}
        else:
            return self.send_error(404)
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
        self.wfile.write(body)

with HTTPServer(('127.0.0.1', 9378), Local) as server:
    server.timeout = 1
    env = dict(os.environ, NODE_OPTIONS='--require=' + str(Path('loopback.cjs').resolve()),
               PATH='/usr/bin:/bin:/usr/sbin:/sbin')
    with open('work/app.log', 'w') as log:
        proc = subprocess.Popen([str(app / 'Contents/MacOS/stremio-enhanced-ng')],
                                env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            end = time.monotonic() + 150
            while proc.poll() is None and time.monotonic() < end and not done & {'playing', 'failed'}:
                server.handle_request()
            if not {'home', 'find', 'title', 'playing'} <= done:
                capture('timeout')
                for line in Path('work/app.log').read_text(errors='replace').splitlines():
                    if re.search('failed|error|panicked|app-ready|server ready', line, re.I):
                        print(re.sub(r'https?://\S+|\b[\w-]{25,}\b', '[omitted]', line)[:150])
                raise SystemExit('Playback did not reach one second')
        finally:
            proc.terminate()
            proc.wait(timeout=10)
