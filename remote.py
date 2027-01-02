"""Phone remote. Only signed requests cross from the home network to the page."""
import asyncio
import base64
import csv
import ctypes
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.parse import unquote, urlencode

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))  # embedded Python
from remote_qr import matrix

PORT = 11480
ORIGINS = ('https://web.stremio.com', 'null')
LOCAL = '127.0.0.1'
CLOSED = {'screen': 'closed'}
OFFLINE = {'ok': False, 'error': 'Open Stremio and try again.'}


def encode(value):
    return json.dumps(value, separators=(',', ':'), allow_nan=False).encode()


def private(path, data):
    # Apply the ACL to an empty file. Never leave a readable copy during rotation.
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='remote-', suffix='.tmp', delete=False) as f:
        draft = Path(f.name)
    try:
        if os.name == 'nt':
            def run(program, *args):
                exe = Path(os.environ['SystemRoot']) / 'System32' / (program + '.exe')
                return subprocess.check_output([exe, *args], creationflags=subprocess.CREATE_NO_WINDOW,
                                               stderr=subprocess.DEVNULL, timeout=4)
            sid = next(csv.reader([run('whoami', '/user', '/fo', 'csv', '/nh').decode('ascii', 'ignore')]))[1]
            run('icacls', str(draft), '/inheritance:r', '/grant:r', '*' + sid + ':F')
        draft.write_bytes(data)
        draft.replace(path)
    finally:
        draft.unlink(missing_ok=True)


class Signing:
    def __init__(self, folder):
        self.path = folder / 'remote.key'
        self.key = self.path.read_bytes() if self.path.exists() else b''
        if len(self.key) != 32 or not any(self.key):  # a crash can leave it empty or all zeros
            self.forget()
        try:
            self.open(folder)
        except sqlite3.OperationalError:
            raise  # busy, not damaged
        except sqlite3.DatabaseError:
            self.db.close()
            for name in ('remote-nonces.db', 'remote-nonces.db-journal'):
                (folder / name).unlink(missing_ok=True)
            self.open(folder)

    def open(self, folder):
        self.db = sqlite3.connect(folder / 'remote-nonces.db', timeout=.5)
        self.db.execute('CREATE TABLE IF NOT EXISTS seen(nonce TEXT PRIMARY KEY, expires INTEGER)')
        if self.db.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise sqlite3.DatabaseError

    def forget(self):
        key = secrets.token_bytes(32)
        private(self.path, key)
        self.key = key

    def check(self, method, path, headers, body):
        stamp, nonce, sign = (headers.get('x-' + field, '') for field in ('time', 'nonce', 'sign'))
        if not (re.fullmatch('[0-9]{1,12}', stamp) and re.fullmatch('[0-9a-fA-F]{32}', nonce)
                and re.fullmatch('[0-9a-fA-F]{64}', sign)):
            return 'key'
        message = f'{method}\n{path}\n{stamp}\n{nonce}\n'.encode() + body
        if not hmac.compare_digest(hmac.digest(self.key, message, 'sha256'), bytes.fromhex(sign)):
            return 'key'
        now = int(time.time())
        if abs(now - int(stamp)) > 120:
            return 'time'
        # Restarts must not reopen the replay window, including future-dated requests.
        with self.db:
            self.db.execute('DELETE FROM seen WHERE expires < ?', (now,))
            if not self.db.execute('INSERT OR IGNORE INTO seen VALUES (?, ?)', (nonce.lower(), int(stamp) + 120)).rowcount:
                return 'key'

    def picture(self, port):
        name = socket.gethostname().split('.')[0][:63] or 'Stremio'
        host = name.encode('idna').decode('ascii')
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            try:
                route.connect(('192.0.2.1', 9))  # choose an interface without sending a packet
                address = route.getsockname()[0]
            except OSError:
                address = ''
        key = base64.urlsafe_b64encode(self.key).decode().rstrip('=')
        while True:
            data = 'stremio-remote://pair?' + urlencode(dict(h=host + '.local', i=address, p=port, k=key, n=name))
            if len(data) <= 230:
                return matrix(data.encode())
            if not name:
                raise ValueError
            name = name[:-1]


def text(value):
    return isinstance(value, str) and 0 < len(value) <= 256 and value.isprintable()


def number(value, low, high):
    return type(value) in (float, int) and low <= value <= high


def identifier(value):
    return isinstance(value, str) and re.fullmatch('[A-Za-z0-9_-][A-Za-z0-9_:-]{0,127}', value)


def command(method, path, body):
    if method == 'GET' and not body:
        if path in ('/v1/events', '/v1/home', '/v1/follow'):
            return {'do': path[4:]}
        if re.fullmatch(r'/v1/search\?q=(?:%[a-fA-F0-9]{2}|[^%&#])+', path):
            query = unquote(path[13:], errors='strict')
            if text(query) and query.strip():
                return {'do': 'search', 'q': query}
    if method != 'POST' or path != '/v1/do':
        raise ValueError
    data = json.loads(body.decode())
    if not isinstance(data, dict) or not isinstance(data.get('do'), str):
        raise ValueError
    name = data['do']
    if name in ('play', 'pause', 'skip', 'stop', 'fullscreen', 'next') and len(data) == 1:
        return data
    if len(data) == 2:
        if name == 'seek' and number(data.get('to'), 0, 604800):
            return data
        if name == 'step' and number(data.get('by'), -3600, 3600):
            return data
        if name == 'volume' and number(data.get('to'), 0, 100):
            return data
        if name == 'mute' and isinstance(data.get('on'), bool):
            return data
        if name in ('audio', 'subs') and isinstance(data.get('id'), str) and re.fullmatch(r'[1-9][0-9]{0,3}|no', data['id']):
            if name == 'subs' or data['id'] != 'no':
                return data
        if name == 'key' and data.get('key') in ('up', 'down', 'left', 'right', 'enter', 'back', 'home'):
            return data
        if name == 'type' and text(data.get('text')):
            return data
    if (name == 'open' and data.keys() <= {'do', 'type', 'id', 'video', 'play'}
            and data.get('type') in ('movie', 'series') and identifier(data.get('id'))
            and ('video' not in data or identifier(data['video'])) and isinstance(data.get('play', False), bool)):
        return data
    raise ValueError


async def request(reader, local):
    raw = await reader.readuntil(b'\r\n\r\n')
    lines = raw[:-4].decode('latin1').split('\r\n')
    method, path, version = lines.pop(0).split(' ')
    if version not in ('HTTP/1.1', 'HTTP/1.0') or not re.fullmatch('[!-~]{1,2400}', path):
        raise ValueError
    headers = {}
    for line in lines:
        key, sep, value = line.partition(':')
        key = key.lower()
        if not sep or not re.fullmatch('[a-z0-9-]+', key) or key in headers or key == 'transfer-encoding':
            raise ValueError
        headers[key] = value.strip()
    size = headers.get('content-length', '0')
    if not re.fullmatch('[0-9]{1,7}', size) or int(size) > (1048576 if local else 4096):
        raise ValueError
    return method, path, headers, await reader.readexactly(int(size))


def response(writer, status, value=None, origin=None, stream=None):
    body = encode(value) if value is not None else b''
    headers = [f'HTTP/1.1 {status} Response', 'Connection: close', 'Cache-Control: no-store',
               'X-Content-Type-Options: nosniff', 'Content-Type: ' + (stream or 'application/json')]
    if not stream:
        headers.append(f'Content-Length: {len(body)}')
    if origin:
        headers.extend(['Access-Control-Allow-Origin: ' + origin, 'Access-Control-Allow-Methods: POST',
                        'Access-Control-Allow-Headers: X-Page', 'Access-Control-Allow-Private-Network: true'])
    writer.write(('\r\n'.join(headers) + '\r\n\r\n').encode() + body)


class Relay:
    def __init__(self, signing):
        self.signing = signing
        self.token = secrets.token_urlsafe(32)
        self.page = None
        self.pending = {}
        self.phones = set()
        self.connections = set()

    def send(self, message):
        if self.page:
            self.page.write(encode(message) + b'\n')

    def disconnect(self):
        if self.page:
            self.page.close()
            self.page = None
        for future in self.pending.values():
            if not future.done():
                future.set_result(OFFLINE)
        self.publish(CLOSED)

    def publish(self, state):
        for phone in self.phones:
            if phone.full():
                phone.get_nowait()
            phone.put_nowait(state)

    async def local(self, reader, writer, method, path, headers, body):
        origin = headers.get('origin')
        if origin not in ORIGINS or headers.get('host') != f'{LOCAL}:{self.local_port}':
            return response(writer, 403)
        if method == 'OPTIONS':
            return response(writer, 204, origin=origin)
        if method != 'POST' or not hmac.compare_digest(headers.get('x-page', '').encode(), self.token.encode()):
            return response(writer, 403)
        if path == '/listen':
            self.disconnect()
            self.page = writer
            response(writer, 200, origin=origin, stream='application/x-ndjson')
            self.send({'watch': bool(self.phones)})
            try:
                while True:
                    try:
                        await asyncio.wait_for(reader.read(1), 15)
                        break
                    except asyncio.TimeoutError:
                        writer.write(b'\n')
                        await asyncio.wait_for(writer.drain(), 3)
            finally:
                if self.page is writer:
                    self.disconnect()
            return
        if path in ('/pair', '/forget'):
            if path == '/forget':
                self.signing.forget()
                for phone in self.phones:
                    if phone.full():
                        phone.get_nowait()
                    phone.put_nowait(None)
                self.phones.clear()
                self.disconnect()
            return response(writer, 200, self.signing.picture(self.port), origin)
        if path == '/answer':
            data = json.loads(body)
            if 'state' in data:
                self.publish(data['state'])
            else:
                future = self.pending.get(data.get('id'))
                if future and not future.done():
                    future.set_result(data['result'])
            return response(writer, 204, origin=origin)
        response(writer, 404)

    async def events(self, reader, writer):
        phone = asyncio.Queue(1)
        self.phones.add(phone)
        self.send({'watch': True})
        response(writer, 200, stream='text/event-stream')
        gone = asyncio.create_task(reader.read(1))
        try:
            if not self.page:
                phone.put_nowait(CLOSED)
            now = time.monotonic()
            stale, beat = now + 3, now + 15
            while phone in self.phones:
                update = asyncio.create_task(phone.get())
                try:
                    await asyncio.wait([update, gone], timeout=max(0, min(beat, stale) - time.monotonic()),
                                       return_when=asyncio.FIRST_COMPLETED)
                    if gone.done() or phone not in self.phones:
                        break
                    now = time.monotonic()
                    if update.done() or now >= stale:
                        state = update.result() if update.done() else CLOSED
                        writer.write(b'data: ' + encode(state) + b'\n\n')
                        stale = now + 14
                    if now >= beat:
                        writer.write(b':\n\n')
                        beat = now + 15
                    await asyncio.wait_for(writer.drain(), 3)
                finally:
                    update.cancel()
        finally:
            gone.cancel()
            self.phones.discard(phone)
            if not self.phones:
                self.send({'watch': False})

    async def phone(self, reader, writer, method, path, headers, body):
        error = self.signing.check(method, path, headers, body)
        if error:
            await asyncio.sleep(.35)
            return response(writer, 401, {'error': error, **({'now': int(time.time())} if error == 'time' else {})})
        action = command(method, path, body)
        if action['do'] == 'events' and len(self.phones) < 8:
            return await self.events(reader, writer)
        if not self.page or len(self.pending) >= 16 or action['do'] == 'events':
            return response(writer, 503, OFFLINE)
        tag = secrets.token_hex(12)
        future = self.pending[tag] = asyncio.get_running_loop().create_future()
        try:
            self.send({'id': tag, 'action': action, 'until': int(time.time() * 1000) + 6000})
            result = await asyncio.wait_for(future, 6)
        except asyncio.TimeoutError:
            result = OFFLINE
        finally:
            del self.pending[tag]
        response(writer, 503 if result is OFFLINE else 200, result)

    async def serve(self, reader, writer, local=False):
        try:
            if not local:
                peer = writer.get_extra_info('peername')[0]
                if not ipaddress.ip_address(peer).is_private or len(self.connections) >= 40:
                    return
                if sum(w.get_extra_info('peername')[0] == peer for w in self.connections) >= 12:
                    return  # one device must not take every place
            elif len(self.connections) >= 56:
                return
            self.connections.add(writer)
            args = await asyncio.wait_for(request(reader, local), 4)
            await (self.local if local else self.phone)(reader, writer, *args)
        except (ValueError, KeyError, TypeError, RecursionError, asyncio.LimitOverrunError):
            response(writer, 400, {'ok': False, 'error': 'Check the request.'})
        except (OSError, EOFError, asyncio.TimeoutError, sqlite3.Error, subprocess.SubprocessError):
            pass
        finally:
            self.connections.discard(writer)
            writer.close()

    async def start(self, host, port):
        self.network = await asyncio.start_server(self.serve, host, port, limit=8192,
                                                  reuse_address=os.name != 'nt')
        self.port = self.network.sockets[0].getsockname()[1]
        self.bridge = await asyncio.start_server(lambda r, w: self.serve(r, w, True), LOCAL, 0, limit=8192)
        self.local_port = self.bridge.sockets[0].getsockname()[1]

    def close(self):
        self.network.close()
        self.bridge.close()
        for writer in self.connections:
            writer.close()
        self.signing.db.close()


async def run(pid):
    if os.name == 'nt':
        kernel = ctypes.WinDLL('kernel32')
        kernel.OpenProcess.restype = ctypes.c_void_p
        parent = ctypes.c_void_p(kernel.OpenProcess(0x100000, False, pid))
        if not parent.value:
            return

        def alive():
            return kernel.WaitForSingleObject(parent, 0) == 258
    else:
        def alive():
            return os.getppid() == pid

    relay = Relay(Signing(ROOT))
    test = os.environ.get('STREMIO_VIDEO_TEST')
    for left in range(10, -1, -1):  # the relay of a player that just crashed holds the port for a second
        try:
            await relay.start(LOCAL if test else '0.0.0.0', 0 if test else PORT)
            break
        except OSError:
            if not left:
                raise
            await asyncio.sleep(.3)
    ready = ROOT / f'remote-{pid}.json'
    try:
        private(ready, encode(dict(port=relay.local_port, token=relay.token, phone=relay.port)))
        while alive():
            await asyncio.sleep(1)
    finally:
        relay.close()
        ready.unlink(missing_ok=True)


# Windows' default loop closes a listening socket for good when a visitor resets while it is accepted.
LOOP = {'loop_factory': asyncio.SelectorEventLoop} if os.name == 'nt' else {}

if __name__ == '__main__':
    try:
        asyncio.run(run(int(sys.argv[1])), **LOOP)
    except Exception:
        sys.exit(1)  # mpv reports the failure in Settings without logging any request or secret
