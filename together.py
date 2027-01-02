"""Watching together: the same film at the same second, each with their own Stremio. together.lua runs this while somebody is in a room.
    python together.py PIPE ROOM NAME [--host syncplay.pl] [--port 8999] [--script together] [--at movie/tt1/tt1]
PIPE is the player's own (input-ipc-server). Speaks the protocol of Syncplay (Apache 2.0, https://syncplay.pl), so a friend can also join with the normal Syncplay.
Only the title with its id, its length, the position and pause travel, never a link. Waiting for somebody is not a pause of the room: everybody who runs this stops by
themselves while one of them is not ready. So nothing stays paused when that one leaves. The normal Syncplay does not know that, and gets a real pause (see "brake")."""
import argparse, json, math, os, random, re, select, socket, ssl, sys, time

NEAR, FAR, SLOPE = 0.12, 1.5, 0.05      # seconds ahead of the room from which on it is made up for: by 5 % of speed, and by a jump
STALL, PATIENCE = 0.4, 45               # so long may somebody load before the others wait, and so long they wait at most
TURNS = 10                              # seconds between two titles that the others take us to. Else a stranger could send us from film to film
SILENCE = 12.5                          # seconds without a word: the connection is gone. The server thinks so too
TITLE = re.compile(r'([a-z]{1,16})/([A-Za-z0-9][\w.:-]{0,99})/([A-Za-z0-9][\w.:-]{0,99})', re.A)
VERSION = '1.7.6'                       # of Syncplay, whose protocol this is


def number(x, low=0.0, high=1e6):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and low <= x <= high else None


def words(x, most):
    """Text from others: without control characters and signs that turn the direction of what follows."""
    return ''.join(c for c in x if c.isprintable()).strip()[:most] if isinstance(x, str) else ''


def title_of(name):
    """The id at the end of a file name, "Dune [movie/tt1160419/tt1160419]", or None."""
    found = re.search(r'\[([^\[\]]+)\]$', name)
    return found[1] if found and TITLE.fullmatch(found[1]) else None


def show(title):
    return title.split('/')[1]


def clock(seconds):
    s = int(seconds)
    return f'{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}' if s >= 3600 else f'{s // 60}:{s % 60:02d}'


class Person:
    def __init__(self, name):
        self.name, self.token, self.title, self.file, self.length, self.ready, self.away, self.told, self.at, self.since = name, '', None, False, None, None, False, None, None, -99.0

    @property
    def shown(self):
        return self.name.rstrip('_') or self.name   # the server adds one when the name is taken, also by one's own lost connection

    def features(self, data):
        token = data.get('stremioVideo') if isinstance(data, dict) else None
        if isinstance(token, str) and token.isalnum():
            self.token = token[:32]


class Room:
    """What to do with the player, and what to tell the others. Knows neither of them: send(message), do(command of mpv), and now() come from outside."""

    def __init__(self, name, room, send, do, now=time.monotonic):
        self.name, self.room, self.send, self.do, self.now = words(name, 16) or 'Somebody', room, send, do, now
        self.token = f'{random.SystemRandom().getrandbits(64):x}'
        self.key = self.goal = self.sent_file = self.open = None    # this player's title, the title of the room, what was said about ours, what the page is to open
        self.arrived = self.moved = False                           # was at the room's title before; went to another one since
        self.notes, self.count, self.skip, self.player = [], 0, set(), None
        self.synced, self.late, self.braked, self.busy_since, self.stalled = False, False, False, None, False
        self.paused, self.speed, self.aim, self.before = None, 1, None, None   # what this set itself: pause, speed, a place to go to; and the last look at the player
        self.slow, self.catch, self.ticked, self.warned_speed = False, 0.0, None, False
        self.left = self.apart = False                              # went out of the film, and then opened something else while the others stayed
        self.later, self.turned, self.unsaid, self.noted = None, -99.0, [], -99.0    # who went on to another title, and when we last went along; notices that wait, and when the last one came
        self.ever, self.opening, self.jumped, self.came, self.waiting = False, None, -99.0, -99.0, set()   # was in the film with the others, loads another one since, the user's last jump, whom we wait for
        self.lost()

    # ------------------------------------------------------------ the connection
    def lost(self):
        if self.synced:   # alone, it goes on as it would without the others
            self.do('set_property', 'speed', 1)
            if self.waiting and not self.wish():
                self.set_pause(False)
        self.waiting, self.later = set(), None
        self.me, self.people, self.listed, self.place = None, {}, False, None      # place: (position, paused, when) of the room
        self.client, self.server, self.want, self.status, self.leading = 0, 0, None, None, -99.0
        self.average, self.rtt, self.synced, self.sent_file, self.slow, self.catch = 0.0, 0.0, False, None, False, 0.0

    def hello(self):
        self.send({'Hello': {'username': self.name, 'room': {'name': self.room}, 'version': '1.2.255', 'realversion': VERSION, 'features': {
            'sharedPlaylists': False, 'chat': False, 'uiMode': 'CLI', 'featureList': True, 'readiness': True, 'managedRooms': False, 'persistentRooms': False, 'stremioVideo': self.token}}})

    def hear(self, message):
        """One message of the server. What is not as it should be is left out."""
        try:
            for what, data in message.items():
                if what == 'Hello':
                    self.me = words(data['username'], 40) or self.name
                    self.people.pop(self.me, None)
                    self.send({'List': None})
                elif what == 'List':
                    self.hear_list(data)
                elif what == 'Set':
                    for user, about in (data.get('user') or {}).items():
                        self.hear_user(user, about)
                    if 'ready' in data:
                        self.hear_ready(data['ready'])
                elif what == 'State':
                    self.hear_state(data)
        except (OSError, EOFError):   # the connection or the player is gone
            raise
        except Exception:   # anybody in the room can send anything, and it must not end the program
            pass

    def note(self, text):
        self.unsaid = (self.unsaid + [text])[-3:]
        self.speak()

    def speak(self):   # one notice a second, however many a stranger causes
        if self.unsaid and self.now() - self.noted >= 1:
            self.count, self.noted = self.count + 1, self.now()
            self.notes = (self.notes + [{'n': self.count, 'text': self.unsaid.pop(0)}])[-5:]

    # ------------------------------------------------------------ who is there
    def mates(self):
        return [p for p in self.people.values() if p.token]

    def person(self, name):
        name = words(name, 40)
        if not name or name == self.me or name not in self.people and len(self.people) >= 30:
            return None
        return self.people.setdefault(name, Person(name))

    def own_ghost(self, p):   # our own lost connection, until the server notices
        return p.token == self.token

    def hear_list(self, data):
        for name, about in list((data.get(self.room) or {}).items())[:30]:
            p = self.person(name) if isinstance(about, dict) else None
            if p:
                p.features(about.get('features'))
                p.ready = about.get('isReady') is True
                p.away = p.away and not p.ready   # may have been said before this list came
                self.hear_file(p, about.get('file'))
                if self.own_ghost(p):
                    del self.people[p.name]
        titles = [p.title for p in sorted(self.mates(), key=lambda p: not p.ready) if p.title]
        self.goal, self.listed = titles[0] if titles else None, True
        self.choose(self.moved or self.apart)

    def hear_user(self, name, about):
        if (about.get('room') or {}).get('name') != self.room:
            return   # a server may tell of all its rooms
        event = about.get('event') or {}
        if name == self.me:
            if (about.get('file') or {}).get('lead') is True:
                self.leading = -99.0
            return
        known = words(name, 40) in self.people
        if event.get('left'):
            p = self.people.pop(words(name, 40), None)
            if p:
                self.skip.discard(p.name)
                self.note(f'{p.shown} left')
            return
        p = self.person(name)
        if not p:
            return
        p.features(event.get('features'))
        if self.own_ghost(p):
            del self.people[p.name]
            return
        if event.get('joined') or not p.file and 'file' in about:
            p.since = self.now()
        if event.get('joined') and not known:
            older = [o for o in self.mates() if p.token and o is not p and o.token == p.token]   # back after a lost connection
            for o in older:
                del self.people[o.name]
            if not older:
                self.note(f'{p.shown} joined')
            self.say_ready(again=True)
        if 'file' in about:
            self.hear_file(p, about['file'], live=True)

    def hear_file(self, p, file, live=False):
        name = words(file.get('name'), 250) if isinstance(file, dict) else ''
        if not name:
            return
        p.file, p.title, p.length, p.at = True, title_of(name) if p.token else None, number(file.get('duration'), 1), number(file.get('at'))
        if not live or not p.title or not self.listed or self.now() - self.leading < 5:   # the server has ours after that one, so ours counts
            return
        if file.get('lead') is True or not self.goal:
            self.later = p
            self.turn()

    def turn(self):
        """The title of the room is now that of the one who went on last."""
        p = self.later
        if not p or self.now() - self.turned < TURNS:
            return
        self.later = None
        if self.people.get(p.name) is not p or not p.title:
            return
        news = p.title != self.goal and self.goal
        self.turned = self.now() if p.title != self.goal else self.turned
        self.goal = p.title
        if self.key == self.goal:
            self.apart = False
        elif not self.apart and (self.key or not self.arrived):   # not somebody who left the film
            if news:
                self.note(f'{p.shown} went to another episode' if show(news) == show(p.title) else f'{p.shown} opened another title')
            self.follow()

    def hear_ready(self, data):
        p = self.person(data.get('username'))   # may come before the list does
        if not p:
            return
        p.ready, by_hand = data.get('isReady') is True, data.get('manuallyInitiated') is True
        p.away = not p.ready and by_hand
        if not p.token:
            return
        if p.ready:
            waited = p.name in self.waiting
            self.skip.discard(p.name)
            if waited and not self.hold():
                self.catch = self.average / 2   # that one went on a moment ago
        if p.ready and by_hand:   # "go on without those who load"
            self.skip |= {o.name for o in self.hold()}
            if self.status == 'busy':
                self.late, self.synced = True, False

    # ------------------------------------------------------------ which title
    def choose(self, lead):
        """Ours is another one than before, or the room's is known only now."""
        if not self.key or not self.listed:
            return
        self.moved = self.apart = False
        if self.goal and self.goal != self.key:
            if not (lead and self.arrived):
                return self.follow()
            if self.left and show(self.key) != show(self.goal) and any(p.title == self.goal and not p.away for p in self.mates()):
                self.apart, self.open = True, None
                return self.note('The others go on with their film. This one is only for you')
        lead = self.goal != self.key and self.arrived
        self.goal, self.arrived, self.open, self.left, self.later = self.key, True, None, False, None
        self.say_file(lead)

    def follow(self):
        self.synced, self.open = False, self.goal

    def say_file(self, lead=False, at=None):
        p = self.player or {}
        here = p.get('loaded') and p.get('key') == self.key
        file = {'name': f'{words(p.get("title"), 120) if here else ""} [{self.key}]'.strip(), 'duration': round(p.get('length') or 0, 2) if here else 0, 'size': 0}
        if at is not None:
            file['at'] = round(at, 2)
        elif self.sent_file and 'at' in self.sent_file:
            file['at'] = self.sent_file['at']   # only worth something while somebody is waited for, so it may stay
        if lead or file != self.sent_file:
            self.sent_file, self.leading = file, self.now() if lead else self.leading
            self.send({'Set': {'file': {**file, 'lead': True} if lead else file}})

    # ------------------------------------------------------------ where the room is
    def there(self):
        at, paused, when = self.place
        return at if paused else at + self.now() - when

    def mine(self):
        p = self.player
        return self.aim[0] if self.aim else p['pos'] if p['paused'] or p['busy'] else p['pos'] + (self.now() - p['when']) * self.speed

    def hear_state(self, data):
        ping, play, ignore = data.get('ping') or {}, data.get('playstate'), data.get('ignoringOnTheFly') or {}
        if 'server' in ignore:
            self.server, self.client = ignore['server'], 0
            if not isinstance(play, dict) or play.get('setBy') != self.me:
                self.want = None   # somebody else was first
        elif self.client and ignore.get('client') == self.client:
            self.client = 0
        sent = number(ping.get('clientLatencyCalculation'), 0, 1e12)
        if sent:
            self.rtt = max(0.0, self.now() - sent)
            self.average = self.average * 0.85 + self.rtt * 0.15 if self.average else self.rtt
        if isinstance(play, dict) and not self.client and not self.want:
            position, paused = number(play.get('position')), play.get('paused')
            if position is not None and isinstance(paused, bool):
                self.hear_place(position, paused, play.get('doSeek') is True, words(play.get('setBy'), 40))
        self.say_state(number(ping.get('latencyCalculation'), 0, 1e12))

    def hear_place(self, position, paused, seek, by):
        was, p = self.place, self.people.get(by)
        if p and not p.token and self.synced and self.player and self.player.get('pos') is not None and self.now() - p.since < 20 and abs(self.mine() - position) > FAR:
            if seek or paused != was[1]:   # the normal Syncplay says so when its film opens. Nobody meant it
                self.change(was[1], seek=True)
            return
        self.place = (position if paused else position + self.average / 2, paused, self.now())
        if not self.synced or not self.player or self.player.get('pos') is None:
            return
        there = self.there()
        turned = not was or was[1] != paused
        aloud = p and (p.ready or not p.token)   # somebody who loads does that by themselves
        if p and seek:
            far = abs(self.mine() - there)
            if far > 0.05:
                self.jump(there)
            if aloud and far > 1:
                self.note(f'{p.shown} jumped to {clock(there)}')
        elif p and turned and paused:
            if abs(self.mine() - position) > 0.05:
                self.jump(position)
        elif p and turned:
            behind = there - self.mine()
            if behind > (FAR if p.token else 0.5):   # the normal one does nothing about it, so 5 % would take too long
                self.jump(there)
            elif behind > 0:
                self.catch = behind / 2 if p.token else behind   # one of ours meets us half way
        elif not paused and not self.aim and not self.hold() and self.status == 'here' and not self.player['busy']:
            ahead = self.mine() - there
            self.slow = ahead > (0.03 if self.slow else NEAR)
            if ahead > (0.3 if self.now() - self.came < 4 else FAR):   # the first word about the room can be most of a second too far on
                self.came = -99.0
                self.jump(there)
        if turned:
            self.slow = False
            self.catch = 0 if paused else self.catch
            if p and aloud:
                self.note(f'{p.shown} paused' if paused else f'{p.shown} pressed play')
            self.braked = self.braked and paused
        self.apply_pause()

    def say_state(self, echo=None):
        state = {'ping': {'clientLatencyCalculation': self.now(), 'clientRtt': self.rtt}}
        if echo:
            state['ping']['latencyCalculation'] = echo
        want = self.want if not self.client else None
        if self.place and (not self.client or self.server):
            if want:
                self.place, self.want = (self.mine(), want[0], self.now()), None
            # Who is not in the film yet says what the room says, and so changes nothing for the others.
            at = self.there() if want or not self.synced or not self.player or self.player.get('pos') is None else self.mine()
            state['playstate'] = {'position': max(0.0, at), 'paused': self.place[1]}
            if want and want[1]:
                state['playstate']['doSeek'] = True
        if want:
            self.client += 1
        if self.server or self.client:
            state['ignoringOnTheFly'] = {**({'server': self.server} if self.server else {}), **({'client': self.client} if self.client else {})}
            self.server = 0
        self.send({'State': state})

    def change(self, paused=None, seek=False):
        """Something that counts for everybody. Waits until the server took the last one: it would pass this one over."""
        if not self.place:
            return
        self.want = (self.wish() if paused is None else paused, seek or bool(self.want and self.want[1]))
        self.slow, self.catch = False, 0.0
        if not self.client:
            self.say_state()

    def wish(self):   # does the room pause, or is it about to?
        return self.want[0] if self.want else self.place[1]

    # ------------------------------------------------------------ the player
    def jump(self, to):
        length = self.player.get('length')
        to = max(0.0, min(to, length - 0.5) if length else to)
        self.aim, self.slow, self.catch = (to, self.now(), [*(self.aim[2] if self.aim else []), to][-5:]), False, 0.0
        self.do('seek', round(to, 3), 'absolute+exact')

    def set_pause(self, on):
        if self.paused != on or self.player['paused'] != on:
            self.paused = self.player['paused'] = on
            self.do('set_property', 'pause', on)

    def hold(self):
        """Who the others wait for."""
        if not self.synced or self.status != 'here':
            return []
        return [p for p in self.mates() if p.ready is not None and not p.away and p.name not in self.skip and (not p.ready or p.title and p.title != self.key)]

    def apply_pause(self):
        if self.synced and self.player and not self.player['eof']:
            self.set_pause(self.wish() or bool(self.hold()))

    def look(self, p):
        """p: how the player is right now. {key, loaded, title, pos, paused, busy, stalled, eof, length, speed, when}"""
        before, self.player, now = self.before, p, self.now()
        step, self.ticked = now - (self.ticked if self.ticked is not None else now), now
        if p['key'] != self.key:
            self.key, self.synced, self.late, self.braked, self.busy_since, self.aim, self.before, before = p['key'], False, False, False, None, None, None, None
            self.moved, self.left = self.moved or self.key is not None, self.left or self.key is None and self.arrived
            self.choose(True)
        self.turn()
        self.speak()
        here = bool(p['loaded'] and p['key'] and p['pos'] is not None and p['length'])
        if here and self.listed and self.goal == self.key:
            self.say_file()
        if here and self.synced:
            self.watch(p, before, now)
        elif here and not p['busy'] and self.listed and self.place and self.goal == self.key:
            self.adopt(p)
        elif not here:
            self.synced = False
        self.before = p if here else None
        self.say_ready()
        if self.synced:
            self.apply_pause()
            playing = not p['paused'] and not p['busy']
            self.catch = math.copysign(max(0.0, abs(self.catch) - SLOPE * step), self.catch) if playing else self.catch
            speed = 1 - SLOPE if self.slow or self.catch < -0.01 else 1 + SLOPE if self.catch > 0.01 else 1
            if p['speed'] is not None and abs(p['speed'] - self.speed) > 0.001 and not self.warned_speed:
                self.warned_speed = True
                self.note('While you watch together, everybody watches at normal speed')
            if p['speed'] is not None and abs(p['speed'] - speed) > 0.001:
                self.do('set_property', 'speed', speed)
            self.speed = speed
            self.lengths(p)
        self.waiting = {o.name for o in self.hold()}
        if self.waiting and p['paused'] and not p['busy'] and not self.aim:
            self.say_file(at=p['pos'])   # where we wait: the server counts on, as the room does not pause

    def adopt(self, p):
        """The film is open here: to where the others are, or the first one says where that is."""
        self.synced, self.late, self.paused, self.aim = True, False, p['paused'], None
        self.speed = p['speed'] or 1
        others = [o for o in self.people.values() if (o.title == self.key and o.ready if o.token else o.file)]
        if not others:
            self.change(p['paused'], seek=True)
            return
        there, still = self.there(), [o.at for o in others if o.token and o.at is not None] if self.status == 'busy' and not self.wish() else []
        self.came = -99.0 if still else self.now()
        if still:
            there = min(still)
        if abs(self.mine() - there) > (0.05 if still or self.place[1] else FAR):
            self.jump(there)
        self.apply_pause()

    def watch(self, p, before, now):
        """What did the user do since the last look?"""
        if not p['eof'] and p['paused'] != self.paused and self.paused is not None:
            self.paused = p['paused']
            if p['paused'] and not self.wish():
                self.change(paused=True)
            elif not p['paused'] and self.wish():
                self.change(paused=False)
                self.catch = -self.average / (2 if all(o.token for o in self.people.values()) else 1)   # the others hear of it that much later
            elif not p['paused'] and self.hold():   # does not want to wait
                self.skip |= {o.name for o in self.hold()}
                self.send({'Set': {'ready': {'isReady': True, 'manuallyInitiated': True}}})
        could = 0 if not before or before['paused'] and p['paused'] else (p['when'] - before['when']) * max(1.0, before['speed'] or 1)
        jumped = before and not before['eof'] and not p['eof'] and not -0.5 <= p['pos'] - before['pos'] <= could + 0.5
        if self.aim:
            to, since, ours = self.aim
            if not jumped or any(-1 < p['pos'] - x < could + 1 for x in ours):   # no other place than where we sent the player
                if (p['busy'] or abs(p['pos'] - to) >= 1) and now - since < (20 if p['busy'] else 3):
                    return self.load(p, now)
                jumped = False
            self.aim = None
        if jumped:
            self.jumped = now
            self.change(seek=True)
        self.load(p, now)

    def load(self, p, now):
        if not p['busy']:
            self.busy_since = None
        elif self.busy_since is None:
            self.busy_since, self.stalled = now, p['stalled'] and not self.aim and now - self.jumped > 3

    def say_ready(self, again=False):
        now = self.now()
        loads = self.busy_since is not None and now - self.busy_since > (0 if self.status == 'busy' else STALL)
        self.opening = (self.opening or now) if self.key and self.ever and not self.late and not self.apart and not self.synced else None
        since = self.busy_since if self.synced else self.opening
        if since and now - since > PATIENCE:
            self.late, self.synced = True, False
        status = 'away' if not self.key or not self.ever or self.late or self.apart else 'here' if self.synced and not loads else 'busy'
        if self.synced and not self.ever:
            self.ever, status = True, 'busy' if loads else 'here'
        if not self.listed or status == self.status and not again:
            return
        was, self.status = self.status, status
        alone = not [p for p in self.people.values() if p.file]
        if was == 'busy' and status == 'here' and self.stalled and not alone and not self.place[1]:
            self.change(seek=True)   # the others went on for a moment before they knew
            self.stalled = False
        self.send({'Set': {'ready': {'isReady': status == 'here', 'manuallyInitiated': status == 'away'}}})
        if status == 'busy' and was == 'here' and self.synced and not self.place[1] and any(not p.token and p.file for p in self.people.values()):
            self.braked = True
            self.change(paused=True)
        elif status == 'here' and self.braked:
            self.braked = False
            if self.wish():
                self.change(paused=False)

    def lengths(self, p):
        for o in self.people.values():
            if (o.title == self.key or not o.token) and o.length and p['length'] and o.told != (o.length, p['length']):
                o.told = (o.length, p['length'])
                if abs(o.length - p['length']) > 3:
                    self.note(f'Your version and the one of {o.shown} are not the same: theirs is {clock(abs(o.length - p["length"]))} {"longer" if o.length > p["length"] else "shorter"}. So you may see different scenes at the same time')

    # ------------------------------------------------------------ for the page
    def says(self):
        mates = [p for p in self.mates() if p.title == self.key and not p.away]
        what = lambda p: ('here' if p.file else 'away') if not p.token else 'away' if p.away or p.ready is None else 'busy' if not p.ready or p.title != self.goal else 'here'
        people = [{'name': self.me or self.name, 'me': True, 'what': self.status or 'away'}] + [{'name': p.shown, 'what': what(p), 'other': not p.token or None} for p in sorted(self.people.values(), key=lambda p: p.name)]
        return {'people': people, 'held': bool(self.waiting) and not self.wish(), 'wait': sorted(self.people[n].shown for n in self.waiting if n in self.people), 'notes': self.notes, 'open': self.open,
                'lead': not self.synced or not mates or (self.me or '') < min(p.name for p in mates)}   # one of us skips intros for all


class Refused(Exception):
    pass


class Link:
    """The connection to the server: lines of JSON, encrypted."""

    def __init__(self, host, port):
        self.sock, self.rest, self.heard = socket.create_connection((host, port), 8), b'', time.monotonic()
        self.sock.settimeout(8)
        self.send({'TLS': {'startTLS': 'send'}})
        line = b''
        while not line.endswith(b'\n'):
            byte = self.sock.recv(1)
            if not byte or len(line) > 1000:
                raise OSError('no answer')
            line += byte
        if b'"true"' in line:
            context = ssl.create_default_context()
            if not context.cert_store_stats()['x509_ca'] and os.path.exists('/etc/ssl/cert.pem'):   # a Python on a Mac may bring none
                context.load_verify_locations('/etc/ssl/cert.pem')
            self.sock = context.wrap_socket(self.sock, server_hostname=host)
        elif host not in ('127.0.0.1', 'localhost'):
            raise Refused('The server offers no encryption')

    def send(self, message):
        self.sock.settimeout(8)
        self.sock.sendall(json.dumps(message, separators=(',', ':')).encode() + b'\r\n')

    def read(self, wait):
        """The messages that came within that time."""
        if not (isinstance(self.sock, ssl.SSLSocket) and self.sock.pending()):
            select.select([self.sock], [], [], wait)
        self.sock.settimeout(0)
        try:
            for _ in range(50):
                data = self.sock.recv(65536)
                if not data:
                    raise OSError('closed')
                self.rest, self.heard = self.rest + data, time.monotonic()
        except (ssl.SSLWantReadError, BlockingIOError):
            pass
        *lines, self.rest = self.rest.split(b'\n')
        if len(self.rest) > 200000:
            raise OSError('too long')
        for line in lines:
            try:
                message = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(message, dict):
                yield message

    def close(self):
        self.sock.close()


class Player:
    """mpv, over its own pipe. Windows lets one end of a pipe do one thing at a time, so each question waits for its answer, and events are off."""
    ASKS = ('time-pos', 'pause', 'seeking', 'paused-for-cache', 'eof-reached', 'duration', 'speed', 'force-media-title', 'user-data/stremio-video/room')

    def __init__(self, path, key):
        self.key, self.rest = key, b''
        for attempt in range(50):
            try:
                if os.name == 'nt':
                    self.pipe = open(path, 'r+b', buffering=0)
                    self.write, self.read = self.pipe.write, lambda: self.pipe.read(65536)
                else:
                    self.pipe = socket.socket(socket.AF_UNIX)
                    self.pipe.connect(path)
                    self.write, self.read = self.pipe.sendall, lambda: self.pipe.recv(65536)
                break
            except OSError:
                if attempt == 49:
                    raise
                time.sleep(0.1)
        self.ask([['disable_event', 'all']])

    def ask(self, commands):
        self.write(b''.join(json.dumps({'command': c, 'request_id': i + 1}).encode() + b'\n' for i, c in enumerate(commands)))
        answers = {}
        while len(answers) < len(commands):
            data = self.read()
            if not data:
                raise EOFError
            *lines, self.rest = (self.rest + data).split(b'\n')
            for line in lines:
                answer = json.loads(line) if line.strip() else {}
                if answer.get('request_id'):
                    answers[answer['request_id']] = answer.get('data') if answer.get('error') == 'success' else None
        return [answers[i + 1] for i in range(len(commands))]

    def do(self, *command):
        self.ask([list(command)])

    def look(self):
        began = time.monotonic()
        pos, paused, seeking, loading, eof, length, speed, title, room = self.ask([['get_property', name] for name in self.ASKS])
        room = room if isinstance(room, dict) else {}
        key = self.key or room.get('at')
        return {'key': key if isinstance(key, str) and TITLE.fullmatch(key) else None, 'loaded': bool(length) if self.key else room.get('loaded') is True, 'title': title or '', 'pos': pos, 'paused': paused is True,
                'busy': seeking is True or loading is True, 'stalled': loading is True, 'eof': eof is True, 'length': length, 'speed': speed, 'when': (began + time.monotonic()) / 2}


def main():
    a = argparse.ArgumentParser()
    for name in ('pipe', 'room', 'name'):
        a.add_argument(name)
    a.add_argument('--host', default='syncplay.pl')
    a.add_argument('--port', type=int, default=8999)
    a.add_argument('--script', default='')
    a.add_argument('--at')
    a = a.parse_args()
    player, link, told = Player(a.pipe, a.at), None, None
    room = Room(a.name, a.room, lambda message: link and link.send(message), player.do)
    state, again, wait, last = 'connecting', 0.0, 1, time.monotonic()

    def tell():
        nonlocal told
        now = {**room.says(), 'state': state}
        if now != told:
            told = now
            if a.script:
                player.do('script-message-to', a.script, 'together', json.dumps(now))
            else:
                print(json.dumps(now), flush=True)
    tell()
    while True:
        try:
            now = time.monotonic()
            slept, last = now - last > 6, now
            if link and (slept or now - link.heard > SILENCE):
                raise OSError('silence')
            if not link and now >= again:
                link = Link(a.host, a.port)
                last = time.monotonic()
                room.hello()
            if link:
                for message in link.read(0.05):
                    if 'Error' in message:
                        raise Refused(words((message['Error'] or {}).get('message') if isinstance(message['Error'], dict) else '', 120))
                    room.hear(message)
                if room.listed and state != 'in':
                    state, wait = 'in', 1
            else:
                time.sleep(0.1)
            room.look(player.look())
        except (OSError, EOFError, Refused) as e:   # ssl.SSLError is an OSError
            if broken(player):
                return
            if isinstance(e, ssl.SSLCertVerificationError) or isinstance(e, Refused):
                room.note(f'The server does not let you in: {"it cannot prove who it is" if isinstance(e, ssl.SSLError) else e}')
            if link:
                link.close()
            room.lost()
            link, state, again, wait = None, 'lost' if state in ('in', 'lost') else 'failed', time.monotonic() + wait, min(15, wait * 2)
        tell()


def broken(player):
    try:
        player.ask([['get_property', 'pid']])
        return False
    except (OSError, EOFError, ValueError):
        return True


if __name__ == '__main__':
    main()
