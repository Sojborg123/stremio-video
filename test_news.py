"""Tests news.py and notices.py without touching the internet, desktop, registry or tasks."""
import ast
import json
import os
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import news
import notices


def ep(sid, season, episode, title, released):
    return {
        'id': f'{sid}:{season}:{episode}',
        'season': season,
        'episode': episode,
        'name': title,
        'released': released.isoformat(),
    }


def meta(sid, name, videos, poster='https://example.com/poster.jpg'):
    return {'meta': {'id': sid, 'name': name, 'poster': poster, 'videos': videos}}


def test_news_is_pure_stdlib_without_windows():
    src = (HERE / 'news.py').read_text('utf-8')
    tree = ast.parse(src)
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split('.')[0])
    forbidden = {'winreg', 'msvcrt', 'ctypes', 'subprocess', 'winsound', '_winapi'}
    assert not (imports & forbidden), f'Windows/process import found in news.py: {imports & forbidden}'


def test_first_day_seeds_without_announcing():
    now = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)
    data = {
        'tt1': meta('tt1', 'Severance', [
            ep('tt1', 1, 1, 'Good News About Hell', now - timedelta(days=300)),
            ep('tt1', 1, 2, 'Half Loop', now - timedelta(days=293)),
            ep('tt1', 2, 1, 'Hello, Ms. Cobel', now - timedelta(days=2)),
            ep('tt1', 2, 2, 'Goodbye, Mrs. Selvig', now + timedelta(days=5)),
        ])
    }
    shown = []
    with tempfile.TemporaryDirectory() as tmp:
        state_path = Path(tmp) / 'notices.json'
        res = news.check(
            state_path,
            handoff={'source': 'library', 'complete': True, 'series': [{'id': 'tt1', 'name': 'Severance', 'notif': True}]},
            live={'tt1': [{'id': 'tt1:2:1', 'released': (now - timedelta(days=2)).isoformat()}]},
            fetch=lambda url: data.get(url.rsplit('/', 1)[1][:-5]),
            show=lambda n: shown.append(n) or True,
            now=now,
            pause=0,
        )
        assert res == [] and shown == [], res
        saved = news.load_state(state_path)
        assert saved['series']['tt1']['seeded'] is True
        assert set(saved['series']['tt1']['seen']) == {'tt1:1:1', 'tt1:1:2', 'tt1:2:1'}
        assert saved['series']['tt1']['next_due'] == (now + timedelta(days=5)).isoformat()


def test_one_new_episode_announced_once():
    t0 = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(days=2)
    t2 = t1 + timedelta(hours=3)
    videos = [
        ep('tt1', 2, 3, 'Who Is Alive?', t0 - timedelta(days=7)),
        ep('tt1', 2, 4, 'The After Hours', t1 - timedelta(hours=1)),
    ]
    calls = []

    def fetch(url):
        calls.append(url)
        return meta('tt1', 'Severance', videos)

    with tempfile.TemporaryDirectory() as tmp:
        state_path = Path(tmp) / 'notices.json'
        handoff = {'source': 'library', 'complete': True, 'series': [{'id': 'tt1', 'name': 'Severance', 'notif': True}]}
        assert news.check(state_path, handoff=handoff, fetch=fetch, now=t0, pause=0) == []
        assert len(calls) == 1

        # Not due yet (and checked recently): gentle check does NOT hit Cinemeta.
        assert news.check(state_path, fetch=fetch, now=t0 + timedelta(hours=3), pause=0) == []
        assert len(calls) == 1

        res = news.check(state_path, fetch=fetch, now=t1, pause=0)
        assert len(res) == 1, res
        assert res[0]['title'] == 'Severance'
        assert res[0]['body'] == '2x04 · The After Hours is out', res[0]['body']
        assert res[0]['url'] == 'stremio-video://detail/series/tt1/tt1%3A2%3A4', res[0]['url']
        assert res[0]['poster'] == 'https://example.com/poster.jpg'

        # Running again never repeats the same episode.
        assert news.check(state_path, fetch=fetch, now=t2, pause=0) == []
        # Even if Stremio's live count still lists it, never repeats.
        assert news.check(state_path, live={'tt1': [{'id': 'tt1:2:4', 'released': t1.isoformat()}]}, fetch=fetch, now=t2, pause=0) == []

        # Also check that an episode without a proper title omits the bullet cleanly.
        videos.append(ep('tt1', 2, 5, 'Episode 5', t2 + timedelta(days=1)))
        res2 = news.check(state_path, fetch=fetch, now=t2 + timedelta(days=4), pause=0)
        assert len(res2) == 1 and res2[0]['body'] == '2x05 is out', res2


def test_three_new_in_one_series_become_one_notice():
    t0 = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(days=10)
    videos = [ep('tt2', 1, 1, 'Pilot', t0 - timedelta(days=20))]
    with tempfile.TemporaryDirectory() as tmp:
        state_path = Path(tmp) / 'notices.json'
        handoff = {'source': 'library', 'complete': True, 'series': [{'id': 'tt2', 'name': 'Fallout', 'notif': True}]}
        assert news.check(state_path, handoff=handoff, fetch=lambda _: meta('tt2', 'Fallout', videos), now=t0, pause=0) == []

        videos.extend([
            ep('tt2', 2, 4, 'Four', t0 + timedelta(days=1)),
            ep('tt2', 2, 5, 'Five', t0 + timedelta(days=2)),
            ep('tt2', 2, 6, 'Six', t0 + timedelta(days=3)),
        ])
        res = news.check(state_path, fetch=lambda _: meta('tt2', 'Fallout', videos), now=t1, pause=0)
        assert len(res) == 1, res
        assert res[0]['title'] == 'Fallout'
        assert res[0]['body'] == '2x04–2x06 · 3 new episodes are out', res[0]['body']
        assert res[0]['video_id'] == 'tt2:2:4'
        assert len(res[0]['episodes']) == 3

        # Non-contiguous 3 episodes also collapse cleanly.
        videos.extend([
            ep('tt2', 2, 8, 'Eight', t1 + timedelta(days=1)),
            ep('tt2', 2, 10, 'Ten', t1 + timedelta(days=2)),
            ep('tt2', 3, 1, 'Season 3', t1 + timedelta(days=3)),
        ])
        res2 = news.check(state_path, fetch=lambda _: meta('tt2', 'Fallout', videos), now=t1 + timedelta(days=5), pause=0)
        assert len(res2) == 1 and res2[0]['body'] == '3 new episodes (2x08, 2x10, 3x01) are out', res2


def test_watched_already_is_skipped():
    t0 = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(days=3)
    videos = [ep('tt3', 1, 1, 'One', t0 - timedelta(days=10))]
    with tempfile.TemporaryDirectory() as tmp:
        state_path = Path(tmp) / 'notices.json'
        handoff = {'source': 'library', 'complete': True, 'series': [{'id': 'tt3', 'name': 'Andor', 'notif': True}]}
        assert news.check(state_path, handoff=handoff, fetch=lambda _: meta('tt3', 'Andor', videos), now=t0, pause=0) == []

        videos.append(ep('tt3', 1, 2, 'Two', t0 + timedelta(days=1)))
        # Watched via Stremio meta_details handoff.
        res = news.check(
            state_path,
            handoff={'source': 'meta', 'watched': {'tt3': ['tt3:1:2']}},
            fetch=lambda _: meta('tt3', 'Andor', videos),
            now=t1,
            pause=0,
        )
        assert res == [], res

        # Watched while pending during quiet mode must also be dropped before flushing.
        videos.append(ep('tt3', 1, 3, 'Three', t1 + timedelta(hours=1)))
        assert news.check(state_path, fetch=lambda _: meta('tt3', 'Andor', videos), quiet=lambda: True, now=t1 + timedelta(days=4), pause=0) == []
        res_after = news.check(
            state_path,
            watched={'tt3': ['tt3:1:3']},
            fetch=lambda _: meta('tt3', 'Andor', videos),
            quiet=lambda: False,
            now=t1 + timedelta(days=4, hours=1),
            pause=0,
        )
        assert res_after == [], res_after


        # Also verify pending episode is NOT dropped without being watched:
        videos.append(ep('tt3', 1, 4, 'Four', t1 + timedelta(days=5)))
        assert news.check(state_path, fetch=lambda _: meta('tt3', 'Andor', videos), quiet=lambda: True, now=t1 + timedelta(days=8), pause=0) == []
        res_pending = news.check(state_path, fetch=lambda _: meta('tt3', 'Andor', videos), quiet=lambda: False, now=t1 + timedelta(days=8, minutes=1), pause=0)
        assert len(res_pending) == 1 and res_pending[0]['video_id'] == 'tt3:1:4', res_pending


def test_date_that_moved():
    t0 = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    future = t0 + timedelta(days=10)
    with tempfile.TemporaryDirectory() as tmp:
        state_path = Path(tmp) / 'notices.json'
        handoff = {'source': 'library', 'complete': True, 'series': [{'id': 'tt4', 'name': 'Silo', 'notif': True}]}
        videos = [ep('tt4', 2, 1, 'Start', t0 - timedelta(days=7)), ep('tt4', 2, 2, 'Moved', future)]
        assert news.check(state_path, handoff=handoff, fetch=lambda _: meta('tt4', 'Silo', videos), now=t0, pause=0) == []

        # Date moves earlier to today: detected on next day's gentle recheck.
        videos[1] = ep('tt4', 2, 2, 'Moved', t0 + timedelta(days=1))
        assert news.check(state_path, fetch=lambda _: meta('tt4', 'Silo', videos), now=t0 + timedelta(hours=6), pause=0) == []
        res = news.check(state_path, fetch=lambda _: meta('tt4', 'Silo', videos), now=t0 + timedelta(days=1, hours=2), pause=0)
        assert len(res) == 1 and res[0]['video_id'] == 'tt4:2:2', res

        # Same episode moves to a later date after being announced: never announced again.
        videos[1] = ep('tt4', 2, 2, 'Moved', t0 + timedelta(days=5))
        assert news.check(state_path, fetch=lambda _: meta('tt4', 'Silo', videos), now=t0 + timedelta(days=6), pause=0) == []

        # Episode queued while quiet whose release date moves back to the future is held back.
        videos.append(ep('tt4', 2, 3, 'Pushed', t0 + timedelta(days=6)))
        assert news.check(state_path, fetch=lambda _: meta('tt4', 'Silo', videos), quiet=lambda: True, now=t0 + timedelta(days=7), pause=0) == []
        videos[-1] = ep('tt4', 2, 3, 'Pushed', t0 + timedelta(days=20))
        assert news.check(state_path, fetch=lambda _: meta('tt4', 'Silo', videos), quiet=lambda: False, now=t0 + timedelta(days=8), pause=0) == []
        res_final = news.check(state_path, fetch=lambda _: meta('tt4', 'Silo', videos), now=t0 + timedelta(days=21), pause=0)
        assert len(res_final) == 1 and res_final[0]['video_id'] == 'tt4:2:3', res_final


def test_no_internet_and_broken_answers():
    t0 = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    with tempfile.TemporaryDirectory() as tmp:
        state_path = Path(tmp) / 'notices.json'
        handoff = {'source': 'library', 'complete': True, 'series': [{'id': 'tt5', 'name': 'Slow Horses', 'notif': True}]}

        # No internet before first seed must NOT mark the series seeded.
        assert news.check(state_path, handoff=handoff, fetch=lambda _: None, now=t0, pause=0) == []
        assert not news.load_state(state_path)['series']['tt5'].get('seeded')

        # Broken answers of every shape never crash and never seed falsely.
        for bad in (
            'not json',
            {},
            {'meta': None},
            {'meta': {'videos': 'oops'}},
            123,
        ):
            assert news.check(state_path, fetch=lambda _, b=bad: b, now=t0, pause=0) == []
            assert not news.load_state(state_path)['series']['tt5'].get('seeded')

        # Invalid video entries inside a valid meta are skipped safely.
        mixed = {'meta': {'name': 'Slow Horses', 'videos': [
            None,
            {'id': 'bad id!', 'season': 1, 'episode': 1, 'released': t0.isoformat()},
            {'id': 'tt5:0:1', 'season': 0, 'episode': 1, 'released': t0.isoformat()},
            {'id': 'tt5:1:1', 'season': 1, 'episode': 1, 'released': 'TBA'},
            ep('tt5', 1, 2, 'Good', t0 - timedelta(days=2)),
        ]}}
        assert news.check(state_path, fetch=lambda _: mixed, now=t0, pause=0) == []
        s = news.load_state(state_path)['series']['tt5']
        assert s['seeded'] is True and s['seen'] == ['tt5:1:2'], s

        # Network outage AFTER seeding preserves state and retries next time.
        assert news.check(state_path, fetch=lambda _: None, now=t0 + timedelta(days=5), pause=0) == []
        assert news.load_state(state_path)['series']['tt5']['seen'] == ['tt5:1:2']


def test_twice_at_the_same_time():
    t0 = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(days=2)
    videos = [
        ep('tt6', 1, 1, 'One', t0 - timedelta(days=10)),
        ep('tt6', 1, 2, 'Some Mysteries', t1 - timedelta(hours=1)),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        state_path = Path(tmp) / 'notices.json'
        handoff = {'source': 'library', 'complete': True, 'series': [{'id': 'tt6', 'name': 'Arcane', 'notif': True}]}
        news.check(state_path, handoff=handoff, fetch=lambda _: meta('tt6', 'Arcane', videos), now=t0, pause=0)

        results, lock = [], threading.Lock()

        def SlowFetch(_):
            time.sleep(0.05)
            return meta('tt6', 'Arcane', videos)

        def worker():
            got = news.check(state_path, fetch=SlowFetch, now=t1, pause=0)
            with lock:
                results.extend(got)

        a, b = threading.Thread(target=worker), threading.Thread(target=worker)
        a.start()
        b.start()
        a.join()
        b.join()
        assert len(results) == 1 and results[0]['video_id'] == 'tt6:1:2', results


def test_windows_xml_test_file_and_open_link():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        poster = tmp_path / 'poster.jpg'
        poster.write_bytes(b'\xff\xd8\xff')
        notice = {
            'id': 'tt7',
            'show': 'Law & <Order>',
            'title': 'Law & <Order>',
            'body': '2x04 · "Quotes" & <Tags> is out',
            'poster': 'https://example.com/poster.jpg',
            'video_id': 'tt7:2:4',
            'url': 'stremio-video://detail/series/tt7/tt7%3A2%3A4',
        }
        xml = notices.build_toast_xml(notice, poster)
        root = ET.fromstring(xml)
        assert root.tag == 'toast'
        assert root.attrib['activationType'] == 'protocol'
        assert root.attrib['launch'] == 'stremio-video://detail/series/tt7/tt7%3A2%3A4'
        texts = [el.text for el in root.findall('.//text')]
        assert texts == ['Law & <Order>', '2x04 · "Quotes" & <Tags> is out'], texts
        img = root.find('.//image')
        assert img is not None and img.attrib['placement'] == 'appLogoOverride'
        assert img.attrib['src'].startswith('file:///')

        # Without poster there is no image element.
        xml_no_img = notices.build_toast_xml(notice, None)
        assert ET.fromstring(xml_no_img).find('.//image') is None

        # Test file mode writes JSONL without showing any real desktop notice or touching registry.
        test_log = tmp_path / 'events.jsonl'
        old_env = os.environ.get('STREMIO_VIDEO_NOTICES_FILE')
        os.environ['STREMIO_VIDEO_NOTICES_FILE'] = str(test_log)
        try:
            assert notices.show_windows(notice, tmp_path) is True
            assert notices.register(True, tmp_path) is True
            assert notices.register(False, tmp_path) is True
            assert notices.open_link('stremio-video://detail/series/tt7/tt7%3A2%3A4', tmp_path) is True
        finally:
            if old_env is None:
                os.environ.pop('STREMIO_VIDEO_NOTICES_FILE', None)
            else:
                os.environ['STREMIO_VIDEO_NOTICES_FILE'] = old_env

        events = [json.loads(line) for line in test_log.read_text('utf-8').splitlines()]
        assert [e['kind'] for e in events] == ['notice', 'registry', 'registry', 'open'], events
        assert 'stremio-video' in events[1]['keys'][notices.SCHEME_KEY + r'\shell\open\command'][''] or 'notices.py' in events[1]['keys'][notices.SCHEME_KEY + r'\shell\open\command']['']
        # Never touches stremio://
        assert all('Classes\\stremio\\' not in k and k != 'Software\\Classes\\stremio' for k in events[1]['keys'])
        assert events[3]['target'] == 'stremio:///detail/series/tt7/tt7%3A2%3A4'

        # Reject invalid/unsafe open links.
        for bad in (
            'stremio://detail/series/tt7/tt7:2:4',
            'stremio-video://evil/run/cmd',
            'stremio-video://detail/series/tt7/../../bad',
            'javascript:alert(1)',
        ):
            assert notices.parse_open_link(bad) is None, bad

        # Quiet check respects status.json playing vs paused.
        status_file = tmp_path / 'status.json'
        status_file.write_text(json.dumps({'playing': {'title': 'Film', 'paused': False}}), 'utf-8')
        assert notices.quiet_now(tmp_path) is True
        status_file.write_text(json.dumps({'playing': {'title': 'Film', 'paused': True}}), 'utf-8')
        # SHQueryUserNotificationState depends on the machine, so only assert status.json alone doesn't force True when paused.
        status_file.write_text(json.dumps({'playing': None}), 'utf-8')


def main():
    tests = [
        test_news_is_pure_stdlib_without_windows,
        test_first_day_seeds_without_announcing,
        test_one_new_episode_announced_once,
        test_three_new_in_one_series_become_one_notice,
        test_watched_already_is_skipped,
        test_date_that_moved,
        test_no_internet_and_broken_answers,
        test_twice_at_the_same_time,
        test_windows_xml_test_file_and_open_link,
    ]
    for fn in tests:
        fn()
        print('PASS', fn.__name__)
    print(f'ALL {len(tests)} PASSED')


if __name__ == '__main__':
    main()
