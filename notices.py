"""Windows side of new episode notices: toast XML, poster cache, HKCU setup,
quiet check and opening an episode in Stremio Custom.

Never shows a real notice or changes registry/tasks when STREMIO_VIDEO_TEST
or STREMIO_VIDEO_NOTICES_FILE is set.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import winreg
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import news

AUMID = 'StremioVideo.Custom'
DISPLAY_NAME = 'Stremio Video'
AUMID_KEY = rf'Software\Classes\AppUserModelId\{AUMID}'
SCHEME_KEY = rf'Software\Classes\{news.SCHEME}'
STATE_NAME = 'notices.json'
IN_NAME = 'notices-in.json'
POSTERS_DIR = 'notices-posters'
QUIET = subprocess.CREATE_NO_WINDOW | subprocess.IDLE_PRIORITY_CLASS
SAFE_PART = re.compile(r'^[A-Za-z0-9._:-]+$')


def _test_file() -> Path | None:
    val = os.environ.get('STREMIO_VIDEO_NOTICES_FILE')
    return Path(val) if val else None


def _is_test_mode() -> bool:
    return bool(os.environ.get('STREMIO_VIDEO_TEST') or os.environ.get('STREMIO_VIDEO_NOTICES_FILE'))


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text('utf-8'))
    except (OSError, ValueError):
        return default


def notices_enabled(here: Path = HERE) -> bool:
    return _read_json(here / 'settings.json', {}).get('notices', True) is not False


def _pythonw() -> Path:
    exe = Path(sys.executable)
    pw = exe.with_name('pythonw.exe')
    return pw if pw.exists() else exe


def _icon_path(here: Path = HERE) -> str:
    for candidate in (here / 'logo.ico', here / 'Stremio Video.exe'):
        if candidate.exists():
            return str(candidate)
    exe = _read_json(here / 'notices-exe.json', {}).get('exe')
    if isinstance(exe, str) and Path(exe).exists():
        return exe
    return ''


def _stremio_exe(here: Path = HERE) -> Path | None:
    env_exe = os.environ.get('STREMIO_CUSTOM_EXE')
    if env_exe and Path(env_exe).is_file():
        return Path(env_exe)
    saved = _read_json(here / 'notices-exe.json', {}).get('exe')
    if isinstance(saved, str) and saved and Path(saved).is_file():
        return Path(saved)
    sibling = here / 'Stremio.exe'
    if sibling.is_file():
        return sibling
    return None


def registry_spec(here: Path = HERE, pythonw: Path | None = None) -> dict:
    """HKCU-only keys for our app name and our own URL scheme. Never touches stremio://."""
    pw = pythonw or _pythonw()
    script = here / 'notices.py'
    icon = _icon_path(here)
    aumid_values = {'DisplayName': DISPLAY_NAME, 'ShowInSettings': 1}
    if icon:
        aumid_values['IconUri'] = icon
    scheme = {
        SCHEME_KEY: {'': 'URL:Stremio Video', 'URL Protocol': ''},
        rf'{SCHEME_KEY}\shell\open\command': {'': f'"{pw}" "{script}" open "%1"'},
    }
    if icon:
        scheme[rf'{SCHEME_KEY}\DefaultIcon'] = {'': f'"{icon}",0'}
    return {AUMID_KEY: aumid_values, **scheme}


def _delete_tree(root, subkey: str) -> None:
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _delete_tree(root, rf'{subkey}\{child}')
        winreg.DeleteKey(root, subkey)
    except FileNotFoundError:
        pass


def register(wanted: bool, here: Path = HERE) -> bool:
    """Writes HKCU app name + stremio-video:// when wanted, removes them when off."""
    if _is_test_mode():
        tf = _test_file()
        if tf:
            _append_test_event(tf, {'kind': 'registry', 'wanted': bool(wanted), 'keys': registry_spec(here) if wanted else [AUMID_KEY, SCHEME_KEY]})
        return True
    if not wanted:
        _delete_tree(winreg.HKEY_CURRENT_USER, SCHEME_KEY)
        _delete_tree(winreg.HKEY_CURRENT_USER, AUMID_KEY)
        return True
    for subkey, values in registry_spec(here).items():
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, subkey, 0, winreg.KEY_SET_VALUE) as key:
            for name, val in values.items():
                kind = winreg.REG_DWORD if isinstance(val, int) else winreg.REG_SZ
                winreg.SetValueEx(key, name, 0, kind, val)
    return True


def build_toast_xml(notice: dict, poster_path: Path | None = None) -> str:
    """Builds Windows ToastGeneric XML with proper escaping."""
    launch = quoteattr(str(notice['url']))
    title = escape(str(notice['title']))
    body = escape(str(notice['body']))
    image = ''
    if poster_path is not None:
        uri = poster_path.resolve().as_uri()
        image = f'<image placement="appLogoOverride" src={quoteattr(uri)}/>'
    return (
        f'<toast activationType="protocol" launch={launch}>'
        f'<visual><binding template="ToastGeneric">'
        f'{image}<text>{title}</text><text>{body}</text>'
        f'</binding></visual></toast>'
    )


def _download_poster(url: str, here: Path = HERE) -> Path | None:
    if not url or not re.match(r'^https?://', url) or _is_test_mode():
        return None
    cache = here / POSTERS_DIR
    cache.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(url.encode('utf-8')).hexdigest()[:16]
    ext = '.png' if url.lower().split('?', 1)[0].endswith('.png') else '.jpg'
    target = cache / f'{digest}{ext}'
    if target.is_file() and target.stat().st_size > 0:
        return target
    try:
        import titles
        data = titles.curl(url, '-m', '15').stdout
        if not data or len(data) > 5_000_000:
            return None
        tmp = target.with_suffix(target.suffix + '.tmp')
        tmp.write_bytes(data)
        os.replace(tmp, target)
        return target
    except Exception:
        return None


def _append_test_event(path: Path, event: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(event, ensure_ascii=False) + '\n')


def show_windows(notice: dict, here: Path = HERE) -> bool:
    poster = _download_poster(notice.get('poster') or '', here)
    xml = build_toast_xml(notice, poster)
    tf = _test_file()
    if tf or _is_test_mode():
        if tf:
            _append_test_event(tf, {'kind': 'notice', 'aumid': AUMID, 'notice': notice, 'xml': xml})
        return True
    ps = (
        '[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;'
        '[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null;'
        '$xml = New-Object Windows.Data.Xml.Dom.XmlDocument;'
        '$xml.LoadXml($env:SV_TOAST_XML);'
        '$toast = [Windows.UI.Notifications.ToastNotification]::new($xml);'
        '[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:SV_TOAST_AUMID).Show($toast)'
    )
    env = dict(os.environ, SV_TOAST_XML=xml, SV_TOAST_AUMID=AUMID)
    res = subprocess.run(
        ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', ps],
        env=env,
        creationflags=QUIET,
        capture_output=True,
        timeout=20,
    )
    return res.returncode == 0


def quiet_now(here: Path = HERE) -> bool:
    """True while a video is playing in Stremio or another app fills the screen."""
    status = here / 'status.json'
    try:
        if time.time() - status.stat().st_mtime < 6:
            playing = _read_json(status, {}).get('playing') or {}
            if playing and not playing.get('paused'):
                return True
    except OSError:
        pass
    try:
        state = ctypes.c_int()
        if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0:
            # 2 = QUNS_BUSY, 3 = QUNS_RUNNING_D3D_FULL_SCREEN, 4 = QUNS_PRESENTATION_MODE
            if state.value in (2, 3, 4):
                return True
    except Exception:
        pass
    return False


def parse_open_link(raw_url: str) -> str | None:
    """Converts stremio-video://detail/series/ID[/VIDEO_ID] into stremio:///detail/series/..."""
    if not isinstance(raw_url, str) or not raw_url:
        return None
    try:
        parsed = urllib.parse.urlsplit(raw_url)
    except ValueError:
        return None
    if parsed.scheme.lower() != news.SCHEME:
        return None
    # Support both stremio-video://detail/series/... and stremio-video:///detail/series/...
    parts = [p for p in ([parsed.netloc] if parsed.netloc else []) + parsed.path.split('/') if p]
    if len(parts) not in (3, 4) or parts[0] != 'detail' or parts[1] != 'series':
        return None
    decoded = [urllib.parse.unquote(p) for p in parts[2:]]
    if not all(SAFE_PART.match(p) for p in decoded):
        return None
    encoded = '/'.join(urllib.parse.quote(p, safe='') for p in decoded)
    return f'stremio:///detail/series/{encoded}'


def open_link(raw_url: str, here: Path = HERE) -> bool:
    target = parse_open_link(raw_url)
    if not target:
        return False
    exe = _stremio_exe(here)
    tf = _test_file()
    if tf or _is_test_mode():
        if tf:
            _append_test_event(tf, {'kind': 'open', 'raw': raw_url, 'target': target, 'exe': str(exe) if exe else None})
        return True
    if exe is None:
        return False
    subprocess.Popen([str(exe), target], creationflags=QUIET, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def _fetch_windows(url: str):
    try:
        import titles
        return titles.get(url)
    except Exception:
        return None


def _watched_from_later(here: Path) -> dict[str, list[str]]:
    data = _read_json(here / 'later' / 'list.json', {})
    found: dict[str, list[str]] = {}
    for ep in data.get('episodes') or []:
        if not isinstance(ep, dict) or 'watched' not in ep:
            continue
        vid = ep.get('id')
        if isinstance(vid, str) and ':' in vid:
            sid = vid.split(':', 1)[0]
            found.setdefault(sid, []).append(vid)
    return found


def _save_exe(exe: str, here: Path) -> None:
    if not exe or not isinstance(exe, str):
        return
    path = here / 'notices-exe.json'
    old = _read_json(path, {})
    if old.get('exe') == exe:
        return
    try:
        news._write_json_atomic(path, {'exe': exe})
    except OSError:
        pass


def schedule_task(wanted: bool, here: Path = HERE) -> None:
    if _is_test_mode():
        tf = _test_file()
        if tf:
            _append_test_event(tf, {'kind': 'task', 'wanted': bool(wanted)})
        return
    task = 'Stremio Video new episodes'
    pw = _pythonw()
    order = (
        ['/Create', '/F', '/SC', 'HOURLY', '/MO', '3', '/TN', task, '/TR', f'"{pw}" "{here / "prepare.py"}" news']
        if wanted
        else ['/Delete', '/F', '/TN', task]
    )
    subprocess.run([Path(os.environ['SYSTEMROOT'], 'System32/schtasks.exe'), *order], creationflags=QUIET, capture_output=True)


def run_check(here: Path = HERE, *, handoff: dict | None = None, live: dict | None = None) -> list[dict]:
    if not notices_enabled(here):
        return []
    settings = _read_json(here / 'settings.json', {})
    if isinstance(handoff, dict) and isinstance(handoff.get('exe'), str):
        _save_exe(handoff['exe'], here)
    return news.check(
        here / STATE_NAME,
        extra_series=settings.get('follow') or {},
        live=live,
        watched=_watched_from_later(here),
        handoff=handoff,
        fetch=_fetch_windows,
        show=lambda notice: show_windows(notice, here),
        quiet=lambda: quiet_now(here),
        enabled=True,
    )


def main(what: str = 'check', *args) -> int:
    if what == 'open':
        return 0 if args and open_link(args[0], HERE) else 1
    if what == 'setup':
        wanted = (args[0] == 'yes') if args else notices_enabled(HERE)
        register(wanted, HERE)
        follow = bool(_read_json(HERE / 'settings.json', {}).get('follow'))
        schedule_task(wanted or follow, HERE)
        return 0
    if what == 'sync':
        name = args[0] if args else IN_NAME
        in_path = (HERE / name).resolve()
        if in_path.parent != HERE.resolve():
            return 1
        payload = _read_json(in_path, None)
        if name != IN_NAME:
            try:
                in_path.unlink()
            except OSError:
                pass
        if not isinstance(payload, dict):
            return 1
        if notices_enabled(HERE):
            register(True, HERE)
            run_check(HERE, handoff=payload, live=payload.get('live'))
        return 0
    if what == 'check':
        if notices_enabled(HERE):
            run_check(HERE)
        return 0
    return 1


if __name__ == '__main__':
    raise SystemExit(main(*sys.argv[1:]))
