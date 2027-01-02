"""Checks the hidden player's pipe without launching a player."""
import sys, tempfile
from io import BytesIO
from pathlib import Path
from queue import Queue
from threading import Thread
sys.path.insert(0, str(Path(__file__).parent))
from pictures import Player
from spare import end_together

player = Player.__new__(Player)
player.commands, player.answers, player.rest = Queue(), Queue(), b''


class Pipe(BytesIO):
    def write(self, data):
        return len(data)


player.pipe = Pipe(b'{"request_id":1,"error":"success"}\n{"event":"file-loaded"}\n{"unfinished":')
Thread(target=player.exchange, daemon=True).start()
assert player.do('loadfile', 'sample', until='file-loaded') is True
try:
    player.do('seek', 1)
except EOFError:
    pass
else:
    raise AssertionError('the pipe closed mid-message')
try:
    player.do('seek', 2, timeout=0.01)
except TimeoutError:
    pass
else:
    raise AssertionError('the pipe stayed silent')

if len(sys.argv) > 1:
    end_together()
    player = Player(sys.argv[1])
    try:
        assert player.do('loadfile', 'av://lavfi:color=s=128x72:d=4', until='file-loaded', timeout=10)
        assert player.do('seek', 1, 'absolute+keyframes', until='playback-restart', timeout=10)
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'sample.jpg'
            player.do('screenshot-to-file', str(file), 'video', timeout=10)
            assert file.read_bytes().startswith(b'\xff\xd8')
    finally:
        player.job.kill()
        player.job.wait()
print('all good')
