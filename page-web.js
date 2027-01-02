// IMDb inside Stremio: links to it open in a box at the side. What is in the box is a browser view of its own, made by our build of Stremio (panel.rs there); this draws the frame. page.js comes first.
(() => {
    const sv = window.stremioVideo;
    if (!sv || !sv.h) return;
    const { h } = sv, send = (what) => window.chrome.webview.postMessage(JSON.stringify({ id: 1, args: ['sv-web', what] }));
    document.head.append(h('style', {}, `
.sv-web { inset: 0; z-index: 60; display: flex; justify-content: flex-end; background: rgba(0,0,0,.62); } .sv-web > div { display: flex; flex-direction: column; width: min(84rem, 100% - 7rem); background: #1f1f1f; box-shadow: 0 0 3rem rgba(0,0,0,.7); }
.sv-web-bar { flex: none; display: flex; align-items: center; gap: .5rem; height: 3.5rem; padding: 0 .75rem; background-color: var(--modal-background-color); } .sv-web-bar .sv-title { padding: 0 .5rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sv-web-bar button { flex: none; height: 2.5rem; min-width: 2.5rem; padding: 0 .9rem; border: 0; border-radius: 999px; background: none; color: inherit; font: inherit; font-weight: 600; cursor: pointer; } .sv-web-bar button:hover, .sv-web-bar button:focus-visible { background-color: var(--surface-background-color); outline: none; } .sv-web-bar button:disabled { opacity: .3; pointer-events: none; }
.sv-web-box { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; color: #fff; opacity: .6; }
`));
    let frame = null, url = '';
    const size = () => { const r = frame.querySelector('.sv-web-box').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom].map((side) => Math.round(side * devicePixelRatio)); };
    const close = () => { if (!frame) return; frame.remove(); frame = null; send(null); };
    const open = (address) => {
        url = address;
        if (!frame) {
            const bar = h('div', { class: 'sv-web-bar' }, h('button', { class: 'sv-web-back', disabled: true, title: 'Back', 'aria-label': 'Back', onclick: () => send({ back: true }) }, '‹'), h('button', { title: 'Load it again', 'aria-label': 'Load it again', onclick: () => send({ url }) }, '↻'), h('div', { class: 'sv-grow sv-title' }, 'IMDb'),
                h('button', { onclick: () => { const at = new URL(url); at.hostname = 'imdb.com'; close(); window.open(at.href); } }, 'Open in the browser'), h('button', { title: 'Close', 'aria-label': 'Close', onclick: close }, '✕'));
            frame = h('div', { class: 'sv-layer sv-web', role: 'dialog', 'aria-label': 'IMDb', onclick: (e) => { if (e.target === frame) close(); } }, h('div', {}, bar, h('div', { class: 'sv-web-box' }, 'Opening IMDb…')));
            document.body.append(frame);
        }
        send({ url, box: size() });
    };
    sv.on('message', (m) => {
        if (m.args?.[0] !== 'sv-web') return;
        const now = m.args[1];
        if (!now) { frame?.remove(); frame = null; return; }   // Escape in there
        if (!frame) return;
        url = now.url || url;
        frame.querySelector('.sv-title').textContent = now.title || 'IMDb';
        frame.querySelector('.sv-web-back').disabled = !now.back;
    });
    document.addEventListener('click', (e) => {
        const link = e.target.closest?.('a[href]');
        if (!link || e.button || e.ctrlKey || e.shiftKey || e.altKey || !/^https:\/\/([\w-]+\.)*imdb\.com\//.test(link.href)) return;   // with Ctrl or Shift as always, in the browser
        e.preventDefault();
        e.stopPropagation();
        open(link.href);
    }, true);
    addEventListener('keydown', (e) => { if (frame) { e.stopPropagation(); if (e.key === 'Escape') { e.preventDefault(); close(); } } }, true);
    addEventListener('resize', () => { if (frame) send({ box: size() }); });
    sv.on('route', close);
})();
