"""How grainy is a video? Looks at pictures from six places of it, and there only at what is flat: detail is no noise.
    python grain.py ffmpeg file-or-link seconds width height   prints {"grain": 2.1, "level": 1}: 0 clean, 1 fine noise, 2 heavy noise, for "Remove noise and grain: Auto"."""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np

QUIET = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
SPOTS = (0.12, 0.26, 0.4, 0.55, 0.7, 0.84)   # not the songs and names at both ends
# Of 255 levels. Clean drawings and films measure 0 to 0.4, grain that can be seen from 1 on. What the compression took away already is not there any more.
LIGHT, STRONG = 0.9, 3.0
BLOCK = 16


def measure(picture):
    """The noise in a grey picture, in levels of 255. None if nearly all of it is black or white."""
    p = picture.astype(np.float32)
    # What is left of a picture after taking away everything that changes evenly (Immerkaer, 1996)
    rough = np.abs(4 * p[1:-1, 1:-1] - 2 * (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:]) + p[:-2, :-2] + p[:-2, 2:] + p[2:, :-2] + p[2:, 2:])
    h, w = (n // BLOCK * BLOCK for n in rough.shape)
    blocks = lambda a: a[:h, :w].reshape(h // BLOCK, BLOCK, w // BLOCK, BLOCK).mean((1, 3))
    light, noise = blocks(p[1:-1, 1:-1]), blocks(rough) * (np.pi / 2) ** 0.5 / 6
    seen = noise[(light > 30) & (light < 220)]
    return float(np.percentile(seen, 20)) if seen.size > 0.05 * noise.size else None   # the flattest fifth


def look(ffmpeg, source, at, size):
    """One whole picture of the file near that time, as it was stored."""
    w, h = size
    out = subprocess.run([ffmpeg, '-v', 'error', '-noaccurate_seek', '-ss', f'{at:.1f}', '-i', source, '-an', '-sn', '-frames:v', '1', '-vf', f'scale={w}:{h}:flags=neighbor,format=gray', '-f', 'rawvideo', '-'],
                         capture_output=True, stdin=subprocess.DEVNULL, creationflags=QUIET, timeout=40).stdout
    return np.frombuffer(out, np.uint8).reshape(h, w) if len(out) == w * h else None


def grain(ffmpeg, source, duration, size):
    def one(spot):
        try:
            picture = look(ffmpeg, source, duration * spot, size)
            return None if picture is None else measure(picture)
        except subprocess.TimeoutExpired:
            return None
    with ThreadPoolExecutor(3) as pool:
        found = [g for g in pool.map(one, SPOTS) if g is not None]
    return float(np.median(found)) if len(found) >= 3 else None


def level(amount):
    return 0 if amount is None or amount < LIGHT else 1 if amount < STRONG else 2


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).parent))
    from spare import end_together, spare
    if sys.platform == 'win32':
        end_together()
        spare(Path(__file__).parent)
    amount = grain(sys.argv[1], sys.argv[2], float(sys.argv[3]), (int(sys.argv[4]), int(sys.argv[5])))
    print(json.dumps({'grain': amount and round(amount, 2), 'level': level(amount)}))
