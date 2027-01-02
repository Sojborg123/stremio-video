"""Run offline with no arguments. --check prints a local index review."""
import contextlib
import ctypes
import io
import json
import math
import re
import os
from pathlib import Path
import sys
import threading
import time
import unittest
import urllib.error
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import discover as d


def memory():
    if os.name == 'nt':
        fields = (ctypes.c_size_t * 12)()
        ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(fields), ctypes.sizeof(fields))
        return f'{fields[2]/1e6:.1f} MB working set, {fields[1]/1e6:.1f} MB peak'
    return 'working set unavailable'


# Frozen before the theme changes. A positive example is not a complete list of good answers.
PAIRS = {
    'Series': [
        ('Dark', 'Stranger Things'), ('The Office', 'Parks and Recreation'), ('Fringe', 'The X-Files'),
        ('Broadchurch', 'The Killing'), ('House', 'The Good Doctor'), ('The Wire', 'The Shield'),
        ('Breaking Bad', 'Better Call Saul'), ('Twin Peaks', 'Dark'), ('Lost', 'Yellowjackets'),
        ('1899', 'Dark'), ('Severance', 'Black Mirror'), ('Russian Doll', 'Dark'),
        ('The Bear', 'Boiling Point'), ('Abbott Elementary', 'The Office'), ('Community', 'Brooklyn Nine-Nine'),
        ('The Last of Us', 'The Walking Dead'), ('The Expanse', 'Battlestar Galactica'),
        ('Game of Thrones', 'House of the Dragon'), ('Mad Men', 'Halt and Catch Fire'),
        ('True Detective', 'Mindhunter'), ('The Americans', 'Homeland'), ('Sherlock', 'Elementary'),
        ('Succession', 'Billions'), ('The Boys', 'Invincible'), ('The Mandalorian', 'Andor'),
        ('Ted Lasso', 'Shrinking'), ('The Queen\'s Gambit', 'The Marvelous Mrs. Maisel'),
        ('Attack on Titan', '86'), ('Death Note', 'Code Geass: Lelouch of the Rebellion'),
        ('The Haunting of Hill House', 'The Haunting of Bly Manor')],
    'Films': [
        ('Inception', 'The Matrix'), ('Dune: Part Two', 'Blade Runner 2049'), ('Spirited Away', 'Princess Mononoke'),
        ('Interstellar', 'Arrival'), ('The Prestige', 'The Illusionist'), ('Memento', 'Shutter Island'),
        ('Primer', 'Predestination'), ('Groundhog Day', 'Palm Springs'), ('Alien', 'The Thing'),
        ('Heat', 'The Town'), ('Se7en', 'Zodiac'), ('The Departed', 'Infernal Affairs'),
        ('The Truman Show', 'Eternal Sunshine of the Spotless Mind'), ('The Big Short', 'Margin Call'),
        ('The Social Network', 'Steve Jobs'), ('Her', 'Ex Machina'), ('Whiplash', 'Black Swan'),
        ('Parasite', 'Shoplifters'), ('Get Out', 'Us'), ('Knives Out', 'Glass Onion'),
        ('Oppenheimer', 'The Imitation Game'), ('Barbie', 'The Lego Movie'), ('The Substance', 'The Fly'),
        ('Anora', 'Pretty Woman'), ('Conclave', 'The Two Popes'), ('Challengers', 'Match Point'),
        ('The Wild Robot', 'WALL·E'), ('Furiosa: A Mad Max Saga', 'Mad Max: Fury Road'),
        ('Inside Out 2', 'Inside Out'), ('Flow', 'The Red Turtle')]
}


def pairs(e):
    results = {}
    for category, samples in PAIRS.items():
        values = []
        for seed, target in samples:
            def match(title):
                candidates = [i for i in e.namesakes.get(d.fold(title), []) if e.series[i] == (category == 'Series')]
                return max(candidates, key=lambda i: e.base[i], default=None)
            i, j = match(seed), match(target)
            if i is None or j is None:
                print('Missing', seed if i is None else target)
                continue
            args = dict(id=e.rows[i]['id'], known='0')
            scores = e.similarity(i) + .28 * e.fame - .26 * (e.votes < 6000)
            groups = e.near(args)['groups']
            answer = sorted([t for g in groups for t in g['titles']], key=lambda t: -t['near'])
            ids = [t['id'] for t in answer]
            rank = ids.index(e.rows[j]['id']) + 1 if e.rows[j]['id'] in ids else None
            values.append([seed, int(e.years[i]), target, int(e.years[j]), int((scores > scores[j]).sum())+1, rank])
        results[category] = values
    return results


def check():
    start = time.perf_counter()
    if '--no-categories' in sys.argv or '--no-wiki' in sys.argv:
        from unittest.mock import patch
        disabled = {'subjects', 'wikidata'} if '--no-wiki' in sys.argv else {'subjects'}
        read = d.wiki_cache
        with patch.object(d, 'wiki_cache', side_effect=lambda name: {} if name in disabled else read(name)):
            e = d.load_engine()
    else:
        e = d.load_engine()
    if '--idle-check' in sys.argv:
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from types import SimpleNamespace
        cached, linked = d.wiki_cache('subjects'), d.wiki_cache('enwiki')
        rows = [r for r in sorted(e.rows, key=lambda x:-x['votes']) if r['id'] not in cached
                and linked.get(r['id'], True)][:50]
        with TemporaryDirectory() as tmp, patch.object(d, 'DATA', Path(tmp)), d.Server() as server:
            server.engine = SimpleNamespace(rows=rows)
            d.wiki_cache('enwiki', {r['id']:linked[r['id']] for r in rows if r['id'] in linked})
            server.idle_themes()
            fetched = d.wiki_cache('subjects')
            print('Quiet batch', len(fetched), 'pages,', round(time.monotonic()-server.last, 1), 'seconds including idle wait')
            assert fetched and set(fetched).issubset({r['id'] for r in rows})
        return
    if '--cards' in sys.argv:
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            e.online, e.folder, e.cache, e.evenings, e.activity = True, Path(tmp), {}, {}, {}
            e.rng = d.np.random.default_rng(42)
            for mood in d.MOODS:
                start = time.monotonic()
                cards = e.answer('tonight', {'mood':mood, 'minutes':120, 'kind':'any'})['picks']
                print(mood, round((time.monotonic()-start)*1000), 'ms', sum(bool(t['trailer']) for t in cards),
                      [t['name'] for t in cards if not t['trailer']])
            e.channels.shutdown()
            print('Cached', sum(bool(t['trailer']) for t in e.read('cards').values()), 'of', len(e.cache))
        return
    if '--reasons' in sys.argv:
        e.rng = d.np.random.default_rng(42)
        e.activity, e.evenings = {}, {}
        def reason(t, seed=None):
            r = e.rows[e.ids[t['id']]]
            assert len(t['why'].split()) <= 9
            print(f"- **{t['name']}** · {t['why']}")
            if '--facts' in sys.argv:
                if seed:
                    print('   ', [v for v in r['topics'] if v in seed['topics']], [v for v in r['tags'] if v in seed['tags']][:8],
                          [v for v in r['makers'] + r['cast'] if v in seed['makers'] + seed['cast']],
                          [v for v in r['genres'] if v in seed['genres']], r['moods'])
                else:
                    print('   ', r['topics'],r['genres'],r['tags'][:8])
        for name in ('Dark', 'Attack on Titan', 'Dune: Part Two'):
            seed = e.rows[e.exact(name)]
            print('\n### ' + name)
            for group in e.near(dict(id=seed['id'],known='0'))['groups']:
                print('\n**' + group['name'] + '**\n')
                for t in group['titles']:
                    assert t['why'] != group['name']
                    reason(t, seed)
        print('\n### Three for tonight')
        for mood in d.MOODS:
            print('\n**' + mood.capitalize() + '**\n')
            for t in e.tonight(dict(mood=mood,minutes=120,kind='any'))['picks']:
                reason(t)
        return
    if '--pairs' in sys.argv:
        print(json.dumps(pairs(e)))
        return
    print('# Local discovery check\n')
    print(f'{len(e.rows):,} titles, {sum(p.stat().st_size for p in d.DATA.glob("*") if p.is_file())/1e6:.1f} MB, '
          f'{time.perf_counter()-start:.2f} s to open. {memory()}\n')
    print('Coverage', sum(r['year'] >= d.YEAR-1 for r in e.rows), 'recent,',
          sum(bool(r.get('recs')) for r in e.rows), 'with AniList links,',
          sum(bool(r.get('summary')) for r in e.rows), 'with TVmaze stories.\n')
    e.rng = d.np.random.default_rng(42)
    times = []
    def query(route, **kwargs):
        start = time.perf_counter()
        response = e.answer(route, kwargs)
        json.dumps(response)
        times.append((time.perf_counter() - start) * 1000)
        return response

    def show(label, cards):
        print(f"- **{label}** ({times[-1]:.1f} ms) " +
              (', '.join(f"{r['name']} ({r['year']})" for r in cards) or 'No exact matches.'))

    for name in ('Dark', 'Inception', 'Attack on Titan', 'The Office', 'Spirited Away', 'Dune: Part Two'):
        i = e.exact(name)
        groups = query('near', id=e.rows[i]['id'], known='0')['groups']
        near = sorted([t for g in groups for t in g['titles']], key=lambda t: -t['near'])
        show(name, near[:10])
        print('  - Branches · ' + ' / '.join(g['name'] for g in groups))
    print()
    first = {}
    for mood in d.MOODS:
        picks = query('tonight', minutes='120', mood=mood, kind='any')['picks']
        first[mood] = {t['id'] for t in picks}
        show(mood, picks)
        assert any(t['year'] >= d.YEAR - 7 for t in picks)
    for night in e.evenings.values():
        night['day'] -= 1
    changed = 0
    for mood in d.MOODS:
        picks = query('tonight', minutes='120', mood=mood, kind='any')['picks']
        changed += len({t['id'] for t in picks} - first[mood])
    print(f'\nSimulated next evening · {changed} of 18 picks changed within their mood.')
    assert changed >= 6
    print()
    for say in ('a film, under two hours, like Dark, not horror', '90s thriller with Tom Hanks'):
        answer = query('wall', say=say)
        assert all(p['ok'] for p in answer['parts'])
        assert len(answer['titles']) == 40
        assert all(t['fit'] > u['fit'] for t,u in zip(answer['titles'], answer['titles'][1:]))
        show(say, answer['titles'][:10])
        if any(p.get('loosened') for p in answer['parts']):
            print('  - Loosened · ' + ', '.join(p['text'] for p in answer['parts'] if p.get('loosened')))
    query('search', q='dar')
    print(f'\nSearch {times[-1]:.1f} ms. Slowest {max(times):.1f} ms. {memory()}')
    print(f"\n{len(d.wiki_cache('subjects')):,} Wikipedia pages cached, "
          f"{sum(bool(v[1]) for v in d.wiki_cache('wikidata').values()):,} titles with a Wikidata subject or genre.")
    print(f"\n{sum(bool(r['topics']) for r in e.rows):,} titles with at least one named theme.")
    if '--trailers' in sys.argv:
        e.online = True
        for label in ('First channels', 'Warm channels'):
            cards = query('zap', count='10')['titles']
            assert all(t['trailer'] for t in cards)
            show(label, cards)
        e.channels.shutdown()
    else:
        cards = query('zap', count='10')['titles']
        print(f'\nCached trailer queue returned {len(cards)} in {times[-1]:.1f} ms.')
    i = e.exact('Dark')
    for known in (0, 1):
        groups = query('near', id=e.rows[i]['id'], known=str(known))['groups']
        votes = [t['votes'] for g in groups for t in g['titles']]
        print(f"\nDark, known={known} · median {d.np.median(votes):,.0f} IMDb votes.")
    for name in ('Inception', 'The Office', 'Dune: Part Two', 'Dark'):
        for _ in range(10):
            query('near', id=e.rows[e.exact(name)]['id'])
    print(f'\n40 repeated maps, p95 {d.np.percentile(times[-40:],95):.1f} ms, max {max(times[-40:]):.1f} ms. {memory()}')
    assert max(times[-40:]) < 300
    import threading
    with d.Server() as server:
        server.engine = e
        server.report(1, 'Ready')
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01})
        thread.start()
        try:
            start = time.perf_counter()
            req = d.urllib.request.Request(server.base + '/near?id=tt1375666', headers={'Origin':'https://web.stremio.com'})
            with d.urllib.request.urlopen(req, timeout=5) as response:
                result = json.load(response)
            assert sum(len(g['titles']) for g in result['groups']) == 14
            print(f'\nLoopback request for Inception including JSON and HTTP · {(time.perf_counter()-start)*1000:.1f} ms.')
        finally:
            server.shutdown()
            thread.join()


if __name__ == '__main__' and '--check' in sys.argv:
    check()
    sys.exit()


def example(index, name, minutes=90, genres=('Mystery', 'Sci-Fi'), series=False):
    return dict(id='tt' + str(index), name=name, year=1990 + index, type='series' if series else 'movie',
                anime=False, genres=list(genres), votes=10000 * index, rating=8, minutes=minutes,
                cast=['Tom Hanks'] if index == 3 else [], makers=['A. Director'] if index <= 3 else [],
                themes=['secrets'], tags=[], moods=[.8, .2, .4, .5, .3, .1])


def unlike(i):
    """A name that is no part of a series, as "Movie 2" would be."""
    return 'Q' + chr(97 + i // 26) + chr(97 + i % 26) + 'x'


class Discovery(unittest.TestCase):
    def setUp(self):
        titles = [example(1, 'Dark', 52, series=True), example(2, 'Minutes', 120),
                  example(3, 'Still', 119, ['Thriller', 'Mystery']), example(4, 'Ghost', 80, ['Horror']),
                  example(5, 'Unknown', 0), example(6, 'The Bee', 30, ['Comedy', 'Family'], True)]
        titles.extend(example(i, f'Movie {chr(i+60)}') for i in range(7, 24))
        titles[5]['anime'] = True
        titles[5]['original'] = 'Sværm'
        self.e = d.Engine(titles)
        self.e.cache['tt3'] = {'trailer': 'X1234567890'}
        self.addCleanup(self.e.fetchers.shutdown)
        self.addCleanup(self.e.channels.shutdown)

    def test_strict_wall(self):
        r = self.e.wall({'say': 'a film, under two hours, like Dark, not horror, dragonflies'})
        self.assertEqual([p['ok'] for p in r['parts']], [True]*4 + [False])
        self.assertTrue(r['titles'])
        for t in r['titles']:
            self.assertTrue(0 < t['minutes'] and 0 <= t['fit'] <= 1)
            self.assertNotIn('Horror', t['genres'])
            self.assertEqual('under two hours' in t['loosened'], t['minutes'] >= 120)
            self.assertEqual('a film' in t['loosened'], t['type'] != 'movie')
        titles = self.e.wall({'say': '90s thriller with Tom Hanks'})['titles']
        self.assertEqual(titles[0]['id'], 'tt3')
        self.assertFalse(titles[0]['loosened'])
        self.assertTrue(all(t['loosened'] for t in titles[1:]))
        nearby = self.e.wall({'say': '80s thriller with Tom Hanks'})
        self.assertEqual([p['text'] for p in nearby['parts'] if p.get('loosened')], ['80s'])
        self.assertEqual(nearby['titles'][0]['id'], 'tt3')
        close = self.e.wall({'say': '90s comedy with Tom Hanks'})
        self.assertEqual([p['text'] for p in close['parts'] if p.get('loosened')], ['comedy'])
        self.assertEqual(close['titles'][0]['id'], 'tt3')
        short = self.e.wall({'say': 'a film, under 5 minutes, not horror'})
        self.assertTrue(short['parts'][1]['loosened'])
        self.assertTrue(short['titles'])
        self.assertTrue(all('Horror' not in t['genres'] and t['minutes'] > 0 for t in short['titles']))
        many = d.Engine(self.e.rows + [example(i, f'Movie {i}') for i in range(24,70)])
        result = many.wall({'say':'90s comedy with Tom Hanks', 'not':'tt15'})
        self.assertEqual(len(result['titles']), 40)
        self.assertEqual(result['titles'][0]['id'], 'tt3')
        self.assertNotIn('tt15', {t['id'] for t in result['titles']})
        self.assertTrue(all(a['fit'] > b['fit'] for a,b in zip(result['titles'], result['titles'][1:])))

    def test_history_and_refusals(self):
        self.e.answer('history', {'seen': [{'id':'tt3', 'watched':.1}, {'id':'tt9', 'watched':0, 'later':True}]})
        self.e.answer('verdict', {'id':'tt2', 'what':'no', 'ms':80})
        # Search shows everything, marked.
        def marks(q):
            t = self.e.answer('search', {'q': q})['titles'][0]
            return t.get('seen', False), t.get('refused', False)
        self.assertEqual((marks('Still'), marks('Minutes'), marks('Movie E')), ((True, False), (False, True), (False, False)))
        self.assertFalse(self.e.zap({})['titles'])
        for action in ('play', 'later', 'skip', 'another'):
            self.e.answer('verdict', {'id':'tt4', 'what':action})
            self.assertFalse(self.e.allowed({})[3])
        wall = self.e.wall({'say':'like Still'})['titles']
        self.assertFalse({'tt2', 'tt3', 'tt4'} & {t['id'] for t in wall})

    def test_taken_out_of_the_library_again(self):
        import json
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as folder:
            self.e.folder = Path(folder)
            # As saved before: history rows of three values, and other things beside the votes.
            self.e.activity = {'history': {'tt3': [.1, False, None]}, 'votes': {'tt2': 'no', 'tt4': 'later', 'tt5': 'play',
                                                                              'tt6': 'later'}, 'kept': 1}
            def post(*items):
                self.e.answer('history', {'seen': list(items)})
            post({'id': 'tt4', 'watched': 0}, {'id': 'tt6'})   # "later" left out: nothing changes
            self.assertEqual(self.e.activity['votes']['tt4'], 'later')
            self.assertIn('tt4', self.e.personal()[1])
            post(*({'id': key, 'later': False} for key in ('tt2', 'tt4', 'tt5')))
            saved = json.loads((Path(folder) / 'activity.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['votes'], {'tt2': 'no', 'tt5': 'play', 'tt6': 'later'})
            self.assertEqual((saved['kept'], saved['history']['tt3'][0]), (1, .1))
            self.assertNotIn('tt4', self.e.personal()[1])
            self.e.answer('verdict', {'id': 'tt4', 'what': 'later'})
            self.assertIn('tt4', self.e.personal()[1])
            # A batch that is turned down changes nothing, also no vote.
            with self.assertRaises(ValueError):
                post({'id': 'tt4', 'later': False}, {'id': 'tt7', 'rating': 'hated'})
            self.assertEqual(self.e.activity['votes']['tt4'], 'later')

    def test_episodes_and_kinds(self):
        for mood in d.MOODS:
            picks = self.e.tonight({'mood':mood, 'kind':'film', 'minutes':90, 'not':'tt8'})['picks']
            self.assertEqual(len({t['id'] for t in picks}), 3)
            self.assertEqual(len({t['why'] for t in picks}), 3)
            self.assertTrue(all(len(t['why'].split()) <= 9 for t in picks))
            self.assertTrue(all(t['type'] == 'movie' and 0 < t['minutes'] <= 90 and t['id'] != 'tt8' for t in picks))
        title = self.e.tonight({'kind':'anime', 'minutes':75, 'with':'family'})['picks'][0]
        self.assertEqual(title['id'], 'tt6')
        self.assertNotIn('minutes', title['why'])
        self.assertFalse(self.e.tonight({'kind':'series', 'minutes':20})['picks'])

    def test_tonight_rotates(self):
        from unittest.mock import patch
        self.e.years[-6:] = d.YEAR - 2
        for r in self.e.rows[-6:]:
            r['year'] = d.YEAR - 2
        with patch.object(d, 'date') as clock:
            clock.today.return_value.toordinal.return_value = 10
            a = self.e.tonight({'mood':'strange'})['picks']
            clock.today.return_value.toordinal.return_value = 11
            b = self.e.tonight({'mood':'strange'})['picks']
        for picks in (a, b):
            self.assertTrue(any(t['year'] >= d.YEAR-7 for t in picks))
        self.assertFalse({t['id'] for t in a} & {t['id'] for t in b})
        self.e.record('history', {'seen': [dict(id='tt'+str(i), watched=1) for i in range(1, 10)]})
        self.e.personal()
        self.assertTrue(self.e.prefers_older)

    def test_subjects_and_groups(self):
        themes = d.wiki_themes(['Films about dreams', '2020 German television series debuts',
                   'Television series about time travel', 'Films set in California', 'Studio films',
                   'Best Drama Series Golden Globe winners', 'Films shot in small towns',
                   '2010s American workplace comedy television series'], ['parallel universe fiction'])
        self.assertEqual(themes, {'dreams', 'time travel', 'life at work', 'parallel worlds'})
        rows = self.e.rows
        for r in rows[:5]:
            r['topics'] = ['time travel']
        engine = d.Engine(rows)
        groups = engine.near({'id':'tt1'})['groups']
        branch = next(g for g in groups if g['name'] == 'About time travel')
        self.assertTrue(all(t['why'] != 'About time travel' and t['id'] in ('tt2','tt3','tt4','tt5')
                            for t in branch['titles']))
        self.assertEqual(len([t for g in groups for t in g['titles']]), 14)

    def test_map_and_trailers(self):
        for known in (0, 1):
            result = self.e.answer('near', {'id':'tt1', 'known':known, 'not':'tt3'})
            self.assertIn(len(result['groups']), (3, 4))
            titles = [t for g in result['groups'] for t in g['titles']]
            self.assertEqual(len({t['id'] for t in titles}), 14)
            self.assertTrue(all(t['id'] not in ('tt1', 'tt3') and 0 <= t['near'] <= 1 for t in titles))
        self.assertEqual(self.e.zap({})['titles'][0]['trailer'], 'X1234567890')
        self.assertEqual(self.e.search('sværm'), [5])

    def test_tactful_reasons_and_mix(self):
        rows = self.e.rows
        for r in rows:
            r.update(topics=['domestic violence', 'military personnel', 'friendship'], tags=['friendship'])
        for i, r in enumerate(rows[6:], 6):   # new, liked but less known, well known; films, series, anime
            r['year'] = d.YEAR - 1 if i % 3 == 0 else 2000
            r['votes'] = 10000 if i % 3 == 1 else 500000
            r['type'] = 'series' if i // 3 % 3 == 1 else 'movie'
            r['anime'] = i // 3 % 3 == 2
        e = d.Engine(rows + [dict(rows[i], id=f'tt{i+100}', name=f'More {i}') for i in range(6, 23)])
        e.cache = {r['id']: {'trailer': 'X1234567890'} for r in e.rows}
        zap = e.zap({'count': 9})['titles']
        near = e.near({'id': 'tt7'})['groups']
        cards = zap + e.wall({'say': 'like Movie C'})['titles'] + [t for g in near for t in g['titles']]
        said = ' '.join([t['why'] for t in cards] + [g['name'] for g in near]).lower()
        self.assertNotIn('violence', said)
        self.assertNotIn('military', said)
        self.assertIn('friendship', said)
        self.assertEqual([2 if t['anime'] else t['type'] == 'series' for t in zap], [0, 1, 2] * 3)
        self.assertEqual(sum(t['year'] >= d.YEAR - 3 for t in zap), 3)
        self.assertEqual(sum(t['votes'] < 80000 for t in zap), 3)

    def test_light_list(self):
        import gzip
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        def tsv(*rows):
            return ''.join('\t'.join(r) + '\n' for r in (('head',), *rows))
        N = r'\N'
        files = {
            'title.ratings': tsv(('tt0000001', '8.0', '5000'), ('tt9000001', '7.0', '900'), ('tt9000002', '6.0', '20')),
            'title.basics': tsv(
                ('tt0000001', 'tvSeries', 'Dark', 'Dark', '0', '1991', N, '52', 'Mystery,Sci-Fi'),
                ('tt9000001', 'movie', 'Druk', 'Druk', '0', '1984', N, '117', 'Comedy,Drama'),
                ('tt9000002', 'tvSpecial', 'Clarkson’s Søde Farm', 'Clarkson’s Søde Farm', '0', '2021', N, N, 'Documentary'),
                ('tt9000003', 'movie', 'Next Thing', 'Næste', '0', '2027', N, N, N),
                ('tt9000004', 'movie', 'Rude', 'Rude', '1', '2000', N, '80', 'Adult'),
                ('tt9000005', 'short', 'Tiny', 'Tiny', '0', '2000', N, '5', 'Short')),
            'title.principals': tsv(('tt9000001', '1', 'nm0000007', 'actor', N, N)),
            'title.crew': tsv(('tt9000001', 'nm0000008', N)),
            'title.episode': tsv(('tt0000011', 'tt0000001', '1', '1'), ('tt0000012', 'tt0000001', '2', '1'), ('tt0000013', 'tt0000001', '0', '1')),
            'name.basics': tsv(('nm0000007', 'Mads Example'), ('nm0000008', 'B. Director')),
        }
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name, text in files.items():
                (folder / name).write_bytes(gzip.compress(text.encode()))
            with patch.object(d, 'fetch', lambda key: folder / key), patch.object(d.time, 'sleep'), \
                    patch.object(d, 'origins', lambda word: [9000001, 1] if word == 'danish' else []), \
                    patch.object(d, 'spoken', lambda code: [9000001] if code == 'da' else []):
                d.light_list(folder / 'titles.db')
            e = d.Engine(self.e.rows, folder)
            self.addCleanup(e.fetchers.shutdown)
            self.addCleanup(e.channels.shutdown)
            try:
                def names(q):
                    return [t['name'] for t in e.answer('search', {'q': q})['titles']]
                self.assertEqual(names('druk'), ['Druk'])
                self.assertEqual(names('druk og'), ['Druk'])
                self.assertEqual(names('mystary'), [])
                self.assertEqual(names('clarksons sode farn'), ['Clarkson’s Søde Farm'])
                self.assertEqual(names('drik'), ['Druk'])   # one slip
                self.assertEqual(names('clarksons sode farm'), ['Clarkson’s Søde Farm'])
                self.assertEqual(names('næste'), ['Next Thing'])   # original name, announced
                self.assertEqual(names('dark')[0], 'Dark')
                self.assertFalse(names('rude') + names('tiny'))
                wall = e.answer('wall', {'say': 'danish comedy from the 80s'})
                self.assertTrue(all(p['ok'] for p in wall['parts']))
                self.assertEqual((wall['titles'][0]['name'], wall['titles'][0]['why']), ('Druk', 'A Danish comedy from 1984'))
                self.assertFalse(wall['titles'][0]['loosened'])
                self.assertFalse(e.answer('wall', {'say': 'polish'})['parts'][0]['ok'])
                self.assertEqual(e.answer('wall', {'say': 'with Mads Example'})['titles'][0]['name'], 'Druk')
                near = e.answer('near', {'id': 'tt9000001'})
                self.assertEqual(near['center']['name'], 'Druk')
                self.assertEqual([g['name'] for g in near['groups']], ['Same genre and time'])
                self.assertTrue(near['groups'][0]['titles'])
                self.assertTrue(e.answer('wall', {'say': 'like Druk'})['parts'][0]['ok'])
                self.assertEqual([x['id'] for x in e.answer('filters', {})['languages']], ['da'])
                def kept(route, **args):
                    got = e.answer(route, args)
                    return [t['name'] for t in got['picks' if route == 'tonight' else 'titles']]
                self.assertEqual(kept('wall', say='', lang='da'), ['Druk'])
                self.assertEqual(kept('tonight', lang='da'), ['Druk'])
                e.cache['tt9000001'] = {'trailer': 'X1234567890'}
                self.assertEqual(kept('zap', lang='da'), ['Druk'])
                self.assertFalse(kept('wall', say='', lang='da', genre='Horror'))
                self.assertEqual(e.answer('filters', {'lang': 'da'})['count'], 1)
                self.assertEqual(e.length_of(1), (2, 2))   # the special is not counted
                e.answer('verdict', {'id': 'tt9000001', 'what': 'no'})
                self.assertTrue(e.answer('search', {'q': 'druk'})['titles'][0]['refused'])
            finally:
                e.db.close()

    def test_the_wall_goes_on(self):
        e = d.Engine([example(i, unlike(i), genres=['Horror'] if i % 9 == 0 else ['Drama']) for i in range(1, 121)])
        self.addCleanup(e.fetchers.shutdown)
        self.addCleanup(e.channels.shutdown)
        e.activity = {'votes': {'tt50': 'no'}, 'history': {}}
        e.rows[69]['rating'] = e.ratings[69] = 5
        args = {'say': '', 'genre': '-Horror'}
        there = [t['id'] for t in e.answer('wall', args)['titles']]
        sizes = [len(there)]
        while sizes[-1]:
            more = e.answer('wall', dict(args, more=','.join(there)))['titles']
            self.assertTrue(all(t['why'] for t in more))
            sizes.append(len(more))
            there += [t['id'] for t in more]
        self.assertEqual(sizes[:2], [40, 40])   # and then fewer, until none is left
        self.assertEqual(len(there), len(set(there)))
        # All the good ones and nothing else: no horror, not the refused one, not the bad one.
        self.assertEqual({int(i[2:]) for i in there}, {i for i in range(1, 121) if i % 9 and i not in (50, 70)})

    def test_filters(self):
        rows = self.e.rows
        for i, r in enumerate(rows):
            r['year'], r['rating'] = 1990 + i, 5 + i % 4
            r['genres'] = ['Comedy'] if i % 2 else ['Horror', 'Drama']
            r['type'], r['anime'], r['minutes'] = ('series', False, 40) if i % 3 == 1 else ('movie', i % 3 == 2, 100 + i)
        e = d.Engine(rows)
        e.cache = {r['id']: {'trailer': 'X1234567890'} for r in rows}
        self.addCleanup(e.fetchers.shutdown)
        self.addCleanup(e.channels.shutdown)
        e.record('history', {'seen': [{'id': 'tt8', 'watched': 1}]})
        e.record('verdict', {'id': 'tt10', 'what': 'no'})
        checks = {
            ('kind', 'series'): lambda t: t['type'] == 'series',
            ('kind', 'film,anime'): lambda t: t['type'] == 'movie',
            ('genre', 'Comedy'): lambda t: 'Comedy' in t['genres'],
            ('genre', '-Horror'): lambda t: 'Horror' not in t['genres'],
            ('from', '2000'): lambda t: t['year'] >= 2000,
            ('to', '2000'): lambda t: t['year'] <= 2000,
            ('length', '0-110'): lambda t: 0 < t['minutes'] <= 110,
            ('rating', '7'): lambda t: t['rating'] >= 7,
            ('seen', 'yes'): lambda t: t['id'] != 'tt10',
        }
        def ask(route, args):
            if route == 'near':
                return [t for g in e.answer('near', dict(args, id='tt1'))['groups'] for t in g['titles']]
            got = e.answer(route, dict(args, say='') if route == 'wall' else args)
            return got['picks' if route == 'tonight' else 'titles']
        for route in ('tonight', 'zap', 'wall', 'near'):
            for (key, value), check in checks.items():
                with self.subTest(route=route, filter=key, value=value):
                    titles = ask(route, {key: value})
                    self.assertTrue(titles)
                    self.assertTrue(all(map(check, titles)))
                    self.assertTrue(key == 'seen' or not {'tt8', 'tt10'} & {t['id'] for t in titles})
            with self.subTest(route=route, filter='nothing fits'):
                self.assertFalse(ask(route, {'from': '2099'}))
                self.assertFalse(ask(route, {'lang': 'da'}))   # unknown without the light list
        self.assertIn('tt8', {t['id'] for t in ask('wall', {'seen': 'yes'})})
        self.assertEqual(e.answer('near', {'id': 'tt1', 'from': '2099'})['center']['id'], 'tt1')
        # The sentence wins over the filter.
        titles = e.answer('wall', {'say': 'horror', 'genre': 'Comedy'})['titles']
        self.assertIn('Horror', titles[0]['genres'])
        self.assertTrue(e.answer('tonight', {'minutes': 120, 'length': '0-1'})['picks'])
        picked = e.answer('filters', {})
        self.assertEqual((picked['genres'], picked['years'], picked['languages'], 'count' in picked),
                         (['Comedy', 'Drama', 'Horror'], [1990, 2012], [], False))
        self.assertEqual(e.answer('filters', {'from': '2000', 'to': '2000'})['count'], 1)
        self.assertEqual(e.answer('filters', {'from': '2099'})['count'], 0)

    def test_sentences(self):
        words = ['thought-provoking', 'surreal', 'violence', 'funny']
        rows = self.e.rows
        for i, r in enumerate(rows):
            r.update(tags=[words[i % 4]], votes=20000 + i, rating=7.5, genres=['Drama'], year=1990 + i % 3 * 12)
        rows[4]['name'], rows[8]['name'], rows[12]['name'] = 'Saga: One', 'Saga: Two', 'Saga: Three'
        e = d.Engine(rows)
        self.addCleanup(e.fetchers.shutdown)
        self.addCleanup(e.channels.shutdown)
        # A stand-in for the text model: one direction per word, nothing for anything else.
        class Reader:
            def __call__(self, texts):
                return d.np.array([[float(t.startswith(w[:5])) for w in words] for t in texts], 'f4')
            def pieces(self, text):
                return list(text)
        e.model, e.terms, e.term = Reader(), words, {w: i for i, w in enumerate(words)}
        e.vectors, e.strengths = d.np.eye(4, dtype='f4'), {}
        e.known_words, e.hint_words = set(words) | d.EMPTY, ['something', 'funny', 'thought', 'provoking']
        def ask(say):
            got = e.wall({'say': say})
            return [(p['text'], p['ok']) for p in got['parts']], got['titles']
        parts, titles = ask('i want something thought provoking or abstract')
        self.assertEqual(parts, [('thought-provoking', True), ('or abstract', True)])
        tags = {r['id']: r['tags'][0] for r in rows}
        self.assertEqual({tags[t['id']] for t in titles}, {'thought-provoking', 'surreal'})
        self.assertEqual([t['why'] for t in titles if tags[t['id']] == 'surreal'][0], 'Abstract')
        # Each part can be sent back, and taken away.
        self.assertEqual(ask(', '.join(text for text, _ in parts))[0], parts)
        self.assertEqual(ask('or abstract')[0], [('abstract', True)])
        parts, titles = ask('something funy, nothing violent')
        self.assertEqual(parts, [('funny', True), ('not violent', True)])
        self.assertEqual({tags[t['id']] for t in titles}, {'funny'})
        names = [t['name'] for t in ask('thought provoking')[1][:8]]
        self.assertEqual(sum(n.startswith('Saga') for n in names[:4]), 1)
        for nonsense in ('jkhgfd', 'blorptastic zingwob', '1234 !!!!'):
            parts, titles = ask(nonsense)
            self.assertFalse(titles)
            self.assertFalse(any(ok for _, ok in parts))

    def test_for_you(self):
        rows = []
        for i in range(1, 81):   # two sides that share nothing: odd is dark, even is sweet
            dark = i % 2
            r = example(i, f'{"Dark" if dark else "Sweet"} {chr(64 + i % 26 + 1)}{i}', genres=['Crime'] if dark else ['Family'])
            r.update(year=2000, votes=50000, rating=8, tags=['bleak' if dark else 'heartwarming'], makers=[], cast=[],
                     themes=['murder' if dark else 'friendship'])
            rows.append(r)
        e = d.Engine(rows)
        self.addCleanup(e.fetchers.shutdown)
        self.addCleanup(e.channels.shutdown)
        def post(*items):
            e.answer('history', {'seen': [dict(id=f'tt{i}', **extra) for i, extra in items]})
        post((1, {'watched': 1, 'last': '1'}), (2, {'watched': 1, 'last': '2'}))
        got = e.answer('foryou', {})
        self.assertTrue(got['few'] and got['titles'])
        self.assertNotIn('Because', e.answer('tonight', {})['picks'][0]['why'].split()[:1])
        post((3, {'rating': 'loved', 'last': '3'}), (4, {'rating': 'liked', 'last': '4'}), (5, {'rating': 'liked', 'last': '5'}))
        # New entries add to what is known.
        self.assertEqual(len(e.activity['history']), 5)
        got = e.answer('foryou', {'count': 20})
        self.assertNotIn('few', got)
        ids = [t['id'] for t in got['titles']]
        self.assertEqual(len(ids), 20)
        self.assertFalse({'tt1', 'tt2', 'tt3', 'tt4', 'tt5'} & set(ids))
        self.assertTrue({t['genres'][0] for t in got['titles']} == {'Crime', 'Family'})
        self.assertTrue(got['titles'][0]['why'].startswith('Because you '))
        members = [t['id'] for g in got['groups'] for t in g['titles']]
        self.assertEqual(len(members), len(set(members)))
        self.assertEqual({g['rating'] for g in got['groups']} - {None}, {g['rating'] for g in got['groups']})
        self.assertTrue(all(len(g['titles']) == 6 for g in got['groups']))
        self.assertTrue(all('Family' not in t['genres'] for t in e.answer('foryou', {'genre': '-Family'})['titles']))
        self.assertIn('Because you', e.answer('tonight', {})['picks'][0]['why'])
        self.assertTrue(any('Because you' in t['why'] for t in e.answer('wall', {'say': ''})['titles']))
        post((3, {'rating': None}), (4, {'rating': None}))
        self.assertEqual([d.rating_of(e.activity['history'][k]) for k in ('tt3', 'tt4', 'tt5')], [None, None, 'liked'])
        with self.assertRaises(ValueError):
            post((6, {'rating': 'hated'}))

    def test_made_there_first(self):
        import sqlite3
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            # Movie G is a much seen co-production in English, Movie H is Danish, Movie I has no language on record.
            db = sqlite3.connect(Path(tmp) / 'titles.db')
            db.executescript('''CREATE TABLE titles(n INTEGER PRIMARY KEY, tt INT, name TEXT, original TEXT, year INT, kind TEXT,
                                    minutes INT, genres TEXT, rating REAL, votes INT, key TEXT, okey TEXT);
                CREATE TABLE origin(word TEXT, tt INT); CREATE TABLE language(code TEXT, tt INT);
                INSERT INTO origin VALUES('danish', 7), ('danish', 8), ('danish', 9);
                INSERT INTO language VALUES('en', 7), ('da', 8);''')
            db.commit()
            db.close()
            rows = self.e.rows
            rows[6]['votes'] = 900000
            e = d.Engine(rows, Path(tmp))
            self.addCleanup(e.fetchers.shutdown)
            self.addCleanup(e.channels.shutdown)
            try:
                got = e.wall({'say': 'danish'})['titles']
                self.assertEqual([t['id'] for t in got[:3]], ['tt8', 'tt9', 'tt7'])
            finally:
                e.db.close()

    def friend(self, titles, grades, reasons={}, **understood):
        """A stand-in for the large model. grades: for each name 0 to 9, without one it is not reached in time."""
        class Friend:
            there, asked, rested = True, [], 0
            def room(self): return self.there
            def load(self): pass
            def warm(self): pass
            def loaded(self): return True
            def rest(self): self.rested += 1
            def ask(self, system, user, schema, until, stop, tokens=None):
                self.asked.append(user)
                if schema and 'understood' in schema['properties']:
                    return json.dumps(dict(dict(understood=True, means='', want=[], avoid=[], titles=titles), **understood))
                number = {name: int(n) for n, name in re.findall(r'^(\d+)\. (.+?) \(', user, re.M)}
                if schema:
                    return json.dumps(dict(why=[f'{n}: {reasons.get(name, "")}' for name, n in number.items()]))
                for name, n in number.items():
                    if name in grades:
                        tokens += [dict(token=t, logprob=0) for t in (str(n), ':', ' ', str(grades[name]), '\n')]
        return Friend()

    def answered(self, e, say):
        got = e.answer('wall', {'say': say})
        end = time.monotonic() + 10
        while not got['ready'] and time.monotonic() < end:
            time.sleep(.02)
            got = e.answer('wall', {'say': say})
        return got

    def test_words_settle_exact_wishes(self):
        w = d.read_exact('a short series with only one season, not from Japan, under two hours, from the 80s or 90s')
        self.assertEqual((w['short'], w['series'], w['longest'], w['not_nations'], w['years']),
                         (True, True, 120, ['japanese'], [(1980, 1989, False), (1990, 1999, False)]))
        w = d.read_exact('dansk film fra 70erne, made before 2000')
        self.assertEqual((w['film'], w['nations'], w['years'][0][:2], w['years'][1][:2]), (True, ['danish'], (1970, 1979), (0, 1999)))
        self.assertEqual(d.read_exact('nordic noir, not a series')['series'], False)
        self.assertEqual((d.read_exact('show me a comedy')['series'], d.read_exact('a funny show')['series']), (None, True))
        self.assertEqual(self.e.exact_wishes('like American Beauty', dict(like=['American Beauty']))['nations'], [])
        # "More comedy than horror" refuses nothing, "no horror" does.
        got = dict(genres_wanted=['Comedy'], genres_refused=['Horror'])
        self.assertEqual(self.e.exact_wishes('more comedy than horror', got)['refused'], set())
        self.assertEqual(self.e.exact_wishes('a comedy, no horror', got)['refused'], {'Horror'})

    def test_the_large_model_is_checked(self):
        e = self.e
        for i, r in enumerate(e.rows):
            r.update(votes=10000 * (i + 1), rating=8, cast=[], makers=[], summary='A quiet farm where nothing happens.')
        family = next(r for r in e.rows if r['name'] == 'Movie E')
        family['genres'] = ['Family']
        e.friend = self.friend(
            ['Minutes (1992)', 'Still (1995)', 'Dark (1991)', 'Movie P (2006)', 'Nothing Here (1995)', 'Ghost: Season 2 (1994)',
             'Still (1993)', 'Minutes (1984)', 'Movie E (1999)'],
            {'Still': 9, 'Minutes': 2, 'Dark': 1, 'Movie D': 7, 'Movie C': 4, 'Movie E': 6, 'Ghost': 1},
            {'Still': 'A quiet film from 1993', 'Minutes': 'Made in France', 'Movie D': 'A pianist loses a hand',
             'Movie C': 'This one does not fit the wish', 'Movie E': 'Comedy, family drama'})
        got = self.answered(e, 'a film from the 90s on a farm, no gore')
        # Best first. What the model named has one vote more, so Minutes fills up where Dark is out;
        # a family film only because the model named it.
        self.assertEqual([t['name'] for t in got['titles']], ['Still', 'Movie E', 'Movie D', 'Movie C', 'Minutes'])
        why = {t['name']: t['why'] for t in got['titles']}
        self.assertEqual(why['Still'], 'A quiet film from 1993')
        self.assertEqual(why['Movie E'], 'A quiet farm where nothing happens')   # a list of genres says nothing
        self.assertNotIn('France', why['Minutes'])   # our data deny it
        self.assertNotIn('pianist', why['Movie D'])   # nothing it was given says so
        self.assertEqual(why['Movie D'], 'A quiet farm where nothing happens')   # the story's start instead
        self.assertFalse(got.get('simple'))
        # A repeated sentence, also sent back as parts, comes from memory.
        asked = len(e.friend.asked)
        self.assertEqual(self.answered(e, 'a film from the 90s on a farm, no gore')['titles'], got['titles'])
        self.assertTrue(e.answer('wall', {'say': ', '.join(p['text'] for p in got['parts'])})['ready'])
        self.assertEqual(len(e.friend.asked), asked)
        # Something plays: the model is let go.
        self.assertEqual(e.answer('rest', {}), {'ok': True})
        self.assertEqual(e.friend.rested, 1)
        # Without room on the card the answer is the simple one.
        e.friend.there = False
        got = e.answer('wall', {'say': 'a comedy'})
        self.assertTrue(got['ready'] and got['simple'])
        # No grades in time: what the model named itself, and nothing that only our lists added.
        e.friend = self.friend(['Still (1995)', 'Movie D (1998)'], {})
        self.assertEqual({t['name'] for t in self.answered(e, 'a film on a farm')['titles']}, {'Still', 'Movie D'})
        # "Like a film by X": the examples are the model's own, so neither they nor others by the same people are the answer.
        for name in ('Movie D', 'Movie C'):
            next(r for r in e.rows if r['name'] == name)['makers'] = ['X']
        e.friend = self.friend(['Still (1995)', 'Movie C (1997)'], {'Still': 7, 'Movie C': 9, 'Movie D': 9}, like=['Movie D'])
        got = self.answered(e, 'like a film by X but quiet')
        self.assertFalse({'Movie C', 'Movie D'} & {t['name'] for t in got['titles']})
        self.assertNotIn('like Movie D', [p['text'] for p in got['parts']])
        # Something like a series is first of all a series, unless a film was asked for.
        e.rows[0].update(genres=['Drama'], makers=[])
        e.friend = self.friend(['Still (1995)', 'Dark (1991)'], {'Still': 7, 'Dark': 6}, like=['The Bee'])
        self.assertEqual(self.answered(e, 'like The Bee but quiet')['titles'][0]['name'], 'Dark')
        self.assertEqual(self.answered(e, 'a film like The Bee but quiet')['titles'][0]['name'], 'Still')
        # A failed answer is the simple one, and the sentence is tried again next time.
        e.friend = self.friend([], {})
        got = self.answered(e, 'a drama')
        self.assertTrue(got['ready'] and got['simple'])
        self.answered(e, 'a drama')
        self.assertEqual(len(e.friend.asked), 2)
        e.friend = self.friend([], {}, understood=False)
        got = self.answered(e, 'jkhgfd zxcv')
        self.assertEqual((got['titles'], got['parts'][0]['ok']), ([], False))

    def test_parts_of_the_wish(self):
        # Between two grades counts how sure the model was of each, and a line cut off says nothing.
        def said(*tokens):
            return [dict(token=t, logprob=0) for t in tokens]
        split = dict(token='8', top_logprobs=[dict(token='8', logprob=math.log(.5)), dict(token='4', logprob=math.log(.5)),
                                              dict(token='\n', logprob=-9)])
        got = d.grades(said('1', ':', ' ') + [split] + said('\n', '1', '2', ':', ' ', '3', '\n', '3', ':'))
        self.assertEqual({n: round(g, 2) for n, g in got.items()}, {1: 6, 12: 3})
        # A "not" covers all that follows it, and a sport is no country.
        self.assertEqual(d.spread('not boxing or american football'), 'not boxing, not american football')
        self.assertEqual(d.spread('ikke krig eller vold, men sjov'), 'ikke krig, ikke vold, men sjov')
        w = d.read_exact('a sports film, not about boxing or american football')
        self.assertEqual((w['nations'], w['not_nations']), ([], []))
        # A reason that says itself what is lacking is none.
        w = self.e.exact_wishes('a funny anime about cooking', {})
        self.assertFalse(self.e.truthful('Comedy but no cooking', 0, w))
        self.assertTrue(self.e.truthful('A cook opens his own kitchen', 0, w))
        # Somebody asked for by name is in the line, however far down the cast.
        self.e.rows[0]['cast'] = ['A', 'B', 'C', 'Mads Mikkelsen']
        self.assertIn('Mads Mikkelsen', self.e.describe_line(1, 0, ['mads mikkelsen']))

    def test_done_while_the_simple_wall_was_built(self):
        e = self.e
        e.friend = self.friend([], {})
        job = e.jobs[e.sentence_key('a drama', {'say': 'a drama'})] = d.Job()
        simple = e.wall

        def finishing(*args, **kw):
            job.result = dict(parts=[], titles=[])
            job.done.set()
            return simple(*args, **kw)
        e.wall = finishing
        self.assertFalse(e.answer('wall', {'say': 'a drama'})['ready'])
        self.assertTrue(e.answer('wall', {'say': 'a drama'})['ready'])

    def test_one_of_each_series(self):
        rows = self.e.rows
        for r, name in zip(rows, ('Harry Potter and the Stone', 'Harry Potter and the Chamber', 'Die Hard',
                                  'Die Hard with a Vengeance', 'Harry and Sally')):
            r['name'], r['cast'], r['makers'] = name, ['A', 'B'], []
        self.assertTrue(self.e.same_series(0, 1) and self.e.same_series(2, 3))
        self.assertFalse(self.e.same_series(0, 4) or self.e.same_series(0, 2))

    def test_co_likes(self):
        # Viewers 0..39 liked films 1 and 2, the rest only liked film 3.
        n = len(self.e.rows)
        self.e.table = d.np.zeros((100, 2), 'H')
        self.e.table[:40] = [1, 2]
        self.e.table[40:] = [3, 0]
        self.e.users = d.np.arange(40)
        self.e.counts = d.np.array([40, 40, 60] + [0] * (n - 3))
        self.e.offsets = d.np.r_[0, self.e.counts.cumsum()]
        shared = self.e.co_likes(0)
        self.assertEqual(shared.argmax(), 1)
        self.assertEqual(shared[2], 0)

    def test_restart_and_idle(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.e.folder = folder
            self.e.record('verdict', {'id':'tt3', 'what':'no'})
            other = d.Engine(self.e.rows, folder)
            self.assertFalse(other.allowed({})[2])
            address = folder / 'server.json'
            with d.Server() as server:
                server.engine = other
                server.timeout = .01
                server.serve(address, idle=.02)
                self.assertFalse(address.exists())

    def test_resume(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import io
        with TemporaryDirectory() as tmp, patch.object(d, 'WORK', Path(tmp)):
            partial = d.WORK / 'anime.partial-anime'
            partial.write_bytes(b'prefix')
            stream = io.BytesIO(b'rest')
            stream.status, stream.length = 206, 0
            with patch.object(d, 'request', return_value=stream) as get:
                self.assertEqual(d.fetch('anime').read_bytes(), b'prefixrest')
                self.assertEqual(get.call_args.kwargs['Range'], 'bytes=6-')
                self.assertEqual(d.fetch('anime').read_bytes(), b'prefixrest')
                self.assertEqual(get.call_count, 1)

    def test_wiki_cache_and_continuation(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        pages = [{'continue': {'clcontinue': 'next'},
                  'query': {'pages': [{'title': 'A', 'categories': [{'title':'Category:Films about dreams'}]}]}},
                 {'query': {'pages': [{'title': 'A', 'categories': [{'title':'Category:Films about chefs'}]}]}}]
        with patch.object(d.time, 'sleep'), patch.object(d, 'wiki_json', side_effect=pages):
            self.assertEqual(d.categories(['A'], time.monotonic()+60)['A'], ['Films about dreams', 'Films about chefs'])
        with TemporaryDirectory() as tmp, patch.object(d, 'DATA', Path(tmp)), patch.object(d.time, 'sleep'), \
                patch.object(d, 'wiki_pages', side_effect=lambda keys, *args:{k: [k, ['chef']] for k in keys}) as fetch, \
                patch.object(d, 'categories', side_effect=lambda names, deadline:{k:['Films about dreams'] for k in names}) as cats:
            rows = {r['id']:r for r in self.e.rows}
            d.wikipedia(rows, time.monotonic() + 5)
            self.assertEqual(cats.call_count, 1)
            fetch.reset_mock()
            d.wikipedia(rows, time.monotonic() + 5)
            self.assertFalse(fetch.called)
            self.assertEqual(cats.call_count, 1)
            rows['tt24'] = example(24, 'Added')
            d.wikipedia(rows, time.monotonic() + 5)
            self.assertEqual(cats.call_args.args[0], ['tt24'])
            self.assertTrue(all(call.args[0] == ['tt24'] for call in fetch.call_args_list))

    def test_trailer_wait(self):
        import io
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        self.e.online = True
        def meta(*args, **kwargs):
            return io.BytesIO(b'{"meta":{"description":"A mystery.","trailers":[{"type":"Trailer","source":"ABCD1234567"}]}}')
        with TemporaryDirectory() as tmp, patch.object(d, 'request', side_effect=meta) as get:
            self.e.folder = Path(tmp)
            self.e.cache['tt6'] = {'trailer':None}
            card = self.e.answer('tonight', {'kind':'anime'})['picks'][0]
            self.assertEqual(card['trailer'], 'ABCD1234567')
            self.assertEqual(card['text'], 'A mystery.')
            self.e.answer('tonight', {'kind':'anime'})
            self.assertEqual(get.call_count, 1)
            self.e.cache.clear()
            import threading
            release = threading.Event()
            def slow(*args, **kwargs):
                release.wait(3)
                return meta()
            get.side_effect = slow
            with patch.object(d, 'wait') as wait:
                card = self.e.answer('tonight', {'kind':'anime'})['picks'][0]
                self.assertIsNone(card['trailer'])
                self.assertLess(wait.call_args.kwargs['timeout'], 1)
                release.set()
            self.e.channels.shutdown()
            self.assertEqual(self.e.answer('tonight', {'kind':'anime'})['picks'][0]['trailer'], 'ABCD1234567')

    def test_idle_categories(self):
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp, patch.object(d, 'DATA', Path(tmp)), d.Server() as server:
            server.engine = self.e
            server.engine.rows = [example(i, str(i)) for i in range(1, 102)]
            now = [0.]
            server.last = 0.
            starts = []
            def advance(seconds):
                now[0] += seconds
            def wiki(host, path, params, before):
                before()
                starts.append((now[0], params['titles'].split('|')))
                if len(starts) == 1:
                    now[0] += 5
                    server.last = now[0]   # a question restarts the quiet period
                return {'query':{'pages':[{'title': k} for k in params['titles'].split('|')]}}
            with patch.object(d.time, 'monotonic', side_effect=lambda: now[0]), \
                    patch.object(server.closed, 'wait', side_effect=advance), \
                    patch.object(d, 'wiki_pages', side_effect=lambda ids,*a:{k:[k,[]] for k in ids}), \
                    patch.object(d, 'wiki_json', side_effect=wiki):
                server.idle_themes()
                server.idle_themes()
                self.assertEqual(starts[0][1][0], 'tt101')
                self.assertEqual([(t, len(keys)) for t,keys in starts], [(10.,50), (25.,50), (35.,1)])
                self.assertEqual(len(d.wiki_cache('subjects')), 101)

    def test_personal_reason(self):
        self.e.record('history', {'seen':[{'id':'tt1', 'watched':1}]})
        self.assertIn('Dark', self.e.tonight_reason(1, 'gripping', 0, set()))
        self.e.record('verdict', {'id':'tt1', 'what':'no'})
        self.assertNotIn('Dark', self.e.tonight_reason(1, 'gripping', 0, set()))

    def test_http(self):
        import http.client
        import threading
        with d.Server() as server:
            server.engine = self.e
            server.report(1, 'Ready')
            thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01})
            thread.start()
            try:
                def get(origin='null', token=server.token, method='GET', path='ready', body=None):
                    conn = http.client.HTTPConnection(*server.server_address, timeout=3)
                    headers = {'Origin':origin} if origin else {}
                    conn.request(method, '/' + token + '/' + path, body=body, headers=headers)
                    reply = conn.getresponse()
                    reply.read()
                    conn.close()
                    return reply.status
                self.assertEqual(get(), 200)
                self.assertEqual(get(origin='https://web.stremio.com'), 200)
                with patch.dict(os.environ, STREMIO_MAC_RESOURCES='/Test App/'):
                    self.assertEqual(get(origin='http://127.0.0.1:11470'), 200)
                    self.assertEqual(get(origin='http://127.0.0.1:11470', token='bad'), 403)
                    self.assertEqual(get(origin='http://127.0.0.1:11476'), 403)
                self.assertEqual(get(method='OPTIONS'), 204)
                self.assertEqual(get(origin='https://example.org'), 403)
                self.assertEqual(get(origin=None), 403)
                self.assertEqual(get(token='bad'), 403)
                self.assertEqual(get(method='POST', path='rest'), 200)
                self.assertEqual(get(path='rest'), 405)
                self.assertEqual(get(path='verdict'), 405)
                self.assertEqual(get(method='POST', path='verdict', body='{"id":"tt2","what":"no"}'), 200)
                self.assertEqual(get(path='near?id=wrong'), 400)
                self.assertEqual(get(path='tonight?minutes=bad'), 400)
            finally:
                server.shutdown()
                thread.join()

    def test_new_index(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        def movies(rows):
            (d.WORK / 'likes.npz').write_bytes(b'new likes')
        with TemporaryDirectory() as tmp, patch.object(d, 'DATA', Path(tmp)), \
                patch.object(d, 'WORK', Path(tmp) / 'build'), patch.multiple(d, television=lambda: None,
                    download=lambda: None, catalog=lambda: {}, credits=lambda rows: {}, movies=movies,
                    wikipedia=lambda *a: None, enrich=lambda rows: ['new'],
                    light_list=lambda path: path.write_text('new list')):
            for name, text in (('index.json', '["old"]'), ('likes.npz', 'old likes'), ('activity.json', '{"votes":1}')):
                (d.DATA / name).write_text(text)
            with patch.object(d, 'anilist', lambda rows: False), self.assertRaises(OSError):
                d.build(lambda *a: None, strict=True)
            self.assertFalse((d.DATA / 'new').exists())
            with patch.object(d, 'anilist', lambda rows: None):
                d.build(lambda *a: None, strict=True)
            # The running engine's files stay until the next start.
            self.assertEqual((d.DATA / 'index.json').read_text(), '["old"]')
            self.assertEqual((d.DATA / 'likes.npz').read_text(), 'old likes')
            # Stopped between the two moves: the next start finishes the pair.
            (d.DATA / 'new' / 'likes.npz').replace(d.DATA / 'likes.npz')
            d.adopt()
            self.assertEqual((d.DATA / 'index.json').read_text(), '["new"]')
            self.assertEqual((d.DATA / 'likes.npz').read_text(), 'new likes')
            self.assertEqual((d.DATA / 'titles.db').read_text(), 'new list')
            self.assertEqual((d.DATA / 'activity.json').read_text(), '{"votes":1}')
            self.assertFalse((d.DATA / 'new').exists())

    def test_when_to_refresh(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        def old(path, days):
            os.utime(path, (time.time() - days * 86400,) * 2)
        with TemporaryDirectory() as tmp, patch.object(d, 'DATA', Path(tmp)), d.Server() as server, \
                patch.object(d, 'end_together') as together, patch.object(d.subprocess, 'Popen') as start:
            index = d.DATA / 'index.json'
            index.write_text('[]')
            (d.DATA / 'titles.db').write_text('')
            old(index, 13)
            server.refresh()
            self.assertFalse(start.called)
            old(index, 15)
            server.refresh()
            server.refresh()   # tried today
            self.assertEqual(start.call_count, 1)
            self.assertEqual(start.call_args.args[0][-1], '--refresh')
            self.assertTrue(together.called)
            old(d.DATA / 'tried', 2)
            server.refresh()
            self.assertEqual(start.call_count, 2)

    def test_one_at_a_time(self):
        import shutil
        import subprocess
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            for name in ('discover.py', 'spare.py'):
                shutil.copy(Path(d.__file__).parent / name, tmp)
            data = Path(tmp) / 'extra' / 'discover'
            data.mkdir(parents=True)
            (data / 'index.json').write_text(json.dumps(self.e.rows))
            (data / 'cards.json.dead.tmp').write_text('{"half')
            address = data / 'server.json'
            running = []
            def start():
                running.append(subprocess.Popen([sys.executable, '-B', str(Path(tmp) / 'discover.py')]))
                return running[-1]
            def published(other=None):
                end = time.monotonic() + 30
                while time.monotonic() < end:
                    try:
                        info = json.loads(address.read_bytes())
                        if info['base'] != other:
                            return info
                    except (OSError, ValueError):
                        pass
                    time.sleep(.05)
                self.fail('no server.json')
            def ready(base):
                req = d.urllib.request.Request(base + '/ready', headers={'Origin': 'null'})
                with d.urllib.request.urlopen(req, timeout=10) as res:
                    return res.status
            try:
                first = start()
                info = published()
                self.assertEqual(start().wait(30), 0)
                self.assertEqual(published(), info)
                address.unlink()   # what the player's script does before it starts one
                self.assertEqual(start().wait(30), 0)
                self.assertEqual(published(), info)
                self.assertIsNone(first.poll())
                self.assertEqual(ready(info['base']), 200)
                self.assertFalse(list(data.glob('*.tmp')))
                first.kill()
                first.wait()
                start()
                self.assertEqual(ready(published(info['base'])['base']), 200)
            finally:
                for child in running:
                    child.kill()
                    child.wait()

    def test_stopped_while_writing(self):
        import subprocess
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        code = ('import sys; sys.path.insert(0, sys.argv[1]); import discover as d\n'
                'while True: d.save(d.Path(sys.argv[2]), ["æ" * 100] * 20000)')
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / 'cards.json'
            for wait in (0, .03, .07, .11, .17):
                child = subprocess.Popen([sys.executable, '-B', '-c', code, str(Path(d.__file__).parent), str(file)])
                try:
                    end = time.monotonic() + 30
                    while not file.exists() and time.monotonic() < end:
                        time.sleep(.01)
                    time.sleep(wait)
                finally:
                    child.kill()
                    child.wait()
                self.assertEqual(len(json.loads(file.read_bytes())), 20000)
            # A cache line cut off in the middle of a letter.
            with patch.object(d, 'DATA', Path(tmp)):
                (d.DATA / 'subjects.jsonl').write_bytes(b'{"a":[]}\n{"b":["\xc3')
                d.wiki_cache('subjects', {'c': []})
                self.assertEqual(d.wiki_cache('subjects'), {'a': [], 'c': []})


class Cloud(unittest.TestCase):
    """Google first, this PC as backup. No network: the opener is a stand-in."""
    KEY = 'not-a-real-key-123'
    BEST, OTHER = d.GOOGLE_MODELS
    friend, answered = Discovery.friend, Discovery.answered

    def setUp(self):
        from tempfile import TemporaryDirectory
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.keyfile = Path(tmp.name) / 'gemini.key'
        self.keyfile.write_text('\ufeff' + self.KEY + '\n', encoding='utf-8')
        self.e = d.Engine([example(i, f'Movie {chr(i+64)}') for i in range(1, 21)])
        self.addCleanup(self.e.fetchers.shutdown)
        self.addCleanup(self.e.channels.shutdown)
        self.e.friend = self.friend(['Movie J (2000)'], {'Movie J': 9})
        self.e.google = d.Google(self.keyfile)
        self.e.google.open = self.open
        self.sent, self.says = [], {}
        release = threading.Event()
        self.addCleanup(release.set)
        self.hang = lambda: release.wait(10)

    def open(self, request, timeout):
        """says[model]: names and years, an error to raise, or a function that gives either."""
        model = re.search(r'models/(.+?):', request.full_url)[1]
        self.sent.append((model, request))
        say = self.says[model]
        if callable(say):
            say = say()
        if isinstance(say, Exception):
            raise say
        titles = [dict(name=name, year=year, kind=(kind or ['movie'])[0], why=f'Because of {name} here.') for name, year, *kind in say]
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'text': json.dumps({'titles': titles})}]}}]}).encode())

    def busy(self, code, delay=None):
        details = [{'@type': 'x.RetryInfo', 'retryDelay': delay}] if delay else []
        return urllib.error.HTTPError('https://x', code, 'busy', {}, io.BytesIO(json.dumps({'error': {'details': details}}).encode()))

    def names(self, got):
        return [t['name'] for t in got['titles']]

    def text_sent(self, i=0):
        return json.loads(self.sent[i][1].data)['contents'][0]['parts'][0]['text']

    def test_best_model_wins_and_only_the_sentence_leaves(self):
        def later():
            time.sleep(.2)
            return [('Movie C', 1993), ('Nobody Has This', 1990), ('Movie B', 1992), ('Movie C', 1993)]
        self.says = {self.BEST: later, self.OTHER: [('Movie H', 1998)]}
        self.e.activity = {'history': {'tt7': [1, 0, 0]}, 'votes': {}}
        got = self.answered(self.e, 'something to think about')
        self.assertEqual(self.names(got)[:2], ['Movie C', 'Movie B'])   # Google's order; the unknown one is dropped
        self.assertEqual(got['titles'][0]['why'], 'Because of Movie C here')
        self.assertNotIn('Movie H', self.names(got)[:2])
        self.assertGreater(len(got['titles']), 2)   # ours fill the wall after them
        self.assertEqual(len(self.names(got)), len(set(self.names(got))))
        self.assertEqual(got['parts'], [dict(text='something to think about', ok=True)])
        self.assertEqual(self.e.resolve('Movie B (UK) (1992)'), 1)
        self.assertEqual(self.e.friend.asked, [])
        self.assertEqual({self.text_sent(0), self.text_sent(1)}, {'something to think about'})
        body = json.loads(self.sent[0][1].data)
        self.assertEqual(body['generationConfig']['thinkingConfig'], {'thinkingLevel': 'medium'})
        # Again, also after something new was said of a title: from memory.
        self.e.record('verdict', {'id': 'tt2', 'what': 'no'})
        again = self.answered(self.e, 'Something to  think about')
        self.assertEqual(self.names(again)[0], 'Movie C')
        self.assertNotIn('Movie B', self.names(again))
        self.assertEqual(len(self.sent), 2)

    def light_list(self, *titles):
        """A small light list of (number, name, year, kind, votes)."""
        import sqlite3
        self.e.db = sqlite3.connect(':memory:')
        self.addCleanup(self.e.db.close)
        self.e.db.execute('''CREATE TABLE titles(n INTEGER PRIMARY KEY, tt INT, name TEXT, original TEXT, year INT, kind TEXT,
            minutes INT, genres TEXT, rating REAL, votes INT, key TEXT, okey TEXT)''')
        self.e.db.execute('CREATE VIRTUAL TABLE words USING fts5(key)')
        self.e.db.executemany("INSERT INTO titles VALUES(NULL, ?, ?, NULL, ?, ?, 90, 'Drama', 7, ?, ?, NULL)",
                              [(tt, name, year, kind, votes, d.plain_name(name)) for tt, name, year, kind, votes in titles])

    def found(self, *args):
        x = self.e.resolve(*args)
        return int(self.e.row(x)['id'][2:])

    def test_the_kind_and_year_google_says(self):
        self.e.rows[0].update(anime=True, type='series', year=2004)
        self.e.rows[1].update(year=2003)
        self.light_list((91, 'Evil', 2022, 'movie', 5000), (92, 'Evil', 2024, 'movie', 90000),
                        (93, 'Love', 2015, 'movie', 90000), (94, 'Love', 2016, 'tvSeries', 5000),
                        (1, 'Monster', 2004, 'tvSeries', 10000), (2, 'Monster', 2003, 'movie', 20000),
                        (96, 'Rare', 2010, 'movie', 500), (97, 'Rare', 2011, 'movie', 9000))
        self.assertEqual(self.found('Evil (2022)', 'movie'), 91)
        self.assertEqual(self.found('Love (2015)', 'series'), 94)   # the kind before the year
        self.assertEqual(self.found('Monster (2004)', 'anime'), 1)
        self.assertEqual(self.found('Rare (2010)', 'movie'), 97)   # too few know the one of that very year
        # Without a kind, as before.
        self.assertEqual([self.found(n) for n in ('Evil (2022)', 'Love (2016)', 'Monster (2004)')], [92, 93, 2])
        # Google's kind goes along.
        asked = []
        self.e.resolve = lambda *args: asked.append(args)
        self.says = dict.fromkeys(d.GOOGLE_MODELS, [('Love', 2016, 'series')])
        self.e.db = None
        self.answered(self.e, 'love')
        self.assertIn(('Love (2016)', 'series'), asked)

    def test_short_spellings_only_when_the_full_one_finds_nothing(self):
        self.light_list((91, 'Salt & Pepper', 2005, 'movie', 90000), (92, 'Salt and Pepper', 2003, 'movie', 2000),
                        (93, 'House (US)', 2000, 'movie', 10), (94, 'House', 2000, 'movie', 90000))
        self.assertEqual(self.found('Salt and Pepper (2003)'), 92)
        self.assertEqual(self.found('Salt and Pepper (2005)'), 92)   # two years off counts, as before
        self.assertEqual(self.found('Salt and Pepper (2007)'), 91)
        self.assertEqual(self.found('House (US) (2000)'), 93)
        self.assertEqual(self.found('House (UK) (2000)'), 94)
        # With Google's kind both spellings are looked at, and the year chooses.
        self.assertEqual([self.found(f'Salt and Pepper ({y})', 'movie') for y in (2003, 2005)], [92, 91])

    def test_a_backup_answer_is_not_kept_once_google_is_back(self):
        def aged(say):
            self.e.jobs[self.e.sentence_key(say, {'say': say})].made -= 61
        self.says = dict.fromkeys(d.GOOGLE_MODELS, self.busy(503))
        say = 'a film on a farm'
        self.assertEqual(self.names(self.answered(self.e, say)), ['Movie J'])
        self.says = dict.fromkeys(d.GOOGLE_MODELS, [('Movie E', 1995)])
        self.assertEqual(self.names(self.answered(self.e, say)), ['Movie J'])   # still fresh
        aged(say)
        self.e.google.resting = dict.fromkeys(d.GOOGLE_MODELS, time.monotonic() + 60)
        self.assertEqual(self.names(self.answered(self.e, say)), ['Movie J'])   # Google still resting
        self.assertEqual(len(self.sent), 2)
        self.e.google.resting = {}
        self.assertEqual(self.names(self.answered(self.e, say))[0], 'Movie E')
        aged(say)
        self.assertEqual(self.names(self.answered(self.e, say))[0], 'Movie E')   # Google's own stays
        self.assertEqual(len(self.sent), 4)

    def test_filters_and_refusals_hold(self):
        self.says = dict.fromkeys(d.GOOGLE_MODELS, [('Movie B', 1992), ('Movie Q', 2007), ('Movie R', 2008), ('Movie S', 2009)])
        self.e.activity = {'votes': {'tt18': 'no'}}
        args = {'say': 'something quiet', 'from': '2000', 'genre': '-Horror,Mystery,<secret>', 'not': 'tt19'}
        got = self.e.answer('wall', args)
        while not got['ready']:
            got = self.e.answer('wall', args)
        self.assertEqual(self.names(got)[0], 'Movie Q')
        self.assertFalse({'Movie B', 'Movie R', 'Movie S'} & set(self.names(got)))
        self.assertTrue(all(t['year'] >= 2000 for t in got['titles']))
        self.assertEqual(self.text_sent(), 'something quiet (only Mystery, from 2000 or later)')   # Horror is not in this list

    def test_more_of_a_sentence(self):
        """What comes after Google's titles is near them or what was said, and Google is not asked again."""
        rows = [example(i, unlike(i)) for i in range(1, 131)]
        self.e = d.Engine(rows)
        self.addCleanup(self.e.fetchers.shutdown)
        self.addCleanup(self.e.channels.shutdown)
        self.e.friend, self.e.google = self.friend([], {}), d.Google(self.keyfile)
        self.e.google.open = self.open
        # 1 to 100 are near both of Google's, 101 to 120 only near one of them, the rest near none.
        self.e.similar = lambda key: d.np.array([*range(100), *(range(100, 120) if key == 'tt5' else ())], 'i')
        self.says = dict.fromkeys(d.GOOGLE_MODELS, [(unlike(5), 1995), (unlike(6), 1996)])
        self.e.activity = {'votes': {'tt9': 'no'}}
        there = [t['id'] for t in self.answered(self.e, 'something quiet')['titles']]
        self.assertEqual((there[:2], len(there)), (['tt5', 'tt6'], 40))
        asked = len(self.sent)
        for count in (40, 19, 0):
            got = self.e.answer('wall', {'say': 'something quiet', 'more': ','.join(there)})
            self.assertEqual((len(got['titles']), got['ready']), (count, True))
            there += [t['id'] for t in got['titles']]
        self.assertEqual(sorted(int(i[2:]) for i in there), [i for i in range(1, 101) if i != 9])
        self.assertEqual((len(self.sent), self.e.friend.asked), (asked, []))
        # The words are understood: 1 to 30 are known to be about something else, of 31 to 60 we know nothing, and the rest fits.
        for r in self.e.rows[:60]:
            r['tags'] = ['loud'] if int(r['id'][2:]) <= 30 else []
        self.e.reader = lambda: True
        self.e.sentence = lambda say: ([], [[('quiet', False)]])
        self.e.meaning = lambda phrase: (d.np.arange(130) >= 60, [], True)
        more = self.e.answer('wall', {'say': 'something quiet', 'more': 'tt5,tt6'})['titles']
        more += self.e.answer('wall', {'say': 'something quiet', 'more': ','.join(['tt5', 'tt6'] + [t['id'] for t in more])})['titles']
        self.assertEqual({int(t['id'][2:]) for t in more} - set(range(31, 121)), set())
        self.assertGreater(len(more), 70)

    def test_slow_best_and_both_failing(self):
        def hangs():
            self.hang()
            return []
        self.says = {self.BEST: hangs, self.OTHER: [('Movie D', 1994)]}
        with patch.object(d, 'PATIENCE', .3):
            began = time.monotonic()
            self.assertEqual(self.names(self.answered(self.e, 'one'))[0], 'Movie D')
            self.assertGreaterEqual(time.monotonic() - began, .3)
            # Neither in time: this PC, and nobody waits on the socket.
            self.says = dict.fromkeys(d.GOOGLE_MODELS, hangs)
            self.assertEqual(self.names(self.answered(self.e, 'a film on a farm'))[0], 'Movie J')
        # Both failed: this PC at once.
        self.says = {self.BEST: self.busy(503), self.OTHER: TimeoutError()}
        began = time.monotonic()
        self.assertEqual(self.names(self.answered(self.e, 'a film at sea'))[0], 'Movie J')
        self.assertLess(time.monotonic() - began, 2)
        # A failure is not remembered, also when nobody was waiting for it any more.
        replaced = threading.Event()
        replaced.set()
        self.e.google.ask('a film at night', replaced)
        end = time.monotonic() + 2
        while len(self.e.google.memory['a film at night'][1]) < 2 and time.monotonic() < end:
            time.sleep(.01)
        self.says = dict.fromkeys(d.GOOGLE_MODELS, [('Movie E', 1995)])
        for say in ('a film at sea', 'a film at night'):
            self.assertIsNotNone(self.e.google.ask(say, threading.Event()), say)

    def test_the_card_stays_free(self):
        warmed = []
        self.e.friend.warm = lambda: warmed.append(1)
        self.e.answer('wall', {'say': ''})
        self.assertEqual(warmed, [])
        self.e.google.resting = dict.fromkeys(d.GOOGLE_MODELS, time.monotonic() + 60)
        self.e.answer('wall', {'say': ''})
        end = time.monotonic() + 2
        while not warmed and time.monotonic() < end:
            time.sleep(.01)
        self.assertEqual(warmed, [1])
        self.assertEqual(self.e.answer('rest', {}), {'ok': True})

    def test_too_many_requests_rest(self):
        self.says = {self.BEST: self.busy(429, '37s'), self.OTHER: [('Movie D', 1994)]}
        self.answered(self.e, 'one')
        self.assertEqual(self.e.google.awake(), [self.OTHER])
        self.assertAlmostEqual(self.e.google.resting[self.BEST] - time.monotonic(), 37, delta=2)
        self.answered(self.e, 'two')
        self.assertEqual([m for m, _ in self.sent].count(self.BEST), 1)
        self.says[self.OTHER] = self.busy(429)
        self.answered(self.e, 'three')
        self.assertAlmostEqual(self.e.google.resting[self.OTHER] - time.monotonic(), 60, delta=2)
        asked = len(self.sent)
        self.assertEqual(self.names(self.answered(self.e, 'four on a farm'))[0], 'Movie J')
        self.assertEqual(len(self.sent), asked)

    def test_empty_list_is_no_wish(self):
        self.says = dict.fromkeys(d.GOOGLE_MODELS, [])
        got = self.answered(self.e, 'jkhgfd zxcv')
        self.assertEqual((got['titles'], got['parts']), ([], [dict(text='jkhgfd zxcv', ok=False)]))
        self.assertEqual(self.e.friend.asked, [])

    def test_the_key_stays_in_its_header(self):
        self.says = {self.BEST: ValueError('Invalid header value ' + self.KEY), self.OTHER: self.busy(403)}
        out = io.StringIO()
        with contextlib.redirect_stderr(out), contextlib.redirect_stdout(out):
            got = self.answered(self.e, 'a film on a farm')
        self.assertIn('ValueError', out.getvalue())
        self.assertNotIn(self.KEY, out.getvalue() + json.dumps(got))
        for _, request in self.sent:
            self.assertNotIn(self.KEY, request.full_url + request.data.decode())
            self.assertNotIn('X-goog-api-key', request.headers)   # a redirect would carry these along
            self.assertEqual(request.unredirected_hdrs['X-goog-api-key'], self.KEY)

    def test_without_a_key_nothing_is_sent(self):
        for google in (d.Google(), d.Google(self.keyfile.with_name('none'))):
            google.open = self.open
            self.e.google, self.e.jobs = google, {}
            self.assertEqual(self.names(self.answered(self.e, 'a film on a farm')), ['Movie J'])
        self.assertEqual(self.sent, [])


if __name__ == '__main__':
    unittest.main()
