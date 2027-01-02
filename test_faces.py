"""Checks faces.py without its networks: who is named, who is not, and that a face is turned to the right place."""
import sys, tempfile
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import numpy as np
from PIL import Image
import faces as f

unit = lambda *v: np.array(v, float) / np.linalg.norm(v)
a, b, c = unit(1, 0, 0, 0), unit(0, 1, 0, 0), unit(0, 0, 1, 0)
people = [[a], [b, unit(0, 1, 1, 0)], [c]]
names = lambda faces: [x and x[0] for x in f.who(faces, people)]
assert names([a, b]) == [0, 1]
assert names([unit(0, 0, 0, 1)]) == [None]                      # a stranger
assert names([unit(0.3, 0, 0, 1)]) == [None]                    # not alike enough
assert names([unit(1, 0.97, 0, 0)]) == [None]                   # as much like one as like the other
assert names([unit(1, 0, 0, 0.2), a]) == [None, 0]              # nobody is there twice: the one that is more alike
assert names([]) == [] and f.who([a], []) == [None]

# Five dots where the eyes, the nose and the mouth are, turned and large: afterwards they are where the network wants them
turn, size = 0.4, 3.0
marks = (f.PLACES - 56) @ np.array([[np.cos(turn), np.sin(turn)], [-np.sin(turn), np.cos(turn)]]) * size + [400, 300]
picture = np.zeros((600, 800, 3), np.uint8)
for x, y in marks:
    picture[round(y) - 7:round(y) + 8, round(x) - 7:round(x) + 8] = 255
eyes, seen = f.Eyes.__new__(f.Eyes), []
class Net:
    def run(self, _, given):
        seen.append(next(iter(given.values()))[0])
        return [np.ones((1, 4))]
eyes.know, eyes.ask = Net(), 'x'
eyes.numbers(Image.fromarray(picture), marks)
for x, y in f.PLACES:
    spot = seen[0][0, round(y) - 1:round(y) + 2, round(x) - 1:round(x) + 2]
    assert spot.mean() > 0.5, (x, y, spot.mean())
assert np.allclose(seen[1], seen[0][:, :, ::-1])
assert (seen[0][0] > 0).mean() < 0.03                           # and there is nothing else

# A new screenshot may appear as soon as the old one has been claimed.
with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    asked = folder / 'ask.png'
    Image.new('RGB', (8, 8), 'red').save(asked)
    open_image = Image.open

    def next_picture(file):
        Image.new('RGB', (8, 8), 'blue').save(asked)
        return open_image(file)

    with patch.object(f.Image, 'open', next_picture):
        assert f.take(asked).getpixel((0, 0)) == (255, 0, 0)
    assert f.take(asked).getpixel((0, 0)) == (0, 0, 255) and not list(folder.iterdir())
    Image.new('RGB', (8, 8)).save(folder / 'ask-123.png')
    with patch.object(f, 'spare'), patch.object(f, 'cast', return_value=[]), patch.object(f, 'Eyes', return_value=SimpleNamespace(faces=lambda *_: [])), patch.object(f.time, 'time', side_effect=[0, 0, 0, 601]):
        f.main('tt1', folder)
    assert f.json.loads((folder / 'answer.json').read_text('utf-8'))['request'] == '123'
    with patch.object(f, 'HOME', folder):
        cast = folder / 'cast/tt1.json'
        cast.parent.mkdir()
        cast.write_text('{"unfinished":')
        assert f.cast('tt1', lambda _: b'{"results":{"bindings":[]}}') == []
        kept = folder / 'people/example.npy'
        kept.parent.mkdir()
        kept.write_bytes(b'\x93NUMPY')
        image = BytesIO()
        Image.new('RGB', (8, 8)).save(image, 'PNG')
        eyes = SimpleNamespace(faces=lambda *_: [(1, None, None)], numbers=lambda *_: np.ones(512))
        with patch.object(Path, 'replace', side_effect=OSError('disk full')):
            assert f.learn({'photos': ['example']}, eyes, lambda _: image.getvalue())[0].sum() == 512
        assert kept.read_bytes() == b'\x93NUMPY' and not list(kept.parent.glob('*.tmp'))
        assert f.learn({'photos': ['example']}, eyes, lambda _: image.getvalue())[0].sum() == 512
        assert np.load(kept).sum() == 512
with patch.object(f, 'curl', return_value=SimpleNamespace(stdout=b'', stderr=b'000', returncode=6)) as curl, patch.object(f.time, 'sleep'):
    fetch = f.Fetch()
    assert not any(fetch('offline') for _ in range(150)) and curl.call_count == 3
with patch.object(f.time, 'sleep'), patch.object(f, 'curl', side_effect=[SimpleNamespace(stdout=b'', stderr=b'500', returncode=22)] * 3 +
                                                                   [SimpleNamespace(stdout=b'photo', stderr=b'200', returncode=0)]):
    fetch = f.Fetch()
    assert fetch('broken photo') == b'' and fetch('next photo') == b'photo'
print('all good')
