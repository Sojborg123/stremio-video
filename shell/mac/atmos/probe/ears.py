# What reaches the two ears: our Atmos against ordinary 5.1 through the same mixer, in the seconds where the voices clip speaks from the ceiling.   ears.py OURS.wav PLAIN.f32
import sys
import numpy as np
ours = np.fromfile(sys.argv[1], '<f4', offset=44).reshape(-1, 2); plain = np.fromfile(sys.argv[2], '<f4').reshape(-1, 2)
f = np.fft.rfftfreq(4096, 1 / 48000); bands = [250, 500, 1000, 2000, 4000, 6000, 8000, 11000, 16000]
def levels(x):
    w = np.hanning(4096)[:, None]; p = sum(np.abs(np.fft.rfft(x[i:i + 4096] * w, axis=0)) ** 2 for i in range(0, len(x) - 4096, 2048))
    return np.array([10 * np.log10(p[(f >= a) & (f < b)].sum(0) + 1e-9) for a, b in zip(bands, bands[1:])])
def rms(x): return 20 * np.log10(np.sqrt((x ** 2).mean(0)) + 1e-9)
print('dB, Atmos minus 5.1, bands from', bands)
for name, a, b in [('front left', 7, 10), ('centre', 11, 14), ('back right', 20, 22), ('ceiling left', 32, 38), ('ceiling right', 40, 44)]:
    o, p = ours[a * 48000:b * 48000], plain[a * 48000:b * 48000]; d = levels(o) - levels(p)
    print(f'{name:14} left ear', *(f'{v:5.1f}' for v in d[:, 0]), ' right ear', *(f'{v:5.1f}' for v in d[:, 1]), f' apart {np.abs(d).mean():.1f}, loudness', np.round(rms(o), 1), np.round(rms(p), 1))
print('loudness of it all', np.round(rms(ours), 1), np.round(rms(plain), 1))
