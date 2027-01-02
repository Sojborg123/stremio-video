# The program with mpv: how far is the sound from the picture at the start, after a pause, jumps and a change of the device, and after a minute?   live.py FILM PLAIN.f32 (the same sound decoded by FFmpeg to 5.1)
import json, os, socket, subprocess, sys, threading, time
import numpy as np
from lag import lags, plain, show

film = sys.argv[1]
here = os.path.dirname(os.path.abspath(__file__))
for f in ('fifo', 'sock', 'tape.wav'):
    if os.path.exists(f): os.remove(f)
def device(name): print('device:', subprocess.run(['SwitchAudioSource', '-s', name], capture_output=True, text=True).stdout.strip())
device('Apple Virtual Sound Device')
os.mkfifo('fifo')
mpv = subprocess.Popen(['mpv', '--no-config', '--msg-level=all=warn', '--vo=null', '--ao=pcm', '--ao-pcm-file=fifo', '--audio-spdif=eac3,truehd', '--audio-buffer=0.05', '--video-sync=desync',
                        '--audio-pitch-correction=no', '--mc=1', '--audio-delay=-0.242', '--input-ipc-server=sock', film], stdin=subprocess.DEVNULL)
while not os.path.exists('sock'):
    if mpv.poll() is not None: sys.exit('mpv did not start')
    time.sleep(0.02)
atmos = subprocess.Popen([here + '/../target/atmos', 'fifo', '--ipc', 'sock', '--headphones', 'Null Audio Device', '--tape', 'tape.wav'], stdout=subprocess.PIPE, text=True)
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
after(18, 'end'); send('quit')
atmos.wait(20); ear.join(); mpv.wait(5)

seen = np.array(seen)
def where(t):
    i = np.searchsorted(seen[:, 0], t) - 1
    return seen[i, 1] + t - seen[i, 0] if i >= 0 and t - seen[i, 0] < 0.2 else None   # else the picture stands still
tape = np.fromfile('tape.wav', '<f4', offset=44).reshape(-1, 2).sum(1)
settled = show(lags(tape, np.loadtxt('tape.wav.times'), plain(sys.argv[2]), where, np.arange(marks[0][0] + 1, marks[-1][0] - 1, 0.5)), marks)
rows = np.loadtxt('tape.wav.times'); calm = np.all([np.abs(rows[:, 1] - m - 1) > 2 for m, _ in marks], 0) & (rows[:, 1] > marks[0][0])
print('away from those moments: ms that waited, lowest to highest', np.percentile(rows[calm, 3] / 48, [0, 1, 10, 50, 90, 99, 100]).round(), 'empty', int((rows[calm, 3] < 515).sum()), 'of', int(calm.sum()))
print('ms between two calls of the device', np.percentile(np.diff(rows[:, 2])[calm[1:]] * 1000, [0, 50, 90, 99, 99.9, 100]).round(1), 'for', np.median(np.diff(rows[:, 0])), 'samples; asked ahead by', np.percentile((rows[calm, 1] - rows[calm, 2]) * 1000, [0, 1, 50, 100]).round(1))
new = np.diff(rows[:, 3]) + np.diff(rows[:, 0]); came = rows[1:][(new > 300) & calm[1:]]
print('ms between two arrivals', np.percentile(np.diff(came[:, 2]) * 1000, [0, 10, 50, 90, 99, 99.9]).round(1))
print('the program said it is late by', late)
outs = [l for _, l in said if l.startswith('output')]
dry = int(said[-1][1].split('ran dry ')[1].split()[0])   # once at each of those moments is no surprise
ok = dry <= 7 and np.median(np.abs(settled)) < 25 and len(settled) > 40 and [o.split(', ')[1] for o in outs][:3] == ['speakers', 'headphones', 'speakers']
print('OK' if ok else 'FAILED'); sys.exit(not ok)
