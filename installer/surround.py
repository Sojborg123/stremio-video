"""Makes surround.wav: how sound from each loudspeaker around a listener reaches the two ears, measured with a dummy head.
Usage: surround.py D1_48K_24bit_256tap_FIR_SOFA.sofa OUTPUT.wav   (needs h5py; SADIE II database, https://zenodo.org/records/12092466)"""
import sys, wave
import h5py
import numpy as np

SPEAKERS = [('FL', 30), ('FR', -30), ('FC', 0), ('LFE', None), ('BL', 140), ('BR', -140), ('SL', 110), ('SR', -110)]   # degrees to the left
RATE, N, TAPS, EARLY = 48000, 4096, 256, 56   # samples; the measurements start with a silence, of which EARLY is cut

with h5py.File(sys.argv[1]) as sofa:
    measured, position = sofa['Data.IR'][:], sofa['SourcePosition'][:]
    assert sofa['Data.SamplingRate'][0] == RATE


def ears(azimuth):
    """(near ear, far ear) for a speaker on ear height. Always from the left side, so that both sides sound the same."""
    return measured[np.argmin(np.abs(position[:, 0] - azimuth) + 10 * np.abs(position[:, 1]))]


# The front speakers must not change the tone of music: take their colour, measured per octave, out of everything.
freq = np.fft.rfftfreq(N, 1 / RATE)
power = (np.abs(np.fft.rfft(ears(30), N)) ** 2).mean(axis=0)
smooth = np.array([power[(freq >= f / 2 ** 0.5) & (freq <= f * 2 ** 0.5)].mean() for f in np.maximum(freq, 40)])
level = -0.5 * np.log(smooth / 0.5)          # each ear gets half of the power
cepstrum = np.fft.irfft(np.clip(level, level[4] - 1.15, level[4] + 1.15))   # at most 10 dB more or less than in the bass
cepstrum[1:N // 2] *= 2                       # minimum phase: no echo before the sound
cepstrum[N // 2 + 1:] = 0
tone = np.exp(np.fft.rfft(cepstrum))

fade = np.ones(TAPS)
fade[-64:] = np.cos(np.linspace(0, np.pi / 2, 64)) ** 2
pairs = []
for name, azimuth in SPEAKERS:
    if name == 'LFE':
        pair = np.zeros((2, TAPS))            # the filter handles the bass channel itself
    elif azimuth == 0:
        pair = np.zeros((2, TAPS))            # speech stays exactly as it is
        pair[:, 89 - EARLY] = 0.5 ** 0.5
    else:
        pair = np.fft.irfft(np.fft.rfft(ears(abs(azimuth)), N) * tone)[:, EARLY:EARLY + TAPS] * fade
        pair = pair if azimuth > 0 else pair[::-1]
    pairs.append(pair)
sound = np.concatenate(pairs) / 2             # leaves room, the player adds it again
assert np.abs(sound).max() < 1
with wave.open(sys.argv[2], 'wb') as out:
    out.setparams((len(sound), 3, RATE, 0, 'NONE', ''))
    out.writeframes((sound.T * 0x7FFFFF).round().astype('<i4').reshape(-1, 1).view(np.uint8)[:, :3].tobytes())

for (name, _), (left, right) in zip(SPEAKERS, pairs):
    if name in ('FL', 'SL', 'BL'):
        P = [np.abs(np.fft.rfft(e, N)) ** 2 for e in (left, right)]
        bands = [(freq >= b / 2 ** 0.5) & (freq < b * 2 ** 0.5) for b in (63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)]
        print(name, 'both ears together, dB per octave:', *(f'{10 * np.log10((P[0] + P[1])[b].mean()):.1f}' for b in bands),
              '| left minus right:', *(f'{10 * np.log10(P[0][b].mean() / P[1][b].mean()):.0f}' for b in bands))
