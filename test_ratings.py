"""Checks ratings.py with small made-up gzipped TSV files (no downloads)."""
import gzip, json, os, sqlite3, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import ratings


def write_gz(path, lines):
    with gzip.open(path, 'wt', encoding='utf-8', newline='\n') as f:
        for line in lines:
            f.write(line + '\n')


with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    r_gz = d / 'title.ratings.tsv.gz'
    e_gz = d / 'title.episode.tsv.gz'
    db = d / 'episodes.db'
    lock = d / 'episodes.lock'
    tried = d / 'episodes.tried'
    status = d / 'status.json'

    write_gz(r_gz, [
        'tconst\taverageRating\tnumVotes',
        'tt0944947\t9.2\t2000000',     # series
        'tt1480055\t8.9\t50000',       # S1E1
        'tt1668746\t8.6\t40000',       # S1E2
        'tt9000001\t9.9\t4',           # under 5 votes -> excluded
        'tt9000002\t7.5\t120',         # S0E1 special (exact numeric match)
        'tt9000003\t3.0\t10',          # duplicate S1E1 with fewer votes -> loses
        'tt9000004\t8.1\t50',          # unnumbered episode (\N)
        'tt1160419\t8.0\t900000',      # film
        'tt9000005\t6.0\t3',           # film under 5 votes -> excluded
    ])
    write_gz(e_gz, [
        'tconst\tparentTconst\tseasonNumber\tepisodeNumber',
        'tt1480055\ttt0944947\t1\t1',
        'tt1668746\ttt0944947\t1\t2',
        'tt9000001\ttt0944947\t1\t3',
        'tt9000002\ttt0944947\t0\t1',
        'tt9000003\ttt0944947\t1\t1',
        'tt9000004\ttt0944947\t\\N\t\\N',
    ])

    # Build DB from made-up files
    ratings.build_db(r_gz, e_gz, db)
    assert db.is_file()

    # Right episode, series, film, season 0 exact match; few votes & missing & non-tt omitted; higher votes wins dup
    t0 = time.perf_counter()
    res = ratings.query(['tt0944947', 'tt1160419', 'tt9000005', 'tt9999999', 'kitsu:12345'], db)
    dt = time.perf_counter() - t0
    assert dt < 0.3, f'query too slow: {dt}'
    assert res == {
        'tt0944947': 9.2,
        'tt0944947:0:1': 7.5,
        'tt0944947:1:1': 8.9,
        'tt0944947:1:2': 8.6,
        'tt1160419': 8.0,
    }, res

    # Single episode query
    assert ratings.query(['tt0944947:1:2', 'tt0944947:1:3', 'tt0944947:9:9'], db) == {'tt0944947:1:2': 8.6}

    # Filter < 5 votes at read time too even if a DB somehow had them
    con = sqlite3.connect(str(db))
    con.execute('INSERT INTO episodes VALUES (944947, 1, 9, 99, 4)')
    con.execute('INSERT INTO titles VALUES (9000009, 95, 2)')
    con.commit()
    con.close()
    assert 'tt0944947:1:9' not in ratings.query(['tt0944947'], db)
    assert 'tt9000009' not in ratings.query(['tt9000009'], db)

    # Draft file is never read, and a half/broken download leaves the old DB intact
    draft = d / 'episodes.db.fake.tmp'
    draft.write_bytes(b'not a db')
    bad_gz = d / 'bad.tsv.gz'
    bad_gz.write_bytes(r_gz.read_bytes()[:20])  # truncated gzip
    old_bytes = db.read_bytes()
    try:
        ratings.build_db(bad_gz, e_gz, db)
        assert False, 'truncated gzip should fail'
    except (OSError, EOFError):
        pass
    assert db.read_bytes() == old_bytes

    # Rebuild fails -> sets failure pause (6 hours), keeps old DB
    old_time = time.time() - 8 * 86400
    os.utime(db, (old_time, old_time))
    def fail_fetch(url, dest):
        raise OSError('offline')
    assert ratings.rebuild(db, lock, tried, status, fetcher=fail_fetch, wait_fn=lambda _: None) is False
    assert tried.exists()
    assert ratings.pause_active(tried)
    assert db.read_bytes() == old_bytes

    # During 6-hour failure pause, rebuild refuses to try even with a working fetcher
    called = []
    def ok_fetch(url, dest):
        called.append(url)
        src = r_gz if 'ratings' in url else e_gz
        Path(dest).write_bytes(src.read_bytes())
        return Path(dest)
    assert ratings.rebuild(db, lock, tried, status, fetcher=ok_fetch, wait_fn=lambda _: None) is False
    assert called == []

    # After 6 hours, rebuild succeeds and clears the pause marker
    past = time.time() - 6 * 3600 - 10
    os.utime(tried, (past, past))
    assert ratings.rebuild(db, lock, tried, status, fetcher=ok_fetch, wait_fn=lambda _: None) is True
    assert len(called) == 2
    assert not tried.exists()
    assert not ratings.is_stale(db)

    # Lock prevents a concurrent second rebuild
    held = ratings.open_lock(lock)
    assert held is not None
    try:
        os.utime(db, (old_time, old_time))
        called.clear()
        assert ratings.rebuild(db, lock, tried, status, fetcher=ok_fetch, wait_fn=lambda _: None) is False
        assert called == []
    finally:
        held.close()

    # Wait check reads status.json "short" flag accurately
    status.write_text(json.dumps({'playing': {'short': True, 'paused': False}}), 'utf-8')
    assert ratings.is_short(status) is True
    status.write_text(json.dumps({'playing': {'short': False, 'paused': False}}), 'utf-8')
    assert ratings.is_short(status) is False
    status.write_text(json.dumps({'playing': {'short': True, 'paused': False}}), 'utf-8')
    os.utime(status, (time.time() - 60, time.time() - 60))
    assert ratings.is_short(status) is False

    # Missing DB query returns empty dict cleanly
    assert ratings.query(['tt0944947'], d / 'missing.db') == {}

print('ALL PASSED')
