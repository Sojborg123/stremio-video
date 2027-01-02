"""Offline checks. Optionally pass the shared iPhone signing vectors as a JSON file."""
import asyncio
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import socket
import struct
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import remote

VECTORS = Path(sys.argv.pop(1)) if len(sys.argv) > 1 and sys.argv[1].endswith('.json') else None


def signed(key, method, path, body=b'', offset=0):
    stamp, nonce = str(int(time.time()) + offset), secrets.token_hex(16)
    msg = b'\n'.join([s.encode() for s in (method, path, stamp, nonce)] + [body])
    return {'x-time': stamp, 'x-nonce': nonce, 'x-sign': hmac.new(key, msg, hashlib.sha256).hexdigest()}


class TestPhone(unittest.IsolatedAsyncioTestCase):
    loop_factory = remote.LOOP.get('loop_factory')

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.relay = remote.Relay(remote.Signing(self.folder))
        self.key = self.relay.signing.key
        await self.relay.start(remote.LOCAL, 0)
        self.writers = []

    async def asyncTearDown(self):
        for writer in self.writers:
            writer.close()
        self.relay.close()
        await asyncio.sleep(.01)
        self.temp.cleanup()

    async def send(self, path, body=None, headers=None, local=False):
        port = self.relay.local_port if local else self.relay.port
        reader, writer = await asyncio.open_connection(remote.LOCAL, port)
        self.writers.append(writer)
        method = 'POST' if body is not None else 'GET'
        raw = remote.encode(body) if body is not None else b''
        if headers is None:
            headers = {'Origin': 'https://web.stremio.com', 'X-Page': self.relay.token} if local else signed(self.key, method, path, raw)
        head = [f'{method} {path} HTTP/1.1', f'Host: 127.0.0.1:{port}', f'Content-Length: {len(raw)}']
        head.extend(f'{k}: {v}' for k, v in headers.items())
        writer.write(('\r\n'.join(head) + '\r\n\r\n').encode() + raw)
        return reader

    async def read(self, reader, end=None):
        data = await asyncio.wait_for(reader.readuntil(end) if end else reader.read(), 3)
        for secret in (self.key, base64.urlsafe_b64encode(self.key).rstrip(b'='), self.relay.token.encode()):
            self.assertFalse(secret in data, 'secret in reply')
        return data

    async def test_clock_replay_restart(self):
        path = '/v1/home'
        headers = signed(self.key, 'GET', path, offset=120)
        check = self.relay.signing.check
        self.assertEqual(check('GET', path + '?', headers, b''), 'key')
        self.assertEqual(check('POST', path, headers, b''), 'key')
        self.assertEqual(check('GET', path, headers, b' '), 'key')
        self.assertIsNone(check('GET', path, headers, b''))
        reopened = remote.Signing(self.folder)
        self.assertEqual(reopened.check('GET', path, headers, b''), 'key')
        reopened.db.close()
        wrong = signed(self.key, 'GET', path, offset=-121)
        data = await self.read(await self.send(path, headers=wrong))
        self.assertIn(b'401', data)
        self.assertIn(b'"error":"time","now":', data)
        start = time.monotonic()
        data = await self.read(await self.send(path, headers={}))
        self.assertGreaterEqual(time.monotonic() - start, .3)
        self.assertIn(b'401', data)
        self.assertNotIn(b'now', data)

    @unittest.skipUnless(VECTORS, 'pass phone-line-vectors.json to check the shared vectors')
    async def test_vectors(self):
        data = json.loads(VECTORS.read_text(encoding='utf-8'))
        signing = self.relay.signing
        signing.key = base64.urlsafe_b64decode(data['key'] + '=')
        for row in data['vectors']:
            headers = {'x-' + field: row[field] for field in ('time', 'nonce', 'sign')}
            with patch('time.time', return_value=int(row['time'])):
                self.assertIsNone(signing.check(row['method'], row['path'], headers, row['body'].encode()))
            remote.command(row['method'], row['path'], row['body'].encode())

    async def test_limits(self):
        for action in (None, {}, {'do': 'seek', 'to': True}, {'do': 'step', 'by': -99999},
                       {'do': 'type', 'text': 'a' * 257}, {'do': 'key', 'key': 'delete'},
                       {'do': 'play', 'other': 2}, {'do': 'subs', 'id': '../1'}, {'do': 'volume', 'to': 101},
                       {'do': 'open', 'type': 'series', 'id': 'a/b'}, {'do': 'mute', 'on': 1}):
            with self.assertRaises(ValueError):
                remote.command('POST', '/v1/do', remote.encode(action))
        with self.assertRaises(ValueError):
            remote.command('POST', '/v1/do', b'{"do":"seek","to":NaN}')
        self.assertEqual(remote.command('GET', '/v1/search?q=%C3%B8%20a%2Bb', b'')['q'], 'ø a+b')
        self.assertIn(b'400', await self.read(await self.send('/v1/do', {'do': 'type', 'text': 'a' * 5000})))
        self.assertIn(b'503', await self.read(await self.send('/v1/home')))
        with self.assertRaises(OSError):
            await asyncio.start_server(self.relay.serve, remote.LOCAL, self.relay.port, reuse_address=False)

    async def test_phone_leaves_and_page_hangs(self):
        page = await self.send('/listen', {}, local=True)
        await self.read(page, b'false}\n')
        phone = await self.send('/v1/events')
        await self.read(phone, b'\r\n\r\n')
        await self.read(page, b'true}\n')
        self.writers[-1].close()
        await self.read(page, b'false}\n')
        self.assertFalse(self.relay.phones)
        waiting = await self.send('/v1/do', {'do': 'pause'})
        message = json.loads(await self.read(page, b'\n'))
        self.assertTrue(message['until'] > time.time() * 1000)
        data = await asyncio.wait_for(waiting.read(), 8)
        self.assertIn(b'503', data)
        self.assertFalse(self.relay.pending)

    async def test_resets_and_one_greedy_device(self):
        for port in (self.relay.port, self.relay.local_port):
            for _ in range(60):
                with socket.create_connection((remote.LOCAL, port)) as s:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('hh' if os.name == 'nt' else 'ii', 1, 0))
                await asyncio.sleep(0)
        await asyncio.sleep(.1)
        self.assertIn(b'503', await self.read(await self.send('/v1/home')))
        for _ in range(30):
            self.writers.append((await asyncio.open_connection(remote.LOCAL, self.relay.port))[1])
        await asyncio.sleep(.1)
        self.assertEqual(len(self.relay.connections), 12)

    async def test_damaged_files(self):
        for key, seen in ((b'', b'x' * 5000), (bytes(32), b''), (b'short', b'SQLite format 3\0' + b'x' * 5000)):
            with tempfile.TemporaryDirectory() as folder:
                folder = Path(folder)
                (folder / 'remote.key').write_bytes(key)
                (folder / 'remote-nonces.db').write_bytes(seen)
                signing = remote.Signing(folder)
                self.assertEqual(len(signing.key), 32)
                self.assertTrue(any(signing.key))
                self.assertEqual(signing.key, (folder / 'remote.key').read_bytes())
                headers = signed(signing.key, 'GET', '/v1/home')
                self.assertIsNone(signing.check('GET', '/v1/home', headers, b''))
                self.assertEqual(signing.check('GET', '/v1/home', headers, b''), 'key')
                signing.db.close()

    async def test_page_and_two_phones(self):
        for origin, token in [('null', 'wrong'), ('https://other.invalid', self.relay.token)]:
            data = await self.read(await self.send('/pair', {}, {'Origin': origin, 'X-Page': token}, True))
            self.assertIn(b'403', data)
        self.assertIn(b'400', await self.read(await self.send('/pair', {})))
        page = await self.send('/listen', {}, local=True)
        self.assertIn(b'"watch":false', await self.read(page, b'false}\n'))
        phones = []
        for _ in range(2):
            phones.append(await self.send('/v1/events'))
            self.assertIn(b'text/event-stream', await self.read(phones[-1], b'\r\n\r\n'))
            self.assertIn(b'"watch":true', await self.read(page, b'\n'))
        await self.read(await self.send('/answer', {'state': {'screen': 'page'}}, local=True))
        for phone in phones:
            self.assertIn(b'data: {"screen":"page"}', await self.read(phone, b'\n\n'))
        waiting = await self.send('/v1/do', {'do': 'pause'})
        action = json.loads(await self.read(page, b'\n'))
        self.assertEqual(action['action'], {'do': 'pause'})
        await self.read(await self.send('/answer', {'id': action['id'], 'result': {'ok': True}}, local=True))
        self.assertIn(b'{"ok":true}', await self.read(waiting))
        waiting = await self.send('/v1/home')
        await self.read(page, b'\n')
        new_page = await self.send('/listen', {}, local=True)
        await self.read(new_page, b'true}\n')
        self.assertIn(b'503', await self.read(waiting))
        for phone in phones:
            self.assertIn(b'closed', await self.read(phone, b'\n\n'))
        data = await self.read(await self.send('/forget', {}, local=True))
        self.assertEqual(len(json.loads(data.split(b'\r\n\r\n')[1])), 53)
        self.assertFalse(self.key == self.relay.signing.key)
        for phone in phones:
            self.assertFalse(await self.read(phone))
        self.assertIn(b'401', await self.read(await self.send('/v1/home')))
        if os.name != 'nt':
            self.assertEqual(self.relay.signing.path.stat().st_mode & 0o777, 0o600)


if __name__ == '__main__':
    unittest.main()
