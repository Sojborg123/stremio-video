"""update.py with a stand-in for GitHub on 127.0.0.1, a stand-in installer and a stand-in Stremio, which really run. Needs Windows, for its C# compiler.
Nothing that people get can change the address: only this file does, from outside."""
import contextlib, ctypes, errno, hashlib, http.server, io, json, os, plistlib, re, shutil, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update

CSC = Path(os.environ['SYSTEMROOT'], 'Microsoft.NET/Framework64/v4.0.30319/csc.exe')
PROGRAM = r'''
using System; using System.Diagnostics; using System.IO; using System.Text.RegularExpressions; using System.Threading;
class P { static int Main() {
    string me = Process.GetCurrentProcess().MainModule.FileName, at = Path.GetDirectoryName(me);
    if (Path.GetFileName(me) == "Stremio.exe") {
        File.AppendAllText(Path.Combine(at, "opened.txt"), "opened\n");
        for (int i = 0; i < 600 && !File.Exists(Path.Combine(at, "close.txt")); i++) Thread.Sleep(50);
        return 0;
    }
    string dir = Regex.Match(Environment.CommandLine, "/DIR=\"([^\"]+)\"").Groups[1].Value, held = "held";
    try { File.Open(me, FileMode.Open, FileAccess.Write, FileShare.ReadWrite).Close(); held = "open"; } catch (Exception) { }
    try { File.Move(me, me + "x"); held = "open"; } catch (Exception) { }
    File.WriteAllText(Path.Combine(dir, "ran.txt"), held + "\n" + Environment.CommandLine);
    string[] what = File.ReadAllText(Path.Combine(dir, "do.txt")).Split(' ');
    if (what[0] == "hang") { Thread.Sleep(25000); return 0; }
    if (what[1] != "") File.WriteAllText(Path.Combine(dir, "version.txt"), what[1] + "\n");
    if (what[0] == "0") { File.Delete(Path.Combine(dir, "stremio", "close.txt")); Process.Start(Path.Combine(dir, "stremio", "Stremio.exe")); }
    return int.Parse(what[0]);
} }'''
# What begin() copies and runs: the real update.py, with other addresses
WRAPPER = '''import importlib.util, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location('update_real', {real!r}); u = importlib.util.module_from_spec(spec); spec.loader.exec_module(u)
import re
u.SCRIPT = Path(__file__).resolve(); u.HERE = Path({here!r}); u.PLACE = Path({place!r})
u.API, u.FILES, u.SCHEME, u.HOSTS = {api!r}, {files!r}, 'http', re.compile(re.escape({host!r}))
{more}
u.main(*sys.argv[1:])
'''


class Job:
    """As the shell of Stremio has one: all that it starts ends with it, but for what asks to leave"""
    def __init__(self):
        self.k = ctypes.WinDLL('kernel32', use_last_error=True)
        self.k.CreateJobObjectW.restype = ctypes.c_void_p
        self.job = ctypes.c_void_p(self.k.CreateJobObjectW(None, None))
        limits = (ctypes.c_uint32 * 36)(); limits[4] = 0x2000 | 0x800   # JOBOBJECT_EXTENDED_LIMIT_INFORMATION: end with the job, may leave
        assert self.k.SetInformationJobObject(self.job, 9, limits, ctypes.sizeof(limits)), ctypes.get_last_error()

    def start(self, order, **more):
        p = subprocess.Popen(order, **more)
        assert self.k.AssignProcessToJobObject(self.job, ctypes.c_void_p(int(p._handle))), ctypes.get_last_error()
        return p

    def end(self): self.k.TerminateJobObject(self.job, 1)


class GitHub(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_): pass

    def do_GET(self):
        s = self.server
        s.asked.append((self.path, dict(self.headers)))
        if self.path == '/latest':
            body = json.dumps(s.release).encode()
            etag = f'W/"{hashlib.md5(body).hexdigest()}"'
            if self.headers.get('If-None-Match') == etag:
                self.send_response(304); self.end_headers(); return
            self.send_response(s.status); self.send_header('ETag', etag)
        elif self.path.startswith('/files/'):
            self.send_response(302); self.send_header('Location', s.where); self.send_header('Content-Length', '0'); self.end_headers(); return
        else:
            body = s.file
            self.send_response(200)
        self.send_header('Content-Length', str(len(body) + (s.cut if self.path == '/real' else 0))); self.end_headers()
        self.wfile.write(body)


class Update(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = Path(tempfile.mkdtemp(prefix='update test '))
        (cls.tools / 'p.cs').write_text(PROGRAM)
        subprocess.run([CSC, '/nologo', '/target:winexe', f'/out:{cls.tools / "p.exe"}', cls.tools / 'p.cs'], check=True, stdout=subprocess.DEVNULL, creationflags=0x08000000)
        cls.program = (cls.tools / 'p.exe').read_bytes()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tools, ignore_errors=True)

    def setUp(self):
        self.all = Path(tempfile.mkdtemp(prefix='update test '))   # with a space, as in "Stremio Custom"
        self.here, self.place = self.all / 'the program', self.all / 'place'
        (self.here / 'stremio').mkdir(parents=True)
        (self.here / 'version.txt').write_text('2.0.0\n')
        (self.here / 'settings.json').write_text('mine')
        self.web = s = http.server.ThreadingHTTPServer(('127.0.0.1', 0), GitHub)
        self.host = f'127.0.0.1:{s.server_port}'
        s.asked, s.status, s.where, s.cut, s.file = [], 200, f'http://{self.host}/real', 0, self.program
        s.release = self.release('2.1.0')
        threading.Thread(target=s.serve_forever, daemon=True).start()
        for name, value in {'HERE': self.here, 'PLACE': self.place, 'API': f'http://{self.host}/latest', 'FILES': f'http://{self.host}/files', 'SCHEME': 'http', 'HOSTS': re.compile(re.escape(self.host))}.items():
            p = patch.object(update, name, value); p.start(); self.addCleanup(p.stop)
        self.addCleanup(self.end)

    def end(self):
        self.web.shutdown(); self.web.server_close()
        for _ in range(100):
            with contextlib.suppress(OSError): (self.here / 'stremio/close.txt').write_text('')   # each time, as the next line takes it away
            time.sleep(0.1)
            shutil.rmtree(self.all, ignore_errors=True)
            if not self.all.exists(): return
        self.fail('something still runs in the folder')

    def release(self, version, **more):
        return {'tag_name': 'v' + version, 'draft': False, 'prerelease': False, 'body': '## New\n- **Good** [things](https://x.org)\n<script>bad</script>',
                'assets': [{'name': 'other.exe'}, {'name': update.NAME, 'state': 'uploaded', 'size': len(self.program), 'digest': 'sha256:' + hashlib.sha256(self.program).hexdigest(), 'browser_download_url': 'https://evil.example/x.exe', **more}]}

    def look(self, *now):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            update.main('look', *now)
        return json.loads(out.getvalue())

    def load(self, **new):
        folder = Path(tempfile.mkdtemp(dir=self.all)) / 'file'
        return update.load({'version': '2.1.0', 'size': len(self.program), **new}, folder, lambda part: None)

    def fails(self, words, what, *args, **more):
        with self.assertRaises(update.Failed) as why: what(*args, **more)
        self.assertIn(words, str(why.exception))

    # ---- looking
    def test_what_is_offered(self):
        found = self.look()
        self.assertEqual((found['ready'], found['version'], found['news']), ('2.1.0', '2.0.0', 'New\n• Good things\nbad'))
        self.assertEqual(self.look()['ready'], '2.1.0')
        (_, first), (_, second) = self.web.asked
        self.assertNotIn('If-None-Match', first); self.assertIn('If-None-Match', second)   # the second answer was "not changed"
        self.assertEqual(first['User-Agent'], 'Stremio-Custom')
        self.assertEqual(set(first), {'Host', 'User-Agent', 'Accept'})   # nothing about the user

    def test_what_is_not_offered(self):
        for what in (self.release('2.0.0'), self.release('1.9.9'), self.release('2.1.0', digest=None), self.release('2.1.0', digest='md5:1'), self.release('2.1.0', size=update.LIMIT + 1), self.release('2.1.0', state='new'),
                     self.release('2.1.0', name='x.exe'), {**self.release('2.1.0'), 'draft': True}, {**self.release('2.1.0'), 'prerelease': True}, self.release('2.1.0/../../x'), self.release('2.1')):
            self.web.release = what
            self.assertIsNone(self.look()['ready'], what)
        self.web.release = self.release('2.0.10'); self.assertEqual(self.look()['ready'], '2.0.10')
        self.web.release = self.release('10.0.0'); self.assertEqual(self.look()['ready'], '10.0.0')

    def test_no_answer(self):
        self.web.status = 500
        self.assertIsNone(self.look()['problem'])   # only who asks is told
        self.assertEqual(self.look('now')['problem'], 'GitHub did not answer.')
        with patch.object(update, 'API', 'http://127.0.0.1:1/latest'): self.assertEqual(self.look('now')['problem'], 'GitHub did not answer.')
        self.web.status, self.web.release = 200, ['?']
        self.assertEqual(self.look('now')['problem'], 'GitHub did not answer.')
        (self.here / 'version.txt').unlink(); self.assertIn('version.txt', self.look()['problem'])

    def test_leftovers_go(self):
        for name, age in (('run-old', 3600), ('run-new', 0)):
            (self.place / name).mkdir(parents=True); (self.place / name / 'half').write_text('x'); os.utime(self.place / name, (time.time() - age,) * 2)
        (self.here / 'update.json').write_text('{"doing": "loading", "say": "Updated to 2.0.0"}')
        found = self.look()
        self.assertEqual((found['doing'], found['say'], self.look()['say']), (None, 'Updated to 2.0.0', None))   # said once
        self.assertEqual([p.name for p in self.place.glob('run-*')], ['run-new'])

    # ---- loading
    def test_good_file(self):
        file = self.load()
        with update.checked(file, {'sha': hashlib.sha256(self.program).hexdigest()}):
            for change in (lambda: open(file, 'r+b'), file.unlink, lambda: file.rename(self.all / 'x')):
                self.assertRaises(PermissionError, change)

    def test_bad_files(self):
        self.fails('not the one', update.checked, self.load(), {'sha': '0' * 64})
        file = self.load(); (file.parent / 'version.dll').write_text('x')
        self.fails('not the one', update.checked, file, {'sha': hashlib.sha256(self.program).hexdigest()})
        self.fails('larger', self.load, size=len(self.program) - 1)
        self.web.cut = 1000; self.fails('broke off', self.load); self.web.cut = 0

    def test_other_places(self):
        for where in ('http://evil.example/x', f'https://{self.host}/real', f'http://u@{self.host}/real', f'http://{self.host}.evil.example/', 'file:///C:/Windows/notepad.exe', f'http://evil.example\\@{self.host}/'):
            self.web.where = where; self.fails('not its own', self.load)
        self.web.where = '/files/again'; self.fails('one address to the next', self.load)
        real = re.compile(r'github\.com|[a-z0-9-]+\.githubusercontent\.com')
        for host, good in {'github.com': 1, 'release-assets.githubusercontent.com': 1, 'github.com.evil.example': 0, 'evilgithubusercontent.com': 0, 'github.com:81': 0}.items(): self.assertEqual(bool(real.fullmatch(host)), bool(good), host)

    def test_what_people_get(self):   # the addresses in the file itself
        text = (Path(update.__file__)).read_text('utf-8')
        self.assertIn("API = 'https://api.github.com/repos/Sojborg123/stremio-video/releases/latest'", text)
        self.assertIn("FILES = 'https://github.com/Sojborg123/stremio-video/releases/download'", text)
        self.assertIn(r"SCHEME, HOSTS = 'https', re.compile(r'github\.com|[a-z0-9-]+\.githubusercontent\.com')", text)

    def test_full_disk(self):
        with patch.object(update.shutil, 'disk_usage', lambda _: shutil._ntuple_diskusage(9, 9, 9)): self.fails('not enough room', self.load)
        class Full(io.BytesIO):
            def write(self, _): raise OSError(errno.ENOSPC, 'No space left on device')
        with patch.object(update, 'open', lambda *_: Full(), create=True), self.assertRaises(OSError) as why: self.load()
        self.assertEqual(update.reason(why.exception), update.FULL)

    # ---- all of it, in processes of its own
    def run_it(self, do, more='', times=1, close=True):
        (self.here / 'do.txt').write_text(do)
        (self.here / 'update.py').write_text(WRAPPER.format(real=str(Path(update.__file__)), here=str(self.here), place=str(self.place), api=update.API, files=update.FILES, host=self.host, more=more))
        exe = self.here / 'stremio/Stremio.exe'; exe.write_bytes(self.program)
        self.job = Job(); self.addCleanup(self.job.end)
        self.stremio = self.job.start([exe])
        for n in range(times): self.assertEqual(self.job.start([sys.executable, '-B', self.here / 'update.py', 'update', str(self.stremio.pid), f'r{n}'], creationflags=0x08000000, **update.SILENT).wait(20), 0)
        ready = self.until(lambda: (s := update.known()) and s.get('run') and (s.get('doing') == 'ready' or times == 1 and not s.get('doing')) and s)
        if ready['doing'] and close: self.close(); self.until(lambda: not update.known().get('doing'))
        return ready

    def close(self):
        (self.here / 'stremio/close.txt').write_text(''); self.stremio.wait(10); self.job.end(); (self.here / 'stremio/close.txt').unlink(missing_ok=True)

    def until(self, what, seconds=30):
        end = time.time() + seconds
        while time.time() < end:
            if found := what(): return found
            time.sleep(0.05)
        self.fail(f'nothing happened: {update.known()}')

    def opened(self, times):
        self.until(lambda: (self.here / 'stremio/opened.txt').read_text().count('opened') >= times); time.sleep(0.5)
        self.assertEqual((self.here / 'stremio/opened.txt').read_text().count('opened'), times)

    def test_an_update(self):
        self.look()
        self.assertEqual(self.run_it('0 2.1.0', close=False)['doing'], 'ready')
        time.sleep(0.5); self.assertFalse((self.here / 'ran.txt').exists())   # not while Stremio is open
        self.close(); self.opened(2)
        held, line = (self.here / 'ran.txt').read_text().split('\n')
        self.assertEqual(held, 'held')
        self.assertTrue(line.endswith(f'{update.NAME}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOCANCEL /DIR="{self.here}" /UPDATE=1 /LOG="{self.here}\\update.log"'), line)
        found = self.look()
        self.assertEqual((found['say'], found['version'], found['ready']), ('Updated to 2.1.0', '2.1.0', None))
        self.assertEqual((self.here / 'settings.json').read_text(), 'mine')
        self.assertEqual(list(self.place.rglob('*Setup.exe')), [])

    def test_the_installer_fails(self):
        self.run_it('5 '); self.opened(2)
        self.assertEqual(self.look()['say'], 'The update did not work: the installer stopped with error 5.'); self.assertEqual(update.installed(), '2.0.0')

    def test_the_installer_hangs(self):
        self.run_it('hang ', 'u.PATIENCE = 1'); self.opened(2)
        self.assertEqual(self.look()['say'], 'The update did not work: the installer did not finish.'); self.assertEqual(update.installed(), '2.0.0')

    def test_windows_shuts_down(self):
        self.run_it('0 2.1.0', 'u.shutting_down = lambda: True'); time.sleep(1)
        self.assertFalse((self.here / 'ran.txt').exists()); self.opened(1); self.assertIsNone(self.look()['say'])
        self.assertFalse(update.shutting_down())

    def test_a_link_to_the_file(self):
        import _winapi
        file, new = self.load(), {'sha': hashlib.sha256(self.program).hexdigest()}
        update.checked(file, new).close()
        _winapi.CreateJunction(str(file.parent), str(self.all / 'link'))
        self.fails('not the one', update.checked, self.all / 'link' / file.name, new)
        (self.all / 'link').rmdir()

    def test_the_installer_did_nothing(self):
        self.run_it('0 '); self.opened(3)   # the stand-in opens one itself too. The real Stremio then only comes to the front
        self.assertEqual(self.look()['say'], 'The update did not work: the new files did not arrive.')

    def test_a_wrong_file(self):
        self.web.release = self.release('2.1.0', digest='sha256:' + '0' * 64)
        found = self.run_it('0 2.1.0')
        self.assertEqual((found['doing'], found['problem']), (None, 'The update did not work: the file is not the one that was published.'))
        self.opened(1); self.assertIsNone(self.stremio.poll()); self.assertFalse((self.here / 'ran.txt').exists())
        self.assertEqual(list(self.place.rglob('*Setup.exe')), [])

    def test_never_an_older_one(self):
        self.web.release = self.release('1.9.0')
        self.assertIn('no newer version', self.run_it('0 1.9.0')['problem'])
        self.assertEqual([p for p, _ in self.web.asked], ['/latest'])

    def test_stremio_closes_while_it_loads(self):
        slow = "import time; load = u.load\ndef later(new, folder, step): time.sleep(2); step(0.5); return load(new, folder, step)\nu.load = later"
        (self.here / 'stremio/close.txt').write_text('')
        self.assertEqual(self.run_it('0 2.1.0', slow)['doing'], None)
        self.assertFalse((self.here / 'ran.txt').exists()); self.opened(1)   # the user closed it, so it stays closed

    def test_two_at_once(self):
        self.run_it('0 2.1.0', "alone = u.alone; u.alone = lambda _: alone(0)", times=2)
        self.opened(2)
        self.assertEqual(sum(p == '/real' for p, _ in self.web.asked), 1)

    # ---- Mac, with stand-ins for its programs
    def test_mac(self):
        app, disk_app = self.all / 'Applications/Stremio Custom.app', 'Stremio Custom.app'
        def make(at, bundle, version):
            (at / 'Contents').mkdir(parents=True); (at / 'Contents/Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier': bundle, 'CFBundleShortVersionString': version}))
        make(app, 'org.ours', '2.0.0')
        def run(order, check=False, **_):
            did.append(Path(order[0]).name + (' ' + order[1] if 'hdiutil' in order[0] else ''))
            if 'attach' in order: make(Path(order[6]) / disk_app, *inside)
            if 'ditto' in order[0]: shutil.copytree(order[1], order[2])
            if 'codesign' in order[0] and broken: raise subprocess.CalledProcessError(1, order)
        version = lambda a: plistlib.loads((a / 'Contents/Info.plist').read_bytes())['CFBundleShortVersionString']
        for n, (inside, broken) in enumerate(((('org.other', '2.1.0'), 0), (('org.ours', '2.0.5'), 0), (('org.ours', '2.1.0'), 1))):
            did = []; self.fails('', update.mac_copy, self.all / f'bad{n}/file/x.dmg', {'version': '2.1.0'}, app, run=run) if (self.all / f'bad{n}/file').mkdir(parents=True) is None else None
            self.assertEqual(did[-1], 'hdiutil detach'); self.assertEqual([p.name for p in app.parent.iterdir()], [app.name])
        inside, broken, did = ('org.ours', '2.1.0'), 0, []
        (self.all / 'good/file').mkdir(parents=True)
        fresh = update.mac_copy(self.all / 'good/file/x.dmg', {'version': '2.1.0'}, app, run=run)
        self.assertEqual(did, ['hdiutil attach', 'codesign', 'ditto', 'hdiutil detach']); self.assertEqual(version(app), '2.0.0')
        self.assertRaises(OSError, update.mac_swap, self.all / 'missing.app', app); self.assertEqual(version(app), '2.0.0')   # the old one is back
        update.mac_swap(fresh, app); self.assertEqual(version(app), '2.1.0'); self.assertEqual([p.name for p in app.parent.iterdir()], [app.name])


if __name__ == '__main__':
    unittest.main()
