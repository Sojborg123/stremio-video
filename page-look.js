// How things look: themes for all of Stremio, and subtitles that can be moved with the mouse. page.js comes first.
(() => {
    const sv = window.stremioVideo;
    if (!sv || !sv.h) return;
    const { h } = sv, root = document.documentElement, scale = () => parseFloat(getComputedStyle(root).getPropertyValue('--interface-scale')) || 1;
    const style = h('style', {}, `
html.sv-grab, html.sv-grab * { cursor: grab !important; } html.sv-drag, html.sv-drag * { cursor: grabbing !important; }
.sv-frame { border: 1.5px dashed rgba(255,255,255,.75); border-radius: .5rem; box-shadow: 0 0 0 1px rgba(0,0,0,.35); pointer-events: none; } .sv-frame span { position: absolute; left: 50%; bottom: calc(100% + .5rem); transform: translateX(-50%); padding: .2rem .7rem; border-radius: 999px; background: rgba(12,11,17,.85); color: #fff; font-size: .85rem; font-weight: 600; white-space: nowrap; }
.sv-themes { display: grid; grid-template-columns: repeat(auto-fill, minmax(11rem, 1fr)); gap: 1rem; padding: .75rem 0; } .sv-theme { position: relative; padding: 0; border: 2px solid transparent; border-radius: .9rem; background: none; color: inherit; font: inherit; text-align: left; cursor: pointer; } .sv-theme:hover, .sv-theme:focus-visible { border-color: color-mix(in srgb, var(--foreground-color-primary) 35%, transparent); outline: none; } .sv-theme.sv-on { border-color: var(--accent-background-color); }
.sv-mini { display: flex; flex-direction: column; gap: .45rem; height: 6.6rem; padding: .8rem; border-radius: .75rem; box-shadow: inset 0 0 0 1px rgba(255,255,255,.07); } .sv-mini i { display: block; height: .5rem; border-radius: 1rem; } .sv-mini div { display: flex; gap: .4rem; margin-top: auto; } .sv-mini div i { width: 1.9rem; height: 2.3rem; border-radius: .35rem; } .sv-name { display: flex; align-items: center; gap: .5rem; padding: .5rem .35rem .35rem; font-size: .9rem; font-weight: 600; }
.sv-name button { margin-left: auto; padding: 0 .5rem; border: 0; border-radius: 999px; background: none; color: inherit; font: inherit; opacity: .5; cursor: pointer; } .sv-name button:hover { opacity: 1; background: var(--surface-background-color); }
.sv-css { width: 100%; min-height: 8rem; margin: .25rem 0 .75rem; padding: .8rem 1rem; border: 0; border-radius: .6rem; background: rgba(0,0,0,.28); color: inherit; font: .85rem/1.5 Consolas, monospace; resize: vertical; } .sv-css:focus-visible, .sv-text:focus-visible { outline: 2px solid var(--foreground-color-primary); } .sv-text { width: 12rem; height: 2.6rem; padding: 0 1rem; border: 0; border-radius: 999px; background: var(--surface-background-color); color: inherit; font: inherit; }
html[data-sv-screen], html[data-sv-screen] body { background: transparent !important; } html[data-sv-screen] #app { opacity: 0; pointer-events: none; }
.sv-screen { left: 50%; bottom: 4rem; width: 40rem; max-width: calc(100% - 4rem); transform: translateX(-50%); padding: 1.25rem 1.5rem .75rem; border-radius: var(--border-radius); background: #0b0b0d; color: #9a9a9a; text-align: center; } .sv-screen input { flex: 1; appearance: none; height: .4rem; border-radius: 1rem; background: #3a3a40; cursor: pointer; } .sv-screen input::-webkit-slider-thumb { appearance: none; width: 1.4rem; height: 1.4rem; border-radius: 50%; background: #c8c8c8; } .sv-screen input:focus-visible { outline: 2px solid #c8c8c8; outline-offset: .6rem; } .sv-screen .sv-button { background: #1c1c20; } .sv-screen .sv-on { color: #e8e8e8; }
html[data-sv-backdrop]:not([data-sv-player]) #app::before { content: ""; position: fixed; inset: 0; z-index: -1; background: var(--sv-backdrop) center / cover no-repeat; opacity: var(--sv-backdrop-strength, .35); pointer-events: none; }
`);
    document.head.append(style);

    // ---------------------------------------------------------------- themes
    // back: the two colours of the background. accent: what is chosen. action: Play and switches. text. Everything else is made from those.
    const BUILT_IN = [
        ['stremio', 'Stremio', null],
        ['black', 'Pure black', { back: ['#000000', '#000000'], accent: '#E8E6E3', action: '#F5F5F5', text: '#F2F2F2' }],   // for OLED screens: those dots are off
        ['midnight', 'Midnight', { back: ['#070B16', '#12203B'], accent: '#6FB7FF', action: '#3B82F6', text: '#EAF2FF' }],
        ['cinema', 'Cinema', { back: ['#0B0B0C', '#17171A'], accent: '#E50914', action: '#E50914', text: '#F5F5F5' }],
        ['mocha', 'Catppuccin', { back: ['#11111B', '#1E1E2E'], accent: '#CBA6F7', action: '#A6E3A1', text: '#CDD6F4' }],
        ['tokyo', 'Tokyo Night', { back: ['#16161E', '#24283B'], accent: '#7AA2F7', action: '#9ECE6A', text: '#C0CAF5' }],
        ['nord', 'Nord', { back: ['#242933', '#3B4252'], accent: '#88C0D0', action: '#A3BE8C', text: '#ECEFF4' }],
        ['dracula', 'Dracula', { back: ['#21222C', '#343746'], accent: '#BD93F9', action: '#50FA7B', text: '#F8F8F2' }],
        ['gruvbox', 'Gruvbox', { back: ['#1D2021', '#32302F'], accent: '#FABD2F', action: '#B8BB26', text: '#EBDBB2' }],
        ['rose', 'Rosé Pine', { back: ['#191724', '#26233A'], accent: '#EBBCBA', action: '#9CCFD8', text: '#E0DEF4' }],
        ['forest', 'Forest', { back: ['#08110D', '#16291F'], accent: '#8FD6A3', action: '#3FA66B', text: '#E9F5EC' }],
        ['sunset', 'Sunset', { back: ['#1A0B1E', '#3B1634'], accent: '#FF9E64', action: '#F7567C', text: '#FFEFE6' }],
    ];
    const KEY = 'stremioVideoThemes', PICTURE = 'stremioVideoBackdrop';
    const read = () => { try { return JSON.parse(localStorage.getItem(KEY)) || null; } catch (_) { return null; } };
    let chosen = read() || { use: 'stremio', own: [] }, picture = (() => { try { return localStorage.getItem(PICTURE); } catch (_) { return null; } })();
    const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)), bright = (hex) => { const [r, g, b] = rgb(hex).map((v) => ((v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
    const over = (hex) => (bright(hex) > 0.36 ? '#14131A' : '#FFFFFF');   // letters that can be read on that colour
    const mix = (a, b, share) => { const x = rgb(a), y = rgb(b); return '#' + x.map((v, i) => Math.round(v + (y[i] - v) * share).toString(16).padStart(2, '0')).join('').toUpperCase(); };
    const theme = (id = chosen.use) => (BUILT_IN.find((t) => t[0] === id) || [])[2] || chosen.own.find((t) => t.id === id) || null;
    const sheet = h('style', { id: 'sv-theme' });
    const apply = () => {
        const t = theme(), more = chosen.more || {}, rules = [];
        if (t) {
            const [a, b] = t.back, black = bright(a) < 0.0006, panel = black ? '#0E0E10' : mix(a, b, 0.55);
            rules.push(`:root:root { --background-color-primary: ${a}; --background-color-secondary: ${b}; --foreground-color-primary: ${t.text}; --foreground-color-secondary: ${mix(t.text, a, 0.3)}; --surface-background-color: color-mix(in srgb, ${t.text} ${black ? 9 : 7}%, transparent); --overlay-background-color: color-mix(in srgb, ${a} 72%, transparent);`
                + ` --modal-background-color: ${panel}; --modal-backdrop-color: rgba(0,0,0,.5); --drop-shadow-color: rgba(0,0,0,.6); --accent-background-color: ${t.accent}; --accent-foreground-color: ${over(t.accent)}; --action-background-color: ${t.action}; --action-foreground-color: ${over(t.action)}; --filters-color: ${mix(t.accent, a, 0.35)}; }`);
        }
        if (more.round !== undefined) rules.push(`:root:root { --border-radius: ${more.round}rem; }`);
        if (more.lights === false) rules.push(':root:root { --theme-lights: none !important; --theme-texture: none !important; --theme-scene: none !important; }');
        if (more.css) rules.push(more.css);
        sheet.textContent = rules.join('\n');
        if (!sheet.isConnected) document.head.append(sheet);
        root.toggleAttribute('data-sv-backdrop', !!picture);
        root.style.setProperty('--sv-backdrop', picture ? `url("${picture}")` : 'none');
        root.style.setProperty('--sv-backdrop-strength', String(more.strength ?? 0.35));
    };
    const save = () => {
        try { localStorage.setItem(KEY, JSON.stringify(chosen)); } catch (_) { /* it still shows until Stremio is closed */ }
        sv.ask('themes', { themes: chosen });   // and a copy next to the other settings
        apply();
        sv.redraw();
    };
    apply();
    const seen = () => root.toggleAttribute('data-sv-player', sv.parts(location.hash).name === 'player');
    sv.on('route', seen);
    seen();
    sv.on('told', (told) => { const kept = told.set?.themes; if (kept?.use && !read()) { chosen = { own: [], ...kept, own: Array.isArray(kept.own) ? kept.own : [] }; try { localStorage.setItem(KEY, JSON.stringify(chosen)); } catch (_) { /* as above */ } apply(); } });

    // A change to a theme that comes with the app becomes a theme of the user's own.
    const edit = (change) => {
        let mine = chosen.own.find((t) => t.id === chosen.use);
        if (!mine) {
            const from = theme() || { back: ['#0C0B11', '#1A173E'], accent: '#7B5BF5', action: '#22B365', text: '#F0F0F2' }, name = (BUILT_IN.find((t) => t[0] === chosen.use) || [])[1];
            mine = { id: 'own' + Date.now().toString(36), name: name && name !== 'Stremio' ? `My ${name}` : 'My theme', ...JSON.parse(JSON.stringify(from)) };
            chosen.own.push(mine);
            chosen.use = mine.id;
        }
        change(mine);
        save();
    };
    const card = (id, name, t, own) => {
        const c = t || { back: ['#0C0B11', '#1A173E'], accent: '#7B5BF5', action: '#22B365', text: '#E6E6E6' };
        return h('div', { class: 'sv-theme' + (chosen.use === id ? ' sv-on' : ''), role: 'radio', tabindex: '0', 'aria-checked': String(chosen.use === id), 'aria-label': name, 'data-key': id, onclick: () => { chosen.use = id; save(); }, onkeydown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); chosen.use = id; save(); } } },
            h('div', { class: 'sv-mini', style: `background: linear-gradient(41deg, ${c.back[0]}, ${c.back[1]})` }, h('i', { style: `width: 62%; background: ${c.text}` }), h('i', { style: `width: 40%; background: ${c.text}; opacity: .35` }), h('div', {}, h('i', { style: `background: ${c.accent}` }), h('i', { style: `background: ${c.action}` }), h('i', { style: `background: ${c.text}; opacity: .12` }))),
            h('div', { class: 'sv-name' }, name, own && h('button', { 'aria-label': `Delete ${name}`, title: 'Delete', onclick: (e) => { e.stopPropagation(); chosen.own = chosen.own.filter((t) => t.id !== id); if (chosen.use === id) chosen.use = 'stremio'; save(); } }, '×')));
    };
    const colour = (label, help, value, set) => sv.set.row(label, help, h('div', { class: 'sv-colours' }, h('label', { class: 'sv-colour', style: `background: ${value}` }, h('input', { type: 'color', value, 'aria-label': label, style: 'position: absolute; inset: 0; width: 100%; height: 100%; opacity: 0; cursor: pointer', 'data-key': 'colour', onchange: (e) => set(e.target.value.toUpperCase()) }))));
    const choose = (file) => {   // not larger than it has to be: there is room for about five million letters
        if (!file) return;
        const image = new Image();
        image.onload = () => {
            const by = Math.min(1, 2560 / image.width, 1440 / image.height), canvas = h('canvas', { width: Math.round(image.width * by), height: Math.round(image.height * by) });
            canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
            URL.revokeObjectURL(image.src);
            for (const quality of [0.85, 0.7, 0.5]) { picture = canvas.toDataURL('image/jpeg', quality); try { localStorage.setItem(PICTURE, picture); break; } catch (_) { /* smaller */ } }
            save();
        };
        image.onerror = () => sv.note('That is no picture that can be shown.');
        image.src = URL.createObjectURL(file);
    };
    // They sit in Stremio's Interface section, under its own theme.
    sv.pages.push({ key: () => [chosen, !!picture, picture?.length], draw: () => {
        const t = theme() || { back: ['#0C0B11', '#1A173E'], accent: '#7B5BF5', action: '#22B365', text: '#F0F0F2' }, mine = chosen.own.find((o) => o.id === chosen.use), more = chosen.more || {}, set = (key) => (value) => { chosen.more = { ...more, [key]: value }; save(); };
        const { row, toggle, choice, group } = sv.set;
        const pickOf = (label, list, now, act) => choice(label, label, list, list.findIndex((o) => o[1] === now), (i) => act(list[i][1]));
        const wide = { wide: true };
        const boxes = [group('Themes', h('div', { style: 'padding: 0 1.25rem' }, h('div', { class: 'sv-themes', role: 'radiogroup', 'aria-label': 'Theme' }, BUILT_IN.map(([id, name, c]) => card(id, name, c)), chosen.own.map((o) => card(o.id, o.name, o, true))))),
            group(mine ? 'Your theme' : 'Make it your own',
                mine && row('Name', null, h('input', { class: 'sv-text', value: mine.name, maxlength: '30', 'aria-label': 'Name', 'data-key': 'name', onkeydown: (e) => { e.stopPropagation(); if (e.key === 'Enter') e.target.blur(); }, onchange: (e) => edit((o) => { o.name = e.target.value.trim() || 'My theme'; }) })),
                colour('Background', 'The darker side.', t.back[0], (v) => edit((o) => { o.back[0] = v; })), colour('Background, other side', 'Both sides run into each other.', t.back[1], (v) => edit((o) => { o.back[1] = v; })),
                colour('Chosen things', 'The place you are at, sliders and marks.', t.accent, (v) => edit((o) => { o.accent = v; })), colour('Buttons', 'Play, and switches that are on.', t.action, (v) => edit((o) => { o.action = v; })), colour('Letters', null, t.text, (v) => edit((o) => { o.text = v; }))),
            group('For every theme',
                row('Picture behind everything', picture ? 'Not while a video plays.' : 'One from your PC.', h('div', { class: 'sv-colours' }, h('label', { class: 'sv-button', style: 'display: flex; align-items: center; cursor: pointer' }, picture ? 'Another one' : 'Choose', h('input', { type: 'file', accept: 'image/*', style: 'display: none', onchange: (e) => choose(e.target.files[0]) })), picture && h('button', { class: 'sv-button', 'data-key': 'none', onclick: () => { picture = null; localStorage.removeItem(PICTURE); save(); } }, 'Remove'))),
                picture && row('How strong it shows', null, pickOf('How strong it shows', [['Light', 0.18], ['Medium', 0.35], ['Strong', 0.6]], more.strength ?? 0.35, set('strength')), wide),
                row('Corners', null, pickOf('Corners', [['Sharp', 0], ['Normal', undefined], ['Round', 1.4]], more.round, set('round')), wide),
                row('Seasonal lights', 'Stremio hangs them up on some holidays.', toggle('Seasonal lights', more.lights !== false, (v) => set('lights')(v ? undefined : false))),
                row('Your own CSS', 'For those who know it. Shows as soon as you click somewhere else.'), h('div', { style: 'padding: 0 1.25rem' }, h('textarea', { class: 'sv-css', spellcheck: 'false', 'aria-label': 'Your own CSS', 'data-key': 'css', placeholder: ':root { --border-radius: 1rem; }', onkeydown: (e) => e.stopPropagation(), onchange: (e) => set('css')(e.target.value || undefined) }, more.css || '')))];
        for (const box of boxes) box.dataset.from = 'themes';
        return boxes;
    } });

    // ---------------------------------------------------------------- one truth with Stremio's settings
    // The player script keeps what is chosen about subtitles (subs.lua). It hears what Stremio's settings say, and says what they have to be changed to.
    let said = '', pushed = 0;
    const settings = async () => (await sv.state('ctx'))?.profile?.settings;
    const theirs = async () => {
        const s = sv.connected() && await settings();
        if (!s) return;
        const colour = (c) => c?.slice(0, 7).toUpperCase();
        const now = { size: s.subtitlesSize, y: 100 - s.subtitlesOffset, color: colour(s.subtitlesTextColor), edge: colour(s.subtitlesOutlineColor), bold: s.subtitlesBold, ass: s.assSubtitlesStyling,
            surround: s.surroundSound, audio: s.audioLanguage || undefined, second: s.secondarySubtitlesLanguage || undefined };
        const text = JSON.stringify(now);
        if (text !== said) { said = text; sv.ask('theirs', now); }
    };
    const change = async (set) => {
        const s = await settings();
        if (!s) return;
        const names = { size: 'subtitlesSize', color: 'subtitlesTextColor', edge: 'subtitlesOutlineColor', bold: 'subtitlesBold', ass: 'assSubtitlesStyling', surround: 'surroundSound' }, args = { ...s };
        for (const [k, v] of Object.entries(set)) {
            if (k === 'y') args.subtitlesOffset = 100 - v;
            else args[names[k]] = k === 'color' || k === 'edge' ? v + (args[names[k]]?.slice(7) || 'FF') : v;
        }
        sv.dispatch({ action: 'Ctx', args: { action: 'UpdateSettings', args } });
    };
    sv.on('core', (models) => { if (!models.length || models.includes('ctx')) theirs().catch(() => {}); });
    sv.on('told', (told) => {
        if (!said) theirs().catch(() => {});
        if (told.push && told.push.n !== pushed) { pushed = told.push.n; change(told.push.set).catch((e) => console.warn('Stremio Video', e)); }
    });

    // ---------------------------------------------------------------- how bright the screen can get
    // Squares in an area as bright as HDR goes, which the player shows, see installer/hdr_test.py. They are gone from the brightness on that the screen cannot do.
    const nits = (i) => Math.round(25 * 1.06 ** i) * 10, LAST = 48;
    let test = null, ended = 0;
    const stop = (save) => { if (!test) return; test.remove(); test = null; root.removeAttribute('data-sv-screen'); sv.ask('screen', save ? { save } : {}); };
    sv.on('told', (told) => {
        if (!told.screen || told.screen.n === ended) { if (!told.screen) stop(); return; }
        ended = told.screen.n;
        if (!matchMedia('(dynamic-range: high)').matches) { sv.ask('screen', {}); sv.note('HDR is off. Turn it on in Windows, with the Windows key + Alt + B, and start the test again.', 9); return; }
        const value = h('div', { class: 'sv-title', style: 'min-width: 6rem; text-align: right' }), slider = h('input', { type: 'range', min: '0', max: String(LAST), value: '0', 'aria-label': 'Brightness of the squares', oninput: () => show() });
        const show = () => { value.textContent = `${nits(+slider.value)} nits`; sv.ask('screen', { at: +slider.value }); };
        test = h('div', { class: 'sv-layer sv-screen', role: 'dialog', 'aria-label': 'Find out what your screen can do' }, h('div', { class: 'sv-title' }, 'Move the slider to the right until the squares are only just gone'),
            h('div', { class: 'sv-dim' }, 'If you never see squares, or still see them at the far end, choose “As Windows says”.'), h('div', { class: 'sv-row' }, slider, value),
            h('div', { class: 'sv-row', style: 'justify-content: flex-end; gap: .75rem' }, h('button', { class: 'sv-button', onclick: () => stop() }, 'Cancel'), h('button', { class: 'sv-button sv-on', onclick: () => stop(nits(+slider.value)) }, 'Use this')));
        document.body.append(test);
        root.setAttribute('data-sv-screen', '');
        slider.focus();
        show();
    });
    addEventListener('keydown', (e) => { if (test) { e.stopPropagation(); if (e.key === 'Escape') { e.preventDefault(); stop(); } } }, true);
    sv.on('route', () => stop());

    // ---------------------------------------------------------------- subtitles: take them with the mouse and put them elsewhere
    const measure = document.createElement('canvas').getContext('2d');
    let frame = null, drag = null, skip = false;
    // About where the player draws them: it counts in parts of the window's height, 720 of them.
    const place = () => {
        const s = sv.told().sub;
        if (!s || sv.parts(location.hash).name !== 'player' || !s.image && !s.text) return null;
        const unit = innerHeight / 720, lines = (s.text || '').replace(/\{[^}]*\}/g, '').split('\n'), size = s.image ? 30 : s.size * 0.86;
        measure.font = `${s.bold ? 700 : 400} ${size * unit}px '${s.font}', sans-serif`;
        const wide = s.image ? innerWidth * 0.5 : Math.min(innerWidth * 0.95, Math.max(...lines.map((l) => measure.measureText(l).width)) + 24 * unit), high = (s.image ? 70 : lines.length * size * 1.25 + 12) * unit, low = (720 - 34) * unit, y = (drag?.y ?? s.y) / 100, bottom = low * y + (high + 34 * unit) * (1 - y);
        return { x: s.x === 'left' ? 70 * unit - 12 * unit : s.x === 'right' ? innerWidth - wide - 58 * unit : (innerWidth - wide) / 2, y: bottom - high, wide, high, span: low - high - 34 * unit, now: s.y };
    };
    const inside = (e, p) => p && e.clientX > p.x - 8 && e.clientX < p.x + p.wide + 8 && e.clientY > p.y - 8 && e.clientY < p.y + p.high + 8;
    const free = (e) => !e.target.closest?.('.sv-layer, [class*="control-bar"], [class*="side-drawer"], [class*="nav-bar"], [class*="menu"], [class*="popup"], button, a, input');
    const show = (p) => {
        if (!p) { frame?.remove(); frame = null; root.classList.remove('sv-grab'); return; }
        if (!frame) { frame = h('div', { class: 'sv-layer sv-frame' }, h('span', {}, 'Drag to move')); document.body.append(frame); }
        const by = scale();
        Object.assign(frame.style, { left: `${p.x / by}px`, top: `${p.y / by}px`, width: `${p.wide / by}px`, height: `${p.high / by}px` });
        root.classList.toggle('sv-grab', !drag);
    };
    addEventListener('mousedown', (e) => {
        if (e.button !== 0 || !free(e)) return;
        const p = place();
        if (!inside(e, p)) return;
        e.stopImmediatePropagation();   // or the video would play faster, as it does while the mouse is held
        drag = { from: [e.clientX, e.clientY], y: p.now, start: p.now, span: Math.max(p.span, 1), moved: false, sent: 0 };
    }, true);
    addEventListener('mousemove', (e) => {
        if (!drag) {
            if (sv.told().sub || frame) show(free(e) && inside(e, place()) ? place() : null);
            return;
        }
        const down = e.clientY - drag.from[1];
        if (!drag.moved && Math.hypot(down, e.clientX - drag.from[0]) < 6) return;
        drag.moved = true;
        root.classList.add('sv-drag');
        e.stopImmediatePropagation();
        drag.y = Math.max(0, Math.min(106, drag.start + down / drag.span * 100));
        drag.x = e.clientX < innerWidth * 0.28 ? 'left' : e.clientX > innerWidth * 0.72 ? 'right' : 'center';
        if (performance.now() - drag.sent > 30) { drag.sent = performance.now(); sv.ask('move', { y: drag.y }); }
        show(place());
    }, true);
    addEventListener('mouseup', (e) => {
        if (!drag) return;
        const was = drag;
        drag = null;
        root.classList.remove('sv-drag');
        if (!was.moved) return;
        e.stopImmediatePropagation();
        skip = true;
        setTimeout(() => { skip = false; }, 50);
        sv.ask('move', { y: was.y, x: was.x, done: true });
        show(null);
    }, true);
    addEventListener('click', (e) => { if (skip) { skip = false; e.stopImmediatePropagation(); e.preventDefault(); } }, true);   // it was a drag, so the video does not stop
    sv.on('route', () => { drag = null; show(null); });
})();
