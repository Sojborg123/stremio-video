"""Plays the PC in the tests of the iPhone app: the same signed line, with films that don't exist.

python3 pc.py FOLDER     FOLDER gets the pictures of the simulator, and every request the app made.
Only for this machine. The key is the public one of the test signatures.
"""
import hashlib
import hmac
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

HERE, OUT = Path(__file__).resolve().parent, Path(sys.argv[1])
PORT, KEY, APP = 11480, bytes(range(32)), 'io.github.sojborg123.stremioremote'
OK = {'ok': True}

FILMS = {  # number: type, name, year
    1: ('series', 'Nordlys Station', '2025'), 2: ('movie', 'The Glass Tide', '2024'), 3: ('series', 'Hollow Pines', '2023'),
    4: ('movie', 'Orbit of Ash', '2026'), 5: ('series', 'Seven Lanterns', '2022'), 6: ('movie', 'Saltwind', '2021'),
    7: ('movie', 'A Quiet Machine', '2025'), 8: ('series', 'Midnight Ferry', '2024'), 9: ('movie', 'Kite Weather', '2019'),
    10: ('series', 'The Ninth Orchard', '2020'), 11: ('movie', 'The Cartographer’s Daughter', '2018'), 12: ('movie', 'Copper Sky', '2023'),
}


def film(n, **more):
    kind, name, year = FILMS[n]
    return {'type': kind, 'id': f'tt{9900000 + n}', 'name': name, 'poster': art(n), 'year': year, **more}


def art(n, kind=''):
    file = HERE / 'films' / f'{n}{kind}'
    return next((f'http://127.0.0.1:{PORT}/films/{f.name}' for f in (file.with_suffix('.jpg'), file.with_suffix('.png')) if f.exists()), None)


def home():
    return {'continue': [film(1, progress=.38, video='tt9900001:2:4', label='2x04', new=1), film(2, progress=.71, video='tt9900002'),
                         film(3, video='tt9900003:1:2', label='1x02', new=3), film(7, progress=.12, video='tt9900007'),
                         film(8, progress=.55, video='tt9900008:1:6', label='1x06'), film(12, progress=.9, video='tt9900012')],
            'library': [film(n) for n in (4, 1, 5, 10, 6, 3, 9, 11, 2, 8, 12, 7)]}


class Stremio:
    """What the big screen shows, and what the phones asked for."""

    def __init__(self):
        self.changed = threading.Condition()
        self.still = threading.Lock()  # a slow Mac needs seconds for a picture: no film starts before it is taken
        self.turn = 0
        self.reset()

    def reset(self):
        self.key, self.log, self.nonces, self.since = KEY, [], set(), time.time()
        self.say(fresh=True)

    def say(self, fresh=False, **changes):
        with self.changed:
            self.state = {**({'screen': 'page', 'volume': 70, 'muted': False} if fresh else self.now()), **changes}
            self.since = time.time()
            self.turn += 1
            self.changed.notify_all()

    def now(self):
        state = dict(self.state)
        if state.get('position') is not None and not state.get('paused') and not state.get('buffering'):
            state['position'] = min(state['position'] + time.time() - self.since, state['duration'])
        return state

    def play(self, number, video):
        with self.still:
            pass
        kind, name, _ = FILMS[number]
        series = kind == 'series'
        season, episode = (int(p) for p in video.split(':')[1:]) if series else (0, 0)
        names = {4: 'The Long Signal', 5: 'Thaw'}
        label = lambda e: f'{season}x{e:02}' + (f' · {names[e]}' if e in names else '')
        self.say(fresh=True, screen='player')  # Stremio's player knows nothing yet
        time.sleep(.5)
        self.say(screen='player', paused=False, buffering=False, speed=1, title=name, type=kind, id=f'tt{9900000 + number}', video=video,
                 position=1012.0 if series else 2650.0, duration=3138.0 if series else 7325.0, subtitle=label(episode) if series else None,
                 picture=art(number, '-wide'), poster=art(number), logo=art(number, '-logo'), skip=None,
                 next={'title': label(episode + 1)} if series else None,
                 audio=[{'id': '1', 'name': 'Norwegian', 'on': True}, {'id': '2', 'name': 'English', 'on': False}],
                 subs=[{'id': 'no', 'name': 'Off', 'on': False}, {'id': '3', 'name': 'English', 'on': True}, {'id': '4', 'name': 'English (SDH)', 'on': False},
                       {'id': '5', 'name': 'Danish', 'on': False}, {'id': '6', 'name': 'German', 'on': False}],
                 chapters=[{'at': 0, 'name': 'Opening'}, {'at': 95, 'name': 'Night shift'}, {'at': 1240, 'name': 'The mast'}, {'at': 2210, 'name': 'Whiteout'}, {'at': 3020, 'name': 'Credits'}]
                 if series else [])

    def do(self, a):
        name, state = a['do'], self.state
        if name == 'open':
            if a.get('play') and a.get('video'):
                threading.Timer(3, self.play, (int(a['id'][2:]) - 9900000, a['video'])).start()
        elif name == 'volume':
            self.say(volume=a['to'])
        elif name == 'mute':
            self.say(muted=a['on'])
        elif name == 'type' or name == 'key':
            pass  # the log is enough
        elif state['screen'] != 'player':
            return {'ok': False, 'error': 'That control is not available here.'}
        elif name in ('play', 'pause'):
            self.say(paused=name == 'pause')
        elif name == 'seek':
            self.say(position=a['to'])
        elif name == 'step':
            self.say(position=max(0, self.now()['position'] + a['by']))
        elif name in ('audio', 'subs'):
            self.say(**{name: [{**t, 'on': t['id'] == a['id']} for t in state[name]]})
        elif name == 'skip':
            self.say(position=95, skip=None)
        elif name == 'next':
            head, season, episode = state['video'].split(':')
            threading.Thread(target=self.play, args=(int(head[2:]) - 9900000, f'{head}:{season}:{int(episode) + 1}')).start()
        elif name == 'stop':
            self.say(fresh=True)
        return OK


class Phone(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        self.body = b''
        self.route()

    def do_POST(self):
        self.body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        self.route()

    def answer(self, status, value, kind='application/json'):
        data = value if isinstance(value, bytes) else json.dumps(value).encode()
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def route(self):
        path = urlsplit(self.path).path
        if path.startswith('/films/'):
            return self.answer(200, (HERE / 'films' / Path(path).name).read_bytes(), 'image/png' if path.endswith('png') else 'image/jpeg')
        if path.startswith('/test/'):
            return self.answer(200, self.test(path[6:], parse_qs(urlsplit(self.path).query)))
        time_, nonce = self.headers.get('X-Time', '0'), self.headers.get('X-Nonce', '')
        message = f'{self.command}\n{self.path}\n{time_}\n{nonce}\n'.encode() + self.body
        if hmac.new(pc.key, message, hashlib.sha256).hexdigest() != self.headers.get('X-Sign') or nonce in pc.nonces:
            return self.answer(401, {'error': 'key'})
        if abs(time.time() - int(time_)) > 120:
            return self.answer(401, {'error': 'time', 'now': int(time.time())})
        pc.nonces.add(nonce)
        with (OUT / 'requests.jsonl').open('a', encoding='utf-8') as f:
            f.write(json.dumps([self.command, self.path, self.body.decode()]) + '\n')
        if path == '/v1/events':
            return self.events()
        if path == '/v1/do':
            pc.log.append(json.loads(self.body))
            return self.answer(200, pc.do(pc.log[-1]))
        if path == '/v1/home':
            return self.answer(200, home())
        if path == '/v1/follow':
            return self.answer(200, {'series': [{'id': f['id'], 'name': f['name'], 'poster': f['poster'], 'last': '2026-12-30T20:00:00.000Z'}
                                                for f in home()['library'] if f['type'] == 'series']})
        words = unquote(self.path.partition('?q=')[2]).lower()
        time.sleep(.6)
        self.answer(200, {'items': [f for f in home()['library'] if words in f['name'].lower()]})

    def events(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        self.wfile.write(b':\n\n')
        seen, key = None, pc.key
        try:
            while True:
                with pc.changed:
                    pc.changed.wait_for(lambda: pc.turn != seen, timeout=10)
                    seen, state = pc.turn, pc.now()
                if pc.key != key:
                    return
                self.wfile.write(b'data: ' + json.dumps(state).encode() + b'\n\n')
        except OSError:
            pass  # the phone is gone

    def test(self, name, query):
        """What the tests ask for: the state of the big screen, and what only the Mac itself can do."""
        if name == 'reset':
            pc.reset()
        elif name == 'state':
            pc.say(**json.loads(self.body))
        elif name == 'log':
            log, pc.log = pc.log, []
            return log
        elif name == 'forget':
            pc.key = bytes(32)
            pc.say()
        elif name == 'picture':
            def take():
                with pc.still:
                    subprocess.run(['xcrun', 'simctl', 'io', 'booted', 'screenshot', str(OUT / (query['name'][0] + '.png'))], check=True)
            if 'after' in query:
                threading.Timer(float(query['after'][0]), take).start()
            else:
                take()
        elif name == 'interrupt':  # another app comes up while a finger is still on the glass
            threading.Timer(2, subprocess.run, (['xcrun', 'simctl', 'launch', 'booted', 'com.apple.Preferences'],)).start()
        elif name == 'notice':
            subprocess.run(['xcrun', 'simctl', 'push', 'booted', APP, '-'], check=True, input=json.dumps({
                'aps': {'alert': {'title': 'Nordlys Station', 'body': '2x05 · Thaw'}}, 'id': 'tt9900001', 'name': 'Nordlys Station',
                'video': 'tt9900001:2:5', 'label': '2x05', 'poster': art(1)}).encode())
        return OK


if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True)
    pc = Stremio()
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer(('127.0.0.1', PORT), Phone).serve_forever()
