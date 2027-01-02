// While a video plays: pictures and chapters on the timeline, a reminder of the last episode, and the other films of a series. page.js comes first.
(() => {
    const sv = window.stremioVideo;
    if (!sv || !sv.h) return;
    const { h, find } = sv, playing = () => sv.parts(location.hash).name === 'player', on = (key) => (sv.told().set || {})[key] === true;
    const style = h('style', {}, `
.sv-look { width: 20rem; transform: translateX(-50%); pointer-events: none; text-align: center; } .sv-look img { display: block; width: 100%; border-radius: .5rem; background: #000; box-shadow: 0 .2rem 1.4rem rgba(0,0,0,.65); }
.sv-look div { display: inline-block; max-width: 100%; margin-top: .5rem; padding: .2rem .7rem; border-radius: 999px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; background: rgba(12,11,17,.8); color: #fff; font-size: .9rem; font-weight: 600; }
.sv-chapters { position: absolute; inset: 0; z-index: 3; pointer-events: none; } .sv-chapters i { position: absolute; top: 50%; width: 3px; height: calc(var(--track-size, .5rem) + 2px); transform: translate(-50%, -50%); background: rgba(12,11,17,.85); border-radius: 1px; }
.sv-recap { left: 2.5rem; bottom: 9rem; width: 38rem; max-width: calc(100% - 5rem); display: flex; gap: 1.25rem; padding: 1.1rem; border-radius: var(--border-radius); background-color: rgba(12, 11, 17, .82); backdrop-filter: blur(8px); box-shadow: 0 0 2.7rem rgba(0,0,0,.5); cursor: pointer; }
.sv-recap img { flex: none; width: 12rem; aspect-ratio: 16 / 9; object-fit: cover; border-radius: .5rem; } .sv-recap .sv-title { margin: .2rem 0 .35rem; } .sv-recap p { margin: 0; font-size: .92rem; line-height: 1.45; opacity: .85; }
.sv-who { top: 6rem; left: 2.5rem; width: 21rem; max-width: 40%; max-height: calc(100% - 16rem); display: flex; flex-direction: column; padding: 1.1rem 1.25rem; border-radius: var(--border-radius); background-color: rgba(12, 11, 17, .78); backdrop-filter: blur(8px); box-shadow: 0 0 2.7rem rgba(0,0,0,.45); }
.sv-person { display: flex; align-items: center; gap: .9rem; padding: .4rem; border-radius: .6rem; color: inherit; text-decoration: none; } .sv-person[href]:hover, .sv-person:focus-visible { background-color: var(--surface-background-color); outline: none; } .sv-person img, .sv-person i { flex: none; width: 3.1rem; height: 3.1rem; border-radius: 50%; object-fit: cover; object-position: 50% 20%; background: var(--surface-background-color); } .sv-person i { display: flex; align-items: center; justify-content: center; font-style: normal; font-weight: 700; opacity: .8; }
.sv-person b { display: block; font-weight: 600; } .sv-person span { display: block; font-size: .85rem; opacity: .6; } .sv-more-cast { align-self: flex-start; height: 2.2rem; margin-top: .6rem; padding: 0 1rem; font-size: .85rem; }
.sv-series { display: flex; flex-direction: column; min-height: 0; padding: 0 1rem 1rem; } .sv-series > div:first-child { padding: 1rem 0 .75rem; font-weight: 700; } .sv-films { display: flex; flex-direction: column; gap: .25rem; overflow-y: auto; }
.sv-film { display: flex; align-items: center; gap: 1rem; padding: .5rem; border-radius: var(--border-radius); color: inherit; text-decoration: none; cursor: pointer; } .sv-film:hover, .sv-film:focus-visible, .sv-film.sv-on { background-color: var(--surface-background-color); outline: none; } .sv-film img { flex: none; width: 3.6rem; aspect-ratio: 2 / 3; object-fit: cover; border-radius: .35rem; background: var(--surface-background-color); }
.sv-film b { display: block; font-weight: 600; } .sv-film span { font-size: .85rem; opacity: .55; }
.sv-film .sv-film-meta { display: flex; align-items: center; flex-wrap: nowrap; gap: .5rem; opacity: 1; } .sv-film .sv-film-meta > span:first-child { opacity: .55; } .sv-film .sv-film-meta .sv-rate { font-size: .85rem; opacity: .72; }
.sv-rate.sv-series-rate { flex: none; gap: .5rem; } .sv-series-rate i { padding: .1rem .3rem; border-radius: .2rem; background: var(--color-imdb, #f5c518); color: #000; font-size: .7em; font-style: normal; font-weight: 800; line-height: 1.2; }   /* as Stremio shows it for films */
`);
    document.head.append(style);

    // ---------------------------------------------------------------- the timeline
    const within = (name) => { const seek = find('seek-bar-container'); return seek && find(name, seek); };
    const bar = () => within('slider-wrapper');
    const video = () => sv.told().video || {};
    let box = null, at = null, sent = 0, later = 0;
    const named = (c, i) => (/^(chapter|kapitel|chapitre|cap[ií]tulo)?\s*0*\d*$/i.test(c[1].trim()) ? `Chapter ${i + 1}` : c[1]);
    const hide = () => { if (box) { box.remove(); box = null; at = null; clearTimeout(later); sv.ask('look', {}); } };
    const show = (x, wrapper) => {
        const { length, chapters = [], pictures } = video(), rect = wrapper.getBoundingClientRect(), share = Math.min(1, Math.max(0, (x - rect.x) / rect.width));
        if (!length || !rect.width) return;
        at = share * length;
        const i = chapters.length > 1 ? chapters.findLastIndex((c) => c[0] <= at) : -1;
        if (!box) { box = h('div', { class: 'sv-layer sv-look' }, h('img', { alt: '', style: 'visibility: hidden' }), h('div', {})); document.body.append(box); }
        // Above the page's own bubble with the time. Places in the window count with the page's zoom, places in its styles do not.
        const by = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--interface-scale')) || 1, half = box.offsetWidth / 2 + 12;
        box.style.left = `${Math.min(innerWidth / by - half, Math.max(half, (rect.x + share * rect.width) / by))}px`;
        box.style.bottom = `calc(${(innerHeight - rect.y) / by}px + 4rem)`;
        box.lastChild.textContent = i >= 0 ? named(chapters[i], i) : '';
        box.lastChild.style.display = i >= 0 ? '' : 'none';
        box.firstChild.style.opacity = Math.abs((sv.told().look?.of ?? at) - at) > Math.max(12, length / 25) ? .35 : 1;   // still that of another place
        if (!pictures) return;
        const step = Math.max(1, length / 300), say = () => { sent = performance.now(); sv.ask('look', { at: Math.round(at / step) * step }); };   // not for every dot that the mouse moves
        clearTimeout(later);
        if (performance.now() - sent > 90) say(); else later = setTimeout(say, 90);
    };
    sv.on('told', (told) => {
        const look = told.look;
        if (box && look?.image && box.firstChild.src !== look.image) { box.firstChild.src = look.image; box.firstChild.style.visibility = ''; box.firstChild.style.opacity = 1; }
        else if (box && look && !look.image) { const mine = look.n; setTimeout(() => { if (box && at !== null && sv.told().look?.n === mine) sv.ask('look', { at }); }, 350); }   // it is being made right now
    });
    addEventListener('mousemove', (e) => {
        if (!playing()) return;
        const wrapper = bar(), over = wrapper && (wrapper.contains(e.target) || /active-slider-within/.test(document.documentElement.className) && box);
        if (over) show(e.clientX, wrapper); else hide();
    }, true);
    document.addEventListener('mouseleave', hide);
    const ticks = () => {
        const slider = within('slider-container'), { length, chapters = [] } = video();
        if (!slider) return;
        const key = length && chapters.length > 1 ? chapters.map((c) => Math.round(c[0])).join() : '', own = slider.querySelector(':scope > .sv-chapters');
        if ((own?.dataset.key || '') === key) return;
        own?.remove();
        if (key) slider.append(h('div', { class: 'sv-chapters', 'data-key': key }, chapters.filter((c) => c[0] > length * 0.004 && c[0] < length * 0.996).map((c) => h('i', { style: `left: ${(c[0] / length * 100).toFixed(3)}%` }))));
    };
    sv.on('place', () => { if (playing()) ticks(); });
    sv.on('told', () => { if (playing()) ticks(); });

    // ---------------------------------------------------------------- the next episode, loaded ahead by the player
    let told = '';
    const ahead = async () => {
        const next = playing() ? (await sv.state('player')).nextVideo : null, url = next?.streams?.[0]?.url || '';
        const fits = /^https?:/.test(url) && !/^https?:\/\/[^/]+\/[0-9a-f]{40}\//i.test(url) ? url : '';
        if (fits !== told) { told = fits; sv.ask('next', { url: fits }); }
    };
    sv.on('core', (models) => { if (models.includes('player')) ahead().catch(() => {}); });
    sv.on('route', () => { told = ''; });

    // ---------------------------------------------------------------- "Last time": what happened in the episode before, after a while without this show
    const AFTER = 14 * 86400000;
    const memory = { get: () => { try { return JSON.parse(localStorage.getItem('stremioVideoSeen') || '{}'); } catch (_) { return {}; } }, set: (all) => { try { localStorage.setItem('stremioVideoSeen', JSON.stringify(all)); } catch (_) { /* then it starts anew */ } } };
    const library = {};   // when Stremio says that a show was last watched, as long as that is still from before
    let card = null, visit = null, written = 0;   // visit: the show that plays, and when it was last watched before that
    const away = (ms) => { const days = Math.round(ms / 86400000); return days < 60 ? `${Math.round(days / 7)} weeks ago` : `${Math.round(days / 30)} months ago`; };
    const put = () => { card?.remove(); card = null; };
    const recap = async () => {
        const here = sv.parts(location.hash), now = Date.now();
        if (here.name !== 'player' || !here.video) return;
        const all = memory.get();
        if (visit?.id !== here.id) visit = { id: here.id, before: library[here.id] || all[here.id] || 0, video: here.video };   // the library knows it, when signed in
        if (now - written > 20000 || !(now - all[here.id] < 60000)) { written = now; all[here.id] = now; memory.set(Object.fromEntries(Object.entries(all).sort((a, b) => b[1] - a[1]).slice(0, 300))); }
        if (visit.done || !visit.before || now - visit.before < AFTER || visit.video !== here.video || !on('recap')) return;
        const player = await sv.state('player'), meta = player.metaItem?.type === 'Ready' && player.metaItem.content;
        if (!meta || meta.id !== here.id || visit.done) return;
        visit.done = true;
        const order = (v) => v.season * 10000 + v.episode, list = meta.videos.filter((v) => v.season > 0).sort((a, b) => order(a) - order(b)), last = list[list.findIndex((v) => v.id === here.video) - 1];
        if (!last?.overview || !last.watched) return;   // not what they did not see themselves
        put();
        const mine = card = h('div', { class: 'sv-layer sv-recap', role: 'status', title: 'Close', onclick: put }, last.thumbnail && h('img', { src: last.thumbnail, alt: '' }), h('div', {}, h('div', { class: 'sv-dim' }, `Last time, ${away(now - visit.before)}`), h('div', { class: 'sv-title' }, `S${last.season} E${last.episode}  ${last.title}`), h('p', {}, last.overview)));
        document.body.append(mine);
        setTimeout(() => { if (card === mine) put(); }, 8000 + last.overview.length * 55);   // as long as it takes to read
    };
    sv.on('core', async (models) => {
        if (models.includes('meta_details')) { const own = (await sv.state('meta_details').catch(() => null))?.libraryItem; if (own?.state?.timesWatched || own?.state?.overallTimeWatched) library[own._id] = +new Date(own.state.lastWatched); }
        if (models.includes('player')) recap().catch(() => {});
    });
    sv.on('route', (now) => { if (now.name !== 'player') { put(); visit = null; if (now.name !== 'detail') for (const id in library) delete library[id]; } });
    addEventListener('keydown', (e) => { if (e.key === 'Escape' && card) { e.stopPropagation(); put(); } }, true);

    // ---------------------------------------------------------------- who is on the screen: when the video is paused, or with X
    let panel = null, asked = 0, answered = 0, all = false, auto = 0, paused = false;
    const shut = () => { panel?.remove(); panel = null; all = false; };
    let film = { links: [] };   // what Stremio says about it
    const links = (category) => film.links.filter((l) => l.category === category).map((l) => l.name);
    const cartoon = async (id) => {   // no faces that could be known
        const m = film.id === id ? null : (await sv.state('player')).metaItem;
        if (m?.type === 'Ready') film = { id: m.content.id, links: m.content.links || [] };
        return film.id === id && links('Genres').some((g) => /^(animation|anime)$/i.test(g));
    };
    const person = (p, here) => h('a', { class: 'sv-person', href: p.imdb ? `https://www.imdb.com/name/${p.imdb}/` : null, title: p.imdb ? `${p.name} on IMDb` : p.name }, p.photo ? h('img', { src: p.photo, alt: '', loading: 'lazy' }) : h('i', {}, p.name.split(' ').map((w) => w[0]).slice(0, 2).join('')), h('div', {}, h('b', {}, p.name), p.role && h('span', {}, p.role), here && p.sure < 0.42 && h('span', {}, 'probably')));
    const list = (w) => {
        if (!panel) { panel = h('div', { class: 'sv-layer sv-who', role: 'region', 'aria-label': 'On the screen' }); document.body.append(panel); }
        const here = w.people || [], stars = links('Cast'), rest = (w.cast || []).filter((p) => !here.some((q) => q.name === p.name)).sort((a, b) => stars.includes(b.name) - stars.includes(a.name));
        sv.draw(panel, [w, all], () => [h('div', { class: 'sv-head', style: 'margin-bottom: .6rem' }, h('div', { class: 'sv-grow sv-title' }, w.looking ? 'Looking who that is…' : here.length ? 'On the screen' : w.problem ? `That did not work: ${w.problem}` : w.faces ? 'Nobody that I know from this cast' : 'No face to see'), h('button', { class: 'sv-list', style: 'opacity: .6', 'aria-label': 'Close', title: 'Close', 'data-key': 'close', onclick: shut }, '✕')),
            ...here.map((p) => person(p, true)),
            rest.length > 0 && h('button', { class: 'sv-button sv-more-cast', 'data-key': 'all', onclick: () => { all = !all; list(w); } }, all ? 'Only who is there now' : 'The whole cast'),
            all && h('div', { class: 'sv-films' }, rest.map((p) => person(p))),
            (here.length > 0 || all) && h('div', { class: 'sv-dim', style: 'margin-top: .6rem; font-size: .75rem' }, 'Cast and photos: Wikidata, Wikimedia Commons')]);
    };
    const who = async (byHand) => {
        const here = sv.parts(location.hash), id = (here.id || '').match(/^tt\d+$/)?.[0];
        if (!on('who') || here.name !== 'player' || !id) return;
        if (await cartoon(id)) { if (byHand) sv.note('This only knows real faces.'); return; }
        asked = performance.now();
        if (byHand) list({ looking: true });
        sv.ask('who', { of: id });
    };
    sv.on('told', (told) => { const w = told.who; if (!w || w.n === answered) return; answered = w.n; if ((paused || panel) && (w.people?.length || panel)) list(w); });
    sv.on('message', (m) => {   // the page listens to this one all the time
        if (m.type !== 1 || m.args?.[0] !== 'mpv-prop-change' || m.args[1].name !== 'pause') return;
        const now = m.args[1].data === true;
        if (now === paused) return;
        paused = now;
        clearTimeout(auto);
        if (now) auto = setTimeout(() => { if (paused) who(false); }, 700);   // not when they only stop for a moment
        else shut();
    });
    addEventListener('keydown', (e) => {
        if (!playing() || e.ctrlKey || e.altKey || e.metaKey || e.repeat || e.target.closest?.('input, textarea')) return;
        if (e.code === 'KeyX') { e.preventDefault(); if (panel) shut(); else who(true); }
        else if (e.key === 'Escape' && panel && all) { e.stopPropagation(); shut(); }
    }, true);
    sv.on('route', () => { shut(); paused = false; clearTimeout(auto); });

    // ---------------------------------------------------------------- the other films of a series, from Wikidata, which knows films by the same number as Stremio
    const films = async (id) => {
        const KEPT = 'stremioVideoSeries', all = (() => { try { return JSON.parse(localStorage.getItem(KEPT) || '{}'); } catch (_) { return {}; } })(), known = all[id];
        if (known && Date.now() - known.at < (known.list.length ? 30 : 3) * 86400000) return known.list;
        const ask = `SELECT ?id (SAMPLE(?name) AS ?title) (MIN(?day) AS ?date) WHERE { ?this wdt:P345 "${id}". { ?this (wdt:P155|wdt:P156)* ?film } UNION { ?this wdt:P179 ?series. ?series wdt:P31/wdt:P279* wd:Q24856. ?film wdt:P179 ?series. } ?film wdt:P345 ?id. ?film wdt:P31/wdt:P279* wd:Q11424. OPTIONAL { ?film wdt:P577 ?day } OPTIONAL { ?film rdfs:label ?name. FILTER(LANG(?name) IN ("en", "mul")) } } GROUP BY ?id LIMIT 60`;
        const answer = await fetch('https://query.wikidata.org/sparql?format=json&query=' + encodeURIComponent(ask), { signal: AbortSignal.timeout(20000) });
        const list = (await answer.json()).results.bindings.map((b) => ({ id: b.id.value, title: b.title?.value, date: b.date?.value?.slice(0, 10) })).filter((f) => /^tt\d+$/.test(f.id) && f.title).sort((a, b) => (a.date || '9').localeCompare(b.date || '9'));
        all[id] = { at: Date.now(), list: list.length > 1 ? list : [] };
        try { localStorage.setItem(KEPT, JSON.stringify(Object.fromEntries(Object.entries(all).slice(-200)))); } catch (_) { /* asked again the next time */ }
        return all[id].list;
    };
    const rates = {}, askedRates = new Set();
    let lastRatesN = 0, drawerMeta = {};
    const wantRates = (ids) => {
        if (!on('ratings')) return;
        const todo = ids.filter((id) => /^tt\d+$/.test(id || '') && !askedRates.has(id));
        if (!todo.length) return;
        todo.forEach((id) => askedRates.add(id));
        sv.ask('ratings', { ids: todo });
    };
    const paintFilms = () => {
        const items = [...document.querySelectorAll('.sv-series .sv-film[data-imdb]')];
        if (!items.length) return;
        if (on('ratings')) wantRates(items.map((e) => e.dataset.imdb));
        for (const el of items) {
            const line = el.querySelector('.sv-film-meta');
            if (!line) continue;
            const score = on('ratings') && typeof rates[el.dataset.imdb] === 'number' ? rates[el.dataset.imdb].toFixed(1) : null, own = line.querySelector('.sv-rate');
            if (own && own.dataset.v !== score) own.remove();
            if (score && (!own || own.dataset.v !== score)) line.append(h('span', { class: 'sv-rate', 'data-v': score, title: `IMDb ${score}` }, sv.star(), score));
        }
    };
    const paintDrawer = async () => {
        const here = sv.parts(location.hash);
        if (here.name !== 'player') return;
        const drawer = [...document.querySelectorAll('[class*="side-drawer-"]')].find((e) => e.querySelector('[class*="close-button"]'));
        const facts = drawer?.querySelector('[class*="info-"] [class*="facts-"]');
        if (!facts) return;
        const own = facts.querySelector('.sv-series-rate');
        if (facts.querySelector('[class*="imdb-"]') || !on('ratings')) { own?.remove(); return; }
        let info = drawerMeta.id === here.id ? drawerMeta : null;
        if (!info) {
            const meta = (await sv.state('player').catch(() => null))?.metaItem;
            const content = meta?.type === 'Ready' && meta.content;
            if (!content || content.id !== here.id) return;
            const link = (content.links || []).find((l) => l.category === 'imdb' && /imdb\.com/i.test(l.url || ''))?.name;
            const num = parseFloat(link || content.imdbRating);
            const imdbId = /^tt\d+$/.test(content.id || '') ? content.id : /^tt\d+$/.test(content.imdb_id || '') ? content.imdb_id : null;
            info = drawerMeta = { id: here.id, imdbId, native: num > 0 && num <= 10 ? num.toFixed(1) : null };
        }
        if (!info.native && info.imdbId) wantRates([info.imdbId]);
        const score = info.native || (info.imdbId && typeof rates[info.imdbId] === 'number' ? rates[info.imdbId].toFixed(1) : null);
        if (!facts.isConnected || facts.querySelector('[class*="imdb-"]') || sv.parts(location.hash).id !== here.id) return;
        const cur = facts.querySelector('.sv-series-rate');
        if (cur && cur.dataset.v !== score) cur.remove();
        if (score && (!cur || cur.dataset.v !== score)) facts.append(h('span', { class: 'sv-rate sv-series-rate', 'data-v': score, title: `IMDb ${score}` }, score, h('i', {}, 'IMDb')));
    };
    const poster = (id) => `https://images.metahub.space/poster/small/${id}/img`;
    const year = (f) => (f.date ? (f.date > new Date().toISOString() ? `Out in ${f.date.slice(0, 4)}` : f.date.slice(0, 4)) : 'Not out yet');
    let asking = '';
    const failed = new Map();   // when Wikidata did not answer for a film: not asked again for 10 minutes
    const series = async () => {
        const here = sv.parts(location.hash), id = (here.id || '').match(/^tt\d+$/)?.[0];
        if (here.type !== 'movie' || !id || !['player', 'detail'].includes(here.name)) return;
        const drawer = here.name === 'player' && find('side-drawer-') && [...document.querySelectorAll('[class*="side-drawer-"]')].find((e) => e.querySelector('[class*="close-button"]'));
        const facts = here.name === 'detail' && [...document.querySelectorAll('[class*="links-"] > [class*="pills-"]')].filter((e) => e.offsetParent && !e.classList.contains('sv-more') && e.previousElementSibling && e.firstElementChild).pop();
        const place = drawer || facts;
        if (!place || place.querySelector('.sv-series') || place.parentElement?.querySelector('.sv-more') || asking === id || Date.now() - failed.get(id) < 600000) return;
        asking = id;
        const list = await films(id).catch(() => { failed.set(id, Date.now()); return []; });
        asking = '';
        if (list.length < 2 || !place.isConnected || sv.parts(location.hash).id !== here.id || place.querySelector('.sv-series') || place.parentElement?.querySelector('.sv-more')) return;
        if (drawer) {
            drawer.append(h('div', { class: 'sv-series' }, h('div', {}, 'All films of this series'), h('div', { class: 'sv-films' }, list.map((f) => h('a', { class: 'sv-film' + (f.id === id ? ' sv-on' : ''), 'data-imdb': f.id, href: `#/detail/movie/${f.id}/${f.id}`, 'aria-current': f.id === id ? 'true' : null }, h('img', { src: poster(f.id), alt: '', loading: 'lazy' }), h('div', {}, h('b', {}, f.title), h('span', { class: 'sv-film-meta' }, h('span', {}, f.id === id ? `${year(f)} · This one` : year(f)))))))));
            paintFilms();
            drawer.querySelector('.sv-film.sv-on')?.scrollIntoView({ block: 'nearest' });
        } else {   // a line like those for the genres and the cast, with the ones around this film
            const label = facts.previousElementSibling.cloneNode(true), pills = facts.cloneNode(false), like = facts.firstElementChild, others = list.filter((f) => f.id !== id), from = Math.max(0, Math.min(others.length - 8, list.findIndex((f) => f.id === id) - 3));
            label.textContent = 'Series';
            pills.classList.add('sv-more');
            pills.append(...others.slice(from, from + 8).map((f) => { const pill = like.cloneNode(false); pill.textContent = `${f.title} (${year(f).replace('Out in ', '')})`; pill.setAttribute('href', `#/detail/movie/${f.id}/${f.id}`); pill.title = f.title; return pill; }));
            facts.after(label, pills);
        }
    };
    sv.on('told', (told) => {
        const r = told.ratings;
        if (r && r.n !== lastRatesN) { lastRatesN = r.n; Object.assign(rates, r.data); }
        paintFilms();
        paintDrawer();
    });
    sv.on('core', (models) => { if (models.includes('player')) { drawerMeta = {}; paintDrawer(); } });
    sv.on('route', () => { drawerMeta = {}; });
    sv.on('place', () => { series(); paintFilms(); paintDrawer(); });
})();
