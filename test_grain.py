"""python test_grain.py   Noise counts, detail does not."""
import numpy as np
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))   # the bundled Python does not look next to the script
import grain
rng = np.random.default_rng(1)
y, x = np.mgrid[:1080, :1920]
drawing = 120 + 60 * np.sin(x / 400) * np.cos(y / 300)                     # soft light
drawing[200:700, 300:1100] = 90                                            # a flat shape with hard edges
busy = (x // 3 + y // 5) % 2 * 90 + 70                                     # and a wall of bricks
drawing[700:, 1200:] = busy[700:, 1200:]
shot = lambda sigma, light=1: np.clip(drawing * light + rng.normal(0, sigma, drawing.shape), 0, 255).astype(np.uint8)
found = {s: grain.measure(shot(s)) for s in (0, 0.5, 2, 5)}
assert found[0] < 0.4 and abs(found[2] - 2) < 0.4 and abs(found[5] - 5) < 0.8, found
assert [grain.level(found[s]) for s in found] == [0, 0, 1, 2], found
assert grain.measure(shot(2, 0.05)) is None, 'a dark picture tells nothing'
pictures = iter([shot(0, 0.05), shot(2), None, shot(2), shot(2), shot(5)])
grain.look = lambda *_: next(pictures)
grain.ThreadPoolExecutor = type('Pool', (), {'__init__': lambda s, n: None, '__enter__': lambda s: s, '__exit__': lambda s, *a: None, 'map': lambda s, f, l: map(f, l)})
assert grain.level(grain.grain('', '', 100, (1920, 1080))) == 1, 'one noisy or black place does not decide'
pictures = iter([shot(2), None, None, None, None, shot(2)])
assert grain.grain('', '', 100, (1920, 1080)) is None and grain.level(None) == 0, 'too little to tell'
print('all good')
