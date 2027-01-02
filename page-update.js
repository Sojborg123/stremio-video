// New versions of Stremio Custom: Stremio's own banner tells of one, and Stremio closes once it is loaded. update.lua and update.py do the rest. page.js comes first.
(() => {
    const sv = window.stremioVideo;
    if (!sv || !sv.h) return;
    const webview = window.chrome.webview, KEY = 'stremioVideoUpdate';
    // Not the one for a new version of Stremio's page, which looks the same
    const banner = () => document.querySelector('[role="status"][class*="update-banner"]:not([class*="web-update-banner"] *)');
    let closing = false, said = 0, styled = false;

    const check = () => {
        const { ready, doing, say } = sv.told().update || {};
        if (!styled && document.head) { styled = true; document.head.append(sv.h('style', {}, '.sv-set [data-row="update.news"] p { white-space: pre-line; }')); }
        if (sv.parts(location.hash).name === 'player') return;   // never during a film
        if (say && say.n > said) { said = say.n; sv.note(say.text, 10); sv.ask('update', { heard: say.n }); }
        if (doing === 'ready' && !closing) { closing = true; webview.postMessage(JSON.stringify({ id: 1, args: ['quit'] })); }
        if (!ready || doing || localStorage.getItem(KEY) === ready) return;
        const shown = banner();
        // Stremio's page draws it when its shell says this. Our shell never does, as Stremio's own updater would put the normal Stremio here.
        if (!shown) return void webview.dispatchEvent(new MessageEvent('message', { data: JSON.stringify({ id: 1, type: 1, args: ['autoupdater-show-notif'] }) }));
        shown.querySelector('[class*="label"]').textContent = `Stremio Custom ${ready} is ready`;
        localStorage.setItem(KEY, ready);   // once per version
    };
    const post = webview.postMessage;
    webview.postMessage = (text) => {
        if (!String(text).includes('"autoupdater-notif-clicked"')) return post.call(webview, text);
        sv.ask('update', { go: true });
        sv.openPage('update');   // shows how far it is
        setTimeout(() => banner()?.querySelector('[class*="close"]')?.click(), 0);
    };
    for (const what of ['told', 'route', 'place']) sv.on(what, check);
})();
