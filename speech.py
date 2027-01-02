"""Hears when people speak, also over music, and when someone sings. The network is in speech.npz, see installer/speech.py."""
from pathlib import Path
from functools import lru_cache
import numpy as np

PER_SECOND = 25   # how often the network says something
# How surely someone speaks, averaged over a second: from SURE on it counts, and then for as long as it is above MAYBE. In 144 songs of all kinds, one in fifty is
# taken for speech within ten seconds. Of single sentences that are as loud as the song, it hears seven in ten, and nearly all that are twice as loud.
SURE, MAYBE, MARGIN = 0.2, 0.08, 0.3   # MARGIN: seconds to leave before and after
STEPS = (1, 1), (2, 2), (2, 1), (1, 1), (1, 1), (2, 1), (1, 1), (2, 1), (1, 1), (1, 1), (2, 1), (1, 1), (1, 1), (1, 1), (2, 1)   # of its blocks, over pitch and time


def mix(x, w, name):
    layers, pitch, time = x.shape
    return (w[name] @ x.reshape(layers, -1)).reshape(-1, pitch, time) + w[name + 'b'][:, None, None]


def spread(x, w, name, steps):
    """Each layer by itself, with its neighbours in pitch and time."""
    kernel, (up, on) = w[name], steps
    size = kernel.shape[1]
    x = np.pad(x, ((0, 0), (size // 2, size // 2), (size // 2, size // 2)))
    high, long = x.shape[1] - size + 1, x.shape[2] - size + 1
    y = np.tile(w[name + 'b'][:, None, None], (1, (high - 1) // up + 1, (long - 1) // on + 1))
    part = np.empty_like(y)
    for i in range(size):
        for j in range(size):
            y += np.multiply(kernel[:, i, j, None, None], x[:, i:i + high:up, j:j + long:on], out=part)
    return y


def hard(x):
    return x * np.clip(x + 3, 0, 6) / 6


def soft(x):
    return 1 / (1 + np.exp(-x))


def network(x, w):
    """128 bands of pitch x times -> how surely each of its labels is heard, four times less often."""
    x = hard(spread(x[None], w, '0', (2, 2)))
    for i, steps in enumerate(STEPS, 1):
        bend = hard if i > 6 else lambda y: np.maximum(y, 0)
        y = bend(mix(x, w, f'{i}widen')) if f'{i}widen' in w else x
        y = bend(spread(y, w, f'{i}spread', steps))
        if f'{i}weigh' in w:
            y *= soft(mix(np.maximum(mix(y.mean((1, 2), keepdims=True), w, f'{i}weigh'), 0), w, f'{i}scale'))
        y = mix(y, w, f'{i}join')
        x = x + y if x.shape == y.shape else y
    return soft(mix(hard(mix(x, w, '16')), w, 'say'))[:, 0]


def bands(sound):
    """How loud each band of pitch is, a hundred times per second, the way the network learned it: 16000 samples per second, from -1 to 1."""
    mel = lambda f: 1127 * np.log(1 + f / 700)
    step, at = mel(7000) / 129, mel(np.arange(257) * 16000 / 512)
    shares = np.maximum(0, 1 - np.abs(at - step * np.arange(1, 129)[:, None]) / step)
    x = np.pad(sound[1:] - 0.97 * sound[:-1], 256, mode='reflect')
    parts = np.lib.stride_tricks.sliding_window_view(x, 512)[::160]
    power = np.abs(np.fft.rfft(parts * np.pad(np.hanning(400), 56))) ** 2
    return (np.log(np.maximum(shares @ power.T, 1e-7)) + 4.5) / 5


@lru_cache(maxsize=1)
def weights():
    with np.load(Path(__file__).with_name('speech.npz')) as kept:
        return {name: value.astype(np.float32) for name, value in kept.items()}


def hear(sound):
    """[(from, to)] in seconds, when someone speaks in a sound with 8000 samples per second, and for each second, how surely someone sings."""
    w = weights()
    f = np.fft.rfft(sound / 32768)
    x = bands(np.fft.irfft(np.pad(f, (0, len(sound) - len(f) + 1)), 2 * len(sound)) * 2)
    long, silence = x.shape[1], np.full((128, 1), -2.3236)
    x = np.hstack((np.repeat(silence, 100, 1), x, np.repeat(silence, 900, 1))).astype(np.float32)
    # It hears ten seconds at once, and is surest in the middle.
    heard = np.hstack([network(x[:, at:at + 1000], w)[:, 25:225] for at in range(0, long, 800)])[:, :long // 4]
    speech, singing = (np.convolve(labels.sum(0), np.ones(PER_SECOND) / PER_SECOND, 'same') for labels in (heard[:3], heard[3:]))
    edges = np.flatnonzero(np.diff(np.r_[False, speech > MAYBE, False]))
    spoken = [(a / PER_SECOND - MARGIN, b / PER_SECOND + MARGIN) for a, b in zip(edges[::2], edges[1::2]) if speech[a:b].max() > SURE]
    return spoken, singing[PER_SECOND // 2::PER_SECOND]
