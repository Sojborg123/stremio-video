"""Checks best.py without a graphics card, with stand-ins for the two networks: extra/torch/python.exe test_best.py"""
import sys, tempfile
from fractions import Fraction
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import av, best, numpy as np, torch
best.ENCODER, best.FORMAT, best.OPTIONS, best.PIECE, best.DEVICE = 'ffv1', 'yuv420p10le', {}, 24, 'cpu'
W, H, calls = 320, 180, []


def drawing(n):
    """A square that moves, a held drawing (frames 30 to 39) and another scene from frame 60 on."""
    x = np.full((H, W, 3), (40, 90, 160) if n < 60 else (200, 180, 60), np.uint8)
    at = 10 + 3 * (30 if 30 <= n < 40 else n)
    x[60:110, at:at + 50] = (230, 60, 40)
    return x


def green(a, b):
    """Leaves a mark, to tell which pictures the network drew."""
    calls.append(1)
    if len(calls) == crash:
        raise KeyboardInterrupt
    return torch.tensor([0, 1, 0]).view(1, 3, 1, 1).expand_as(a).float()


def read(file):
    with av.open(str(file)) as video:
        return [(f.pts, f.to_ndarray().astype(int) * (4 if f.format.name == 'yuv420p' else 1)) for f in video.decode(video=0)]   # all in 10 bits


with tempfile.TemporaryDirectory() as folder:
    source, times = Path(folder, 'in.mkv'), [round(n * 1001 / 24) + (5000 if n >= 80 else 0) for n in range(100)]   # after frame 79, five seconds were left out
    with av.open(str(source), 'w') as out:
        s = out.add_stream('ffv1', rate=Fraction(24000, 1001))
        c = s.codec_context
        c.width, c.height, c.pix_fmt, c.time_base, c.gop_size = W, H, 'yuv420p', Fraction(1, 1000), 10
        for n, t in enumerate(times):
            frame = av.VideoFrame.from_ndarray(drawing(n), format='rgb24').reformat(format='yuv420p', src_colorspace='ITU709', dst_colorspace='ITU709')
            frame.pts, frame.time_base = t, Fraction(1, 1000)
            out.mux(s.encode(frame))
        out.mux(s.encode())
    results = []
    for crash in (0, 50):   # once in one go, once with a crash on the way
        calls.clear()
        target = Path(folder, f'out{crash}.mkv')
        go = lambda: best.main(str(source), str(target), 'smooth', networks=lambda noise, smooth: (None, green))
        try:
            go()
        except KeyboardInterrupt:
            assert not target.exists() and len(list(Path(f'{target}.parts').glob('*.mkv'))) == 2
            go()
            assert 49 < len(calls) < 49 + 87   # it did not begin all over again
        results.append(read(target))
    a, b = results
    assert [t for t, _ in a] == sorted(times + [(x + y) // 2 for n, (x, y) in enumerate(zip(times, times[1:])) if n != 79]), 'the times'
    assert [t for t, _ in b] == [t for t, _ in a] and all((x == y).all() for (_, x), (_, y) in zip(a, b)), 'the same after a crash'
    shown, first = dict(a), dict(read(source))
    assert all((shown[t] == first[t]).all() for t in times), 'the frames that were there already stay as they were'
    kinds = ''
    for n, (x, y) in enumerate(zip(times, times[1:])):
        if n != 79:
            middle = shown[(x + y) // 2]
            kinds += 'n' if np.ptp(middle[:H]) < 4 else 's' if (middle == first[x]).all() else '?'
    assert kinds == 'n' * 30 + 's' * 9 + 'n' * 20 + 's' + 'n' * 38, kinds   # the network draws all but the held drawing and the change of scene
    best.main(str(source), str(Path(folder, 'clean.mkv')), 'noise', networks=lambda noise, smooth: (lambda x: x, None))
    clean = read(Path(folder, 'clean.mkv'))
    assert [t for t, _ in clean] == times and all(abs(x - first[t]).mean() < 1 for t, x in clean), 'the colors survive the way there and back'

# Only what is new gets cleaned, also when the grain of each picture is another. This stand-in for the network rounds the grain away.
widths, grain = [], torch.Generator().manual_seed(1)
def rounded(x):
    widths.append(x.shape[-1])
    return (x * 5).round() / 5
def shown(drawing):
    before = len(widths)
    return go((drawing + 0.016 * torch.randn(drawing.shape, generator=grain)).clamp(0, 1)), widths[before:]
go, scene = best.only_new(rounded), torch.zeros(1, 3, 720, 1280).add_(0.4)
scene[..., 300:, 200:900] = 0.8
first, runs = shown(scene)
assert runs == [1280] and torch.allclose(first, scene), runs
for _ in range(5):
    again, runs = shown(scene)
    assert not runs and again is first, 'a held drawing'
mouth = scene.clone()
mouth[..., 400:409, 1000:1024] = 0.2
talks, runs = shown(mouth)
assert runs == [1024] and torch.allclose(talks, mouth) and torch.allclose(first, scene), 'a mouth that opens'
both = scene.clone()   # the mouth closes, and on the other side something appears
both[..., 500:502, 100:140] = 0.2
assert shown(both)[1] == [1280] and shown(both)[1] == [], 'movement at both ends'
assert shown(both + 0.002)[1] == [1280], 'a fade'
assert shown(scene.flip(-1))[1] == [1280], 'another scene'

# Smooth motion only touches what moves, and sees what is around it.
def mark(a, b):
    widths.append(tuple(a.shape[-2:]))
    return torch.ones_like(a)
moving = torch.zeros(68, 120, dtype=bool)
moving[30:32, 60:62] = True
middle = best.halfway(mark, torch.zeros(1, 3, 1080, 1920), torch.zeros(1, 3, 1080, 1920), moving)
at = middle[0, 0].nonzero()
assert widths[-1] == (576, 576) and (at.min(0).values <= torch.tensor([320, 800])).all() and (at.max(0).values >= torch.tensor([672, 1152])).all() and middle.sum() == 3 * 576 * 576, (widths[-1], at.min(0), at.max(0))
moving[0, 0] = moving[67, 119] = True
assert best.halfway(mark, middle, middle, moving).min() == 1 and widths[-1] == (1080, 1920)
print('all good')
