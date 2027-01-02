"""Checks loudness.py with a voice from Windows, without a sound: python test_loudness.py FFMPEG"""
import json, shutil, subprocess, sys, tempfile
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parent))
import loudness as l
for seconds, channels in ((0, 2), (60, 0), (-1, 2)):
    with redirect_stdout(StringIO()) as out:
        l.main('missing ffmpeg', 'missing file', seconds, 0, channels, 0)
    assert json.loads(out.getvalue()) == {'speech': None, 'heard': 0.0}
assert l.speech.weights() is l.speech.weights()
FFMPEG, T = sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).with_name('extra') / 'ffmpeg.exe'), Path(tempfile.mkdtemp(prefix='loudness-test'))
# The standard's own example: a tone of 997 Hz at full level in one channel is -3.01 LUFS, and in both 3 more.
tone = np.sin(np.arange(l.RATE * 4) * 2 * np.pi * 997 / l.RATE).astype(np.float32)[:, None]
assert abs(l.gated(l.blocks(tone)) + 3.01) < 0.03 and abs(l.gated(l.blocks(np.hstack([tone, tone]))) - 0.0) < 0.03, l.gated(l.blocks(tone))
try:
    say = ' '.join(['We have to leave before the sun comes up, or nobody will find the way back to the harbour. Did you hear what she said about the old map?'] * 6)
    if sys.platform == 'darwin':
        subprocess.run(['say', '-o', str(T / 'voice.wav'), '--file-format=WAVE', '--data-format=LEI16@22050', say], check=True)
    else:
        subprocess.run(['powershell', '-NoProfile', '-Command', f"Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.SetOutputToWaveFile('{T / 'voice.wav'}'); $s.Speak('{say}'); $s.Dispose()"], check=True)
    make = lambda *a: subprocess.run([FFMPEG, '-v', 'error', '-y', *map(str, a)], check=True, stdin=subprocess.DEVNULL)
    ask = lambda file, channels: json.loads(subprocess.run([sys.executable, '-B', Path(__file__).with_name('loudness.py'), FFMPEG, file, '100', '0', str(channels), str(file.stat().st_size)], capture_output=True, text=True).stdout)
    voice = ['-stream_loop', '-1', '-t', '100', '-i', T / 'voice.wav']
    make(*voice, '-ac', '2', '-ar', '48000', T / 'a.flac')
    make(*voice, '-ac', '2', '-ar', '48000', '-af', 'volume=-9dB', T / 'b.flac')
    # The same voice in the middle of 5.1, with thunder in all other channels that is ten times as loud
    make(*voice, '-f', 'lavfi', '-i', 'anoisesrc=d=100:c=brown:a=0.9:r=48000', '-filter_complex', '[0]aresample=48000,aformat=channel_layouts=mono[v];[1]asplit=5[a][b][c][d][e];[a][b][v][c][d][e]join=inputs=6:channel_layout=5.1:map=0.0-FL|1.0-FR|2.0-FC|3.0-LFE|4.0-BL|5.0-BR', T / 'c.flac')
    make('-f', 'lavfi', '-i', 'anoisesrc=d=100:c=pink:a=0.1:r=48000', '-ac', '2', T / 'd.flac')
    a, b, c, d = ask(T / 'a.flac', 2), ask(T / 'b.flac', 2), ask(T / 'c.flac', 6), ask(T / 'd.flac', 2)
    assert a['heard'] > 20 and abs(a['speech'] - b['speech'] - 9) < 0.5, (a, b)
    assert c['heard'] > 20 and abs(a['speech'] - c['speech']) < 1, (a, c)   # ffmpeg makes two channels of one so that they are as loud together
    assert d['heard'] == 0 and -60 < d['speech'] < -10, d
finally:
    shutil.rmtree(T, ignore_errors=True)
print('all good', a, b, c, d)
