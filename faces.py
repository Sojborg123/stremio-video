"""Which actors are on the screen? Compares the faces in a picture with photos of the actors in this very film or show, on this PC, and with nobody else.
    python faces.py ID FOLDER      ID: the film or show on IMDb, such as tt1160419
Stays and waits for FOLDER/ask.png or .jpg, and answers with FOLDER/answer.json: {"people": [{"name", "role", "imdb", "photo", "sure", "box"}], "cast": [...]}.
For ask-N.png or ask-N.jpg, the answer also has "request": "N". Ends after ten
minutes without a question. The cast, the characters and the photos come from Wikidata and Wikimedia Commons, and what was worked out from them is kept in extra/faces.
Faces that are not in the cast are not kept, and nothing is said about them."""
import json, math, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Lock
from urllib.parse import quote, unquote
HERE = Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE / 'extra/faces/rt')]   # the bundled Python does not look next to the script
import numpy as np
from PIL import Image
from spare import end_together, spare, writing
from titles import Failed, curl

HOME, MONTH = HERE / 'extra/faces', 30 * 86400
# How alike two faces have to be, from -1 to 1, and how much more than the next one in the cast. Measured with four casts: of 72 other photos of them it knew 56 and had none
# wrong, and it took none of 223 strangers for one of them. From 0.30 on it would have known 59, with one wrong and six strangers.
SURE, MARGIN = 0.36, 0.06
QUESTION = '''SELECT ?who (SAMPLE(?n) AS ?name) (SAMPLE(?i) AS ?imdb) (GROUP_CONCAT(DISTINCT ?p; separator="|") AS ?photos) (GROUP_CONCAT(DISTINCT ?r; separator=" / ") AS ?roles) (MIN(?o) AS ?place) WHERE {
 ?film wdt:P345 "%s". ?film p:P161 ?s. ?s ps:P161 ?who. OPTIONAL { ?s pq:P1545 ?o } OPTIONAL { ?who wdt:P18 ?p } OPTIONAL { ?who wdt:P345 ?i } OPTIONAL { ?who rdfs:label ?n. FILTER(LANG(?n) IN ("en", "mul")) }
 OPTIONAL { ?s pq:P453 ?role. ?role rdfs:label ?r. FILTER(LANG(?r) IN ("en", "mul")) } OPTIONAL { ?s pq:P4633 ?r } } GROUP BY ?who LIMIT 150'''
# Where the eyes, the nose and the corners of the mouth have to be for the network
PLACES = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]])


class Fetch:
    """Shares the connection failures between the two people fetching photos for one question."""
    def __init__(self):
        self.failures, self.lock = 0, Lock()

    def __call__(self, url):
        for pause in (0, 2, 5):
            time.sleep(pause)
            with self.lock:
                if self.failures >= 3:
                    return b''
            done = curl(url, '-m', '40', '--connect-timeout', '5', '--speed-limit', '1', '--speed-time', '8',
                        '-w', '%{stderr}%{http_code}', '-A', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) generic-client')
            code = done.stderr[-3:]
            with self.lock:
                if not done.returncode and done.stdout:
                    if self.failures < 3:
                        self.failures = 0
                    return done.stdout
                if code in (b'404', b'410'):
                    return b''
                if done.returncode == 22:   # the server answered, only not with this photo
                    continue
                self.failures += 1
        return b''


def cast(id_, fetch):
    """[{"name", "imdb", "role", "photos": [names of files on Commons]}]"""
    kept = HOME / 'cast' / f'{id_}.json'
    try:
        if time.time() - kept.stat().st_mtime < MONTH:
            people = json.loads(kept.read_text('utf-8'))
            if isinstance(people, list) and all(
                isinstance(p, dict) and all(isinstance(p.get(k), str) for k in ('name', 'imdb', 'role'))
                and isinstance(p.get('photos'), list) and all(isinstance(n, str) for n in p['photos'])
                for p in people
            ):
                return people
    except (OSError, ValueError):
        pass
    out = fetch('https://query.wikidata.org/sparql?format=json&query=' + quote(QUESTION % id_))
    try:
        rows = json.loads(out)['results']['bindings']
    except (ValueError, KeyError, TypeError):
        raise Failed('no answer')
    say = lambda row, key: (row.get(key) or {}).get('value') or ''
    people = [{'name': say(r, 'name'), 'imdb': say(r, 'imdb'), 'role': say(r, 'roles'), 'photos': [unquote(p.rsplit('/', 1)[1]) for p in say(r, 'photos').split('|') if p], 'place': int(say(r, 'place') or 999)} for r in rows if say(r, 'name')]
    people.sort(key=lambda p: (p['place'], not p['role'], p['name']))
    if people:
        try:
            kept.parent.mkdir(parents=True, exist_ok=True)
            with writing(kept) as draft:
                draft.write_text(json.dumps(people), 'utf-8')
        except OSError:
            pass
    return people


def photo(name, width=500):
    return f'https://commons.wikimedia.org/wiki/Special:FilePath/{quote(name)}?width={width}'


class Eyes:
    """Finds faces, and turns each into 512 numbers that are alike for the same person."""

    def __init__(self):
        import onnxruntime as onnx
        how = onnx.SessionOptions()
        how.intra_op_num_threads, how.log_severity_level = 4, 3
        self.find, self.know = (onnx.InferenceSession(str(HOME / f'{name}.onnx'), how, providers=['CPUExecutionProvider']) for name in ('yunet', 'glintr100'))
        self.ask = self.know.get_inputs()[0].name

    def faces(self, picture, longest=1280, sure=0.7):
        """[(how sure, box, the five places)], the largest first. In parts of the picture's own size."""
        by = min(1, longest / max(picture.size))
        small = picture.resize((max(32, round(picture.width * by)), max(32, round(picture.height * by))), Image.Resampling.BILINEAR, reducing_gap=2.0)
        wide, high = (-side % 32 + side for side in small.size)
        x = np.zeros((high, wide, 3), np.float32)
        x[:small.height, :small.width] = np.asarray(small.convert('RGB'))[:, :, ::-1]
        names = [o.name for o in self.find.get_outputs()]
        said, found = dict(zip(names, self.find.run(None, {'input': x.transpose(2, 0, 1)[None]}))), []
        for step in (8, 16, 32):
            score = np.sqrt(np.clip(said[f'cls_{step}'][0, :, 0], 0, 1) * np.clip(said[f'obj_{step}'][0, :, 0], 0, 1))
            for i in np.flatnonzero(score > sure):
                at, box, marks = np.array([i % (wide // step), i // (wide // step)]), said[f'bbox_{step}'][0, i], said[f'kps_{step}'][0, i].reshape(5, 2)
                middle, size = (at + box[:2]) * step, np.exp(box[2:]) * step
                found.append((float(score[i]), np.r_[middle - size / 2, size] / by, (marks + at) * step / by))
        found.sort(key=lambda f: -f[0])
        kept = []
        for f in found:
            if all(overlap(f[1], k[1]) < 0.3 for k in kept):
                kept.append(f)
        return sorted(kept, key=lambda f: -f[1][2] * f[1][3])

    def numbers(self, picture, marks):
        """One face, turned and scaled to where the network expects it, and once more as in a mirror."""
        size = np.sqrt(((marks - marks.mean(0)) ** 2).sum() / ((PLACES - PLACES.mean(0)) ** 2).sum())   # how many times as large it is there
        if size > 1.6:   # made smaller in good quality first
            left, top = np.floor(marks.min(0) - 70 * size).astype(int).tolist()
            right, low = np.ceil(marks.max(0) + 70 * size).astype(int).tolist()
            shape = [max(1, round(side * 1.25 / size)) for side in (right - left, low - top)]
            picture, marks = picture.crop((left, top, right, low)).resize(shape, Image.Resampling.LANCZOS), (marks - [left, top]) * shape / [right - left, low - top]
        return self.turned(picture, marks)

    def turned(self, picture, marks):
        a, b = marks - marks.mean(0), PLACES - PLACES.mean(0)
        cos, sin = (a * b).sum() / (b**2).sum(), (b[:, 0] * a[:, 1] - b[:, 1] * a[:, 0]).sum() / (b**2).sum()   # the way back, which is what Pillow wants
        x0, y0 = marks.mean(0) - [cos * PLACES.mean(0)[0] - sin * PLACES.mean(0)[1], sin * PLACES.mean(0)[0] + cos * PLACES.mean(0)[1]]
        face = np.asarray(picture.convert('RGB').transform((112, 112), Image.Transform.AFFINE, (cos, -sin, x0, sin, cos, y0), Image.Resampling.BICUBIC), np.float32)
        both = np.stack([face, face[:, ::-1]]).transpose(0, 3, 1, 2) / 127.5 - 1
        out = np.concatenate([self.know.run(None, {self.ask: one[None]})[0] for one in both]).sum(0)
        return out / np.linalg.norm(out)


def overlap(a, b):
    wide = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    high = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    both = max(0, wide) * max(0, high)
    return both / (a[2] * a[3] + b[2] * b[3] - both)


def learn(person, eyes, fetch):
    """The numbers of an actor, from the photos that Commons has of them. Kept, because they never change."""
    known = []
    for name in person['photos'][:4]:
        kept = HOME / 'people' / (re.sub(r'[^\w.-]', '_', name)[:150] + '.npy')
        try:
            numbers = np.load(kept)
            if not isinstance(numbers, np.ndarray):
                numbers.close()
                raise ValueError
            if numbers.shape not in ((0,), (512,)) or numbers.dtype.kind != 'f' or not np.isfinite(numbers).all():
                raise ValueError
        except (OSError, ValueError, EOFError):
            data = fetch(photo(name))
            try:
                picture = Image.open(BytesIO(data)).convert('RGB')
            except OSError:
                continue
            faces = eyes.faces(picture, 640)
            numbers = eyes.numbers(picture, faces[0][2]) if faces else np.zeros(0)
            try:
                kept.parent.mkdir(parents=True, exist_ok=True)
                with writing(kept) as draft, draft.open('wb') as file:
                    np.save(file, numbers)
            except OSError:
                pass
        if len(numbers):
            known.append(numbers)
    return known


def who(faces, people):
    """For each face the actor it is, or None. faces: numbers. people: for each actor the numbers of their photos. Nobody is there twice."""
    if not faces or not people:
        return [None] * len(faces)
    alike = np.array([[max((float(f @ k) for k in known), default=-1) for known in people] for f in faces])
    out, free = [None] * len(faces), alike.copy()
    for _ in faces:
        i, j = np.unravel_index(free.argmax(), free.shape)
        if free[i, j] < SURE:
            break
        others = np.delete(alike[i], j)
        if not len(others) or alike[i, j] - others.max() >= MARGIN:
            out[i] = (int(j), float(alike[i, j]))
            free[:, j] = -1
        free[i] = -1
    return out


def question(folder):
    for kind in ('png', 'jpg'):
        file = folder / f'ask.{kind}'
        if file.exists():
            return file
    pending = ((int(tag[1]), file) for file in folder.glob('ask-*.*') if (tag := re.fullmatch(r'ask-(\d+)\.(png|jpg)', file.name)))
    return min(pending, default=(0, None))[1]


def take(asked):
    busy = asked.with_name(f'busy-{os.getpid()}{asked.suffix}')
    asked.replace(busy)
    try:
        with Image.open(busy) as picture:
            return picture.convert('RGB')
    finally:
        busy.unlink(missing_ok=True)


def main(id_, folder):
    spare(HERE)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    people, eyes, known = None, None, None
    last = time.time()
    while time.time() - last < 600:
        asked = question(folder)
        if not asked:
            time.sleep(0.05)
            continue
        last = time.time()
        try:
            picture = take(asked)
        except OSError:   # it is still being written
            time.sleep(0.05)
            continue
        try:
            fetch = Fetch()
            people = people if people is not None else cast(id_, fetch)
            eyes = eyes or Eyes()
            if known is None:
                with ThreadPoolExecutor(2) as pool:
                    known = {i: k for i, k in enumerate(pool.map(lambda p: learn(p, eyes, fetch), people)) if k}
                if fetch.failures >= 3:
                    known = None
                    raise Failed('no answer')
            seen = [f for f in eyes.faces(picture) if f[1][2] > picture.width * 0.018][:10]
            answers = who([eyes.numbers(picture, f[2]) for f in seen], list(known.values()))
            show = lambda p: {'name': p['name'], 'role': p['role'], 'imdb': p['imdb'], 'photo': photo(p['photos'][0], 200) if p['photos'] else None}
            here = [show(people[list(known)[a[0]]]) | {'sure': round(a[1], 2), 'box': [round(float(v), 4) for v in f[1] / np.tile(picture.size, 2)]} for f, a in zip(seen, answers) if a]
            answer = {'people': here, 'faces': len(seen), 'cast': [show(p) for p in people[:40]]}
        except Failed:
            answer, people = {'problem': 'Wikidata did not answer'}, None
        if question(folder):
            continue   # a newer picture has arrived
        if asked.stem != 'ask':
            answer['request'] = asked.stem.removeprefix('ask-')
        try:
            with writing(folder / 'answer.json') as draft:
                draft.write_text(json.dumps(answer), 'utf-8')
        except OSError:
            pass


if __name__ == '__main__':
    end_together()
    main(*sys.argv[1:])
