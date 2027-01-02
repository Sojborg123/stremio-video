"""IMDb episode and title ratings from IMDb's own title.ratings and title.episode files (private use only).
    python ratings.py ID [ID...]   answers {"tt0944947": 9.2, "tt0944947:1:1": 8.9, ...} from extra/discover/episodes.db
    python ratings.py --build      rebuilds the database in the background (lowest priority, locked, waits if video is short)
Standard library only (plus spare.py)."""
import ctypes, gzip, json, os, re, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'extra' / 'discover'
DB = DATA / 'episodes.db'
LOCK = DATA / 'episodes.lock'
TRIED = DATA / 'episodes.tried'
STATUS = ROOT / 'status.json'
CURL = Path(os.environ.get('SYSTEMROOT', r'C:\Windows'), 'System32/curl.exe')
SOURCES = {
    'ratings': 'https://datasets.imdbws.com/title.ratings.tsv.gz',
    'episode': 'https://datasets.imdbws.com/title.episode.tsv.gz',
}
WEEK = 7 * 86400
PAUSE = 6 * 3600
MIN_VOTES = 5
TT = re.compile(r'^tt(\d+)$')
EP = re.compile(r'^tt(\d+):(\d+):(\d+)$')
QUIET = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | 0x40   # IDLE_PRIORITY_CLASS

sys.path.insert(0, str(ROOT))
from spare import spare, writing


def is_short(status_path=STATUS, max_age=10):
    """True when status.json says the running video is short of buffered data."""
    try:
        if time.time() - Path(status_path).stat().st_mtime > max_age:
            return False
        data = json.loads(Path(status_path).read_text('utf-8'))
        playing = data.get('playing') or {}
        return playing.get('short') is True
    except (OSError, ValueError, TypeError):
        return False


def wait_while_short(status_path=STATUS, poll=5, max_wait=1800):
    waited = 0.0
    while is_short(status_path):
        if waited >= max_wait:
            raise TimeoutError('video stayed short of data')
        time.sleep(poll)
        waited += poll


def open_lock(lock_path=LOCK):
    """Non-blocking single-instance lock; returns open file handle or None if held elsewhere."""
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    f = lock_path.open('a+b')
    f.seek(0)
    try:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return f
    except OSError:
        f.close()
        return None


def pause_active(tried_path=TRIED, now=None, pause=PAUSE):
    now = time.time() if now is None else now
    try:
        return now - Path(tried_path).stat().st_mtime < pause
    except OSError:
        return False


def mark_tried(tried_path=TRIED):
    tried_path = Path(tried_path)
    tried_path.parent.mkdir(parents=True, exist_ok=True)
    tried_path.write_text(str(int(time.time())), 'utf-8')


def is_stale(db_path=DB, now=None, max_age=WEEK):
    now = time.time() if now is None else now
    try:
        return now - Path(db_path).stat().st_mtime >= max_age
    except OSError:
        return True


def fetch_file(url, dest):
    """Download url to dest using Windows curl (draft path; caller removes on failure)."""
    dest = Path(dest)
    res = subprocess.run(
        [str(CURL), '-sfL', '--ssl-revoke-best-effort', '--connect-timeout', '20', '-m', '300', '-o', str(dest), '-K', '-'],
        input=f'url = {json.dumps(url)}'.encode(),
        stdin=None,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=QUIET,
    )
    if res.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        raise OSError(f'download failed ({res.returncode})')
    return dest


def build_db(ratings_gz, episodes_gz, db_path=DB):
    """Parse gzipped IMDb TSVs into a fresh temp SQLite DB and swap it into db_path."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    scores = {}
    with gzip.open(ratings_gz, 'rt', encoding='utf-8', newline='\n') as f:
        header = f.readline().rstrip('\n').split('\t')
        if header[:3] != ['tconst', 'averageRating', 'numVotes']:
            raise ValueError('unexpected title.ratings header')
        for line in f:
            parts = line.rstrip('\n').split('\t')
            if len(parts) < 3 or not parts[0].startswith('tt'):
                continue
            try:
                tid = int(parts[0][2:])
                votes = int(parts[2])
                if votes < MIN_VOTES:
                    continue
                rating = round(float(parts[1]) * 10)
            except ValueError:
                continue
            if 0 < rating <= 100:
                scores[tid] = (rating, votes)

    if not scores:
        raise ValueError('no ratings found')

    with writing(db_path) as draft:
        con = sqlite3.connect(str(draft))
        try:
            con.execute('PRAGMA journal_mode = DELETE')
            con.execute('PRAGMA synchronous = OFF')
            con.execute('PRAGMA page_size = 4096')
            con.execute(
                'CREATE TABLE episodes ('
                'show INTEGER NOT NULL, season INTEGER NOT NULL, episode INTEGER NOT NULL, '
                'rating INTEGER NOT NULL, votes INTEGER NOT NULL, '
                'PRIMARY KEY (show, season, episode)) WITHOUT ROWID'
            )
            con.execute(
                'CREATE TABLE titles ('
                'id INTEGER PRIMARY KEY, rating INTEGER NOT NULL, votes INTEGER NOT NULL) WITHOUT ROWID'
            )

            batch = []
            with gzip.open(episodes_gz, 'rt', encoding='utf-8', newline='\n') as f:
                header = f.readline().rstrip('\n').split('\t')
                if header[:4] != ['tconst', 'parentTconst', 'seasonNumber', 'episodeNumber']:
                    raise ValueError('unexpected title.episode header')
                for line in f:
                    parts = line.rstrip('\n').split('\t')
                    if len(parts) < 4 or not parts[0].startswith('tt'):
                        continue
                    try:
                        tid = int(parts[0][2:])
                    except ValueError:
                        continue
                    scored = scores.pop(tid, None)
                    if scored is None or not parts[1].startswith('tt'):
                        continue
                    season, ep = parts[2], parts[3]
                    if not (season.isdigit() and ep.isdigit()):
                        continue
                    try:
                        show = int(parts[1][2:])
                    except ValueError:
                        continue
                    batch.append((show, int(season), int(ep), scored[0], scored[1]))
                    if len(batch) >= 50000:
                        con.executemany(
                            'INSERT INTO episodes VALUES (?,?,?,?,?) '
                            'ON CONFLICT(show, season, episode) DO UPDATE SET '
                            'rating=excluded.rating, votes=excluded.votes '
                            'WHERE excluded.votes > episodes.votes',
                            batch,
                        )
                        batch.clear()
            if batch:
                con.executemany(
                    'INSERT INTO episodes VALUES (?,?,?,?,?) '
                    'ON CONFLICT(show, season, episode) DO UPDATE SET '
                    'rating=excluded.rating, votes=excluded.votes '
                    'WHERE excluded.votes > episodes.votes',
                    batch,
                )

            con.executemany(
                'INSERT INTO titles VALUES (?,?,?)',
                ((tid, r, v) for tid, (r, v) in scores.items()),
            )
            con.commit()
        finally:
            con.close()


def rebuild(db_path=DB, lock_path=LOCK, tried_path=TRIED, status_path=STATUS, sources=None, fetcher=fetch_file, wait_fn=wait_while_short):
    """Single-instance, lowest-priority background rebuild with failure pause and atomic swap."""
    db_path = Path(db_path)
    tried_path = Path(tried_path)
    sources = SOURCES if sources is None else sources
    lock = open_lock(lock_path)
    if lock is None:
        return False
    try:
        if pause_active(tried_path) or not is_stale(db_path):
            return False
        for old in db_path.parent.glob(db_path.name + '.*.tmp'):
            old.unlink(missing_ok=True)
        mark_tried(tried_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=db_path.parent, prefix='episodes.build.') as tmp:
            tmp_dir = Path(tmp)
            wait_fn(status_path)
            r_file = fetcher(sources['ratings'], tmp_dir / 'title.ratings.tsv.gz.tmp')
            wait_fn(status_path)
            e_file = fetcher(sources['episode'], tmp_dir / 'title.episode.tsv.gz.tmp')
            build_db(r_file, e_file, db_path)
        tried_path.unlink(missing_ok=True)
        return True
    except (OSError, ValueError, sqlite3.Error, TimeoutError):
        mark_tried(tried_path)
        return False
    finally:
        lock.close()


def spawn_rebuild():
    """Start --build detached so our query exits immediately without holding stdout open."""
    if pause_active(TRIED):
        return
    try:
        subprocess.Popen(
            [sys.executable, '-B', str(Path(__file__).resolve()), '--build'],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=QUIET,
        )
    except OSError:
        pass


def query(ids, db_path=DB):
    """Look up IMDb ratings for tt... ids (series returns itself + all episodes; films return themselves)."""
    db_path = Path(db_path)
    if not db_path.is_file():
        return {}
    out = {}
    try:
        con = sqlite3.connect(f'file:{db_path.as_posix()}?mode=ro', uri=True, timeout=0.5)
        try:
            for raw in ids:
                m = EP.match(raw)
                if m:
                    show, season, ep = int(m[1]), int(m[2]), int(m[3])
                    row = con.execute(
                        'SELECT rating FROM episodes WHERE show=? AND season=? AND episode=? AND votes>=?',
                        (show, season, ep, MIN_VOTES),
                    ).fetchone()
                    if row:
                        out[raw] = round(row[0] / 10, 1)
                    continue
                m = TT.match(raw)
                if not m:
                    continue
                tid = int(m[1])
                row = con.execute(
                    'SELECT rating FROM titles WHERE id=? AND votes>=?',
                    (tid, MIN_VOTES),
                ).fetchone()
                if row:
                    out[raw] = round(row[0] / 10, 1)
                for season, ep, rating in con.execute(
                    'SELECT season, episode, rating FROM episodes WHERE show=? AND votes>=?',
                    (tid, MIN_VOTES),
                ):
                    out[f'{raw}:{season}:{ep}'] = round(rating / 10, 1)
        finally:
            con.close()
    except (OSError, sqlite3.Error):
        return {}
    return out


def main(argv):
    spare(ROOT)
    if '--build' in argv:
        if os.name == 'nt':
            ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x40)
        rebuild()
        return
    ids = [a for a in argv if TT.match(a) or EP.match(a)]
    print(json.dumps(query(ids), separators=(',', ':')), flush=True)
    if is_stale(DB):
        spawn_rebuild()


if __name__ == '__main__':
    main(sys.argv[1:])
