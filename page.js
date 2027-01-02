// Stremio Video inside Stremio's own page: a button and a menu in the player, a panel that says what really plays, and our settings in Stremio's Settings. page.lua says what to draw.
// Our build of Stremio runs this each time the page loads, and then the other page-*.js files, which share window.stremioVideo. See wevbiew.rs there.
(() => {
    if (window.self !== window.top || window.stremioVideo || !window.chrome || !window.chrome.webview) return;
    const sv = window.stremioVideo = { pages: [] };   // pages: settings that another file draws itself: {key(), draw()}. They go to Stremio's Interface section
    const ASK = 'user-data/stremio-video/ask', TELL = 'user-data/stremio-video/tell';
    const webview = window.chrome.webview, send = (...args) => webview.postMessage(JSON.stringify({ id: 1, args }));

    // ---- to and from the player. Only the last value of a property is sure to arrive, so each one repeats the last messages, and what the player says carries each part that changed for a while.
    const said = [], page = Math.random().toString(36).slice(2);
    let count = 0, connected = false, told = {};
    const ask = (what, more) => {
        said.push({ what, n: ++count, ...more });
        if (said.length > 12) said.shift();
        send('mpv-set-prop', [ASK, JSON.stringify({ page, list: said })]);
    };

    // ---- size and place of subtitles are the player script's (subs.lua): what Stremio wants to set goes there instead. It moves them up each time its bar shows.
    // A choice of the user's is only what comes right after a press on a stepper of Stremio's subtitle menu, or its keys for the size.
    let held = false, touched = 0;
    const stepper = (e) => e.target.closest?.('[class*="stepper"]')?.closest('[class*="subtitles-menu"], [class*="subtitles-sheet"]');
    addEventListener('pointerdown', (e) => { held = !!stepper(e); }, true);
    addEventListener('pointerup', () => { if (held) touched = Date.now(); held = false; }, true);
    addEventListener('keydown', (e) => { if (stepper(e) || (e.key === '-' || e.key === '=') && location.hash.startsWith('#/player/')) touched = Date.now(); }, true);
    const shows = (name) => [...document.querySelectorAll(`[class*="${name}"]`)].find((e) => e.getClientRects().length);
    const aboveBar = () => {   // the place just above the bar, as Stremio works it out, or nothing while the bar is hidden
        const video = shows('player-container'), bar = shows('control-bar-container');
        return video && bar && !/overlayHidden/.test(video.className) ? 100 - Math.ceil(bar.getBoundingClientRect().height / video.getBoundingClientRect().height * 100) : undefined;
    };
    const post = webview.postMessage;
    const links = new Set();   // of add-on subtitles that the player gets (see listen)
    let handed = 0;            // and when it was last given one
    webview.postMessage = (text) => {
        if (text.includes('__stremio_external_ass_')) { links.add(JSON.parse(text).args[1][1]); handed = Date.now(); }
        if (told.hello?.subs && /"sub-(pos|scale)"/.test(text)) {
            const [what, prop] = JSON.parse(text).args;
            if (what === 'mpv-set-prop' && (prop[0] === 'sub-pos' || prop[0] === 'sub-scale'))
                return ask('stremio', { [prop[0].slice(4)]: prop[1], bar: aboveBar(), chose: held || Date.now() - touched < 1000 });
        }
        return post.call(webview, text);
    };

    // ---- small helpers
    const h = (tag, props, ...inside) => {
        const e = document.createElement(tag);
        for (const [k, v] of Object.entries(props || {})) {
            if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
            else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v === true ? '' : v);
        }
        e.append(...inside.flat().filter((x) => x !== undefined && x !== null && x !== false));
        return e;
    };
    // Lucide's "sparkles" (ISC licence)
    const icon = (className) => {
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        for (const [k, v] of Object.entries({ viewBox: '-2 -2 28 28', class: className || '', fill: 'none', stroke: 'currentColor', 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' })) svg.setAttribute(k, v);
        for (const d of ['M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z', 'M20 3v4', 'M22 5h-4', 'M4 17v2', 'M5 18H3']) {
            const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
            path.setAttribute('d', d);
            svg.append(path);
        }
        return svg;
    };
    const find = (name, inside) => (inside || document).querySelector(`[class*="${name}"]`);   // the page's class names end in a code that changes: control-bar-button-x1Y2z
    const inPlayer = () => location.hash.startsWith('#/player/');

    const style = h('style', {}, `
:root { --accent-color: var(--accent-background-color); --action-color: var(--action-background-color); }
[class*="ass-badge"] { display: none; }   /* every subtitle is handed to the player this way (see listen), so the mark says nothing */
.sv-layer { position: fixed; z-index: 50; color: var(--foreground-color-primary); font-size: 1rem; }
.sv-menu { right: 4rem; bottom: 7.5rem; width: 34rem; max-width: calc(100% - 8rem); max-height: calc(100% - 13rem); overflow: auto; padding: 1.5rem; border-radius: var(--border-radius);
    background-color: var(--modal-background-color); box-shadow: 0 0 2.7rem var(--drop-shadow-color, rgba(0,0,0,.6)); outline: none; }
.sv-menu::-webkit-scrollbar { width: 6px; } .sv-menu::-webkit-scrollbar-thumb { background: var(--surface-background-color); border-radius: 3px; }
.sv-head { display: flex; align-items: center; gap: 1rem; margin-bottom: 1rem; } .sv-head svg { width: 1.8rem; height: 1.8rem; color: var(--accent-color); flex: none; }
.sv-title { font-weight: 700; } .sv-dim { opacity: .5; font-size: .9rem; font-weight: 500; } .sv-warn { color: var(--warning-color); opacity: 1; }
.sv-grow { flex: 1; min-width: 0; }
.sv-row { display: flex; align-items: center; gap: 1.5rem; min-height: 3.5rem; padding: .5rem 0; } .sv-row > .sv-grow > div:first-child { font-weight: 600; }
.sv-row .sv-dim { margin-top: .15rem; line-height: 1.35; } .sv-menu .sv-row { flex-wrap: wrap; justify-content: flex-end; row-gap: .4rem; } .sv-menu .sv-row > .sv-grow { min-width: 11rem; }
.sv-options { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: .125rem; padding: .25rem; border-radius: 1.4rem; background-color: var(--surface-background-color); }
.sv-option { height: 2.25rem; padding: 0 1rem; border: 0; border-radius: 999px; background: none; color: color-mix(in srgb, var(--foreground-color-primary) 64%, transparent); font: inherit; font-size: .875rem; font-weight: 600; white-space: nowrap; cursor: pointer; }
.sv-option:hover, .sv-option:focus-visible { color: var(--foreground-color-primary); outline: none; } .sv-option:focus-visible { box-shadow: inset 0 0 0 2px var(--foreground-color-primary); }
.sv-sign { min-width: 2.25rem; padding: 0; font-size: 1.15rem; } .sv-value { min-width: 3.6rem; align-self: center; text-align: center; font-weight: 600; font-variant-numeric: tabular-nums; }
.sv-colours { display: flex; align-items: center; gap: .5rem; } .sv-colour { position: relative; width: 1.9rem; height: 1.9rem; padding: 0; border: 2px solid color-mix(in srgb, var(--foreground-color-primary) 25%, transparent); border-radius: 50%; cursor: pointer; } .sv-colour.sv-on { outline: 2px solid var(--accent-color, #fff); outline-offset: 2px; } .sv-colour:focus-visible { outline: 2px solid var(--foreground-color-primary); outline-offset: 2px; }
.sv-any { overflow: hidden; background: conic-gradient(red, yellow, lime, aqua, blue, magenta, red); } .sv-any input { position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer; }
.sv-preview { position: relative; height: 11rem; margin: .5rem 0; border-radius: .6rem; overflow: hidden; background: linear-gradient(165deg, #35506b 0%, #8a7f76 46%, #c9a27a 58%, #2b2a33 59%, #14141b 100%); } .sv-preview span, .sv-sample span { position: absolute; white-space: nowrap; line-height: 1.25; border-radius: .15em; }
.sv-option.sv-on { background-color: var(--accent-background-color, var(--accent-color)); color: var(--accent-foreground-color, #fff); }
.sv-toggle { position: relative; flex: none; width: 3.2rem; height: 1.7rem; border: 0; border-radius: 1.7rem; background-color: var(--surface-background-color); cursor: pointer; transition: background-color .1s ease-in-out; }
.sv-toggle::before { content: ""; position: absolute; top: .25rem; left: .25rem; width: 1.2rem; height: 1.2rem; border-radius: 50%; background-color: var(--foreground-color-primary); transition: transform .1s ease-in-out; }
.sv-toggle.sv-on { background-color: var(--action-background-color, var(--action-color)); } .sv-toggle.sv-on::before { transform: translateX(1.5rem); background-color: var(--action-foreground-color, #fff); }
.sv-toggle:focus-visible { outline: 2px solid var(--foreground-color-primary); outline-offset: 2px; }
.sv-button { flex: none; height: 2.75rem; padding: 0 1.5rem; border: 0; border-radius: 999px; background-color: var(--surface-background-color); color: inherit; font: inherit; font-weight: 600; cursor: pointer; } .sv-button:hover, .sv-button:focus-visible { outline: 2px solid var(--foreground-color-primary); }
.sv-tabs { display: flex; gap: .5rem; margin-bottom: 1rem; }
.sv-tab { height: 2.5rem; padding: 0 1.25rem; border: 0; border-radius: 999px; background: none; color: inherit; opacity: .6; font: inherit; font-weight: 600; cursor: pointer; } .sv-tab:hover { opacity: 1; } .sv-tab.sv-on { opacity: 1; background-color: var(--surface-background-color); }
.sv-group { margin: 1.25rem 0 .4rem; font-weight: 700; } .sv-group:first-child { margin-top: 0; }
.sv-stat { display: grid; grid-template-columns: 10.5rem 1fr; gap: 1rem; padding: .28rem 0; line-height: 1.4; } .sv-stat > :first-child { opacity: .5; font-weight: 500; } .sv-stat > :last-child { font-weight: 600; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.sv-pinned { top: 6rem; left: 2rem; width: 30rem; max-width: 45%; padding: 1.1rem 1.4rem; border-radius: var(--border-radius); background-color: rgba(12, 11, 17, .72); font-size: .88rem; pointer-events: none; } .sv-pinned .sv-stat { grid-template-columns: 9rem 1fr; padding: .15rem 0; } .sv-pinned .sv-group { margin: .7rem 0 .2rem; }
.sv-note { left: 50%; bottom: 9rem; transform: translateX(-50%); max-width: 46rem; padding: 1rem 1.5rem; border-radius: var(--border-radius); background-color: var(--modal-background-color); box-shadow: 0 0 2.7rem rgba(0,0,0,.6); font-weight: 600; text-align: center; display: flex; align-items: center; gap: 1.5rem; }
.sv-round.selected, .sv-round.selected:hover { background-color: var(--accent-background-color); color: var(--accent-foreground-color); }
html[data-seasonal] [class*="floating-nav"]:has(.sv-round)::after { right: 10.75rem; }   /* the lights end before the buttons, now one more */
html[data-sv-set] [class*="page-container"] > :not(.sv-set) { display: none; }   /* on our own section, what Stremio draws makes room */
.sv-sample { position: absolute; inset: 0; width: 100% !important; transform: none !important; container-type: inline-size; }   /* Stremio centres what is in its picture */
/* our size, height and look stand where Stremio's own are */
html[data-sv-subs] [data-row="subSize"]:not(.sv-mine), html[data-sv-subs] [data-row="subPos"]:not(.sv-mine), html[data-sv-subs] [class*="subtitles-preview-"] > [class*="layer-"] { display: none; }
.sv-range { position: absolute; inset: 0; z-index: 1; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: pointer; } .sv-range:focus-visible + div > :last-child { outline: 2px solid var(--foreground-color-primary); outline-offset: 2px; }
.sv-number { flex: none; min-width: 3.6rem; text-align: right; font-weight: 600; font-variant-numeric: tabular-nums; }
.sv-bar { height: .3rem; margin-top: .5rem; border-radius: 1rem; background-color: var(--surface-background-color); } .sv-bar > div { height: 100%; border-radius: 1rem; background-color: var(--accent-color); }
`);

    // ---- rows, in the menu and on the page
    const options = (list, at, pick) => h('div', { class: 'sv-options', role: 'radiogroup' }, list.map((o, i) =>
        h('button', { class: 'sv-option' + (i === at ? ' sv-on' : ''), role: 'radio', 'aria-checked': String(i === at), 'data-key': o[0], title: o[2] || '', onclick: () => pick(i) }, String(o[0]))));
    const toggle = (label, on, pick) => h('button', { class: 'sv-toggle' + (on ? ' sv-on' : ''), role: 'switch', 'aria-checked': String(on), 'aria-label': label, 'data-key': 'switch', onclick: () => pick(!on) });
    const row = (label, help, control, more) => h('div', { class: 'sv-row', 'data-row': label }, h('div', { class: 'sv-grow' }, h('div', {}, label), help && h('div', { class: 'sv-dim' }, help), more), control);
    const line = (r) => {   // one row of the settings, as page.lua describes it
        const change = (value) => ask('change', { id: r.id, value });
        if (r.kind === 'switch') return row(r.label, r.help, toggle(r.label, r.value === true, change));
        if (r.kind === 'choice') { const at = r.options.findIndex((o) => o[1] === r.value); return row(r.label, r.options[at]?.[2] || r.help, options(r.options, at, (n) => change(r.options[n][1]))); }
        if (r.kind === 'step') {
            const { min, max, step, unit } = r.options, to = (by) => change(Math.min(max, Math.max(min, Math.round((r.value + by) / step) * step)));
            return row(r.label, r.help, h('div', { class: 'sv-options' }, h('button', { class: 'sv-option sv-sign', 'aria-label': `${r.label}: less`, 'data-key': 'less', onclick: () => to(-step) }, '−'), h('div', { class: 'sv-value' }, `${Math.round(r.value)}${unit}`), h('button', { class: 'sv-option sv-sign', 'aria-label': `${r.label}: more`, 'data-key': 'more', onclick: () => to(step) }, '+')));
        }
        if (r.kind === 'colour') {
            const own = !r.options.includes(r.value);
            return row(r.label, r.help, h('div', { class: 'sv-colours' }, r.options.map((c) => h('button', { class: 'sv-colour' + (c === r.value ? ' sv-on' : ''), style: `background: ${c}`, 'aria-label': c, 'aria-pressed': String(c === r.value), 'data-key': c, onclick: () => change(c) })),
                h('label', { class: 'sv-colour sv-any' + (own ? ' sv-on' : ''), title: 'Any colour', style: own && `background: ${r.value}` }, h('input', { type: 'color', value: r.value, 'aria-label': `${r.label}: any colour`, onchange: (e) => change(e.target.value.toUpperCase()) }))));
        }
        return row(r.label, r.help, r.value && h('button', { class: 'sv-button', 'data-key': 'button', onclick: () => change(true) }, r.value), typeof r.part === 'number' && h('div', { class: 'sv-bar' }, h('div', { style: `width: ${Math.round(r.part * 100)}%` })));
    };
    const preview = (k) => {   // about how subtitles will look
        const size = k.size / 100 * 1.55, edge = k.outline * 0.9, around = edge ? [...Array(16)].map((_, i) => `${(Math.cos(i * Math.PI / 8) * edge).toFixed(2)}px ${(Math.sin(i * Math.PI / 8) * edge).toFixed(2)}px 0 ${k.edge}`) : [];
        return h('div', { class: 'sv-preview', 'aria-hidden': 'true' }, h('span', { style: `bottom: ${Math.max(2, Math.min(80, (100 - k.y) * 0.85 + 5))}%; ${k.x === 'left' ? 'left: 4%' : k.x === 'right' ? 'right: 4%' : 'left: 50%; transform: translateX(-50%)'}; font: ${k.italic ? 'italic' : 'normal'} ${k.bold ? 700 : 500} ${size}rem '${k.font}', sans-serif; letter-spacing: ${k.spacing}px; color: ${k.color};`
            + ` text-shadow: ${[...around, k.shadow && !k.box ? `${k.shadow}px ${k.shadow}px 3px rgba(0,0,0,.75)` : ''].filter(Boolean).join(', ') || 'none'}; background: rgba(0,0,0,${k.box / 100}); padding: ${k.box ? '.1em .4em' : '0'}` }, 'Did you hear that?'));
    };
    const groups = (list) => list.flatMap(([title, rows]) => [h('div', { class: 'sv-group' }, title), ...rows.map(([k, v]) => h('div', { class: 'sv-stat' }, h('div', {}, k), h('div', {}, String(v))))]);

    // Draws anew only when something changed, and keeps the place and what has the focus.
    const draw = (box, key, make) => {
        const now = JSON.stringify(key);
        if (box.dataset.now === now) return;
        const top = box.scrollTop, focus = box.contains(document.activeElement) && document.activeElement, at = focus && [focus.closest('[data-row]')?.dataset.row, focus.dataset.key];
        box.dataset.now = now;
        box.replaceChildren(...make().flat().filter(Boolean));
        box.scrollTop = top;
        if (focus) (at[0] && [box, ...box.querySelectorAll('[data-row]')].find((r) => r.dataset.row === at[0])?.querySelector(`[data-key="${CSS.escape(at[1] || '')}"], .sv-on`) || box).focus({ preventScroll: true });
    };

    // ---- the menu in the player
    let menu = null, tab = 'menu', pinned = null;
    const showing = (part, on) => ask('show', { part, on });
    const closeMenu = () => {
        if (!menu) return;
        menu.remove();
        menu = null;
        showing('menu', false);
        if (!asked) showing('settings', false);
        if (!pinned) showing('stats', false);
    };
    const version = () => {   // which file this is: the address of the player has all of what was chosen
        try { return playing.stream?.behaviorHints?.filename || null; } catch (_) { return null; }
    };
    const copy = (stats) => {   // what stands there, never a link: one can hold the key to an account
        const lines = [['File', version()], ...stats.flatMap(([group, rows]) => [[group], ...rows])].filter(([, v]) => v !== null && !String(v).includes('://'));
        navigator.clipboard.writeText(lines.map((l) => l.join(': ')).join('\n')).then(() => tellNote('Copied', 3), () => tellNote('Copying did not work', 4));
    };
    const drawMenu = () => {
        if (!menu) return;
        const m = told.menu || { rows: [] }, stats = told.stats || [], subs = (told.settings || []).find((p) => p.id === 'subs');
        draw(menu, [tab, tab === 'menu' ? m : tab === 'subs' ? subs : stats, !!pinned, version()], () => [
            h('div', { class: 'sv-head' }, icon(), h('div', { class: 'sv-grow' }, h('div', { class: 'sv-title' }, 'Stremio Video'), m.text && h('div', { class: 'sv-dim' + (m.warns ? ' sv-warn' : '') }, m.text))),
            h('div', { class: 'sv-tabs', role: 'tablist' }, [['menu', 'Settings'], ['subs', 'Subtitles'], ['stats', 'Playback info']].map(([id, name]) =>
                h('button', { class: 'sv-tab' + (tab === id ? ' sv-on' : ''), role: 'tab', 'aria-selected': String(tab === id), 'data-key': id, onclick: () => { tab = id; showing('stats', tab === 'stats' || !!pinned); showing('settings', tab === 'subs'); drawMenu(); } }, name))),
            ...(tab === 'menu' ? [
                ...m.rows.map((r, i) => {
                    const pick = (n) => ask('set', { row: i + 1, label: r.label, option: n });
                    const help = r.options[r.at - 1]?.[1];
                    return r.switch ? row(r.label, help, toggle(r.label, r.at === 2, (on) => pick(on ? 2 : 1))) : row(r.label, help, options(r.options.map((o) => [o[0], 0, o[1]]), r.at - 1, (n) => pick(n + 1)));
                }),
                m.rows.length === 0 && h('div', { class: 'sv-dim' }, 'Nothing to choose for this video.'),
            ] : tab === 'subs' ? [
                subs?.look && preview(subs.look),
                ...(subs ? subs.sections : []).flatMap((s) => [s.title && h('div', { class: 'sv-group' }, s.title), ...s.rows.map(line)]),
            ] : [
                ...groups(version() ? stats.map(([t, r]) => [t, t === 'Stream' ? [['Version', version()], ...r] : r]) : stats),
                h('div', { class: 'sv-group' }),
                h('button', { class: 'sv-button', 'data-key': 'copy', onclick: () => copy(stats) }, 'Copy'),
                row('Keep this on the video', 'Shows it in the corner while you watch.', toggle('Keep this on the video', !!pinned, pin)),
            ]),
        ]);
    };
    const openMenu = (which) => {
        if (menu || !inPlayer() || !connected) return;
        tab = which || tab;
        menu = h('div', { class: 'sv-layer sv-menu', tabindex: '-1', role: 'dialog', 'aria-label': 'Stremio Video', onkeydown: (e) => {
            e.stopPropagation();   // the page would seek and change the volume
            if (e.key === 'Escape') { e.preventDefault(); return closeMenu(); }
            const all = [...menu.querySelectorAll('button')], at = all.indexOf(document.activeElement), to = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
            if (to) { e.preventDefault(); all[(at + to + all.length) % all.length]?.focus(); }
        } });
        document.body.append(menu);
        showing('menu', true);
        if (tab === 'stats') showing('stats', true);
        if (tab === 'subs') showing('settings', true);
        drawMenu();
        menu.focus({ preventScroll: true });
    };
    const pin = (on) => {
        if (on && !pinned) { pinned = h('div', { class: 'sv-layer sv-pinned' }); document.body.append(pinned); } else if (!on && pinned) { pinned.remove(); pinned = null; }
        try { localStorage.setItem('stremioVideoPinned', on ? '1' : ''); } catch (_) { /* only a preference */ }
        showing('stats', on || !!menu && tab === 'stats');
        drawPinned();
        drawMenu();
    };
    const drawPinned = () => pinned && draw(pinned, told.stats || [], () => groups(told.stats || []));
    document.addEventListener('mousedown', (e) => { if (menu && !menu.contains(e.target) && !e.target.closest?.('.sv-own')) closeMenu(); }, true);

    // ---- our settings, inside Stremio's Settings. What belongs to one of its sections is there, the rest is under one of our own. They are made of Stremio's own parts:
    // the class names of its style sheets are asked for where it keeps them.
    const OURS = 'stremio-video';
    let modules = null, sheets = null;
    const found = {};
    const css = (...names) => {   // the class names of the one of Stremio's style sheets that has all of these
        const id = names.join();
        if (found[id]) return found[id];
        if (!modules) window.webpackChunkstremio?.push([[Symbol('sv')], {}, (r) => { modules = r; }]);
        if (!modules) return {};
        sheets = sheets || Object.keys(modules.m).map((m) => [m, String(modules.m[m])]).filter(([, text]) => /\.exports=\{"?[\w-]+"?:"/.test(text));
        const one = sheets.find(([, text]) => names.every((n) => new RegExp(`[{,]"?${n}"?:"${n}-`).test(text)));
        return one ? (found[id] = modules(one[0])) : {};
    };
    const cls = (...list) => list.filter(Boolean).join(' ');
    const ROW = () => css('row', 'control', 'keys'), GROUP = () => css('group', 'card', 'padded'), PAGE = () => css('page', 'head', 'scope'), NAV = () => css('item', 'item-label', 'selected');
    const OPTION = () => css('option', 'badge'), RESULTS = () => css('result', 'crumb', 'chevron'), pressable = () => css('button-container')['button-container'];
    const press = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.stopPropagation(); e.currentTarget.click(); } };
    let open = null, holding = false;   // the dropdown that is open, and whether a slider is held
    const again = () => { open = null; sync(); };

    const setRow = (label, help, control, { id, wide, more } = {}) => h('div', { class: ROW().row, 'data-row': id || label },
        h('div', { class: ROW().heading }, h('div', { class: ROW().text }, h('div', { class: ROW().label }, label), help && h('p', { class: ROW().description }, help), more)),
        control && h('div', { class: cls(ROW().control, wide && ROW().wide) }, control));
    const setToggle = (label, on, pick) => h('div', { class: cls(pressable(), css('toggle-container', 'toggle')['toggle-container'], on && 'checked'), role: 'switch', tabindex: '0', 'aria-checked': String(on), 'aria-label': label, 'data-key': 'switch', onclick: () => pick(!on), onkeydown: press },
        h('div', { class: css('toggle-container', 'toggle').toggle }));
    const caret = () => document.querySelector(`[class*="${css('multiselect-menu', 'menu-popup')['multiselect-menu']}"] svg`)?.cloneNode(true);
    // list: [name, value, help], as the player script says them. id: which dropdown it is.
    const setChoice = (id, label, list, at, pick) => {
        const menu = css('multiselect-menu', 'menu-popup'), button = css('button', 'label-icon'), drop = css('dropdown', 'back-button'), shown = open === id;
        const close = () => { again(); document.querySelector(`.sv-set [data-row="${CSS.escape(id)}"] [data-key="choice"]`)?.focus(); };
        return h('div', { class: cls(menu['multiselect-menu'], shown && menu.active, 'multiselect'), onkeydown: (e) => {
            if (!shown) return;
            if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); return close(); }
            const all = [...e.currentTarget.querySelectorAll('[role="option"]')], to = { ArrowDown: 1, ArrowUp: -1 }[e.key];
            if (to) { e.preventDefault(); e.stopPropagation(); all[(all.indexOf(document.activeElement) + to + all.length) % all.length]?.focus(); }
        } },
        h('div', { class: cls(pressable(), button.button, shown && button.open), role: 'button', tabindex: '0', 'aria-haspopup': 'listbox', 'aria-expanded': String(shown), 'aria-label': label, 'data-key': 'choice', onkeydown: press,
            onclick: () => { open = shown ? null : id; sync(); document.querySelector('.sv-set [role="option"][aria-selected="true"]')?.focus({ preventScroll: true }); } }, h('div', { class: button.text }, String(list[at]?.[0] ?? '')), caret()),
        shown && h('div', { class: cls(drop.dropdown, drop.open), role: 'listbox' }, list.map((o, i) => h('div', { class: cls(pressable(), OPTION().option, i === at && OPTION().selected), role: 'option', tabindex: '0', 'aria-selected': String(i === at), 'data-key': o[0], title: o[2] || '', onkeydown: press,
            onclick: () => { close(); pick(i); } }, h('div', { class: OPTION().label }, String(o[0])), i === at && h('div', { class: OPTION().icon })))));
    };
    // Stremio's slider, with a real one unseen on it: that one brings the mouse, the keys and the controller.
    const setSlider = (label, value, { min, max, step, unit }, pick) => {
        const bar = css('scale', 'stop', 'thumb'), count = Math.round((max - min) / step) + 1, says = (v) => `${Math.round(v)}${unit}`;
        const number = h('div', { class: 'sv-number' }, says(value));
        const scale = h('div', { class: bar.scale, style: `--count: ${count}; --index: ${(value - min) / step}; height: 1.7rem` },
            h('input', { class: 'sv-range', type: 'range', min, max, step, value, 'aria-label': label, 'data-key': 'slider', onpointerdown: () => { holding = true; }, onkeydown: (e) => e.stopPropagation(),
                oninput: (e) => { number.textContent = says(e.target.value); scale.style.setProperty('--index', (e.target.value - min) / step); }, onchange: (e) => { holding = false; pick(Number(e.target.value)); } }),
            h('div', { class: bar.track, style: 'left: 0; right: 0', 'aria-hidden': 'true' }, h('div', { class: bar.fill }), h('div', { class: bar.thumb })));
        return [number, scale];
    };
    const setGroup = (title, ...rows) => h('section', { class: GROUP().group, 'aria-label': title }, title && h('div', { class: GROUP().heading }, h('h2', { class: GROUP().title }, title)), h('div', { class: GROUP().card }, rows.flat(Infinity)));
    addEventListener('pointerup', () => { setTimeout(() => { holding = false; }, 0); }, true);
    addEventListener('pointerdown', (e) => { if (open && !e.target.closest?.('[role="listbox"], [data-key="choice"]')) again(); }, true);

    const setLine = (r) => {   // one row, as page.lua describes it
        if (r.kind === 'pair' && sv.pair) return sv.pair(r);
        const change = (value) => ask('change', { id: r.id, value });
        if (r.kind === 'switch') return setRow(r.label, r.help, setToggle(r.label, r.value === true, change), { id: r.id });
        if (r.kind === 'choice') { const at = r.options.findIndex((o) => o[1] === r.value); return setRow(r.label, r.options[at]?.[2] || r.help, setChoice(r.id, r.label, r.options, at, (n) => change(r.options[n][1])), { id: r.id, wide: true }); }
        if (r.kind === 'step') return setRow(r.label, r.help, setSlider(r.label, r.value, r.options, change), { id: r.id, wide: true });
        const old = line(r), control = old.querySelector('.sv-colours, .sv-button');
        return setRow(r.label, r.help, control, { id: r.id, more: typeof r.part === 'number' && h('div', { class: 'sv-bar' }, h('div', { style: `width: ${Math.round(r.part * 100)}%` })) });
    };

    // Stremio has these itself, and ours follow its own (subs.lua). Size and height are ours, in the place of its own rows: its lists cannot say all that ours can.
    const STREMIOS = ['subs.color', 'subs.edge', 'subs.bold', 'subs.ass'], REPLACED = ['subs.size', 'subs.y'], TITLE_PAGES = ['one_click', 'recap', 'filler', 'ratings'];
    const SUBTITLES = { Place: 'Subtitle place', Letters: 'Subtitle letters', More: 'More for subtitles' };
    // What of ours goes into a section: {from, title, rows, fold, after}. from: the page of page.lua, for openPage(). after: a row of the group of Stremio's that it follows.
    const mine = (section) => {
        const part = (id) => (told.settings || []).find((p) => p.id === id), of = (id) => (part(id)?.sections || []).map((s) => ({ ...s, from: id }));
        const playback = of('playback').flatMap((s) => s.rows);
        const subs = of('subs').map((s, i) => ({ ...s, after: 'subLang', title: SUBTITLES[s.title] || s.title || (i ? 'More for subtitles' : 'Subtitle look'), rows: s.rows.filter((r) => !STREMIOS.includes(r.id) && !REPLACED.includes(r.id)) }));
        const place = subs.findIndex((s) => s.title === SUBTITLES.Place);   // what is left of it, the side, joins the look
        if (place > 0) { subs[0] = { ...subs[0], rows: [...subs[0].rows, ...subs[place].rows] }; subs.splice(place, 1); }
        if (section === 'player') return [
            ...subs,
            ...of('sound').map((s, i) => ({ ...s, after: 'audio', title: i ? s.title : 'Sound' })),
            { from: 'playback', title: 'Skipping and loading', rows: playback.filter((r) => r.id !== 'mode' && !TITLE_PAGES.includes(r.id)) },
        ].filter((s) => s.rows.length);
        if (section === 'interface') return [{ from: 'playback', title: 'Title pages', rows: playback.filter((r) => TITLE_PAGES.includes(r.id)) }].filter((s) => s.rows.length);
        const mode = playback.filter((r) => r.id === 'mode');
        return [...of('picture').map((s, i) => (i ? s : { ...s, title: 'Picture', rows: [...s.rows, ...mode] })),
            ...of('notices'),
            ...of('remote'),
            ...of('later').map((s, i) => ({ ...s, title: i ? s.title : s.title ? `Watch later: ${s.title}` : 'Watch later' })),
            ...of('update')];
    };
    const unfolded = new Set();
    const section = (s) => {
        const folds = s.fold, shows = !folds || unfolded.has(s.title), turn = () => { shows ? unfolded.delete(s.title) : unfolded.add(s.title); sync(); };
        const box = setGroup(folds ? null : s.title,
            folds && h('div', { class: cls(pressable(), ROW().row), role: 'button', tabindex: '0', 'aria-expanded': String(shows), 'data-row': 'fold ' + s.title, 'data-key': 'fold', onclick: turn, onkeydown: press },
                h('div', { class: ROW().heading }, h('div', { class: ROW().text }, h('div', { class: ROW().label }, s.title))), h('div', { class: ROW().control }, shows ? '−' : '+')),
            shows && s.rows.map(setLine));
        box.dataset.from = s.from;
        return box;
    };
    const NOT_CONNECTED = 'The player script is not connected, so these settings cannot be changed now.';
    const contents = (at, after, hub) => {
        const own = at === 'interface' ? sv.pages.flatMap((p) => p.draw()) : [];
        return [hub && h('a', { class: cls(pressable(), PAGE().back), href: '#/settings', 'data-back': '', 'data-key': 'back' }, '\u2039 Settings'),
            at === OURS && h('div', { class: PAGE().head }, h('h1', { class: PAGE().title }, 'Stremio Video')), own,
            connected ? mine(at).filter((s) => (s.after || '') === after).map(section) : !after && setGroup(at === OURS ? null : 'Stremio Video', setRow(NOT_CONNECTED))];
    };
    // Our size and height in Stremio's "Subtitles" group, under its names for them, and our look in its picture.
    const replaced = (host) => {
        const theirs = (id) => host?.querySelector(`[data-row="${id}"]:not(.sv-mine)`);
        const subs = connected && (told.settings || []).find((p) => p.id === 'subs'), rows = subs ? subs.sections.flatMap((s) => s.rows) : [];
        const size = rows.find((r) => r.id === 'subs.size'), high = rows.find((r) => r.id === 'subs.y');
        const on = !!(size && high && theirs('subSize') && theirs('subPos'));
        document.documentElement.toggleAttribute('data-sv-subs', on);
        const shot = on && subs.look && theirs('subSize').closest('section')?.querySelector('[class*="subtitles-preview-"]');
        for (const e of document.querySelectorAll('.sv-mine, .sv-sample')) if (!on || !host.contains(e)) e.remove();
        if (!on) return;
        // Stremio counts the height up from the bottom, the player down from the top
        const put = (id, r, value, options, pick) => {
            const label = theirs(id).querySelector(`.${ROW().label}`)?.textContent || r.label, key = [label, value];
            let row = host.querySelector(`.sv-mine[data-row="${id}"]`);
            if (!row) { row = setRow(label, r.help, null, { id, wide: true }); row.classList.add('sv-mine'); theirs('subSize').before(row); }
            draw(row, key, () => [...setRow(label, r.help, setSlider(label, value, options, pick), { id, wide: true }).childNodes]);
        };
        put('subSize', size, Number(size.value), size.options, (v) => ask('change', { id: size.id, value: v }));
        put('subPos', high, 100 - high.value, { min: 100 - high.options.max, max: 100 - high.options.min, step: high.options.step, unit: ' %' }, (v) => ask('change', { id: high.id, value: 100 - v }));
        if (!shot) return;
        const look = shot.querySelector('.sv-sample') || shot.appendChild(h('div', { class: 'sv-sample', 'aria-hidden': 'true' }));
        draw(look, subs.look, () => {
            const words = preview(subs.look).firstChild;
            words.style.fontSize = `${subs.look.size * 0.03}cqw`;   // of the picture's width, as large as on the screen
            return [words];
        });
    };

    let asked = false, want = null;   // whether the player was asked for the settings, and {from} or {row} that is to be scrolled to
    const visible = () => [...document.querySelectorAll('[class*="settings-content-"]')].find((e) => e.getClientRects().length);
    const hashSection = () => location.hash.split('?')[0].split('/')[2] || 'interface';
    const input = (box) => box.querySelector('nav input');
    const noSearch = (box) => {   // React only takes a value that it hears of
        const field = input(box);
        if (!field?.value) return;
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(field, '');
        field.dispatchEvent(new Event('input', { bubbles: true }));
    };
    const sync = () => {
        const box = location.hash.startsWith('#/settings') && visible();
        document.documentElement.toggleAttribute('data-sv-set', !!box && hashSection() === OURS && !input(box)?.value.trim());
        if (!!box !== asked) { asked = !!box; open = null; showing('settings', asked); }
        const container = box && box.querySelector('[class*="page-container-"]');
        if (!container || holding || !PAGE().page) return;
        const id = hashSection(), query = input(box)?.value.trim() || '';
        entry(box, query ? null : id);
        results(box, container, query);
        const at = !query && [OURS, 'player', 'interface'].includes(id) ? id : null;
        const host = at === OURS ? container : at && container.querySelector(`:scope > [class*="${PAGE().page}"]`);
        replaced(at === 'player' ? host : null);
        const spots = host ? at === 'player' ? ['subLang', 'audio', ''] : [''] : [], keep = [];
        const hub = at === OURS && !box.querySelector('nav');   // a narrow window: no list on the left to go back with
        for (const after of spots) {
            let ours = container.querySelector(`.sv-set[data-at="${at}"][data-after="${after}"]`);
            // no such group, if Stremio is built another way one day: at the end
            const group = after && [...host.children].find((e) => e.querySelector(`[data-row="${after}"]`));
            if (!ours || ours.parentElement !== host || (group && ours.previousElementSibling !== group)) {
                ours?.remove();
                ours = h('div', { class: cls('sv-set', at === OURS && PAGE().page), 'data-at': at, 'data-after': after });
                if (group) group.after(ours); else host.append(ours);
                if (at === OURS) box.querySelector('[class*="pane-"]')?.scrollTo(0, 0);
            }
            keep.push(ours);
            draw(ours, [connected, connected ? mine(at).filter((s) => (s.after || '') === after) : 0, at === 'interface' ? sv.pages.map((p) => p.key()) : 0, [...unfolded], open, hub], () => contents(at, after, hub));
        }
        for (const e of container.querySelectorAll('.sv-set')) if (!keep.includes(e)) e.remove();
        if (!host) return;
        if (want) { const wanted = want; want = null; setTimeout(() => show(wanted), 250); }   // after Stremio drew that section, which begins at its top
    };
    const show = (wanted) => {
        const first = wanted.from === 'subs' && document.querySelector('.sv-mine')?.closest('section');   // Stremio's own group, with our size and height
        const target = first || [...document.querySelectorAll(wanted.row ? `.sv-set [data-row="${CSS.escape(wanted.row)}"]` : `.sv-set [data-from="${wanted.from}"]`)].find((e) => e.getClientRects().length);
        if (!target) return;
        if (wanted.row) target.classList.add(ROW().hit);
        target.scrollIntoView({ block: wanted.row ? 'center' : 'start' });
        if (wanted.focus) target.querySelector('[tabindex="0"], input')?.focus({ preventScroll: true });
    };
    // Our entry in the list on the left, and which one of that list is marked.
    const entry = (box, id) => {
        const nav = box.querySelector('nav'), item = NAV().item;
        const items = nav && item ? [...nav.getElementsByClassName(item)] : [];
        const row = !nav && box.querySelector('[data-page="interface"]');   // a narrow window has a list of all sections instead
        if (row && !box.querySelector('.sv-entry')) {
            const own = row.cloneNode(true);
            own.classList.add('sv-entry');
            own.setAttribute('href', `#/settings/${OURS}`);
            own.setAttribute('data-page', OURS);
            const title = own.querySelector('[class*="title-"]'), old = own.querySelector('svg');
            if (title) title.textContent = 'Stremio Video';
            own.querySelector('[class*="summary-"]')?.remove();
            old?.replaceWith(icon(old.getAttribute('class')));
            row.parentElement.append(own);
        }
        if (!items.length) return;
        let own = nav.querySelector('.sv-entry');
        if (!own) {
            own = items[0].cloneNode(true);
            own.classList.add('sv-entry');
            own.setAttribute('href', `#/settings/${OURS}`);
            own.setAttribute('title', 'Stremio Video');
            own.querySelector(`.${NAV()['item-label']}`).textContent = 'Stremio Video';
            const old = own.querySelector('svg');
            old?.replaceWith(icon(old.getAttribute('class')));
            own.addEventListener('click', () => noSearch(box));
            items[0].parentElement.append(own);
            items.push(own);
        }
        // Stremio shows its first section for an address it does not know, and marks that one.
        for (const a of items.includes(own) ? items : [...items, own]) {
            const on = a.getAttribute('href') === `#/settings/${id}`;
            if (a.classList.contains(NAV().selected) !== on) a.classList.toggle(NAV().selected, on);
        }
    };
    // Stremio's search only knows its own rows: ours are added under what it found.
    const results = (box, container, query) => {
        const card = query && container.querySelector(`[class*="${RESULTS().results}"] [class*="${GROUP().card}"]`);
        if (!card) return;
        const words = (text) => text.toLowerCase().split(/[^\p{L}\p{N}%]+/u).filter(Boolean), tokens = words(query);
        const hits = [[OURS, 'Stremio Video'], ['player', 'Player'], ['interface', 'Interface']].flatMap(([at, name]) => mine(at).flatMap((s) => s.rows.filter((r) => r.label && tokens.every((t) => words(`${r.label} ${s.title}`).some((w) => w.startsWith(t)))).map((r) => ({ at, name, s, r }))));
        let more = card.querySelector(':scope > .sv-hits');
        if (!more) { more = h('div', { class: 'sv-hits' }); card.append(more); }
        draw(more, hits.map((x) => [x.at, x.r.id, x.r.label]), () => hits.map(({ at, name, s, r }) => h('a', { class: cls(pressable(), RESULTS().result), href: `#/settings/${at}`, 'data-row': r.id, 'data-key': 'result', onclick: (e) => {
            e.preventDefault();
            e.stopPropagation();
            if (s.fold) unfolded.add(s.title);
            want = { row: r.id, focus: e.detail === 0 };
            noSearch(box);
            location.hash = `#/settings/${at}`;
            sync();
        } }, h('div', { class: RESULTS().text }, h('div', { class: RESULTS().label }, r.label), h('div', { class: RESULTS().crumb }, `${name} › ${s.title}`)))));
        const none = card.querySelector(`:scope > [class*="${RESULTS().empty}"]`);
        if (none) none.style.display = hits.length ? 'none' : '';
        const count = card.closest(`[class*="${RESULTS().results}"]`).querySelector(':scope > p')?.firstChild;   // "3 results": ours count too
        if (count && count.nodeValue !== count.svSays) { count.svSays = count.nodeValue.replace(/\d+/, (n) => +n + hits.length); count.nodeValue = count.svSays; }
    };
    const PLACES = { playback: 'player', sound: 'player', subs: 'player', themes: 'interface' };
    const openPage = (id) => {
        want = id && { from: id };
        const to = `#/settings/${PLACES[id] || OURS}`;
        if (location.hash === to) sync(); else location.hash = to;
    };

    // ---- lines that tell what happens
    let note = null, toasts = null;
    const walk = (found) => {   // what React keeps for all of the page, until found() says so
        const root = document.getElementById('app'), key = root && Object.keys(root).find((k) => k.startsWith('__reactContainer$'));
        const todo = key ? [root[key].stateNode?.current || root[key]] : [];
        for (let i = 0; i < todo.length && i < 20000; i++) {
            const f = todo[i];
            if (found(f)) return;
            if (f.child) todo.push(f.child);
            if (f.sibling) todo.push(f.sibling);
        }
    };
    const toast = () => {   // Stremio's own. Nothing if that is built another way one day
        if (!toasts) walk((f) => { const value = f.memoizedProps?.value; if (value?.show && value.addFilter) toasts = value; return toasts; });
        return toasts;
    };
    const tellNote = (text, seconds = 6, ...more) => {   // seconds: 0 for until the next one. Returns what takes it away. Ours only where it has a button or has to stay
        note?.remove();
        const own = !more.length && seconds && toast();
        if (own) { const id = own.show({ type: 'info', title: text, timeout: seconds * 1000 }); return () => own.remove(id); }
        const mine = note = h('div', { class: 'sv-layer sv-note', role: 'status' }, h('div', {}, text), ...more);
        document.body.append(mine);
        if (seconds) setTimeout(() => mine.remove(), seconds * 1000);
        return () => mine.remove();
    };

    // ---- what is open: /player/stream/its addon/the addon of the title/type/id/video
    let playing = {};
    const look = async () => {
        const [, , stream, addon, , type, id, video] = location.hash.split('/').map((p) => { try { return decodeURIComponent(p); } catch (_) { return ''; } });
        const now = playing = inPlayer() ? { addon, type, video: video || id, hash: location.hash } : {};
        if (!stream || !inPlayer()) return;
        try {   // the page packs it with zlib
            const bytes = Uint8Array.from(atob(stream.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
            now.stream = JSON.parse(await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate'))).text());
        } catch (_) { /* then only its name is missing */ }
    };
    const addonOf = (url) => url.replace(/\/manifest\.json.*$/, '');
    // The stream preset that is chosen in Stremio's settings: which versions it wants to see.
    // shortcut: words are looked for in what an addon says of a version. Use Stremio's own rule if that turns out to be another.
    const preset = async () => {
        const chosen = (await window.core?.getState('ctx').catch(() => null))?.streamPresets?.find((p) => p.selected);
        const has = (words, s) => (words || []).some((w) => [s.name, s.title, s.description, s.behaviorHints?.filename].join(' ').toLowerCase().includes(w.toLowerCase()));
        return (s) => !chosen || (!chosen.include?.length || has(chosen.include, s)) && !has(chosen.exclude, s);
    };
    // What Stremio has loaded already of an addon's streams for that video, or nothing.
    const loaded = async (addon, video) => {
        const details = await window.core?.getState('meta_details').catch(() => null);
        if (details?.selected?.streamPath?.id !== video) return null;
        const group = details.streams?.find((g) => g.content?.type === 'Ready' && addonOf(g.addon?.transportUrl || '') === addonOf(addon));
        return group?.content.content || null;
    };
    // The next best version: the same file again with a new link, as the old one may have run out, and then the others in the order of the addon.
    const names = new Set();
    const findNext = async (tried) => {
        const from = playing;
        try {
            if (!from.addon || !from.type || !from.video) throw new Error('no addon');
            if (tried.length < 2) names.clear();
            // A link that did not work may have run out, so the same file is asked for anew once. After that, what Stremio has does.
            const had = tried.length < 2 ? null : await loaded(from.addon, from.video);
            const streams = had || (await (await fetch(`${addonOf(from.addon)}/stream/${from.type}/${encodeURIComponent(from.video)}.json`, { signal: AbortSignal.timeout(23000) })).json()).streams || [];
            const all = streams.filter((s) => /^https?:/.test(s.url || '')).filter(await preset()), name = (s) => s.behaviorHints?.filename || s.url;
            for (const s of all) if (tried.includes(s.url)) names.add(name(s));
            const list = all.filter((s) => !tried.includes(s.url));
            const same = tried.length < 2 && list.find((s) => name(s) === from.stream?.behaviorHints?.filename);
            const next = same || list.find((s) => !names.has(name(s)) && name(s) !== from.stream?.behaviorHints?.filename) || null;
            if (next) names.add(name(next));
            if (from === playing) ask('found', { url: next?.url, name: next && (next.behaviorHints?.filename || next.name || '').slice(0, 120) });
        } catch (_) { ask('found', {}); }
    };

    // ---- what the player says
    const did = { toggle: 0, note: 0, find: 0 };
    const hear = (name, data) => {
        if (name !== TELL || !data) return;
        let part;
        try { part = JSON.parse(data); if (typeof part === 'string') part = JSON.parse(part); } catch (_) { return; }
        told = { ...told, ...part };
        if (!told.hello) return;   // the rest is kept until then
        if (!connected) { connected = true; place(); if (localStorage.getItem('stremioVideoPinned') && inPlayer()) pin(true); }
        if (told.toggle > did.toggle) { did.toggle = told.toggle; menu ? closeMenu() : openMenu(); }
        if (told.note?.n > did.note) { did.note = told.note.n; tellNote(told.note.text); }
        if (told.find?.n > did.find) { did.find = told.find.n; findNext(told.find.tried || []); }
        drawMenu();
        drawPinned();
        sync();
        emit('told', told);
    };
    webview.addEventListener('message', (e) => {   // read once, here: the other files hear it as 'message'
        try {
            const m = typeof e.data === 'string' ? JSON.parse(e.data) : e.data;
            if (m.type === 1 && m.args?.[0] === 'mpv-prop-change') hear(m.args[1].name, m.args[1].data);
            emit('message', m);
        } catch (_) { /* not for us */ }
    });

    // ---- puts the buttons where the page has its own, again each time that it draws those anew
    const opener = (like, more, ...inside) => h('a', { class: [...like.classList].filter((c) => c !== 'selected' && !c.includes('fullscreen')).join(' ') + ' sv-nav' + more, title: 'Stremio Video', role: 'link', tabindex: '0', style: 'cursor: pointer',
        onclick: (e) => { e.stopPropagation(); openPage(); }, onkeydown: (e) => { if (e.key === 'Enter') openPage(); } }, ...inside);
    const place = () => {
        if (!connected) return;
        const bar = find('control-bar-buttons-menu-container');
        if (bar && !bar.querySelector('.sv-own')) {
            const like = find('control-bar-button-', bar) || bar.firstElementChild, shape = like && like.querySelector('svg');
            if (like) bar.prepend(h('div', { class: [...like.classList].filter((c) => c !== 'disabled' && !c.includes('inline')).join(' ') + ' sv-own', title: 'Stremio Video', role: 'button', tabindex: '-1', onclick: () => (menu ? closeMenu() : openMenu('menu')) }, icon(shape?.getAttribute('class'))));
        }
        for (const nav of document.querySelectorAll('[class*="vertical-nav-bar-container"]')) {   // the page keeps the ones of earlier places, hidden
            if (nav.querySelector('.sv-nav') || nav.children.length < 2) continue;
            const like = [...nav.children].find((c) => !c.classList.contains('selected')) || nav.lastElementChild, parts = like.children;
            nav.append(opener(like, '', icon(parts[0]?.getAttribute('class')), h('div', { class: parts[1]?.getAttribute('class') || '' }, 'Video')));
        }
        // Our two keys in Stremio's list of shortcuts, under the player's.
        for (const row of document.querySelectorAll('[data-row="playPause"]')) {
            if (row.parentElement.querySelector('[data-row="sv-menu"]')) continue;
            for (const [id, label, key] of [['sv-menu', 'Stremio Video menu', 'E'], ['sv-who', 'Who is on the screen', 'X']]) {
                const mine = row.cloneNode(true), [combo, ...others] = mine.querySelectorAll('[class*="combo-"]'), name = mine.querySelector('[class*="label-"]');
                if (!combo || !name) break;
                mine.dataset.row = id;
                name.textContent = label;
                combo.replaceChildren(h('kbd', {}, key));
                for (const other of others) other.remove();
                row.parentElement.append(mine);
            }
        }
        // The page's "minimalistic" navigation hides that bar and floats: there it is a round button next to the one for the whole screen.
        const floating = find('floating-nav'), full = floating && find('fullscreen-button', floating);
        if (full && !floating.querySelector('.sv-nav')) full.before(opener(full, ' sv-round', icon(full.querySelector('svg')?.getAttribute('class'))));
    };
    // ---- for the other files: what they need of this one, and what happens in the page
    const heard = { told: [], route: [], place: [], core: [], message: [] };
    const emit = (what, ...args) => { for (const f of heard[what]) try { f(...args); } catch (e) { console.warn('Stremio Video', what, e); } };
    const parts = (hash) => { const [, name, ...rest] = hash.replace(/^[^#]*/, '').split('?')[0].split('/').map((p) => { try { return decodeURIComponent(p); } catch (_) { return p; } }); return name === 'player' ? { name, type: rest[3], id: rest[4], video: rest[5] } : { name: name || 'board', type: rest[0], id: rest[1], video: rest[2] }; };
    Object.assign(sv, { walk, preset, loaded, redraw: () => sync(), set: { row: setRow, toggle: setToggle, choice: setChoice, group: setGroup }, h, icon, find, ask, draw, row, toggle, options, groups, note: tellNote, parts, openPage, closeMenu,
        told: () => told, connected: () => connected, playing: () => playing, on: (what, f) => heard[what].push(f),
        state: (model) => window.core ? window.core.getState(model) : Promise.reject(new Error('not ready')),   // what Stremio itself knows
        dispatch: (action, model) => window.core?.dispatch(action, model),
        // What the page's React keeps for an element, or for one around it. Its names are those of Stremio's source.
        kept: (element, name) => { const key = element && Object.keys(element).find((k) => k.startsWith('__reactFiber$')); for (let f = key && element[key], i = 0; f && i < 14; f = f.return, i++) if (f.memoizedProps && f.memoizedProps[name] !== undefined) return f.memoizedProps[name]; } });
    // Stremio draws subtitles of addons itself, where none of our choices reach them. One that it takes for a styled one it hands to the player instead.
    const toPlayer = () => {
        const get = window.core.getState;
        window.core.getState = async (model) => {
            const state = await get.call(window.core, model);
            if (model === 'player') for (const track of [...state?.subtitles || [], ...state?.selected?.stream?.subtitles || []]) { track.format = 'ass'; links.add(track.url); }   // its own link is what Stremio tries second
            return state;
        };
    };
    // If the player does not have it after 10 s, Stremio fetches it to draw it itself, and reads it as the styled one that it was made out to be. So it gets that.
    // shortcut: italics are lost on this way back. Keep them if someone misses them.
    const cues = (text) => text.replace(/\r/g, '').split(/\n\s*\n/).map((block) => {   // of SRT and VTT, times in milliseconds
        const lines = block.trim().split('\n'), i = lines.findIndex((l) => l.includes('-->'));
        const t = i >= 0 && lines[i].match(/(?:(\d+):)?(\d+):(\d+)[,.](\d+)\s*-->\s*(?:(\d+):)?(\d+):(\d+)[,.](\d+)/);
        const ms = (h, m, s, part) => ((+h || 0) * 3600 + +m * 60 + +s) * 1000 + +part.padEnd(3, '0').slice(0, 3);
        return t && lines.length > i + 1 && { startTime: ms(...t.slice(1, 5)), endTime: ms(...t.slice(5, 9)), text: lines.slice(i + 1).join('\n') };
    }).filter(Boolean);
    const asStyled = (text) => {
        if (/^\s*\[(Script Info|V4\+? Styles|Events)\]/im.test(text)) return text;
        const at = (ms) => `${Math.floor(ms / 3600000)}:${String(Math.floor(ms / 60000) % 60).padStart(2, '0')}:${String(Math.floor(ms / 1000) % 60).padStart(2, '0')}.${String(Math.floor(ms / 10) % 100).padStart(2, '0')}`;
        const lines = cues(text).map((c) => `Dialogue: 0,${at(c.startTime)},${at(c.endTime)},Default,,0,0,0,,${c.text.replace(/\n/g, '\\N')}`);
        return `[Script Info]\nScriptType: v4.00+\nPlayResX: 384\nPlayResY: 288\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Arial,16,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n${lines.join('\n')}\n`;
    };
    const fetched = window.fetch;
    window.fetch = async (url, ...rest) => {
        const since = Date.now() - handed, answer = await fetched.call(window, url, ...rest);
        if (!(since > 9500 && since < 20000 && links.has(url)) || !answer.ok) return answer;
        const bytes = await answer.arrayBuffer(), head = new Uint8Array(bytes, 0, Math.min(2, bytes.byteLength));
        const wide = head[0] === 0xff && head[1] === 0xfe ? 'utf-16le' : head[0] === 0xfe && head[1] === 0xff ? 'utf-16be' : null;
        // Otherwise each byte stays what it is, so that Stremio still finds out which letters they are.
        const text = wide ? new TextDecoder(wide).decode(bytes) : Array.from(new Uint8Array(bytes), (b) => String.fromCharCode(b)).join('');
        const out = asStyled(text.replace(/^\xef\xbb\xbf/, ''));
        return new Response(wide ? new TextEncoder().encode(out) : Uint8Array.from(out, (c) => c.charCodeAt(0)), { status: answer.status });
    };
    // Stremio's Live Sync lists the lines of a subtitle, which it only has when it draws it itself. When the player draws, they are read here and put where its page
    // keeps them. Whether the button shows stays Stremio's own choice.
    let read = null;
    const liveSync = async () => {
        let kept;
        walk((f) => { for (let h = f.memoizedState; h && !kept && typeof h === 'object'; h = h.next) if (h.memoizedState?.extraSubtitlesPreview && h.queue?.dispatch) kept = h; return kept; });
        const state = kept?.memoizedState, id = state?.selectedExtraSubtitlesTrackId;
        if (!id) { read = null; return; }
        const url = !state.extraSubtitlesPreview.length && read !== id && state.extraSubtitlesTracks.find((t) => t.id === id)?.url;
        if (!url) return;
        read = id;
        const lines = cues(await (await fetched.call(window, url)).text());
        kept.queue.dispatch((now) => (now.selectedExtraSubtitlesTrackId === id && !now.extraSubtitlesPreview.length ? { ...now, extraSubtitlesPreview: lines } : now));
    };
    // Stremio's core says which of its models changed through this function, which the page sets once.
    const listen = (tries = 0) => {
        const own = window.onCoreEvent;
        if (!own) return tries < 1500 ? setTimeout(listen, 200, tries + 1) : console.warn('Stremio Video: window.onCoreEvent is missing after 5 minutes. Did Stremio change its page?');
        toPlayer();
        window.onCoreEvent = (event) => { own(event); if (event?.name === 'NewState') emit('core', event.args); };
        emit('core', []);
    };
    const start = () => {
        document.head.append(style);
        listen();
        // Stremio turns the wheel into the volume and a held button into double speed, wherever they happen. Not in our own layers.
        for (const what of ['wheel', 'mousedown']) document.addEventListener(what, (e) => { if (e.target.closest?.('.sv-layer')) e.stopPropagation(); });
        // A change is looked at at once. Those that follow within 50 ms are looked at together, at the end of that time.
        let resting = false, more = false;
        const changed = () => {
            if (resting) { more = true; return; }
            resting = true;
            setTimeout(() => { resting = false; if (more) { more = false; changed(); } }, 50);
            place();
            sync();
            if (connected) emit('place');
            if (inPlayer() && find('subtitles-menu')) liveSync().catch((e) => console.warn('Stremio Video', e));
        };
        new MutationObserver(changed).observe(document.body, { childList: true, subtree: true });
        document.addEventListener('input', (e) => { if (asked && e.target.closest?.('nav')) setTimeout(sync, 60); }, true);   // the search: its count is only letters that change
        // Stremio mostly changes the address without an event, so its own ways to do that are listened to as well.
        let was = location.href;
        const moved = () => {
            if (location.href === was) return;
            const old = was;
            was = location.href;
            emit('route', parts(was), parts(old));
            look();
            sync();
            if (!inPlayer()) { ask('left'); closeMenu(); if (pinned) { pinned.remove(); pinned = null; showing('stats', false); } } else if (connected && localStorage.getItem('stremioVideoPinned')) pin(true);
        };
        for (const way of ['pushState', 'replaceState']) { const own = history[way]; history[way] = function (...all) { const done = own.apply(this, all); queueMicrotask(moved); return done; }; }
        addEventListener('popstate', moved);
        addEventListener('hashchange', moved);
        look();
        send('mpv-observe-prop', TELL);
        ask('hello');
        place();
    };
    document.body ? start() : addEventListener('DOMContentLoaded', start);
})();
