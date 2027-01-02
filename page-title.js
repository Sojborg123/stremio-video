// The page of a show or a film: begins the best version with one click, and prepares episodes for later. page.js comes first.
(() => {
    const sv = window.stremioVideo;
    if (!sv || !sv.h) return;
    const { h, icon, kept } = sv, sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const on = (key) => (sv.told().set || {})[key] === true;
    const draw = (...paths) => {   // an icon of lines, as in page.js
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        for (const [k, v] of Object.entries({ viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' })) svg.setAttribute(k, v);
        for (const d of paths) { const path = document.createElementNS('http://www.w3.org/2000/svg', 'path'); path.setAttribute('d', d); svg.append(path); }
        return svg;
    };
    const scale = () => parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--interface-scale')) || 1;   // places in the window count with the page's zoom, places in its styles do not
    const style = h('style', {}, `
.sv-play { flex: none; display: flex; align-items: center; justify-content: center; gap: .75rem; height: 3.5rem; max-width: 100%; padding: 0 1.75rem; border: 0; border-radius: 999px; background-color: var(--action-background-color); color: var(--action-foreground-color);
    font: inherit; font-size: .9375rem; font-weight: 600; white-space: nowrap; cursor: pointer; transition: background-color .15s, transform .15s; } .sv-play:hover, .sv-play:focus-visible { background-color: color-mix(in srgb, var(--action-background-color) 90%, #fff); outline: none; } .sv-play:active { transform: scale(.98); }
.sv-play svg { width: 1.25rem; height: 1.25rem; fill: currentColor; } .sv-play .sv-of { padding-left: .75rem; border-left: 1px solid color-mix(in srgb, var(--action-foreground-color) 40%, transparent); font-weight: 500; opacity: .8; overflow: hidden; text-overflow: ellipsis; }
.sv-after { flex: none; display: flex; align-items: center; justify-content: center; width: 3.5rem; height: 3.5rem; border: 0; border-radius: 999px; background-color: var(--surface-background-color); backdrop-filter: blur(5px); color: var(--foreground-color-primary); cursor: pointer; }
.sv-after:hover, .sv-after:focus-visible, .sv-after.sv-on { background-color: color-mix(in srgb, var(--foreground-color-primary) 16%, transparent); outline: none; } .sv-after svg { width: 1.5rem; height: 1.5rem; } .sv-after.sv-on svg { color: var(--accent-color, currentColor); }
.sv-pop { width: 27rem; max-width: calc(100% - 2rem); max-height: 80%; overflow: auto; padding: 1.25rem 1.5rem; border-radius: var(--border-radius); background-color: var(--modal-background-color); box-shadow: 0 0 2.7rem rgba(0,0,0,.6); outline: none; }
.sv-pop .sv-title { font-size: 1.05rem; } .sv-choices { display: flex; flex-wrap: wrap; gap: .5rem; margin: 1rem 0 .5rem; } .sv-choices .sv-button { height: 2.5rem; padding: 0 1.1rem; font-size: .9rem; }
.sv-extra { display: flex; align-items: center; gap: .5rem; } .sv-list { display: flex; padding: .45rem; border: 0; border-radius: 999px; background: none; color: var(--foreground-color-primary); opacity: 0; cursor: pointer; } .sv-list svg { width: 1.25rem; height: 1.25rem; }
*:hover > .sv-extra > .sv-list, .sv-list:focus-visible { opacity: .6; } .sv-list:hover { opacity: 1 !important; background-color: var(--surface-background-color); }
.sv-fill { padding: .05rem .5rem; border-radius: 999px; background-color: color-mix(in srgb, var(--warning-color, #e5a93d) 22%, transparent); color: var(--warning-color, #e5a93d); font-weight: 600; }
.sv-rate { display: inline-flex; align-items: center; gap: .18rem; font-variant-numeric: tabular-nums; white-space: nowrap; } .sv-rate svg { width: .75rem; height: .75rem; flex: none; fill: var(--color-imdb, #f5c518); opacity: .9; }
[class*="meta-"]:has(.sv-rate) { column-gap: .42rem; }
.sv-mark { display: flex; align-items: center; gap: .35rem; font-size: .78rem; font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap; color: var(--foreground-color-primary); opacity: .65; } .sv-mark svg { width: 1.15rem; height: 1.15rem; } .sv-mark.sv-ready { opacity: 1; color: var(--accent-color, currentColor); } .sv-mark.sv-failed { opacity: .5; }
`);
    document.head.append(style);

    // ---------------------------------------------------------------- the best version, by itself
    // The same as in find_english.py: links that a service would have to fetch first, and torrents, which never begin by themselves.
    const NOT_READY = /download|uncached|⏳|⬇/i, TORRENT = /^(https?:\/\/(?:127\.0\.0\.1|localhost)(?::\d+)?(?=\/[0-9a-f]{40}\/)|https?:\/\/[^/]+(?=\/[0-9a-f]{40}\/-?\d+\/?(?:\?|$)))/i;
    const playable = (s) => /^https?:/.test(s.url || '') && !TORRENT.test(s.url) && !NOT_READY.test(s.name || '') && !!s.deepLinks?.player;
    const made = (video) => (sv.told().later || []).find((e) => e.id === video);
    let wanted = null, asked = null, origin = 'board';   // the video that is about to begin, the one whose list was asked for, and from where the user came to this title

    // Null: it is not clear yet. False: there is none.
    const best = async (video, since) => {
        const details = await sv.state('meta_details');
        if (details?.selected?.streamPath?.id !== video) return null;
        const here = (await sv.state('downloads').catch(() => ({}))).titles?.flatMap((t) => t.items).find((i) => i.videoId === video && i.status === 'Finished');
        if (here?.deepLinks?.player) return here;
        const groups = details.streams || [], all = groups.flatMap((g) => (g.content.type === 'Ready' ? g.content.content : [])), own = details.libraryItem?.state, wanted = await sv.preset(), fits = (s) => playable(s) && wanted(s);
        const last = own?.video_id === video && own.timeOffset > 0 && all.find((s) => s.lastUsed && playable(s));   // goes on with what was begun
        if (last) return last;
        const size = made(video)?.bytes, same = size && all.find((s) => s.behaviorHints?.videoSize === size && playable(s));   // the prepared picture was made from that one
        if (same) return same;
        for (const g of groups) {   // in the user's own order
            if (g.content.type === 'Loading' && Date.now() - since < 12000) return null;
            const first = g.content.type === 'Ready' && g.content.content.find(fits);
            if (first) return first;
        }
        return groups.length && !groups.some((g) => g.content.type === 'Loading') ? false : null;
    };
    const cancel = () => { const was = wanted; wanted = null; was?.done(); };
    const begin = async (video) => {
        cancel();
        const mine = wanted = { video, done: sv.note('Starting the best version…', 0, h('button', { class: 'sv-button', onclick: () => cancel() }, 'Choose myself')) }, since = Date.now();
        while (wanted === mine && Date.now() - since < 40000) {
            const found = await best(video, since).catch(() => null);
            if (wanted !== mine) return;
            if (found === false) break;
            if (found) { cancel(); location.hash = found.deepLinks.player; return; }
            await sleep(150);
        }
        if (wanted === mine) cancel();
    };
    Object.assign(sv, { begin, stay: cancel, lines: draw });   // for page-together.js
    const open = (video, href, play) => {   // an episode, to play it or to see all of its versions
        if (!play) { cancel(); asked = video; }
        if (sv.parts(location.hash).video === video) { if (play) begin(video); return; }
        location.hash = href;
        if (play && !on('one_click')) begin(video);
    };
    sv.openVideo = (video, href) => { open(video, href, false); begin(video); };
    sv.on('route', (now, before) => {
        if (now.name !== 'detail') { origin = now.name; cancel(); }
        if (wanted && wanted.video !== now.video) cancel();
        const list = asked === now.video;
        if (now.video) asked = null;
        if (now.name !== 'detail' || !now.video || list || !on('one_click') || ['movie', 'tv', 'channel'].includes(now.type)) return;
        // Out of the player, the list is what the user wants to see, unless it is the next episode's. In the calendar they only look.
        if (before.name === 'player' ? before.video !== now.video : before.name === 'detail' ? before.id === now.id && !before.video && origin !== 'calendar' : before.name !== 'calendar') begin(now.video);
    });
    addEventListener('keydown', (e) => { if (e.key === 'Escape' && wanted) { e.stopPropagation(); cancel(); } }, true);
    addEventListener('pointerdown', (e) => { if (wanted && !e.target.closest?.('.sv-note')) cancel(); }, true);

    // ---------------------------------------------------------------- what to play on this page
    const out = (v) => !v.upcoming && (!v.released || new Date(v.released) <= new Date());
    const upNext = (meta, own) => {
        const all = meta.videos.filter((v) => v.season > 0 && out(v)), at = all.findIndex((v) => v.id === own?.state?.video_id);
        if (at >= 0 && !all[at].watched) return all[at];
        return all.slice(at + 1).find((v) => !v.watched) || all.find((v) => !v.watched) || null;
    };
    const says = (s) => {   // what a version is, from what its addon says
        const text = [s?.name, s?.description, s?.behaviorHints?.filename].join(' ').replace(/_/g, ' ');
        return [/2160p|\b4k\b|\buhd\b/i.test(text) ? '4K' : (text.match(/\b(1080|720|480)p/i) || [])[0], /dolby.?vision|\b(dv|dovi)\b/i.test(text) ? 'Dolby Vision' : /\bhdr\d*\+?/i.test(text) && 'HDR', /atmos/i.test(text) && 'Atmos'].filter(Boolean).join(' · ');
    };
    const number = (v) => `S${v.season} E${v.episode}`;   // as Stremio writes it
    const seen = (selector) => [...document.querySelectorAll(selector)].find((e) => e.offsetParent);   // the page keeps hidden copies of earlier places
    const row = () => seen('[class*="actions-"] > [class*="secondary-"]')?.parentElement;
    let busy = false, again = false;
    const dress = async () => {   // the buttons next to the trailer
        if (busy) { again = true; return; }
        busy = true;
        try {
            const here = sv.parts(location.hash), box = here.name === 'detail' && row();
            if (box) {
                const details = await sv.state('meta_details'), meta = details?.metaItem?.content?.type === 'Ready' && details.metaItem.content.content;
                if (meta && meta.id === here.id && box.isConnected) {
                    const series = !here.video && meta.videos.some((v) => v.season > 0), next = series && upNext(meta, details.libraryItem), video = series ? next?.id : here.video || details.selected?.streamPath?.id;
                    const native = box.querySelector('[class*="play-button"]'), first = !series && video && (await best(video, 0).catch(() => null));
                    const at = details.libraryItem?.state, left = at && at.video_id === video && at.duration > 0 && at.timeOffset > 0 ? Math.max(1, Math.ceil((at.duration - at.timeOffset) / 60000)) : 0, word = left ? 'Resume' : 'Play';   // Stremio's words
                    const label = series ? next && `${word} ${number(next)}` : first && word, of = left ? `${left} min left` : !series && first ? says(first) : series && next ? next.title : '';
                    const mine = box.querySelector('.sv-play'), key = label && !native ? [label, of, video].join('|') : '';
                    if ((mine?.dataset.key || '') !== key) {
                        mine?.remove();
                        if (key) box.prepend(h('button', { class: 'sv-play', 'data-key': key, onclick: () => (series ? open(next.id, next.deepLinks.metaDetailsStreams, true) : begin(video)) }, draw('M6 4.5v15a1 1 0 0 0 1.5.86l12.5-7.5a1 1 0 0 0 0-1.72L7.5 3.64A1 1 0 0 0 6 4.5z'), h('span', {}, label), of && h('span', { class: 'sv-of' }, of)));
                    }
                    if (meta.type !== 'movie' && on('filler') && about(meta).drawn) sv.ask('filler', { of: meta.id, show: meta.name });
                    if (meta.type !== 'movie' && on('ratings')) wantRates(meta.id);
                    const more = box.querySelector('[class*="secondary-"]');
                    if (on('later') && more && !more.querySelector('.sv-after:not(.tg-button)') && (meta.type === 'movie' || meta.videos.some((v) => v.season > 0))) more.append(h('button', { class: 'sv-after', title: 'Watch later in the best quality', 'aria-label': 'Watch later in the best quality', onclick: (e) => pop(e.currentTarget) }, icon()));
                    if (more && video) sv.titled?.(more, meta, at?.timeOffset > 0 && meta.videos.some((v) => v.id === at.video_id) ? at.video_id : video);   // page-together.js. What was begun comes first, as on Stremio's own button
                }
            }
        } catch (_) { /* the page is still loading */ }
        busy = false;
        if (again) { again = false; dress(); }
    };

    // ---------------------------------------------------------------- Watch later
    const plain = (meta, v) => v ? { id: v.id, season: v.season, episode: v.episode, called: v.title } : { id: meta.behaviorHints?.defaultVideoId || meta.id };
    const about = (meta) => ({ show: meta.name, of: meta.id, type: meta.type === 'movie' ? 'movie' : 'series', drawn: (meta.links || []).some((l) => l.category === 'Genres' && /^(animation|anime)$/i.test(l.name)),
        length: (() => { const [, hours, minutes] = /(?:(\d+) ?h)?\D*(?:(\d+) ?m)?/.exec(meta.runtime || '') || []; return ((+hours || 0) * 60 + (+minutes || 0)) * 60; })() });
    let bubble = null;
    const close = () => { bubble?.box.remove(); bubble?.button.classList.remove('sv-on'); bubble = null; };
    const pop = async (button) => {
        if (bubble) return close();
        const details = await sv.state('meta_details'), meta = details.metaItem.content.content, rect = button.getBoundingClientRect(), by = scale(), below = rect.top < innerHeight / 2;
        const box = h('div', { class: 'sv-layer sv-pop', tabindex: '-1', role: 'dialog', 'aria-label': 'Watch later', onkeydown: (e) => { e.stopPropagation(); if (e.key === 'Escape') close(); },
            style: `left: ${Math.max(16, Math.min(rect.left / by, innerWidth / by - 450))}px; ${below ? `top: ${rect.bottom / by + 10}px` : `bottom: ${(innerHeight - rect.top) / by + 10}px`}` });
        bubble = { box, button, details, meta };
        button.classList.add('sv-on');
        document.body.append(box);
        fill();
        box.focus({ preventScroll: true });
    };
    const prepare = (videos) => {
        if (sv.told().set?.keeps) keep(bubble, videos).catch(() => {});
        else sv.ask('prepare', { ...about(bubble.meta), videos });
        sv.note(videos.length > 1 ? `${videos.length} episodes will be ready for later` : 'It will be ready for later');
        close();
    };
    const fill = () => {
        if (!bubble) return;
        const { box, meta, details } = bubble, here = sv.parts(location.hash), told = sv.told(), listed = new Set((told.later || []).map((e) => e.id)), follows = !!(told.set?.follow || {})[meta.id];
        const all = meta.videos.filter((v) => v.season > 0 && out(v)), from = upNext(meta, details.libraryItem), at = all.indexOf(from), left = all.filter((v, i) => !v.watched && i >= at && !listed.has(v.id) && v.id !== here.video);
        const season = [...new Set(left.map((v) => v.season))][0], rest = left.filter((v) => v.season === season), choices = [];
        const offer = (name, videos) => videos.length && choices.push(h('button', { class: 'sv-button', 'data-key': name, onclick: () => prepare(videos.map((v) => plain(meta, v))) }, name));
        if (meta.type === 'movie') offer('Prepare this film', listed.has(plain(meta).id) ? [] : [null]);
        else {
            const this_ = all.find((v) => v.id === here.video);
            if (this_ && !listed.has(this_.id)) offer(`This one, ${number(this_)}`, [this_]);
            if (left[0]) offer(`Next one, ${number(left[0])}`, left.slice(0, 1));
            if (left.length > 2) offer('Next 3', left.slice(0, 3));
            if (left.length > 5) offer('Next 6', left.slice(0, 6));
            if (rest.length > 1 && ![3, 6].includes(rest.length)) offer(`Rest of season ${season} (${rest.length})`, rest);
        }
        sv.draw(box, [meta.id, choices.map((c) => c.textContent), follows, told.set], () => [
            h('div', { class: 'sv-title' }, 'Watch later in the best quality'),
            h('div', { class: 'sv-dim', style: 'margin-top: .35rem; line-height: 1.4' }, `Downloads the best 1080p version and improves it: ${told.set?.how?.[about(meta).drawn ? 'drawn' : 'live'] || 'as chosen in the settings'}.`),
            choices.length ? h('div', { class: 'sv-choices' }, choices) : h('div', { class: 'sv-row' }, meta.type === 'movie' ? 'It is on the list already.' : 'All of it is on the list already, or watched.'),
            meta.type !== 'movie' && sv.row('Prepare new episodes by themselves', 'As soon as they are out and nobody uses the PC.', sv.toggle('Prepare new episodes by themselves', follows, (value) => sv.ask('follow', { ...about(meta), on: value }))),
            told.set?.keeps !== undefined && sv.row('Keep the videos on this PC too', 'With Stremio\'s own downloads. Then they play without the internet.', sv.toggle('Keep the videos on this PC too', told.set.keeps, (value) => sv.ask('change', { id: 'later.keeps', value }))),
            h('button', { class: 'sv-button', style: 'margin-top: .5rem', 'data-key': 'settings', onclick: () => { close(); sv.openPage('later'); } }, 'Settings and list')]);
    };
    document.addEventListener('mousedown', (e) => { if (bubble && !bubble.box.contains(e.target) && !bubble.button.contains(e.target)) close(); }, true);

    // Stremio's own downloads, for those who have them: a version that can be improved goes there, and prepare.py takes it from the disk.
    const SHARP = /2160p|\b(4k|uhd|hdr\d*\+?|dv|dovi)\b|dolby.?vision/i;
    const keep = async ({ meta, details }, videos) => {
        const ctx = await sv.state('ctx'), type = meta.type, offers = (a) => a.manifest.resources.some((r) => (r.name || r) === 'stream' && (r.types || a.manifest.types || []).includes(type));
        const allowed = await sv.preset(), slow = new Map();   // how often an addon did not answer in time: after twice, the rest does not wait for it
        for (const v of videos) {
            for (const addon of ctx.profile.addons.filter(offers)) {
                if (slow.get(addon) >= 2) continue;
                const list = await sv.loaded(addon.transportUrl, v.id) || await fetch(`${addon.transportUrl.replace(/\/manifest\.json.*$/, '')}/stream/${type}/${encodeURIComponent(v.id)}.json`, { signal: AbortSignal.timeout(25000) }).then((r) => r.json()).then((a) => a.streams || []).catch((e) => { if (e.name === 'TimeoutError') slow.set(addon, (slow.get(addon) || 0) + 1); return []; });
                const fit = list.filter((s) => playable({ ...s, deepLinks: { player: '#' } }) && allowed(s) && !SHARP.test([s.name, s.title, s.description, s.behaviorHints?.filename].join(' '))), pick = fit.find((s) => /1080p/i.test([s.name, s.title, s.description, s.behaviorHints?.filename].join(' '))) || fit[0];
                if (!pick) continue;
                sv.dispatch({ action: 'Ctx', args: { action: 'Downloads', args: { action: 'Add', args: { stream: pick, streamRequest: { base: addon.transportUrl, path: { resource: 'stream', type, id: v.id, extra: [] } }, metaRequest: { base: details.metaItem.addon.transportUrl, path: details.selected.metaPath } } } } });
                break;
            }
        }
    };
    let stored = '', may = null;
    const downloads = async () => {
        const [ctx, d] = await Promise.all([sv.state('ctx'), sv.state('downloads')]), able = ctx?.profile?.features?.downloads === true && d?.loaded && !d.failed;
        if (able !== may) { may = able; sv.ask('can', { downloads: able }); }
        const now = (d?.titles || []).flatMap((t) => t.items).filter((i) => i.videoId).map((i) => i.id + i.status).sort().join();
        if (now !== stored) { stored = now; if (now) sv.ask('downloads'); }
    };
    sv.on('core', (models) => { if (sv.connected() && (!models.length || models.includes('downloads') || models.includes('ctx'))) downloads().catch(() => {}); });
    sv.on('told', () => { if (may === null) { may = false; downloads().catch(() => {}); } });

    // ---------------------------------------------------------------- the rows of the episodes
    const FILLS = { filler: ['Filler', 'Not from the manga, can be skipped'], mixed: ['Partly filler', 'Partly not from the manga'] }, fills = {};
    const rates = {}, askedRates = new Set();
    let lastRatesN = 0, lastRateOn = null, lastFillOn = null;
    const star = sv.star = () => {   // page-player.js takes it from here
        const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('viewBox', '0 0 24 24');
        svg.setAttribute('aria-hidden', 'true');
        const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        p.setAttribute('d', 'M12 2.4l2.92 5.92 6.53.95-4.72 4.6 1.11 6.5L12 17.3l-5.84 3.07 1.11-6.5-4.72-4.6 6.53-.95z');
        svg.append(p);
        return svg;
    };
    const resetRows = () => document.querySelectorAll('.sv-extra').forEach((e) => { e.dataset.done = ''; });
    const wantRates = (id) => {
        if (!on('ratings') || !/^tt\d+$/.test(id || '') || askedRates.has(id)) return;
        askedRates.add(id);
        sv.ask('ratings', { ids: [id] });
    };
    const rateKey = (v, metaImdb) => {
        if (/^tt\d+:\d+:\d+$/.test(v.id || '')) return v.id;
        const show = /^tt\d+$/.test(v.imdb_id || '') ? v.imdb_id : /^tt\d+$/.test(metaImdb || '') ? metaImdb : null;
        if (show && typeof v.imdbSeason === 'number' && typeof v.imdbEpisode === 'number') return `${show}:${v.imdbSeason}:${v.imdbEpisode}`;
        return null;
    };
    sv.on('told', (told) => {
        const f = told.filler;
        if (f && fills[f.of] !== f.marks) { fills[f.of] = f.marks; resetRows(); }
        const r = told.ratings;
        if (r && r.n !== lastRatesN) { lastRatesN = r.n; Object.assign(rates, r.data); resetRows(); }
    });
    const SAYS = { ready: 'Prepared in the best quality', working: 'Being prepared', waiting: 'Will be prepared', failed: 'Could not be prepared' };
    const mark = (e) => {
        if (!e) return null;
        const what = e.state === 'ready' ? [icon()] : e.state === 'working' ? [icon(), `${Math.round((e.part || 0) * 100)}%`] : e.state === 'waiting' ? [draw('M12 6v6l4 2', 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z')] : [draw('M12 8v5', 'M12 16.5v.01', 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z')];
        return h('div', { class: `sv-mark sv-${e.state}`, title: SAYS[e.state] + (e.text && e.state !== 'ready' ? `: ${e.text}` : '') }, what);
    };
    const rows = () => {
        const rateOn = on('ratings'), fillOn = on('filler');
        if (rateOn !== lastRateOn || fillOn !== lastFillOn) { lastRateOn = rateOn; lastFillOn = fillOn; resetRows(); }
        for (const info of document.querySelectorAll('[class*="thumbnail-"] + [class*="info-"]')) {
            const line = info.parentElement;
            let extra = line.querySelector(':scope > .sv-extra');
            if (extra && extra.dataset.done === String(sv.told().laterN || 0)) continue;
            const v = kept(line, 'video');
            if (!v || !v.id || typeof v.episode !== 'number') continue;
            if (!extra) {
                extra = h('div', { class: 'sv-extra' });
                if (v.deepLinks?.metaDetailsStreams && sv.parts(location.hash).name === 'detail') extra.append(h('button', { class: 'sv-list', title: 'All versions', 'aria-label': 'All versions', onclick: (e) => { e.stopPropagation(); e.preventDefault(); open(v.id, v.deepLinks.metaDetailsStreams, false); } }, draw('M8 6h13', 'M8 12h13', 'M8 18h13', 'M3 6h.01', 'M3 12h.01', 'M3 18h.01')));
                line.append(extra);
            }
            extra.dataset.done = String(sv.told().laterN || 0);
            extra.querySelector('.sv-mark')?.remove();
            const m = mark(made(v.id));
            if (m) extra.prepend(m);
            const line2 = info.querySelector('[class*="meta-"]'), kind = fillOn && FILLS[fills[v.id.split(':')[0]]?.[v.id]], own = line2?.querySelector('.sv-fill');
            if (own && !kind) own.remove();
            if (kind && line2 && !own) line2.append(h('span', { class: 'sv-fill', title: kind[1] }, kind[0]));
            const rk = rateKey(v, kept(line, 'metaItem')?.imdb_id);
            if (rk && rateOn) wantRates(rk.split(':')[0]);
            const score = rateOn && rk && typeof rates[rk] === 'number' ? rates[rk].toFixed(1) : null, rOwn = line2?.querySelector('.sv-rate');
            if (rOwn && rOwn.dataset.v !== score) rOwn.remove();
            if (score && line2 && (!rOwn || rOwn.dataset.v !== score)) {
                const badge = h('span', { class: 'sv-rate', 'data-v': score, title: `IMDb ${score}` }, star(), score), date = line2.querySelector(':scope > span:not(.sv-rate):not(.sv-fill)');
                if (date) date.after(badge); else line2.append(badge);
            }
        }
    };
    sv.on('place', () => { rows(); const box = row(); if (box && box.svFor !== location.hash) { box.svFor = location.hash; dress(); } });
    sv.on('core', (models) => { if (!models.length || models.includes('meta_details')) dress(); });
    sv.on('told', () => { rows(); fill(); });
    sv.on('route', () => { close(); setTimeout(dress, 0); });
})();
