// Appended only to the runner's copy after the disk image is sealed.
addEventListener('load', async () => {
    if (window !== top || !/^https?:/.test(location.protocol)) return;
    const base = 'http://127.0.0.1:9378';
    const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
    const shot = async name => { await wait(1800); await fetch(base + '/' + name); };
    const until = async check => {
        for (let i = 0; i < 160; i++) {
            if (check()) return;
            await wait(200);
        }
        throw Error('timeout');
    };
    let step = 'startup';
    try {
        await until(() => {
            if (location.hash.startsWith('#/intro')) location.hash = '#/';
            return window.stremioVideo?.connected() && window.core?.encodeStream && document.querySelector('nav, [class*="nav-bar"]');
        });
        await shot('home');
        step = 'discovery';
        location.hash = '#/discover?view=tonight';
        await until(() => document.querySelector('.svf-find') && window.stremioFind?.base);
        const ready = await fetch(window.stremioFind.base + '/ready');
        if (!ready.ok) throw Error('Find did not answer');
        await shot('find');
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
        const stream = await core.encodeStream(streams[0]);
        let played = false;
        chrome.webview.addEventListener('message', e => {
            const prop = JSON.parse(e.data).args?.[1];
            if (prop?.name === 'time-pos' && prop.data > 1) played = true;
        });
        location.hash = '#/player/' + [stream, transportUrl, 'https://v3-cinemeta.strem.io/manifest.json',
            'movie', 'tt1160419', 'tt1160419'].map(encodeURIComponent).join('/');
        await until(() => played);
        await shot('playing');
    } catch { await shot('failed-' + step); }
});
