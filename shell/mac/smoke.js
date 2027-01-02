// Appended only to the runner's copy after the disk image is sealed.
if (window === top && /^https?:/.test(location.protocol)) {
    const base = 'http://127.0.0.1:9378';
    const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

    // ---- what the page does, for work/logs: the first words of each kind, never the state of the account
    const lines = [], seen = {};
    const note = (kind, text) => {
        seen[kind] = (seen[kind] || 0) + 1;
        if (seen[kind] <= 12) lines.push(`${(performance.now() / 1000).toFixed(1)} ${kind} ${String(text).slice(0, 300)}\n`);
    };
    setInterval(() => { if (lines.length) fetch(base + '/log', { method: 'POST', body: lines.splice(0).join('') }).catch(() => {}); }, 500);
    addEventListener('error', e => note('error', e.message + ' ' + e.filename + ':' + e.lineno));
    addEventListener('unhandledrejection', e => note('rejection', e.reason?.message || JSON.stringify(e.reason)));
    addEventListener('hashchange', () => note('place', location.hash.slice(0, 20)));
    for (const level of ['error', 'warn']) {
        const real = console[level];
        console[level] = (...args) => { note('console-' + level, args.map(a => a?.message || (typeof a === 'object' ? JSON.stringify(a) : a)).join(' ')); real.apply(console, args); };
    }
    const props = {};   // the last value of each property of the player
    const webview = chrome.webview, post = webview.postMessage;
    webview.postMessage = text => {
        const args = JSON.parse(text).args || [];
        note('> ' + args[0] + ' ' + (Array.isArray(args[1]) ? args[1][0] : args[1]), text);
        return post.call(webview, text);
    };
    webview.addEventListener('message', e => {
        const args = JSON.parse(e.data).args || [], prop = args[1];
        if (prop?.name) props[prop.name] = prop.data;
        note('< ' + args[0] + ' ' + (prop?.name || ''), e.data);
    });

    addEventListener('load', async () => {
        const shot = async name => { await wait(1800); await fetch(base + '/' + name); };
        const until = async (check, seconds = 32) => {
            for (let i = 0; i < seconds * 5; i++) {
                if (await check()) return;
                await wait(200);
            }
            throw Error('timeout');
        };
        const key = async (key, code) => {
            for (const type of ['keydown', 'keyup']) {
                document.body.dispatchEvent(new KeyboardEvent(type, { key, code, bubbles: true, cancelable: true }));
                await wait(60);
            }
        };
        const watch = async () => {
            const player = await core.getState('player'), server = await core.getState('streaming_server');
            note('state', JSON.stringify({ stream: player.stream?.type, selected: !!player.selected, meta: player.metaItem?.type, server: server.settings?.type,
                time: props['time-pos'], video: !!props['video-params'], cache: props['paused-for-cache'], idle: props['core-idle'], version: props['mpv-version'],
                text: document.querySelector('[class*="player-container"]')?.innerText.slice(0, 80) }));
        };
        const play = stream => {
            location.hash = '#/player/' + [stream, base + '/manifest.json', 'https://v3-cinemeta.strem.io/manifest.json',
                'movie', 'tt1160419', 'tt1160419'].map(encodeURIComponent).join('/');
        };
        let step = 'startup';
        try {
            await until(() => {
                if (location.hash.startsWith('#/intro')) location.hash = '#/';
                return window.stremioVideo?.connected() && window.core?.encodeStream && document.querySelector('nav, [class*="nav-bar"]');
            }).catch(e => { if (!window.core?.encodeStream) throw e; note('connected', 'our scripts do not answer'); });
            await shot('home');
            step = 'discovery';
            location.hash = '#/discover?view=tonight';
            await until(() => document.querySelector('.svf-find') && window.stremioFind?.base).then(async () => {
                if (!(await fetch(window.stremioFind.base + '/ready')).ok) throw Error('Find did not answer');
                await shot('find');
            }).catch(e => note('find', e.message));
            step = 'details';
            const transportUrl = base + '/manifest.json';
            const manifest = await (await fetch(transportUrl)).json();
            await core.dispatch({ action: 'Ctx', args: { action: 'InstallAddon', args: {
                transportUrl, manifest, flags: { official: false, protected: false }
            } } });
            location.hash = '#/detail/movie/tt1160419/tt1160419';
            await until(() => document.body.innerText.includes('Local test'));
            await shot('title');
            step = 'playback';
            const { streams } = await (await fetch(base + '/stream/movie/tt1160419.json')).json();
            const watching = setInterval(() => watch().catch(e => note('state', e.message)), 4000);
            play(await core.encodeStream(streams[0]));
            await until(() => props['time-pos'] > 1, 110);
            await shot('playing');
            step = 'pause';
            await key(' ', 'Space');
            await until(() => props.pause === true, 10);
            const at = props['time-pos'];
            await shot('paused');
            if (Math.abs(props['time-pos'] - at) > 0.5) throw Error('it went on');
            step = 'jump';
            await key('ArrowRight', 'ArrowRight');
            await until(() => props['time-pos'] > at + 5, 10);
            await key(' ', 'Space');
            await until(() => props.pause === false && props['time-pos'] > at + 7, 15);
            await shot('jumped');
            step = 'subtitles';
            await key('s', 'KeyS');
            await until(() => document.querySelector('[class*="subtitles-menu-co"], [class*="subtitles-sheet"]'), 10);
            await shot('subtitles');
            step = 'broken';
            location.hash = '#/detail/movie/tt1160419/tt1160419';
            await wait(2000);
            delete seen.state;
            play(await core.encodeStream(streams[1]));
            await wait(45000);   // longer than we look for another version
            clearInterval(watching);
            await shot('broken');
        } catch (e) { note('failed', step + ' ' + e.message); await wait(600); await shot('failed-' + step); }
    });
}
