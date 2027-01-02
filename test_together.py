"""Checks together.py with made-up players, a made-up clock and a server that keeps to the rules of Syncplay's own, without the internet. Every message takes a fifth of a second each way."""
import json, socket, sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).parent))
import together
from together import Room

EP1, EP2, FILM = 'series/tt1/tt1:1:1', 'series/tt1/tt1:1:2', 'movie/tt2/tt2'


class World:
    """The clock, the lines and the server. Its rules are those of SyncServerProtocol, Watcher and Room in Syncplay 1.7."""
    def __init__(self, delay=0.2):
        self.t, self.delay, self.mail, self.clients, self.n = 100.0, delay, [], [], 0
        self.empty()

    def empty(self):
        self.paused, self.position, self.updated, self.by = True, None, 0, None

    def post(self, to, message, delay=None):
        self.n += 1
        self.mail.append((self.t + (self.delay if delay is None else delay), self.n, to, json.dumps(message)))

    def run(self, seconds, each=None):
        for _ in range(round(seconds / 0.05)):
            self.t += 0.05
            due = sorted(m for m in self.mail if m[0] <= self.t)
            self.mail = [m for m in self.mail if m[0] > self.t]
            for _, _, to, message in due:
                to(json.loads(message))
            for c in self.clients:
                c.step(0.05)
            for c in [c for c in self.clients if c.on]:
                if self.t >= c.state_at:
                    c.state_at = self.t + 1
                    self.state(c)
                    if self.t - c.seen > 12.5:
                        self.leave(c)
            if each:
                each()

    def inside(self): return [c for c in self.clients if c.on]

    def where(self, c): return c.at + (0 if self.paused else self.t - c.seen)

    def room_at(self):
        if self.inside() and self.t - self.updated > 1:
            c = min(self.inside(), key=lambda c: (c.file is None, self.where(c)))
            self.by, self.position, self.updated = c.me, self.where(c), self.t
            return self.position
        return (self.position or 0) + (0 if self.paused else self.t - self.updated)

    def state(self, c, seek=False, forced=False, at=None):
        c.ignored += forced
        if c.ignored and not forced:
            return
        ignore = {**({'server': c.ignored} if c.ignored else {}), **({'client': c.echo} if c.echo else {})}
        message = {'ping': {'latencyCalculation': self.t, 'serverRtt': 0}, 'playstate': {'position': self.room_at() if at is None else at, 'paused': self.paused, 'doSeek': seek, 'setBy': self.by}}
        if c.pinged:
            message['ping']['clientLatencyCalculation'] = c.pinged[0] + self.t - c.pinged[1]
        c.pinged, c.echo = None, 0
        self.post(c.hear, {'State': {**message, **({'ignoringOnTheFly': ignore} if ignore else {})}}, c.delay)

    def tell(self, what, but=None):
        for c in self.inside():
            if c is not but:
                self.post(c.hear, {'Set': what}, getattr(c, 'delay', None))

    def leave(self, c):
        c.on = False
        self.tell({'user': {c.me: {'room': {'name': 'r'}, 'event': {'left': True}}}})
        if not self.inside():
            self.empty()

    def serve(self, c, message):
        for what, data in message.items():
            if what == 'Hello':
                c.me = data['username']
                while c.me in [o.me for o in self.inside() if o is not c]:
                    c.me += '_'
                c.at = self.room_at() if self.inside() else 0
                c.on, c.file, c.ready, c.features, c.seen, c.state_at, c.ignored, c.echo, c.pinged = True, None, None, data['features'], self.t, self.t + 0.1, 0, 0, None
                self.tell({'user': {c.me: {'room': {'name': 'r'}, 'event': {'joined': True, 'features': c.features}}}}, c)
                self.post(c.hear, {'Hello': {'username': c.me}}, c.delay)
            elif not c.on:
                return
            elif what == 'List':
                self.post(c.hear, {'List': {'r': {o.me: {'file': o.file or {}, 'isReady': o.ready, 'features': o.features} for o in self.inside()}}}, c.delay)
            elif what == 'Set' and 'file' in data:
                c.file = data['file']
                self.tell({'user': {c.me: {'room': {'name': 'r'}, 'file': c.file}}})
            elif what == 'Set':
                c.ready = data['ready']['isReady']
                self.tell({'ready': {'username': c.me, **data['ready']}})
            elif what == 'State':
                ignore, play = data.get('ignoringOnTheFly', {}), data.get('playstate')
                c.ignored = 0 if ignore.get('server') == c.ignored else c.ignored
                c.echo = ignore.get('client', c.echo)
                c.pinged = (data['ping']['clientLatencyCalculation'], self.t)
                if c.ignored:
                    continue
                c.seen, turned = self.t, bool(play) and play['paused'] != self.paused
                if turned:
                    self.paused, self.by = play['paused'], c.me
                if play:
                    c.at = play['position'] + (0 if play['paused'] else self.delay)
                    if turned or play.get('doSeek'):
                        self.by = c.me
                        self.position = at = c.at
                        for o in self.inside():
                            o.at = at
                            self.state(o, bool(play.get('doSeek')), True, at)


class Ghost(SimpleNamespace):
    def step(self, dt): pass

    def hear(self, message): pass


class Client:
    """A player with one of our rooms. slow: how long it needs to jump. delay: of its line, if not as all the others."""
    def __init__(self, world, name, key=None, pos=0.0, paused=False, length=1400.0, slow=0.15, delay=None):
        self.w, self.key, self.pos, self.paused, self.length, self.slow, self.delay = world, key, pos, paused, length, slow, delay
        self.on, self.speed, self.busy_till, self.stall_till, self.me, self.looked, self.jumps, self.loaded_at = False, 1, 0, 0, name, 0, 0, 0
        self.room = Room(name, 'r', self.send, self.do, lambda: world.t)
        self.state_at, self.line = 0, True
        world.clients.append(self)
        self.join()

    def join(self):
        self.line = self.up = True
        self.room.hello()

    def send(self, message):
        if self.line:
            self.w.post(lambda m: self.w.serve(self, m), message, self.delay)

    def hear(self, message):
        if self.line and self.up:
            self.room.hear(message)

    def cut(self):   # the connection is gone, and the server finds out later
        self.line = self.up = False
        ghost = Ghost(**vars(self)) if self.on else None
        if ghost:
            self.w.clients.append(ghost)
            self.on = False
        self.room.lost()

    def do(self, *c):
        if c[0] == 'seek':
            self.pos, self.busy_till, self.jumps = c[1], self.w.t + self.slow, self.jumps + 1
        else:
            setattr(self, {'pause': 'paused', 'speed': 'speed'}[c[1]], c[2])

    def seek(self, to): self.pos, self.busy_till = to, self.w.t + self.slow     # the user does it

    def open(self, key, pos=0.0, after=2.0, length=1400.0): self.key, self.pos, self.loaded_at, self.length, self.paused = key, pos, self.w.t + after, length, False

    def step(self, dt):
        t = self.w.t
        busy = t < self.busy_till or t < self.stall_till or t < self.loaded_at
        if not busy and not self.paused and self.key:
            self.pos = min(self.length, self.pos + dt * self.speed)
        if t >= self.looked + 0.1:
            self.looked, here = t, self.key and t >= self.loaded_at
            self.room.look({'key': self.key, 'loaded': here, 'title': 'A Film', 'pos': self.pos if here else None, 'paused': self.paused, 'busy': busy, 'stalled': t < self.stall_till, 'eof': self.pos >= self.length,
                            'length': self.length if here else None, 'speed': self.speed, 'when': t})

    @property
    def notes(self): return [n['text'] for n in self.room.notes]


def apart(*clients): return max(c.pos for c in clients) - min(c.pos for c in clients)


def check(what, ok, got=''):
    print(('ok   ' if ok else 'FAIL ') + what + ('' if ok else f'   got: {got}'))
    check.failed += not ok
check.failed = 0


def two(key=EP1, **more):
    w = World()
    a = Client(w, 'Anna', key, pos=300)
    w.run(3)
    b = Client(w, 'Ben', key, pos=20, **more)
    w.run(6)
    return w, a, b


w, a, b = two()
check('who joins gets to where the other one is', apart(a, b) < 0.3 and a.pos > 308 and not a.paused, (a.pos, b.pos))
check('and the first one is not moved', a.jumps == 0, a.jumps)
check('both know who is there', a.room.says()['people'] == [{'name': 'Anna', 'me': True, 'what': 'here'}, {'name': 'Ben', 'what': 'here', 'other': None}] and a.notes == ['Ben joined'], (a.room.says(), a.notes))
check('one of them skips intros for both', a.room.says()['lead'] and not b.room.says()['lead'])
a.paused = True; w.run(1.5)
check('a pause counts for both, at the same picture', b.paused and apart(a, b) < 0.06 and b.notes == ['Anna paused'], (a.pos, b.pos, b.paused, b.notes))
b.paused = False; w.run(1)
check('the other one can go on', not a.paused and a.notes[-1] == 'Ben pressed play', a.notes)
w.run(4); check('and 5 s later they are together', apart(a, b) < 0.15, apart(a, b))
w.run(8); check('then at normal speed', a.speed == b.speed == 1, (a.speed, b.speed))
b.seek(900); w.run(2.5)
check('a jump counts for both', a.pos > 901 and apart(a, b) < 0.3 and a.notes[-1] == 'Ben jumped to 15:00', (a.pos, b.pos, a.notes))
a.paused = True; w.run(2); a.seek(50); w.run(2); check('also while it is paused', a.paused and b.paused and abs(b.pos - 50) < 0.06, (b.pos, b.paused))
a.paused = False; w.run(5)

# One loads: the other one waits, and nobody is moved.
before, said = a.pos, len(a.notes); b.stall_till = w.t + 6; w.run(3)
check('whoever has to load is waited for', a.paused and a.room.says()['wait'] == ['Ben'] and a.pos - before < 1.2, (a.paused, a.pos - before, a.room.says()))
w.run(6); check('then both go on', not a.paused and not b.paused and apart(a, b) < 0.3 and a.pos > before + 2, (a.paused, b.paused, apart(a, b)))
check('without a word about a pause or a jump', len(a.notes) == said, a.notes)
b.stall_till = w.t + 20; w.run(3); a.paused = False; w.run(6)
check('who does not want to wait presses play', not a.paused and a.pos > b.pos + 4, (a.paused, a.pos, b.pos))
w.run(16); check('and the other one catches up afterwards', apart(a, b) < 0.3 and not b.paused, (a.pos, b.pos))
b.stall_till = w.t + 80; w.run(60); check('after 45 s it goes on by itself', not a.paused and a.pos > b.pos + 10, (a.paused, a.pos, b.pos))
w.run(26); check('and waits no more than it must', apart(a, b) < 0.3, (a.pos, b.pos))

# Both at once
w, a, b = two()
a.seek(500); b.seek(700); w.run(6); check('both jump at once: one of them wins', apart(a, b) < 0.3 and (abs(a.pos - 505) < 3 or abs(a.pos - 705) < 3), (a.pos, b.pos))
a.paused = b.paused = True; w.run(3); check('both pause at once', a.paused and b.paused and apart(a, b) < 0.06, (a.pos, b.pos))
a.paused = b.paused = False; w.run(5); check('both play at once', not a.paused and not b.paused and apart(a, b) < 0.15, (a.pos, b.pos))
a.paused = True; b.seek(60); w.run(4); check('a pause and a jump at once end the same for both', a.paused == b.paused and apart(a, b) < 0.3, (a.pos, b.pos, a.paused, b.paused))
if a.paused: a.paused = False
w.run(3)
for to in (100, 110, 120, 130): a.seek(to); w.run(0.3)
w.run(5); check('four jumps in a row', a.pos > 130 and apart(a, b) < 0.3, (a.pos, b.pos))
for _ in range(6): a.paused = not a.paused; w.run(0.15)
w.run(5); check('a pause key that is hammered', a.paused == b.paused and apart(a, b) < 0.3, (a.paused, b.paused))

# The connection
w, a, b = two()
b.cut(); was = b.pos; w.run(4); check('without a connection it goes on alone', b.pos > was + 3.5 and b.speed == 1 and not a.paused, b.pos - was)
b.seek(40); b.join(); w.run(5); check('and comes back to where the room is, next to its own ghost', apart(a, b) < 0.3 and a.pos > 300 and len(b.room.people) == 1 and b.me == 'Ben_', (a.pos, b.pos, list(b.room.people)))
check('which nobody hears about', a.notes == ['Ben joined'] and [p['name'] for p in a.room.says()['people']] == ['Anna', 'Ben'], (a.notes, a.room.says()))
w.run(14); check('not even when the ghost goes', len(a.room.people) == 1 and apart(a, b) < 0.3, (a.notes, list(a.room.people)))
a.cut(); b.cut(); w.clients = [a, b]; w.empty(); w.run(5); b.paused = True; w.run(1); a.join(); w.run(1); b.join(); w.run(5)
check('a server that began anew: the first one back says where', apart(a, b) < 0.3 and a.pos > 320 and a.paused == b.paused, (a.pos, b.pos, a.paused, b.paused))
b.stall_till = w.t + 9; w.run(3); b.cut(); w.run(13); check('one leaves while the other waits for them', not a.paused and a.room.says()['wait'] == [] and a.notes[-1] == 'Ben left', (a.paused, a.room.says()))
b.stall_till = 0; b.join(); w.run(5); b.stall_till = w.t + 9; w.run(3); a.cut(); w.run(1); check('the connection goes while one waits: on with the film', not a.paused, a.paused)
w, a, b = two(); a.paused = True; w.run(2); b.open(EP1, pos=300, after=30); b.paused = True; w.run(3); waits = a.room.says()['wait']; a.cut(); w.run(1); check('but a pause that somebody wished for stays', waits == ['Ben'] and a.paused, (waits, a.paused))

# While the own player still jumps
for slow in (0.15, 1.0, 3.0, 6.0):
    w, a, b = two(); a.slow = slow; b.seek(900); w.run(0.6 if slow > 0.2 else 0.45); a.paused = True; w.run(8); check(f'a pause during a jump of {slow} s counts', a.paused and b.paused and apart(a, b) < 0.06, (a.pos, b.pos, a.paused, b.paused))
for to in (600, 910, 1200):
    w, a, b = two(); a.slow = 2.0; b.seek(900); w.run(0.8); a.seek(to); w.run(8); check(f'and so does a jump to {to}', apart(a, b) < 0.3 and to + 3 < a.pos < to + 9, (a.pos, b.pos))
w, a, b = two(); a.slow = 2.0; b.seek(900); w.run(0.5); b.seek(1000); w.run(8); check('two jumps of the other one, the first still under way: nobody thinks that it was the user', apart(a, b) < 0.3 and a.pos > 1003 and not any('Anna' in n for n in b.notes), (a.pos, b.pos, b.notes))

# Another title
w, a, b = two()
w.run(2); a.open(EP2, pos=3, after=2); w.run(1)
check('the next episode: the other one is to open it too', b.room.says()['open'] == EP2 and b.notes[-1] == 'Anna went to another episode', (b.room.says(), b.notes))
b.open(EP2, pos=600, after=5); w.run(3); check('who has it waits', a.paused and a.room.says()['wait'] == ['Ben'] and a.pos < 4, (a.pos, a.paused))
w.run(6); check('and both begin where the first one is, not at their own old place', apart(a, b) < 0.3 and a.pos < 12 and not a.paused and a.jumps == 0 and b.room.says()['open'] is None, (a.pos, b.pos, a.paused, a.jumps))
a.open(EP1, after=1); b.open(EP1, after=1); w.run(8); check('both go on by themselves at the end', apart(a, b) < 0.3 and not a.paused and a.room.says()['open'] is None and b.room.says()['open'] is None, (a.pos, b.pos))
a.open(EP2, after=1); b.open(FILM, after=1); w.run(3); moved = [(c, c.room.says()['open']) for c in (a, b) if c.room.says()['open']]
check('both to another one: the later one counts', len(moved) == 1, moved)
for c, to in moved: c.open(to, after=1)
w.run(6); check('for both', a.key == b.key and apart(a, b) < 0.3, (a.key, b.key, a.pos, b.pos))
c = Client(w, 'Cleo', EP1, pos=100); w.run(3); check('who comes in from another title goes to that of the room', c.room.says()['open'] == a.key and a.room.says()['open'] is None and not a.paused, (c.room.says(), a.paused))
c.open(a.key, after=2); w.run(8); check('three in a room', apart(a, b, c) < 0.3, (a.pos, b.pos, c.pos))
c.stall_till = w.t + 5; w.run(3); check('two wait for the third', a.paused and b.paused, (a.paused, b.paused)); b.stall_till = w.t + 5; w.run(9); check('and for two', apart(a, b, c) < 0.4 and not a.paused, (a.pos, b.pos, c.pos))
b.seek(222); w.run(6); check('all three jump', apart(a, b, c) < 0.3 and a.pos > 225, (a.pos, b.pos, c.pos))
b.key = None; w.run(3); check('one leaves the film: the others go on', not a.paused and [p['what'] for p in a.room.says()['people']] == ['here', 'away', 'here'], (a.paused, a.room.says()))

# Out of the film, but still in the room
for mine, other in ((0.02, 0.1), (0.05, 0.3), (0.1, 0.02)):
    w = World(); a = Client(w, 'Anna', EP1, pos=300, delay=mine); w.run(3); a.key = None; w.run(2); b = Client(w, 'Ben', EP1, delay=other); w.run(10)
    check(f'who is out of the film is not waited for, also not with lines of {mine} and {other} s', not b.paused and b.room.says()['wait'] == [], b.room.says())
w, a, b = two(); b.key = None; w.run(60); b.open(FILM, after=2); was = a.pos; w.run(8)
check('who left the film and opens another one later takes nobody along', a.room.says()['open'] is None and a.key == EP1 and a.pos > was + 7 and b.room.says()['open'] is None, (a.room.says(), b.room.says()))
check('is told so, and watches alone', any('go on with' in n for n in b.notes) and not b.paused and b.pos > 5 and [p['what'] for p in a.room.says()['people']] == ['here', 'away'], (b.notes, b.pos, a.room.says()))
b.cut(); w.run(1); b.join(); w.run(5); check('also after a lost connection', b.room.says()['open'] is None and a.room.says()['open'] is None and not a.paused, (a.room.says(), b.room.says()))
a.open(EP2, after=1); w.run(4); check('and is not taken along either', b.room.says()['open'] is None and not a.paused, b.room.says())
b.open(EP2, after=1); w.run(8); check('until they open what the others watch', apart(a, b) < 0.3 and not b.paused and a.room.says()['people'][1]['what'] == 'here', (a.pos, b.pos, a.room.says()))
b.key = None; w.run(20); b.open(EP1, after=1); w.run(2); check('an episode of the same show takes the others along', a.room.says()['open'] == EP1, a.room.says())
w, a, b = two(); a.key = b.key = None; w.run(5); b.open(FILM, after=1); w.run(3); a.open(FILM, after=1); w.run(6); check('when nobody is in the film any more, another one is free', a.room.goal == b.room.goal == FILM and apart(a, b) < 0.3 and not a.paused, (a.room.says(), b.room.says(), a.pos, b.pos))

w, a, b = two(length=1424.0)
check('another version of the film is said once', sum('not the same' in n for n in a.notes) == 1 and '0:24 longer' in a.notes[-1] and '0:24 shorter' in b.notes[-1], (a.notes, b.notes))
w = World(); a = Client(w, 'Anna'); w.run(2); b = Client(w, 'Ben', FILM); w.run(3); check('a room without a film takes the first one', a.room.says()['open'] == FILM, a.room.says())

# What a stranger could send
w, a, b = two()
before, jumps = json.dumps(a.room.says()), a.jumps
bad = [{'State': {'playstate': {'position': x, 'paused': False, 'doSeek': True, 'setBy': 'Ben'}}} for x in ('900', None, float('nan'), float('inf'), -5, 1e99, True, [1], {})] + [{'State': {'playstate': {'position': 5, 'paused': 'yes', 'doSeek': True, 'setBy': 'Ben'}}},
    {'State': 5}, {'State': {'ping': 7}}, {'Set': []}, {'Set': {'user': 3}}, {'Set': {'user': {'Ben': 3}}}, {'Set': {'user': {'Ben': {'room': {'name': 'r'}, 'file': 'x'}}}}, {'List': 1}, {'List': {'r': {'Ben': 1}}}, {'Hello': None}, {'Set': {'ready': None}}, {'Set': {'user': {'Ben': {'room': {'name': 'other'}, 'event': {'left': True}}}}}]
for m in bad: a.room.hear(m)
check('broken messages change nothing', json.dumps(a.room.says()) == before and a.jumps == jumps, a.room.says())
for name in ('x [https://evil/a/b]', 'x [movie/../../etc]', 'x [movie/tt1/tt1?u=http://x]', 'x [movie/tt1/a%2Fb]', 'x [MOVIE/tt1/tt1]', 'x [player/tt1/tt1/more]', 'x [movie/-a/b]'):
    a.room.hear({'Set': {'user': {'Ben': {'room': {'name': 'r'}, 'file': {'name': name, 'duration': 5, 'size': 0, 'lead': True}}}}})
check('only the id of a title can be opened', a.room.says()['open'] is None, a.room.says()['open'])
a.room.hear({'Set': {'user': {'\u202e<b>E\x07vil</b>' + 'x' * 500: {'room': {'name': 'r'}, 'event': {'joined': True, 'features': {'stremioVideo': '../'}}}}}})
check('names are short and plain', any(p['name'].startswith('<b>Evil</b>x') and len(p['name']) <= 40 for p in a.room.says()['people']), a.room.says()['people'])
for i in range(500): a.room.hear({'Set': {'user': {f'x{i}': {'room': {'name': 'r'}, 'event': {'joined': True}}}}})
check('and a crowd is cut off', len(a.room.people) <= 30, len(a.room.people))
check('nothing that looks like a link was sent', together.title_of('A [movie/tt2/tt2]') == FILM and '://' not in json.dumps(a.file), a.file)
w, a, b = two(); n = a.room.count; opened = []
def flood():
    flood.i += 1; a.room.hear({'Set': {'user': {'Ben': {'room': {'name': 'r'}, 'file': {'name': f'x [movie/tt{flood.i}/tt{flood.i}]', 'duration': 5, 'size': 0, 'lead': True}}}}})
    if a.room.says()['open'] not in opened: opened.append(a.room.says()['open'])
flood.i = 100; w.run(21, flood); w.run(0.1)
check('one title after the other: one in ten seconds, each time the latest', len(opened) <= 3 and len(opened) >= 2 and opened[1] > 'movie/tt250', opened)
check('and one notice a second', a.room.count - n <= 22, a.room.count - n)
w, a, b = two(); n = a.room.count
for i in range(60): a.room.hear({'Set': {'user': {f'y{i % 20}': {'room': {'name': 'r'}, 'event': {'joined': True} if i // 20 % 2 == 0 else {'left': True}}}}}); w.run(0.05)
w.run(8); check('also when people come and go', a.room.count - n <= 8, a.room.count - n)
huge = {'name': 'x', 'duration': 10 ** 400, 'size': 0}   # a whole number that is too big for the kind with a point
for what, m in {'of a file': {'Set': {'user': {'Ben': {'room': {'name': 'r'}, 'file': huge}}}}, 'in the List': {'List': {'r': {'Ben': {'file': huge}}}}, 'of a place': {'State': {'playstate': {'position': 10 ** 400, 'paused': False}, 'ping': {'latencyCalculation': 10 ** 400, 'clientLatencyCalculation': 10 ** 400}}}}.items():
    try: a.room.hear(json.loads(json.dumps(m))); got = ''
    except Exception as e: got = repr(e)
    check(f'a length {what} with 401 digits is no length', not got, got)
for part in ({'file': 'abc'}, {'file': [1]}, {'file': {'name': 5}}, {'features': 'abc'}, 'abc', None):
    w = World(); a = Client(w, 'Anna', EP1, pos=300); w.run(3); w.serve(Ghost(hear=lambda m: None, on=False, delay=None), {})
    b = Client(w, 'Ben', EP1, pos=20); b.hear = lambda m, b=b, own=b.hear: own({'List': {'r': {'Zed': part, **m['List']['r']}}} if 'List' in m else m); w.run(8)
    check(f'nonsense about one in the List ({part}) costs nothing but that one', b.room.listed and apart(a, b) < 0.3, (b.room.listed, a.pos, b.pos))
was, together.title_of = together.title_of, lambda name: 1 // 0
try: a.room.hear({'Set': {'user': {'Ben': {'room': {'name': 'r'}, 'file': {'name': 'x', 'duration': 5}}}}}); got = ''
except Exception as e: got = repr(e)
together.title_of = was; check('whatever goes wrong with a line, the program goes on', not got, got)
ours, theirs = socket.socketpair(); link = together.Link.__new__(together.Link); link.sock, link.rest = ours, b''
theirs.sendall(b'\xff\xfe{\n' + b'[' * 90000 + b'\n{"Set":1' + b'0' * 5000 + b'}\nnull\n{"Chat": "x"}\n{"State": {"a": "\\ud800"}}\n'); got = list(link.read(1)); check('lines that are no messages are passed over', len(got) == 2, got); ours.close(); theirs.close()
a.room.send = lambda m: (_ for _ in ()).throw(OSError('gone'))
try: a.room.hear({'State': {}}); got = 'nothing'
except OSError: got = ''
check('but a connection that broke is not a bad line', not got, got)
print('SOME FAILED' if check.failed else 'all good'); sys.exit(bool(check.failed))
