"""Local discovery for Stremio. Private use only.

--build prepares the index, --rebuild refreshes it. Without arguments, read
extra/discover/server.json for the loopback base URL and PID after startup.
A small text model lets the wall understand free sentences: put model.onnx and
tokenizer.json of hotchpotch/bekko-embedding-v1-a25m (MIT; the file
onnx/model_quint8_avx2_not_recommended.onnx, renamed) into extra/discover/model/.
It runs on onnxruntime from extra/faces/rt. Without it the wall reads filters only.
A sentence is answered with the help of gemma4:12b (Apache 2.0) in the owner's own Ollama, when it is pulled and the card has
room: /wall says ready: false until the good answer is in (ask again with the same say), and simple: true when
only the small model could be used. POST /rest when something plays lets the large model go.
/wall?more=ids gives the next ones below those that hang there, with the same say and filters; none: that was all.
--say "a sentence" prints the first eight results.
With a key in %LOCALAPPDATA%/StremioCustom/gemini.key a sentence is first asked of Google's AI, and the model on this
PC is the backup. Only the sentence and the filters are sent.
Only one serves at a time. An index older than 14 days is made anew by a
hidden --refresh run and used from the next start.
IMDb and MovieLens data must stay on this PC. TVmaze summaries and genres
come from https://www.tvmaze.com/api under CC BY-SA. Anime IDs via Fribb's
anime-lists, recommendations and non-spoiler tags via AniList.
"""
import os
os.environ['OPENBLAS_NUM_THREADS'] = '1'
import csv
import ctypes
import difflib
import gzip
import html
import io
import json
import math
import re
import secrets
import shutil
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.request
import zipfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'extra' / 'discover'
WORK = DATA / 'build'
YEAR = date.today().year
sys.path.insert(0, str(ROOT))
from spare import HIDDEN, WINDOWS, end_together, lock_file, spare, writing
if os.name == 'nt':
    spare(ROOT)
    # Below normal, and for a new index in the background the lowest there is.
    ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x40 if '--refresh' in sys.argv else 0x4000)
import numpy as np

TLS = ssl.create_default_context()
bundle = Path('C:/Program Files/Git/mingw64/etc/ssl/certs/ca-bundle.crt')
if bundle.exists():
    TLS.load_verify_locations(str(bundle))
SOURCES = {k: 'https://datasets.imdbws.com/' + k + '.tsv.gz' for k in
           ['title.ratings', 'title.basics', 'title.principals', 'name.basics', 'title.crew', 'title.episode']}
for size in ('32m', '25m'):
    SOURCES[size] = f'https://files.grouplens.org/datasets/movielens/ml-{size}.zip'
SOURCES['anime'] = 'https://raw.githubusercontent.com/Fribb/anime-lists/master/anime-list-full.json'


def request(url, data=None, timeout=40, **headers):
    req = urllib.request.Request(url, data, {'User-Agent': 'generic-client', **headers})
    return urllib.request.urlopen(req, timeout=timeout, context=TLS)


def fetch(key):
    # MovieLens and Tag Genome do not change, so they outlive the build folder.
    path = (DATA / 'movielens' if key in ('32m', '25m') else WORK) / key
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix('.partial-' + key)
    for attempt in range(4):
        try:
            offset = part.stat().st_size if part.exists() else 0
            headers = {'Range': f'bytes={offset}-'} if offset else {}
            with request(SOURCES[key], **headers) as response:
                with part.open('ab' if response.status == 206 else 'wb') as out:
                    shutil.copyfileobj(response, out, 512 * 1024)
                if response.length:
                    raise IOError('short download')
            part.replace(path)
            print(key, path.stat().st_size, flush=True, file=sys.stderr)
            return path
        except OSError as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code == 416:
                part.unlink(missing_ok=True)
            print(key, exc, file=sys.stderr, flush=True)
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def download():
    WORK.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(fetch, SOURCES))


def save(path, obj):
    with writing(path) as draft:
        draft.write_text(json.dumps(obj, ensure_ascii=False, separators=(',', ':')), encoding='utf8')


def television():
    # TVmaze show index (CC BY-SA). Keep the attribution and source with the derived data.
    folder = WORK / 'tv'
    folder.mkdir(exist_ok=True, parents=True)
    for page in range(800):
        path = folder / str(page)
        if path.exists():
            continue
        for attempt in range(4):
            try:
                time.sleep(.6)
                with request(f'https://api.tvmaze.com/shows?page={page}', timeout=12) as res:
                    shows = json.load(res)
                rows = {}
                for show in shows:
                    key = show['externals'].get('imdb')
                    if key:
                        rows[key] = [show['genres'], show['averageRuntime'], show['language'],
                                     html.unescape(re.sub('<[^>]*>', '', show['summary'] or ''))]
                save(path, rows)
                if page % 50 == 0:
                    print('TVmaze', page, len(rows), flush=True, file=sys.stderr)
                break
            except (OSError, ValueError) as exc:
                if getattr(exc, 'code', None) == 404:
                    return
                if attempt == 3:
                    print('TVmaze', page, exc, file=sys.stderr)
                    return False
                time.sleep(2 ** (attempt + 1))


def catalog():
    eligible = {}
    with gzip.open(fetch('title.ratings')) as f:
        next(f)
        for line in f:
            key, rating, votes = line.split()
            if int(votes) >= 300 and float(rating) >= 5:
                eligible[key] = (float(rating), int(votes))
    anime = {}
    for entry in json.loads(fetch('anime').read_bytes()):
        for key in entry.get('imdb_id') or []:
            if entry.get('anilist_id'):
                anime.setdefault(key, entry['anilist_id'])
    rows = {}
    with gzip.open(fetch('title.basics')) as f:
        for line in f:
            key = line[:line.find(b'\t')]
            if key not in eligible:
                continue
            key, kind, name, original, adult, year, end, minutes, genres = line.decode().rstrip().split('\t')
            if kind not in ('movie', 'tvMovie', 'tvSpecial', 'tvSeries', 'tvMiniSeries') or adult != '0' or not year.isdigit():
                continue
            year = int(year)
            rating, votes = eligible[key.encode()]
            series = kind in ('tvSeries', 'tvMiniSeries')
            aid = anime.get(key) if 'Animation' in genres else None
            minimum = 300 if year >= YEAR - 1 or aid else 600 if series else 1500
            if votes < minimum and (votes < 650 or rating < 7.6):
                continue
            if year > YEAR or genres == r'\N' or re.search('Adult|News|Talk-Show|Game-Show', genres):
                continue
            # Reality only as a well liked series.
            if 'Reality-TV' in genres and not (series and rating >= 7.5 and votes >= 2000):
                continue
            minutes = int(minutes) if minutes.isdigit() else 0
            if not series and kind != 'tvSpecial' and minutes and minutes < 40:
                continue
            rows[key] = dict(id=key, type='series' if series else 'movie', name=name, original=original,
                             year=year, rating=rating, votes=votes, minutes=minutes, genres=genres.split(','),
                             anime=bool(aid), aid=aid, cast=[], makers=[], tags=[])
    print('catalog', len(rows), flush=True, file=sys.stderr)
    return rows


def credits(rows):
    eligible = {key.encode(): row for key, row in rows.items()}
    people = {}
    for source in ('title.crew', 'title.principals'):
        with gzip.open(fetch(source)) as f:
            for line in f:
                row = eligible.get(line[:line.find(b'\t')])
                if row is None:
                    continue
                if source == 'title.crew':
                    _, directors, writers = line.rstrip().split(b'\t')
                    for group in (directors, writers):
                        for person in group.split(b',')[:2]:
                            if person.startswith(b'nm') and person not in row['makers']:
                                row['makers'].append(person)
                                people[person] = None
                else:
                    _, _, person, job, _ = line.split(b'\t', 4)
                    if job in (b'actor', b'actress', b'self') and len(row['cast']) < 9 and person not in row['cast']:
                        row['cast'].append(person)
                        people[person] = None
        print(source, len(people), file=sys.stderr, flush=True)
    with gzip.open(fetch('name.basics')) as f:
        for line in f:
            key = line[:line.find(b'\t')]
            if key in people:
                people[key] = line.split(b'\t', 2)[1].decode()
    for row in rows.values():
        for field in ('cast', 'makers'):
            row[field] = [people[p] for p in row[field] if people[p]]
    return rows


def anilist(rows):
    # A bounded, public popularity sample. Keep only useful, non-spoiler signals.
    by_id = {r['aid']: r for r in rows.values() if r['aid']}
    query = """query($p:Int!){Page(page:$p,perPage:50){media(type:ANIME,sort:POPULARITY_DESC,isAdult:false){
        id tags{name rank isMediaSpoiler isGeneralSpoiler} recommendations(sort:RATING_DESC,perPage:12){
        nodes{rating mediaRecommendation{id}}}}}}"""
    for page in range(1, 13):
        path = WORK / f'ani{page}'
        if path.exists():
            continue
        for attempt in range(3):
            try:
                time.sleep(2.2)
                with request('https://graphql.anilist.co', json.dumps(dict(query=query, variables={'p': page})).encode(),
                             **{'Content-Type': 'application/json'}) as res:
                    items = json.load(res)['data']['Page']['media']
                features = {}
                for item in items:
                    if item['id'] not in by_id:
                        continue
                    tags = [t['name'] for t in item['tags'] if t['rank'] >= 60
                            and not (t['isMediaSpoiler'] or t['isGeneralSpoiler'])][:16]
                    recs = {by_id[n['mediaRecommendation']['id']]['id']: n['rating']
                            for n in item['recommendations']['nodes'] if n['rating'] > 0 and
                            (n.get('mediaRecommendation') or {}).get('id') in by_id}
                    features[by_id[item['id']]['id']] = [tags, recs]
                save(path, features)
                break
            except (OSError, KeyError, ValueError, TypeError) as exc:
                print('AniList', exc, file=sys.stderr)
                if attempt == 2:
                    return False
                time.sleep(62 if getattr(exc, 'code', None) == 429 else 3)


def checkpoint(name, fn):
    path = WORK / name
    if not path.exists():
        save(path, fn())
    return json.loads(path.read_bytes())


MOODS = {
    'gripping': 'tense|suspense|suspenseful|gripping|thriller|exciting|survival|conspiracy|battle royale',
    'funny': 'funny|funny as hell|very funny|hilarious|slapstick|witty|parody|satire|gag humor|surreal comedy',
    'strange': 'surreal|surrealism|weird|bizarre|absurd|strange|psychedelic|dreamlike|mindfuck|experimental',
    'beautiful': 'visually stunning|beautifully filmed|beautiful scenery|visually appealing|amazing cinematography|scenic|amazing photography|studio ghibli|beautiful',
    'sad': 'sad|tear jerker|tragedy|sad but good|heartbreaking|depressing|poignant|bittersweet|terminal illness',
    'easy': 'feel-good|feel good movie|heartwarming|sweet|cute|fun movie|whimsical|iyashikei|slice of life',
}
MOOD_TAGS = [s.split('|') for s in MOODS.values()]


def mlfile(archive, name):
    return archive.open(archive.namelist()[0].split('/')[0] + '/' + name + '.csv')


def csvrows(archive, name):
    with io.TextIOWrapper(mlfile(archive, name), encoding='utf8') as f:
        reader = csv.reader(f)
        next(reader)
        yield from reader


def links(archive, rows):
    return {int(mid): rows['tt' + imdb] for mid, imdb, _ in csvrows(archive, 'links') if 'tt' + imdb in rows}


def genome(rows):
    with zipfile.ZipFile(fetch('25m')) as z:
        lookup = links(z, rows)
        tags = [t for _, t in csvrows(z, 'genome-tags')]
        scores = []
        with mlfile(z, 'genome-scores') as f:
            next(f)
            while chunk := f.readlines(8000000):
                scores.append(np.fromstring(b''.join(chunk).replace(b'\n', b','), sep=',', dtype='f').reshape(-1, 3)[:, ::2].copy())
        matrix = np.concatenate(scores).reshape(-1, len(tags), 2)
        for group in matrix:
            row = lookup.get(int(group[0, 0]))
            if row is None:
                continue
            values = group[:, 1]
            row['moods'] = []
            for names in MOOD_TAGS:
                best = sorted([float(values[tags.index(t)]) for t in names if t in tags], reverse=True)
                row['moods'].append(round(.7 * best[0] + .3 * best[1], 3))
            row['tags'] = [tags[i] for i in np.argsort(-values)[:55] if values[i] > .57]
    return {k: [r['moods'], r['tags']] for k, r in rows.items() if 'moods' in r}


def tastes(rows):
    with zipfile.ZipFile(fetch('32m')) as z:
        lookup = links(z, rows)
        ids = {key: i for i, key in enumerate(rows, 1)}
        mapping = np.zeros(max(lookup) + 1, 'i')
        for mid, r in lookup.items():
            mapping[mid] = ids[r['id']]
        likes = []
        with mlfile(z, 'ratings') as f:
            next(f)
            while chunk := f.readlines(16000000):
                ratings = np.fromstring(b''.join(chunk).replace(b'\n', b','), sep=',', dtype='f').reshape(-1, 4)
                good = ratings[(ratings[:, 2] >= 4) & (ratings[:, 1] < len(mapping)), :2].astype('i')
                good[:, 1] = mapping[good[:, 1]]
                likes.append(good[good[:, 1] > 0])
        user, film = np.concatenate(likes).T
        # A random cap keeps prolific raters from dominating and bounds lookup cost.
        rng = np.random.default_rng(42)
        order = np.lexsort((rng.random(len(user)), user))
        user, film = user[order], film[order]
        starts = np.bincount(user).cumsum() - np.bincount(user)
        pos = np.arange(len(user)) - starts[user]
        keep = pos < 128
        user, film = user[keep], film[keep]
        table = np.zeros((len(starts), 128), 'H' if len(ids) < 65535 else 'i')
        table[user, pos[keep]] = film
        counts = np.bincount(film, minlength=len(ids) + 1)
        with writing(WORK / 'likes.npz') as draft, draft.open('wb') as out:
            np.savez(out, table=table, users=user[np.argsort(film, kind='stable')], offsets=counts.cumsum())
        print('likes', len(user), file=sys.stderr, flush=True)


def movie_tags(rows):
    with zipfile.ZipFile(fetch('32m')) as z:
        lookup = links(z, rows)
        tags = defaultdict(Counter)
        genres = {}
        for mid, _, gs in csvrows(z, 'movies'):
            if int(mid) in lookup:
                genres[lookup[int(mid)]['id']] = [g for g in gs.split('|') if g not in ('(no genres listed)', 'IMAX')]
        for _, mid, tag, _ in csvrows(z, 'tags'):
            if int(mid) in lookup and len(tag) < 42:
                tags[lookup[int(mid)]['id']][tag.casefold().strip()] += 1
        return {key: [gs, [t for t, n in tags[key].most_common(40) if n >= 3]] for key, gs in genres.items()}


def movies(rows):
    if not (WORK / 'likes.npz').exists():
        tastes(rows)
    checkpoint('genome', lambda: genome(rows))
    checkpoint('tags', lambda: movie_tags(rows))


def fold(s):
    s = unicodedata.normalize('NFKD', s.casefold())
    return ' '.join(re.findall(r'[^\W_]+', ''.join(c for c in s if not unicodedata.combining(c))))


def family(name):
    return fold(re.split(r'[:：]| - | Part | (?:[2-9]|II|III|IV)\b', name)[0])


# A shared vocabulary for synopses and community tags across formats.
THEMES = {
    'workplace': r'workplace|office|co.?workers|boss|employees|staff|colleagues|regional manager',
    'mockumentary': r'mockumentary|documentary.style|fake documentary|camera crew',
    'small town': r'small town|quiet town|village|rural|town in|sleepy town',
    'disappearance': r'disappear\w*|missing|vanish\w*|abduct\w*|kidnap\w*',
    'secrets': r'secrets?|double lives|secret lives|hidden past|dark past',
    'time travel': r'time travel\w*|time loop|through time|back in time|timelines?|alternate reality|parallel universe',
    'supernatural': r'supernatural|paranormal|ghosts?|spirits?|haunt\w*|psychic',
    'dystopia': r'dystopi\w*|post.apocalyptic|apocalypse|end of the world|totalitarian',
    'space': r'space|galaxy|galaxies|planets?|interstellar|astronauts?|spaceship\w*|space opera',
    'politics': r'politic\w*|power struggle|throne|empire|rebellion|kingdom',
    'murder': r'murder\w*|homicide|serial killer|killings?',
    'investigation': r'detectives?|investigat\w*|police|fbi',
    'heist': r'heist|robbery|thieves|bank robbers',
    'espionage': r'espionage|spies|spy|cia|secret agent\w*',
    'survival': r'surviv\w*|stranded|trapped',
    'magic': r'magic\w*|wizards?|witch\w*|fairy tales?|sorcery|enchanted',
    'school': r'school|college|classmates|students?',
    'friendship': r'friends|friendship|buddy movie|roommates',
    'family bonds': r'families|family saga|siblings|family bonds|father.son|mother.daughter',
    'revenge': r'revenge|vengeance|avenge',
    'medical': r'hospital|doctors?|medic\w*|surgeon\w*',
    'war': r'war|soldiers?|military|battlefield|army',
    'technology': r'artificial intelligence|robots?|virtual reality|technology|cyberpunk|androids?',
}
PATTERNS = [(name, re.compile(r'\b(?:' + pattern + r')\b')) for name, pattern in THEMES.items()]
RENAME = {'Science-Fiction': 'Sci-Fi', 'Children': 'Family', 'Anime': 'Animation', 'Sports': 'Sport',
          'Romantic': 'Romance', 'Music': 'Music'}


def enrich(rows):
    for path in (WORK / 'tv').glob('[0-9]*'):
        for key, (genres, mins, lang, summary) in json.loads(path.read_bytes()).items():
            if key in rows and rows[key]['type'] == 'series':
                r = rows[key]
                r['genres'].extend(genres)
                r['minutes'] = r['minutes'] or mins or 0
                r['language'] = lang
                r['summary'] = summary
                if lang == 'Japanese' and 'Animation' in r['genres']:
                    r['anime'] = True
    for path in WORK.glob('ani[0-9]*'):
        for key, (tags, recs) in json.loads(path.read_bytes()).items():
            rows[key]['tags'].extend(t.casefold() for t in tags)
            rows[key]['recs'] = recs
    for key, (moods, tags) in json.loads((WORK / 'genome').read_bytes()).items():
        rows[key]['moods'] = moods
        rows[key]['tags'].extend(tags)
    for key, (genres, tags) in json.loads((WORK / 'tags').read_bytes()).items():
        rows[key]['genres'].extend(genres)
        rows[key]['tags'].extend(tags)
    stats = defaultdict(list)
    for r in rows.values():
        r['genres'] = list(dict.fromkeys(RENAME.get(g, g) for g in r['genres']))
        r['cast'] = list(dict.fromkeys(r['cast']))
        r['tags'] = list(dict.fromkeys(r['tags']))
        if 'moods' in r:
            for field in ('genres', 'makers', 'tags'):
                for feature in r[field]:
                    stats[feature].append(r['moods'])
    means = {k: np.mean(v, axis=0) for k, v in stats.items() if len(v) > 1}
    for r in rows.values():
        desc = (r.get('summary', '') + ' ' + ' '.join(r['tags'])).casefold()
        r['themes'] = [name for name, p in PATTERNS if p.search(desc)]
        if 'moods' not in r:
            features = r['genres'] + r['makers'] * 2 + r['tags'] + r['themes']
            values = [means[k] for k in features if k in means]
            scores = np.mean(values, axis=0) if values else np.zeros(6)
            for i, tags in enumerate(MOOD_TAGS):
                if set(tags).intersection(r['tags'] + r['themes']):
                    scores[i] = max(.86, scores[i])
            r['moods'] = scores.round(3).tolist()
        r.pop('aid', None)
    return list(rows.values())


# Explicit subjects only. Avoid years, filming locations, studios and production trivia.
TOPIC_ALIASES = {
    'first world war': 'World War I', 'world war i': 'World War I', 'world war ii': 'World War II',
    'second world war': 'World War II', 'trench warfare': 'trench warfare', 'vietnam war': 'the Vietnam War',
    'ghost': 'ghosts', 'ghost story': 'ghosts', 'witchcraft': 'witchcraft', 'zombie apocalyptic fiction': 'zombies',
    'utopian and dystopian fiction': 'dystopia', 'post apocalyptic fiction': 'life after the apocalypse',
    'police television drama': 'police work', 'police': 'police work', 'detective': 'detectives',
    'trial': 'court cases', 'courtroom drama': 'court cases', 'road movie': 'road trips', 'road trip': 'road trips',
    'boxing': 'boxing', 'basketball': 'basketball', 'baseball': 'baseball', 'chess': 'chess',
    'satirical': 'satire', 'comedy horror': 'horror comedy', 'horror comedy': 'horror comedy',
    'love triangle': 'love triangles', 'space flight': 'space travel', 'supernatural fiction': 'the supernatural',
    'nuclear bomb': 'nuclear weapons', 'terrorism': 'terrorism', 'bank heist': 'heists',
    'real serial killers': 'serial killers', 'time loop fiction': 'time loops', 'artificial intelligence in fiction': 'artificial intelligence',
    'bank robberies': 'heists', 'alien visitations': 'aliens', 'magic tricks': 'stage magic', 'stage magic': 'stage magic',
    'chef': 'cooking', 'chefs': 'cooking', 'restaurants': 'cooking', 'restaurant': 'cooking',
    'temporal paradoxes': 'time travel', 'temporal paradox': 'time travel',
    'causal loop': 'time loops', 'time loop': 'time loops', 'parallel universe fiction': 'parallel worlds',
    'parallel universe': 'parallel worlds', 'parallel universes': 'parallel worlds',
    'alternate universe': 'parallel worlds',
    'dream world': 'dreams', 'dream': 'dreams', 'missing person': 'missing people',
    'disappearance': 'missing people', 'small town': 'small towns', 'workplace': 'life at work',
    'dystopian': 'dystopia', 'post apocalyptic': 'life after the apocalypse', 'mockumentary': 'mockumentaries',
    'heist': 'heists', 'alien invasion': 'alien invasions', 'extraterrestrial life': 'aliens',
    'space adventure': 'space adventures', 'space opera': 'space adventures',
    'superhero': 'superheroes', 'superpower': 'superpowers', 'zombie': 'zombies',
    'drug trafficking': 'the drug trade', 'the illegal drug trade': 'the drug trade',
    'serial killer': 'serial killers', 'detective fiction': 'detectives', 'spy': 'spies',
    'espionage': 'spies', 'legal drama': 'court cases', 'courtroom': 'court cases',
    'dark comedy': 'black comedy', 'dark fantasy': 'dark fantasy', 'romantic comedy': 'romantic comedy',
    'medical drama': 'medicine', 'dysfunctional family': 'dysfunctional families',
    'artificial intelligence': 'artificial intelligence', 'conspiracy theory': 'conspiracy theories',
    'coming of age': 'growing up', 'high school': 'high school', 'bank robbery': 'bank robberies',
    'survival skill': 'survival', 'capitalism': 'capitalism', 'banking': 'banking', 'financial crisis of 2007–2008': 'financial crises',
    'stock market': 'the stock market', 'stock exchange': 'the stock market', 'wall street': 'Wall Street',
    'tennis': 'tennis', 'association football': 'football', 'body horror': 'body horror',
    'financial crisis': 'financial crises', 'cooking': 'cooking',
    'food': 'food', 'business': 'business', 'police procedural': 'police work',
    'interstellar travel': 'space travel', 'extraterrestrial intelligence': 'aliens',
    'cyberpunk': 'cyberpunk', 'apocalyptic': 'the end of the world', 'alternate history': 'alternate history',
    'revenge': 'revenge', 'organized crime': 'organized crime', 'magic': 'magic',
    'monster': 'monsters', 'supernatural': 'the supernatural', 'vampire': 'vampires',
    'psychological thriller': 'psychological thrillers', 'survival': 'survival', 'deserts': 'the desert',
    'fictional planets': 'other planets', 'the future': 'the future', 'rebellion': 'rebellions',
    'virtual reality': 'virtual reality', 'mental illness': 'mental illness', 'murder': 'murder',
    'the cold war': 'the Cold War', 'cold war': 'the Cold War', 'black holes': 'black holes',
    'climate change': 'climate change', 'friendship': 'friendship', 'robot': 'robots',
    'supernatural horror': 'supernatural horror', 'slasher': 'slasher horror', 'historical drama': 'period drama',
    'kidnapping': 'kidnapping', 'surreal comedy': 'surreal comedy', 'satire': 'satire',
    'high fantasy': 'high fantasy', 'isekai': 'other worlds', 'mythology': 'mythology',
    'political thriller': 'political thrillers', 'film noir': 'film noir', 'neo noir': 'neo-noir',
    'martial arts': 'martial arts', 'samurai': 'samurai', 'pirate': 'pirates', 'werewolf': 'werewolves',
    'prison': 'prison', 'gangster': 'gangsters', 'time travel': 'time travel', 'money': 'money',
    'whodunit': 'whodunits', 'murder mystery': 'murder mysteries', 'warfare': 'war',
    'found footage': 'found footage', 'politics': 'politics', 'journalism': 'journalism',
    'conspiracy': 'conspiracies', 'amnesia': 'amnesia', 'memory': 'memory', 'cloning': 'cloning',
}
CATEGORY_THEME = re.compile(r'\b(' + '|'.join(sorted(map(re.escape, TOPIC_ALIASES), key=len, reverse=True)) + r')\b')
TOPIC_LABEL = {
    'horror comedy': 'Horror comedies', 'road trips': 'On the road',
    'small towns': 'Set in a small town', 'life at work': 'Life at work', 'the future': 'Set in the future',
    'the desert': 'Set in the desert', 'other planets': 'On other planets', 'space adventures': 'Space adventures',
    'mockumentaries': 'Mockumentaries', 'dystopia': 'Dystopian worlds', 'growing up': 'Growing up',
    'high school': 'High school life', 'period drama': 'Period dramas', 'murder mysteries': 'Murder mysteries',
    'political thrillers': 'Political thrillers', 'psychological thrillers': 'Psychological thrillers',
    'life after the apocalypse': 'After the apocalypse', 'time loops': 'Caught in a time loop',
    'the supernatural': 'The supernatural', 'high fantasy': 'High fantasy', 'dark fantasy': 'Dark fantasy',
    'body horror': 'Body horror', 'supernatural horror': 'Supernatural horror', 'neo-noir': 'Neo-noir',
    'satire': 'Satire', 'surreal comedy': 'Surreal comedy', 'black comedy': 'Black comedy',
    'romantic comedy': 'Romantic comedy', 'film noir': 'Film noir', 'found footage': 'Found footage',
    'whodunits': 'Whodunits', 'cyberpunk': 'Cyberpunk', 'slasher horror': 'Slasher horror',
}


def topic_label(topic):
    return TOPIC_LABEL.get(topic, 'About ' + topic)


def wiki_themes(categories, labels):
    themes = set()
    for title in categories:
        text = title.lower().replace('-', ' ')
        if re.search(r'award|nominat| winners| shot | created by | produced | directed | based on | studios| networks?| channel| adapted | franchise| language| soundtrack| scored ', text):
            continue
        subject = re.search(r'\b(?:films|series|television shows|fiction|works|anime and manga) about (.+)$', text)
        if subject:
            key = subject[1]
            if key in TOPIC_ALIASES:
                themes.add(TOPIC_ALIASES[key])
            elif re.fullmatch('[a-z ]{3,32}', key) and not re.search('filicide|fratricide|incest|suicide|rape|sexual|abuse|death of|murder of|language', key):
                themes.add(key)
        elif re.search(r'\b(?:films|television shows|series) set (in|on) ', text):
            place = text.split(' set ')[1][3:]
            if place in ('deserts', 'the future', 'fictional planets', 'small towns'):
                themes.add(TOPIC_ALIASES.get(place, place))
        elif re.search(r'(?:films|television series|anime and manga|fiction|sitcoms)$', text):
            themes.update(TOPIC_ALIASES[t] for t in CATEGORY_THEME.findall(text))
    for label in labels:
        key = re.sub(r' (?:television series|television program|film|anime and manga)$', '', label.lower().replace('-', ' '))
        if key in TOPIC_ALIASES:
            themes.add(TOPIC_ALIASES[key])
    return themes


STORY_CLUES = {t: re.compile(r'\b(?:' + pattern + r')\b') for t, pattern in {
    'time loops': r'time loop|same day (?:over|again)|reliv\w* (?:the |her |his )?same day',
    'parallel worlds': r'parallel (?:universes?|worlds?|realities)|alternate (?:realities|reality|universes?)',
    'small towns': r'(?:small|sleepy|quiet|remote) (?:town|village)',
    'missing people': r'disappearance of|missing (?:girl|person|people|child|boy)|vanishes',
    'time travel': r'time travel\w*|through time|back in time|travel\w* (?:to the past|into the future)',
    'life at work': r'workplace|co.workers|employees|office workers|regional manager',
    'mockumentaries': r'mockumentary|mock documentary',
    'cooking': r'chefs?|restaurants?|kitchen staff',
    'space adventures': r'spaceships?|starships?|galaxy|interstellar|outer space|space station|solar system|space fleet',
    'lawyers': r'lawyers?|law firm|defense attorney|barrister',
    'football': r'soccer|football club|football team', 'high school': r'high school',
    'politics': r'politician|politicians|election campaign|prime minister|white house',
    'the drug trade': r'drug dealers?|drug cartel|drug trade|drug trafficking',
    'serial killers': r'serial killers?|serial murders?',
    'the supernatural': r'supernatural|paranormal',
    'superheroes': r'superheroes|superhero|superpowers',
    'medicine': r'doctors|hospital|surgeons?', 'aliens': r'aliens?|extraterrestrials?',
    'spies': r'spies|spy|espionage', 'business': r'corporate|business empire|big business',
    'police work': r'police department|police officers?|homicide detectives?',
    'survival': r'survivors|fight for survival', 'plane crashes': r'plane crash|plane crashes|crash lands',
}.items()}


def attach_themes(rows):
    categories = wiki_cache('subjects')
    topics = wiki_cache('wikidata')
    for r in rows:
        key = r['id']
        found = wiki_themes(categories.get(key, []), topics.get(key, [None, []])[1])
        # Genome tags are predictions. Keep them for ranking, never report them as verified plot facts.
        story = r.get('summary', '').lower()
        for topic, pattern in STORY_CLUES.items():
            if pattern.search(story):
                found.add(topic)
        r['topics'] = sorted(found)
        r['inferred'] = sorted({TOPIC_ALIASES[t.replace('-', ' ')] for t in r['tags']
                                if t.replace('-', ' ') in TOPIC_ALIASES} - found)


def wiki_json(host, path, params, before=None):
    from urllib.parse import urlencode
    for attempt in range(3):
        if before:
            before()
        try:
            with request('https://' + host + path + '?' + urlencode(params), timeout=18) as res:
                return json.load(res)
        except (OSError, ValueError) as exc:
            print(host, str(exc)[:65], file=sys.stderr, flush=True)
            if attempt == 2:
                raise
            delay = getattr(exc, 'headers', {}).get('Retry-After', '0')
            if delay.isdigit() and int(delay) > 30:
                raise
            time.sleep(max(int(delay) if delay.isdigit() else 0, 5 * 2**attempt))


def wiki_pages(keys, pages=False, before=None):
    ids = ' '.join(json.dumps(k) for k in keys)
    fields = ('?page schema:about ?item; schema:isPartOf <https://en.wikipedia.org/>; schema:name ?title.'
              if pages else 'VALUES ?predicate {wdt:P921 wdt:P136} ?item ?predicate ?topic. '
              '?topic rdfs:label ?label. FILTER(lang(?label)="en")')
    query = ('SELECT ?id ?title ?label WHERE { VALUES ?id { ' + ids +
             ' } ?item wdt:P345 ?id. ' + fields + ' }')
    try:
        result = wiki_json('query.wikidata.org', '/sparql', dict(query=query, format='json'), before)
    except (TimeoutError, urllib.error.HTTPError) as err:
        if len(keys) <= 75 or getattr(err, 'code', 504) not in (502, 504):
            raise
        mid = len(keys)//2
        return {**wiki_pages(keys[:mid], pages, before), **wiki_pages(keys[mid:], pages, before)}
    records = {key: [None, []] for key in keys}
    for r in result['results']['bindings']:
        pair = records[r['id']['value']]
        if 'title' in r:
            pair[0] = r['title']['value']
        if 'label' in r:
            pair[1].append(r['label']['value'])
    return records


def categories(titles, deadline, before=None):
    params = dict(action='query', format='json', formatversion=2, prop='categories', clshow='!hidden',
                  cllimit=500, titles='|'.join(titles))
    found = defaultdict(list)
    while True:
        if time.monotonic() + 7 >= deadline:
            raise TimeoutError()
        if not before:
            time.sleep(6.25)
        data = wiki_json('en.wikipedia.org', '/w/api.php', params, before)
        for page in data['query']['pages']:
            found[page['title']].extend(cat['title'][9:] for cat in page.get('categories', []))
        if 'continue' not in data:
            return found
        params.update(data['continue'])


def wiki_cache(name, additions=None):
    path = DATA / (name + '.jsonl')
    if additions is not None:
        with path.open('a', encoding='utf8') as out:
            out.write('\n' + json.dumps(additions, ensure_ascii=False))
        return
    cache = {}
    if path.exists():
        # A write that was cut off can end in half a letter.
        with path.open(encoding='utf8', errors='replace') as source:
            for line in source:
                try:
                    cache.update(json.loads(line))
                except ValueError:
                    pass  # interrupted last batch
    return cache


# Initial budget. The server fills in the rest between requests.
WIKI_LIMIT = 1400


def wikipedia(rows, deadline):
    topics, cached = wiki_cache('wikidata'), wiki_cache('subjects')
    keys = sorted(rows, key=lambda k: rows[k]['votes'] * (3 if rows[k]['type'] == 'series'
                  or rows[k]['year'] >= YEAR-4 else 1), reverse=True)

    pages = wiki_cache('enwiki')
    pages.update({k: v[0] for k, v in topics.items() if v[0]})
    def category_worker():
        for i in range(0, min(len(keys), WIKI_LIMIT), 50):
            if time.monotonic() > deadline:
                return
            group = [k for k in keys[i:i+50] if k not in cached and pages.get(k)]
            if not group:
                continue
            try:
                result = categories([pages[k] for k in group], deadline)
                wiki_cache('subjects', {k: result[pages[k]] for k in group})
            except (OSError, KeyError, ValueError):
                return

    missing = [k for k in keys if k not in topics]
    with ThreadPoolExecutor(1) as pool:
        try:
            unlinked = [k for k in keys[:WIKI_LIMIT] if k not in pages]
            for i in range(0, len(unlinked), 300):
                if time.monotonic() >= deadline:
                    break
                batch = unlinked[i:i+300]
                links = {k: v[0] for k, v in wiki_pages(batch, True).items()}
                wiki_cache('enwiki', links)
                pages.update(links)
                time.sleep(1.2)
            pool.submit(category_worker)
            for i in range(0, len(missing), 300):
                if time.monotonic() > deadline:
                    break
                batch = missing[i:i+300]
                records = wiki_pages(batch)
                wiki_cache('wikidata', records)
                if i % 1500 == 0 and len(missing) > 300:
                    print('Wikidata', i, sum(bool(v[1]) for v in records.values()), file=sys.stderr, flush=True)
                time.sleep(1.2)
        except (OSError, KeyError, ValueError) as exc:
            print('Wikidata paused', str(exc)[:70], file=sys.stderr)


if __name__ == '__main__' and '--themes' in sys.argv:
    wikipedia({r['id']: r for r in json.loads((DATA / 'index.json').read_bytes())}, time.monotonic()+990)
    sys.exit()


# The words a wish can name: Wikidata's country, and for some also the original language.
ORIGINS = {'american': ('Q30',), 'british': ('Q145',), 'danish': ('Q35', 'Q9035'), 'swedish': ('Q34', 'Q9027'),
           'norwegian': ('Q20', 'Q9043'), 'finnish': ('Q33', 'Q1412'), 'icelandic': ('Q189', 'Q294'),
           'german': ('Q183',), 'french': ('Q142', 'Q150'), 'italian': ('Q38', 'Q652'), 'spanish': ('Q29',),
           'japanese': ('Q17', 'Q5287'), 'korean': ('Q884', 'Q9176'), 'chinese': ('Q148',), 'indian': ('Q668',),
           'russian': ('Q159', 'Q7737'), 'polish': ('Q36', 'Q809'), 'dutch': ('Q55', 'Q7411'), 'belgian': ('Q31',),
           'austrian': ('Q40',), 'swiss': ('Q39',), 'irish': ('Q27',), 'portuguese': ('Q45',), 'brazilian': ('Q155',),
           'mexican': ('Q96',), 'argentinian': ('Q414',), 'canadian': ('Q16',), 'australian': ('Q408',),
           'turkish': ('Q43', 'Q256'), 'iranian': ('Q794', 'Q9168'), 'israeli': ('Q801',), 'thai': ('Q869', 'Q9217'),
           'czech': ('Q213', 'Q9056'), 'greek': ('Q41',), 'hungarian': ('Q28',)}
# Original languages (ISO 639-1): the name, and Wikidata's code or codes.
LANGUAGES = {'en': ('English', 'Q1860'), 'da': ('Danish', 'Q9035'), 'sv': ('Swedish', 'Q9027'),
             'no': ('Norwegian', 'Q9043', 'Q25167'), 'fi': ('Finnish', 'Q1412'), 'is': ('Icelandic', 'Q294'),
             'de': ('German', 'Q188'), 'fr': ('French', 'Q150'), 'it': ('Italian', 'Q652'), 'es': ('Spanish', 'Q1321'),
             'pt': ('Portuguese', 'Q5146'), 'nl': ('Dutch', 'Q7411'), 'pl': ('Polish', 'Q809'),
             'ru': ('Russian', 'Q7737'), 'ja': ('Japanese', 'Q5287'), 'ko': ('Korean', 'Q9176'),
             'zh': ('Chinese', 'Q7850', 'Q9192', 'Q9186'), 'hi': ('Hindi', 'Q1568'), 'ta': ('Tamil', 'Q5885'),
             'te': ('Telugu', 'Q8097'), 'tr': ('Turkish', 'Q256'), 'fa': ('Persian', 'Q9168'),
             'he': ('Hebrew', 'Q9288'), 'ar': ('Arabic', 'Q13955'), 'th': ('Thai', 'Q9217'),
             'cs': ('Czech', 'Q9056'), 'el': ('Greek', 'Q36510'), 'hu': ('Hungarian', 'Q9067')}
PLAIN = str.maketrans({"'": None, '’': None, 'ø': 'o', 'Ø': 'o', 'æ': 'ae', 'Æ': 'ae'})
SERIES = ('tvSeries', 'tvMiniSeries')


def plain_name(text):
    return fold(text.translate(PLAIN))


def typos(word):
    """Every spelling one slip away."""
    letters = 'abcdefghijklmnopqrstuvwxyz0123456789 '
    cuts = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    found = {a + b[1:] for a, b in cuts if b} | {a + b[1] + b[0] + b[2:] for a, b in cuts if len(b) > 1}
    found |= {a + c + b[1:] for a, b in cuts if b for c in letters} | {a + c + b for a, b in cuts for c in letters}
    found.discard(word)
    return list(found)


def imdb_rows(key):
    with gzip.open(fetch(key), 'rt', encoding='utf8', newline='\n') as f:
        next(f)
        for line in f:
            yield line.rstrip('\n').split('\t')


def wikidata_titles(label, parts):
    """IMDb numbers of the works that match any of these."""
    query = 'SELECT ?id WHERE { ' + ' UNION '.join(parts) + ' ?item wdt:P345 ?id }'
    url = 'https://query.wikidata.org/sparql?' + urllib.parse.urlencode(dict(query=query, format='json'))
    for attempt in range(3):
        try:
            with request(url, timeout=75) as res:
                found = json.load(res)['results']['bindings']
            return [int(r['id']['value'][2:]) for r in found if re.fullmatch(r'tt\d+', r['id']['value'])]
        except (OSError, ValueError, KeyError) as exc:
            print('Wikidata', label, str(exc)[:60], file=sys.stderr, flush=True)
            time.sleep(5 * 2**attempt)
    return []   # the word is then answered with ok: false, the language left out


def origins(word):
    codes = ORIGINS[word]
    return wikidata_titles(word, ['{?item wdt:P495 wd:%s}' % codes[0]] + ['{?item wdt:P364 wd:%s}' % c for c in codes[1:]])


def spoken(code):
    return wikidata_titles(code, ['{?item wdt:P364 wd:%s}' % c for c in LANGUAGES[code][1:]])


def episode_counts():
    """(series, seasons, episodes) from IMDb; specials and unnumbered ones count as neither."""
    seasons, episodes = defaultdict(set), Counter()
    for _, series, season, number in imdb_rows('title.episode'):
        if season.isdigit() and number.isdigit() and season != '0':
            tt = int(series[2:])
            seasons[tt].add(season)
            episodes[tt] += 1
    return ((tt, len(seasons[tt]), n) for tt, n in episodes.items())


def light_list(path):
    """Every film and series that is not for adults, on disk: for looking up, not for suggesting."""
    draft = path.with_name(path.name + '.tmp')
    draft.unlink(missing_ok=True)
    scores = {int(r[0][2:]): (float(r[1]), int(r[2])) for r in imdb_rows('title.ratings')}
    db = sqlite3.connect(draft)
    db.executescript('''PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
        CREATE TABLE raw(tt INTEGER, name TEXT, original TEXT, year INT, kind TEXT, minutes INT, genres TEXT,
                         rating REAL, votes INT, key TEXT, okey TEXT);''')

    def titles():
        for tt, kind, name, original, adult, year, _, minutes, genres in imdb_rows('title.basics'):
            if kind not in ('movie', 'tvMovie', 'tvSpecial', 'video', *SERIES) or adult != '0' or 'Adult' in genres:
                continue
            rating, votes = scores.get(int(tt[2:]), (0, 0))
            # Most direct-to-video entries are extras and clips; keep those that people have seen.
            if kind == 'video' and votes < 100:
                continue
            key, okey = plain_name(name), plain_name(original)
            yield (int(tt[2:]), name, None if original == name else original, int(year) if year.isdigit() else 0,
                   kind, int(minutes) if minutes.isdigit() else 0, '' if genres == r'\N' else genres,
                   rating, votes, key, None if okey == key else okey)
    db.executemany('INSERT INTO raw VALUES(?,?,?,?,?,?,?,?,?,?,?)', titles())
    # n is the rank by votes, so that every search can stop at the best known.
    db.executescript('''
        CREATE TABLE titles(n INTEGER PRIMARY KEY, tt INTEGER, name TEXT, original TEXT, year INT, kind TEXT,
                            minutes INT, genres TEXT, rating REAL, votes INT, key TEXT, okey TEXT);
        INSERT INTO titles SELECT NULL, * FROM raw ORDER BY votes DESC, year DESC;
        DROP TABLE raw;
        CREATE UNIQUE INDEX by_tt ON titles(tt);
        CREATE INDEX by_key ON titles(key);
        CREATE INDEX by_okey ON titles(okey) WHERE okey IS NOT NULL;
        CREATE INDEX by_year ON titles(year);
        CREATE VIRTUAL TABLE words USING fts5(key, okey, content='', tokenize='trigram');
        INSERT INTO words(rowid, key, okey) SELECT n, key, okey FROM titles;
        CREATE TABLE people(nm INTEGER PRIMARY KEY, name TEXT, key TEXT);
        CREATE TABLE credits(person INT, tt INT, acts INT, PRIMARY KEY(person, tt, acts)) WITHOUT ROWID;
        CREATE TABLE origin(word TEXT, tt INT, PRIMARY KEY(word, tt)) WITHOUT ROWID;
        CREATE TABLE language(code TEXT, tt INT, PRIMARY KEY(code, tt)) WITHOUT ROWID;''')
    # shortcut: people only for titles with votes, to keep the file small; widen if someone is missed.
    rated = {tt for (tt,) in db.execute('SELECT tt FROM titles WHERE votes > 0')}
    people = set()

    def credits_():
        current, count = None, 0
        for tconst, _, person, job, *_ in imdb_rows('title.principals'):
            tt = int(tconst[2:])
            if tt != current:
                current, count = tt, 0
            if job in ('actor', 'actress', 'self') and count < 4 and tt in rated:
                count += 1
                people.add(int(person[2:]))
                yield int(person[2:]), tt, 1
        for tconst, directors, _ in imdb_rows('title.crew'):
            tt = int(tconst[2:])
            if tt in rated:
                for person in directors.split(',')[:2]:
                    if person.startswith('nm'):
                        people.add(int(person[2:]))
                        yield int(person[2:]), tt, 0
    db.executemany('INSERT OR IGNORE INTO credits VALUES(?,?,?)', credits_())
    db.executemany('INSERT OR IGNORE INTO people VALUES(?,?,?)',
                   ((int(r[0][2:]), r[1], plain_name(r[1])) for r in imdb_rows('name.basics') if int(r[0][2:]) in people))
    db.execute('CREATE TABLE episodes(tt INTEGER PRIMARY KEY, seasons INT, episodes INT)')
    db.executemany('INSERT INTO episodes VALUES(?,?,?)', episode_counts())
    for word in ORIGINS:
        db.executemany('INSERT OR IGNORE INTO origin VALUES(?,?)', ((word, tt) for tt in origins(word)))
        time.sleep(1.2)
    for code in LANGUAGES:
        db.executemany('INSERT OR IGNORE INTO language VALUES(?,?)', ((code, tt) for tt in spoken(code)))
        time.sleep(1.2)
    db.executescript('CREATE INDEX by_person ON people(key); CREATE INDEX by_title ON credits(tt);')
    db.commit()
    db.execute('VACUUM')
    db.close()
    draft.replace(path)


def adopt():
    """Move a finished new index into place. Safe to run again if it was stopped halfway."""
    new = DATA / 'new'
    if new.is_dir():
        for name in ('titles.db', 'likes.npz', 'index.json'):
            if (new / name).exists():
                try:
                    (new / name).replace(DATA / name)
                except PermissionError:
                    return
        new.rmdir()


def build(progress, strict=False):
    start = time.monotonic()
    if WORK.exists() and time.time() - WORK.stat().st_ctime > 14 * 86400:
        shutil.rmtree(WORK)
    WORK.mkdir(exist_ok=True, parents=True)
    # Left by a stopped run. IMDb's files change daily, so a half one cannot be continued.
    for path in [*WORK.rglob('*.tmp'), *WORK.glob('*.partial-*')]:
        path.unlink()
    progress(.02, 'Getting the film and series lists')
    with ThreadPoolExecutor(4) as pool:
        tv = pool.submit(television)
        download()
        progress(.26, 'Checking years, ratings and running times')
        rows = checkpoint('catalog', catalog)
        themes = pool.submit(wikipedia, rows, start + 990)
        anime = pool.submit(anilist, rows)
        films = pool.submit(movies, rows)
        (WORK / 'ready').mkdir(exist_ok=True)
        light = None if (WORK / 'ready' / 'titles.db').exists() else pool.submit(light_list, WORK / 'ready' / 'titles.db')
        progress(.39, 'Looking up actors and makers')
        complete = checkpoint('credits', lambda: credits(rows))
        progress(.58, 'Finding films people liked together')
        films.result()
        complete_anime = anime.result()
        progress(.75, 'Matching series with their stories')
        # A new index must not be poorer than the one it replaces.
        if strict and False in (complete_anime, tv.result()):
            raise OSError('TVmaze or AniList did not answer')
        tv.result()   # also passes on its errors when not strict
        progress(.82, 'Finding themes in Wikipedia and Wikidata')
        themes.result()
        progress(.86, 'Listing every film and series')
        if light:
            light.result()
    progress(.9, 'Putting the recommendations together')
    enriched = enrich(complete)
    ready = WORK / 'ready'
    if (DATA / 'model' / 'model.onnx').exists():
        attach_themes(enriched)
        prepare_words(DATA, enriched)
        for r in enriched:
            del r['topics'], r['inferred']
    save(ready / 'index.json', enriched)
    (WORK / 'likes.npz').replace(ready / 'likes.npz')
    adopt()
    ready.rename(DATA / 'new')   # the one step that puts the pair in place; adopt() uses it at the next start
    shutil.rmtree(WORK)
    print(f'{len(rows)} titles in {time.monotonic() - start:.1f}s', file=sys.stderr, flush=True)


def top(scores, n):
    n = min(n, len(scores))
    if not n:
        return []
    subset = np.argpartition(-scores, n-1)[:n]
    return [int(i) for i in subset[np.argsort(-scores[subset])] if np.isfinite(scores[i])]


def image_urls(key):
    return {field: f'https://images.metahub.space/{field}/medium/{key}/img'
            for field in ('poster', 'background', 'logo')}


ALIASES = {'films':'film', 'movies':'film', 'show':'series', 'shows':'series', 'scifi':'sci fi',
           'reality':'reality tv', 'documentaries':'documentary', 'game shows':'game show', 'talk shows':'talk show',
           'science fiction':'sci fi', 'romantic':'romance', 'animated':'animation'}
FILTERS = {
    'like': r'(?:like|similar to|more like)\s+(.+?)(?=\s+(?:but|not|without|under|with|from)\b|$)',
    'person': r'(with|by|starring|directed by)\s+(.+?)(?=\s+(?:but|not|without|under|like|from)\b|$)',
    'time': r'(under|less than|up to|over|at most|shorter than)\s+(\d+|one|two|three|an?)\s*(hours?|hrs?|h|minutes?|mins?|m)\b',
    'decade': r"(?:(?:from|in) (?:the )?)?((?:19|20)?\d0)[’']?s\b",
    'year': r'(?:from |in )?((?:19|20)\d{2})\b',
    'word': r'(?:(?:a|an|the|and|but) )?(?:(not|no|without) )?(sci[- ]?fi|science fiction|reality[- ]tv|game[- ]shows?|talk[- ]shows?|time travel|small town|family bonds|[\w-]+)\b',
    'unknown': r'\S+',
}


def parse(say):
    for clause in re.split(r'[,;\n]+', say[:512]):
        clause = clause.strip()
        while clause:
            for kind, pattern in FILTERS.items():
                m = re.match(pattern, clause, re.I)
                if m:
                    yield kind, m
                    clause = clause[m.end():].strip()
                    break


# Phrases are keyed to evidence, not particular titles. A generic facet like
# "families" should lose to "memory loss" when both are available.
MOOD_LINES = {
    'gripping': ('A tense story about {}', '{} will keep you guessing', 'Expect suspense, with {}'),
    'funny': ('A ridiculous take on {}', 'It pokes fun at {}', 'Come for the laughs, stay for {}'),
    'strange': ('An odd story about {}', 'Expect a surreal take on {}', 'Expect the unexpected with {}'),
    'beautiful': ('A gorgeous look at {}', 'See {} in a whole new light', 'Stunning visuals bring {} to life'),
    'sad': ('A heartbreaking story about {}', 'A tender look at {}', '{} might break your heart'),
    'easy': ('A feel-good story about {}', 'Unwind with {}', 'A gentle take on {}'),
}
MOOD_GENRE = {
    'gripping': ('A tense {}', 'Try this nail-biting {}', 'A {} full of suspense'),
    'funny': ('A laugh-out-loud {}', 'Try this playful {}', 'A {} with a silly streak'),
    'strange': ('A wonderfully odd {}', 'A {} with a surreal streak', 'Try this offbeat {}'),
    'beautiful': ('A gorgeous {}', 'A {} worth seeing for the visuals', 'A beautifully shot {}'),
    'sad': ('A heartbreaking {}', 'A {} that might make you cry', 'Try this bittersweet {}'),
    'easy': ('An easygoing {}', 'A {} to unwind with', 'Try this feel-good {}'),
}
SUBJECTS = {
    'missing people': 'someone gone missing', 'life after the apocalypse': 'surviving the apocalypse',
    'the future': 'life in the future', 'time loops': 'reliving the same day',
    'time travel': 'a trip through time', 'life at work': 'life at work', 'space adventures': 'space travel',
    'small towns': 'small-town life', 'mockumentaries': 'life through a fake documentary lens',
    'other planets': 'life on other planets', 'the desert': 'life in the desert',
    'dystopia': 'a dystopian future', 'serial killers': 'a serial killer', 'dysfunctional families': 'family trouble',
    'the supernatural': 'the supernatural', 'artificial intelligence': 'artificial intelligence',
    'memory erasure and alteration': 'erasing memories', 'music and musicians': 'making music',
    'animals': 'wildlife', 'the holy grail': 'the Holy Grail', 'superheroes': 'superheroes',
    'the afterlife': 'the afterlife', 'parallel worlds': 'parallel worlds', 'memory': 'memories',
    'magic': 'magic', 'friendship': 'friendship', 'survival': 'survival', 'cooking': 'cooking',
    'conspiracy theories': 'conspiracy theories', 'family bonds': 'family ties', 'heists': 'a heist',
    'revenge': 'revenge', 'growing up': 'growing up', 'technology': 'technology', 'aliens': 'alien life',
    'war': 'war', 'journalism': 'journalism', 'high school': 'high school', 'school': 'school life',
    'dreams': 'dreams', 'rebellions': 'rebellion', 'court cases': 'a court case',
    'detectives': 'detectives', 'cyberpunk': 'a high-tech future', 'androids': 'androids',
    'witchcraft': 'witchcraft', 'space travel': 'space travel', 'conspiracies': 'a conspiracy',
    'spies': 'spies', 'virtual reality': 'virtual reality',
    'parenting': 'raising kids', 'dragons': 'dragons', 'football': 'football', 'monsters': 'monsters',
    'ghosts': 'ghosts', 'talking animals': 'talking animals', 'martial arts': 'martial arts',
    'alien invasions': 'an alien invasion', 'gangsters': 'gangsters', 'robots': 'robots', 'vampires': 'vampires',
    'zombies': 'zombies', 'brothers': 'two brothers', 'siblings': 'brothers and sisters', 'sisters': 'sisters',
    'prison': 'life behind bars', 'lawyers': 'lawyers', 'curses': 'a curse', 'actors': 'actors',
    'the Cold War': 'the Cold War', 'World War I': 'the First World War', 'World War II': 'the Second World War',
    'the Vietnam War': 'the Vietnam War', 'police work': 'police work', 'treasure hunting': 'a treasure hunt',
    'werewolves': 'werewolves', 'secret societies': 'a secret society', 'royalty': 'royals',
    'princesses': 'a princess', 'princes': 'a prince', 'scientists': 'scientists', 'dogs': 'dogs', 'cats': 'cats',
    'cloning': 'cloning', 'road trips': 'a road trip', 'boxing': 'boxing', 'journalists': 'journalists',
    'filmmaking': 'making films', 'astronauts': 'astronauts', 'psychic powers': 'psychic powers',
    'con artists': 'con artists', 'pirates': 'pirates', 'sentient toys': 'toys that come alive',
    'dinosaurs': 'dinosaurs', 'body swapping': 'swapping bodies', 'wizards': 'wizards', 'fairies': 'fairies',
    'video games': 'video games', 'bank robberies': 'a bank robbery', 'elves': 'elves', 'giants': 'giants',
    'mermaids': 'mermaids', 'samurai': 'samurai', 'chess': 'chess', 'ballet': 'ballet', 'baseball': 'baseball',
    'basketball': 'basketball', 'tennis': 'tennis', 'auto racing': 'motor racing', 'mythology': 'old myths',
    'the end of the world': 'the end of the world',
}
# SUBJECTS and TOPIC_LABEL are the only themes a reason may name. Everything else stays unsaid:
# violence, abuse, suicide, genocide, illness and dry database subjects. Ranking still uses it all.
# These also need a feel that suits them: nobody calls a serial killer easygoing.
GRIM = {'serial killers', 'gangsters', 'revenge', 'heists', 'bank robberies', 'conspiracies',
        'conspiracy theories', 'spies', 'court cases', 'prison', 'secret societies', 'missing people', 'war',
        'World War I', 'World War II', 'the Vietnam War', 'the Cold War', 'survival', 'dystopia',
        'life after the apocalypse', 'the end of the world'}
GENTLE = {'friendship', 'family bonds', 'cooking', 'high school', 'school', 'growing up', 'parenting', 'dogs', 'cats'}
SIDE = {'dogs', 'cats', 'dragons', 'tennis'}   # often only in the corner of the story
ADJECTIVES = dict(zip(MOODS, ('tense', 'funny', 'strange', 'beautiful', 'moving', 'easygoing')))
GENRE_NOUN = {'Drama':'drama', 'Mystery':'mystery', 'Crime':'crime story', 'Action':'action movie',
              'Animation':'animated story', 'Documentary':'documentary', 'Horror':'horror story',
              'Adventure':'adventure', 'Sci-Fi':'sci-fi story', 'Thriller':'thriller', 'Comedy':'comedy',
              'Romance':'romance', 'Fantasy':'fantasy', 'Family':'family story', 'Western':'western'}

# Require all of a line's clues, so the wording never invents a second plot point.
MOOD_DETAILS = {
    'gripping': [('serial killers|police work', 'A tense hunt for a serial killer'),
                 ('psychological thrillers|Horror', 'Psychological horror that keeps you guessing'),
                 ('superheroes|conspiracy', 'Superheroes caught up in a conspiracy'),
                 ('heists', 'A heist to keep you on edge')],
    'funny': [('mockumentaries|Music|rock and roll', 'A rock documentary spoof with a straight face'),
              ('cosplay|Romance', 'Romance, cosplay and plenty of awkward laughs'),
              ('satire|kings|treasure hunting', 'A royal send-up of kings and quests'),
              ('life at work', 'A good laugh at office life')],
    'strange': [('memory erasure and alteration|Romance', 'What if you could erase a romance?'),
                ('satire|wizards', 'Wizards and satire make a wonderfully odd mix'),
                ('cosmic horror|rural', 'Cosmic horror comes to the countryside')],
    'beautiful': [('animals|Nature', 'Wildlife filmed in breathtaking detail'),
                  ('androids|film noir', 'Androids in a beautifully lit noir world'),
                  ('music and musicians|the afterlife', 'A gorgeous journey through music and the afterlife')],
    'sad': [('World War II|children', 'A child caught up in a terrible war')],
    'easy': [('fish|parenting', 'A warm family adventure under the sea'),
             ('time travel|Comedy', 'Time travel with a lot of laughs'),
             ('romantic comedy|school', 'A gentle school romance to unwind with')],
}
SHARED_DETAILS = [
    ('parallel worlds|the supernatural', 'Parallel worlds with a supernatural twist'),
    ('parallel worlds|dysfunctional families', 'Fractured families and parallel worlds'),
    ('parallel worlds', 'There’s more than one version of reality'),
    ('missing people|small towns', 'Someone disappears in a small town'),
    ('the supernatural|Crime', 'A crime story with a supernatural twist'),
    ('the supernatural|Mystery', 'The mystery takes a supernatural turn'),
    ('the supernatural', 'The supernatural creeps into everyday life'),
    ('time travel|Mystery', 'The clues stretch across different eras'),
    ('time travel', 'The past is within reach'),
    ('steampunk|military', 'Military battles in a steampunk world'),
    ('steampunk', 'Both have that steampunk look'),
    ('military|swordplay', 'Soldiers fighting with swords'),
    ('swordplay|revenge', 'Sword fights and a thirst for revenge'),
    ('military|dystopian|survival|primarily teen cast', 'Young soldiers trapped in a brutal system'),
    ('military|survival', 'Soldiers fighting to stay alive'),
    ('military|kaiju', 'Soldiers take on giant monsters'),
    ('kaiju|primarily teen cast', 'Teenagers face down giant monsters'),
    ('dystopian|survival', 'A fight to survive in a brutal world'),
    ('medieval|revenge', 'Revenge in a medieval world'),
    ('coming of age|survival', 'Growing up means fighting to stay alive'),
    ('coming of age|orphan', 'Growing up without parents'),
    ('gore|Action', 'The fights get just as bloody'),
    ('swordplay', 'More battles fought blade to blade'),
    ('revenge', 'Revenge drives the story'),
    ('the desert|the future', 'A future full of desert landscapes'),
    ('the desert', 'Both take you deep into the desert'),
    ('rebellions', 'Another uprising against those in power'),
    ('dreams', 'Dreams play tricks on you here too'),
    ('other planets', 'Another journey beyond Earth'),
    ('space adventures|Action', 'More action on a galactic scale'),
    ('space adventures', 'Another adventure across space'),
    ('the future', 'Another glimpse of the distant future'),
    ('Mystery|Crime|Sci-Fi', 'A crime story that keeps you guessing'),
    ('Mystery|Crime', 'A crime that keeps you guessing'),
    ('Mystery|Sci-Fi', 'A sci-fi puzzle to piece together'),
    ('Mystery|Supernatural', 'A mystery that defies the usual rules'),
    ('Mystery|Sci-Fi|Drama', 'A human drama inside a sci-fi mystery'),
    ('space adventures|Action|Adventure', 'Big battles far from home'),
    ('space adventures|Action', 'A whole galaxy’s worth of action'),
    ('Action|Adventure', 'A big adventure with hardly a breather'),
    ('dysfunctional families', 'Trouble runs in the family here too'),
    ('Action|Adventure', 'Another adventure packed with action'),
]


def lines_for(patterns, clues):
    for keys, line in patterns:
        if all(key in clues for key in keys.split('|')):
            yield line


# ---- free sentences ----
JUNK = re.compile(r'oscar|imdb|based on a (?!true)|adapted|^good|great|^bd|netflix|dvd|seen|tumey|criterion|national film|golden|'
                  r'movie to|nudity \(|^original$|interesting|excellent|owned|library|overrated|predictable|\d{3}|^pg|^r$|'
                  r'classic$|masterpiece|^story$|^good |watch')
DANISH = {'komedie': 'comedy', 'gyser': 'horror', 'gyserfilm': 'horror', 'krimi': 'crime', 'dokumentar': 'documentary',
          'serie': 'series', 'serien': 'series', 'tegnefilm': 'animation', 'familiefilm': 'family', 'romantisk': 'romance',
          'western': 'western', 'dansk': 'danish', 'danske': 'danish', 'svensk': 'swedish', 'norsk': 'norwegian',
          'fransk': 'french', 'tysk': 'german', 'japansk': 'japanese', 'koreansk': 'korean', 'engelsk': 'british',
          'amerikansk': 'american', 'krig': 'war', 'krigsfilm': 'war', 'romantic': 'romance', 'animated': 'animation', 'documentaries': 'documentary'}
LEAD = re.compile(r"^(?:(?:i(?:'d| would)? (?:want|like|need)|i feel like|i(?:'m| am) in the mood for|in the mood for|give me|show me|"
                  r"find me|looking for|jeg vil (?:gerne )?(?:have|se)|something|anything|noget|some|a|an|the|en|et|that|which|"
                  r"der|just|really|very|too|so|also|to|watch|see|is|about|om|with|med|at|for|of)\b\s*)+")
NOT = re.compile(r'\b(?:not|no|nothing|without|never|ikke|uden|intet|ingen)\b')
VIOLENT = re.compile(r'violen|gor[ey]|blood|brutal|splatter|vold|blod')


# Genres a sentence can name. TVmaze also has "Travel" and "Nature", which are themes there.
GENRE_WORDS = {'action', 'adventure', 'animation', 'biography', 'comedy', 'crime', 'documentary', 'drama', 'family',
               'fantasy', 'history', 'horror', 'musical', 'mystery', 'romance', 'sci fi', 'sport', 'thriller', 'war',
               'western', 'reality tv', 'game show', 'talk show'}
# The wishes people type most, in English and Danish, and our own words for them. The model takes the rest.
HINTS = [(name, re.compile(r'(?<![\w-])(?:' + pattern + r')(?![\w-])'), words.split('|')) for name, pattern, words in (
    ('thought-provoking', r'thought[- ]?provoking|makes? (?:me|you) think|to think about|tænke\w*|eftertænksom\w*|intellectual|philosophical|filosofisk|deep|cerebral',
     'thought-provoking|thought provoking|philosophical|cerebral|philosophy|reflective|existentialism|intelligent'),
    ('abstract', r'abstract|abstrakt\w*', 'surreal|surrealism|dreamlike|symbolism|experimental|enigmatic|allegory|avant-garde'),
    ('weird', r'weird|surreal\w*|strange|bizarre|mærkelig\w*|underlig\w*|skør\w*', 'surreal|surrealism|weird|bizarre|dreamlike|absurd'),
    ('feel-good', r'feel[- ]?good|cheer (?:me )?up|uplifting|hygge\w*|cozy|cosy|comfort\w*|glad|opløftende|(?:fall )?(?:a)?sleep(?: to)?|falde i søvn',
     'feel-good|feel good movie|heartwarming|feel good|sweet|whimsical'),
    ('warm', r'warm|gentle|wholesome|sweet|kind|varm\w*|rar', 'heartwarming|sweet|gentle|whimsical|feel-good|slice of life|iyashikei'),
    ('tear-jerker', r'cry\w*|tear[- ]?jerk\w*|tears|græde?\w*|rørende|heartbreaking', 'tear jerker|sad|heartbreaking|tragedy|bittersweet|sad but good|poignant'),
    ('sad', r'sad|trist\w*|sørgelig\w*|melanchol\w*', 'sad|melancholy|melancholic|tragedy|bittersweet|depressing'),
    ('funny', r'funny|hilarious|laughs?|sjov\w*|morsom\w*|grine?\w*|humou?r\w*', 'funny|hilarious|very funny|comedy|humorous|witty'),
    ('twist ending', r'twists?|plot[- ]?twist|mind[- ]?bend\w*|mind[- ]?f\w*', 'twist ending|mindfuck|twists & turns|surprise ending|nonlinear'),
    ('slow', r'slow\w*|meditative|quiet|calm|stille|rolig\w*|langsom\w*', 'slow|slow paced|meditative|atmospheric|contemplative|quiet'),
    ('beautiful', r'beautiful\w*|gorgeous|stunning|visuals?|smuk\w*|flot\w*',
     'visually stunning|beautifully filmed|beautiful|visually appealing|amazing cinematography|beautiful scenery'),
    ('scary', r'scary|creepy|frightening|spooky|terrifying|uhyggelig\w*|skræmmende', 'scary|creepy|frightening|horror|eerie|haunted house|ghosts'),
    ('tense', r'tense|suspense\w*|gripping|edge of (?:my|your) seat|spændende|spænding', 'tense|suspense|suspenseful|thriller|gripping'),
    ('action-packed', r'adrenaline|non[- ]?stop|action[- ]?packed|fart på', 'action packed|fast paced|martial arts|chase|good action|gunfight|adrenaline'),
    ('inspiring', r'inspir\w*|motivat\w*', 'inspirational|inspiring|uplifting|underdog'),
    ('true story', r'true[- ]stor\w+|real events|virkelige? (?:historie|hændelser)\w*|sand historie',
     'based on a true story|true story|biography|biographical|based on true story'),
    ('epic', r'epic|episk\w*|grand', 'epic|space opera|grandiose'),
    ('dark', r'dark|grim|bleak|dyster\w*|mørk\w*', 'dark|bleak|disturbing|noir thriller|neo-noir|grim'),
    ('clever', r'clever|smart|witty|begavet|klog\w*', 'clever|intelligent|witty|smart'),
    ('politics', r'politic\w*|politik\w*|politisk\w*|intrigue\w*|power games?|magtspil', 'politics|political|political thriller|political intrigue|politicians|government|elections|president|corruption'),
    ('lonely', r'lonely|loneliness|alone|isolat\w*|ensom\w*', 'loneliness|alienation|isolation|lonely'),
    ('detective', r'detectives?|whodunn?it|investigat\w*|detektiv\w*|opklaring', 'detective|investigation|police investigation|murder mystery|detectives|serial killer'),
    ('friendship', r'friend\w*|venskab\w*|venner', 'friendship|friends|unlikely friendships'),
    ('growing up', r'growing up|coming[- ]of[- ]age|opvækst|voksen', 'coming of age|coming-of-age|growing up|adolescence'),
    ('family', r'for (?:the )?(?:whole )?family|kids?|children|børn\w*|familien?', 'kids and family|family|children|family film'),
    ('survival', r'(?:surviv\w*|overleve\w*|stranded)(?: (?:against|in|mod|i) (?:the )?(?:nature|wild\w*|elements|naturen))?', 'survival|wilderness|stranded|man versus nature|castaway|mountaineering|desert island'),
    ('big city', r'(?:big )?cit(?:y|ies)|urban|storby\\w*', 'big city|city life|urban|new york city|tokyo|london'),
    ('post-apocalyptic', r'post[- ]?apocalyp\w*|apocalyp\w*|end of the world|dommedag', 'post-apocalyptic|post apocalyptic|apocalypse|dystopia|dystopic future'),
    ('artificial intelligence', r'artificial intelligence|a\.?i\.?|robots?|androids?|kunstig intelligens',
     'artificial intelligence|robots|androids|robot|cyberpunk'),
    ('heist', r'heists?|robbery|bankrøveri|kup', 'heist|bank robbery|thieves|caper|heists'),
    ('high school', r'high[- ]school|teen\w*|gymnasie\w*|skole\w*', 'high school|teen movie|teenagers|teen'),
    ('samurai', r'samurai\w*|sword\w*|sværd\w*', 'samurai|sword fight|swordplay|sword fighting|swordsman'),
    ('office life', r'office|workplace|co[- ]?workers?|kontor\w*|arbejdsplads\w*', 'workplace|office|life at work|office life|boss'),
    ('courtroom', r'court\w*|trial|lawyers?|retssal\w*', 'courtroom|courtroom drama|lawyers|trial|court cases'),
    ('space', r'space|galax\w*|rummet|rumrejse\w*', 'space|outer space|space opera|astronauts|space adventures|space travel'),
    ('time travel', r'time[- ]travel\w*|time loops?|tidsrejse\w*', 'time travel|time loop|time loops'),
    ('nature', r'nature|wildlife|animals?|natur\w*|dyr\w*', 'nature|wildlife|animals|nature documentary'),
    ('date night', r'(?:first )?date(?: night)?|førstedate', 'romantic comedy|romance|love story|feel-good|witty'),
    ('female lead', r'(?:strong )?(?:female|woman) (?:lead|protagonist|hero\w*)|kvindelig\w* hovedrolle',
     'female protagonist|strong female character|strong female lead|female lead'),
    ('hidden gem', r'underrated|hidden gems?|overset\w*|ukendt\w*|lesser[- ]known', 'cult film|cult classic|independent film|indie'),
    ('romantic', r'romantic\w*|romance|love stor\w+|kærlighed\w*', 'romance|love story|romantic|love'))]
# Words that ask for nothing by themselves.
EMPTY = set('i me my we you it a an the and or of to in on at for with from about into over that this is are be will would '
            'make makes made feel feels story stories people film films movie movies series show shows one ones thing things '
            'stuff something anything some really actually very too so quite bit kind just sense up out what who has have where '
            'noget der som er en et den det de jeg mig mine os man til at og eller med om af på i for får vil gerne have se '
            'meget lidt historie but not no life world man people ending'.split())


def vocabulary(rows):
    count = Counter(t for r in rows for t in set(r['tags'] + r['themes'] + r.get('topics', [])))
    count.update(g.lower() for r in rows for g in r['genres'])
    return sorted(t for t, n in count.items() if n >= 10 and not JUNK.search(t))


class Words:
    """The text model: a sentence in, a direction out."""
    def __init__(self, folder):
        import numpy
        sys.path += [str(ROOT / 'extra' / 'faces' / 'rt'), str(ROOT.parent / 'faces' / 'rt')]
        import onnxruntime
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads, options.log_severity_level, options.enable_cpu_mem_arena = 4, 3, False
        self.model = onnxruntime.InferenceSession(str(folder / 'model.onnx'), options, providers=['CPUExecutionProvider'])
        self.tokens = sqlite3.connect((folder / 'tokens.db').resolve().as_uri() + '?mode=ro&immutable=1',
                                      uri=True, check_same_thread=False)

    def pieces(self, text):
        ids = []
        for word in unicodedata.normalize('NFKC', text).split():
            parts = list('\u2581' + word)
            while len(parts) > 1:
                ranks = []
                for i in range(len(parts) - 1):
                    hit = self.tokens.execute('SELECT n FROM merges WHERE a=? AND b=?', (parts[i], parts[i+1])).fetchone()
                    if hit:
                        ranks.append((hit[0], i))
                if not ranks:
                    break
                i = min(ranks)[1]
                parts[i:i+2] = [parts[i] + parts[i+1]]
            for part in parts:
                hit = self.tokens.execute('SELECT id FROM vocab WHERE piece=?', (part,)).fetchone()
                ids.append(hit[0] if hit else 3)
        return ids

    def __call__(self, texts):
        out = []
        for start in range(0, len(texts), 32):
            ids = [[2, *self.pieces(t), 1] for t in texts[start:start+32]]
            x = np.zeros((len(ids), max(map(len, ids))), np.int64)
            mask = np.zeros_like(x)
            for row, line in enumerate(ids):
                x[row, :len(line)], mask[row, :len(line)] = line, 1
            feed = dict(input_ids=x, attention_mask=mask, token_type_ids=np.zeros_like(x))
            hidden = self.model.run(None, {i.name: feed[i.name] for i in self.model.get_inputs()})[0]
            if hidden.ndim == 3:
                hidden = (hidden * mask[..., None]).sum(1) / mask.sum(1)[:, None]
            out.append(hidden / np.linalg.norm(hidden, axis=1, keepdims=True))
        return np.concatenate(out).astype('f4')


def prepare_words(folder, rows):
    """Once per index: the tokenizer as a file on disk, and a direction for every word we have about titles."""
    model = folder / 'model'
    if not (model / 'model.onnx').exists():
        return
    if not (model / 'tokens.db').exists():
        spec = json.loads((model / 'tokenizer.json').read_bytes())['model']
        with writing(model / 'tokens.db') as draft:
            db = sqlite3.connect(draft)
            db.executescript('CREATE TABLE vocab(piece TEXT PRIMARY KEY, id INT) WITHOUT ROWID;'
                             'CREATE TABLE merges(a TEXT, b TEXT, n INT, PRIMARY KEY(a, b)) WITHOUT ROWID;')
            db.executemany('INSERT INTO vocab VALUES(?,?)', spec['vocab'].items())
            db.executemany('INSERT OR IGNORE INTO merges VALUES(?,?,?)',
                           ((*(m.split(' ') if isinstance(m, str) else m), n) for n, m in enumerate(spec['merges'])))
            db.commit()
            db.close()
    terms = vocabulary(rows)
    with writing(model / 'terms.npz') as draft, draft.open('wb') as out:
        np.savez(out, terms=np.array(terms), vectors=Words(model)(terms))


# ---- the larger model on this PC, through the owner's Ollama ----
OLLAMA = 'http://127.0.0.1:11434'
# Chosen over qwen3.5:9b and ministral-3:14b on 40 sentences (Apache 2.0). About 9 GB on the card.
FRIEND = 'gemma4:12b'
KEEP, CONTEXT = '2m', 6144
DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # this PC is never behind a proxy


def video_memory_free():
    """Free memory on the graphics card in MiB, or None when that cannot be asked."""
    if not WINDOWS:
        return None
    try:
        got = subprocess.run(['nvidia-smi', '--query-gpu=memory.free', '--format=csv,noheader,nounits'], capture_output=True,
                             text=True, timeout=2, creationflags=HIDDEN)
        return int(got.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


class Ollama:
    """The owner's own Ollama: asked, never started, stopped or changed."""
    def __init__(self, model=FRIEND):
        self.model, self.used, self.broken = model, 0, 0
        self.loading, self.unwanted = threading.Lock(), False

    def call(self, path, body=None, timeout=3):
        data = json.dumps(body).encode() if body is not None else None
        with DIRECT.open(urllib.request.Request(OLLAMA + path, data, {'Content-Type': 'application/json'}), timeout=timeout) as res:
            return json.load(res)

    def loaded(self):
        return any(m['name'] == self.model for m in self.call('/api/ps')['models'])

    def room(self):
        """Whether the model is there and the card can take it. A game that fills the card says no."""
        if time.monotonic() < self.broken:
            return False
        try:
            if self.loaded():
                return True
            size = next(m['size'] for m in self.call('/api/tags')['models'] if m['name'] == self.model)
        except (OSError, ValueError, KeyError, StopIteration):
            self.broken = time.monotonic() + 60
            return False
        # The card needs about the file's size and 1.5 GB more, for the context and to leave the screen some.
        free = video_memory_free()
        return free is None or free > size / 2**20 + 1700

    def load(self):
        """Wait until the model is on the card. Never give up halfway: Ollama drops a load whose caller leaves."""
        with self.loading:
            self.used, self.unwanted = time.monotonic(), False
            self.call('/api/generate', dict(model=self.model, keep_alive=KEEP, options=dict(num_ctx=CONTEXT)), timeout=60)
            self.used = time.monotonic()
        if self.unwanted:   # something started to play while it loaded
            self.call('/api/generate', dict(model=self.model, keep_alive=0))

    def warm(self):
        """Load it while the sentence is still being typed."""
        try:
            self.load()
        except (OSError, ValueError):
            pass

    def ask(self, system, user, schema, until, stop, tokens=None):
        """The answer as text, as far as it came in time. A list given as tokens also gets how sure each token was."""
        self.used = time.monotonic()
        body = dict(model=self.model, stream=True, think=False, keep_alive=KEEP, format=schema,
                    **({} if tokens is None else dict(logprobs=True, top_logprobs=10)),
                    options=dict(temperature=.2, num_ctx=CONTEXT, num_predict=700, seed=7),
                    messages=[dict(role='system', content=system), dict(role='user', content=user)])
        text = ''
        try:
            request_ = urllib.request.Request(OLLAMA + '/api/chat', json.dumps(body).encode(), {'Content-Type': 'application/json'})
            with DIRECT.open(request_, timeout=max(.5, until - time.monotonic())) as res:
                for line in res:
                    part = json.loads(line)
                    text += part.get('message', {}).get('content', '')
                    if tokens is not None:
                        tokens += part.get('logprobs') or []
                    if part.get('done') or stop.is_set() or time.monotonic() > until:
                        break
        except (OSError, ValueError) as exc:
            if not text:
                print('Find: the model did not answer,', type(exc).__name__, file=sys.stderr, flush=True)
        self.used = time.monotonic()
        return text

    def rest(self):
        """Let the model go now. Only when we loaded it ourselves a moment ago."""
        self.unwanted = True
        if self.loading.locked() or time.monotonic() - self.used > 125:
            return
        self.used = 0
        try:
            if self.loaded():
                self.call('/api/generate', dict(model=self.model, keep_alive=0))
        except (OSError, ValueError, KeyError):
            pass


# ---- Google's AI, with the owner's own key; the model on this PC is the backup ----
GOOGLE = 'https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent'
GOOGLE_MODELS = ('gemini-3.5-flash-lite', 'gemini-3.1-flash-lite')   # best first, as judged on 30 sentences
PATIENCE = 9   # seconds
# The prompt and the shape of the answer, word for word as they were judged.
G_SYSTEM = '''You know films, series and anime very well. Somebody says, in English or Danish and often with typos, what they feel like watching. Name the 12 best titles, best first.
Every title must fit EVERY part of the wish: length, age, place, language, kind, mood, who it is about, what it must not be. Check each part before you name a title. "like X" means the same feeling, never X itself. Mix well known and less known, all really worth watching.
name: the English or best known title. year: first release. why: at most 10 words on why it fits, no spoilers. Nonsense that is no wish: an empty list.'''
G_TITLE = {'type':'object','properties':{'name':{'type':'string'},'year':{'type':'integer'},'kind':{'type':'string','enum':['movie','series','anime']},'why':{'type':'string'}},'required':['name','year','kind','why']}
G_SCHEMA = {'type':'object','properties':{'titles':{'type':'array','items':G_TITLE}},'required':['titles']}


class Google:
    """Without a key file it is never asked."""
    def __init__(self, keyfile=None):
        try:
            key = Path(keyfile).read_text('utf-8-sig').strip() if keyfile else ''
        except (OSError, ValueError):
            key = ''
        self.key = key if re.fullmatch('[!-~]+', key) else ''
        self.memory, self.resting, self.lock = {}, {}, threading.Lock()
        self.open = urllib.request.build_opener(urllib.request.HTTPSHandler(context=TLS)).open

    def awake(self):
        """The models that may be asked now."""
        return [m for m in GOOGLE_MODELS if self.key and time.monotonic() >= self.resting.get(m, 0)]

    def ask(self, text, stop):
        """Google's titles for a sentence: [] when it is no wish, None when neither model answered in time."""
        said = ' '.join(text.casefold().split())
        with self.lock:
            flight = self.memory.get(said)
            # One that ended with nothing while nobody waited is asked anew.
            if flight and all(flight[1].get(m) is None for m in flight[0]) and (
                    len(flight[1]) == len(flight[0]) or time.monotonic() >= flight[2] + PATIENCE):
                flight = None
            if flight is None:
                models = self.awake()
                if not models:
                    return None
                while len(self.memory) >= 100:
                    del self.memory[next(iter(self.memory))]
                # Kept also while on its way, so that the same sentence is never asked twice.
                flight = self.memory[said] = models, {}, time.monotonic()
                for model in models:
                    threading.Thread(target=self.one, args=(model, text, flight[1]), daemon=True).start()
        models, answers, began = flight
        while not stop.is_set():
            late = time.monotonic() >= began + PATIENCE
            for model in models:
                if answers.get(model) is not None:
                    return answers[model]
                if model not in answers and not late:
                    break   # a better one may still come
            else:
                with self.lock:
                    self.memory.pop(said, None)
                return None
            stop.wait(.02)
        return None

    def one(self, model, text, answers):
        body = {'systemInstruction':{'parts':[{'text':G_SYSTEM}]},'contents':[{'role':'user','parts':[{'text':text}]}],
                'generationConfig':{'responseMimeType':'application/json','responseJsonSchema':G_SCHEMA,'thinkingConfig':{'thinkingLevel':'medium'}}}
        titles = None
        try:
            asked = urllib.request.Request(GOOGLE.format(model), json.dumps(body).encode(),
                                           {'Content-Type': 'application/json', 'User-Agent': 'generic-client'})
            asked.add_unredirected_header('x-goog-api-key', self.key)   # never on to another address
            with self.open(asked, timeout=PATIENCE + 1) as res:
                got = json.load(res)
            text = ''.join(p.get('text', '') for p in got['candidates'][0]['content']['parts'])
            titles = [t for t in json.loads(text)['titles'] if isinstance(t, dict)]
        except Exception as exc:   # only the kind of failure is printed: its text may hold the key
            code = getattr(exc, 'code', None)
            if code == 429:
                try:
                    pause = next(float(d['retryDelay'][:-1]) for d in json.load(exc)['error']['details'] if 'retryDelay' in d)
                except Exception:
                    pause = 60
                self.resting[model] = time.monotonic() + pause
            print('Find: Google did not answer,', model, code or type(exc).__name__, file=sys.stderr, flush=True)
        answers[model] = titles


IMDB_GENRES = ['Action', 'Adventure', 'Animation', 'Biography', 'Comedy', 'Crime', 'Documentary', 'Drama', 'Family', 'Fantasy',
               'History', 'Horror', 'Music', 'Musical', 'Mystery', 'Romance', 'Sci-Fi', 'Sport', 'Thriller', 'War', 'Western']
# Which words in a sentence name a genre. Without one of them a genre is only the model's guess, and stays soft.
GENRE_SAID = {g: re.compile(r'\b(?:' + p + r')\b') for g, p in {
    'Action': r'action\w*', 'Adventure': r'adventure\w*|eventyr\w*', 'Animation': r'animat\w+|cartoon\w*|tegnefilm\w*',
    'Biography': r'biograph\w+|biopic\w*', 'Comedy': r'comed\w+|komedie\w*|sitcom\w*|rom[- ]?com\w*',
    'Crime': r'crime\w*|krimi\w*', 'Documentary': r'documentar\w+|dokumentar\w*', 'Drama': r'dramas?',
    'Family': r'family film\w*|familiefilm\w*|for (?:the )?(?:whole )?family', 'Fantasy': r'fantasy|fantsy',
    'History': r'historical|historisk\w*', 'Horror': r'horrors?|gys\w*', 'Music': r'concert\w*',
    'Musical': r'musicals?', 'Mystery': r'myster\w+', 'Romance': r'romance|romantic\w*|romantisk\w*|rom[- ]?com\w*',
    'Sci-Fi': r'sci[- ]?fi|science[- ]fiction', 'Sport': r'sports?[- ](?:film|movie|drama|anime)\w*', 'Thriller': r'thrill?er\w*|thriler\w*',
    'War': r'war (?:film|movie|drama)\w*|krigsfilm\w*', 'Western': r'westerns?'}.items()}
# Nationality and country words, also Danish ones, to the word in the light list.
NATION = {'danish': r'danish|dansk\w*|denmark|danmark', 'swedish': r'swedish|svensk\w*|sweden|sverige',
          'norwegian': r'norwegian|norsk\w*|norway|norge', 'finnish': r'finnish|finsk\w*|finland',
          'icelandic': r'icelandic|islandsk\w*|iceland', 'german': r'german\w*|tysk\w*', 'french': r'french|fransk\w*|france|frankrig',
          'italian': r'italian\w*|italiensk\w*|italy', 'spanish': r'spanish|spansk\w*|spain|spanien',
          'british': r'british|britisk\w*|english|engelsk\w*|britain|england', 'american': r'american(?![ -]football)|amerikansk\w*(?![ -]fodbold)|usa|hollywood',
          'japanese': r'japanese|japansk\w*|japanske|japan', 'korean': r'korean?\w*|koreansk\w*|k[- ]?drama\w*',
          'chinese': r'chinese|kinesisk\w*|china', 'indian': r'indian|indisk\w*|bollywood|india', 'russian': r'russian|russisk\w*',
          'polish': r'polish|polsk\w*', 'dutch': r'dutch|hollandsk\w*', 'belgian': r'belgian|belgisk\w*',
          'austrian': r'austrian|østrigsk\w*', 'swiss': r'swiss|schweizisk\w*', 'irish': r'irish|irsk\w*|ireland',
          'portuguese': r'portuguese|portugisisk\w*', 'brazilian': r'brazilian|brasiliansk\w*|brazil', 'mexican': r'mexican|mexicansk\w*|mexico',
          'argentinian': r'argentin\w+', 'canadian': r'canadian|canadisk\w*', 'australian': r'australian|australsk\w*',
          'turkish': r'turkish|tyrkisk\w*', 'iranian': r'iranian|iransk\w*|persian', 'israeli': r'israeli\w*', 'thai': r'thai\w*',
          'czech': r'czech|tjekkisk\w*', 'greek': r'greek|græsk\w*', 'hungarian': r'hungarian|ungarsk\w*'}
NATION_SAID = {word: re.compile(r'\b(?:' + p + r')\b') for word, p in NATION.items()}
NATION_LANGUAGE = {names[0].lower(): code for code, names in LANGUAGES.items() if code != 'en'}
NORDIC = re.compile(r'\b(?:nordic|scandi\w*|nordisk\w*|skandinavisk\w*)\b')
DENIED = re.compile(r"\b(?:not|no|without|isn'?t|ikke|uden|never|non)\b(?:[\s-]+\w+){0,3}[\s-]*$")
# "Not boxing or American football" turns both down, so the "not" is said again before each.
EITHER = re.compile(r"\b(not|no|without|never|ikke|uden)\b((?:\s+(?!but\b|and\b|men\b|og\b)[\w-]+){1,3}?)\s+(?:or|nor|eller)\s+(?!(?:not|no|ikke)\b)")
DECADES = {'fifties': 1950, 'sixties': 1960, 'seventies': 1970, 'eighties': 1980, 'nineties': 1990}
SHORT_SERIES = re.compile(r'\b(?:short (?:\w+ )?(?:series|show)|mini[- ]?series|miniserie\w*|(?:only |just )?(?:one|1|a single) season|'
                          r'kort\w* (?:\w+ )?serie\w*|(?:kun )?(?:én|een|en) sæson|in (?:one|a) weekend|på en weekend)\b')
WORDY = {'one': 1, 'an': 1, 'a': 1, 'two': 2, 'three': 3, 'en': 1, 'to': 2, 'tre': 3}


# Words with which a sentence turns something down.
TURN = re.compile(r"\b(?:not|no|nothing|without|never|isn'?t|but|than|instead|less|fewer|rather|even|ikke|uden|intet|ingen|men|mindre)\b")


def spread(text):
    """The sentence with a "not" that covers several things written out before each of them."""
    n = 1
    while n:
        text, n = EITHER.subn(r'\1\2, \1 ', text)
    return text


def read_exact(say):
    """The wishes that words settle: kind, years, length, short series, country and genres named. Each with the words that said it."""
    text = spread(' ' + say.casefold().replace('’', "'") + ' ')
    w = dict(text=text, parts=[], film=None, series=None, anime=None, years=[], longest=0, shortest=0, short=False,
             nations=[], not_nations=[], genres=set())

    def denied(m):
        return bool(DENIED.search(text[:m.start()]))

    m = SHORT_SERIES.search(text)
    if m:
        w['short'], w['series'] = True, True
        w['parts'].append(m[0])
    for m in re.finditer(r'\b(films?|movies?|spillefilm|series|serie|serien|tv[- ]shows?|sitcoms?|anime|'
                         r'(?:a|an|some|good|any) (?:\w+ )?shows?|shows? (?:about|like|with|where))\b', text):
        word = m[0]
        key = 'anime' if word == 'anime' else 'film' if word.startswith(('film', 'movie', 'spille')) else 'series'
        w[key] = w[key] if denied(m) and w[key] else not denied(m)
        w['parts'].append(('not ' if denied(m) else '') + word)
    if w['film'] and w['series']:   # "a film or series"
        w['film'] = w['series'] = None
    decade = r"\b(?:(?:fra |from |the )*)((?:19|20)?\d0)[’']?(?:s|erne)\b"
    for m in re.finditer(decade, text):
        first = int(m[1]) if int(m[1]) > 99 else int(m[1]) + (1900 if int(m[1]) > YEAR % 100 else 2000)
        w['years'].append((first, first + 9, denied(m)))
        w['parts'].append(('not ' if denied(m) else '') + m[0].strip())
    for m in re.finditer(r'\b(' + '|'.join(DECADES) + r')\b', text):
        w['years'].append((DECADES[m[1]], DECADES[m[1]] + 9, denied(m)))
        w['parts'].append(m[0])
    for m in re.finditer(r'\b(before|pre|older than|før|after|since|newer than|efter|siden)[ -]+((?:19|20)\d\d)\b', text):
        before = m[1] in ('before', 'pre', 'older than', 'før')
        w['years'].append((0, int(m[2]) - 1, False) if before else (int(m[2]), YEAR, False))
        w['parts'].append(m[0])
    if not w['years']:
        for m in re.finditer(r'\b(?:from|in|fra) ((?:19|20)\d\d)\b', text):
            w['years'].append((int(m[1]), int(m[1]), False))
            w['parts'].append(m[0])
        m = re.search(r'\b(?:recent|new(?:er)?(?= (?:film|movie|series|show|anime|\w+ (?:film|movie|series)))|nyere|nye)\b', text)
        if m and not denied(m):
            w['years'].append((YEAR - 6, YEAR, False))
            w['parts'].append(m[0])
    for m in re.finditer(r'\b(under|less than|up to|at most|shorter than|max(?:imum)?|over|longer than|at least|højst)\s+'
                         r'(\d+|one|two|three|an?|en|to|tre)\s*(hours?|hrs?|timer?|h|minutes?|minutter|mins?|m)\b', text):
        length = int(m[2]) if m[2].isdigit() else WORDY[m[2]]
        length *= 60 if m[3][0] in 'ht' else 1
        w['shortest' if m[1] in ('over', 'longer than', 'at least') else 'longest'] = length
        w['parts'].append(m[0])
    for nation, pattern in NATION_SAID.items():
        m = pattern.search(text)
        if m:
            w['not_nations' if denied(m) else 'nations'].append(nation)
            w['parts'].append(('not ' if denied(m) else '') + m[0])
    m = NORDIC.search(text)
    if m:
        w['nations'] += ['danish', 'swedish', 'norwegian', 'finnish', 'icelandic']
        w['parts'].append(m[0])
    w['genres'] = {g for g, pattern in GENRE_SAID.items() if pattern.search(text)}
    return w


def names(most):
    return {'type': 'array', 'items': {'type': 'string'}, 'maxItems': most}


TEXT = {'type': 'string'}
# The model writes the fields in this order, so each one can build on those before it.
S_UNDERSTAND = {'type': 'object', 'properties': {
    'understood': {'type': 'boolean'}, 'said': TEXT, 'means': TEXT, 'like': names(3), 'maker': TEXT, 'maker_works': names(10),
    'genres_wanted': {'type': 'array', 'items': {'type': 'string', 'enum': IMDB_GENRES}},
    'from_year': {'type': 'integer'}, 'to_year': {'type': 'integer'}, 'want': names(4), 'avoid': names(3), 'titles': names(10)}}
S_UNDERSTAND['required'] = list(S_UNDERSTAND['properties'])
UNDERSTAND = """You are a friend who knows films, series and anime very well. Someone tells you what they feel like watching, in English or Danish (gys = horror, krimi = crime, hygge = cosy, tegnefilm = animation), often with typos. Answer with JSON on ONE line, no line breaks or indentation.
understood: false only when the words are gibberish and no wish at all.
said: their sentence again with every typo corrected, in the same language, nothing added or left out.
means: their wish in at most 20 English words: every condition they made, and nothing they did not say. Get the turn right: "X but not Y", "instead of Y", "more A than B". With an example, say what it is at its heart and what has to be different.
like: only titles they named as an example, else [].
maker / maker_works: only when they want something LIKE the work of a studio or director: the name, and its best known titles. Else "" and [].
genres_wanted: only genres they named themselves, else [].
from_year / to_year: only if they limited the time, else 0.
want: 2 to 4 tags of one to three words, as a film database would tag exactly this (like "zombie", "feel-good", "courtroom"), the most telling first. avoid: tags for what they do not want, else [].
titles: the 10 best titles for exactly this wish, each as "Name (year)". Every condition counts: a famous title that misses one does not belong. First the ones known for exactly that. Only titles you are sure exist, with their English IMDb names and first year. Never the example or the maker's own works, never the same title twice, no seasons, one film per series of films. Only what is truly good. When they leave the kind open, mix films, series and anime."""
GRADE = """You know films, series and anime very well. Somebody told a friend what they feel like watching. Grade each numbered candidate from 0 to 9: how glad would this person be to get exactly this title for exactly this wish?
9 = just what they mean. 6 = fits, with a small lack. 3 = misses one thing they asked for. 0 = has nothing to do with it, or is what they do not want.
Every part of the wish counts, and what sets it apart counts most. After "like X but Y", Y must be true, and X itself or another work of the same studio or director is 0. Use what you know of each title and the facts beside it. A word of the wish in a title's name means nothing. Be strict, and use the whole scale.
Answer with one line per candidate, in order: number: grade. No names, nothing else, like this:
1: 4
2: 7"""
REASONS = """Somebody wished for something to watch and these titles were chosen. For each, say why it answers the wish. Answer with JSON on ONE line. why: one string per title, "number: reason".
reason: at most 8 words of plain English. Say who it is about and what happens, where, or its tone, in the words of that title's own line. Do not begin with "It is" or "It features". Never another job, person, place or event than the line has. Write about the title itself, never a list of the words of the wish. When the line does not say what it is about, say only its tone."""


def reason_schema(count):
    """One reason for each title: the pattern keeps the model from leaving any out."""
    return {'type': 'object', 'properties': {'why': {'type': 'array', 'minItems': count, 'maxItems': count, 'items': {
        'type': 'string', 'pattern': r'^[0-9]{1,2}: [^"\\]{10,70}$'}}}, 'required': ['why']}


def grades(tokens):
    """{number: grade} out of lines "3: 7". Between two grades counts how sure the model was of each: 6.4, not 6."""
    found, line = {}, []
    for token in tokens:
        if '\n' in token['token']:
            line = []
            continue
        line.append(token['token'])
        number = re.fullmatch(r'\s*(\d+)\s*:\s*\d', ''.join(line))
        if number:
            odds = {int(t['token']): math.exp(t['logprob']) for t in token.get('top_logprobs') or [token] if re.fullmatch('[0-9]', t['token'])}
            found[int(number[1])] = sum(grade * p for grade, p in odds.items()) / sum(odds.values())
    return found


# Words a reason may use without the story saying them: they claim nothing about who or what is in it.
PLAIN_WORDS = {w[:4] for w in '''about after again against along among another around before being between finds follows their there
through under where which while whose without world story stories tries turns group young people person their takes comes makes
trying living lives life lead leads behind during dark darker light lighter funny funnier humor humour tense tension slow quiet warm
gentle cozy violent violence gore bloody clever smart strange weird moody atmosphere atmospheric tone feel feeling style series season
film movie anime show episodes english danish crime mystery thriller horror comedy drama romance family adult adults grown
short visit visits enters joins struggle struggles tragedy return returns moves across hidden running flees arrive arrives reveal reveals uncover explore confront battle search features includes offers focuses explores shows centers centres involves faces fights takes gets goes becomes heroes
title together seeking deals inhabits racing strive victory revives career handles seek vengeance discovering wants wants journey suing\ndrawn fighting searching hunts tracks escape survive survival friends friendship forced decides learns begins two three four five six seven eight nine ten\ncharacters friends mystery solve solves secrets secret small town city heart hearted emotional playful serious psychological
suspense twist twists ending narrator memory reality mind murder killer detective investigation case'''.split()}
FAMILY = re.compile(r'\b(?:famil\w*|kids?|child\w*|børn\w*|barn\w*|animat\w+|cartoon\w*|tegnefilm\w*|christmas|jul\w*)\b')
ALIKE = re.compile(r'\b(?:like|similar|som|stil|style|vibes?|à la)\b')
GOOD, FAIR = 5, 3   # grades out of 9: shown, and shown when there is little else
LONGEST = 11.5   # seconds from the question to the good answer


PAGE = 40   # how many titles the wall gets at a time


class Job:
    def __init__(self):
        self.done, self.stop, self.result = threading.Event(), threading.Event(), None
        self.made = time.monotonic()


def partly(text):
    """A JSON object that may have been cut off: every value that came through whole."""
    try:
        return json.loads(text)
    except ValueError:
        pass
    found = {}
    for key, value in re.findall(r'"(\w+)"\s*:\s*(true|false|-?\d+|"(?:[^"\\]|\\.)*"|\[[^\[\]]*\]?)', text):
        if value.startswith('['):
            value = '[' + ','.join(re.findall(r'"(?:[^"\\]|\\.)*"', value)) + ']'
        try:
            found[key] = json.loads(value)
        except ValueError:
            pass
    return found


RATINGS = {'loved': 2.5, 'liked': 1.5}


def rating_of(entry):
    return entry[3] if len(entry) > 3 else None


class Engine:
    def __init__(self, rows, folder=None, online=False):
        self.rows, self.folder, self.online = rows, folder, online
        self.ids = {r['id']: i for i, r in enumerate(rows)}
        self.lock = threading.RLock()
        self.pending = {}
        self.no_trailer = set()
        self.fetchers = ThreadPoolExecutor(2)
        self.channels = ThreadPoolExecutor(2)
        self.cache = self.read('cards')
        self.activity = self.read('activity')
        self.table = None
        if folder and (folder / 'likes.npz').exists():
            with np.load(folder / 'likes.npz') as data:
                self.table, self.users, self.offsets = data['table'], data['users'], data['offsets']
            self.counts = np.diff(self.offsets)
        self.years = np.array([r['year'] for r in rows])
        self.minutes = np.array([r['minutes'] for r in rows])
        self.series = np.array([r['type'] == 'series' for r in rows])
        self.anime = np.array([r['anime'] for r in rows])
        self.votes = np.array([r['votes'] for r in rows])
        ratings = np.array([r['rating'] for r in rows])
        self.quality = ((ratings - 6) * self.votes / (self.votes + 3500) / 3).clip(0, 1)
        self.fame = ((np.log10(self.votes + 1) - 3) / 3).clip(0, 1)
        self.base = self.quality * .67 + self.fame * .28 + .05 * (self.years >= YEAR-2)
        self.moods = np.array([r['moods'] for r in rows])
        self.names = []
        self.namesakes = defaultdict(list)
        self.people = defaultdict(list)
        self.genres = {}
        self.posts = defaultdict(list)
        self.roots = []
        self.related = defaultdict(list)
        self.words = []
        for i, r in enumerate(rows):
            r.setdefault('topics', [])
            r.setdefault('inferred', [])
            name = fold(r['name'])
            alt = fold(r.get('original', name))
            self.names.append((name, alt))
            self.namesakes[name].append(i)
            if alt != name:
                self.namesakes[alt].append(i)
            root = family(r['name'])
            self.roots.append(root)
            self.related[root].append(i)
            for field in ('genres', 'makers', 'cast', 'tags', 'themes', 'topics', 'inferred'):
                for tag in r[field]:
                    self.posts[field, tag].append(i)
                    if field in ('makers', 'cast'):
                        self.people[tag].append(i)
            for g in r['genres']:
                self.genres[fold(g)] = g
            words = set(re.findall(r'[a-z]{5,}', r.get('summary', '').lower()))
            self.words.append(words)
            for word in words:
                self.posts['word', word].append(i)
        people = self.people
        self.people = defaultdict(list)
        while people:
            name, titles = people.popitem()
            self.people[fold(name)].extend(titles)
        self.posts = {k: np.array(v, 'i') for k, v in self.posts.items()
                      if k[0] != 'word' or 3 <= len(v) <= 500}
        self.breadth = np.sqrt([min(10, max(3, len(r['topics']))) for r in rows])
        self.taste = None
        self.evenings = self.read('evenings')
        self.rng = np.random.default_rng()
        self.db, self.extra, self.learning, self.tongues, self.known = None, {}, {}, {}, 0
        self.ratings, self.spelled = ratings, None
        self.model, self.liking, self.similar_to = None, None, {}
        self.friend, self.jobs, self.sets, self.tongued, self.counted, self.version = None, {}, {}, None, False, 0
        self.google = Google()
        if folder and (folder / 'titles.db').exists():
            self.db = sqlite3.connect((folder / 'titles.db').resolve().as_uri() + '?mode=ro&immutable=1',
                                      uri=True, check_same_thread=False)
            self.numbers = np.array([int(r['id'][2:]) for r in rows])
            self.known = self.db.execute('SELECT count(*) FROM titles WHERE votes >= 300').fetchone()[0]
            self.counted = bool(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='episodes'").fetchone())
            for g in ('Reality-TV', 'Game-Show', 'Talk-Show', 'News'):
                self.genres.setdefault(fold(g), g)

    def reader(self):
        """The text model, loaded the first time a sentence needs it. None when it is not there."""
        if self.model is None:
            self.model = False
            folder = self.folder / 'model' if self.folder else None
            if folder and (folder / 'terms.npz').exists() and (folder / 'tokens.db').exists():
                try:
                    self.model = Words(folder)
                    with np.load(folder / 'terms.npz') as data:
                        self.terms, self.vectors = [str(t) for t in data['terms']], data['vectors']
                    self.term = {t: i for i, t in enumerate(self.terms)}
                    self.strengths = {}
                    self.known_words = {w for t in self.terms for w in re.findall(r'\w+', t)} | EMPTY
                    self.hint_words = sorted({w for _, pattern, words in HINTS for w in re.findall(r'[a-zæøå]{4,}', pattern.pattern + ' ' + ' '.join(words))}
                                             | {'something', 'about', 'funny', 'office', 'movie', 'series', 'thriller', 'comedy'})
                except Exception as exc:   # a broken download must not take the wall with it
                    print('Find: no text model,', type(exc).__name__, exc, file=sys.stderr, flush=True)
                    self.model = False
        return self.model or None

    def carriers(self, term):
        """Which titles have this word, and how strongly: viewers' tags come strongest first."""
        if term not in self.strengths:
            found = {}
            for j in self.posts.get(('tags', term), []):
                found[int(j)] = 1 - min(self.rows[j]['tags'].index(term), 60) / 80
            # A theme is only a word met in a description, so it says the least.
            for field, key, sure in (('themes', term, .55), ('topics', term, .75), ('genres', self.genres.get(fold(term)), .75)):
                for j in self.posts.get((field, key), []):
                    found[int(j)] = max(found.get(int(j), 0), sure)
            # AniList's tags lead an anime's list in no order of strength, so their place says too much.
            found = {j: v * (.85 if self.anime[j] else 1) for j, v in found.items()}
            self.strengths[term] = (np.fromiter(found, 'i', len(found)), np.fromiter(found.values(), 'f4', len(found)))
        return self.strengths[term]

    def combine(self, near):
        """Titles that carry any of these words, each word with its weight."""
        best, total = np.zeros((2, len(self.rows)), 'f4')
        n = len(self.rows)
        for term, weight in near.items():
            where, strength = self.carriers(term)
            if not len(where):
                continue
            rare = min(1, max(.4, math.log(n / len(where)) / math.log(n / 300)))
            value = strength * weight * rare
            best[where] = np.maximum(best[where], value)
            total[where] += value
        score = best + .3 * (total - best)
        for m, tags in enumerate(MOOD_TAGS):
            if any(near.get(t, 0) >= .75 for t in tags):
                # Only for titles that already carry a word: a mood guessed from genres alone is too thin.
                score += .5 * ((self.mood(list(MOODS)[m]) - .4) / .5).clip(0, 1) * (best > 0)
        if score.any():
            score = (score / np.percentile(score[score > 0], 99.5)).clip(0, 1)
        return score

    def meaning(self, phrase, sure=False):
        """How well every title fits a few words, the nearest words we know, and whether they were understood at all."""
        reader = self.reader()
        hint = next((words for name, _, words in HINTS if name == phrase), None)
        if hint:
            near = {t: 1. if k < 4 else .8 for k, t in enumerate(w for w in hint if w in self.term)}
            if near:
                return self.combine(near), list(near), True
        sim = self.vectors @ reader([phrase])[0]
        order = np.argsort(-sim)[:10]
        best_sim = float(sim[order[0]])
        near = {self.terms[i]: float(1 - (best_sim - sim[i]) / .16) for i in order if best_sim - sim[i] < .13}
        # A word that is one of ours counts in full, also inside a longer phrase.
        words = phrase.split()
        exact = [t for t in [phrase, *words, *map(' '.join, zip(words, words[1:]))]
                 if t in self.term and len(t) > 3 and t not in EMPTY]
        near.update(dict.fromkeys(exact, 1.))
        # Nonsense has no word we know, is near nothing, and breaks into many small pieces.
        familiar = any(w in self.known_words and w not in EMPTY for w in words)
        understood = bool(exact) or (best_sim >= .5 if familiar else
                                     best_sim >= .62 and len(reader.pieces(phrase)) <= .34 * len(phrase) + 1)
        return self.combine(near), list(near), bool(exact) if sure else understood

    def sentence(self, say):
        """Split what was typed: exact wishes for the rules, and the rest as meanings for the model."""
        text = ' ' + re.sub(r'[“”"()!?…:]+', ' ', say[:512].casefold().replace('’', "'")) + ' '
        text = spread(text)
        # Typos in the words that matter most.
        def mend(m):
            word = m[0]
            if (word in self.known_words or word in DANISH or word in ALIASES or len(word) < 4
                    or any(pattern.search(word) for _, pattern, _ in HINTS)):
                return word
            return next(iter(difflib.get_close_matches(word, self.hint_words, 1, .84)), word)
        text = re.sub(r'[a-zæøå]+(?:-[a-zæøå]+)*', mend, text)
        text = re.sub(r'[,;]\s*(?=(?:or|eller)\b)', ' ', text)
        wishes = []
        def take(m, wish=None):
            nonlocal text
            wishes.append(wish or m[0].strip(' ,.;'))
            text = text[:m.start()] + ' , ' + text[m.end():]
        for m in re.finditer(r"(?<!'d )(?<!would )(?<!feel )\b(?:like|similar to|ligesom)\s+(.+?)(?=\s*(?:$|[,;.]|\b(?:but|not|without|under|with|from|and|men)\b))", text):
            if not re.match(r'(?:a|an|to|something|the feeling)\b', m[1]) and self.named(m[1]) is not None:
                take(m, 'like ' + m[1])
                break
        for m in re.finditer(r"\b(with|by|starring|directed by|med|af)\s+([\w.'-]+ [\w'-]+(?: [\w'-]+)?)", text):
            names = m[2].split()
            for size in (3, 2):
                name = ' '.join(names[:size])
                if len(names) >= size and fold(name) in self.people:
                    how = {'med': 'with', 'af': 'by'}.get(m[1], m[1])
                    wishes.append(f'{how} {name}')
                    text = text.replace(f'{m[1]} {name}', ' , ', 1)
                    break
        for pattern in (FILTERS['time'], r"\b(?:(?:from|in) (?:the )?)?(?:19|20)?\d0'?s\b", r'\b(?:from |in )?(?:19|20)\d{2}\b',
                        r'\bfilm noir\b()'):
            m = re.search(pattern, text)
            if m and 'noir' not in m[0]:
                take(m)
        m = re.search(r"\b(?:fra )?((?:19|20)?\d0)'?erne\b", text)
        if m:
            take(m, f'from the {m[1]}s')
        groups = []
        for chunk in re.split(r'[,;.]|\b(?:and|but|men|og|plus|yet)\b', text):
            either = re.split(r'\b(?:or|eller)\b', chunk)
            group = []
            for part in either:
                kept = []
                negated = False
                for word in part.split():
                    plain = DANISH.get(word, ALIASES.get(word, word))
                    known = (plain in ('film', 'movie', 'series', 'anime', 'recent', 'new') or fold(plain) in GENRE_WORDS
                             or plain in ORIGINS and self.db)
                    # "Horror or comedy" is a choice, which the rules cannot make.
                    if known and len(either) == 1 and not (word == 'film' and 'noir' in part):
                        wishes.append(('not ' if negated else '') + plain)
                        if negated:
                            kept.pop()
                            negated = False
                        continue
                    negated = bool(NOT.fullmatch(word))
                    kept.append(word)
                phrase = ' '.join(kept).strip()
                found = NOT.search(phrase)
                plus, minus = (phrase[:found.start()], phrase[found.end():]) if found else (phrase, '')
                for value, no in ((plus, False), (minus, True)):
                    value = LEAD.sub('', LEAD.sub('', value.strip()).strip()).strip(" '-")
                    if not value or set(value.split()) <= EMPTY:
                        continue
                    # Each wish we know becomes a part of its own, which can be taken away.
                    found = []
                    for name, pattern, _ in HINTS:
                        if pattern.search(value):
                            found.append(name)
                            value = pattern.sub(' ', value)
                    rest = [w for w in value.split() if w not in EMPTY and len(w) > 2]
                    if not found:
                        group.append((LEAD.sub('', value.strip()).strip(), no))
                        continue
                    if len(either) > 1:
                        group += [(name, no) for name in found]
                    else:
                        groups += [[(name, no)] for name in found]
                    # What is left only counts when it holds words of ours.
                    if ' '.join(rest) in self.term or any(w in self.term for w in rest):
                        groups.append([(' '.join(rest), no)])
            if group:
                groups.append(group)
        return wishes, groups

    def read_meanings(self, groups, wanted=(), sure=False):
        """(fit per title or None, titles that are ruled out, the parts to show, (label, score) for the reasons)."""
        fits, banned, parts, named = [], np.zeros(len(self.rows), bool), [], []
        penalty = np.zeros(len(self.rows))
        for group in groups:
            either, labels = [], []
            for phrase, no in group:
                score, near, understood = self.meaning(phrase, sure)
                if no and VIOLENT.search(phrase):
                    understood = True
                    phrase = 'gory' if re.search('blod|blood', phrase) else 'violent' if 'vold' in phrase else phrase
                    near = [phrase]
                term = near[0] if near and not any(name == phrase for name, _, _ in HINTS) else phrase
                short = len(phrase.split()) <= 3 and phrase.isascii()
                label = term if fold(term) == fold(phrase) or not short else phrase
                if not understood:
                    parts.append(dict(text=phrase, ok=False))
                    continue
                if no:
                    banned |= score >= .45
                    if VIOLENT.search(phrase):
                        for word in ('violence', 'violent', 'brutality', 'gore', 'gory', 'bloody', 'splatter', 'brutal'):
                            banned[self.carriers(word)[0]] = True
                        if 'gor' not in phrase and 'blo' not in phrase:
                            for g in ('Action', 'War', 'Horror'):
                                if g not in wanted:
                                    banned |= self.genre(g)
                    if re.search('sad|trist|sørgelig|depress|tear', phrase):
                        banned |= self.moods[:, 4] >= .6
                        for word in ('tragedy', 'tear jerker', 'sad', 'depressing'):
                            if word in self.term:
                                banned[self.carriers(word)[0]] = True
                    penalty += score
                    parts.append(dict(text='not ' + label, ok=True))
                    continue
                either.append(score)
                labels.append(label)
            if either:
                fits.append(np.maximum.reduce(either))
                parts += [dict(text=('or ' if k else '') + label, ok=True) for k, label in enumerate(labels)]
                named += zip(labels, either)
        # Two phrases can mean the same, and a part is shown once.
        parts = list({p['text']: p for p in parts}.values())
        named = list(dict(named).items())
        fit = None
        if fits:
            # "And": each one has to be there; one that is missing pulls the whole title down.
            fit = np.prod([f + .06 for f in fits], axis=0) ** (1 / len(fits)) - .06
            fit = np.where(np.minimum.reduce(fits) < .15, fit * .5, fit)
        # Nobody who asks for comfort means a crime or a war, whatever a stray tag says.
        if any(label in ('feel-good', 'warm', 'date night', 'family') for label, _ in named):
            for g in ('Horror', 'Thriller', 'War', 'Crime'):
                if g not in wanted:
                    banned |= self.genre(g)
        return fit, banned, penalty, parts, named

    def first_eight(self, order, fit, scores, open_kind):
        """Good and different: well liked and seen, one per series of films, kinds and times mixed."""
        good = [j for j in order if self.ratings[j] >= 6.6 and self.votes[j] >= (2000 if self.years[j] >= YEAR - 2 or self.anime[j] else 8000)
                and (fit is None or fit[j] >= .35)][:150]
        chosen, roots = [], set()
        while good and len(chosen) < 8:
            def value(j):
                kind = sum(self.anime[k] == self.anime[j] and self.series[k] == self.series[j] for k in chosen)
                era = sum(self.years[k] // 10 == self.years[j] // 10 for k in chosen)
                full = open_kind and kind >= (2 if self.anime[j] else 5)
                return scores[j] - (.2 * max(0, kind - 2) * open_kind) - .15 * max(0, era - 2) - 1.5 * full
            j = max(good, key=value)
            good.remove(j)
            root = self.roots[j].split()
            key = ' '.join(root[:2])
            if self.roots[j] in roots or len(key) > 6 and key in roots:
                continue
            roots.update((self.roots[j], key))
            chosen.append(j)
        return chosen

    # ---- a sentence, with the larger model ----
    def marks(self, table, column, names, tt):
        """The countries or languages the light list has for one title."""
        if self.db is None:
            return frozenset()
        if (table, tt) not in self.sets:
            # Asking for every name by itself uses the index that starts with the name.
            found = self.db.execute(f'SELECT {column} FROM {table} WHERE {column} IN ({",".join("?" * len(names))}) AND tt=?',
                                    (*names, tt))
            self.sets[table, tt] = frozenset(x for (x,) in found)
        return self.sets[table, tt]

    def languages(self, tt):
        return self.marks('language', 'code', tuple(LANGUAGES), tt)

    def countries(self, tt):
        return self.marks('origin', 'word', tuple(ORIGINS), tt)

    def made_in(self, tt, nation):
        """2: in that language, or made there. 1: made there, language not on record. 0: made there in another
        language, a co-production. -1: not from there."""
        code = NATION_LANGUAGE.get(nation)
        there = nation in self.countries(tt)
        if not code:
            return 2 if there else -1
        if code in self.languages(tt):
            return 2
        return -1 if not there else 0 if self.languages(tt) else 1

    def language_of(self, tt):
        """The name of its language, when that is not English."""
        spoken = self.languages(tt)
        if 'en' in spoken:
            return ''
        return next((names[0] for code, names in LANGUAGES.items() if code in spoken), '')

    def length_of(self, tt):
        """(seasons, episodes), or None when the list does not say."""
        if not self.counted:
            return None
        return self.db.execute('SELECT seasons, episodes FROM episodes WHERE tt=?', (tt,)).fetchone()

    def is_anime(self, x):
        r = self.row(x)
        return r['anime'] or isinstance(x, dict) and 'Animation' in r['genres'] and 'ja' in self.languages(int(r['id'][2:]))

    def keeps(self, x, w):
        """Whether our own data say that a title keeps every exact wish."""
        r = self.row(x)
        tt, series, year, minutes = int(r['id'][2:]), r['type'] == 'series', r['year'], r['minutes']
        if w['anime'] is not None and self.is_anime(x) != w['anime']:
            return False
        if w['series'] is not None and series != w['series'] or w['film'] is not None and series == w['film']:
            return False
        decades = [(a, b) for a, b, no in w['decades'] if not no]
        if decades and not any(a <= year <= b for a, b in decades) or any(a <= year <= b for a, b, no in w['decades'] if no):
            return False
        if w['from'] and year < w['from'] or w['to'] and not 0 < year <= w['to']:
            return False
        if w['longest'] and not 0 < minutes <= w['longest'] or w['shortest'] and minutes < w['shortest']:
            return False
        if w['short']:
            count = self.length_of(tt)
            if not series:
                return False
            if count:
                if count[0] > (1 if w['one_season'] else 2) or count[1] > 13:
                    return False
            else:
                rec = self.db and self.db.execute('SELECT kind FROM titles WHERE tt=?', (tt,)).fetchone()
                if not rec or rec[0] != 'tvMiniSeries':
                    return False
        if w['genres'] and not w['genres'].intersection(r['genres']) or w['refused'].intersection(r['genres']):
            return False
        if w['nations'] and max(self.made_in(tt, n) for n in w['nations']) < 0:
            return False
        if any(self.made_in(tt, n) > 0 for n in w['not_nations']):
            return False
        for name, acts in w['people']:
            if name not in {fold(p) for p in r['cast' if acts else 'makers']} and not (self.db and self.db.execute(
                    'SELECT 1 FROM credits c JOIN people p ON p.nm = c.person WHERE c.tt=? AND c.acts=? AND p.key=?',
                    (tt, int(acts), plain_name(name))).fetchone()):
                return False
        return True

    def good(self, x):
        """Liked and seen enough for its age and where it is from."""
        r = self.row(x)
        tt, rating, votes = int(r['id'][2:]), r['rating'], r['votes']
        if self.is_anime(x):
            return rating >= 6.5 and votes >= 1000
        if self.language_of(tt):
            return rating >= 6.2 and votes >= 400
        return rating >= 6.2 and votes >= (1500 if r['year'] >= YEAR - 2 else 4000)

    def resolve(self, text, kind=None):
        """The title the model means by "Name (year)", or None. A year may be two off.
        With a kind (movie, series or anime, as Google says it) that kind comes first, then the very year."""
        m = re.match(r'^(.*?)\s*[(\[]\s*((?:19|20)\d\d)[^)\]]*[)\]]?\s*$', text)
        name, year = (m[1], int(m[2])) if m else (text, 0)
        seasonless = re.sub(r'(?i)\s*[:,\-–]?\s*\(?\b(?:season|sæson|part|series)\s*\d+\)?$|\s+\d(?:st|nd|rd|th) season$', '', name)

        def asked(x):
            if not kind:
                return ()
            r = self.row(x)
            same = self.is_anime(x) if kind == 'anime' else r['type'] == kind
            return same, r['year'] == year and r['votes'] >= 1000

        def title(rec):
            key = f'tt{rec[1]:07d}'
            return self.ids[key] if key in self.ids else self.listed(rec)

        for wanted in dict.fromkeys((name, seasonless, re.sub(r'\s*\((?:UK|US)\)$', '', seasonless))):
            key = plain_name(wanted)
            if not key:
                continue
            if self.db is None:
                found = [i for i in self.namesakes.get(fold(wanted), []) if not year or abs(int(self.years[i]) - year) <= 2]
                if found:
                    return max(found, key=lambda i: (*asked(i), self.votes[i]))
                continue
            # "&" is not part of the list's keys, so "and" is left out when the full name finds nothing: "Pride & Prejudice".
            # With a kind both are looked for, and kind and year choose.
            fits = []
            for spelled in dict.fromkeys((key, ' '.join(w for w in key.split() if w not in ('and', 'og')))):
                fits += [rec for column in ('key', 'okey') for rec in
                         self.db.execute(f'SELECT * FROM titles WHERE {column}=? ORDER BY n LIMIT 30', (spelled,))
                         if not year or abs(rec[4] - year) <= 2]
                if fits and not kind:
                    break
            if not fits and len(key) >= 4:
                # "Demon Slayer" for "Demon Slayer: Kimetsu no Yaiba".
                fits = [rec for rec in self.db.execute(
                    'SELECT t.* FROM (SELECT rowid FROM words WHERE words MATCH ? ORDER BY rowid LIMIT 60) w '
                    'JOIN titles t ON t.n = w.rowid', ('"%s"' % key,))
                    if any(n and n.startswith(key + ' ') for n in rec[10:12]) and (not year or abs(rec[4] - year) <= 2)]
            if fits:
                return title(max(fits, key=lambda rec: (*(asked(title(rec)) if kind else ()), f'tt{rec[1]:07d}' in self.ids, rec[9])))
        return None

    def same_series(self, a, b):
        """One series of films or one show: the same first name, or a shared start and shared people."""
        a, b = self.row(a), self.row(b)
        if a['id'] == b['id'] or family(a['name']) == family(b['name']):
            return True
        first, second = sorted((re.sub(r'^(?:the|a|an) ', '', fold(r['name'])) for r in (a, b)), key=len)
        two = first.split()[:2]
        if not (second.startswith(first + ' ') or len(two) == 2 and second.split()[:2] == two):
            return False
        return bool(set(a['makers']) & set(b['makers']) or set(a['cast']) & set(b['cast']))

    def exact_wishes(self, say, got):
        """What the words say, and what the model read where a word of the sentence backs it."""
        like = [str(x) for x in got.get('like') or []][:3]
        for name in like:
            say = re.sub(re.escape(name), ' ', say, flags=re.I)
        w = read_exact(say)
        text = spread(say.casefold())
        w.update(decades=w.pop('years'), one_season='season' in text or 'sæson' in text, people=[], like=[])
        w['from'] = w['to'] = 0
        # "before 1990" and "after 2000" narrow together, while "80s or 90s" widen.
        for span in [s for s in w['decades'] if s[0] == 0 or s[1] == YEAR]:
            w['decades'].remove(span)
            w['from'], w['to'] = max(w['from'], span[0]), span[1] if span[1] != YEAR else w['to']
        if not (w['decades'] or w['from'] or w['to']) and re.search(r'\d|\b(?:old|older|classic|modern|recent|new|gamle?|klassisk\w*|ny|nye)\b', text):
            low, high = got.get('from_year'), got.get('to_year')
            w['from'] = low if type(low) is int and 1880 < low <= YEAR else 0
            w['to'] = high if type(high) is int and 1880 < high < YEAR else 0
        # Strict only where the sentence itself says no: "more comedy than horror" refuses nothing.
        refused = {g for g in w['genres'] if DENIED.search(text[:GENRE_SAID[g].search(text).start()])}
        wanted = {g for g in got.get('genres_wanted') or [] if g in w['genres']} - refused
        # These words are never a figure of speech.
        wanted |= {g for g in ('Documentary', 'Western', 'Musical', 'Animation') if g in w['genres']} - refused
        w['said'] = w['genres'] - refused
        w['genres'], w['refused'] = wanted, refused
        for m in re.finditer(r"\b(with|by|starring|directed by|med|af)\s+([^\W\d_][\w.'-]+ [\w'-]+(?: [\w'-]+)?)", text):
            names = m[2].split()
            for size in (3, 2):
                name = fold(' '.join(names[:size]))
                # "With my dad" is not a person, although somebody may be called that.
                if names[0] in ('a', 'an', 'the', 'my', 'his', 'her', 'our', 'your', 'some', 'no', 'lots', 'great', 'good',
                                'friends', 'family', 'en', 'et', 'min', 'mit'):
                    break
                if len(names) >= size and (name in self.people or self.db and self.db.execute(
                        'SELECT 1 FROM people WHERE key=?', (plain_name(name),)).fetchone()):
                    w['people'].append((name, m[1] in ('with', 'starring', 'med')))
                    w['parts'].append(f"{ {'med': 'with', 'af': 'by'}.get(m[1], m[1])} {' '.join(names[:size])}")
                    break
        w['like'] = like
        return w

    def describe_line(self, n, x, wanted=()):
        """All the model needs to judge a candidate, on one line."""
        r = self.row(x)
        tt, series = int(r['id'][2:]), r['type'] == 'series'
        kind = ('anime ' if self.is_anime(x) else '') + ('series' if series else 'film')
        facts = [f"{n}. {r['name']} ({r['year']})", kind]
        language = self.language_of(tt)
        if language:
            facts.append(language)
        facts.append(', '.join(r['genres'][:4]))
        if r['minutes']:
            facts.append(f"{r['minutes']} min" + (' an episode' if series else ''))
        count = series and self.length_of(tt)
        if count:
            facts.append(f'{count[0]} season{"s" * (count[0] != 1)}, {count[1]} episodes')
        told = [t for t in r.get('topics', [])[:4]] + r.get('tags', [])[:6]
        if told:
            facts.append(', '.join(dict.fromkeys(told)))
        if isinstance(x, dict):
            self.credit(r)
        cast = r['cast'][:3]
        if wanted:
            cast = list(dict.fromkeys([p for p in r['cast'] if fold(p) in wanted] + [w.title() for w in wanted] + cast))
        if cast:
            facts.append('with ' + ', '.join(cast[:4]))
        if r['makers']:
            facts.append('by ' + r['makers'][0])
        about = self.story(x)
        if about:
            facts.append('about: ' + about[:160])
        return ' · '.join(facts)

    def candidates(self, say, w, got, args, f):
        """The titles the model named that pass our checks, and a way to add more from our lists."""
        banned = self.banned(args)
        seeds = [x for x in (self.resolve(str(name)) for name in w['like']) if x is not None]
        w['kind'] = self.row(seeds[0])['type'] == 'series' if seeds and w['film'] is None and w['series'] is None else None
        # The filters of the page count too; where the sentence speaks, it wins.
        if w['film'] is not None or w['series'] is not None or w['anime'] is not None:
            f.pop('kind', None)
        if w['decades'] or w['from'] or w['to']:
            f.pop('from', None), f.pop('to', None)
        if w['longest'] or w['shortest']:
            f.pop('length', None)
        if w['nations']:
            f.pop('lang', None)
        if w['genres']:
            f.pop('genre', None)
        allowed = self.allowed(args, f)
        chosen = []
        # The studio's or director's own titles are the example, not the answer.
        if ALIKE.search(say.casefold()):
            seeds_out = [x for x in (self.resolve(str(name)) for name in got.get('maker_works') or []) if x is not None]
        else:
            seeds_out = []
        made_by = {name for x in seeds_out for name in self.row(x)['makers']}
        family_too = not say or FAMILY.search(say.casefold()) or {'Family', 'Animation'} & set(got.get('genres_wanted') or []) or w['anime']
        def take(x, own=False):
            if x is None or any(self.same_series(x, y) for y in chosen + seeds + seeds_out):
                return
            r = self.row(x)
            if made_by.intersection(r['makers']):
                return
            # Cartoons for children and Christmas calendars come from our lists only when asked for.
            if own and 'Family' in r['genres'] and not family_too:
                return
            # IMDb gives three genres at most: for a title the model named, the grade decides whether it is a western.
            if r['id'] in banned or not (self.keeps(x, w if own else dict(w, genres=set())) and self.good(x)):
                return
            if not re.search(r'stand[- ]?up|special|concert', say, re.I) and self.db and self.db.execute(
                    "SELECT 1 FROM titles WHERE tt=? AND kind='tvSpecial' AND instr(genres, 'Comedy') > 0", (int(r['id'][2:]),)).fetchone():
                return
            if f and not (r['id'] in self.ids and allowed[self.ids[r['id']]] or r['id'] not in self.ids
                          and self.light(self.clauses(f) + [('tt = ?', [int(r['id'][2:])])], args, 1)):
                return
            chosen.append(x)
        for name in got.get('titles') or []:
            take(self.resolve(str(name)))
        named = len(chosen)

        mask = allowed & (self.ratings >= 6.2)
        for name, wanted in (('series', w['series']), ('anime', w['anime'])):
            if wanted is not None:
                mask &= getattr(self, name) == wanted
        if w['film'] is not None:
            mask &= self.series != w['film']
        if w['genres']:
            mask &= np.logical_or.reduce([self.genre(g) for g in w['genres']])
        # For a country or a person the light list knows far more than the main one.
        known = []
        if w['nations'] and self.db:
            codes = [NATION_LANGUAGE.get(nation) for nation in w['nations']]
            known.append((' UNION '.join('SELECT tt FROM language WHERE code=?' if code else 'SELECT tt FROM origin WHERE word=?' for code in codes),
                          [code or nation for code, nation in zip(codes, w['nations'])]))
        elif w['nations']:
            mask[:] = False
        if self.db:
            known += [('SELECT c.tt FROM credits c JOIN people p ON p.nm = c.person WHERE p.key=? AND c.acts=?', [plain_name(name), int(acts)])
                      for name, acts in w['people']]
        # Our own cast lists go further down than the light list; take() checks who did what.
        ours = [[]] * (len(known) - len(w['people'])) + [self.people.get(name, []) for name, _ in w['people']]
        for (sql, values), rows in zip(known, ours):
            there = np.isin(self.numbers, [tt for (tt,) in self.db.execute(sql, values)])
            there[rows] = True
            mask &= there
        scores = self.base + .2 * self.personal()[0] + .3 * self.leaning()['score']
        fitting, unwanted, carrying = np.zeros((3, len(mask)), bool)
        phrases = []
        if self.reader():
            phrases = [(str(p).casefold()[:60], 2.) for p in got.get('want') or []] + [(str(p).casefold()[:60], -1.5) for p in got.get('avoid') or []]
            phrases += [(phrase, -1.5 if no else 1.) for group in self.sentence(say)[1] for phrase, no in group]
            for phrase, sign in phrases:
                score, _, understood = self.meaning(phrase)
                if understood:
                    scores = scores + sign * score
                    (fitting if sign > 0 else unwanted)[score >= .35] = True
                    if sign > 0:
                        carrying |= score > 0

        def more(around, count, only_good=False):
            """Add so many of ours, above all what is near these (title, weight). Only good: fewer, when no more of ours fit."""
            full, near_too = len(chosen) + count, scores.copy()
            lists = []
            for x, weight in [(x, 1.2) for x in seeds] + [(x, .4) for x in seeds_out] + around:
                near = self.similar(self.row(x)['id'])
                near_too[near] += weight * (1 - np.arange(len(near)) / 300)
                lists.append(near)
            fits = mask
            lists = [near for near in lists if len(near)]
            genres = w['genres'] or only_good and w['said']
            about = only_good and fitting.any()
            if only_good and lists:
                close = np.bincount(np.concatenate(lists), minlength=len(mask))
                fit = np.logical_or.reduce([fitting, *map(self.genre, genres)])
                # What was said and near one of the best, or near most of them.
                if fit.any():
                    fits = fit & (bool(known) | (close > 0)) | (close >= math.ceil(.8 * len(lists)))
                # A country, a person, a decade or a length alone: the mask keeps all that was asked for.
                elif known or not phrases and any(w[key] for key in ('film', 'series', 'anime', 'decades', 'from', 'to', 'longest', 'shortest', 'one_season')):
                    fits = mask
                else:
                    fits = close >= math.ceil(.6 * len(lists))
                fits = fits & mask & ~unwanted
                # Where we know what a title is about and nothing of it is what was said, being near is not enough.
                if about:
                    for j in np.flatnonzero(fits & ~fit & ~carrying):
                        fits[j] = not self.rows[j]['tags']
            best = top(np.where(fits, near_too, -np.inf), 800)
            # Something like a series is most often a series, and of those we know less: a third of the places is theirs.
            if w['kind'] is not None:
                alike = fits & (self.series == w['kind'])
                alike[[x for x in chosen if not isinstance(x, dict)]] = False
                best = [*top(np.where(alike, near_too, -np.inf), count // 3), *best]
            for j in best:
                if len(chosen) >= full:
                    return
                take(j, own=True)
            # Without a sentence the filters say it all, and the light list knows more that keep them.
            # What a title is about it does not know.
            if known and not about or f and not say:
                clauses = [(f'tt IN ({sql})', values) for sql, values in known] + [('rating >= 6.2 AND votes >= 400', [])]
                if w['decades'] and not any(no for _, _, no in w['decades']):
                    clauses.append(('(' + ' OR '.join(['year BETWEEN ? AND ?'] * len(w['decades'])) + ')',
                                    [y for a, b, _ in w['decades'] for y in (a, b)]))
                if genres:
                    clauses.append(('(' + ' OR '.join(['instr(genres, ?) > 0'] * len(genres)) + ')', sorted(genres)))
                for row in self.light(clauses + self.clauses(f), args, 120):
                    if len(chosen) >= full:
                        return
                    take(row, own=True)
        return chosen, named, more

    def truthful(self, why, x, w):
        """The model's reason, unless it says something about the title that our data deny."""
        r = self.row(x)
        tt, text, series = int(r['id'][2:]), why.casefold(), r['type'] == 'series'
        # At 70 letters the model was cut off.
        if not 0 < len(why) < 69 or len(why.split()) > 9 or set(fold(why).split()) <= set(fold(r['name']).split()) | {'film', 'series'}:
            return False
        # A reason that says what is missing is none.
        if re.search(r"\b(?:but|not|no|lacks?|lacking)\b|n't\b", text):
            return False
        # "Comedy, Drama" names its genres and says nothing.
        if ',' in why and len(why.split()) < 5:
            return False
        if '_' in text or re.match(r'(?:fits?|meets?|matches|(?:this|it) is an?)\b', text) or re.search(r'\bin this (?:film|movie|series|show)\b', text):
            return False
        if re.search(r'\b(?:fits?|meets?|matches)\b.*\b(?:all|criteria|requirements?|wish)\b|\b(?:this title|listed)\b', text):
            return False
        if re.search(r'\banime\b', text) and not self.is_anime(x):
            return False
        if re.search(r'\b(?:series|show|sitcom|episodes?)\b', text) and not series:
            return False
        if re.search(r'\b(?:film|movie)\b', text) and series:
            return False
        if re.search(r'\b(?:one|single) season\b|\bmini[- ]?series\b', text) and (self.length_of(tt) or (9, 0))[0] != 1:
            return False
        for nation, pattern in NATION_SAID.items():
            m = pattern.search(text)
            if m and (self.made_in(tt, nation) > 0) == bool(DENIED.search(text[:m.start()])):
                if not (self.made_in(tt, nation) == 0 and not DENIED.search(text[:m.start()])):
                    return False
        for m in re.finditer(r'\b((?:19|20)?\d0)[’\']?s\b', text):
            first = int(m[1]) if int(m[1]) > 99 else int(m[1]) + (1900 if int(m[1]) > YEAR % 100 else 2000)
            if not first <= r['year'] < first + 10:
                return False
        for m in re.finditer(r'(pre[- ]|before |after |since )?\b((?:19|20)\d\d)\b(?![’\']?s)', text):
            year = int(m[2])
            if not (r['year'] == year if not m[1] else r['year'] < year if m[1][0] in 'pb' else r['year'] >= year):
                return False
        return True

    def told_about(self, chosen):
        """What each candidate is about, from Cinemeta when the list has nothing. Call it without the lock."""
        self.hydrate([dict(self.row(x)) for x in chosen if not self.row(x).get('summary')], True)

    def story(self, x):
        r = self.row(x)
        about = self.cache.get(r['id'], {}).get('text') or r.get('summary') or ''
        return '' if about.startswith('With ') else ' '.join(about.split())

    def gist(self, x):
        """The start of the story, when it is short and whole; else nothing, which beats a list of the wish."""
        # The dot of "U.S." ends nothing, and what opens with "After" or "When" is only half without the rest.
        first = re.match(r'(.*?)(?:(?<![A-Z])(?<!\b(?:Det|Sgt))(?<!\b(?:Dr|Mr|Lt|St))[.!?;:](?:\s|$)|,|$)', self.story(x))[1]
        whole = not re.match(r'(?:After|When|Whilst?|In|As|Following|Set|Based|With|Since|Once|Despite|Several|Years?)\b', first)
        return first if whole and 4 <= len(first.split()) <= 9 else ''

    def grounded(self, why, x, wish):
        """Whether every longer word of a reason stands in what the model was given: a pianist is no violinist."""
        known = {word[:4] for word in fold(f'{wish} {self.describe_line(0, x)}').split()} | PLAIN_WORDS
        return all(len(word) < 5 or word[:4] in known for word in fold(why).split())

    def think(self, say, args, stop, began):
        """One sentence: understood by the model, checked and filled up by us, then checked part by part by the model."""
        if self.google.key:
            found = self.google_wall(say, args, stop)
            if found is not None:
                return dict(found, google=True)
            if not self.friend.room() or stop.is_set():   # room() takes a moment: something may play by now
                return None
        try:
            self.friend.load()
        except (OSError, ValueError):
            return None
        # A cold start takes some seconds more; the answer is still worth having.
        began = time.monotonic()
        got = partly(self.friend.ask(UNDERSTAND, say, S_UNDERSTAND, began + 6, stop))
        if stop.is_set():
            return None
        if got.get('understood') is False:
            return dict(parts=[dict(text=say[:80], ok=False)], titles=[])
        if not got.get('titles'):
            return None
        # From here on the sentence as it was meant, without the typos; not when the model made another of it.
        said = str(got.get('said') or '')
        if .7 * len(say) <= len(said) <= 1.4 * len(say):
            say = said
        if not TURN.search(say.casefold()):
            got['avoid'] = []
        # For "like a Pixar film" the model lists Pixar's films as the examples.
        like = [str(name) for name in got.get('like') or []]
        got['like'] = [name for name in like if fold(name) in fold(say)]
        got['maker_works'] = [*(got.get('maker_works') or []), *(name for name in like if name not in got['like'])]
        with self.lock:
            w = self.exact_wishes(say, got)
            chosen, named, more = self.candidates(say, w, got, args, self.filters(args))
        parts = self.said_parts(w, got, say)
        wish = f"Wish, in their own words: {say}\nWhat it means: {got.get('means', '')}"
        if got.get('maker') and ALIKE.search(say.casefold()):
            wish += f"\nThey know everything by {got['maker']} itself: 0."
        grade = {}   # by the place in chosen
        kind = w['kind']

        def lines_of(group):
            with self.lock:
                # Our data have them in it, also when they are far down the cast.
                wanted = [name for name, acts in w['people'] if acts]
                return '\n'.join(self.describe_line(n, x, wanted) for n, x in enumerate(group, 1))

        def judge(first, until):
            group, tokens = chosen[first:], []
            self.told_about(group)
            self.friend.ask(GRADE, f'{wish}\n\nCandidates:\n{lines_of(group)}', None, until, stop, tokens)
            # Named by the model and graded by it are two votes. Something like a series is first of all a series.
            grade.update((first + n - 1, g + (first + n <= named) - 2 * (kind not in (None, self.row(group[n - 1])['type'] == 'series')))
                         for n, g in grades(tokens).items() if 1 <= n <= len(group))

        with self.lock:
            more([(x, .5) for x in chosen[:5]], 24 - named)
        if chosen:
            judge(0, began + LONGEST - 2)
        # Too few: look around the ones that did well.
        if grade and sum(g >= GOOD for g in grade.values()) < 8 and time.monotonic() < began + LONGEST - 3.2 and not stop.is_set():
            before = len(chosen)
            with self.lock:
                more([(chosen[k], g / 9) for k, g in grade.items() if g >= GOOD], 12)
            if len(chosen) > before:
                judge(before, began + LONGEST - 1.5)
        if stop.is_set():
            return None
        judged = bool(grade)
        # What the model named itself is shown also when the grades came too late; what only our lists had is not.
        for k in range(named):
            grade.setdefault(k, GOOD)
        if not grade:
            return None if chosen else dict(parts=parts, titles=[])
        with self.lock:
            def worth(k):
                r = self.row(chosen[k])
                abroad = w['nations'] and max(self.made_in(int(r['id'][2:]), n) for n in w['nations']) <= 0
                return grade[k] + .2 * r['rating'] - 2 * bool(abroad)
            ranked = sorted(grade, key=worth, reverse=True)
            order = [k for k in ranked if grade[k] >= GOOD]
            # Nearly right ones only to make up six.
            order += [k for k in ranked if FAIR <= grade[k] < GOOD][:max(0, 6 - len(order))]
            order = [chosen[k] for k in order or ranked[:3]][:40]
        reasons = {}
        if judged and time.monotonic() < began + LONGEST - .8:
            group = order[:8]
            self.told_about(group)
            reply = self.friend.ask(REASONS, f'{wish}\n\nTitles:\n{lines_of(group)}', reason_schema(len(group)),
                                    began + LONGEST, stop)
            reasons = {int(n) - 1: re.sub(r'(?<![A-Z])\.$', '', why.strip()) for n, why in re.findall(r'"(\d+):\s*((?:[^"\\]|\\.)*)"', reply)}
        if stop.is_set():
            return None
        with self.lock:
            titles = []
            for k, x in enumerate(order):
                why = reasons.get(k, '')
                if not (self.story(x) and self.truthful(why, x, w) and self.grounded(why, x, wish)):
                    why = self.gist(x)
                titles.append(dict(self.card(x, fit=round(1 - .012 * k, 4), loosened=[]), why=why))
            return dict(parts=parts, titles=titles)

    def unaided(self, say, args):
        """candidates() for a sentence that no model on this PC has read, and the filters it leaves."""
        like = [p[5:] for p in self.sentence(say)[0] if p.startswith('like ')] if self.reader() else []
        w, f = self.exact_wishes(say, dict(like=like)), self.filters(args)
        # Also takes out of f what the sentence settles itself.
        chosen, _, more = self.candidates(say, w, {}, args, f)
        return f, chosen, more

    def wall_more(self, args):
        """The next ones below those that hang there (more=ids, in their order), best first; none when nothing good is left.
        For a sentence they are near the ones that answered it: neither Google nor the model is asked again."""
        say = str(args.get('say') or '').strip()[:512]
        with self.lock:
            _, chosen, more = self.unaided(say, args)
            there = [self.ids[key] if key in self.ids else self.outside(key) for key in str(args['more']).split(',')]
            chosen += [x for x in there if x is not None]
            count = len(chosen)
            more([(x, .5) for x in chosen[:5]] if say else [], PAGE, True)
            titles = [dict(self.card(x, loosened=[]), **(dict(why=self.gist(x)) if say else {})) for x in chosen[count:]]
        self.hydrate(titles)
        return dict(parts=[], titles=titles, ready=True)

    def google_wall(self, say, args, stop):
        """The wall with Google's titles first and ours after them, or None when Google did not answer."""
        with self.lock:
            f, chosen, more = self.unaided(say, args)
            words = self.in_words(f)
        answer = self.google.ask(f'{say} ({words})' if words else say, stop)
        if answer is None:
            return None
        if not answer:
            return dict(parts=[dict(text=say[:80], ok=False)], titles=[])
        with self.lock:
            banned, allowed, whys = self.banned(args), self.allowed(args, f), {}
            for t in answer[:12]:
                name, year = str(t.get('name') or ''), t.get('year')
                x = self.resolve(f'{name} ({year})' if year else name, str(t.get('kind') or ''))
                if x is None:
                    continue
                key = self.row(x)['id']
                if key in banned or key in whys:
                    continue
                if f and not (allowed[self.ids[key]] if key in self.ids
                              else self.light(self.clauses(f) + [('tt = ?', [int(key[2:])])], args, 1)):
                    continue
                whys[key] = re.sub(r'(?<![A-Z])\.$', '', str(t.get('why') or '').strip())[:120]
                chosen.append(x)
            more([(x, .5) for x in chosen[:5]], PAGE - len(chosen), True)
            titles = [dict(self.card(x, fit=round(1 - .012 * k, 4), loosened=[]),
                           why=whys.get(self.row(x)['id']) or self.gist(x)) for k, x in enumerate(chosen)]
        # The sentence itself is the part shown under it: sent back, it is the same question.
        return dict(parts=[dict(text=say, ok=True)], titles=titles)

    def in_words(self, f):
        """The page's filters in plain words. Only words we know, so nothing else leaves this PC."""
        said = []
        if 'kind' in f:
            said.append('only ' + ' or '.join('films' if k == 'film' else k for k in sorted(f['kind'])))
        genres = set(self.genres.values())
        for key, word in (('genre', 'only'), ('out', 'no')):
            names = [g for g in f.get(key, []) if g in genres]
            if names:
                said.append(f'{word} {" or ".join(names)}')
        if 'from' in f:
            said.append(f"from {f['from']} or later")
        if 'to' in f:
            said.append(f"from {f['to']} or earlier")
        if 'length' in f:
            said.append('{} to {} minutes long'.format(*f['length']))
        if 'rating' in f:
            said.append(f"IMDb rating {f['rating']:g} or higher")
        spoken = [LANGUAGES[c][0] for c in f.get('lang', []) if c in LANGUAGES]
        if spoken:
            said.append('in ' + ' or '.join(spoken))
        return ', '.join(said)

    def said_parts(self, w, got, say):
        """The sentence as short parts, each of which can be taken away."""
        texts = list(dict.fromkeys(w['parts']))
        texts += [m[0] for g in sorted(w['genres'] | w['refused']) for m in [GENRE_SAID[g].search(w['text'])] if m]
        texts += [f'like {name}' for name in w['like']]
        texts += [str(p).strip().lower() for p in got.get('want') or []]
        # "Not" only where they said no: sent back as a part, it must not grow stricter than the sentence was.
        no = DENIED.search
        text = spread(say.casefold())
        for avoided in (str(a).strip().lower() for a in got.get('avoid') or []):
            # "Like Friends" does not ask for less of friends.
            if {t[:4] for t in fold(avoided).split() if len(t) > 3} & {t[:4] for t in fold(' '.join(w['like'])).split()}:
                continue
            at = text.find(avoided.split()[-1][:5]) if avoided else -1
            if at >= 0:
                word = 'not ' if no(text[:at]) else 'less '
                texts.append(avoided if avoided.startswith(('no ', 'not ', 'less ', 'without ')) else word + avoided)
        parts, said = [], set()
        for text in texts:
            text = text.replace(',', ' ')[:60].strip()
            words = set(fold(text).split())
            if text and not words <= said:
                said |= words
                parts.append(dict(text=text, ok=True))
        return parts

    def sentence_key(self, say, args):
        return (fold(say), tuple(sorted((k, str(v)) for k, v in args.items() if k != 'say')), self.version)

    def wall_answer(self, args):
        """/wall with the model: at once what is certain, and the good answer when it is there."""
        say = str(args.get('say') or '').strip()[:512]
        if not say:
            # While Google answers, the model on this PC stays off the card.
            if not self.google.awake() and self.friend.room():
                threading.Thread(target=self.friend.warm, daemon=True).start()
            with self.lock:
                return dict(self.wall(args), ready=True)
        key = self.sentence_key(say, args)
        with self.lock:
            job = self.jobs.get(key)
            # What this PC answered while Google failed is not kept once Google can be asked again.
            if (job and job.done.is_set() and not (job.result or {}).get('google')
                    and time.monotonic() - job.made > 60 and self.google.awake()):
                job = None
        if job is None and (self.google.key or self.friend.room()):
            job = Job()
            with self.lock:
                # The sentence went on: what was being thought about is no longer wanted.
                for old_key, old in list(self.jobs.items()):
                    if not old.done.is_set():
                        old.stop.set()
                        del self.jobs[old_key]
                while len(self.jobs) > 40:
                    del self.jobs[next(iter(self.jobs))]
                self.jobs[key] = job
            threading.Thread(target=self.work, args=(job, say, dict(args), key), daemon=True).start()
        done = False
        if job:
            done = job.done.wait(.15)
            if done:
                if job.result:
                    return dict(job.result, titles=[dict(t) for t in job.result['titles']], ready=True)
                with self.lock:   # simple this time, and asked again the next
                    for old_key in [k for k, v in self.jobs.items() if v is job]:
                        del self.jobs[old_key]
        with self.lock:
            sure = self.wall(args, sure=True)
            if job and not done:
                # Only what is certain is shown while the good answer is on its way, or nothing.
                if not all(p['ok'] for p in sure['parts']):
                    sure = dict(parts=[p for p in sure['parts'] if p['ok']], titles=[])
                # Sent back as parts, it is still the same question.
                if sure['parts']:
                    self.jobs[self.sentence_key(', '.join(p['text'] for p in sure['parts']), args)] = job
                return dict(sure, ready=False)
        return dict(sure, ready=True, simple=True)

    def work(self, job, say, args, key):
        try:
            job.result = self.think(say, args, job.stop, time.monotonic())
            if job.result:
                with self.lock:
                    parts = [p['text'] for p in job.result['parts']]
                    if parts:
                        self.jobs[self.sentence_key(', '.join(parts), args)] = job
                job.done.set()
                if job.result['titles']:
                    self.hydrate(job.result['titles'], True)
        except Exception as exc:   # whatever goes wrong, the wall still answers the simple way
            print('Find: the sentence failed,', type(exc).__name__, exc, file=sys.stderr, flush=True)
        finally:
            job.done.set()
            if not job.result:
                with self.lock:
                    if self.jobs.get(key) is job and job.stop.is_set():
                        del self.jobs[key]

    def rest(self):
        """Something plays: drop what is being thought about and let the model go."""
        with self.lock:
            for key, job in list(self.jobs.items()):
                if not job.done.is_set():
                    job.stop.set()
                    del self.jobs[key]
        if self.friend:
            self.friend.rest()
        return {'ok': True}

    def row(self, x):
        """A title of the main list by its place, or one from the light list as it is."""
        return x if isinstance(x, dict) else self.rows[x]

    def listed(self, rec):
        _, tt, name, original, year, kind, minutes, genres, rating, votes = rec[:10]
        key = f'tt{tt:07d}'
        if key not in self.extra:
            if len(self.extra) > 3000:
                self.extra.clear()
            self.extra[key] = dict(id=key, type='series' if kind in SERIES else 'movie', anime=False, name=name,
                                   original=original or name, year=year, rating=rating, votes=votes,
                                   minutes=minutes, genres=genres.split(',') if genres else [], cast=[], makers=[])
        return self.extra[key]

    def outside(self, key):
        """A title that is not in the main list, or None."""
        if self.db is None or not re.fullmatch(r'tt\d{7,9}', key):
            return None
        rec = self.db.execute('SELECT * FROM titles WHERE tt=?', (int(key[2:]),)).fetchone()
        return rec and self.listed(rec)

    def lookup(self, q, limit=8):
        """By name in the light list: exact names first, then the best known."""
        q = plain_name(q)[:60]
        if not q or self.db is None:
            return []
        found = {}
        def ask(sql, *params, slip=False):
            for rec in self.db.execute(sql, params):
                names = [n for n in rec[10:12] if n]
                rank = (q not in names, not (slip or any(n.startswith(q) for n in names)), rec[0])
                found[rec[0]] = min((rank, rec), found.get(rec[0], (rank, rec)))
        def named(words, slip=False):
            marks = ','.join('?' * len(words))
            for column in ('key', 'okey'):
                ask(f'SELECT * FROM titles WHERE {column} IN ({marks}) ORDER BY n LIMIT 30', *words, slip=slip)
        def holding(words, slip=False):
            ask('SELECT t.* FROM (SELECT rowid FROM words WHERE words MATCH ? ORDER BY rowid LIMIT 60) w '
                'JOIN titles t ON t.n = w.rowid', '"%s"' % words, slip=slip)
        named([q])
        # "Flammen og Citronen" is listed as "Flammen & Citronen", and & is not part of the key.
        short = ' '.join(w for w in q.split() if w not in ('og', 'and'))
        if short and short != q:
            named([short], slip=True)
        if len(q) >= 3:
            holding(q)
        # Nothing well known is spelled like that: look the way the likely spelling would.
        if len(q) >= 4 and not any(rec[9] >= 20000 for _, rec in found.values()):
            # The whole name with one slip ("starwars"), ...
            slips = typos(q)
            before = set(found)
            for i in range(0, len(slips), 900):
                named(slips[i:i+900], slip=True)
            spellings = {name for n in set(found) - before for name in found[n][1][10:12] if name in slips}
            # ... or one word of it ("harry poter", "shawshenk"), as a better known word from the titles we have.
            known, words = self.title_words(), q.split()
            for k, word in enumerate(words):
                if len(word) >= 4:
                    better = [w for w in typos(word) if known.get(w, 0) > max(known.get(word, 0), 1000)]
                    spellings.update(' '.join(words[:k] + [w] + words[k+1:]) for w in sorted(better, key=known.get)[-3:])
            for spelling in sorted(spellings):
                if len(spelling) >= 3:
                    holding(spelling, slip=True)
        return [rec for _, rec in sorted(found.values())[:limit]]

    def title_words(self):
        """Every word in the names of the main list, with the votes of the best known title that has it."""
        if self.spelled is None:
            self.spelled = {}
            for (name, alt), votes in zip(self.names, self.votes.tolist()):
                for word in (name + ' ' + alt).split():
                    self.spelled[word] = max(votes, self.spelled.get(word, 0))
        return self.spelled

    def find(self, q):
        """/search: places in the main list, or rows of the light one."""
        if self.db is None:
            return self.search(q)
        return [self.ids[f'tt{rec[1]:07d}'] if f'tt{rec[1]:07d}' in self.ids else self.listed(rec)
                for rec in self.lookup(q)]

    def named(self, name):
        """The title a person means by this name."""
        j = self.exact(name)
        if j is None:
            for rec in self.lookup(name, 1):
                if plain_name(name) in rec[10:12]:
                    return self.ids.get(f'tt{rec[1]:07d}', self.listed(rec))
        return j

    def credit(self, row):
        if self.db and not (row['cast'] or row['makers']):
            for name, acts in self.db.execute('SELECT p.name, c.acts FROM credits c JOIN people p ON p.nm = c.person '
                                              'WHERE c.tt=?', (int(row['id'][2:]),)):
                row['cast' if acts else 'makers'].append(name)

    def learn(self, row, patience=.9):
        """Ask Cinemeta and Wikidata about a title from the light list. Call it without the lock."""
        if not self.online:
            return
        key = row['id']
        def cinemeta():
            with request(f"https://v3-cinemeta.strem.io/meta/{row['type']}/{key}.json", timeout=6) as res:
                m = json.load(res)['meta']
            with self.lock:
                row['summary'] = (m.get('description') or '')[:1500]
                row['cast'] = list(dict.fromkeys(row['cast'] + (m.get('cast') or [])))[:9]
                row['makers'] = list(dict.fromkeys(row['makers'] + (m.get('director') or []) + (m.get('writer') or [])))[:4]
        def wikidata():
            row['wiki'] = wiki_pages([key])[key][1]
        with self.lock:
            if key not in self.learning:
                self.learning[key] = [self.fetchers.submit(cinemeta), self.fetchers.submit(wikidata)]
            jobs = self.learning[key]
        wait(jobs, timeout=patience)
        with self.lock:
            # A failed question is asked again next time.
            if all(job.done() for job in jobs) and any(job.exception() for job in jobs):
                self.learning.pop(key, None)

    def describe(self, row):
        """Give a light title the features that the main list is compared by."""
        self.credit(row)
        story = row.get('summary', '').lower()
        found = wiki_themes([], row.get('wiki', []))
        found.update(topic for topic, pattern in STORY_CLUES.items() if pattern.search(story))
        row['topics'], row['inferred'] = sorted(found), []
        row['themes'] = [name for name, pattern in PATTERNS if pattern.search(story)]
        row['genres'] = list(dict.fromkeys(RENAME.get(g, g) for g in row['genres']))
        row['tags'] = [t for t in dict.fromkeys(row['themes'] + [t.lower() for t in found]) if ('tags', t) in self.posts]
        shared = [self.posts.get((field, k)) for field in ('genres', 'themes', 'topics') for k in row[field]]
        values = [self.moods[group].mean(0) for group in shared if group is not None]
        row['moods'] = np.mean(values, axis=0).tolist() if values else [0.] * len(MOODS)
        return row

    def thin(self, row):
        return not (row['topics'] or row['themes']
                    or any((field, p) in self.posts for field in ('cast', 'makers') for p in row[field]))

    def facts(self, row, origin=''):
        """All that is sure about a light title."""
        # What kind of programme it is says more than its other genres.
        kinds = ('Reality-TV', 'Game-Show', 'Talk-Show', 'Documentary', 'News')
        noun = next((g.lower().replace('-tv', ' show').replace('-', ' ').replace('news', 'news programme') for g in kinds if g in row['genres']),
                    next((GENRE_NOUN[g] for g in row['genres'] if g in GENRE_NOUN),
                         'series' if row['type'] == 'series' else 'film'))
        line = f'{origin.capitalize()} {noun}'.strip()
        line = ('An ' if line[0].lower() in 'aeiou' else 'A ') + line
        if not row['year']:
            return line
        return f"{line}, announced for {row['year']}" if row['year'] > YEAR or row['year'] == YEAR and not row['votes'] else f"{line} from {row['year']}"

    def read(self, name):
        if self.folder and (self.folder / (name + '.json')).exists():
            return json.loads((self.folder / (name + '.json')).read_bytes())
        return {}

    def record(self, action, body):
        with self.lock:
            if action == 'history':
                # What is new adds to what is known.
                seen = dict(self.activity.get('history', {}))
                taken_out = []
                for item in body['seen']:
                    if item['id'] in self.ids or self.outside(item['id']):
                        was = (seen.get(item['id'], []) + [0., False, 0, None][len(seen.get(item['id'], [])):])[:4]
                        rating = item['rating'] if 'rating' in item else was[3]
                        if rating not in (None, 'liked', 'loved'):
                            raise ValueError()
                        seen[item['id']] = [float(item.get('watched', was[0])), bool(item.get('later', was[1])),
                                            item.get('last') or was[2], rating]
                        if item.get('later') is False:
                            taken_out.append(item['id'])
                self.activity['history'] = seen
                # Out of the library again: the "later" from our button goes too, and no other vote.
                votes = self.activity.get('votes', {})
                for key in taken_out:
                    if votes.get(key) == 'later':
                        del votes[key]
            else:
                key, what = body['id'], body['what']
                if not (key in self.ids or self.outside(key)) or what not in ('play', 'later', 'no', 'skip', 'another'):
                    raise ValueError()
                self.activity.setdefault('votes', {})[key] = what
            if self.folder:
                save(self.folder / 'activity.json', self.activity)
            self.taste = self.liking = None
            self.version += 1
        return {'ok': True}

    def personal(self):
        if self.taste is None:
            prefs = Counter()
            excluded = set()
            history = self.activity.get('history', {})
            recent = sorted(history, key=lambda k: str(history[k][2]), reverse=True)
            for rank, key in enumerate(recent):
                if key in self.ids:
                    watched, later, rating = history[key][0], history[key][1], rating_of(history[key])
                    if rating:
                        # Said outright, so it fades slowly.
                        prefs[key] = RATINGS[rating] / (1 + rank / 200)
                    elif rank < 200:
                        # Begun and dropped early counts a little against its kind.
                        prefs[key] = -.15 if 0 < watched < .2 else (max(0, min(watched, 1)) + .4 * later) / (1 + rank / 32)
            excluded.update(k for k, v in history.items() if v[0] > 0 or rating_of(v))
            for key, vote in self.activity.get('votes', {}).items():
                excluded.add(key)
                if key in self.ids:
                    if vote == 'no' or not rating_of(history.get(key, [])):
                        prefs[key] = {'play': 1, 'later': .7, 'no': -.7}.get(vote, 0)
            features = Counter()
            positive = [self.years[self.ids[k]] for k, v in prefs.items() if v > 0]
            self.prefers_older = len(positive) >= 8 and all(y < YEAR-7 for y in positive)
            for key, value in prefs.items():
                r = self.rows[self.ids[key]]
                for field in ('genres', 'makers', 'themes', 'tags', 'topics'):
                    for tag in r[field]:
                        features[field, tag] += value
            taste = np.zeros(len(self.rows))
            for feature, weight in sorted(features.items(), key=lambda p: -abs(p[1]))[:250]:
                taste[self.posts[feature]] += weight * (.25 if feature[0] == 'genres' else 1)
            self.taste = (np.tanh(taste / (2 + sum(map(abs, prefs.values())) * .25)), excluded)
        return self.taste

    def likes(self):
        """What they said they liked or loved, newest first. With fewer than three, what they finished as well."""
        history = self.activity.get('history', {})
        refused = {k for k, v in self.activity.get('votes', {}).items() if v == 'no'}
        recent = [k for k in sorted(history, key=lambda k: str(history[k][2]), reverse=True) if k not in refused]
        rated = [(k, rating_of(history[k])) for k in recent if rating_of(history[k])]
        if len(rated) < 3:
            rated += [(k, None) for k in recent if history[k][0] >= .8 and not rating_of(history[k])][:12]
        # shortcut: only the 40 that say most are compared, to answer in time; raise it if old favourites go missing.
        keep = sorted(range(len(rated)), key=lambda i: (-RATINGS.get(rated[i][1], .8), i))[:40]
        return [rated[i] for i in sorted(keep)]

    def similar(self, key):
        """The titles closest to this one, closest first."""
        if key not in self.similar_to:
            i = self.ids.get(key)
            if i is None:
                i = self.outside(key)
                if i is None:
                    return np.zeros(0, 'i')
                self.describe(i)
            scores = self.similarity(i) + .05 * self.fame
            self.similar_to[key] = np.array(top(scores, 300), 'i')
        return self.similar_to[key]

    def leaning(self):
        """How close every title comes to something they like, which one that is, and how many point to it."""
        if self.liking is None:
            likes = self.likes()
            best, total = np.zeros((2, len(self.rows)), 'f4')
            close, closest, support = np.zeros(len(self.rows), 'f4'), np.full(len(self.rows), -1), np.zeros(len(self.rows), 'i')
            for k, (key, rating) in enumerate(likes):
                near = self.similar(key)
                value = (1 - np.arange(len(near), dtype='f4') / 300) * (RATINGS.get(rating, .8) / RATINGS['loved'])
                best[near] = np.maximum(best[near], value)
                # "Because you loved it" is only said of the nearest sixty of a title.
                near60 = near[:60]
                sure = (1 - np.arange(len(near60), dtype='f4') / 100) * RATINGS.get(rating, .8)
                better = sure > close[near60]
                closest[near60[better]] = k
                close[near60[better]] = sure[better]
                total[near] += value
                support[near[:150]] += 1
            # The closest one decides, the others only add: sides of a taste are never averaged into one.
            self.liking = dict(likes=likes, closest=closest, support=support,
                               score=(best + .2 * np.minimum(total - best, 2)), rated=any(r for _, r in likes))
        return self.liking

    def name_of(self, key):
        return self.rows[self.ids[key]]['name'] if key in self.ids else self.outside(key)['name']

    def because(self, j, used=()):
        """"Because you loved Arrival", when that is why. None otherwise."""
        lean = self.leaning()
        if not lean['rated'] or lean['closest'][j] < 0:
            return None
        key, rating = lean['likes'][lean['closest'][j]]
        line = f"Because you {rating or 'watched'} {self.name_of(key)}"
        if len(line.split()) > 9:
            line = f'Because of something you {rating or "watched"}'
        return None if line in used else line

    def worthy(self):
        """Liked by many and seen by enough to be worth putting forward."""
        enough = np.where((self.years >= YEAR - 2) | self.anime, 2000, 8000)
        return (self.ratings >= 6.8) & (self.votes >= enough)

    def foryou(self, args):
        count = max(1, min(60, int(args.get('count', 20))))
        lean = self.leaning()
        likes, support = lean['likes'], lean['support']
        few = sum(bool(r) for _, r in likes) < 3
        ok = self.allowed(args) & self.worthy()
        lists = [[int(j) for j in self.similar(key) if ok[j]] for key, _ in likes]

        taken = []
        def free(j):
            # One of a series of films is enough.
            return j not in taken and not any(self.same_series(j, k) for k in taken)
        def take(j):
            taken.append(j)

        # Each liked title gets its turn, a loved one twice, so that every side of the taste is there.
        turns = [k for k, (_, r) in enumerate(likes) if r == 'loved'] + list(range(len(likes)))
        genres = Counter(g for key, _ in likes if key in self.ids for g in self.rows[self.ids[key]]['genres'])
        def surprising(j):
            return 1 - max((genres[g] for g in self.rows[j]['genres'] if g != 'Drama'), default=0) / max(1, len(likes))
        why = {}
        turn = idle = 0
        while likes and len(taken) < count and idle <= len(turns):
            if len(taken) % 5 == 4:
                # A fifth is something they would not expect, which several of their likes point to.
                pool = [int(j) for j in np.flatnonzero(ok & (support >= 3)) if free(int(j)) and surprising(int(j)) > .6]
                if pool:
                    j = max(pool, key=lambda j: surprising(j) + .25 * min(support[j], 5) + .4 * self.quality[j])
                    take(j)
                    why[j] = 'Several of your favourites point here'
                    continue
            k = turns[turn % len(turns)]
            turn += 1
            pool = [j for j in lists[k][:60] if free(j)]
            if not pool:
                idle += 1
                continue
            idle = 0
            place = {j: n for n, j in enumerate(lists[k])}
            take(max(pool, key=lambda j: -place[j] / 40 + .6 * min(support[j], 5) + .5 * self.quality[j]))

        # Groups: the likes that say most (loved first), unlike each other, shown newest first.
        order = sorted(range(len(likes)), key=lambda k: (-RATINGS.get(likes[k][1], .8), k))
        chosen = []
        for k in order:
            if len(chosen) < 5 and len(lists[k]) >= 6 and all(len(set(lists[k][:40]) & set(lists[c][:40])) < 14 for c in chosen):
                chosen.append(k)
        groups, shown = [], set()
        for k in sorted(chosen):
            key, rating = likes[k]
            members = []
            for j in lists[k]:
                if not any(self.same_series(j, other) for other in shown.union(members)):
                    members.append(j)
                    if len(members) == 6:
                        break
            shown.update(members)
            centre = self.ids[key] if key in self.ids else self.outside(key)
            line = f"You {rating} it" if rating else 'You watched it'
            full = f"Because you {rating or 'watched'} {self.name_of(key)}"
            groups.append(dict(because=self.card(centre, why=line), rating=rating,
                               titles=[self.card(j, why=full) for j in members]))

        used = Counter()
        cards = []
        for j in taken:
            line = why.get(j) or self.because(j)
            if not line:
                line = self.own(j, set(used))
            cards.append(self.card(j, why=line))
            used[line] += 1
        return dict(groups=groups, titles=cards, **({'few': True} if few else {}))

    def filters(self, args):
        """The filters that the find routes share. Only the ones that were given."""
        f = {}
        kinds = {'film' if k == 'movie' else k for k in str(args.get('kind') or '').split(',')} & {'film', 'series', 'anime'}
        if kinds:
            f['kind'] = kinds
        for item in str(args.get('genre') or '').split(','):
            name = fold(item.lstrip(' -'))
            if name:
                f.setdefault('out' if item.strip().startswith('-') else 'genre', []).append(self.genres.get(name, item.strip(' -')))
        for key in ('from', 'to'):
            if args.get(key):
                f[key] = int(args[key])
        if args.get('length'):
            f['length'] = tuple(map(int, str(args['length']).split('-', 1)))
            if len(f['length']) != 2:
                raise ValueError()
        if args.get('rating'):
            f['rating'] = float(args['rating'])
        if args.get('lang'):
            f['lang'] = [c for c in str(args['lang']).lower().split(',') if c]
        return f

    def spoken(self, code):
        if code not in self.tongues:
            found = self.db.execute('SELECT tt FROM language WHERE code=?', (code,)) if self.db else ()
            self.tongues[code] = np.isin(self.numbers, [tt for (tt,) in found]) if self.db else np.zeros(len(self.rows), bool)
        return self.tongues[code]

    def fits(self, f):
        """Which of the main list the filters let through."""
        mask = np.ones(len(self.rows), bool)
        if 'kind' in f:
            mask &= np.logical_or.reduce([self.kind(k) for k in f['kind']])
        if 'genre' in f:
            mask &= np.logical_or.reduce([self.genre(g) for g in f['genre']])
        for g in f.get('out', []):
            mask &= ~self.genre(g)
        if 'from' in f:
            mask &= self.years >= f['from']
        if 'to' in f:
            mask &= self.years <= f['to']
        if 'length' in f:
            mask &= (self.minutes > 0) & (self.minutes >= f['length'][0]) & (self.minutes <= f['length'][1])
        if 'rating' in f:
            mask &= self.ratings >= f['rating']
        if 'lang' in f:
            mask &= np.logical_or.reduce([self.spoken(c) for c in f['lang']] or [np.zeros(len(mask), bool)])
        return mask

    def clauses(self, f):
        """The same filters for the light list."""
        found = []
        series = "kind IN ('tvSeries','tvMiniSeries')"
        if 'kind' in f:
            # The light list cannot tell anime from other animation.
            either = [{'film': 'NOT ' + series, 'series': series, 'anime': '0'}[k] for k in f['kind']]
            found.append(('(' + ' OR '.join(either) + ')', []))
        if 'genre' in f:
            found.append(('(' + ' OR '.join(['instr(genres, ?) > 0'] * len(f['genre'])) + ')', f['genre']))
        found += [('instr(genres, ?) = 0', [g]) for g in f.get('out', [])]
        if 'from' in f:
            found.append(('year >= ?', [f['from']]))
        if 'to' in f:
            found.append(('year > 0 AND year <= ?', [f['to']]))
        if 'length' in f:
            found.append(('minutes > 0 AND minutes BETWEEN ? AND ?', list(f['length'])))
        if 'rating' in f:
            found.append(('rating >= ?', [f['rating']]))
        if 'lang' in f:
            marks = ','.join('?' * len(f['lang']))
            found.append((f'tt IN (SELECT tt FROM language WHERE code IN ({marks}))', f['lang']))
        return found

    def banned(self, args):
        _, avoid = self.personal()
        if args.get('seen') == 'yes':
            votes = self.activity.get('votes', {})
            watched = {k for k, v in self.activity.get('history', {}).items() if v[0] > 0 or rating_of(v)}
            avoid = avoid - {k for k in watched.union(k for k, v in votes.items() if v == 'play') if votes.get(k) != 'no'}
        return avoid.union(*(str(args.get(key) or '').split(',') for key in ('not', 'more')))

    def home(self, code, j):
        """2: made in that language. 1: no language on record. 0: in another one, so a co-production."""
        if self.db is None:
            return 0
        if 'any' not in self.tongues:
            self.tongues['any'] = np.isin(self.numbers, [tt for (tt,) in self.db.execute('SELECT tt FROM language')])
        if isinstance(j, dict):
            found = {c for (c,) in self.db.execute('SELECT code FROM language WHERE tt=?', (int(j['id'][2:]),))}
            return 2 if code in found else 0 if found else 1
        return 2 if self.spoken(code)[j] else 0 if self.tongues['any'][j] else 1

    def light(self, clauses, args, limit, home=None):
        """Titles outside the main list that satisfy every clause, best known first."""
        if self.db is None:
            return []
        sql = ' AND '.join(c for c, _ in clauses) or '1'
        values = [v for _, vs in clauses for v in vs]
        avoid, found = self.banned(args), []
        order = 'n'
        if home:
            order = ('tt IN (SELECT tt FROM language WHERE code=?) DESC, '
                     'EXISTS (SELECT 1 FROM language WHERE language.tt=titles.tt), n')
            values = [*values, home]
        for rec in self.db.execute(f'SELECT * FROM titles WHERE {sql} ORDER BY {order}', values):
            key = f'tt{rec[1]:07d}'
            if key not in self.ids and key not in avoid:
                found.append(self.listed(rec))
                if len(found) == limit:
                    break
        return found

    def worth(self):
        """What the light list may fill up with when nobody named it: seen by a few hundred, and liked."""
        return [('n <= ?', [self.known]), ('rating >= 6', [])]

    def choices(self, args):
        """/filters: what can be picked, and how many titles the picked ones leave."""
        years = self.years[self.years > 0]
        codes = [c for (c,) in self.db.execute('SELECT DISTINCT code FROM language')] if self.db else []
        result = dict(genres=sorted(self.genres.values()), years=[int(years.min()), int(years.max())],
                      languages=sorted((dict(id=c, name=LANGUAGES[c][0]) for c in codes if c in LANGUAGES),
                                       key=lambda x: x['name']))
        f = self.filters(args)
        if f:
            count = int(self.allowed(args, f).sum())
            if count < 40 and self.db:
                # Too few in the main list: add what the light one has, as far as it can be counted in time.
                stop = time.monotonic() + .03
                self.db.set_progress_handler(lambda: time.monotonic() > stop, 1000)
                try:
                    count += len(self.light(self.clauses(f), args, 40 - count))
                except sqlite3.OperationalError:
                    pass
                finally:
                    self.db.set_progress_handler(None, 0)
            result['count'] = count
        return result

    def allowed(self, args, f=None):
        mask = self.fits(self.filters(args) if f is None else f)
        for key in self.banned(args):
            if key in self.ids:
                mask[self.ids[key]] = False
        return mask

    def genre(self, name):
        mask = np.zeros(len(self.rows), bool)
        if ('genres', name) in self.posts:
            mask[self.posts['genres', name]] = True
        return mask

    def kind(self, kind):
        return {'film': ~self.series, 'movie': ~self.series, 'series': self.series,
                'anime': self.anime}.get(kind, np.ones(len(self.rows), bool))

    def search(self, q):
        q = fold(q)
        if not q:
            return []
        found = [(2 * (q in pair) + max(name.startswith(q) for name in pair) + self.base[i], i)
                 for i, pair in enumerate(self.names) if q in pair[0] or q in pair[1]]
        return [i for _, i in sorted(found, reverse=True)[:8]]

    def exact(self, q):
        matches = self.namesakes.get(fold(q), [])
        return max(matches, key=lambda i: self.base[i], default=None)

    def co_likes(self, i):
        if self.table is None or self.counts[i] < 15:
            return np.zeros(len(self.rows))
        users = self.users[self.offsets[i]:self.offsets[i+1]]
        counts = np.zeros(len(self.rows) + 1)
        for start in range(0, len(users), 8000):
            films = self.table[users[start:start+8000]]
            counts += np.bincount(films.ravel(), minlength=len(counts))
        # Cosine with an independence correction and shrinkage for rare pairs.
        shared = counts[1:]
        expected = self.counts * len(users) / len(self.table)
        cosine = (shared - expected) / np.sqrt((len(users) + 30) * (self.counts + 30))
        cosine[i] = 0
        return (cosine / max(.12, cosine.max())).clip(0, 1)

    def similarity(self, i, stories=True):
        row = self.row(i)
        place = None if isinstance(i, dict) else i
        root = family(row['name'])
        series = row['type'] == 'series'
        n = len(self.rows)
        genres, themes, tags, cast, makers, words = np.zeros((6, n))
        source = place
        family_ids = self.related.get(root, [])
        if not row['tags'] and len(family_ids) > 1:
            relatives = [j for j in family_ids if self.rows[j]['tags'] and set(row['makers']) & set(self.rows[j]['makers'])]
            if relatives:
                source = max(relatives, key=lambda j: self.votes[j])
        other = row if source is None else self.rows[source]
        for field, a in [('genres', genres), ('tags', tags), ('themes', themes), ('cast', cast), ('makers', makers)]:
            keys = set(row[field])
            if field in ('genres', 'tags', 'themes'):
                keys.update(other[field])
            for key in keys:
                group = self.posts.get((field, key))
                if group is None:
                    continue
                weight = min(1.5, math.log((n + 2) / len(group)) / 3) if field in ('genres', 'tags') else 1
                a[group] += weight
        if stories:
            own_words = set(re.findall(r'[a-z]{5,}', row.get('summary', '').lower())) if place is None else self.words[i]
            for word in own_words:
                group = self.posts.get(('word', word))
                if group is not None:
                    words[group] += min(1, 25 / len(group))
        if not stories:
            themes.fill(0)
        score = (.31 * genres.clip(0, 3) + .22 * np.minimum(themes, 3) +
                 .72 * (1 - np.exp(-tags / 9)) + .12 * np.minimum(cast, 2) +
                 .46 * np.minimum(makers, 1.5) + .12 * np.minimum(words, 2))
        if not row['anime']:
            score -= .23 * (self.genre('Animation') != ('Animation' in row['genres']))
        if 'Comedy' in row['genres'] and 'Drama' not in row['genres']:
            score -= .22 * ~self.genre('Comedy')
        if 'Sci-Fi' in row['genres'] and 'Mystery' in row['genres']:
            score += .21 * (self.genre('Sci-Fi') & self.genre('Mystery'))
        for theme in ('space', 'dystopia', 'time travel', 'workplace', 'mockumentary', 'disappearance'):
            if stories and theme in other['themes']:
                score[self.posts['themes', theme]] += .17
        if series:
            score += .14 * self.series
        score += .15 * (self.series == series) + .13 * (self.anime == row['anime'])
        score += .15 * np.exp(-np.abs(self.years - row['year']) / 13) + .46 * self.base
        if row['anime']:
            score += .35 * self.anime
        if source is not None:
            score += (1.1 if source == place else .85) * self.co_likes(source)
        if len(root) >= 3:
            score[family_ids] += .35
        for key, rating in row.get('recs', {}).items():
            if key in self.ids:
                score[self.ids[key]] += .8 + .18 * math.log1p(rating)
        if place is not None:
            score[place] = -np.inf
        if stories:
            # Keep the strongest collaborative and credit matches when a long list of topics competes with them.
            anchors = top(score, 4)
            affinity = np.zeros(n)
            for topic in row['topics'] + row['inferred']:
                confidence = .55 if topic in row['inferred'] else 1
                w = self.weight(topic) * confidence
                for field, gain in [('topics', w), ('inferred', w * .55)]:
                    group = self.posts.get((field, topic))
                    if group is not None:
                        affinity[group] += gain
            # Normalize for dense pages. One incidental subject should never swamp the films people liked together.
            strength = .26 if row['anime'] else .92 if row['type'] == 'series' or row['year'] >= 2023 else .50
            overlap = 3 * affinity / (math.sqrt(min(10, max(3, len(row['topics'])))) * self.breadth)
            score += strength * np.minimum(overlap, 1.2)
            # Distinctive story devices matter more in sci-fi than a shared family or crime subplot.
            if 'Sci-Fi' in row['genres'] or 'Sci-Fi' in other['genres']:
                devices = np.zeros(n)
                for topic in ('time travel', 'time loops', 'parallel worlds', 'space adventures',
                              'artificial intelligence', 'virtual reality', 'aliens'):
                    if topic in row['topics']:
                        devices[self.posts['topics', topic]] += .32
                score += np.minimum(devices, .36) * self.genre('Sci-Fi')
            if 'superheroes' not in row['topics'] and ('topics', 'superheroes') in self.posts:
                score[self.posts['topics', 'superheroes']] -= .23
            score[anchors] += .32
        return score


    def weight(self, topic):
        count = len(self.posts.get(('topics', topic), [])) + len(self.posts.get(('inferred', topic), []))
        weight = min(.9, max(.18, math.log((len(self.rows) + 1) / count) / 8))
        if topic in ('time travel', 'time loops', 'parallel worlds', 'space adventures', 'missing people',
                     'mockumentaries', 'life at work', 'small towns', 'superheroes', 'cooking'):
            weight *= 1.55
        return weight

    def connections(self, j, i, omit=None):
        r, seed = self.rows[j], self.row(i)
        common = set(seed['topics']).intersection(r['topics'])
        common.discard(omit)
        genres = [g for g in seed['genres'] if g in r['genres']]
        clues = common.union(genres)
        if seed['anime'] and r['anime']:
            clues.update(set(seed['tags']).intersection(r['tags']) - {omit})
        if seed['makers'] and r['makers'] and seed['makers'][0] == r['makers'][0]:
            yield 'Both made by ' + r['makers'][0]
        if seed['anime'] and r['anime']:
            yield from lines_for(SHARED_DETAILS, clues)
        for p in seed['cast']:
            if p in r['cast']:
                yield 'Both feature ' + p
        for p in seed['makers']:
            if p in r['makers']:
                yield p + ' worked on both'
        if min(seed['moods'][3], self.moods[j, 3]) >= .65 and max(seed['moods'][3], self.moods[j, 3]) >= .9 and 'Adventure' in genres:
            if 'space adventures' in common:
                yield 'Whole worlds imagined in breathtaking detail'
                yield 'Another universe worth getting lost in'
            if not common:
                yield 'Just as sweeping and beautiful to watch'
        if not (seed['anime'] and r['anime']):
            yield from lines_for(SHARED_DETAILS, clues)
        for t in sorted(common, key=lambda x: (-self.weight(x), x)):
            if t in SUBJECTS:
                yield 'Both explore ' + SUBJECTS[t]
        if r['id'] in seed.get('recs', {}):
            yield 'Fans on AniList recommend this one too'
        for mood, phrase in enumerate(('Both keep you on edge', 'More of that offbeat humor',
                                       'Both get pretty strange', 'Just as striking to look at',
                                       'Another one that might make you cry', 'Just as easy to watch')):
            if min(seed['moods'][mood], self.moods[j, mood]) >= .76:
                yield phrase
        for g in genres:
            if g in GENRE_NOUN:
                yield 'Another ' + GENRE_NOUN[g] + ' worth trying'

    def reason(self, j, i=None, omit=None, used=None):
        r = self.rows[j]
        if i is not None:
            options = [line for line in self.connections(j, i, omit) if len(line.split()) <= 9]
            if options:
                return next((line for line in options if not used or line not in used), options[0])
        other = [t for t in r['topics'] if t != omit and (t in SUBJECTS or t in TOPIC_LABEL)]
        if i is not None and other:
            return topic_label(max(other, key=self.weight))
        return self.own(j, used or set())

    def feels(self, j):
        """The title's own moods, strongest first. Only those it clearly has."""
        genres = self.row(j)['genres']
        found = dict(zip(MOODS, map(float, self.row(j)['moods'])))
        if 'Comedy' in genres:
            found['funny'] += .24
        else:
            del found['funny']
        if found['sad'] >= .6 or {'Horror', 'Thriller', 'War', 'Crime'}.intersection(genres):
            del found['easy']
        found['beautiful'] -= .1   # nearly every classic scores high here, so it says the least
        return sorted((m for m in found if found[m] >= .65), key=lambda m: -found[m])

    def subjects(self, j, mood=None):
        found = []
        for t in self.rows[j]['topics']:
            if t not in SUBJECTS or (mood == 'gripping' and t in GENTLE):
                continue
            if mood and t in GRIM and mood not in ('gripping', 'strange') \
                    and not (mood == 'sad' and ('War' in t or t in ('war', 'missing people'))):
                continue
            found.append(t)
        return sorted(found, key=lambda t: (-self.weight(t), t))

    def genre_noun(self, j):
        genre = next((GENRE_NOUN[g] for g in self.rows[j]['genres'] if g in GENRE_NOUN), 'story')
        return 'action series' if genre == 'action movie' and self.series[j] else genre

    def told(self, j, mood=None):
        """Themes that the title's own story or viewers' tags also mention; a lone database entry can be a side detail."""
        r = self.rows[j]
        text = ' '.join([r.get('summary', ''), *r['tags']]).lower()
        return sorted((t for t in self.subjects(j, mood) if t.lower().rstrip('s') in text), key=lambda t: t in SIDE)

    def plain(self, j, used):
        r = self.rows[j]
        genre = self.genre_noun(j)
        # Anime casts are voices, which few know by name.
        people = [f'with {n}' for n in ([] if r['anime'] else r['cast'][:2])] + [f'by {n}' for n in r['makers'][:1]]
        lines = [f'A {genre} about {SUBJECTS[t]}' for t in self.told(j)] + [f'A {genre} {who}' for who in people]
        lines = [re.sub(r'^A (?=[aeiou])', 'An ', line) for line in lines if len(line.split()) <= 9]
        return next((line for line in lines if line not in used),
                    f"{r['rating']:.1f} on IMDb from {r['votes']:,} votes")

    def own(self, j, used, mood=None):
        """For the map, the wall and zapping: the title's own feel and its most telling theme."""
        mood = mood or next(iter(self.feels(j)), None)
        if not mood:
            return self.plain(j, used)
        maker = self.maker_line(j, used)
        if maker:
            return maker
        r = self.rows[j]
        genre = self.genre_noun(j)
        adjective = '' if mood == 'funny' and genre == 'comedy' else ADJECTIVES[mood] + ' '
        lines = list(lines_for(MOOD_DETAILS[mood], set(r['topics'] + r['genres'] + r['tags'])))
        lines += [f'A {adjective}{genre} about {SUBJECTS[t]}' for t in self.told(j, mood)]
        lines += [MOOD_GENRE[mood][(j + k) % 3].format(genre) for k in range(3)]
        lines = [re.sub(r'^A (?=[aeiou])', 'An ', line) for line in lines if len(line.split()) <= 9]
        return next((line for line in lines if line not in used), None) or self.plain(j, used)

    def wall_reason(self, j, moods, topics, seed, used):
        """What the sentence asked for comes first, as far as it is true of this title."""
        feels = self.feels(j)
        asked = [m for m in moods if self.moods[j, list(MOODS).index(m)] >= .6]
        about = [t for t in topics if t in self.rows[j]['topics'] and t in SUBJECTS]
        lines = []
        if seed is not None:
            name = self.row(seed)['name']
            shared = asked or [m for m in feels if m in self.feels(seed)]
            themes = about + [t for t in self.subjects(j) if t in self.row(seed)['topics']]
            words = [ADJECTIVES[m] for m in shared[:2]]
            for theme in themes[:2]:
                lines.append(f'{words[0]}, with {SUBJECTS[theme]}, like {name}' if words
                             else f'{SUBJECTS[theme]}, like {name}')
            if words:
                lines += [' and '.join(words) + ', like ' + name, words[0] + ', like ' + name]
        elif about:
            lines += [f'{ADJECTIVES[m]}, about {SUBJECTS[about[0]]}' for m in asked or feels[:1]]
        for line in lines:
            line = line[:1].upper() + line[1:]
            if len(line.split()) <= 9 and line not in used:
                return line
        if seed is not None:
            line = next((x for x in self.connections(j, seed)
                         if len(x.split()) <= 9 and x not in used and not x.startswith('Another ')), None)
            if line:
                return line
        return self.own(j, used, asked[0] if asked else None)

    def maker_line(self, j, used):
        history = self.activity.get('history', {})
        for key in sorted(history, key=lambda k: str(history[k][2]), reverse=True)[:100]:
            if key not in self.ids or history[key][0] < .8 or self.activity.get('votes', {}).get(key) == 'no':
                continue
            watched = self.rows[self.ids[key]]
            for person in self.rows[j]['makers']:
                if person in watched['makers']:
                    line = f"{person} also worked on {watched['name']}"
                    if (len(line.split()) <= 9 and line not in used
                            and not any(' also worked on ' in previous for previous in used)):
                        return line

    def tonight_reason(self, j, mood, slot, used):
        r = self.rows[j]
        maker = self.maker_line(j, used)
        if maker:
            return maker
        clues = set(r['topics'] + r['genres'] + r['tags'])
        for line in lines_for(MOOD_DETAILS[mood], clues):
            if line not in used:
                return line
        subjects = self.subjects(j, mood)
        genre = self.genre_noun(j)
        for offset in range(3):
            idx = (slot + offset) % 3
            for t in subjects:
                subject = SUBJECTS[t]
                template = MOOD_LINES[mood][idx]
                if template.startswith('{}'):
                    subject = subject[:1].upper() + subject[1:]
                line = template.format(subject)
                if len(line.split()) <= 9 and line not in used:
                    return line
            line = MOOD_GENRE[mood][idx].format(genre)
            line = re.sub(r'^A (?=[aeiou])', 'An ', line)
            if line not in used:
                return line
        return self.plain(j, used)


    def card(self, j, seed=None, why=None, **extra):
        r = self.row(j)
        if isinstance(j, dict):
            why = why or self.facts(r)
        key = r['id']
        card = {k: r[k] for k in ('id', 'type', 'anime', 'name', 'year', 'rating', 'votes', 'minutes', 'genres')}
        cast = 'With ' + ', '.join(r['cast'][:3]) if r['cast'] else ''
        card.update(text=r.get('summary') or cast, seasons=None, trailer=None, why=why or self.reason(j, seed),
                    **extra, **image_urls(key))
        card.update(self.cache.get(key, {}))
        return card

    def details(self, j):
        r = self.row(j)
        key = r['id']
        try:
            url = f"https://v3-cinemeta.strem.io/meta/{r['type']}/{key}.json"
            with request(url, timeout=6) as res:
                m = json.load(res)['meta']
            trailer = next((t['source'] for t in m.get('trailers') or [] if t.get('type') == 'Trailer'
                            and re.fullmatch(r'[\w-]{11}', t.get('source') or '', re.ASCII)), None)
            if not trailer:
                trailer = next((t['ytId'] for t in m.get('trailerStreams') or []
                                if re.fullmatch(r'[\w-]{11}', t.get('ytId') or '', re.ASCII)), None)
            meta = dict(trailer=trailer, seasons=len({v.get('season') for v in m.get('videos') or [] if v.get('season')}) or None)
            if m.get('description'):
                meta['text'] = m['description'][:1500]
            with self.lock:
                self.cache[key] = meta
                if not trailer:
                    self.no_trailer.add(key)
                if len(self.cache) > 10000:
                    self.cache.pop(next(iter(self.cache)))
                if self.folder:
                    save(self.folder / 'cards.json', self.cache)
        except (OSError, KeyError, ValueError, TypeError):
            pass
        finally:
            with self.lock:
                self.pending.pop(key, None)

    def hydrate(self, cards, priority=False):
        if not self.online:
            return
        pool = self.channels if priority else self.fetchers
        jobs = []
        with self.lock:
            for card in cards:
                key = card['id']
                missing = not card.get('trailer') and key not in self.no_trailer
                if missing and key not in self.pending and (priority or len(self.pending) < 80):
                    self.pending[key] = pool.submit(self.details, self.ids[key] if key in self.ids else card)
                if key in self.pending:
                    jobs.append(self.pending[key])
        if jobs:
            wait(jobs, timeout=.94)
        with self.lock:
            for card in cards:
                card.update(self.cache.get(card['id'], {}))

    def near(self, args):
        i = self.ids.get(args['id'])
        if i is None:
            i = self.outside(args['id'])
            if i is None:
                raise KeyError()
            self.describe(i)
        seed = self.row(i)
        known = min(1., max(0., float(args.get('known', .25))))
        scores = self.similarity(i)
        scores += (.28 - known * .93) * self.fame + .18 * known * self.quality
        if known > .5:
            scores -= (known - .5) * 1.1 * (self.votes > 80000)
        else:
            scores -= (.5 - known) * .52 * (self.votes < 6000)
        thin = isinstance(i, dict) and self.thin(i)
        if thin:
            # Nothing to compare but the genre and the year, and the group says so.
            shared = sum((self.genre(g) for g in seed['genres']), np.zeros(len(self.rows)))
            near_in_time = np.exp(-np.abs(self.years - seed['year']) / 8) if seed['year'] else 0
            scores = shared + near_in_time + .6 * self.base + .3 * (self.series == (seed['type'] == 'series'))
            if seed['genres']:
                scores[shared == 0] = -np.inf
        scores[~self.allowed(args)] = -np.inf
        chosen, roots, makers = [], Counter(), Counter()
        pool = top(scores, 100)
        while pool and len(chosen) < 14:
            def variety(j):
                same = max((makers[p] for p in self.rows[j]['makers']), default=0)
                return scores[j] - .19 * max(0, same - 1) - .42 * roots[self.roots[j]]
            j = max(pool, key=variety)
            pool.remove(j)
            if roots[self.roots[j]] >= 2 and len(pool) >= 14 - len(chosen):
                continue
            scores[j] = variety(j)
            roots[self.roots[j]] += 1
            makers.update(self.rows[j]['makers'])
            chosen.append(j)
        groups = []
        if chosen:
            # Give a topic its own branch only if every card in that branch shares it.
            available = {}
            for topic in seed['topics']:
                if topic not in SUBJECTS and topic not in TOPIC_LABEL:
                    continue
                available[topic] = [j for j in chosen if topic in self.rows[j]['topics']]
            remaining = list(chosen)
            used = set()
            def branch(label, members, omit=None):
                if members:
                    cards = []
                    for j in members:
                        why = self.reason(j, i, omit, used)
                        used.add(why)
                        near = round(float(np.clip(scores[j] / max(.01, scores[chosen[0]]), 0, 1)), 4)
                        cards.append(self.card(j, i, why, near=near))
                    groups.append(dict(name=label, titles=cards))
                    remaining[:] = [j for j in remaining if j not in members]
            while available and len(groups) < 3 and len(remaining) >= 4:
                def strength(topic):
                    return self.weight(topic) * sum(1 / (1 + chosen.index(j)/8)
                                                    for j in available[topic] if j in remaining)
                topic = max(available, key=strength)
                members = [j for j in available.pop(topic) if j in remaining]
                if len(members) >= 2 and len(topic_label(topic)) <= 32:
                    label = topic_label(topic)
                    branch(label, members[:min(6, len(remaining)-2)], topic)
            if thin:
                branch('Same genre and time' if seed['genres'] else 'From around the same time', remaining[:])
            if not thin and len(groups) < 2:
                people = set(seed['makers'] + seed['cast'])
                familiar = [j for j in remaining if people.intersection(self.rows[j]['makers'] + self.rows[j]['cast'])]
                if len(familiar) >= 2:
                    branch('Familiar faces and makers', familiar[:5])
            if not groups and remaining:
                branch('Closest matches', remaining[:4])
            if remaining and len(groups) < 2:
                branch('Along the same lines', remaining[:max(1, len(remaining)//2)])
            branch('More like this', remaining[:])
        return dict(center=self.card(i), groups=groups)

    def mood(self, name):
        scores = self.moods[:, list(MOODS).index(name)].copy()
        if name == 'funny':
            scores += .24 * self.genre('Comedy')
        if name == 'easy':
            scores -= .6 * (self.genre('Horror') | self.genre('Thriller') | self.genre('War') | self.genre('Crime'))
            scores -= .4 * self.moods[:, 4]
            scores += .15 * (self.genre('Family') | self.genre('Comedy'))
        if name == 'sad':
            scores += .13 * self.genre('Drama')
        if name == 'gripping':
            scores += .12 * (self.genre('Thriller') | self.genre('Mystery'))
        return scores

    def tonight(self, args):
        f = self.filters(args)
        if 'minutes' in args:
            f.pop('length', None)
        mask = self.allowed(args, f)
        limit = int(args.get('minutes', f.get('length', (0, 120))[1]))
        mask &= (self.minutes > 0) & (self.minutes <= limit)
        mood = args.get('mood', 'gripping')
        scores = self.mood(mood) + .38 * self.base + .22 * self.personal()[0] + .35 * self.leaning()['score']
        company = args.get('with')
        if company == 'family':
            mask &= self.genre('Family') & ~self.genre('Horror')
        elif company == 'two':
            scores += .17 * self.genre('Romance') + .06 * self.genre('Mystery')
        elif company == 'friends':
            scores += .15 * (self.genre('Comedy') | self.genre('Action') | self.genre('Horror'))
        key = '|'.join(str(args.get(k, ''))[:40] for k in ('kind', 'mood', 'minutes', 'with'))
        today = date.today().toordinal()
        evening = self.evenings.get(key, {})
        if evening.get('day') != today:
            evening = dict(day=today, previous=evening.get('shown', []), shown=[])
        avoid = [self.ids[k] for k in evening['previous'] if k in self.ids]
        scores[avoid] -= 2
        scores += self.rng.uniform(0, .075, len(scores))
        scores[~mask] = -np.inf
        picks = []
        for k in range(3):
            adjusted = scores.copy()
            if k == 2:
                adjusted += .14 * (self.fame < .58) + .09 * (self.years >= YEAR-2)
                if not self.prefers_older and not any(t['year'] >= YEAR-7 for t in picks) and np.any(mask & (self.years >= YEAR-7) & np.isfinite(scores)):
                    adjusted[self.years < YEAR-7] = -np.inf
            j = int(np.argmax(adjusted))
            if not np.isfinite(adjusted[j]):
                break
            r = self.rows[j]
            used = {t['why'] for t in picks}
            why = self.because(j, used) or self.tonight_reason(j, mood, k, used)
            picks.append(self.card(j, why=why))
            scores[self.related[self.roots[j]]] = -np.inf
            scores -= .055 * (self.series == self.series[j]) + .045 * (np.abs(self.years-self.years[j]) < 8)
            for g in r['genres']:
                scores[self.posts['genres', g]] -= .035
            for maker in r['makers']:
                scores[self.posts['makers', maker]] -= .3
        if len(picks) < 3 and f and self.db:
            more = self.clauses(f) + self.worth() + [('minutes > 0 AND minutes <= ?', [limit])]
            if company == 'family':
                more.append(("instr(genres, 'Family') > 0 AND instr(genres, 'Horror') = 0", []))
            picks += [self.card(r, why=self.facts(r)) for r in self.light(more, args, 3 - len(picks))]
        evening['shown'] = list(dict.fromkeys(evening['shown'] + [t['id'] for t in picks]))[-24:]
        self.evenings[key] = evening
        if self.folder and self.online:
            save(self.folder / 'evenings.json', self.evenings)
        return dict(picks=picks)

    def wall(self, args, sure=False):
        parts, seed, person = [], None, None
        filters, moods, topics = [], [], []
        # The same wishes for the light list. It knows facts only: no likeness, mood or theme.
        wishes, values, factual, origin = [], [], True, ''
        def wish(sql, *params):
            wishes.append(sql)
            values.extend(params)
        mask = self.allowed(args, {})
        said, named_genres, home = set(), [], None
        def require(condition, cost, bonus=None):
            filters.append((len(parts), condition, cost, bonus))
        scores = self.base + .2 * self.personal()[0] + .4 * self.leaning()['score']
        said_text, meanings = args.get('say', ''), []
        if said_text.strip():
            mask &= self.ratings >= 5.8   # whatever is asked for, a bad title is no answer
        # "Y instead of X" and "more X than Y", as far as rules can read them.
        said_text = re.sub(r'(?i)\b(?:instead of|rather than|i stedet for)\b', ', not ', said_text)
        said_text = re.sub(r'(?i)\bmore ([\w-]+) than ([\w-]+)', r'\1', said_text)
        if self.reader():
            wishes_, meanings = self.sentence(said_text)
            said_text = ', '.join(wishes_)
        for kind, m in parse(said_text):
            ok = True
            if kind == 'like':
                factual = False
                found = self.named(m[1])
                if isinstance(found, dict):
                    self.describe(found)
                ok = found is not None
                if ok:
                    seed = found
                    scores += self.similarity(seed) * 2
            elif kind == 'person':
                name = fold(m[2])
                acts = m[1].lower() in ('with', 'starring')
                ok = name in self.people or bool(self.db and self.db.execute(
                    'SELECT 1 FROM people WHERE key=?', (plain_name(name),)).fetchone())
                if ok:
                    wish('tt IN (SELECT tt FROM credits WHERE person IN (SELECT nm FROM people WHERE key=?) AND acts=?)',
                         plain_name(name), int(acts))
                    role = 'cast' if m[1].lower() in ('with', 'starring') else 'makers'
                    accept = np.zeros(len(mask), bool)
                    for j in self.people.get(name, []):
                        if any(fold(p) == name for p in self.rows[j][role]):
                            accept[j] = True
                    require(accept, 10)
                    person = name
            elif kind == 'time':
                s = m[2].lower()
                length = int(s) if s.isdigit() else {'two': 2, 'three': 3}.get(s, 1)
                if m[3].lower()[0] == 'h':
                    length *= 60
                mask &= self.minutes > 0
                if m[1].lower() == 'over':
                    accept = self.minutes > length
                elif m[1].lower() in ('up to', 'at most'):
                    accept = self.minutes <= length
                else:
                    accept = self.minutes < length
                how = {'over': '>', 'up to': '<=', 'at most': '<='}.get(m[1].lower(), '<')
                wish(f'minutes > 0 AND minutes {how} ?', length)
                said.add('length')
                require(accept, 8, -np.abs(self.minutes - length)/12)
            elif kind == 'decade':
                decade = int(m[1])
                if decade < 100:
                    decade += 1900 if decade > YEAR % 100 else 2000
                wish('year >= ? AND year < ?', decade, decade + 10)
                said.update(('from', 'to'))
                require((self.years >= decade) & (self.years < decade + 10), 4,
                        -np.abs(self.years - (decade + 4.5)) / 20)
            elif kind == 'year':
                wish('year = ?', int(m[1]))
                said.update(('from', 'to'))
                require(self.years == int(m[1]), 4, -np.abs(self.years - int(m[1])) / 10)
            elif kind == 'word':
                word = fold(m[2])
                word = ALIASES.get(word, word)
                condition = None
                if word in ('film', 'movie', 'series', 'anime'):
                    condition = self.kind(word)
                    said.add('kind')
                    if word == 'anime':
                        factual = False
                    else:
                        wish(f"kind {'' if word == 'series' else 'NOT '}IN ('tvSeries','tvMiniSeries')")
                elif word in self.genres:
                    condition = self.genre(self.genres[word])
                    wish(f"instr(genres, ?) {'=' if m[1] else '>'} 0", self.genres[word])
                    named_genres.append((self.genres[word], bool(m[1])))
                elif self.db and word in ORIGINS:
                    numbers = [tt for (tt,) in self.db.execute('SELECT tt FROM origin WHERE word=?', (word,))]
                    ok = bool(numbers)
                    if ok:
                        condition = np.isin(self.numbers, numbers)
                        origin = origin if m[1] else word
                        said.add('lang')
                        # "Danish" means made by Danes first, co-productions after the others.
                        if not m[1]:
                            home = next((c for c, names in LANGUAGES.items() if c != 'en' and names[0].lower() == word), None)
                        wish(f"tt {'NOT ' if m[1] else ''}IN (SELECT tt FROM origin WHERE word=?)", word)
                elif word in MOODS:
                    factual = False
                    if not m[1]:
                        moods.append(word)
                    scores += (-1 if m[1] else 1) * self.mood(word)
                elif word in ('recent', 'new', 'latest'):
                    condition = self.years >= YEAR - 2
                    wish(f"{'NOT ' if m[1] else ''}year BETWEEN ? AND ?", YEAR - 2, YEAR)
                    said.update(('from', 'to'))
                elif word in THEMES or ('topics', word) in self.posts:
                    factual = False
                    condition = np.zeros(len(mask), bool)
                    condition[self.posts.get(('themes', word), [])] = True
                    condition[self.posts.get(('topics', TOPIC_ALIASES.get(word, word)), [])] = True
                    if not m[1]:
                        topics.append(TOPIC_ALIASES.get(word, word))
                else:
                    ok = False
                if condition is not None:
                    if m[1]:
                        mask &= ~condition
                    elif word in ('film', 'movie', 'series', 'anime'):
                        require(condition, 6)
                    elif word in ORIGINS:
                        require(condition, 8)
                    else:
                        related = {'thriller':'gripping', 'comedy':'funny', 'horror':'gripping', 'family':'easy'}.get(word)
                        require(condition, 1, self.mood(related) if related else None)
            else:
                ok = False
            parts.append(dict(text=m[0], ok=ok))
        f = {k: v for k, v in self.filters(args).items() if k not in said}
        if named_genres:
            asked = {g for g, no in named_genres if not no}
            refused = {g for g, no in named_genres if no}
            if asked:
                f.pop('genre', None)
            f['genre'] = [g for g in f.get('genre', []) if g not in refused]
            f['out'] = [g for g in f.get('out', []) if g not in asked]
            f = {k: v for k, v in f.items() if k not in ('genre', 'out') or v}
        mask &= self.fits(f)
        strict = self.clauses(f)
        for clause, params in strict:
            wish(clause, *params)
        if args.get('say', '').strip():
            wish('rating >= 5.8 AND votes >= 100')
        fit, reasons = None, []
        if meanings:
            fit, banned, penalty, more_parts, reasons = self.read_meanings(meanings, [g for g, no in named_genres if not no], sure)
            parts += more_parts
            factual = False
            mask &= ~banned
            scores = scores - 1.5 * penalty
            if fit is not None:
                mask &= fit >= .2
                gem = any(label == 'hidden gem' for label, _ in reasons)
                scores = scores + 3 * fit + (1.2 * self.quality - .8 * self.fame if gem else .5 * self.quality + .5 * self.fame)
        if self.model and named_genres and fit is None:
            liked = [{'romance': 'romantic', 'horror': 'scary', 'comedy': 'funny'}.get(fold(g), fold(g))
                     for g, no in named_genres if not no]
            liked = [name for name in liked if any(name == hint for hint, _, _ in HINTS)]
            if liked:
                liking = self.meaning(liked[0])[0]
                scores = scores + 2 * liking
                reasons = [(liked[0], liking)]
        if (self.model or sure) and not any(p['ok'] for p in parts) and (parts or args.get('say', '').strip()):
            # Nothing was understood: never answer with whatever is popular.
            return dict(parts=parts or [dict(text=args['say'][:80], ok=False)], titles=[])
        if home:
            self.home(home, 0)
            scores = scores + np.where(self.spoken(home), 20, np.where(self.tongues['any'], 0, 10))
        # Keep exclusions hard. Prefer relaxing a genre to dropping a person, format or time limit.
        cost = np.zeros(len(mask))
        for _, accept, penalty, _ in filters:
            cost[~accept] += penalty
        cost[~mask | ~np.isfinite(scores)] = np.inf
        # Preserve the order of the best match tier. Fill remaining places in order
        # of increasing filter cost, then by closeness within each tier.
        more = []
        if self.db and factual and wishes and (np.isfinite(cost) & (cost == 0)).sum() < 40:
            more = self.light([(' AND '.join(wishes), values)], args, 40, home)
        # A sentence about likeness or mood cannot be checked there, so only filters bring in light titles for it.
        if not more and strict and np.isfinite(cost).sum() < 40:
            more = self.light(strict + self.worth(), args, 40 - int(np.isfinite(cost).sum()))
        if not np.isfinite(cost).any():
            more_only = [self.card(r, why=self.facts(r, origin), fit=round(1 - .012 * k, 4), loosened=[])
                         for k, r in enumerate(more)]
            return dict(parts=parts, titles=more_only)
        winner = int(np.argmax(np.where(cost == cost.min(), scores, -np.inf)))
        preferred = np.isfinite(cost)
        relaxed = scores.copy()
        for index, accept, _, bonus in filters:
            if accept[winner]:
                preferred &= accept
            else:
                parts[index]['loosened'] = True
                if bonus is not None:
                    scores += bonus * 4
            if bonus is not None:
                relaxed[~accept] += bonus[~accept] * 4
        best = top(np.where(preferred, scores, -np.inf), 40)
        if len(best) < 40:
            rest = np.flatnonzero(~preferred & np.isfinite(cost))
            order = np.lexsort((rest, -relaxed[rest], cost[rest]))
            best.extend(map(int, rest[order[:40-len(best)]]))
        if self.model:
            whole = [j for j in top(np.where(cost == cost.min(), scores, -np.inf), 400) if np.isfinite(cost[j])]
            open_kind = not any(p['text'].split()[-1] in ('film', 'movie', 'series', 'anime', 'documentary') for p in parts if p['ok'])
            opening = self.first_eight(whole, fit, scores, open_kind)
            best = (opening + [j for j in best if j not in opening])[:40]
        if more:
            exact = [j for j in best if cost[j] == 0]
            best = (exact + more + [j for j in best if cost[j] != 0])[:40]
            if not exact:
                for part in parts:
                    part.pop('loosened', None)
        if home:
            # Also across the two lists: a Danish film few have seen goes before a co-production many have.
            whole = [j for j in best if isinstance(j, dict) or cost[j] == 0]
            best = sorted(whole, key=lambda j: -self.home(home, j)) + [j for j in best if not isinstance(j, dict) and cost[j] != 0]
        titles = []
        used = set()
        last_fit = 1.01
        for rank, j in enumerate(best):
            if isinstance(j, dict):
                fit = last_fit = min(last_fit - .001, 1 - .012 * rank)
                titles.append(self.card(j, why=self.facts(j, origin), fit=round(fit, 4), loosened=[]))
                continue
            r = self.rows[j]
            name = next((p for p in r['cast'] + r['makers'] if fold(p) == person), None) if person else None
            if name:
                mood = next(iter(moods or self.feels(j)), None)
                noun = (ADJECTIVES[mood] + ' ' if mood else '') + self.genre_noun(j)
                why = ('With ' if name in r['cast'] else 'Made by ') + name
                why += (', an ' if noun[0] in 'aeiou' else ', a ') + noun
                about = self.told(j, mood)
                if about and len(f'{why} about {SUBJECTS[about[0]]}'.split()) <= 9:
                    why += ' about ' + SUBJECTS[about[0]]
            else:
                fitting = [label for label, score in reasons if score[j] >= .35]
                if fitting:
                    why = ', '.join(fitting)
                    why = why[:1].upper() + why[1:]
                else:
                    why = (seed is None and self.because(j, used)) or self.wall_reason(j, moods, topics, seed, used)
            missed = [parts[index]['text'] for index, accept, _, _ in filters if not accept[j]]
            used.add(why)
            fit = min(last_fit - .001, 1 - .012 * rank - .018 * min(20, cost[j]))
            last_fit = fit
            titles.append(self.card(j, seed, why, fit=round(fit, 4), loosened=missed))
        return dict(parts=parts, titles=titles)


    def zap(self, args):
        count = max(1, min(30, int(args.get('count', 10))))
        # In turn: film, series, anime; and new, liked but less known, well known.
        slots = [((k + k // 3) % 3, k % 3) for k in range(count)]
        with self.lock:
            mask = self.allowed(args)
            scores = self.base + self.personal()[0] + .6 * self.leaning()['score'] + self.rng.uniform(0, .5, len(mask))
            scores[~mask] = -np.inf
            recent = self.years >= YEAR - 3
            ages = (recent, ~recent & (self.votes < 80000) & (self.quality > .1), ~recent & (self.votes >= 150000))
            kinds = (~self.series & ~self.anime, self.series & ~self.anime, self.anime)
            ready = np.zeros(len(mask), bool)
            ready[[self.ids[k] for k, item in self.cache.items() if item.get('trailer') and k in self.ids]] = True
            jobs, spare_ = [], []
            f = self.filters(args)
            if f and self.db and mask.sum() < count:
                spare_ = self.light(self.clauses(f) + self.worth(), args, count - int(mask.sum()))
                if self.online:
                    for r in spare_:
                        if r['id'] not in self.cache:
                            if r['id'] not in self.pending:
                                self.pending[r['id']] = self.channels.submit(self.details, r)
                            jobs.append((r, self.pending[r['id']]))
            if self.online:
                # Trailer IDs aren't in the bulk lists. Resolve this channel list on demand.
                for (age, kind), need in Counter(slots).items():
                    group = ages[age] & kinds[kind] & mask
                    need -= int((ready & group).sum())
                    if need > 0:
                        for j in top(np.where(group, scores, -np.inf), need + 40):
                            key = self.rows[j]['id']
                            if key not in self.cache:
                                if key not in self.pending:
                                    self.pending[key] = self.channels.submit(self.details, j)
                                jobs.append((j, self.pending[key]))
                                need -= 1
                                if not need:
                                    break
        if jobs:
            wait([job for j, job in jobs], timeout=5 if (ready & mask).sum() < count / 2 else .15)
        with self.lock:
            for j, job in jobs:
                if isinstance(j, dict):
                    continue
                ready[j] = bool(self.cache.get(self.rows[j]['id'], {}).get('trailer'))
            left = np.where(ready & self.allowed(args), scores, -np.inf)
            cards, used = [], set()
            for age, kind in slots:
                # The wanted kind of title, or else the nearest there is a trailer for.
                for group in (ages[age] & kinds[kind], ages[age], kinds[kind], True):
                    found = top(np.where(group, left, -np.inf), 1)
                    if found:
                        break
                if not found:
                    break
                j = found[0]
                left[j] = -np.inf
                why = self.because(j, used) or self.own(j, used)
                used.add(why)
                cards.append(self.card(j, why=why))
            cards += [self.card(r) for r in spare_ if self.cache.get(r['id'], {}).get('trailer')]
            return dict(titles=cards[:count])

    def answer(self, route, args):
        if route == 'zap':
            return self.zap(args)
        if route == 'rest':
            return self.rest()
        if route == 'wall' and args.get('more'):
            return self.wall_more(args)
        if route == 'wall' and self.friend:
            result = self.wall_answer(args)
            # The first answer is not held back for trailers, and a finished one has them already.
            if result.get('simple') or not str(args.get('say') or '').strip():
                self.hydrate(result['titles'])
            return result
        if route in ('near', 'wall') and self.db and self.online:
            # Ask the net about a title outside the main list before taking the lock.
            with self.lock:
                if route == 'near':
                    asked = [None if args['id'] in self.ids else self.outside(args['id'])]
                else:
                    asked = [self.named(m[1]) for kind, m in parse(args.get('say', '')) if kind == 'like']
                for row in asked:
                    if isinstance(row, dict):
                        self.credit(row)
            for row in asked:
                if isinstance(row, dict):
                    self.learn(row)
        with self.lock:
            if route == 'filters':
                return self.choices(args)
            if route in ('history', 'verdict'):
                return self.record(route, args)
            if route == 'search':
                # Whoever types a name wants exactly that one, also when it was seen or refused: marked, not hidden.
                titles = [self.card(j) for j in self.find(args['q'])]
                history, votes = self.activity.get('history', {}), self.activity.get('votes', {})
                for t in titles:
                    was, vote = history.get(t['id']), votes.get(t['id'])
                    if vote == 'play' or was and (was[0] > 0 or rating_of(was)):
                        t['seen'] = True
                    if vote == 'no':
                        t['refused'] = True
                return dict(titles=titles)
            if route == 'near':
                result = self.near(args)
                cards = [result['center']] + [t for g in result['groups'] for t in g['titles']]
            elif route == 'tonight':
                result = self.tonight(args)
                cards = result['picks']
            elif route == 'wall':
                result = self.wall(args)
                cards = result['titles']
            elif route == 'foryou':
                result = self.foryou(args)
                cards = result['titles'] + [t for g in result['groups'] for t in [g['because'], *g['titles']]]
            else:
                raise KeyError()
        self.hydrate(cards, route == 'tonight')
        return result


def words_missing():
    return (DATA / 'model' / 'model.onnx').exists() and not (DATA / 'model' / 'terms.npz').exists()


def load_engine(online=False):
    adopt()
    rows = json.loads((DATA / 'index.json').read_bytes())
    attach_themes(rows)
    engine = Engine(rows, DATA, online)
    if online:
        engine.friend = Ollama()
        engine.google = Google((Path(os.environ.get('LOCALAPPDATA', '')) / 'StremioCustom' if WINDOWS else ROOT) / 'gemini.key')
    return engine


if __name__ == '__main__' and ('--build' in sys.argv or '--rebuild' in sys.argv):
    adopt()
    if '--rebuild' in sys.argv or not (DATA / 'index.json').exists():
        build(lambda p, text: print(p, text, flush=True))
        adopt()
    sys.exit()


if __name__ == '__main__' and ('--words' in sys.argv or '--say' in sys.argv):
    sys.stdout.reconfigure(encoding='utf-8')
    adopt()
    if '--words' in sys.argv or words_missing():
        rows = json.loads((DATA / 'index.json').read_bytes())
        attach_themes(rows)
        prepare_words(DATA, rows)
    if '--say' in sys.argv:
        engine = load_engine(True)
        engine.activity = {}   # as for somebody who has watched nothing
        asked = {'say': ' '.join(sys.argv[sys.argv.index('--say') + 1:])}
        if not engine.google.awake() and engine.friend.room() and not engine.friend.loaded():
            engine.friend.warm()
        began = time.monotonic()
        got = engine.answer('wall', asked)
        while not got['ready'] and time.monotonic() - began < 30:
            time.sleep(.1)
            got = engine.answer('wall', asked)
        print(f"({time.monotonic() - began:.1f} s{', simple' if got.get('simple') else ''})")
        print('Understood:', '; '.join(p['text'] if p['ok'] else f"not understood: {p['text']}" for p in got['parts']) or 'nothing')
        for k, t in enumerate(got['titles'][:8], 1):
            kind = 'anime' if t['anime'] else 'series' if t['type'] == 'series' else 'film'
            print(f"{k}. {t['name']} ({t['year']}, {kind}, {t['rating']:.1f}) - {t['why']}")
    sys.exit()


if __name__ == '__main__' and '--refresh' in sys.argv:
    try:
        build(lambda p, text: print(p, text, flush=True), strict=True)
    except Exception as exc:
        # Start clean next time, so that one bad download cannot stop every later try.
        shutil.rmtree(WORK, ignore_errors=True)
        if isinstance(exc, zipfile.BadZipFile):
            shutil.rmtree(DATA / 'movielens', ignore_errors=True)
        raise
    sys.exit()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # URLs contain the capability token.

    def reply(self, status, body=None, origin=None):
        data = json.dumps(body, ensure_ascii=False).encode() if body is not None else b''
        self.send_response(status)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        if origin:
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
            self.send_header('Access-Control-Allow-Private-Network', 'true')
            self.send_header('Vary', 'Origin')
        self.end_headers()
        if data:
            self.wfile.write(data)

    def dispatch(self):
        origin = self.headers.get('Origin')
        server = self.server
        url = urlsplit(self.path)
        prefix, _, route = url.path.rpartition('/')
        # WKWebView loads the page through the local Stremio server.
        local_page = os.environ.get('STREMIO_MAC_RESOURCES') and re.fullmatch(r'http://127\.0\.0\.1:1147[0-5]', origin or '')
        if prefix != '/' + server.token or not (local_page or origin in ('https://web.stremio.com', 'null')):
            return self.reply(403)
        if route not in ('ready', 'tonight', 'near', 'search', 'wall', 'zap', 'foryou', 'filters', 'history', 'verdict', 'rest'):
            return self.reply(404)
        if self.command == 'OPTIONS':
            return self.reply(204, origin=origin)
        if (self.command == 'POST') != (route in ('history', 'verdict', 'rest')):
            return self.reply(405, origin=origin)
        try:
            if route == 'rest':
                self.rfile.read(min(int(self.headers.get('Content-Length') or 0), 1000))
                args = {}
            elif self.command == 'POST':
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 4_000_000:
                    return self.reply(413, origin=origin)
                args = json.loads(self.rfile.read(length))
                if not isinstance(args, dict):
                    raise ValueError()
            else:
                args = dict((k, v[0]) for k, v in parse_qs(url.query, keep_blank_values=True, max_num_fields=20).items())
            server.last = time.monotonic()
            if route == 'ready':
                result = server.progress
            elif server.engine is None:
                return self.reply(503, server.progress, origin)
            else:
                result = server.engine.answer(route, args)
            self.reply(200, result, origin)
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
            self.reply(400, {'error': 'Check the title or filters.'}, origin)
        except (ConnectionError, TimeoutError):
            pass

    do_GET = do_POST = do_OPTIONS = dispatch


class Server(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(('127.0.0.1', 0), Handler)
        self.token = secrets.token_urlsafe(32)
        self.base = 'http://127.0.0.1:%s/%s' % (self.server_port, self.token)
        self.timeout = 1
        self.last = time.monotonic()
        self.closed = threading.Event()
        self.engine = None
        self.child = None
        self.report(0, 'Opening your film list')

    def report(self, part, text):
        self.progress = dict(state='ready' if part == 1 else 'building', part=part, text=text)

    def initialize(self):
        while self.engine is None:
            try:
                adopt()
                if not (DATA / 'index.json').exists():
                    build(self.report)
                self.report(.98, 'Opening your film list')
                self.engine = load_engine(True)
                self.report(1, 'Ready')
            except Exception as exc:
                print('Find:', type(exc).__name__, file=sys.stderr, flush=True)
                self.report(self.progress['part'], 'Could not open the list. Trying again shortly')
                time.sleep(30)
            else:
                if words_missing():
                    # In a process of its own: reading the tokenizer takes memory that should be given back.
                    end_together()
                    subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), '--words'], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, creationflags=HIDDEN)
                self.refresh()

    def refresh(self):
        def age(path):
            return time.time() - path.stat().st_mtime
        tried = DATA / 'tried'
        # A list from before it counted episodes is made anew as well.
        current = (DATA / 'titles.db').exists() and (self.engine is None or self.engine.counted)
        if ((DATA / 'new').exists() or current and age(DATA / 'index.json') < 14 * 86400
                or tried.exists() and age(tried) < 86400):
            return
        tried.touch()
        end_together()
        with (DATA / 'refresh.log').open('w') as log:
            self.child = subprocess.Popen([sys.executable, '-B', str(Path(__file__).resolve()), '--refresh'],
                                          stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                          creationflags=HIDDEN)

    def idle_themes(self):
        # Only the public catalog decides the order. The running index stays immutable.
        pages = wiki_cache('enwiki')
        pages.update({k:v[0] for k, v in wiki_cache('wikidata').items() if v[0]})
        cached = wiki_cache('subjects')
        keys = [r['id'] for r in sorted(self.engine.rows, key=lambda row: -row['votes'])
                if r['id'] not in cached and pages.get(r['id'], True)]
        next_group = next_page = 0

        def quiet():
            while not self.closed.is_set():
                delay = self.last + 10 - time.monotonic()
                if delay <= 0:
                    return
                self.closed.wait(delay)
            raise InterruptedError()

        def page_ready():
            nonlocal next_page
            self.closed.wait(max(0, next_page - time.monotonic()))
            quiet()
            next_page = time.monotonic() + 6.25

        for i in range(0, len(keys), 50):
            try:
                self.closed.wait(max(0, next_group - time.monotonic()))
                quiet()
                next_group = time.monotonic() + 10
                batch = keys[i:i+50]
                missing = [k for k in batch if k not in pages]
                if missing:
                    links = {k:v[0] for k, v in wiki_pages(missing, True, quiet).items()}
                    wiki_cache('enwiki', links)
                    pages.update(links)
                group = [k for k in batch if pages[k]]
                if group:
                    data = categories([pages[k] for k in group], math.inf, page_ready)
                    wiki_cache('subjects', {k:data[pages[k]] for k in group})
            except (OSError, KeyError, ValueError):
                return  # retry missing batches next time the engine starts

    def serve(self, address, idle=1800):
        here = {'base': self.base, 'pid': os.getpid()}
        save(address, here)
        try:
            threading.Thread(target=self.initialize, daemon=True).start()
            started = False
            while time.monotonic() - self.last < idle:
                self.handle_request()
                if not address.exists():   # the player's script deletes it before it starts another one
                    save(address, here)
                    self.last = time.monotonic()
                # Not both at once: the new index asks Wikipedia too.
                if (not started and self.engine and self.engine.online and time.monotonic() - self.last >= 10
                        and (self.child is None or self.child.poll() is not None)):
                    started = True
                    threading.Thread(target=self.idle_themes, daemon=True).start()
        finally:
            self.closed.set()
            if self.engine:
                self.engine.fetchers.shutdown(wait=False, cancel_futures=True)
                self.engine.channels.shutdown(wait=False, cancel_futures=True)
            if address.exists() and json.loads(address.read_bytes()).get('base') == self.base:
                address.unlink()


if __name__ == '__main__':
    DATA.mkdir(parents=True, exist_ok=True)
    lock = (DATA / 'lock').open('a')
    try:
        lock_file(lock)
    except OSError:
        sys.exit()
    for path in DATA.glob('*.tmp'):   # half-written files of one that was stopped
        path.unlink(missing_ok=True)
    with Server() as server:
        server.serve(DATA / 'server.json')
    # A stalled bulk transfer must not keep the app alive after the idle deadline.
    os._exit(0)

