"""Decides which new episodes of followed series deserve a notice.

Pure standard library, no Windows code: the Mac build uses this too, and only
the showing differs per platform. State is kept in notices.json and holds only
public series IDs, names, poster URLs, episode info and seen/watched IDs.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import quote

CATALOGUE = 'https://v3-cinemeta.strem.io'
SCHEME = 'stremio-video'
LOCK_STALE = 120.0
RECHECK_SOON = timedelta(days=1)
RECHECK_LATER = timedelta(days=3)
SOON_WINDOW = timedelta(days=14)
DEFAULT_PAUSE = 0.3
MAX_FETCH = 40
USER_AGENT = 'stremio-video-notices/1.0'
SAFE_ID = re.compile(r'^[A-Za-z0-9._:-]+$')


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_time(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def default_fetch(url: str, timeout: float = 20.0):
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except (OSError, urllib.error.URLError, ValueError):
        return None


def _read_json(path: Path, default):
    for attempt in range(20):
        try:
            text = path.read_text('utf-8')
            data = json.loads(text)
            return data
        except FileNotFoundError:
            return default
        except (OSError, ValueError):
            if attempt == 19:
                return default
            time.sleep(0.02)
    return default


def _write_json_atomic(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_name(f'{path.name}.{os.getpid()}.tmp')
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    try:
        with open(draft, 'w', encoding='utf-8', newline='\n') as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(50):
            try:
                os.replace(draft, path)
                return
            except PermissionError:
                if attempt == 49:
                    raise
                time.sleep(0.02)
    finally:
        try:
            draft.unlink()
        except OSError:
            pass


@contextmanager
def file_lock(lock_path: Path, timeout: float = 15.0):
    """Cross-platform exclusive lock using atomic file creation."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    fd = None
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f'{os.getpid()}'.encode('ascii'))
            break
        except FileExistsError:
            try:
                age = time.time() - lock_path.stat().st_mtime
                if age > LOCK_STALE:
                    lock_path.unlink()
                    continue
            except OSError:
                continue
            if time.monotonic() >= deadline:
                raise TimeoutError(f'lock busy: {lock_path}')
            time.sleep(0.05)
    try:
        yield
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            lock_path.unlink()
        except OSError:
            pass


def empty_state() -> dict:
    return {'version': 1, 'initialized': False, 'series': {}, 'pending': {}}


def load_state(state_path: Path) -> dict:
    data = _read_json(state_path, None)
    if not isinstance(data, dict):
        return empty_state()
    series = data.get('series')
    pending = data.get('pending')
    return {
        'version': 1,
        'initialized': bool(data.get('initialized')),
        'series': series if isinstance(series, dict) else {},
        'pending': pending if isinstance(pending, dict) else {},
    }


def save_state(state_path: Path, state: dict) -> None:
    _write_json_atomic(state_path, state)


def _ep_num(video: dict) -> tuple[int, int]:
    try:
        season = int(video.get('season') or 0)
        ep = int(video.get('episode') if video.get('episode') is not None else (video.get('number') or 0))
    except (TypeError, ValueError):
        return 0, 0
    return season, ep


def _parse_video(video: dict) -> dict | None:
    if not isinstance(video, dict):
        return None
    vid = video.get('id')
    if not isinstance(vid, str) or not vid or not SAFE_ID.match(vid):
        return None
    season, episode = _ep_num(video)
    if season <= 0 or episode <= 0:
        return None
    released = parse_time(video.get('released'))
    if released is None:
        return None
    title = video.get('name') or video.get('title') or ''
    if not isinstance(title, str):
        title = ''
    title = title.strip()
    return {
        'id': vid,
        'season': season,
        'episode': episode,
        'title': title,
        'released': iso(released),
        '_dt': released,
    }


def parse_meta(payload, series_id: str) -> dict | None:
    """Extracts clean series info and episode list from a Cinemeta response."""
    if not isinstance(payload, dict):
        return None
    meta = payload.get('meta')
    if not isinstance(meta, dict):
        return None
    videos_raw = meta.get('videos')
    if videos_raw is None:
        videos_raw = []
    if not isinstance(videos_raw, list):
        return None
    videos = []
    for raw in videos_raw:
        ep = _parse_video(raw)
        if ep is not None:
            videos.append(ep)
    videos.sort(key=lambda e: (e['season'], e['episode'], e['id']))
    name = meta.get('name') if isinstance(meta.get('name'), str) else ''
    poster = meta.get('poster') if isinstance(meta.get('poster'), str) else ''
    return {'id': series_id, 'name': name.strip(), 'poster': poster.strip(), 'videos': videos}


def ep_code(ep: dict) -> str:
    return f"{int(ep['season'])}x{int(ep['episode']):02d}"


def _clean_title(ep: dict) -> str:
    title = (ep.get('title') or '').strip()
    if not title:
        return ''
    if re.fullmatch(r'episode\s+\d+', title, re.I):
        return ''
    return title


def _contiguous(eps: list[dict]) -> bool:
    if len(eps) < 2:
        return True
    season = eps[0]['season']
    return all(e['season'] == season for e in eps) and all(
        eps[i]['episode'] == eps[i - 1]['episode'] + 1 for i in range(1, len(eps))
    )


def format_body(episodes: list[dict]) -> str:
    """Formats one or more new episodes for one series in plain English."""
    eps = sorted(episodes, key=lambda e: (e['season'], e['episode'], e['id']))
    if len(eps) == 1:
        ep = eps[0]
        title = _clean_title(ep)
        return f"{ep_code(ep)} · {title} is out" if title else f"{ep_code(ep)} is out"
    if len(eps) == 2:
        return f"{ep_code(eps[0])} and {ep_code(eps[1])} are out"
    if _contiguous(eps):
        return f"{ep_code(eps[0])}–{ep_code(eps[-1])} · {len(eps)} new episodes are out"
    listed = ', '.join(ep_code(e) for e in eps[:3])
    more = ', …' if len(eps) > 3 else ''
    return f"{len(eps)} new episodes ({listed}{more}) are out"


def make_link(series_id: str, video_id: str) -> str:
    return f"{SCHEME}://detail/series/{quote(series_id, safe='')}/{quote(video_id, safe='')}"


def _series_entry(state: dict, series_id: str) -> dict:
    entry = state['series'].get(series_id)
    if not isinstance(entry, dict):
        entry = {}
        state['series'][series_id] = entry
    entry.setdefault('name', '')
    entry.setdefault('poster', '')
    entry.setdefault('notif', True)
    entry.setdefault('seeded', False)
    entry.setdefault('seen', [])
    entry.setdefault('watched', [])
    if not isinstance(entry['seen'], list):
        entry['seen'] = []
    if not isinstance(entry['watched'], list):
        entry['watched'] = []
    return entry


def _add_unique(target: list[str], items: Iterable[str]) -> None:
    have = set(target)
    for item in items:
        if isinstance(item, str) and item and item not in have:
            target.append(item)
            have.add(item)


def _strip_private(ep: dict) -> dict:
    return {k: v for k, v in ep.items() if not k.startswith('_')}


def _is_due(entry: dict, now: datetime, has_live_new: bool) -> bool:
    if has_live_new:
        return True
    if not entry.get('seeded'):
        return True
    next_due = parse_time(entry.get('next_due'))
    if next_due is not None and next_due <= now:
        return True
    last_checked = parse_time(entry.get('last_checked'))
    if last_checked is None:
        return True
    interval = RECHECK_SOON if (next_due is not None and next_due - now <= SOON_WINDOW) else RECHECK_LATER
    return now - last_checked >= interval


def _safe_parse_live_id(video_id: str) -> tuple[int, int] | None:
    parts = video_id.split(':')
    if len(parts) >= 3:
        try:
            s, e = int(parts[-2]), int(parts[-1])
            if s > 0 and e > 0:
                return s, e
        except ValueError:
            pass
    return None


def _build_notice(series_id: str, entry: dict, episodes: list[dict]) -> dict:
    eps = sorted((_strip_private(e) for e in episodes), key=lambda e: (e['season'], e['episode'], e['id']))
    show = (entry.get('name') or series_id).strip()
    first = eps[0]
    return {
        'id': series_id,
        'show': show,
        'title': show,
        'body': format_body(eps),
        'poster': entry.get('poster') or '',
        'video_id': first['id'],
        'episodes': eps,
        'url': make_link(series_id, first['id']),
    }


def _reconcile_watched_and_off(state: dict) -> None:
    for series_id, bucket in list(state['pending'].items()):
        entry = state['series'].get(series_id)
        if not isinstance(entry, dict) or entry.get('notif') is False or not isinstance(bucket, dict):
            state['pending'].pop(series_id, None)
            continue
        watched = set(entry.get('watched') or ())
        seen = set(entry.get('seen') or ())
        for vid in list(bucket):
            if vid in watched or vid in seen:
                bucket.pop(vid, None)
                if vid in watched and vid not in seen:
                    entry.setdefault('seen', []).append(vid)
                    seen.add(vid)
        if not bucket:
            state['pending'].pop(series_id, None)


def apply_handoff(state: dict, payload: dict) -> None:
    """Applies the non-account list handed over from Stremio's page."""
    if not isinstance(payload, dict):
        return
    series_list = payload.get('series')
    if isinstance(series_list, list):
        replace_all = payload.get('source') == 'library' and payload.get('complete') is not False
        seen_ids = set()
        for raw in series_list:
            if not isinstance(raw, dict):
                continue
            sid = raw.get('id')
            if not isinstance(sid, str) or not sid or not SAFE_ID.match(sid):
                continue
            seen_ids.add(sid)
            entry = _series_entry(state, sid)
            if isinstance(raw.get('name'), str) and raw['name'].strip():
                entry['name'] = raw['name'].strip()
            if isinstance(raw.get('poster'), str) and raw['poster'].strip():
                entry['poster'] = raw['poster'].strip()
            if 'notif' in raw:
                entry['notif'] = bool(raw['notif'])
                entry['from_library'] = True
        if replace_all:
            for sid, entry in state['series'].items():
                if entry.get('from_library') and sid not in seen_ids:
                    entry['notif'] = False

    watched_map = payload.get('watched')
    if isinstance(watched_map, dict):
        for sid, ids in watched_map.items():
            if not isinstance(sid, str) or not SAFE_ID.match(sid) or not isinstance(ids, list):
                continue
            entry = _series_entry(state, sid)
            _add_unique(entry['watched'], (i for i in ids if isinstance(i, str) and SAFE_ID.match(i)))
    _reconcile_watched_and_off(state)


def check(
    state_path: Path,
    *,
    extra_series: dict | None = None,
    live: dict | None = None,
    watched: dict | None = None,
    handoff: dict | None = None,
    fetch: Callable[[str], object] | None = None,
    show: Callable[[dict], bool] | None = None,
    quiet: Callable[[], bool] | None = None,
    now: datetime | None = None,
    pause: float = DEFAULT_PAUSE,
    max_fetch: int = MAX_FETCH,
    enabled: bool = True,
) -> list[dict]:
    """Checks tracked series for new episodes and returns notices shown now.

    - First run for a series seeds all already-released episodes without notifying.
    - Watched episodes and previously announced episodes are never notified.
    - Multiple new episodes of one series collapse into a single notice.
    - When quiet() is True, new episodes are queued in state['pending'] and shown later.
    - Network failures or broken responses leave that series untouched for retry.
    """
    if not enabled:
        return []
    fetch_fn = fetch or default_fetch
    now_dt = parse_time(now) or utc_now()
    lock_path = state_path.with_name(f'{state_path.name}.lock')

    with file_lock(lock_path):
        state = load_state(state_path)
        if handoff is not None:
            apply_handoff(state, handoff)

        # Merge Watch-later followed series from settings.json (read-only view).
        if isinstance(extra_series, dict):
            for sid, info in extra_series.items():
                if not isinstance(sid, str) or not SAFE_ID.match(sid) or not isinstance(info, dict):
                    continue
                entry = _series_entry(state, sid)
                if not entry['name'] and isinstance(info.get('show'), str):
                    entry['name'] = info['show'].strip()
                if not entry.get('from_library'):
                    entry['notif'] = True

        # Merge extra watched episode IDs (e.g. from later/list.json or caller).
        if isinstance(watched, dict):
            for sid, ids in watched.items():
                if not isinstance(sid, str) or not SAFE_ID.match(sid) or not isinstance(ids, (list, set, tuple)):
                    continue
                entry = _series_entry(state, sid)
                _add_unique(entry['watched'], (i for i in ids if isinstance(i, str) and SAFE_ID.match(i)))

        # Normalise live notifications handed over from Stremio's ctx.notifications.items.
        live_map: dict[str, list[dict]] = {}
        if isinstance(live, dict):
            for sid, items in live.items():
                if not isinstance(sid, str) or not SAFE_ID.match(sid) or not isinstance(items, list):
                    continue
                entry = _series_entry(state, sid)
                if entry.get('notif') is False:
                    continue
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    vid = item.get('id') or item.get('videoId')
                    if not isinstance(vid, str) or not SAFE_ID.match(vid):
                        continue
                    rel = parse_time(item.get('released') or item.get('videoReleased'))
                    if rel is not None and rel > now_dt:
                        continue
                    live_map.setdefault(sid, []).append({'id': vid, 'released': iso(rel) if rel else iso(now_dt)})

        active_ids = [
            sid for sid, entry in state['series'].items()
            if isinstance(entry, dict) and entry.get('notif') is not False
        ]

        # Decide which series to query from Cinemeta (live-new first, then oldest checked).
        def has_unseen_live(sid: str) -> bool:
            entry = state['series'][sid]
            known = set(entry.get('seen') or ()) | set(entry.get('watched') or ()) | set((state['pending'].get(sid) or {}).keys())
            return any(item['id'] not in known for item in live_map.get(sid, ()))

        to_fetch = []
        for sid in active_ids:
            entry = state['series'][sid]
            if not sid.startswith('tt'):
                continue
            if _is_due(entry, now_dt, has_unseen_live(sid)):
                priority = (0 if has_unseen_live(sid) else 1, entry.get('last_checked') or '')
                to_fetch.append((priority, sid))
        to_fetch.sort()
        to_fetch = [sid for _, sid in to_fetch[:max_fetch]]

        for idx, sid in enumerate(to_fetch):
            if idx > 0 and pause > 0:
                time.sleep(pause)
            entry = state['series'][sid]
            url = f'{CATALOGUE}/meta/series/{quote(sid, safe="")}.json'
            meta = parse_meta(fetch_fn(url), sid)
            if meta is None:
                # No internet or broken answer: leave entry intact so the next run retries.
                continue

            if meta['name']:
                entry['name'] = meta['name']
            if meta['poster']:
                entry['poster'] = meta['poster']
            entry['last_checked'] = iso(now_dt)

            released_now = [ep for ep in meta['videos'] if ep['_dt'] <= now_dt]
            upcoming = [ep['_dt'] for ep in meta['videos'] if ep['_dt'] > now_dt]
            entry['next_due'] = iso(min(upcoming)) if upcoming else None

            if not entry.get('seeded'):
                _add_unique(entry['seen'], (ep['id'] for ep in released_now))
                _add_unique(entry['seen'], (item['id'] for item in live_map.get(sid, ())))
                entry['seeded'] = True
                state['pending'].pop(sid, None)
                continue

            # If a previously queued episode's release date moved back into the future, hold it back.
            released_ids = {ep['id'] for ep in released_now}
            upcoming_ids = {ep['id'] for ep in meta['videos'] if ep['_dt'] > now_dt}
            bucket = state['pending'].get(sid)
            if isinstance(bucket, dict):
                for vid in list(bucket):
                    if vid in upcoming_ids:
                        bucket.pop(vid, None)
                if not bucket:
                    state['pending'].pop(sid, None)

            known = set(entry['seen']) | set(entry['watched']) | set((state['pending'].get(sid) or {}).keys())
            fresh = [ep for ep in released_now if ep['id'] not in known and ep['id'] in released_ids]
            if fresh:
                bucket = state['pending'].setdefault(sid, {})
                for ep in fresh:
                    bucket[ep['id']] = _strip_private(ep)

        # Fallback for non-tt series or live items whose metadata fetch failed:
        # still seed on first day so we never announce a back catalogue!
        for sid, items in live_map.items():
            entry = state['series'].get(sid)
            if not isinstance(entry, dict) or entry.get('notif') is False:
                continue
            if not entry.get('seeded'):
                if sid.startswith('tt') and sid in to_fetch:
                    # Wait for a working Cinemeta fetch before seeding a tt series from scratch.
                    continue
                _add_unique(entry['seen'], (item['id'] for item in items))
                entry['seeded'] = True
                continue
            known = set(entry['seen']) | set(entry['watched']) | set((state['pending'].get(sid) or {}).keys())
            for item in items:
                vid = item['id']
                if vid in known:
                    continue
                se = _safe_parse_live_id(vid)
                if se is None:
                    continue
                state['pending'].setdefault(sid, {})[vid] = {
                    'id': vid,
                    'season': se[0],
                    'episode': se[1],
                    'title': '',
                    'released': item['released'],
                }

        state['initialized'] = True
        _reconcile_watched_and_off(state)

        shown: list[dict] = []
        if not (quiet and quiet()):
            for sid in sorted(list(state['pending'])):
                bucket = state['pending'].get(sid)
                entry = state['series'].get(sid)
                if not isinstance(bucket, dict) or not bucket or not isinstance(entry, dict):
                    state['pending'].pop(sid, None)
                    continue
                notice = _build_notice(sid, entry, list(bucket.values()))
                ok = True
                if show is not None:
                    try:
                        ok = show(notice) is not False
                    except Exception:
                        ok = False
                if ok:
                    _add_unique(entry['seen'], bucket.keys())
                    state['pending'].pop(sid, None)
                    shown.append(notice)

        save_state(state_path, state)
        return shown
