// Star map: start from something you love and walk outwards. It puts the titles in their places and moves them; what a poster and the card look like is up to the page around it (page-find.js).
(() => {
    const h = window.stremioVideo?.h || ((tag, props, ...inside) => {
        const e = document.createElement(tag);
        for (const [k, v] of Object.entries(props || {}))
            if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
            else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v === true ? '' : v);
        e.append(...inside.flat().filter((x) => x !== undefined && x !== null && x !== false));
        return e;
    });
    const svg = (tag, props, ...kids) => {
        const e = document.createElementNS('http://www.w3.org/2000/svg', tag);
        for (const [k, v] of Object.entries(props || {})) e.setAttribute(k, String(v));
        e.append(...kids);
        return e;
    };
    const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
    const overlap = (a, b, pad = 0) => {
        const ox = Math.min(a.r, b.r) - Math.max(a.l, b.l) + pad, oy = Math.min(a.b, b.b) - Math.max(a.t, b.t) + pad;
        return ox > 0 && oy > 0 ? { ox, oy } : null;
    };
    const rectOf = (n) => ({ l: n.x - n.boxW / 2, r: n.x + n.boxW / 2, t: n.y - n.topH, b: n.y + n.botH });
    let ctx = null;
    const textWidth = (text, font) => ((ctx = ctx || document.createElement('canvas').getContext('2d'))
        ? (ctx.font = font, ctx.measureText(text).width) : text.length * 8);

    const STYLE_ID = 'sv-map-style';
    const CSS = `
.sv-map { --sv-map-ease: cubic-bezier(.2, .7, .2, 1); --sv-map-second: color-mix(in srgb, var(--foreground-color-primary) 64%, transparent); --sv-map-third: color-mix(in srgb, var(--foreground-color-primary) 46%, transparent); position: relative; width: 100%; height: 100%; overflow: hidden; user-select: none; color: var(--foreground-color-primary); }
:where(.sv-map) :where(div, [class*="sv-map-"]):not([class*="poster-"], [class*="poster-"] *) { overflow: visible; }
.sv-map-bg, .sv-map-rings, .sv-map-stage { position: absolute; inset: 0; } .sv-map-bg, .sv-map-rings { pointer-events: none; width: 100%; height: 100%; } .sv-map-rings { z-index: 1; } .sv-map-stage { z-index: 2; }
.sv-map-bg { object-fit: cover; opacity: 0; transition: opacity .9s ease; mask-image: radial-gradient(ellipse 52% 54% at 50% 49%, #000, rgba(0, 0, 0, .4) 55%, transparent 88%); }
.sv-map-bg.sv-map-on { opacity: .16; }
.sv-map-ring-1, .sv-map-ring-2, .sv-map-ring-3 { stroke: color-mix(in srgb, var(--foreground-color-primary) 5%, transparent); }
.sv-map-tether, .sv-map-tether-dot { opacity: 0; transition: opacity .25s var(--sv-map-ease); } .sv-map-tether { fill: none; stroke: var(--sv-map-third); } .sv-map-tether-dot { fill: var(--sv-map-second); }
.sv-map-tether.sv-map-show, .sv-map-tether-dot.sv-map-show { opacity: 1; }
.sv-map-group { position: absolute; left: 0; top: 0; z-index: 2; pointer-events: none; white-space: nowrap; font-size: 1.25rem; line-height: 1.75rem; font-weight: 600; color: var(--sv-map-second); opacity: 0; transition: transform .6s var(--sv-map-ease), opacity .45s ease; } .sv-map-group::first-letter { text-transform: uppercase; }
.sv-map-group.sv-map-in { opacity: 1; } .sv-map.sv-map-has-focus .sv-map-group.sv-map-in { opacity: .4; }
.sv-map-node { position: absolute; left: 0; top: 0; z-index: 3; display: flex; flex-direction: column; align-items: center; cursor: pointer; opacity: 0; transition: transform .6s var(--sv-map-ease), opacity .45s ease; }
.sv-map-node.sv-map-in { opacity: 1; } .sv-map-node.sv-map-center { z-index: 4; } .sv-map-node.sv-map-gliding { z-index: 7; } .sv-map-node:hover, .sv-map-node:focus-within { z-index: 5; }
.sv-map-node.sv-map-dimmed { opacity: .3; } .sv-map-node.sv-map-center.sv-map-dimmed { opacity: .8; } .sv-map-node.sv-map-hidden { opacity: 0; pointer-events: none; }
.sv-map-poster { position: relative; flex: none; } .sv-map-plain { position: absolute; inset: 0; display: none; align-items: center; justify-content: center; padding: .5rem; border-radius: var(--border-radius); text-align: center; font-size: .875rem; font-weight: 600; background-color: var(--modal-background-color); } .sv-map-plain.sv-map-show { display: flex; } .sv-map-poster > img { position: relative; display: block; width: 100%; height: 100%; border-radius: var(--border-radius); object-fit: cover; }
.sv-map-name { flex: none; margin-top: .5rem; font-size: .875rem; line-height: 1.25rem; font-weight: 600; text-align: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; transition: color .15s var(--sv-map-ease); }
.sv-map-tier-close .sv-map-name { color: color-mix(in srgb, var(--foreground-color-primary) 80%, transparent); } .sv-map-tier-mid .sv-map-name { color: var(--sv-map-second); } .sv-map-tier-far .sv-map-name { color: var(--sv-map-third); } .sv-map-center .sv-map-name { margin-top: .75rem; font-size: 1rem; line-height: 1.5rem; } .sv-map-node:is(:hover, :focus-within) .sv-map-name { color: var(--foreground-color-primary); }
.sv-map-focus { position: absolute; left: 0; top: 0; z-index: 8; width: 27.5rem; max-width: calc(100% - 3rem); opacity: 0; pointer-events: none; transition: opacity .25s var(--sv-map-ease); } .sv-map-focus.sv-map-open { opacity: 1; pointer-events: auto; }
.sv-map-back { position: absolute; left: 1.5rem; top: 0; z-index: 6; display: flex; align-items: center; gap: .5rem; max-width: 18rem; height: 3rem; padding: 0 1.25rem 0 .875rem; border-radius: 999px; background-color: var(--surface-background-color); backdrop-filter: blur(12px) saturate(1.2); font-size: .9375rem; font-weight: 600; cursor: pointer; opacity: 0; visibility: hidden; transition: opacity .25s var(--sv-map-ease), background-color .15s var(--sv-map-ease); }
.sv-map-back.sv-map-show { opacity: 1; visibility: visible; } .sv-map-back:hover { background-color: color-mix(in srgb, var(--foreground-color-primary) 11%, transparent); } .sv-map-back svg { flex: none; width: 1.125rem; height: 1.125rem; } .sv-map-back-label { font-size: inherit; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sv-map-slider { position: absolute; bottom: 1.75rem; left: 50%; transform: translateX(-50%); display: flex; align-items: center; gap: 1.25rem; z-index: 6; }
.sv-map-slider-label { border-radius: .25rem; font-size: .9375rem; font-weight: 600; color: var(--sv-map-third); white-space: nowrap; cursor: pointer; transition: color .15s var(--sv-map-ease); } .sv-map-slider-label.sv-map-active, .sv-map-slider-label:hover { color: var(--foreground-color-primary); }
.sv-map-track-wrap { position: relative; width: 18rem; height: 1.5rem; display: flex; align-items: center; } .sv-map-track { position: relative; width: 100%; height: .375rem; border-radius: .375rem; background-color: var(--surface-background-color); pointer-events: none; }
.sv-map-track-fill { position: absolute; inset: 0 auto 0 0; border-radius: inherit; background-color: var(--foreground-color-primary); } .sv-map-thumb { position: absolute; top: 50%; width: 1rem; height: 1rem; margin: -.5rem 0 0 -.5rem; border-radius: 50%; background-color: var(--foreground-color-primary); pointer-events: none; }
.sv-map-range { position: absolute; inset: 0; z-index: 1; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: pointer; } .sv-map-range:focus-visible + .sv-map-track { outline: var(--focus-outline-size, 2px) solid var(--foreground-color-primary); outline-offset: .5rem; } .sv-map :is(.sv-map-back, .sv-map-slider-label):focus-visible { outline: var(--focus-outline-size, 2px) solid var(--foreground-color-primary); }
`;

    // One placement solver used for both the map and nudging dimmed posters clear of an open card.
    const separate = (items, obstacles, bounds, gap, iters, anchorIters = 0) => {
        const keepIn = (n) => { n.x = clamp(n.x, bounds.l + n.boxW / 2, bounds.r - n.boxW / 2); n.y = clamp(n.y, bounds.t + n.topH, bounds.b - n.botH); };
        items.forEach(keepIn);
        for (let it = 0; it < iters; it++) {
            const pull = it < anchorIters ? 0.045 * (1 - it / anchorIters) : 0;
            if (pull > 0) for (const n of items) { n.x += (n.tx - n.x) * pull; n.y += (n.ty - n.y) * pull; }
            for (const n of items) for (const ob of obstacles) {
                const ov = overlap(rectOf(n), ob.rect, ob.pad);
                if (!ov) continue;
                if (ob.edge === 'top') n.y += ov.oy + 1;
                else if (ob.edge === 'bottom') n.y -= ov.oy + 1;
                else if (ob.preferY && ov.oy <= ov.ox * 1.4) n.y += (n.y < (ob.rect.t + ob.rect.b) / 2 ? -1 : 1) * (ov.oy + 2);
                else if (ov.ox < ov.oy) n.x += (n.x < (ob.rect.l + ob.rect.r) / 2 ? -1 : 1) * (ov.ox + 1.5);
                else n.y += (n.y < (ob.rect.t + ob.rect.b) / 2 ? -1 : 1) * (ov.oy + 1.5);
            }
            for (let i = 0; i < items.length; i++) for (let j = i + 1; j < items.length; j++) {
                const a = items[i], b = items[j], ov = overlap(rectOf(a), rectOf(b), gap);
                if (!ov) continue;
                const dx = b.x - a.x || (i % 2 ? -1 : 1), dy = b.y - a.y || 0.5;
                if (ov.ox < ov.oy) { const s = (ov.ox / 2 + 0.5) * (dx >= 0 ? 1 : -1); a.x -= s; b.x += s; }
                else { const s = (ov.oy / 2 + 0.5) * (dy >= 0 ? 1 : -1); a.y -= s; b.y += s; }
            }
            items.forEach(keepIn);
        }
    };

    const computeLayout = (W, H, centerTitle, rawGroups, hasBack, underBar, rem, family) => {
        const u = Math.max(0.45, Math.min(W / 1600, H / (underBar ? 790 : 900))), cx = W * 0.5, cy = H * (underBar ? 0.475 : 0.495);
        const seen = new Set(centerTitle ? [centerTitle.id] : []);
        const groups = (rawGroups || []).map((g) => ({ name: g.name || '', titles: (g.titles || []).filter((t) => t?.id && !seen.has(t.id) && seen.add(t.id)) })).filter((g) => g.titles.length);
        const sidePad = 32 * u, topSafe = (underBar ? 12 : 82) * u, bottomSafe = 80 * u, bounds = { l: sidePad, r: W - sidePad, t: topSafe, b: H - bottomSafe };
        const forbidden = [
            ...(!underBar ? [{ rect: { l: cx - 156 * u, t: 0, r: cx + 156 * u, b: 74 * u }, pad: 8 * u, edge: 'top' }] : []),
            { rect: { l: cx - 270 * u, t: H - 76 * u, r: cx + 270 * u, b: H }, pad: 8 * u, edge: 'bottom' },
            ...(hasBack ? [{ rect: { l: 0, t: 0, r: 1.5 * rem + 18 * rem, b: (underBar ? 0 : 1.5 * rem) + 3 * rem }, pad: 8 * u, edge: 'top' }] : []),
        ];
        const allNears = groups.flatMap((g) => g.titles.map((t) => (typeof t.near === 'number' && !Number.isNaN(t.near) ? t.near : 0.6)));
        const loN = allNears.length ? Math.min(...allNears) : 0.3, hiN = allNears.length ? Math.max(...allNears) : 0.95, spanN = Math.max(0.06, hiN - loN);
        const weights = groups.map((g) => g.titles.length + 1), sumW = weights.reduce((a, b) => a + b, 0) || 1;
        const arcs = weights.map((w) => (w / sumW) * Math.PI * 2);
        let cursor = (groups.length === 4 ? Math.PI * 1.16 : Math.PI) - (arcs[0] || 0) * 0.5;
        const sectors = arcs.map((span) => ({ a0: cursor, span, end: (cursor += span) }));

        let best = null;
        for (const shrink of [1, 0.86, 0.74]) {
            const su = u * shrink, nameFont = `600 ${0.875 * rem}px ${family}`;
            const centerFont = `600 ${rem}px ${family}`;
            const cw = Math.round(152 * su), ch = Math.round(228 * su), cMax = Math.round(Math.max(cw + 52 * u, 196 * u));
            const center = { id: centerTitle?.id || 'center', title: centerTitle, isCenter: true, tier: 'center', gi: -1, x: cx, y: cy, w: cw, h: ch, labelMaxW: cMax, boxW: Math.max(cw, Math.min(cMax, Math.ceil(textWidth(centerTitle?.name || '', centerFont)) + 8 * u)), topH: ch / 2, botH: ch / 2 + 2.25 * rem };
            const maxRx = Math.min(685 * u, W * 0.5 - sidePad - 54 * su), maxRy = Math.min(340 * u, Math.min(cy - topSafe, H - bottomSafe - cy) - 64 * su);
            const minRx = Math.max(cw / 2 + 112 * su, Math.min(256 * u, maxRx * 0.43)), minRy = Math.max(ch / 2 + 80 * su, Math.min(162 * u, maxRy * 0.52)), nodes = [];

            groups.forEach((g, gi) => {
                const sec = sectors[gi], sorted = [...g.titles].sort((a, b) => (Number(b.near) || 0.5) - (Number(a.near) || 0.5)), n = sorted.length;
                const inset = Math.min(0.18, sec.span * 0.14), usable = Math.max(0.25, sec.span - inset * 2);
                const angles = Array.from({ length: n }, (_, k) => ({ a: sec.a0 + inset + (n === 1 ? 0.5 : k / (n - 1)) * usable, d: Math.abs(k - (n - 1) / 2) })).sort((p, q) => p.d - q.d).map((x) => x.a);
                sorted.forEach((t, k) => {
                    const near = typeof t.near === 'number' && !Number.isNaN(t.near) ? t.near : 0.6;
                    const dist = clamp(clamp((hiN - near) / spanN, 0, 1) * 0.76 + (n === 1 ? 0.25 : k / (n - 1)) * 0.28, 0.04, 1);
                    const tier = dist < 0.36 ? 'close' : dist > 0.68 ? 'far' : 'mid';
                    const w = Math.round((tier === 'close' ? 114 : tier === 'far' ? 84 : 98) * su), h = Math.round(w * 1.5), labelMaxW = Math.round(Math.max(w + 38 * u, 132 * u));
                    const tx = cx + Math.cos(angles[k]) * (minRx + (maxRx - minRx) * dist), ty = cy + Math.sin(angles[k]) * (minRy + (maxRy - minRy) * dist);
                    nodes.push({ id: t.id, title: t, isCenter: false, tier, gi, tx, ty, x: tx, y: ty, w, h, labelMaxW, boxW: Math.max(w, Math.min(labelMaxW, Math.ceil(textWidth(t.name || '', nameFont)) + 8 * u)), topH: h / 2, botH: h / 2 + 1.75 * rem });
                });
            });

            const centerRect = rectOf(center);
            separate(nodes, [{ rect: centerRect, pad: Math.max(14, 20 * su) }, ...forbidden], bounds, Math.max(10, 15 * su), 170, 95);

            let worst = 0;
            nodes.forEach((nd, i) => {
                const ri = rectOf(nd), check = (r, p) => { const o = overlap(ri, r, p); if (o) worst = Math.max(worst, Math.min(o.ox, o.oy)); };
                check(centerRect, 4 * u); forbidden.forEach((f) => check(f.rect, 2 * u));
                for (let j = i + 1; j < nodes.length; j++) check(rectOf(nodes[j]), 4 * u);
            });

            const labelFont = `600 ${1.25 * rem}px ${family}`, labelH = Math.ceil(1.75 * rem), allRects = [centerRect, ...nodes.map(rectOf)], labels = [];
            groups.forEach((g, gi) => {
                const gn = nodes.filter((n) => n.gi === gi); if (!g.name || !gn.length) return;
                const lw = Math.ceil(textWidth(g.name, labelFont)) + 14 * u;
                const gCx = gn.reduce((s, n) => s + n.x, 0) / gn.length, gCy = gn.reduce((s, n) => s + n.y, 0) / gn.length;
                const gMinX = Math.min(...gn.map((n) => n.x - n.boxW / 2)), gMaxX = Math.max(...gn.map((n) => n.x + n.boxW / 2));
                const gMinY = Math.min(...gn.map((n) => n.y - n.topH)), gMaxY = Math.max(...gn.map((n) => n.y + n.botH));
                const onLeft = gCx < cx, onTop = gCy <= cy + 40 * u;
                const [idealX, idealY] = groups.length === 3 && gi === 0 ? [Math.max(sidePad + 16 * u, Math.min(148 * u, gMinX)), 112 * u]
                    : groups.length === 3 && gi === 1 ? [Math.min(W - sidePad - lw - 16 * u, Math.max(W - 138 * u - lw, gMaxX - lw)), 112 * u]
                    : groups.length === 3 && gi === 2 ? [clamp(W * 0.72, cx + 120 * u, W - sidePad - lw - 12 * u), Math.min(H - bottomSafe - labelH - 8 * u, 696 * u)]
                    : [onLeft ? clamp(gMinX, sidePad + 12 * u, cx - lw - 40 * u) : clamp(gMaxX - lw, cx + 40 * u, W - sidePad - lw - 12 * u),
                       onTop ? clamp(gMinY - labelH - 18 * u, topSafe + 10 * u, cy - labelH) : clamp(gMaxY + 14 * u, cy + 40 * u, H - bottomSafe - labelH - 10 * u)];
                const spots = [[idealX, idealY], [onLeft ? sidePad + 14 * u : W - sidePad - lw - 14 * u, topSafe + 18 * u], [onLeft ? sidePad + 14 * u : W - sidePad - lw - 14 * u, H - bottomSafe - labelH - 14 * u]];
                for (let y = topSafe + 8 * u; y <= H - bottomSafe - labelH - 6 * u; y += Math.max(22, 34 * u))
                    for (let x = sidePad + 8 * u; x <= W - sidePad - lw - 8 * u; x += Math.max(28, 44 * u)) spots.push([x, y]);
                let pick = null, score = Infinity;
                for (const pad of [14 * u, 6 * u, 2 * u]) {
                    for (const [rx, ry] of spots) {
                        const x = clamp(rx, sidePad + 6 * u, W - sidePad - lw - 6 * u), y = clamp(ry, topSafe + 6 * u, H - bottomSafe - labelH - 6 * u), rect = { l: x, t: y, r: x + lw, b: y + labelH };
                        if (allRects.some((r) => overlap(rect, r, pad)) || forbidden.some((f) => overlap(rect, f.rect, 6 * u)) || labels.some((l) => overlap(rect, l.rect, 10 * u))) continue;
                        const s = Math.hypot(x - idealX, y - idealY) * 1.4 + Math.hypot(x + lw / 2 - gCx, y + labelH / 2 - gCy) * 0.35;
                        if (s < score) { score = s; pick = { name: g.name, x, y, rect }; }
                    }
                    if (pick) break;
                }
                if (pick) labels.push(pick);
            });

            const rings = [[245, 165, 0.16, 0.19], [455, 285, 0.30, 0.32], [665, 390, 0.43, 0.43]].map(([rx, ry, fx, fy]) => ({ rx: Math.round(Math.min(rx * u, W * fx)), ry: Math.round(Math.min(ry * u, H * fy)) }));
            if (!best || worst < best.worst) best = { u, cx, cy, W, H, bounds, center, nodes, labels, worst, rings };
            if (worst <= 0.01) break;
        }
        return best;
    };
    // start: where it begins. ask(path): the engine's answer. Drawn by the page around it: posters([{at, t}]) all posters, card(at, t, again) the open one, card(null) none; again() starts from that title, the one in
    // the middle has none. trouble('loading' | 'nothing' | 'failed' | ''). Gives back what ends it, with start(id), again() and drop(id).
    const mountMap = (box, { start, ask = (path) => fetch((window.stremioFind.base || '') + path).then((r) => r.json()), posters, card, trouble = () => {} } = {}) => {
        if (!document.getElementById(STYLE_ID)) document.head.append(h('style', { id: STYLE_ID }, CSS));
        let alive = true, known = 0.36, currentId = start || 'tt5753856', data = null, L = null, openId = null, focusedId = null, reqSeq = 0, sliderTimer = 0, resizeTimer = 0, labelEls = [];
        const history = [], timers = new Set(), rafs = new Set(), nodeEls = new Map();
        const after = (fn, ms) => { const id = setTimeout(() => { timers.delete(id); if (alive) fn(); }, ms); timers.add(id); return id; };
        const frame = (fn) => { const id = requestAnimationFrame(() => { rafs.delete(id); if (alive) fn(); }); rafs.add(id); return id; };
        const posterMedia = (src, name) => {   // where nobody else draws the posters
            const plain = h('div', { class: 'sv-map-plain' + (src ? '' : ' sv-map-show') }, name || ''), img = h('img', { alt: name || '', draggable: 'false' });
            if (src) { img.onload = () => plain.classList.remove('sv-map-show'); img.onerror = () => { img.style.display = 'none'; plain.classList.add('sv-map-show'); }; img.src = src; }
            else img.style.display = 'none';
            return [plain, img];
        };
        const press = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); e.currentTarget.click(); } }, button = (props, ...inside) => h('div', { role: 'button', tabindex: 0, onkeydown: press, ...props }, ...inside);

        const bg = h('img', { class: 'sv-map-bg', alt: '' });
        const rings = [1, 2, 3].map((n) => svg('ellipse', { class: `sv-map-ring-${n}`, 'stroke-width': 1 }));
        const tether = svg('path', { class: 'sv-map-tether', 'stroke-width': 1.5, 'stroke-dasharray': '4 4' }), tetherDot = svg('circle', { class: 'sv-map-tether-dot', r: 3 });
        const ringsSvg = svg('svg', { class: 'sv-map-rings', fill: 'none' }, ...rings, tether, tetherDot);
        const labelLayer = h('div', {}), nodeLayer = h('div', {}), backLabel = h('span', { class: 'sv-map-back-label' });
        const backBtn = button({ class: 'sv-map-back', 'aria-label': 'Back to the title before', onclick: () => goBack() }, svg('svg', { viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': 2.5, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }, svg('path', { d: 'M15 5l-7 7 7 7' })), backLabel);
        const focusCard = h('div', { class: 'sv-map-focus' });
        const wellBtn = button({ class: 'sv-map-slider-label sv-map-active', onclick: () => setKnown(0, true) }, 'Well known'), gemsBtn = button({ class: 'sv-map-slider-label', onclick: () => setKnown(1, true) }, 'Hidden gems');
        const rangeInput = h('input', { class: 'sv-map-range', type: 'range', min: 0, max: 1, step: 0.01, value: known, 'aria-label': 'From well known to hidden gems' });
        const trackFill = h('div', { class: 'sv-map-track-fill' }), trackThumb = h('div', { class: 'sv-map-thumb' });
        const sliderBar = h('div', { class: 'sv-map-slider' }, wellBtn, h('div', { class: 'sv-map-track-wrap' }, rangeInput, h('div', { class: 'sv-map-track' }, trackFill, trackThumb)), gemsBtn);
        const root = h('div', { class: 'sv-map' }, bg, ringsSvg, h('div', { class: 'sv-map-stage' }, labelLayer, nodeLayer), focusCard, backBtn, sliderBar);
        box.append(root);

        const syncSlider = () => { trackFill.style.width = trackThumb.style.left = `${known * 100}%`; wellBtn.classList.toggle('sv-map-active', known <= 0.5); gemsBtn.classList.toggle('sv-map-active', known > 0.5); };
        const syncBack = () => { const prev = history[history.length - 1]; backBtn.classList.toggle('sv-map-show', !!prev); if (prev) backLabel.textContent = prev.name || 'Back'; };
        const setBackdrop = (url) => {
            if (!url) return bg.classList.remove('sv-map-on');
            if (bg.getAttribute('src') === url && bg.classList.contains('sv-map-on')) return;
            bg.classList.remove('sv-map-on'); bg.onload = () => alive && bg.classList.add('sv-map-on'); bg.onerror = () => bg.classList.remove('sv-map-on'); bg.src = url;
        };
        const placeNode = (e, x, y, sc = 1) => { e.el.style.transform = `translate3d(${(x - e.n.boxW / 2).toFixed(1)}px,${(y - e.n.topH).toFixed(1)}px,0)${sc === 1 ? '' : ` scale(${sc.toFixed(3)})`}`; };
        const sizeNode = (e, n) => {
            e.n = n; e.el.className = `sv-map-node ${n.isCenter ? 'sv-map-center' : 'sv-map-tier-' + n.tier}`;
            e.el.style.width = `${n.boxW}px`; e.el.dataset.id = n.id;
            e.poster.style.width = `${n.w}px`; e.poster.style.height = `${n.h}px`;
            e.name.style.maxWidth = `${n.labelMaxW}px`; e.name.textContent = n.title?.name || '';
        };
        const focusOn = (id) => { const e = nodeEls.get(id); (e?.el.querySelector('[tabindex]') || e?.el)?.focus({ preventScroll: true }); };
        const closeCard = (refocus = false) => {
            const was = openId; if (!was) return;
            openId = null; root.classList.remove('sv-map-has-focus'); focusCard.classList.remove('sv-map-open'); card?.(null);
            tether.classList.remove('sv-map-show'); tetherDot.classList.remove('sv-map-show');
            nodeEls.forEach((e) => { e.el.classList.remove('sv-map-dimmed', 'sv-map-hidden'); placeNode(e, e.n.x, e.n.y); });
            labelEls.forEach((el) => { el.style.opacity = ''; });
            if (refocus) focusOn(was);
        };

        const placeFocus = (n) => {   // over its poster, beside the one in the middle where there is room
            if (!L) return;
            const u = L.u, m = 24 * u, tw = focusCard.offsetWidth, ch = focusCard.offsetHeight, right = n.x >= L.cx, cR = L.center.x + L.center.w / 2 + 24 * u, cL = L.center.x - L.center.w / 2 - 24 * u;
            let left = clamp(n.x - tw / 2, m, L.W - m - tw);
            if (!n.isCenter && right && L.W - m - cR >= tw) left = Math.max(left, cR);
            if (!n.isCenter && !right && cL - m >= tw) left = Math.min(left, cL - tw);
            const top = clamp(n.y - ch / 2, L.bounds.t, Math.max(L.bounds.t, L.bounds.b - ch)), cardRect = { l: left, t: top, r: left + tw, b: top + ch }, sat = [];
            focusCard.style.transform = `translate3d(${left.toFixed(1)}px,${top.toFixed(1)}px,0)`;
            for (const e of nodeEls.values()) {
                if (e.n.id === n.id) { e.el.classList.add('sv-map-hidden'); e.el.classList.remove('sv-map-dimmed'); continue; }
                e.el.classList.remove('sv-map-hidden'); e.el.classList.add('sv-map-dimmed');
                if (e.n.isCenter) placeNode(e, e.n.x, e.n.y);
                else sat.push({ e, x: e.n.x, y: e.n.y, boxW: e.n.boxW, topH: e.n.topH, botH: e.n.botH });
            }
            separate(sat, [{ rect: cardRect, pad: 16 * u, preferY: true }, { rect: rectOf(L.center), pad: 14 * u }], L.bounds, 12 * u, 36);
            sat.forEach((s) => placeNode(s.e, s.x, s.y));
            labelEls.forEach((el, i) => { el.style.opacity = L.labels[i] && overlap(L.labels[i].rect, cardRect, 12 * u) ? '0' : ''; });
            const from = L.center.x + (right ? 1 : -1) * (L.center.w / 2 + 2 * u), to = right ? left - 2 * u : left + tw + 2 * u, y = top + ch / 2, fy = clamp(y, L.center.y - L.center.h * 0.3, L.center.y + L.center.h * 0.3), line = !n.isCenter && (right ? to - from : from - to) > 20 * u;
            if (line) {
                tether.setAttribute('d', `M ${from.toFixed(1)} ${fy.toFixed(1)} Q ${((from + to) / 2).toFixed(1)} ${((fy + y) / 2 + (y - fy) * 0.14).toFixed(1)} ${to.toFixed(1)} ${y.toFixed(1)}`);
                tetherDot.setAttribute('cx', from.toFixed(1)); tetherDot.setAttribute('cy', fy.toFixed(1));
            }
            tether.classList.toggle('sv-map-show', line); tetherDot.classList.toggle('sv-map-show', line);
        };
        const openCard = (id) => {
            const e = nodeEls.get(id); if (!e || !L || !card) return;
            openId = id;
            card(focusCard, e.n.title, e.n.isCenter ? null : () => startFrom(id, true, id));
            root.classList.add('sv-map-has-focus'); placeFocus(e.n); focusCard.classList.add('sv-map-open');
        };

        const draw = (animate) => {
            if (!data || !root.clientWidth) return;
            L = computeLayout(root.clientWidth, root.clientHeight, data.center, data.groups, history.length > 0, root.getBoundingClientRect().top > 30, parseFloat(getComputedStyle(document.documentElement).fontSize) || 16, getComputedStyle(root).fontFamily);
            ringsSvg.setAttribute('viewBox', `0 0 ${L.W} ${L.H}`);
            rings.forEach((r, i) => { r.setAttribute('cx', L.cx.toFixed(1)); r.setAttribute('cy', L.cy.toFixed(1)); r.setAttribute('rx', L.rings[i].rx); r.setAttribute('ry', L.rings[i].ry); });
            syncSlider();
            const all = [L.center, ...L.nodes], keep = new Set(all.map((n) => n.id)), entering = [];
            for (const [id, e] of nodeEls) if (!keep.has(id)) { nodeEls.delete(id); e.el.classList.remove('sv-map-in'); e.el.style.pointerEvents = 'none'; placeNode(e, e.n.x, e.n.y, 0.9); after(() => e.el.remove(), 450); }
            for (const n of all) {
                let e = nodeEls.get(n.id);
                if (e) { sizeNode(e, n); placeNode(e, n.x, n.y); e.el.classList.add('sv-map-in'); }
                else {
                    const poster = h('div', { class: 'sv-map-poster' }, ...(posters ? [] : posterMedia(n.title?.poster, n.title?.name))), name = h('div', { class: 'sv-map-name' });
                    const el = h('div', { tabindex: posters ? null : 0, onclick: (ev) => { ev.stopPropagation(); openCard(n.id); }, onfocusin: () => { focusedId = n.id; }, onkeydown: posters ? () => {} : press }, poster, name);
                    e = { el, poster, name, n }; sizeNode(e, n); nodeEls.set(n.id, e);
                    placeNode(e, animate && !n.isCenter ? L.cx + (n.x - L.cx) * 0.78 : n.x, animate && !n.isCenter ? L.cy + (n.y - L.cy) * 0.78 : n.y, animate ? (n.isCenter ? 0.94 : 0.88) : 1);
                    nodeLayer.append(el); entering.push(e);
                }
            }
            posters?.([...nodeEls.values()].map((e) => ({ at: e.poster, t: e.n.title })));
            if (entering.length) animate ? frame(() => frame(() => entering.forEach((e) => { placeNode(e, e.n.x, e.n.y); e.el.classList.add('sv-map-in'); }))) : entering.forEach((e) => e.el.classList.add('sv-map-in'));
            labelEls.forEach((el) => el.remove());
            labelEls = L.labels.map((lb) => {
                const el = h('div', { class: 'sv-map-group', style: `transform:translate3d(${lb.x.toFixed(1)}px,${lb.y.toFixed(1)}px,0)` }, lb.name);
                labelLayer.append(el); animate ? frame(() => el.classList.add('sv-map-in')) : el.classList.add('sv-map-in'); return el;
            });
            setBackdrop(data.center?.background || data.center?.poster || '');
            if (openId && nodeEls.has(openId)) openCard(openId); else closeCard(false);
        };

        const load = async (id) => {
            const seq = ++reqSeq;
            if (!data) trouble('loading');
            try {
                const json = await ask(`/near?id=${encodeURIComponent(id)}&known=${known.toFixed(2)}`); if (!alive || seq !== reqSeq) return;
                data = { center: json.center, groups: json.groups || [] }; currentId = json.center.id;
                trouble(data.groups.some((g) => g.titles?.length) ? '' : 'nothing'); draw(true);
            } catch (_) { if (alive && seq === reqSeq) trouble('failed'); }
        };
        const startFrom = (nextId, push, glideId) => {
            if (!nextId) return; closeCard(false);
            if (push && data?.center?.id && data.center.id !== nextId) { history.push({ id: data.center.id, name: data.center.name || '' }); syncBack(); }
            if (glideId && nodeEls.has(glideId) && L) {
                const c = nodeEls.get(glideId); c.el.classList.add('sv-map-gliding'); placeNode(c, L.cx, L.cy, L.center.w / Math.max(1, c.n.w));
                for (const [id, e] of nodeEls) if (id !== glideId) e.el.classList.remove('sv-map-in');
                labelEls.forEach((el) => el.classList.remove('sv-map-in'));
            }
            currentId = nextId; load(nextId);
        };
        const goBack = () => { const prev = history.pop(); syncBack(); if (prev) startFrom(prev.id, false, nodeEls.has(prev.id) ? prev.id : null); };
        const setKnown = (val, now = false) => { known = clamp(Number(val), 0, 1); rangeInput.value = String(known); syncSlider(); clearTimeout(sliderTimer); now ? load(currentId) : (sliderTimer = after(() => load(currentId), 140)); };
        rangeInput.addEventListener('input', () => setKnown(rangeInput.value));
        rangeInput.addEventListener('change', () => setKnown(rangeInput.value, true));

        const walk = (key) => {
            if (!L || !nodeEls.size) return;
            const [ux, uy] = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] }[key], origin = nodeEls.get(openId || focusedId || L.center.id)?.n || L.center;
            let best = null, bs = Infinity, loose = null, ls = Infinity;
            for (const e of nodeEls.values()) {
                if (e.n.id === origin.id) continue;
                const dx = e.n.x - origin.x, dy = e.n.y - origin.y, fwd = dx * ux + dy * uy; if (fwd <= 10) continue;
                const perp = Math.abs(dx * -uy + dy * ux), s = fwd + perp * 1.9;
                if (perp <= fwd * 1.85 && s < bs) { bs = s; best = e; }
                if (s < ls) { ls = s; loose = e; }
            }
            best = best || loose;
            if (!best) return false;   // at the edge: the page walks on from here
            closeCard(false); focusOn(best.n.id); return true;
        };
        const onKey = (e) => {
            const at = document.activeElement, inside = at === document.body || nodeLayer.contains(at);
            if (e.key === 'Escape' && openId && root.clientWidth) { e.preventDefault(); e.stopPropagation(); return closeCard(true); }
            if (!inside || !root.clientWidth || e.ctrlKey || e.metaKey || e.altKey) return;
            if (/^Arrow(Left|Right|Up|Down)$/.test(e.key) && walk(e.key)) { e.preventDefault(); e.stopPropagation(); }
        };
        const onClick = (e) => { if (openId && !focusCard.contains(e.target)) closeCard(false); };
        const onResize = () => { if (!alive || !data) return; clearTimeout(resizeTimer); resizeTimer = after(() => draw(false), 60); };

        addEventListener('keydown', onKey, true); root.addEventListener('click', onClick);
        const ro = new ResizeObserver(onResize); ro.observe(root);
        syncSlider(); syncBack(); load(currentId);

        const stop = () => {
            if (!alive) return; alive = false;
            [sliderTimer, resizeTimer, ...timers].forEach(clearTimeout); rafs.forEach(cancelAnimationFrame); ro.disconnect();
            removeEventListener('keydown', onKey, true);
            root.remove(); document.getElementById(STYLE_ID)?.remove();
        };
        return Object.assign(stop, {
            start: (id) => { if (id !== currentId) startFrom(id, true, nodeEls.has(id) ? id : null); }, again: () => load(currentId),
            drop: (id) => { if (!data) return; data.groups = data.groups.map((g) => ({ ...g, titles: g.titles.filter((t) => t.id !== id) })); closeCard(false); draw(false); },
        });
    };

    window.stremioFind = window.stremioFind || {};
    window.stremioFind.map = mountMap;
})();
