# How far a recording is behind where it should be.
import numpy as np

def plain(path): return np.fromfile(path, '<f4').reshape(-1, 6)[:, [0, 1, 2, 4, 5]].sum(1)   # 5.1 decoded by FFmpeg

def lags(tape, times, ref, where, moments):
    """(moment, ms): tape in mono, times: rows of sample and second, where(t): the second of the film that belongs to t, or None."""
    rows, n = [], 1 << 17
    for t in moments:
        pos, k = where(t), np.searchsorted(times[:, 1], t) - 1
        if pos is None or k < 0: continue
        a = int(times[k, 0] + (t - times[k, 1]) * 48000); x = tape[a:a + 24000]; b = int((pos - 0.5) * 48000)
        if len(x) < 24000 or b < 0 or np.sqrt((x ** 2).mean()) < 0.003: continue
        y = ref[b:b + 72000]
        if len(y) < 72000: continue
        c = np.fft.irfft(np.fft.rfft(y, n) * np.conj(np.fft.rfft(x, n)), n)[:48000]
        s = np.concatenate([[0], np.cumsum(y.astype(float) ** 2)]); e = np.sqrt(s[24000:72000] - s[:48000] + 1e-6)
        j = np.abs(c / e).argmax()
        if abs(c[j]) / e[j] / np.sqrt((x ** 2).sum()) > 0.5: rows.append((t, 500 - j / 48))   # else not sure what this is
    return rows

def show(rows, marks):
    """Prints them per mark (moment, name), gives those that are not within two seconds of one."""
    print('ms that the sound comes too late:')
    for (m, w), (end, _) in zip(marks, marks[1:]): print(f'  {w:21}', *(round(o) for t, o in rows if m <= t < end))
    settled = [o for t, o in rows if not any(0 <= t - m < 2 for m, _ in marks)]
    print(f'settled: middle {np.median(settled):.1f} ms, from {min(settled):.1f} to {max(settled):.1f}')
    return settled
