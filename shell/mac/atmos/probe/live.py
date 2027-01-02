# The program with mpv: how far is the sound from the picture at the start, after a pause, jumps and a change of the device, and after a minute?   live.py FILM PLAIN.f32 (the same sound decoded by FFmpeg to 5.1)
import json, os, re, socket, subprocess, sys, threading, time
import numpy as np

film, plain = sys.argv[1:3]
here = os.path.dirname(os.path.abspath(__file__))
for f in ('fifo', 'sock', 'tape.wav'):
    if os.path.exists(f): os.remove(f)
def device(name): print('device:', subprocess.run(['SwitchAudioSource', '-s', name], capture_output=True, text=True).stdout.strip())
device('Apple Virtual Sound Device')
os.mkfifo('fifo')
mpv = subprocess.Popen(['mpv', '--no-config', '--msg-level=all=warn', '--vo=null', '--ao=pcm', '--ao-pcm-file=fifo', '--audio-format=no', '--audio-spdif=eac3,truehd', '--audio-buffer=0.05', '--video-sync=desync',
                        '--audio-pitch-correction=no', '--mc=1', '--input-ipc-server=sock', film], stdin=subprocess.DEVNULL)
while not os.path.exists('sock'): time.sleep(0.02)
atmos = subprocess.Popen([here + '/../target/atmos', 'fifo', '--ipc', 'sock', '--tape', 'tape.wav'], stdout=subprocess.PIPE, text=True)
said = []
def hear():
    for line in atmos.stdout: said.append((time.monotonic(), line.strip())); print('  atmos:', line.strip())
ear = threading.Thread(target=hear); ear.start()
s = socket.socket(socket.AF_UNIX); s.connect('sock')
def send(*c): s.sendall(json.dumps({'command': c}).encode() + b'\n')
seen, late = [], []
def read():
    for line in s.makefile():
        m, t = json.loads(line), time.monotonic()
        if m.get('name') == 'time-pos' and m.get('data') is not None: seen.append((t, m['data']))
        if m.get('name') == 'user-data/atmosbridge-late' and m.get('data'):
            late.append(m['data']); send('set_property', 'audio-delay', -m['data'])
threading.Thread(target=read, daemon=True).start()
send('observe_property', 1, 'time-pos'); send('observe_property', 2, 'user-data/atmosbridge-late')
marks = []
def after(seconds, what, *command):
    time.sleep(seconds); marks.append((time.monotonic(), what))
    if command: send(*command)
after(0, 'start')
after(12, 'pause', 'set_property', 'pause', True)
after(2, 'goes on', 'set_property', 'pause', False)
after(6, 'jump to 32', 'seek', 32, 'absolute+exact')
after(8, 'jump to 6', 'seek', 6, 'absolute+exact')
after(8, 'headphones put on'); device('Null Audio Device')
after(8, 'headphones taken off'); device('Apple Virtual Sound Device')
after(25, 'end'); send('quit')
atmos.wait(20); ear.join(); mpv.wait(5)

tape = np.fromfile('tape.wav', '<f4', offset=44).reshape(-1, 2).sum(1)
times = np.loadtxt('tape.wav.times')
ref = np.fromfile(plain, '<f4').reshape(-1, 6)[:, [0, 1, 2, 4, 5]].sum(1)
seen = np.array(seen)
first, worst, rows = marks[0][0], 0, []
n = 1 << 17
for t in np.arange(first + 1, marks[-1][0] - 1, 0.5):
    i = np.searchsorted(seen[:, 0], t) - 1
    if i < 0 or t - seen[i, 0] > 0.2: continue                              # stands still
    k = np.searchsorted(times[:, 1], t) - 1
    if k < 0: continue
    a = int(times[k, 0] + (t - times[k, 1]) * 48000); x = tape[a:a + 24000]
    pos = seen[i, 1] + t - seen[i, 0]; b = int((pos - 0.5) * 48000)
    if len(x) < 24000 or b < 0 or np.sqrt((x ** 2).mean()) < 0.003: continue
    y = ref[b:b + 24000 + 48000]
    if len(y) < 72000: continue
    c = np.fft.irfft(np.fft.rfft(y, n) * np.conj(np.fft.rfft(x, n)), n)[:48000]
    e = np.sqrt(np.convolve(y ** 2, np.ones(24000), 'valid')[:48000] + 1e-9)
    j = np.abs(c / e).argmax()
    if abs(c[j]) / e[j] / np.sqrt((x ** 2).sum()) < 0.5: continue            # not sure what this is
    rows.append((t, (0.5 - j / 48000) * 1000, [w for m, w in marks if m <= t][-1]))
print('ms that the sound comes after the picture:')
for m, w in marks[:-1]:
    r = [round(o) for t, o, v in rows if v == w]
    print(f'  {w:21}', *r)
settled = [o for t, o, v in rows if not any(0 <= t - m < 2 for m, _ in marks)]
print(f'settled: middle {np.median(settled):.1f} ms, from {min(settled):.1f} to {max(settled):.1f}; the program said it is late by', late)
silent = np.abs(tape[:len(tape) // 480 * 480].reshape(-1, 480)).max(1) < 1e-5
outs = [l for _, l in said if l.startswith('output')]
ok = np.median(np.abs(settled)) < 25 and len(settled) > 40 and [o.split(', ')[1] for o in outs][:3] == ['speakers', 'headphones', 'speakers']
print('OK' if ok else 'FAILED'); sys.exit(not ok)
