// Five ways to discover something, inside Stremio's own Discover and beside its own page ("Browse"): what goes with what they loved, three for tonight, zapping through trailers, the wall, and the star map, which
// page-map.js draws. They are built from Stremio's own parts, taken from its page while it runs. The titles come from discover.py on this PC (window.stremioFind.base), which hears from here what was seen, liked and loved. page.js comes first.
(() => {
    const sv = window.stremioVideo;
    if (!sv || !sv.h) return;
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms)), cx = (...names) => names.filter(Boolean).join(' ');
    const read = (key) => { try { return JSON.parse(localStorage.getItem(key)); } catch (_) { return null; } };
    // Something that several places show: they hear when it changes.
    const shared = (now) => { const all = new Set(); return { heard: () => all.size > 0, get: () => now, set: (next) => { if (next === now) return; now = next; for (const f of [...all]) f(); }, on: (f) => { all.add(f); return () => all.delete(f); } }; };

    // ---------------------------------------------------------------- the engine: the player's script starts it when it is asked for
    const engine = () => window.stremioFind || (window.stremioFind = {});   // never replaced: the map is kept there
    let heard;   // the address the player told last
    sv.on('told', (told) => {
        const now = told.engine === undefined ? undefined : told.engine?.base || null;
        if (now === heard) return;
        heard = now;
        if (now) engine().base = now; else delete engine().base;   // null: it ended
    });
    let connecting = null;
    const connect = (dead) => {   // dead: an address that could not be reached
        if (engine().base && engine().base !== dead) return Promise.resolve(engine().base);
        return connecting || (connecting = (async () => {
            delete engine().base;
            sv.ask('find');
            for (let waited = 0; waited < 150; waited++) {
                await sleep(100);
                const base = engine().base || sv.told().engine?.base;
                if (base && (base !== dead || waited > 20)) return (engine().base = base);   // nothing is told when nothing changed
            }
            return null;
        })().finally(() => { connecting = null; }));
    };
    const api = async (path, body, keepalive) => {
        const send = async (base) => {
            for (let tries = 0; ; tries++) {
                const answer = await fetch(base + path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), keepalive } : { signal: AbortSignal.timeout(20000) });
                if (answer.status === 503 && tries < 120) { await sleep(500); continue; }   // just started, still opening its list
                if (!answer.ok) throw new Error(`engine ${answer.status}`);
                return answer.json();
            }
        };
        const base = await connect();
        if (!base) throw new Error('no engine');
        try { return await send(base); } catch (e) {
            if (e.name !== 'TypeError') throw e;   // only when it could not be reached: asked for once more
            const again = await connect(base);
            if (!again) throw e;
            return send(again);
        }
    };

    // ---------------------------------------------------------------- what Stremio knows
    // Its library, from where its core keeps it. Read again when the core says something changed: it writes a moment later.
    const library = shared({}), signed = shared(false);   // signed: someone is signed in, only then does Stremio keep likes
    let stored = '', reading = 0;
    const readLibrary = () => {
        const texts = ['library', 'library_recent'].map((key) => localStorage.getItem(key) || '{}'), all = texts.join();
        if (all === stored) return;
        stored = all;
        try { const both = texts.map((text) => JSON.parse(text)); library.set(Object.assign({}, ...both.map((l) => l.items))); signed.set(both.some((l) => l.uid)); } catch (_) { /* half written: the next change reads it */ }
    };
    sv.on('core', () => { if (!library.heard()) return; clearTimeout(reading); reading = setTimeout(readLibrary, 150); });   // only while one of ours is on the screen
    const lastOf = (item) => item?.state?.lastWatched || item?._mtime || '';   // when it was last watched, or else when it came in
    const preview = (t) => ({ id: t.id, type: t.type, name: t.name, poster: t.poster, background: t.background, logo: t.logo, posterShape: 'poster', description: t.text || null, releaseInfo: t.year ? String(t.year) : null, runtime: t.minutes ? `${t.minutes} min` : null });
    const shownAt = new Map(), gone = new Set();   // since when each title is on the screen; refused or played since the start: the engine knows too, this is for lists that are here already
    const news = shared(0), learned = () => news.set(news.get() + 1);   // the engine was told something that changes what it suggests
    const verdict = (t, what) => {
        const never = what !== 'skip' && what !== 'later';
        if (never) gone.add(t.id);
        api('/verdict', { id: t.id, what, ms: Math.round(performance.now() - (shownAt.get(t.id) ?? performance.now())) }, true).then(() => never && learned(), () => {});
    };
    // Shown at once, the core confirms it.
    const own = (t, change) => library.set({ ...library.get(), [t.id]: { ...library.get()[t.id], ...change } });
    const keep = (t, on) => {
        sv.dispatch({ action: 'Ctx', args: on ? { action: 'AddToLibrary', args: preview(t) } : { action: 'RemoveFromLibrary', args: t.id } });
        own(t, { removed: !on });
        if (on) verdict(t, 'later'); else api('/history', { seen: [{ id: t.id, later: false }] }, true).catch(() => {});
    };
    const mark = (t, on) => {
        sv.dispatch({ action: 'Ctx', args: { action: 'MetaItemMarkAsWatched', args: { meta_item: preview(t), is_watched: on } } });
        own(t, { removed: library.get()[t.id]?.removed ?? true, state: { ...library.get()[t.id]?.state, timesWatched: on ? 1 : 0 } });
        api('/history', { seen: [{ id: t.id, watched: on ? 1 : 0, last: new Date().toISOString() }] }, true).then(learned, () => {});
    };
    let sent = false;
    const remember = async () => {   // once per start: what is in the library, so that nothing seen comes back. The engine adds it to what it knows, so what was taken out again is said too
        if (sent) return;
        readLibrary();
        const seen = Object.values(library.get()).map((item) => {
            const state = item.state || {}, done = state.flaggedWatched > 0 || state.timesWatched > 0, begun = state.duration > 0 ? Math.min(1, state.timeOffset / state.duration) : 0;
            // shortcut: Stremio does not say how many episodes a series has, so one is never told as finished (8 episodes count as 0.8). Ask for the title's videos if the engine needs it.
            const watched = item.type === 'movie' ? (done ? 1 : begun) : Math.min(0.8, Math.max((state.timesWatched || 0) / 10, begun / 10));
            const later = !item.removed && !item.temp && !watched;
            return { id: item._id, watched: Math.round(watched * 100) / 100, later, ...((later || watched > 0) && { last: lastOf(item) }) };   // taken out and never watched: only that, it is not news about their taste
        }).filter((s) => s.id && (s.watched > 0 || !library.get()[s.id].temp));
        await api('/history', { seen });
        sent = true;
    };

    // ---------------------------------------------------------------- what they liked and loved
    // Stremio has no list of it: its core asks Stremio's server about one title, when that one is opened. So it is given the titles of the library one by one, without their pages, and asks itself.
    // That way the login never leaves the core, and nothing here sees it.
    const RATED = 'stremioVideoRated', rated = shared(read(RATED) || {}), today = () => Math.floor(Date.now() / 86400000);   // {id: [the day it was heard, 'liked' or 'loved' or null once that was taken back, when they pressed it if that was seen]}
    rated.on(() => { try { localStorage.setItem(RATED, JSON.stringify(rated.get())); } catch (_) { /* no room: then it is asked again after the next start */ } });
    const opinion = (id) => rated.get()[id]?.[1] ?? null, untold = new Set(Object.keys(rated.get()).filter((id) => rated.get()[id].length > 1));   // the engine is told all of it once per start, then what changes
    const plain = (status) => (status === 'liked' || status === 'loved' ? status : null);
    const hear = (id, status, pressed) => {
        const was = rated.get()[id] || [], now = plain(status), same = opinion(id) === now;
        if (same && was[0] === today()) return;
        if (!same) untold.add(id);
        rated.set({ ...rated.get(), [id]: [today(), ...(same ? was.slice(1) : pressed ? [now, new Date().toISOString()] : [now])] });
    };
    const tell = async () => {
        const ids = [...untold];
        if (!ids.length) return;
        untold.clear();
        const last = (id) => { const [day, , pressed] = rated.get()[id]; return [lastOf(library.get()[id]), pressed || ''].sort()[1] || new Date(day * 86400000).toISOString(); };   // watched or rated, whichever came later
        await api('/history', { seen: ids.map((id) => ({ id, rating: opinion(id), last: last(id) })) }).catch(() => ids.forEach((id) => untold.add(id)));
    };
    const tellNow = () => { if (engine().base && untold.size) tell().then(learned); };   // it is not started for this: find() tells it too
    // The core has one place for an open title. Stremio keeps none open underneath these pages, so there it is free.
    const FREE = ['board', 'discover', 'library', 'continuewatching', 'calendar', 'search', 'downloads'], free = () => !!window.core && FREE.includes(sv.parts(location.hash).name), details = (action) => sv.dispatch(action, 'meta_details');
    const given = new Set();   // the titles that nobody opened
    let turn = Promise.resolve(), sending = null, over = false, overhearing = false;   // turn: one title at a time; over: no answer, so nothing more is asked before the next start
    const overhear = () => {   // what the core says besides what changed
        const own = window.onCoreEvent;
        overhearing = true;
        window.onCoreEvent = (event) => {
            const wrong = event?.args?.event === 'Error', { event: what, args } = (wrong ? event.args.args?.source : event?.args) || {};
            if (what === 'MetaItemRated' && sending && sending.id === args?.id) { sending.done(); if (wrong) return; }   // we say that ourselves
            if (wrong && what === 'LibraryItemsPulledFromAPI' && args?.ids?.length === 1 && given.has(args.ids[0])) { over = true; return; }   // it also brings the library's entry of a title up to date: nobody asked for that, so nobody reads that it failed
            own(event);
        };
    };
    const settled = async (id) => {
        for (const since = performance.now(); free() && performance.now() - since < 10000;) {
            await sleep(60);
            const now = (await sv.state('meta_details')).ratingInfo;
            if (now?.type === 'Ready' && now.content.metaId === id) return now.content;
            if (now?.type !== 'Ready' && now?.type !== 'Loading') return;   // nobody is signed in, or no answer
        }
    };
    const askCore = (t, change) => (turn = turn.then(async () => {
        const open = () => details({ action: 'Load', args: { model: 'MetaDetails', args: { metaPath: { resource: 'rating', type: t.type, id: t.id, extra: [] }, streamPath: null, guessStream: false } } });   // no add-on has a resource of that name, so none is asked
        const close = () => { if (free()) details({ action: 'Unload' }); };
        if (!overhearing) overhear();
        if (!free()) return null;   // not even begun
        open();
        if (change !== undefined) {   // sent without waiting, so that it counts even if they go on right away
            const answered = new Promise((done) => { sending = { id: t.id, done }; });
            details({ action: 'MetaDetails', args: { action: 'Rate', args: change } });
            await Promise.race([answered, sleep(8000)]);
            sending = null;
            close();
            if (!free()) return;
            open();   // asked again: the core takes any answer for a yes
        }
        const now = await settled(t.id);
        close();
        return now;
    }).catch(() => {}));
    const rate = async (t, to) => {   // shown at once. false: it did not work
        const put = (entry) => rated.set({ ...rated.get(), [t.id]: entry }), was = rated.get()[t.id] || [0];
        put([today(), to, new Date().toISOString()]);
        const now = await askCore(t, to), done = now ? plain(now.status) === to : now !== null && !free();
        if (done) untold.add(t.id); else put(was);
        tellNow();
        return done;
    };
    let looking = 0, shown = {};   // shown: what the open page of a title said last
    sv.on('core', (models) => {   // a title's page is open: what they think of it, and what they press there
        if (!working.get() || !models.includes('meta_details') || sv.parts(location.hash).name !== 'detail') return;
        clearTimeout(looking);
        looking = setTimeout(async () => {
            const { type, content: { metaId: id, status } = {} } = (await sv.state('meta_details').catch(() => null))?.ratingInfo || {};
            if (type !== 'Ready' || !/^tt\d+$/.test(id)) return;
            const said = plain(status), pressed = shown.id === id && shown.said !== said;
            shown = { id, said };
            if (said || pressed) { hear(id, said, pressed); tellNow(); }   // a server in trouble looks like "nothing said" too: that counts only when it was seen to be taken back
        }, 200);
    });
    sv.on('route', () => { shown = {}; });
    // What they said before all this: each title once in 30 days, two a second, while nobody uses Stremio.
    let touched = 0, whole = 0, going = false, sure = null;   // whole: the day of the last whole round; sure: a title that they said something about
    const silent = new Set(), believe = () => { for (const id of silent) hear(id, null); silent.clear(); };   // nothing said, or a server in trouble: the core cannot tell. Believed once the server has said something after it
    const idle = () => working.get() && free() && performance.now() - touched > 5000;
    for (const what of ['pointermove', 'pointerdown', 'keydown', 'wheel']) addEventListener(what, () => { touched = performance.now(); }, { capture: true, passive: true });
    const past = async () => {
        if (going || over || whole === today() || !idle()) return;
        readLibrary();
        if (!signed.get()) return;
        going = true;
        const due = Object.values(library.get()).filter((i) => /^tt\d+$/.test(i._id) && ['movie', 'series'].includes(i.type) && !silent.has(i._id) && !(rated.get()[i._id]?.[0] > today() - 30)).sort((a, b) => lastOf(b).localeCompare(lastOf(a))).map((i) => ({ id: i._id, type: i.type }));
        let left = due.length;
        for (const t of due) {
            if (over || !idle()) break;
            given.add(t.id);
            const since = performance.now(), now = await askCore(t);
            if (!now) { over ||= free(); break; }
            if (now.status) { believe(); hear(t.id, now.status); sure = t; tellNow(); } else silent.add(t.id);
            left--;
            await sleep(500 - performance.now() + since);
        }
        if (!left) {
            if (silent.size && sure && (await askCore(sure))?.status) believe();
            whole = today();
        }
        going = false;
        tellNow();
    };
    setInterval(past, 5000);

    // What the views ask. Before the first answer the engine must have its list, and know what was seen.
    const progress = shared('');
    let opened = null;
    const open = () => opened || (opened = (async () => {
        for (;;) {
            const answer = await api('/ready');
            if (answer.state === 'ready') break;
            progress.set(`${answer.text || 'Getting your films ready'}, ${Math.round((answer.part || 0) * 100)} % done`);
            await sleep(1000);
        }
        await remember().catch(() => {});
    })().catch((e) => { opened = null; throw e; }).finally(() => progress.set('')));
    const find = async (path) => { await open(); await tell(); return api(path); };
    // The wall lets a language model think, which takes most of the graphics card. It goes when something plays, and a minute after Discover was left.
    const rest = () => { if (engine().base) fetch(`${engine().base}/rest`, { method: 'POST' }).catch(() => {}); };
    let away = 0;
    sv.on('route', (now) => { if (now.name === 'discover') { clearTimeout(away); away = 0; } else if (now.name === 'player') rest(); else away ||= setTimeout(rest, 60000); });
    const href = (t) => `#/detail/${t.type}/${encodeURIComponent(t.id)}${t.type === 'movie' ? `/${encodeURIComponent(t.id)}` : ''}`;
    // Plays it the way its own page does: goes there and presses that page's Play button (page-title.js).
    let pressing = 0;
    const play = (t, navigate) => {
        const mine = ++pressing, since = Date.now();
        verdict(t, 'play');
        navigate(href(t).slice(1));
        const press = () => {
            if (mine !== pressing || Date.now() - since > 20000 || sv.parts(location.hash).id !== t.id) return;
            const button = [...document.querySelectorAll('.sv-play')].find((b) => b.offsetParent && (b.dataset.key.endsWith(`|${t.id}`) || b.dataset.key.includes(`|${t.id}:`)));
            button ? button.click() : setTimeout(press, 150);
        };
        setTimeout(press, 150);
    };
    for (const what of ['pointerdown', 'keydown']) addEventListener(what, (e) => { if (e.isTrusted) pressing++; }, true);   // the user does something else: nothing is pressed for them

    // ---------------------------------------------------------------- the filters, as the engine takes them: {rating: '7', kind: 'film,anime', genre: 'Comedy,-Horror', from, to, length: '0-120', lang: 'ja,da', seen: 'yes'}
    const FILTERS = 'stremioVideoFilters', filters = shared(read(FILTERS) || {}), list = (text) => (text || '').split(',').filter(Boolean);
    filters.on(() => localStorage.setItem(FILTERS, JSON.stringify(filters.get())));
    const params = (more) => new URLSearchParams(Object.entries({ ...filters.get(), ...more }).filter(([, v]) => v !== undefined && v !== '')).toString();
    const KINDS = { film: 'Films', series: 'Series', anime: 'Anime' }, LENGTHS = { '0-30': 'Up to 30', '0-60': 'Up to 60', '0-90': 'Up to 90', '0-120': 'Up to 120', '120-9999': 'Over 120' };
    const spoken = shared({});   // what each language is called, from the engine
    // Each thing that can be taken away, in words: [[its keys, words]]
    const inWords = (f) => [
        [['rating'], f.rating && `${f.rating}+ on IMDb`], [['kind'], f.kind && list(f.kind).map((k) => KINDS[k]).join(', ')], [['genre'], f.genre && list(f.genre).map((g) => (g[0] === '-' ? `no ${g.slice(1)}` : g)).join(', ')],
        [['from', 'to'], f.from && f.to ? (f.from === f.to ? f.from : `${f.from}–${f.to}`) : f.from ? `since ${f.from}` : f.to && `until ${f.to}`], [['length'], f.length && `${LENGTHS[f.length].toLowerCase()} min`],
        [['lang'], f.lang && list(f.lang).map((l) => spoken.get()[l] || l).join(', ')], [['seen'], f.seen && 'seen ones too'],
    ].filter(([, words]) => words);
    const without = (f, keys) => Object.fromEntries(Object.entries(f).filter(([k]) => !keys.includes(k)));
    const count = async (f) => (await find(`/filters?${new URLSearchParams(f)}`)).count ?? Infinity;   // no filters: no number
    const costly = async (f) => (await Promise.all(inWords(f).map(async ([keys, words]) => ({ keys, words, left: await count(without(f, keys)) })))).sort((a, b) => b.left - a.left).find((c) => c.left > 0);   // what to take away to get the most

    // ---------------------------------------------------------------- pictures
    // A small copy of a picture, to look at its colours.
    const pixels = (url, width, height, then) => {
        const picture = new Image();
        picture.onerror = () => then(null);
        picture.crossOrigin = 'anonymous';
        picture.onload = () => {
            try {
                const canvas = sv.h('canvas', { width, height }), x = canvas.getContext('2d', { willReadFrequently: true });
                x.drawImage(picture, 0, 0, width, height);
                then(x.getImageData(0, 0, width, height).data);
            } catch (_) { then(null); }   // the server does not let it be read
        };
        picture.src = url;
    };
    const dark = (data) => { let sum = 0, n = 0; for (let i = 0; i < data.length; i += 4) if (data[i + 3] > 128) { sum += Math.max(data[i], data[i + 1], data[i + 2]); n++; } return n > 0 && sum / n < 80; };
    // Where along a wide picture the most goes on (edges, and skin, which faces have), in percent for object-position. part: how much of its width is seen.
    const focus = (data, width, height, part) => {
        const columns = new Array(width).fill(0), light = (i) => data[i] * .3 + data[i + 1] * .6 + data[i + 2] * .1;
        for (let y = 0; y < height * .55; y++) for (let x = 1; x < width; x++) {   // faces are up there, and the lower part is under the words
            const i = (y * width + x) * 4, [r, g, b] = data.slice(i, i + 3);
            columns[x] += Math.abs(light(i) - light(i - 4)) + (r > 95 && r - g > 12 && r - g < 70 && g >= b && b > g * .65 && r - b < 110 ? 60 : 0);
        }
        const size = Math.max(1, Math.round(width * part));
        let from = 0, most = -1;
        for (let s = 0; s + size <= width; s++) {
            let sum = 0;
            for (let x = s; x < s + size; x++) sum += columns[x] * (1 - Math.abs((x - s + .5) / size - .5));   // best in the middle
            if (sum > most) { most = sum; from = s; }
        }
        return width > size ? from / (width - size) * 100 : 50;
    };

    // ---------------------------------------------------------------- what the best version of a pick is called
    // The same choice and the same names as page-title.js (playable, says). Only the words are kept, never a link.
    const NOT_READY = /download|uncached|⏳|⬇/i, TORRENT = /^(https?:\/\/(?:127\.0\.0\.1|localhost)(?::\d+)?(?=\/[0-9a-f]{40}\/)|https?:\/\/[^/]+(?=\/[0-9a-f]{40}\/-?\d+\/?(?:\?|$)))/i;
    const called = (s) => {
        const text = [s.name, s.title, s.description, s.behaviorHints?.filename].join(' ').replace(/_/g, ' ');
        const picture = [/2160p|\b4k\b|\buhd\b/i.test(text) ? '4K' : (text.match(/\b(1080|720|480)p/i) || [])[0], /dolby.?vision|\b(dv|dovi)\b/i.test(text) ? 'Dolby Vision' : /\bhdr\d*\+?/i.test(text) && 'HDR'].filter(Boolean).join(' ');
        return [picture, /atmos/i.test(text) && 'Atmos'].filter(Boolean).join(', ');
    };
    const lookUp = async (t, left) => {   // the add-ons in the user's order, until one has a version that plays
        // shortcut: a series is asked for its first episode, as nothing seen is picked. Ask for the next one if that changes.
        const ctx = await sv.state('ctx'), video = t.type === 'series' ? `${t.id}:1:1` : t.id;
        for (const addon of ctx.profile.addons) {
            left.throwIfAborted();
            const manifest = addon.manifest, stream = manifest.resources.find((r) => (r.name || r) === 'stream');
            if (!stream || !(stream.types || manifest.types || []).includes(t.type) || !(stream.idPrefixes || manifest.idPrefixes || ['']).some((start) => video.startsWith(start))) continue;
            const answer = await fetch(`${addon.transportUrl.replace(/\/manifest\.json.*$/, '')}/stream/${t.type}/${encodeURIComponent(video)}.json`, { signal: AbortSignal.any([left, AbortSignal.timeout(25000)]) }).then((r) => r.json()).catch(() => null);
            const first = answer?.streams?.find((s) => /^https?:/.test(s.url || '') && !TORRENT.test(s.url) && !NOT_READY.test(s.name || ''));
            if (first) return called(first);
        }
        left.throwIfAborted();
        return '';
    };
    const names = new Map(), waiting = [];   // per title: its words, asked once, three at a time
    let asking = 0;
    const askNames = () => {
        while (asking < 3 && waiting.length) {
            const { t, left, then } = waiting.shift();
            if (left.aborted) continue;   // off the screen before its turn
            let words = names.get(t.id);
            if (!words) {
                asking++;
                words = lookUp(t, left).catch(() => { names.delete(t.id); return ''; });   // left before the answer, or Stremio was not ready
                names.set(t.id, words);
                words.then(() => { asking--; askNames(); });
            }
            words.then(then);
        }
    };

    // ---------------------------------------------------------------- a trailer
    // It is only shown once it has played for a few seconds, so a dead one leaves the picture. YouTube writes its title and buttons over the first ones: those pass without sound under the picture.
    const muted = shared(false), covered = shared(false);   // covered: by our settings or by IMDb
    sv.on('place', () => covered.set(document.documentElement.hasAttribute('data-sv-open') || !!document.querySelector('.sv-web')));
    const trailer = (screen, t, part) => {
        if (!/^[\w-]{11}$/.test(t.trailer || '')) return () => {};
        let frame = null, hello = 0, total = 0, playing = false, quietened = false;
        const tell = (func, ...args) => frame?.contentWindow?.postMessage(JSON.stringify({ event: 'command', func, args }), '*');
        const sound = () => { if (frame?.classList.contains('svf-on')) tell(muted.get() ? 'mute' : 'unMute'); };
        const hear = (e) => {
            if (!frame || e.source !== frame.contentWindow) return;
            let message;
            try { message = JSON.parse(e.data); } catch (_) { return; }
            clearInterval(hello);
            if (message.event === 'onError') return stop();
            const info = message.info;
            if (!info || typeof info !== 'object') return;
            if (info.duration) total = info.duration;
            if (info.currentTime !== undefined && total) part(info.currentTime / total);
            if (info.playerState !== undefined) playing = info.playerState === 1;
            if (playing && !quietened) { quietened = true; tell('unloadModule', 'captions'); tell('unloadModule', 'cc'); }
            if (playing && info.currentTime >= 4 && !frame.classList.contains('svf-on')) { frame.classList.add('svf-on'); sound(); }
            if (info.playerState === 0) frame.classList.remove('svf-on');   // at its end the picture is back, not YouTube's list of others
        };
        const wait = setTimeout(() => {   // not for the ones that are only zapped past
            frame = sv.h('iframe', { src: `https://www.youtube-nocookie.com/embed/${t.trailer}?autoplay=1&mute=1&controls=0&disablekb=1&fs=0&rel=0&iv_load_policy=3&playsinline=1&enablejsapi=1&origin=${encodeURIComponent(location.origin)}`, allow: 'autoplay; encrypted-media', tabindex: '-1', title: `Trailer of ${t.name}`, referrerpolicy: 'strict-origin-when-cross-origin' });
            frame.addEventListener('load', () => { let tries = 0; clearInterval(hello); hello = setInterval(() => { if (++tries > 40) clearInterval(hello); frame?.contentWindow?.postMessage('{"event":"listening","id":1,"channel":"widget"}', '*'); }, 250); });
            addEventListener('message', hear);
            screen.append(frame);
        }, 500), off = muted.on(sound);
        const stop = () => { clearTimeout(wait); clearInterval(hello); off(); removeEventListener('message', hear); frame?.remove(); frame = null; };
        return stop;
    };

    // ---------------------------------------------------------------- what the five show, kept while Stremio runs
    const WHEN = [[30, 'half an hour'], [60, 'an hour'], [90, 'an hour and a half'], [120, 'two hours'], [180, 'three hours'], [300, 'all evening']];
    const MOODS = [['gripping', 'something gripping'], ['funny', 'something funny'], ['strange', 'something strange'], ['beautiful', 'something beautiful'], ['sad', 'something that hurts'], ['easy', 'something easy']];
    const WITH = [['alone', 'alone'], ['two', 'with someone'], ['friends', 'with friends'], ['family', 'with family']];
    const asked = shared({ minutes: 120, mood: 'gripping', with: 'alone', like: null }), said = shared([]), channels = shared([]), middle = shared('tt5753856');   // said: what the wall was told, in the engine's words; middle: of the map
    let evening = null, hung = null, draft = '', zapped = [], held = false;   // the three and the posters of the wall, each with what they were asked for; what is typed there and not answered yet; what has been on; no others yet
    const mine = shared(null), corner = shared('');   // the pages of "For you", and which one is open
    filters.on(() => { channels.set([]); mine.set(null); });
    const alike = async (t, more) => (await find(`/near?${params({ id: t.id, known: '0.25', ...more })}`)).groups.flatMap((g) => g.titles).sort((a, b) => b.near - a.near);
    // "Start from a title": what it means for each of them.
    const START = {
        tonight: (t) => asked.set({ ...asked.get(), like: t }),
        zap: async (t) => { held = true; channels.set([t]); const more = await alike(t).catch(() => []); held = false; channels.set([...channels.get(), ...fresh(more).filter((m) => m.trailer && !channels.get().some((c) => c.id === m.id))]); },
        wall: (t) => said.set([...said.get(), { text: `like ${t.name}`, ok: true }]),
        map: (t) => middle.set(t.id),
    };
    const fresh = (titles) => titles.filter((t) => !gone.has(t.id));
    const three = async (not) => {
        const { minutes, mood, with: company, like } = asked.get(), [least, most] = (filters.get().length || '0-9999').split('-').map(Number), no = [...new Set([...not, ...gone])];
        if (like) return fresh(await alike(like, { length: `${least}-${Math.min(most, minutes)}` })).filter((t) => !no.includes(t.id)).slice(0, 3);
        const time = filters.get().length ? { length: `${least}-${Math.min(most, minutes)}` } : { minutes };   // the engine takes one or the other
        return (await find(`/tonight?${params({ ...time, mood, with: company, not: no.slice(-200).join() })}`)).picks.slice(0, 3);
    };

    // ---------------------------------------------------------------- Stremio's own parts
    const take = (load) => {
        const all = Object.keys(load.m).map((id) => [id, String(load.m[id])]);
        const use = (...words) => {   // one by words that only its source has
            const hit = all.find(([, text]) => words.every((w) => text.includes(w)));
            if (!hit) throw new Error(`Stremio has nothing with ${words.join(' and ')}`);
            return load(hit[0]);
        };
        const the = (...words) => use(...words).default;
        return {
            React: use('.useInsertionEffect=', '.createContext='), dom: use('.createPortal=', '.flushSync='), router: use('HashRouter:', 'useSearchParams:'), routes: the('/discover/:transportUrl?/:type?/:catalogId?'),
            ...use('withCoreSuspender:', 'useOnScrollToBottom:'), ...use('.SegmentedControl=', '.MetaPreview='), ...use('I18nextProvider:', 'useTranslation:'), useRouteActive: use('.useRouteActive=', '.RouteFocusedProvider=').useRouteActive, useSearchHistory: use('ClearSearchHistory'),
            Pager: the('BOARD_SPOTLIGHT_PREVIOUS', 'chevron-back'), useSpotlightSwipe: the('.onPrevious', 'deltaMode'),   // both from the banner at home
            Icon: the('"library-outline":{viewBox'), Logo: the('--logo-ratio'), Message: the('role:"status"', '.message)'), StremioFacts: the('.facts)', '.rating', '.createElement('), ToggleButton: the('"toggle-button"', 'library-outline'), RateButton: the('"rate-button"', '.createElement('), PlayButton: the('"play-button"', 'sublabel', '.createElement('),
            // its class names: of the buttons on a title's page, its floating search, the small pills under a title, the end of its filters, and the round controls of the banner at home
            title: use('"share-prompt":"'), bar: use('search-dropdown-item', 'floating-nav'), links: use('pills:"', 'centered:"'), sheet: use('done:"', '"back-label":"'), pager: use('segments:"', 'control:"'),
        };
    };

    const build = (S) => {
        const { React, MetaItem, Button, Tooltip, Icon, Logo, Message, SegmentedControl, MultiselectMenu } = S, { createElement: h, useState, useEffect, useLayoutEffect, useRef, useReducer, useCallback } = React;
        const useShared = (s) => React.useSyncExternalStore(s.on, s.get), useWords = () => S.useTranslation().t, useTurn = () => useReducer((n) => n + 1, 0);
        const useBefore = (now, ms) => {   // the one before, for as long as the new one comes in over it
            const last = useRef(now), before = useRef(null), [, draw] = useTurn();
            if (last.current !== now) { before.current = last.current; last.current = now; }
            useEffect(() => { if (!before.current) return; const timer = setTimeout(() => { before.current = null; draw(); }, ms); return () => clearTimeout(timer); }, [now]);
            return before.current;
        };

        // ------------------------------------------------------------ a title
        const useOwn = (t) => {   // as Stremio's core counts it
            const item = useShared(library)[t.id], state = item?.state;
            return { kept: !!item && !item.removed, seen: state?.timesWatched > 0, progress: state?.timeOffset > 0 && state.duration > 0 ? state.timeOffset / state.duration * 100 : 0 };
        };
        const Facts = ({ t, short, children }) => h(S.StremioFacts, {
            className: 'svf-facts', items: short ? [] : [t.year && String(t.year), t.minutes && `${t.minutes} min`, t.type === 'series' && t.seasons && `${t.seasons} season${t.seasons > 1 ? 's' : ''}`],
            imdb: t.rating > 0 ? { label: Number(t.rating).toFixed(1), href: `https://www.imdb.com/title/${t.id}/` } : null,
        }, children);
        const Name = ({ t }) => {
            const [black, setBlack] = useState(false);
            useEffect(() => { let here = true; if (t.logo) pixels(t.logo, 64, 24, (data) => here && setBlack(!!data && dark(data))); return () => { here = false; }; }, [t.logo]);   // black letters would not be seen
            return h(Button, { className: cx('svf-name', black && 'svf-black'), href: href(t), title: t.name }, h(Logo, { logo: t.logo || null, name: t.name }));
        };
        const Picture = ({ t, part }) => {   // part: how much of its width is seen, when that is little
            const url = t.background || t.poster, [at, setAt] = useState(part ? null : 50);
            useEffect(() => { let here = true; if (part && url) pixels(url, 64, 36, (data) => here && setAt(data ? focus(data, 64, 36, part) : 50)); return () => { here = false; }; }, [url]);
            return url ? h('img', { className: cx('svf-picture', at !== null && 'svf-seen'), src: url, alt: '', style: { objectPosition: `${at ?? 50}% ${part ? 0 : 22}%` }, onError: (e) => { e.currentTarget.style.display = 'none'; } }) : null;
        };
        const Round = ({ icon, label, onClick, disabled }) => h(Button, { className: cx(S.title.button, S.title.round), role: 'button', 'aria-label': label, disabled, onClick }, h(Tooltip, { label, position: 'top' }), h(Icon, { className: S.title.icon, name: icon }));
        const Wide = ({ icon, label, onClick }) => h(Button, { className: S.title.button, role: 'button', onClick }, icon && h(Icon, { className: S.title.icon, name: icon }), h('div', { className: S.title.label }, label));
        const Rate = ({ t }) => {   // where there is room. Stremio has these only for someone who is signed in
            const now = useShared(rated)[t.id]?.[1], can = useShared(signed), say = useWords(), toast = S.useToast(), [busy, setBusy] = useState(false);
            useEffect(() => { if (!can || rated.get()[t.id]) return; const timer = setTimeout(async () => { const now = await askCore(t); if (now?.status) { hear(t.id, now.status); tellNow(); } }, 1200); return () => clearTimeout(timer); }, [can]);   // never heard: asked for, as on its page
            const press = async (to) => {
                setBusy(true);
                if (!await rate(t, now === to ? null : to)) toast.show({ type: 'error', title: 'Stremio did not save that', message: 'Try again in a moment.', timeout: 5000 });
                setBusy(false);
            };
            return can && h('div', { className: S.title.group, role: 'group' }, [['liked', 'thumbs-up', 'LIKE'], ['loved', 'heart', 'LOVE']].map(([to, icon, word]) => h(S.RateButton, { key: to, icon: `${icon}-outline`, fill: icon, on: now === to, disabled: busy, label: say(`RATING_${now === to ? 'UN' : ''}${word}`), onClick: () => press(to) })));
        };
        const Actions = ({ t, rating, children }) => {   // the buttons of a title's own page
            const { kept, seen } = useOwn(t), say = useWords(), navigate = S.router.useNavigate();
            useEffect(() => { shownAt.set(t.id, performance.now()); }, [t.id]);
            return h('div', { className: cx(S.title.actions, 'svf-actions') }, h(S.PlayButton, { label: say('LIBRARY_PLAY'), onClick: () => play(t, navigate) }),
                h('div', { className: S.title.group, role: 'group' },
                    h(S.ToggleButton, { variant: 'library', on: kept, label: say(kept ? 'REMOVE_FROM_LIB' : 'ADD_TO_LIB'), onClick: () => keep(t, !kept) }),
                    h(S.ToggleButton, { variant: 'watched', on: seen, label: say(seen ? 'CTX_MARK_UNWATCHED' : 'CTX_MARK_WATCHED'), onClick: () => mark(t, !seen) })), rating && h(Rate, { key: t.id, t }), children);
        };
        const skipped = (e) => e?.querySelector('[tabindex]')?.setAttribute('data-gamepad-skip', '');   // one stop for each poster with a controller
        const Poster = React.memo(({ t, press, refuse, rated, tabIndex, large, selected }) => {   // Stremio's poster with its marks and its menu
            const { kept, seen, progress } = useOwn(t), say = useWords(), navigate = S.router.useNavigate(), [src, setSrc] = useState(t.poster);
            useEffect(() => {   // where it is shown large, its picture is too, as soon as that has loaded
                const big = large && t.poster?.replace(/(metahub\.space\/poster\/)\w+\//, '$1big/');
                if (!big || big === src) return;
                let here = true;
                const picture = new Image();
                picture.src = big;
                picture.decode().then(() => here && setSrc(big), () => {});
                return () => { here = false; };
            }, [large, t.poster]);
            const options = [['play', say('LIBRARY_PLAY')], ['details', say('LIBRARY_DETAILS')], ['keep', say(kept ? 'REMOVE_FROM_LIB' : 'ADD_TO_LIB')], ['seen', say(seen ? 'CTX_MARK_UNWATCHED' : 'CTX_MARK_WATCHED')], refuse && ['no', 'Not for me']].filter(Boolean).map(([value, label]) => ({ value, label }));
            const act = { play: () => play(t, navigate), details: () => navigate(href(t).slice(1)), keep: () => keep(t, !kept), seen: () => mark(t, !seen), no: () => { verdict(t, 'no'); refuse(t); } };
            return h(MetaItem, { className: selected && 'selected', type: t.type, name: t.name, poster: { src, shape: 'poster', overlay: rated && t.rating > 0 ? h('div', { className: 'svf-rated', ref: skipped }, h(Facts, { t, short: true })) : null }, href: href(t), watched: seen, progress, options, optionOnSelect: ({ value }) => act[value](), onClick: press, tabIndex });
        });

        // ------------------------------------------------------------ when there is nothing to show
        const Failed = ({ again }) => h(Message, { className: 'svf-message', label: 'The film list is not answering.' }, h(Wide, { icon: 'rotate', label: 'Try again', onClick: again }));
        const Nothing = ({ hint }) => {   // says so, and offers to take away the filter that costs the most
            const f = useShared(filters), some = Object.keys(f).length > 0, [best, setBest] = useState(null);
            useEffect(() => { let here = true; if (some) costly(f).then((c) => here && setBest(c), () => {}); return () => { here = false; }; }, [f]);
            return h(Message, { className: 'svf-message', label: some ? 'Nothing fits all of your filters.' : hint }, best && h(Wide, { icon: 'close', label: `Take away “${best.words}”`, onClick: () => filters.set(without(f, best.keys)) }),
                best && best.left !== Infinity && h('div', { className: 'svf-hint' }, `${best.left.toLocaleString('en')} ${best.left === 1 ? 'title fits' : 'titles fit'} without it.`));
        };
        const Bone = (props) => h('div', { ...props, className: cx('svf-bone', props.className) });
        const lasting = (ms) => (matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : ms);

        // ------------------------------------------------------------ for you: one thing they loved at a time, its picture behind six titles like it
        const MARKS = { watched: 'eye', liked: 'thumbs-up', loved: 'heart' };
        const pagesOf = ({ groups, titles, few }) => {   // all of them together, then each one by itself
            const said = groups.map((g) => g.rating || 'watched'), least = Object.keys(MARKS).find((word) => said.includes(word)), many = groups.length > 1;
            const pages = groups.map((g, i) => ({ id: g.because.id, loved: g.because, icon: MARKS[said[i]], line: `Because you ${said[i]}`, titles: g.titles }));
            if (titles.length && !(few && groups.length === 1)) pages.unshift({ id: 'all', all: many ? groups.map((g) => g.because) : [], icon: many ? MARKS[least] : 'heart', line: many ? `Because you ${least} all of these` : 'From what you liked and loved', titles });
            return pages;
        };
        const sight = async (t) => {   // its wide picture, or else its poster, for the colours. There is an address for every title: only loading it shows whether there is a picture
            for (const url of [t.background, t.poster].filter(Boolean)) {
                const picture = new Image();
                picture.src = url;
                if (await picture.decode().then(() => true, () => false)) return { picture, wide: url === t.background };
            }
            return {};
        };
        const Scene = ({ t }) => {   // the picture, and its colours over the whole screen. Each new one comes in over the last
            const glow = useRef(), sharp = useRef();
            useEffect(() => {
                let here = true;
                const over = (box, next) => {
                    const old = [...box.children], timing = { duration: lasting(700), easing: 'ease', fill: 'both' };
                    if (next) box.append(next);
                    for (const motion of next ? [next.animate([{ opacity: 0 }, { opacity: 1 }], timing)] : old.map((e) => e.animate([{ opacity: 0 }], timing))) motion.finished.then(() => old.forEach((e) => e.remove()), () => {});
                };
                const late = setTimeout(() => over(sharp.current), 900);   // no longer the picture of something else
                sight(t).then(({ picture, wide }) => {
                    clearTimeout(late);
                    if (!here) return;
                    const colours = () => { const c = sv.h('canvas', { width: 96, height: 54 }), x = c.getContext('2d'); x.filter = 'blur(6px) saturate(1.3)'; x.drawImage(picture, -10, -8, 116, 70); return c; };
                    over(glow.current, picture && colours());
                    over(sharp.current, wide ? picture : picture && colours());   // no wide picture: its colours stand there
                });
                return () => { here = false; clearTimeout(late); };
            }, [t.id]);
            return [h('div', { key: 1, ref: glow, className: 'svf-glow' }), h('div', { key: 2, ref: sharp, className: 'svf-scene' }), h('div', { key: 3, className: 'svf-veil' })];
        };
        const wanted = () => JSON.stringify([filters.get(), news.get()]);
        let asks = 0;
        const ForYou = () => {
            const now = useShared(mine), where = useShared(corner), can = useShared(signed), active = S.useRouteActive(), of = JSON.stringify([useShared(filters), useShared(news)]), [pick, setPick] = useState(null), [failed, setFailed] = useState(false), [again, tryAgain] = useTurn();
            const box = useRef(), way = useRef(1), here = useRef(false), asked = useRef(-9999), resting = useRef(0), turned = useRef(0), end = useRef(null), sixes = useRef({}), keys = useRef();   // here: they have seen these pages since they came
            const pages = now?.pages || [], at = Math.max(0, pages.findIndex((p) => p.id === where)), page = pages[at], six = page ? fresh(page.titles).slice(0, 6) : [], start = page?.id === 'start';
            const picked = six.find((t) => pick === `${page.id} ${t.id}`) || (start && six[0]) || null, before = useBefore(page?.id, 450);
            if (page) sixes.current[page.id] = six;
            const ask = async () => {
                if (mine.get()?.of === wanted()) return;
                const turn = ++asks;
                asked.current = performance.now();
                setFailed(false);
                try {
                    const of = wanted(), answer = await find(`/foryou?${params({ count: 12 })}`), next = pagesOf(answer);   // twelve: six, and what takes the place of a refused one
                    if (!next.length && answer.few && !Object.values(rated.get()).some(([, said]) => said)) {   // nothing yet: what many know, to say it of
                        const known = (await find(`/zap?${params({ count: 30 })}`)).titles.sort((a, b) => b.votes - a.votes).slice(0, 12);
                        next.push({ id: 'start', titles: known });
                    }
                    if (turn !== asks) return;
                    const was = here.current && mine.get(), i = was ? was.pages.findIndex((p) => p.id === corner.get()) : -1, old = was && was.pages[i], same = old && next.find((p) => p.id === old.id);
                    if (same) same.titles = [...fresh(old.titles), ...same.titles.filter((t) => !old.titles.some((o) => o.id === t.id))];   // what they are looking at stays where it is
                    else if (old && old.id !== 'start') next.splice(i, 0, old);
                    const pages = next.filter((p) => p.titles.length);
                    if (!pages.some((p) => p.id === corner.get())) corner.set((pages.find((p) => p.id === picked?.id) || pages[0])?.id || '');
                    here.current = true;
                    mine.set({ of, pages, few: answer.few, kept: !!old });
                } catch (_) { if (turn === asks && !here.current) setFailed(true); }
            };
            useEffect(() => () => { if (mine.get()?.kept) mine.get().of = ''; }, []);   // next time all of it is new
            useEffect(() => {
                if (!active) return;
                if (mine.get()?.of === of) { here.current = true; return; }
                const timer = setTimeout(ask, Math.max(0, asked.current + 2000 - performance.now()));
                return () => clearTimeout(timer);
            }, [active, of, again]);
            useEffect(() => { for (const url of [...six.map((t) => t.background), ...pages.flatMap((p) => [(p.loved || p.titles[0])?.background, ...p.titles.slice(0, 6).map((t) => t.poster)])]) if (url) new Image().src = url; }, [now, where]);   // so that they are there when they are wanted
            const choose = (t) => setPick(t && `${page.id} ${t.id}`), turn = (side, to = at + side) => { const next = pages[(to + pages.length) % pages.length]; clearTimeout(resting.current); if (next === page) return; way.current = side; corner.set(next.id); };
            const refuse = (t) => { const left = fresh(page.titles).slice(0, 6); if (t === picked) choose(left[Math.min(six.indexOf(t), left.length - 1)]); mine.set({ ...now }); };   // the next one takes its place
            const posters = () => [...(box.current?.querySelectorAll('.svf-six:not(.svf-leaving) > .svf-like > div > a') || [])];
            S.useSpotlightSwipe({ sectionRef: box, enabled: active && !failed && pages.length > 1, onPrevious: () => turn(-1), onNext: () => turn(1) });
            keys.current = (e) => {
                const side = { ArrowLeft: -1, ArrowRight: 1 }[e.key], on = document.activeElement, all = posters(), i = all.indexOf(on);
                if (e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
                if (side && pages.length > 1 && (on === document.body || (i >= 0 && i === (side > 0 ? all.length - 1 : 0)))) {   // past the end of the row: on to the next page
                    if (!e.repeat) { if (i >= 0) end.current = side > 0 ? 0 : -1; turn(side); }
                } else if (e.key === 'ArrowDown' && (on === document.body || on.closest('.svf-you :is(.svf-actions, .svf-pages)'))) all[Math.max(0, six.indexOf(picked))]?.focus({ preventScroll: true });
                else if (e.key === 'ArrowUp' && i >= 0) box.current.querySelector('.svf-actions [tabindex]')?.focus({ preventScroll: true });   // to the buttons of this one, which are not over it
                else return;
                e.preventDefault(); e.stopPropagation();
            };
            useEffect(() => { if (!active || !page) return; const press = (e) => keys.current(e); addEventListener('keydown', press, true); return () => removeEventListener('keydown', press, true); }, [active, !page]);
            useEffect(() => { if (!pick) return; const press = (e) => { if (e.key === 'Escape') { e.preventDefault(); setPick(null); } }; addEventListener('keydown', press); return () => removeEventListener('keydown', press); }, [pick]);
            useLayoutEffect(() => { if (end.current !== null) posters().at(end.current)?.focus({ preventScroll: true }); end.current = null; }, [page?.id]);
            if (failed) return h(Failed, { again: tryAgain });
            if (now && !page) return h(Nothing, { hint: 'Nothing new for you right now. Like or love a few more.' });
            const row = (id, list, leaving) => h('div', { key: id, id: leaving ? undefined : `svf-you-${at}`, className: cx('svf-six', leaving && 'svf-leaving'), style: { '--way': way.current }, 'aria-hidden': leaving }, list.map((t, i) => h('div', { key: t.id, className: cx('svf-like', t === picked && 'svf-on'), 'data-id': t.id, style: { '--i': i },
                onMouseMove: (e) => { if (!e.movementX && !e.movementY) return; clearTimeout(resting.current); resting.current = setTimeout(() => choose(t), 80); }, onMouseLeave: () => clearTimeout(resting.current), onFocus: () => choose(t), onClick: () => choose(t) }, h(Poster, { t, rated: true, selected: t === picked, refuse, tabIndex: leaving ? -1 : 0 }))));   // picked where the mouse rests, not what it passes on the way to the buttons
            const [, word, name] = (!start && picked?.why?.match(/^Because you (watched|liked|loved) (.+)$/)) || [];
            const line = start ? (can ? 'Like or love something you know to get more like it.' : 'Mark something you have seen to get more like it.') : word ? [`Because you ${word} `, h('b', { key: 1 }, name)] : picked?.why || page?.line;
            return h('div', { ref: box, className: cx('svf-you', picked && 'svf-picked'), onClick: (e) => { if (!e.target.closest('a, [role="button"], [role="tab"], .svf-say')) setPick(null); },
                onWheel: (e) => { if (Math.abs(e.deltaY) <= Math.abs(e.deltaX) || performance.now() - turned.current < 650) return; turned.current = performance.now(); turn(Math.sign(e.deltaY)); } },
            page ? h(Scene, { t: picked || page.loved || six[0] || page.titles[0] }) : null,
            page ? [before && sixes.current[before] && row(before, sixes.current[before], true), row(page.id, six)] : h('div', { className: 'svf-six' }, [0, 1, 2, 3, 4, 5].map((i) => h(Bone, { key: i, className: 'svf-like', style: { '--i': i } }))),
            page && h('div', { className: 'svf-say' },
                h('h1', { key: start || [page.id, word, name || picked?.why].join(), className: 'svf-heart' }, h(Icon, { name: start ? (can ? 'heart' : 'eye') : picked ? MARKS[word] || 'heart' : page.icon }), h('span', {}, line)),
                picked ? h(Name, { key: picked.id, t: picked }) : page.loved ? h(Name, { key: page.id, t: page.loved }) : page.all?.length > 0 && h('div', { key: 'all', className: 'svf-loves' }, page.all.map((t) => h(Button, { key: t.id, role: 'button', title: t.name, 'aria-label': t.name, onClick: () => turn(1, pages.findIndex((p) => p.id === t.id)) }, h('img', { src: t.poster, alt: '', onError: (e) => { e.currentTarget.style.display = 'none'; } })))),
                picked && h(Facts, { key: `${picked.id} facts`, t: picked }), picked?.text && h('p', { key: `${picked.id} text`, className: 'svf-why svf-story' }, picked.text),
                picked && h(Actions, { key: 'do', t: picked, rating: true }, h(Round, { icon: 'close', label: 'Not for me', onClick: () => { verdict(picked, 'no'); refuse(picked); } })),
                !picked && now.few && can && h('div', { key: 'few', className: 'svf-hint' }, 'Like or love a few more, and this gets closer to you.')),
            pages.length > 1 && h(S.Pager, { className: 'svf-pages', id: 'svf-you', labels: pages.map((p) => (p.loved ? `${p.line} ${p.loved.name}` : p.line)), index: at, stopped: true, onSelect: (to) => turn(to > at ? 1 : -1, to), onPrevious: () => turn(-1), onNext: () => turn(1), onTogglePause: () => {} }));
        };


        // ------------------------------------------------------------ three for tonight
        const Pick = ({ t, leaving, part, another, busy }) => {
            const [quality, setQuality] = useState('');
            useEffect(() => { const left = new AbortController(); let here = true; waiting.push({ t, left: left.signal, then: (words) => here && setQuality(words) }); askNames(); return () => { here = false; left.abort(); }; }, [t.id]);
            return h('article', { className: cx('svf-pick', leaving && 'svf-leaving'), 'data-id': t.id },
                h(Button, { className: 'svf-art', href: href(t), title: t.name, tabIndex: -1 }, h(Picture, { t, part })),
                h('div', { className: 'svf-say' }, h(Name, { t }), h(Facts, { t }, quality && h('div', { className: 'svf-quality' }, quality)), t.why && h('p', { className: 'svf-why' }, t.why),
                    h(Actions, { t }, h(Round, { icon: 'rotate', label: 'Another one', disabled: busy, onClick: another }))));
        };
        const Slot = ({ t, ...more }) => {
            const before = useBefore(t, 650);
            return h('div', { className: 'svf-slot' }, before && h(Pick, { key: before.id, t: before, leaving: true, part: more.part }), h(Pick, { key: t.id, t, ...more }));
        };
        const Word = ({ options, value, title, onSelect }) => h(MultiselectMenu, { className: 'svf-word', portal: true, title, value, options: options.map(([v, label]) => ({ value: v, label })), onSelect });
        const Tonight = () => {
            const a = useShared(asked), f = useShared(filters), of = JSON.stringify([a, f]), toast = S.useToast(), line = useRef();
            const ready = evening?.of === of && fresh(evening.list).length === evening.list.length, [picks, setPicks] = useState(ready ? evening.list : null), [trouble, setTrouble] = useState(''), [turn, again] = useTurn(), [busy, setBusy] = useState([]);
            useEffect(() => {
                if (evening?.of === of && fresh(evening.list).length === evening.list.length) return;
                let here = true;
                setTrouble('');
                three([]).then((l) => { if (!here) return; evening = { of, list: l }; setPicks(l); setTrouble(l.length ? '' : 'nothing'); }, () => here && setTrouble('failed'));
                return () => { here = false; };
            }, [of, turn]);
            const another = async (i) => {
                const was = evening, t = picks[i];
                setBusy((b) => [...b, i]);
                try {
                    const next = (await three(was.list.map((p) => p.id))).find((p) => !was.list.includes(p));
                    if (next && evening === was) {
                        await new Promise((done) => { const picture = new Image(); picture.onload = picture.onerror = done; picture.src = next.background || next.poster || ''; setTimeout(done, 1500); });
                        verdict(t, 'another');
                        if (evening?.of === was.of) { evening = { of: was.of, list: evening.list.map((p) => (p === t ? next : p)) }; setPicks(evening.list); }
                    } else if (!next) toast.show({ type: 'info', title: 'There is no other one for that', message: 'Change a word or a filter.', timeout: 4000 });
                } catch (_) { toast.show({ type: 'error', title: 'The film list is not answering', message: 'Try again in a moment.', timeout: 5000 }); }
                setBusy((b) => b.filter((n) => n !== i));
            };
            useLayoutEffect(() => {   // one line, whatever the words
                const fit = () => { const e = line.current; if (!e?.clientWidth) return; e.style.fontSize = ''; const room = e.parentElement.clientWidth / e.scrollWidth; if (room < 1) e.style.fontSize = `calc(var(--sv-words) * ${Math.floor(room * 100) / 100})`; };
                fit();
                const watch = new ResizeObserver(fit);
                watch.observe(line.current.parentElement);
                return () => watch.disconnect();
            }, [a]);
            const set = (key) => (value) => asked.set({ ...a, [key]: value, ...(key === 'mood' && { like: value === 'like' ? a.like : null }) }), called = (options, value) => options.find(([v]) => v === value)[1];
            const like = a.like && ['like', `something like ${a.like.name}`];
            return h('div', { className: 'svf-tonight' },
                h('div', { className: 'svf-sentence' }, h('h1', { ref: line }, 'I have ', h(Word, { options: WHEN, value: a.minutes, title: called(WHEN, a.minutes), onSelect: set('minutes') }), ', I want ',
                    h(Word, { options: like ? [like, ...MOODS] : MOODS, value: like ? 'like' : a.mood, title: like ? like[1] : called(MOODS, a.mood), onSelect: set('mood') }), ', and I’m ', h(Word, { options: WITH, value: a.with, title: called(WITH, a.with), onSelect: set('with') }), '.')),
                trouble === 'failed' ? h(Failed, { again }) : trouble ? h(Nothing, { hint: 'Nothing fits that. Change a word.' }) : h('div', { className: 'svf-three' }, picks ? picks.map((t, i) => h(Slot, { key: i, t, part: Math.min(1, 1.32 / picks.length), another: () => another(i), busy: busy.includes(i) })) : [0, 1, 2].map((i) => h(Bone, { key: i, className: 'svf-pick' }))));
        };

        // ------------------------------------------------------------ zapping
        const Channel = ({ t, first, leaving, live, part }) => {
            const screen = useRef();
            useEffect(() => { if (live) return trailer(screen.current, t, part); }, [live, t.id]);
            return h('div', { className: cx('svf-channel', first && 'svf-first', leaving && 'svf-leaving'), 'data-id': t.id }, h(Picture, { t }), h('div', { ref: screen, className: 'svf-screen' }),
                h('div', { className: 'svf-say' }, h(Name, { t }), h(Facts, { t }, t.genres?.length > 0 && h('div', { className: 'svf-quality' }, t.genres.slice(0, 3).join(', '))), t.why && h('p', { className: 'svf-why' }, t.why), t.text && t.text !== t.why && h('p', { className: 'svf-about' }, t.text)));
        };
        const Zapping = () => {
            const all = useShared(channels), f = useShared(filters), now = all[0], before = useBefore(now, 650), active = S.useRouteActive(), [hidden, setHidden] = useState(document.hidden), [trouble, setTrouble] = useState(''), [turn, again] = useTurn();
            const bar = useRef(), say = useWords(), quiet = useShared(muted), navigate = S.router.useNavigate(), { kept } = useOwn(now || {}), turned = useRef(0), under = useShared(covered), first = useRef(now?.id);
            first.current ??= now?.id;   // it is there when the view opens, the others come up from below
            useEffect(() => { const look = () => setHidden(document.hidden); document.addEventListener('visibilitychange', look); return () => document.removeEventListener('visibilitychange', look); }, []);
            useEffect(() => { const left = fresh(channels.get()); if (left.length !== channels.get().length) channels.set(left); }, [active]);   // one was played
            useEffect(() => {
                if (all.length >= 5 || held) return;
                let here = true;
                const not = [...new Set([...zapped, ...all.map((c) => c.id), ...gone])].slice(-200).join();
                find(`/zap?${params({ count: 10, not })}`).then(({ titles }) => { if (!here) return; const more = fresh(titles).filter((t) => !channels.get().some((c) => c.id === t.id)); if (more.length) channels.set([...channels.get(), ...more]); setTrouble(more.length || channels.get().length ? '' : 'nothing'); }, () => here && setTrouble(channels.get().length ? '' : 'failed'));
                return () => { here = false; };
            }, [all.length < 5 && all, f, turn]);
            const next = (what) => { if (!now) return; verdict(now, what); zapped.push(now.id); channels.set(all.slice(1)); };
            const jump = (t) => { for (const c of all.slice(0, all.indexOf(t))) { verdict(c, 'skip'); zapped.push(c.id); } channels.set(all.slice(all.indexOf(t))); };
            const keys = useRef();
            keys.current = { ArrowDown: () => next('skip'), ArrowRight: () => now && play(now, navigate), ArrowLeft: () => now && keep(now, !kept), Delete: () => next('no'), m: () => muted.set(!muted.get()) };
            useEffect(() => {
                if (!active) return;
                const press = (e) => {
                    const at = document.activeElement, key = keys.current[e.key.length === 1 ? e.key.toLowerCase() : e.key];
                    if (!key || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey || (at !== document.body && (e.key !== 'ArrowDown' || !at.closest('.svf-remote')))) return;   // with something chosen, the arrows walk from there as everywhere
                    e.preventDefault(); e.stopPropagation();
                    if (!e.repeat) key();
                };
                addEventListener('keydown', press, true);
                return () => removeEventListener('keydown', press, true);
            }, [active]);
            const part = useCallback((p) => { if (bar.current) bar.current.style.width = `${Math.min(100, p * 100)}%`; }, []);
            useEffect(() => part(0), [now]);
            if (!now) return trouble === 'failed' ? h(Failed, { again }) : trouble ? h(Nothing, { hint: 'Nothing new to zap to right now.' }) : h('div', { className: 'svf-zap' }, h(Bone, { className: 'svf-channel' }));
            return h('div', { className: 'svf-zap', onWheel: (e) => { if (e.deltaY > 0 && performance.now() - turned.current > 650) { turned.current = performance.now(); next('skip'); } } },
                before && h(Channel, { key: before.id, t: before, leaving: true }), h(Channel, { key: now.id, t: now, first: now.id === first.current, live: active && !hidden && !under, part }),
                all.slice(1, 4).map((t, i) => h('div', { key: t.id, className: cx('svf-next', `svf-next-${i}`) }, h(Poster, { t, rated: true, press: (e) => { e.preventDefault(); jump(t); }, refuse: () => channels.set(all.filter((c) => c !== t)) }))),
                h('div', { className: 'svf-remote' }, h(Actions, { t: now, rating: true }, h(Round, { icon: 'close', label: 'Not for me', onClick: () => next('no') }))),
                h('div', { className: cx(S.pager.pager, 'svf-controls') }, [[quiet ? 'volume-mute' : 'volume-high', say(quiet ? 'PLAYER_UNMUTE' : 'PLAYER_MUTE'), () => muted.set(!quiet)], ['chevron-down', say('BOARD_SPOTLIGHT_NEXT'), () => next('skip')]].map(([icon, label, onClick]) => h(Button, { key: label, className: S.pager.control, role: 'button', 'aria-label': label, onClick }, h(Tooltip, { label, position: 'top' }), h(Icon, { className: S.pager.icon, name: icon })))),
                h('div', { className: 'svf-progress' }, h('i', { ref: bar })));
        };

        // ------------------------------------------------------------ the wall
        const Card = ({ t, place, refuse, hold, leave, children }) => h('div', { className: 'svf-card', role: 'dialog', 'aria-label': t.name, style: place, onMouseEnter: hold, onMouseLeave: leave },
            h('div', { className: 'svf-card-top' }, h(Button, { className: 'svf-art', href: href(t), title: t.name, tabIndex: -1 }, h(Picture, { t })), h(Name, { t })),
            h('div', { className: 'svf-card-text' }, h(Facts, { t }), (t.why || t.text) && h('p', { className: 'svf-why' }, t.why || t.text), h(Actions, { t }, refuse && h(Round, { icon: 'close', label: 'Not for me', onClick: () => { verdict(t, 'no'); refuse(t); } }), children)));
        // The best fit hangs in the middle as high as the room lets it. Beside it are columns that get smaller towards the sides, as many as fill the width, and under it two more. Each next title goes where there is room highest up, so more titles never move the ones that hang.
        const SIDE = [196, 150, 122, 102].map((w) => w / 389), TALL = 1.464, CLEAR = [.92, .84, .78];
        const layout = ({ w, h, rem }, count) => {
            const edge = 1.5 * rem, gap = .875 * rem, best = Math.min((h - 14 * rem) / TALL, .42 * (w - 2 * edge), 46 * rem), room = (w - best) / 2 - edge, top = 1.5 * rem;
            let sides = [], off = Infinity;
            for (let n = 1, sum = 0; n < 12; n++) {
                sum += SIDE[Math.min(n, SIDE.length) - 1];
                const part = (room - n * gap) / sum, wide = Array.from({ length: n }, (_, i) => SIDE[Math.min(i, SIDE.length - 1)] * part), far = Math.abs(Math.log(part / best));
                if (n > 1 && (!(far < off) || wide[n - 1] < (off > .3 ? 5.5 : 6.5) * rem)) break;
                sides = wide; off = far;
            }
            const places = [{ left: (w - best) / 2, top, width: best, clear: 1 }], low = top + best * TALL + 6.75 * rem, half = (best - gap) / 2, columns = [];
            let inner = (w - best) / 2 - gap;
            for (const [i, width] of sides.entries()) {
                inner -= width;
                for (const left of [inner, w - inner - width]) columns.push({ left, width, top: top + i * 1.75 * rem, clear: CLEAR[Math.min(i, CLEAR.length - 1)], order: i * 3 * rem });
                inner -= gap;
            }
            for (const left of [(w - best) / 2, (w + gap) / 2]) columns.push({ left, width: half, top: low, clear: CLEAR[0], order: 0 });
            while (places.length < count) {
                const c = columns.reduce((a, b) => (b.top + b.order < a.top + a.order ? b : a));
                places.push({ left: c.left, top: c.top, width: c.width, clear: c.clear });
                c.top += c.width * TALL + gap;
            }
            return places;
        };
        // Stremio loads a poster only when it can be seen, which is too late for one that is scrolled to.
        const fetched = (list) => Promise.race([Promise.all(list.map((t) => { const picture = new Image(); picture.src = t.poster || ''; return picture.decode().catch(() => {}); })), sleep(1500)]);
        const Wall = () => {
            const parts = useShared(said), f = useShared(filters), of = JSON.stringify([parts.map((p) => p.text), f]), active = S.useRouteActive(), [{ titles, was, from, to, view, move }, hang] = useState(() => ({ titles: hung && fresh(hung.list), was: null, from: 0, to: hung?.top || 0, view: hung?.top || 0, move: 0 })), [trouble, setTrouble] = useState(''), [thinking, setThinking] = useState(null), [again, tryAgain] = useTurn();   // was: what hung there before, until it has faded; from and to: how far down it was scrolled then and is now; view: about where they look, only what is near there exists; move: counts the motions; thinking: about what
            const box = useRef(), input = useRef(), turn = useRef(0), here = useRef(true), timer = useRef(0), [size, setSize] = useState(null), [look, setLook] = useState(null), looking = useRef(0), pointed = useRef(null), growing = useRef(null), line = useRef(), [text, setText] = useState(draft), write = (value) => { draft = value; setText(value); }, setTitles = (change, stay) => { const from = box.current.scrollTop, to = stay ? from : 0; hang((now) => ({ titles: change(now.titles), was: now.titles, from, to, view: to, move: now.move + 1 })); };
            useEffect(() => { here.current = active; return () => { here.current = false; clearTimeout(timer.current); clearTimeout(looking.current); }; }, [active]);
            // A whole sentence goes to the engine as it is. What it understood comes back as parts. The model may need some seconds: until then the engine has what is certain, or nothing, and is asked again.
            const tell = async (more) => {
                const mine = ++turn.current, say = [...said.get().map((p) => p.text), more].filter(Boolean).join(', '), wanted = () => here.current && mine === turn.current && (!more || input.current.value.trim() === more);   // not when they left, or the sentence went on: then it is told again as a whole
                setTrouble('');
                setThinking(null);
                try {
                    for (let shown = false; wanted(); await sleep(1000)) {
                        const answer = await find(`/wall?${params({ say })}`), list = fresh(answer.titles), ready = answer.ready !== false;
                        if (!wanted()) return;
                        setThinking(ready ? null : { more });
                        if (!ready && (shown || !list.length)) continue;
                        const pictures = fetched(list.slice(0, 40)); if (titles) await pictures;   // so that they all move at once
                        if (!wanted()) return;
                        shown = true;
                        setTitles(() => list);
                        setLook(null);
                        if (!ready) continue;
                        hung = { of: JSON.stringify([(answer.parts || []).map((p) => p.text), filters.get()]), list, simple: answer.simple };
                        if (more) write('');
                        said.set(answer.parts || []);
                        return setTrouble(list.length ? '' : 'nothing');
                    }
                } catch (_) { if (wanted()) { setThinking(null); setTrouble('failed'); } }
            };
            const resume = () => { const typed = draft.trim(); if (typed.length > 2) tell(typed); else if (hung?.of !== of) tell(); };
            useEffect(() => { if (active) resume(); }, [active, of, again]);
            const wake = () => find('/wall?say=').catch(() => {});   // nothing said: that gets the model onto the graphics card, where it stays for two minutes
            useEffect(() => { if (active && (hung?.of === of || said.get().length || draft.trim().length > 2)) wake(); }, [active]);   // otherwise resume() has asked just this
            const type = (e) => { const value = e.target.value; if (value && !draft) wake(); write(value); clearTimeout(timer.current); if (value.trim().length > 2) timer.current = setTimeout(() => tell(value.trim()), 2000); else if (!value.trim()) resume(); };
            const send = () => { clearTimeout(timer.current); if (text.trim()) tell(text.trim()); };
            useLayoutEffect(() => {
                const measure = () => { const e = box.current; if (e?.clientWidth) setSize({ w: e.clientWidth, h: e.clientHeight, rem: parseFloat(getComputedStyle(document.documentElement).fontSize) }); };
                measure();
                const watch = new ResizeObserver(measure);
                watch.observe(box.current);
                return () => watch.disconnect();
            }, []);
            useLayoutEffect(() => { const e = line.current; if (!e?.clientWidth) return; e.style.fontSize = ''; if (e.scrollWidth > e.clientWidth) e.style.fontSize = `max(1rem, calc(var(--sv-words) * ${Math.floor(e.clientWidth / e.scrollWidth * 100) / 100}))`; }, [parts, size, text]);
            useEffect(() => { input.current?.focus({ preventScroll: true }); }, []);
            useEffect(() => { if (!look) return; const key = (e) => { if (e.key === 'Escape') { e.preventDefault(); setLook(null); } }; addEventListener('keydown', key); return () => removeEventListener('keydown', key); }, [look]);
            const others = (list, t) => list.filter((x) => x.id !== t.id), refuse = useCallback((t) => { setLook(null); setTitles((list) => others(list, t), true); if (hung) hung.list = others(hung.list, t); }, []), soon = (t, ms) => { pointed.current = t; clearTimeout(looking.current); looking.current = setTimeout(() => setLook(t), ms); };
            const placed = (list, y) => layout(size, list.length).slice(0, list.length).map((p, i) => [list[i], p, i]).filter(([, p]) => p.top < y + 2.5 * size.h && p.top + p.width * TALL > y - 1.5 * size.h), list = titles || Array(40).fill(null);
            const places = size && layout(size, list.length), tiles = size && placed(list, view), best = titles?.[0], fading = size && titles && was ? placed(was, from).filter(([t]) => !tiles.some(([x]) => x.id === t.id)) : [], end = size && Math.max(...places.map((p) => p.top + p.width * TALL)) + 11 * size.rem;   // 11rem: what hangs last can be scrolled out of the fade at the bottom
            useLayoutEffect(() => {   // all in one motion: what stays glides to its new place, what is new comes in, the rest fades
                if (!titles || !size) return;
                box.current.scrollTop = to;
                const settle = (ms) => { const timer = setTimeout(() => { for (const e of box.current.querySelectorAll('.svf-tile:not(.svf-fading)')) for (const last of e.getAnimations()) last.cancel(); hang((now) => ({ ...now, was: [] })); }, ms); return () => clearTimeout(timer); };   // scrolled to while it faded at its old place: it would stay unseen
                if (!was) return settle(1000);   // the first ones come in by themselves
                const old = new Map(placed(was, from).map(([t, p]) => [t.id, p])), now = new Map(tiles.map(([t, p]) => [t.id, p])), timing = { duration: lasting(900), easing: 'cubic-bezier(.45, 0, .2, 1)' };
                const all = [...box.current.querySelectorAll('.svf-tile[data-id]')].map((e) => { const { opacity, transform } = getComputedStyle(e), m = new DOMMatrix(transform); m.f += to - from; return { e, opacity, transform: m.toString(), m }; });   // where each is right now, which may be in the middle of the last motion
                for (const { e, opacity, transform, m } of all) {
                    const a = old.get(e.dataset.id), b = now.get(e.dataset.id);
                    for (const last of e.getAnimations()) last.cancel();
                    if (!b) e.animate([{ opacity, transform }, { opacity: 0, transform, offset: .45 }, { opacity: 0, transform }], { ...timing, fill: 'forwards' });
                    else if (!a) e.animate([{ opacity: .004 }, { opacity: .004, offset: .4 }, { opacity: b.clear }], timing);   // not quite 0: so they are drawn before they are seen, and do not hold up the motion
                    else e.animate([{ opacity, transform: `translate(${a.left + m.e - b.left}px, ${a.top + m.f - b.top}px) scale(${a.width * m.a / b.width})` }, { opacity: b.clear, transform: 'none' }], timing);
                }
                return settle(timing.duration);
            }, [move, !size]);
            // The next ones come long before the end is reached. When there are no more, the wall simply ends.
            const grow = async () => {
                const wall = hung, mine = turn.current;
                if (growing.current === wall) return;
                growing.current = wall;
                const answer = await find(`/wall?${params({ say: said.get().map((p) => p.text).join(', '), more: wall.list.map((t) => t.id).join() })}`).catch(() => null);   // it failed: asked again when they scroll on
                if (growing.current === wall) growing.current = null;
                if (!answer || hung !== wall || mine !== turn.current || !here.current) return;
                const more = fresh(answer.titles).filter((t) => !wall.list.some((x) => x.id === t.id));
                fetched(more);
                wall.end = !more.length;
                wall.list = [...wall.list, ...more];
                hang((now) => ({ ...now, titles: [...now.titles, ...more] }));
            };
            useEffect(() => { if (active && size && titles?.length && !was?.length && !thinking && !trouble && hung?.of === of && hung.list[0] === titles[0] && !hung.end && end - view < 3.5 * size.h) grow(); }, [active, size, titles, was, view, thinking, trouble, of]);
            const scrolled = () => {
                const y = box.current.scrollTop, step = size.h / 2, next = Math.round(y / step) * step;
                if (hung) hung.top = y;
                soon(null);   // a card opens for the mouse, not for what passes under it
                setLook(null);
                if (Math.abs(next - view) >= step / 2) hang((now) => ({ ...now, view: next }));
            };
            const by = (top) => box.current.scrollBy({ top, behavior: lasting(1) ? 'smooth' : 'auto' });
            const over = (e) => e.currentTarget.contains(e.target) && !box.current.contains(e.target);   // over a card or the sentence, or in it. On the posters the browser scrolls by itself
            const wheel = (e) => { if (!e.ctrlKey && e.deltaY && over(e)) { setLook(null); by(e.deltaY * (e.deltaMode ? 40 : 1)); } };
            const press = (e) => { const far = { ArrowDown: .25, ArrowUp: -.25, PageDown: .8, PageUp: -.8 }[e.key]; if (far && over(e)) { e.preventDefault(); by(far * size.h); } };
            const shown = look && tiles?.find(([t]) => t === look), spot = shown && shown[1], wide = size && Math.min(27.5 * size.rem, size.w - 3 * size.rem);
            const lost = parts.find((p) => p.ok === false)?.text, thinks = thinking && (!thinking.more || thinking.more === text.trim()), simple = hung?.of === of && hung.simple;
            const hint = thinks ? 'Let me think …' : simple ? `The AI can’t answer right now, so this is a simpler search.${lost ? ` I don’t know “${lost}”.` : ''}` : lost ? `I don’t know what “${lost}” means. Try another word.` : parts.some((p) => p.loosened) && best ? 'Nothing fits exactly. These come closest.' : '';
            return h('div', { className: cx('svf-wall', look && 'svf-looking'), onWheel: wheel, onKeyDown: press, onClick: (e) => { if (!e.target.closest('a, [role="button"], .svf-card')) { setLook(null); input.current.focus({ preventScroll: true }); } } },
                h('div', { ref: box, className: cx('svf-posters', !was && 'svf-hanging'), onScroll: scrolled }, tiles && trouble !== 'failed' && trouble !== 'nothing' && [...tiles.map(([t, { clear, ...place }, i]) => (t
                    ? h('div', { key: t.id, className: cx('svf-tile', !i && 'svf-best'), 'data-id': t.id, style: { ...place, '--clear': clear, zIndex: i ? 1 : 2, animationDelay: `${Math.min(i * 12, 360)}ms` }, onMouseMove: () => pointed.current !== t && soon(t, look ? 80 : 350), onMouseLeave: () => soon(null, 250) }, h(Poster, { t, refuse, large: !i, rated: true, tabIndex: 0 }))
                    : h(Bone, { key: i, className: 'svf-tile', style: { ...place, height: place.width * TALL, '--clear': clear } }))),
                    ...fading.map(([t, { clear, ...place }]) => h('div', { key: t.id, className: 'svf-tile svf-fading', 'data-id': t.id, style: { ...place, '--clear': clear } }, h(Poster, { t, rated: true, tabIndex: -1 }))), h('div', { key: 'end', style: { height: end } })],
                    best && !trouble && size && h('div', { key: best.id, className: 'svf-best-text', style: { left: places[0].left, width: places[0].width, top: places[0].top + places[0].width * TALL + 1.25 * size.rem } }, h('p', {}, best.why), h('div', { className: 'svf-hint' }, [best.name, best.year, best.minutes && `${best.minutes} min`].filter(Boolean).join(' · ')))),
                shown && h(Card, { key: look.id, t: look, refuse, hold: () => clearTimeout(looking.current), leave: () => soon(null, 250), place: { width: wide, left: Math.max(1.5 * size.rem, Math.min(spot.left + spot.width / 2 - wide / 2, size.w - wide - 1.5 * size.rem)), top: Math.max(0, Math.min(spot.top - box.current.scrollTop, size.h - 31 * size.rem)) } }),
                trouble === 'failed' ? h(Failed, { again: tryAgain }) : trouble && h(Nothing, { hint: 'Nothing fits all of that. Take a part away.' }),
                h('div', { className: 'svf-line' }, h('div', { className: cx('svf-hint', thinks && 'svf-thinking'), role: 'status' }, hint), h('div', { ref: line, className: 'svf-told' },
                    parts.map((p, i) => h(Button, { key: p.text + i, className: cx('svf-part', p.ok === false && 'svf-lost', p.loosened && 'svf-loose'), role: 'button', 'data-gamepad-skip': view ? '' : undefined, 'aria-label': `Take away: ${p.text}`, onClick: () => { said.set(parts.filter((x) => x !== p)); input.current.focus({ preventScroll: true }); } }, h('span', {}, p.text), h(Icon, { name: 'close' }))),
                    h('input', { ref: input, type: 'text', value: text, onChange: type, maxLength: 300, spellCheck: false, autoComplete: 'off', 'aria-label': 'Say what you want', placeholder: parts.length ? 'and …' : 'Something that makes me think, but not too sad',
                        onKeyDown: (e) => { if (e.key === 'Enter') { e.preventDefault(); send(); } else if (e.key === 'Backspace' && !text && parts.length) { e.preventDefault(); said.set(parts.slice(0, -1)); } } }))));
        };

        // ------------------------------------------------------------ the star map: page-map.js puts the titles in their places
        const StarMap = () => {
            const box = useRef(), map = useRef(null), f = useShared(filters), start = useShared(middle), [card, setCard] = useState(null), [posters, setPosters] = useState([]), [trouble, setTrouble] = useState(''), first = useRef(true);
            useEffect(() => {
                map.current = engine().map(box.current, { start, ask: (path) => find(`${path}&${params()}`), trouble: setTrouble,
                    card: (at, t, again) => S.dom.flushSync(() => setCard(t && { at, t, again })), posters: setPosters });
                return () => map.current();
            }, []);
            useEffect(() => { if (first.current) first.current = false; else map.current.again(); }, [f]);
            useEffect(() => { map.current.start(start); }, [start]);
            return h('div', { className: 'sv-map-place' }, h('div', { ref: box, className: 'sv-map-box' }), posters.map(({ at, t }) => S.dom.createPortal(h(Poster, { t, rated: true, press: (e) => e.preventDefault(), refuse: (x) => map.current.drop(x.id) }), at, t.id)),
                card && S.dom.createPortal(h(Card, { t: card.t, refuse: card.again && ((t) => map.current.drop(t.id)) }, card.again && h(Round, { icon: 'dot-arrow', label: 'Start from here', onClick: card.again })), card.at),
                trouble === 'failed' ? h(Failed, { again: () => map.current.again() }) : trouble === 'loading' ? h(Bone, { className: 'svf-middle' }) : trouble && h(Nothing, { hint: 'Nothing is near to this one.' }));
        };

        // ------------------------------------------------------------ the row above them
        const VIEWS = [['you', 'For you', ForYou], ['tonight', 'Tonight', Tonight], ['zap', 'Zapping', Zapping], ['wall', 'The wall', Wall], ['map', 'Star map', StarMap], ['browse', 'Browse']], CHOICES = VIEWS.map(([value, label]) => ({ value, label }));
        const bold = (name, query) => { const i = name.toLowerCase().indexOf(query.toLowerCase()); return i < 0 || !query ? name : [name.slice(0, i), h('mark', { key: 1, className: S.bar.match }, name.slice(i, i + query.length)), name.slice(i + query.length)]; };
        const Search = S.withCoreSuspender(({ view }) => {   // Stremio's search field and its list, for a title to start from
            const [text, setText] = useState(''), [found, setFound] = useState(null), [open, setOpen] = useState(false), box = useRef(), input = useRef(), say = useWords(), history = S.useSearchHistory(), query = text.trim();
            useEffect(() => {
                if (!query) return setFound(null);
                let here = true;
                const timer = setTimeout(() => find(`/search?q=${encodeURIComponent(query)}`).then(({ titles }) => here && setFound(titles), () => here && setFound([])), 200);
                return () => { here = false; clearTimeout(timer); };
            }, [query]);
            useEffect(() => { if (!open) return; const press = (e) => { if (!box.current.contains(e.target)) setOpen(false); }; document.addEventListener('mousedown', press); return () => document.removeEventListener('mousedown', press); }, [open]);
            const pick = (t) => { setText(''); setOpen(false); document.activeElement?.blur(); START[view](t); };
            const rows = query ? found : null, past = !query && history.items?.length > 0;
            return h('div', { ref: box, className: cx('svf-search', open && 'svf-open'), onKeyDown: (e) => { if (e.key === 'Escape') { e.stopPropagation(); setText(''); setOpen(false); document.activeElement?.blur(); } } }, h(Icon, { name: 'search' }),
                h(S.TextInput, { ref: input, type: 'text', value: text, placeholder: 'Start from a title', 'aria-label': 'Start from a title', onChange: (e) => { setText(e.currentTarget.value); setOpen(true); }, onFocus: () => setOpen(true), onClick: () => setOpen(true), onSubmit: () => rows?.[0] && pick(rows[0]) }),
                text && h(Button, { className: 'svf-small', role: 'button', 'aria-label': say('CLEAR'), onClick: () => { setText(''); input.current.focus(); } }, h(Icon, { name: 'close' })),
                open && (rows || past) && h('div', { className: S.bar['search-dropdown'] }, h('div', { className: S.bar['search-dropdown-section'] },
                    past ? [h('div', { key: 1, className: S.bar['search-dropdown-header'] }, h('span', { className: S.bar['search-dropdown-title'] }, say('STREMIO_TV_SEARCH_HISTORY_TITLE')), h(Button, { className: S.bar['search-dropdown-clear'], onClick: history.clear }, say('CLEAR_HISTORY'))),
                        h('div', { key: 2, className: S.bar['search-history'] }, history.items.slice(0, 8).map(({ query: q }) => h(Button, { key: q, className: S.bar['search-history-chip'], onClick: () => { setText(q); input.current.focus(); } }, q)))]
                        : rows.length ? rows.map((t) => h(Button, { key: t.id, className: S.bar['search-dropdown-item'], onClick: () => pick(t) }, h(Icon, { className: S.bar['search-dropdown-item-icon'], name: t.anime ? 'anime' : t.type === 'series' ? 'series' : 'movies' }), h('span', { className: S.bar['search-dropdown-item-label'] }, bold(t.name, query)), h('span', { className: 'svf-year' }, t.year)))
                            : h('div', { className: 'svf-none' }, say('SEARCH_NO_RESULTS')))));
        }, () => h('div', { className: 'svf-search' }));

        // ------------------------------------------------------------ the filters: one control, the rest in Stremio's side panel
        const Pill = ({ label, on, no, onClick }) => h(Button, { className: cx(S.links.pill, 'svf-pill', on && 'svf-on', no && 'svf-no'), role: 'button', 'aria-pressed': on || no || false, activateOnSpace: true, onClick }, label);
        const Group = ({ label, hint, children }) => h('section', {}, h('div', { className: 'svf-group' }, h('div', { className: S.links.label }, label), hint && h('div', { className: 'svf-hint' }, hint)), children);
        const USUAL = 'Action,Adventure,Animation,Biography,Comedy,Crime,Documentary,Drama,Family,Fantasy,History,Horror,Mystery,Romance,Sci-Fi,Sport,Thriller,War,Western'.split(',');   // those in Stremio's own menu
        const Panel = ({ close }) => {
            const say = useWords(), [f, setF] = useState(filters.get()), [all, setAll] = useState(null), [left, setLeft] = useState(null), [best, setBest] = useState(null), [rare, setRare] = useState(false), latest = useRef(f), box = useRef();
            latest.current = f;
            const done = () => { const next = latest.current; if (JSON.stringify(next) !== JSON.stringify(filters.get())) filters.set(next); close(); };
            const set = (change) => setF((now) => without({ ...now, ...change }, Object.keys(change).filter((k) => !change[k])));
            const turn = (key, value) => { const now = list(f[key]), no = `-${value}`; set({ [key]: (now.includes(value) ? [...now.filter((v) => v !== value), ...(key === 'genre' ? [no] : [])] : now.includes(no) ? now.filter((v) => v !== no) : [...now, value]).join() }); };   // a genre: wanted, not wanted, all the same
            useEffect(() => {
                let here = true;
                const timer = setTimeout(async () => {
                    try {
                        const answer = await find(`/filters?${new URLSearchParams(f)}`);
                        if (!here) return;
                        spoken.set(Object.fromEntries((answer.languages || []).map((l) => [l.id, l.name])));
                        setAll(answer);
                        setLeft(answer.count ?? null);
                        const cost = answer.count === 0 ? await costly(f).catch(() => null) : null;
                        if (here) setBest(cost);
                    } catch (_) { if (here) setLeft(null); }
                }, all ? 120 : 0);
                return () => { here = false; clearTimeout(timer); };
            }, [f]);
            const years = all ? Array.from({ length: all.years[1] - all.years[0] + 1 }, (_, i) => String(all.years[1] - i)) : [], any = (label, values) => [{ value: '', label }, ...values];
            const genres = all?.genres || [], near = genres.filter((g) => rare || USUAL.includes(g) || list(f.genre).some((x) => x === g || x === `-${g}`));
            const One = ({ value, options, label, onSelect }) => h(SegmentedControl, { stretch: true, ariaLabel: label, value: value || '', options: [['', 'Any'], ...options].map(([v, l]) => ({ value: v, label: l })), onSelect });
            return h(S.SidePanel, { title: 'Filters', onCloseRequest: done }, h('div', { ref: box, className: 'svf-choose' },
                h('div', { className: cx(S.links.links, 'svf-groups') },
                    h(Group, { label: ['Rating on', h(Icon, { key: 1, name: 'imdb', className: 'svf-imdb' })] }, h(One, { label: say('IMDB_RATING'), value: f.rating, options: ['6', '7', '7.5', '8', '8.5', '9'].map((r) => [r, `${r}+`]), onSelect: (rating) => set({ rating }) })),
                    h(Group, { label: 'Kind' }, h('div', { className: S.links.pills }, Object.entries(KINDS).map(([k, label]) => h(Pill, { key: k, label, on: list(f.kind).includes(k), onClick: () => turn('kind', k) })))),
                    genres.length > 0 && h(Group, { label: say('LINKS_GENRES'), hint: 'Press twice for “not this one”' }, h('div', { className: S.links.pills }, near.map((g) => h(Pill, { key: g, label: g, on: list(f.genre).includes(g), no: list(f.genre).includes(`-${g}`), onClick: () => turn('genre', g) })), near.length < genres.length && h(Pill, { label: 'More …', onClick: () => setRare(true) }))),
                    h(Group, { label: 'Years' }, h('div', { className: 'svf-pair' }, h(MultiselectMenu, { className: 'svf-select', portal: true, title: f.from ? `From ${f.from}` : 'From any year', value: f.from || '', options: any('Any year', years.filter((y) => !f.to || y <= f.to).map((y) => ({ value: y, label: y }))), onSelect: (from) => set({ from }) }),
                        h(MultiselectMenu, { className: 'svf-select', portal: true, title: f.to ? `To ${f.to}` : 'To this year', value: f.to || '', options: any('Any year', years.filter((y) => !f.from || y >= f.from).map((y) => ({ value: y, label: y }))), onSelect: (to) => set({ to }) }))),
                    h(Group, { label: 'Length in minutes' }, h(One, { label: 'Length in minutes', value: f.length, options: Object.entries(LENGTHS), onSelect: (length) => set({ length }) })),
                    all?.languages?.length > 0 && h(Group, { label: 'Original language' }, h('div', { className: S.links.pills }, list(f.lang).map((l) => h(Pill, { key: l, label: spoken.get()[l] || l, on: true, onClick: () => turn('lang', l) })),
                        h(MultiselectMenu, { className: 'svf-select', portal: true, title: f.lang ? 'Another one' : 'Any language', value: null, options: all.languages.filter((l) => !list(f.lang).includes(l.id)).map((l) => ({ value: l.id, label: l.name })), onSelect: (l) => turn('lang', l) }))),
                    h('section', {}, h(S.Toggle, { className: 'svf-toggle', checked: f.seen === 'yes', onClick: () => set({ seen: f.seen ? '' : 'yes' }) }, h('div', {}, 'Also what I have seen')))),
                h('div', { className: cx(S.sheet.footer, 'svf-end') }, left === 0 && h('div', { className: 'svf-hint', role: 'status' }, 'Nothing fits all of this. ', best && h(Button, { className: 'svf-offer', role: 'button', onClick: () => setF(without(f, best.keys)) }, `Take away “${best.words}”`)),
                    h('div', { className: 'svf-pair' }, Object.keys(f).length > 0 && h(Button, { className: 'svf-clear', role: 'button', onClick: () => setF({}) }, 'Clear all'), h(Button, { className: cx(S.sheet.done, 'svf-done'), role: 'button', onClick: () => box.current.closest('[role="dialog"]').querySelector('[class*="close"]').click() }, left ? `Show ${left.toLocaleString('en')} ${left === 1 ? 'title' : 'titles'}` : say('DONE'))))));
        };
        const Filters = () => {
            const f = useShared(filters), names = useShared(spoken), words = inWords(f).map(([, w]) => w), [open, setOpen] = useState(false);
            useEffect(() => { if (f.lang && !Object.keys(names).length) find('/filters').then((a) => spoken.set(Object.fromEntries(a.languages.map((l) => [l.id, l.name]))), () => {}); }, [f.lang]);   // chosen on another day: what it is called
            return h('div', { className: cx('svf-filter', words.length && 'svf-on') }, h(Button, { className: 'svf-filter-open', role: 'button', 'aria-haspopup': 'dialog', 'aria-expanded': open, title: words.length ? words.join(', ') : undefined, onClick: () => setOpen(true) }, h(Icon, { name: 'filters' }), h('span', {}, words.length ? words.join(' · ') : 'Filters')),
                words.length > 0 && h(Button, { className: 'svf-small', role: 'button', 'aria-label': 'Clear filters', onClick: () => filters.set({}) }, h(Tooltip, { label: 'Clear filters', position: 'bottom' }), h(Icon, { name: 'close' })), open && h(Panel, { close: () => setOpen(false) }));
        };
        let lit = null;   // the choice that was marked last: the mark glides on from there
        const Row = ({ view, go, width }) => {
            const [at, setAt] = useState(lit || view), choices = useRef();
            useEffect(() => { lit = view; setAt(view); }, [view]);
            useLayoutEffect(() => { if (!width) return; const watch = new ResizeObserver(([e]) => width(e.target.offsetWidth)); watch.observe(choices.current); return () => watch.disconnect(); }, []);
            return h('div', { className: 'svf-row' }, h('div', { ref: choices, className: 'svf-views' }, h(SegmentedControl, { size: 'large', ariaLabel: 'Ways to discover', options: CHOICES, value: at, onSelect: go })), view !== 'browse' && h('div', { className: 'svf-tools' }, view !== 'you' && h(Search, { key: view, view }), h(Filters)));
        };

        // ------------------------------------------------------------ the place itself
        const Browse = ({ stremio, go }) => {   // Stremio's own page as it is, with our choices before its own
            const box = useRef(), [inside, setInside] = useState(null), [wide, setWide] = useState(0);
            useEffect(() => {
                const look = () => {   // where its page is now, and whether its choices have room beside ours
                    const e = box.current.querySelector('[class*="nav-content-container"]'), own = e?.querySelector('[class*="selectable-inputs-container"]');
                    setInside(e);
                    box.current.classList.toggle('svf-tight', !!own && own.clientWidth - wide < 33 * parseFloat(getComputedStyle(document.documentElement).fontSize));
                };
                look();
                const watch = new MutationObserver(look), sized = new ResizeObserver(look);
                watch.observe(box.current, { childList: true, subtree: true });
                sized.observe(box.current);
                return () => { watch.disconnect(); sized.disconnect(); };
            }, [wide]);
            const row = h(Row, { view: 'browse', go, width: setWide });
            return h('div', { ref: box, className: 'svf-browse', style: { '--sv-choices': `${wide}px` } }, stremio, inside ? S.dom.createPortal(row, inside) : row);
        };
        const View = ({ of: Part }) => {
            const far = useShared(progress);   // how far the engine is with its first list
            useEffect(readLibrary, []);
            return far ? h(Message, { className: 'svf-message', label: far }) : h(Part);
        };
        const LAST = 'stremioVideoDiscover';
        let browsed = null;   // the catalogue that was open last
        const Discover = ({ stremio }) => {
            const on = useShared(working), { transportUrl } = S.router.useParams(), place = S.router.useLocation(), navigate = S.router.useNavigate(), named = new URLSearchParams(place.search).get('view');
            const known = (v) => VIEWS.some(([id]) => id === v) && v, view = transportUrl ? 'browse' : known(named) || known(localStorage.getItem(LAST)) || 'tonight';   // a certain catalogue is always Stremio's own page
            useEffect(() => { if (transportUrl) browsed = place.pathname + place.search; }, [place]);
            const go = (to) => { localStorage.setItem(LAST, to); navigate(to === 'browse' && browsed ? browsed : `/discover?view=${to}`, { replace: !transportUrl && !(to === 'browse' && browsed) }); };
            if (!on) return stremio;
            if (view === 'browse') return h(Browse, { stremio, go });
            return h(S.MainNavBars, { route: 'discover', className: cx('svf-find', `svf-find-${view}`) }, h(View, { key: view, of: VIEWS.find(([id]) => id === view)[2] }), h(Row, { view, go }));
        };
        // Should something of ours break, Stremio's own page is there instead.
        return class extends React.Component {
            constructor(props) { super(props); this.state = { broken: false }; }
            static getDerivedStateFromError() { return { broken: true }; }
            componentDidCatch(e) { console.warn('Stremio Video: Discover', e); }
            render() { return this.state.broken ? this.props.stremio : h(Discover, this.props); }
        };
    };

    const style = sv.h('style', {}, `
.svf-find, .svf-browse { --sv-top: calc(var(--horizontal-nav-bar-size) + var(--safe-area-inset-top, 0px)); --sv-left: var(--vertical-nav-bar-size); --sv-body: calc(var(--sv-top) + 6rem); --sv-back: var(--background-color-primary); --sv-ease: cubic-bezier(.2, .7, .2, 1); color: var(--foreground-color-primary); }
html[data-nav-style="minimalistic"] :is(.svf-find, .svf-browse) { --sv-top: 5.25rem; --sv-left: 0px; }
.svf-find, .svf-choose { --sv-second: color-mix(in srgb, var(--foreground-color-primary) 64%, transparent); --sv-third: color-mix(in srgb, var(--foreground-color-primary) 46%, transparent); --sv-over: color-mix(in srgb, var(--foreground-color-primary) 10%, transparent); }
.svf-find > [class*="nav-content-container"] { inset: 0 !important; padding: 0 !important; } .svf-browse { position: absolute; inset: 0; }
:where(.svf-find, .svf-browse, .svf-choose) :where([class*="svf-"], section, p, h1, span) { overflow: visible; }   /* Stremio clips every element */
.svf-row { position: absolute; z-index: 61; top: calc(var(--sv-top) + 1.5rem); left: calc(var(--sv-left) + 1.5rem); right: 1.5rem; display: flex; align-items: center; justify-content: space-between; gap: 1.5rem; pointer-events: none; } .svf-views, .svf-tools { pointer-events: auto; } .svf-views { flex: 0 1 auto; min-width: 0; } .svf-tools { flex: 0 1 auto; min-width: 0; display: flex; align-items: center; gap: .75rem; }
.svf-views > *, .svf-search, .svf-filter { backdrop-filter: blur(12px) saturate(1.2); }
.svf-browse .svf-row { right: auto; } .svf-browse [class*="nav-content-container"] > .svf-row { top: 1.5rem; left: 1.5rem; } html[data-nav-style="minimalistic"] .svf-browse [class*="nav-content-container"] > .svf-row { top: 6.75rem; }
.svf-browse [class*="selectable-inputs-container"] { padding-left: calc(3rem + var(--sv-choices, 0px)) !important; } .svf-browse.svf-tight [class*="selectable-inputs-container"] { padding-left: 1.5rem !important; padding-top: 5.5rem !important; }
.svf-search { position: relative; flex: none; display: flex; align-items: center; width: 15.5rem; height: 3rem; border-radius: 999px; background-color: var(--surface-background-color); transition: width .32s cubic-bezier(.33, 1, .68, 1); } .svf-search.svf-open { width: 26rem; z-index: 2; } .svf-search > svg { flex: none; width: 1.25rem; height: 1.25rem; margin-left: 1.25rem; opacity: .6; }
.svf-search input { flex: 1; min-width: 0; height: 100%; padding: 0 .75rem; font-weight: 500; color: var(--foreground-color-primary); } .svf-search input::placeholder { color: var(--foreground-color-primary); opacity: .6; }
.svf-year { flex: none; font-size: .875rem; font-weight: 500; color: var(--sv-third); font-variant-numeric: tabular-nums; } .svf-none { padding: .75rem 1rem; font-size: .9375rem; color: var(--sv-second); }
.svf-small { position: relative; flex: none; display: flex; align-items: center; justify-content: center; width: 2.5rem; height: 2.5rem; margin-right: .25rem; border-radius: 999px; color: var(--sv-second); transition: color .15s var(--sv-ease), background-color .15s var(--sv-ease); } .svf-small:hover { color: var(--foreground-color-primary); background-color: var(--surface-background-color); } .svf-small svg { width: 1.125rem; height: 1.125rem; }
.svf-filter { flex: 0 1 auto; min-width: 0; display: flex; align-items: center; max-width: 30rem; height: 3rem; border-radius: 999px; background-color: var(--surface-background-color); } .svf-filter-open { display: flex; align-items: center; gap: .75rem; min-width: 0; height: 100%; padding: 0 1.5rem 0 1.25rem; border-radius: 999px; } .svf-filter-open:hover { background-color: var(--sv-over); }
.svf-filter-open svg { flex: none; width: 1.25rem; height: 1.25rem; opacity: .9; } .svf-filter-open span { font-size: inherit; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; } .svf-filter.svf-on .svf-filter-open { padding-right: .75rem; } .svf-filter.svf-on .svf-filter-open svg { color: var(--accent-background-color); opacity: 1; }

.svf-picture { display: block; width: 100%; height: 100%; object-fit: cover; opacity: 0; transition: opacity .45s ease, transform .1s ease-out; } .svf-picture.svf-seen { opacity: 1; }
.svf-find .svf-art { position: absolute; inset: 0; overflow: hidden; border-radius: inherit; } .svf-art::after { content: ''; position: absolute; inset: 0; background: linear-gradient(transparent 36%, color-mix(in srgb, var(--sv-back) 52%, transparent) 58%, color-mix(in srgb, var(--sv-back) 88%, transparent) 76%, var(--sv-back)); }
.svf-say { position: absolute; z-index: 1; display: flex; flex-direction: column; align-items: flex-start; gap: 1rem; pointer-events: none; } .svf-say > * { flex: none; max-width: 100%; pointer-events: auto; } .svf-say > p { pointer-events: none; }
.svf-name { display: flex; align-items: flex-end; max-width: 100%; } .svf-name > * { --logo-height: min(7rem, calc(24rem / var(--logo-ratio)), calc(12.5rem * var(--logo-root))) !important; filter: drop-shadow(0 2px 14px rgba(0, 0, 0, .4)); } .svf-name.svf-black img { filter: invert(1) hue-rotate(180deg); }
.svf-find .svf-facts { --imdb-gap: .625rem; --imdb-height: 2rem; --imdb-size: 3.5rem; --imdb-margin: -1rem -.3rem; justify-content: flex-start; gap: .25rem 2rem; padding: 0; font-size: 1rem; } .svf-facts > * { font-size: inherit !important; } .svf-facts > .svf-quality { font-size: 1rem !important; } .svf-quality { flex: none; font-size: 1rem; font-weight: 500; color: color-mix(in srgb, var(--foreground-color-primary) 80%, transparent); animation: svf-fade .45s both; }
.svf-why { font-size: 1.125rem; line-height: 1.5; font-weight: 500; color: color-mix(in srgb, var(--foreground-color-primary) 80%, transparent); } .svf-find .svf-actions { flex-wrap: nowrap; margin-top: .25rem; }
.svf-hint { font-size: .9375rem; line-height: 1.5; font-weight: 500; color: var(--sv-second); } .svf-message.svf-message { position: absolute; z-index: 3; inset: var(--sv-body) 0 0 var(--sv-left); gap: 1.25rem; } .svf-message > div:nth-child(2) { font-size: 1.125rem; }
.svf-find .svf-bone { overflow: hidden; background-color: var(--color-placeholder-background); } .svf-bone::after { content: ''; position: absolute; inset: 0; background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--foreground-color-primary) 6%, transparent), transparent); transform: translateX(-100%); animation: svf-shimmer 1.6s infinite; } @keyframes svf-shimmer { to { transform: translateX(100%); } }   /* as Stremio's banner while it loads */
@keyframes svf-fade { from { opacity: 0; } } @keyframes svf-come { from { opacity: 0; transform: translateY(.75rem); } } @keyframes svf-go { to { opacity: 0; } }

.svf-find .svf-you { position: absolute; inset: 0; overflow: hidden; --you-room: calc(100vw - var(--sv-left) - 4rem); --you-h: min(calc((var(--you-room) - 7.5rem) * .244), 42vh, calc(100vh - 28.5rem)); --you-w: calc(var(--you-h) / 1.464); --you-gap: min(calc((var(--you-room) - 6 * var(--you-w)) / 5), 4rem); --you-low: 2rem; --you-up: calc(var(--you-h) + 2.25 * var(--you-low)); --you-rem: max(1rem, min(.74vw, 1.32vh)); }   /* 28.5rem: the tabs, and the text with its buttons. --you-rem: in a big window the logo grows with the posters */
.svf-glow, .svf-veil { position: absolute; inset: 0; } .svf-glow { opacity: .34; } .svf-scene canvas { filter: brightness(.7); } :is(.svf-glow, .svf-scene) > * { position: absolute; left: 0; top: 0; width: 100%; height: 100%; object-fit: cover; }
.svf-find .svf-scene { position: absolute; top: 0; right: 0; width: 74vw; height: max(41.625vw, calc(100vh - var(--you-h) - 2rem)); overflow: hidden; mask-image: linear-gradient(90deg, transparent, rgba(0, 0, 0, .06) 8%, rgba(0, 0, 0, .25) 19%, rgba(0, 0, 0, .75) 37%, rgba(0, 0, 0, .94) 46%, #000 54%), linear-gradient(#000 52%, transparent 96%); mask-composite: intersect; } .svf-scene > * { object-position: 50% 22%; animation: svf-near 14s cubic-bezier(.2, .6, .3, 1) both; } @keyframes svf-near { from { transform: scale(1.05); } }
.svf-veil { background: linear-gradient(color-mix(in srgb, var(--sv-back) 84%, transparent), color-mix(in srgb, var(--sv-back) 46%, transparent) 13%, transparent 27%), linear-gradient(transparent 50%, color-mix(in srgb, var(--sv-back) 60%, transparent)), radial-gradient(ellipse 30rem 13rem at calc(100% - 12rem) calc(100% - var(--you-h) - 5rem), color-mix(in srgb, var(--sv-back) 74%, transparent), transparent); }
.svf-six { position: absolute; z-index: 3; left: calc(var(--sv-left) + 2rem); bottom: var(--you-low); width: var(--you-room); height: var(--you-h); animation: svf-turn .5s var(--sv-ease) both; } .svf-six.svf-leaving { pointer-events: none; animation: svf-turned .4s ease both; } @keyframes svf-turn { from { opacity: 0; transform: translateX(calc(var(--way, 1) * 3rem)); } } @keyframes svf-turned { to { opacity: 0; transform: translateX(calc(var(--way, 1) * -3rem)); } }
.svf-like { position: absolute; left: 0; top: 0; width: var(--you-w); transform: translateX(calc(var(--i) * (var(--you-w) + var(--you-gap)))); transition: transform .5s var(--sv-ease), filter .2s var(--sv-ease); animation: svf-fade .45s both; } .svf-like.svf-bone { height: var(--you-h); border-radius: var(--border-radius); } .svf-picked .svf-like:not(.svf-on, :hover) { filter: brightness(.62); }
.svf-you > .svf-say { left: calc(var(--sv-left) + 2rem); bottom: var(--you-up); width: 42%; } .svf-you > .svf-say > * { animation: svf-come .5s var(--sv-ease) both; }
.svf-heart { --line: calc(2 * var(--you-rem)); display: flex; gap: calc(.75 * var(--you-rem)); font-size: calc(1.5 * var(--you-rem)); line-height: var(--line); font-weight: 600; } .svf-heart :is(span, b) { font-size: inherit; line-height: inherit; } .svf-heart svg { flex: none; width: calc(1.5 * var(--you-rem)); height: var(--line); color: var(--accent-background-color); } .svf-picked .svf-heart { --line: calc(1.75 * var(--you-rem)); font-size: calc(1.25 * var(--you-rem)); margin-bottom: .5rem; }
@media (max-height: 700px) { .svf-find .svf-you { --you-low: 1.25rem; } .svf-picked .svf-heart { --line: 1.5rem; font-size: 1rem; } .svf-heart span { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; } }
.svf-you .svf-name > * { --logo-height: min(calc(11 * var(--you-rem)), 21vh, calc(36 * var(--you-rem) / var(--logo-ratio)), calc(20 * var(--you-rem) * var(--logo-root))) !important; } .svf-you.svf-picked .svf-name > * { --logo-height: min(calc(7 * var(--you-rem)), calc(16vh - 3.6rem), calc(24 * var(--you-rem) / var(--logo-ratio)), calc(12.5 * var(--you-rem) * var(--logo-root))) !important; }
.svf-find .svf-story { max-width: 36rem; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; } @media (max-height: 860px) { .svf-find .svf-story { display: none; } }
.svf-loves { display: flex; gap: calc(.75 * var(--you-rem)); } .svf-find .svf-loves > * { width: calc(5.25 * var(--you-rem)); aspect-ratio: 1 / 1.464; border-radius: .5rem; overflow: hidden; background-color: var(--color-placeholder-background); box-shadow: 0 .25rem 1.25rem rgba(0, 0, 0, .5); transition: box-shadow .15s var(--sv-ease); } .svf-find .svf-loves > :is(:hover, :focus) { box-shadow: 0 0 0 .2rem var(--foreground-color-primary); } .svf-loves img { display: block; width: 100%; height: 100%; object-fit: cover; }
.svf-pages { position: absolute; z-index: 3; right: 2rem; bottom: var(--you-up); } .svf-pages > :last-child { display: none; }   /* nothing moves by itself here, so there is nothing to stop */

.svf-tonight { position: absolute; inset: var(--sv-body) 1.5rem 1.5rem calc(var(--sv-left) + 1.5rem); display: flex; flex-direction: column; } .svf-sentence { flex: none; display: flex; justify-content: center; padding: .5rem 0 2.25rem; }
.svf-sentence { --sv-words: max(3.25rem, min(2.6vw, 4.6vh)); } .svf-sentence h1 { width: max-content; font-size: var(--sv-words); line-height: 1.3; font-weight: 600; letter-spacing: -.012em; white-space: nowrap; color: var(--sv-third); } .svf-word.svf-word { display: inline-block; min-width: 0; border-radius: 0; background: none; font-size: inherit; vertical-align: baseline; }
.svf-word > * { display: inline-block; height: auto; padding: 0; border-radius: .25rem; font-size: inherit; outline-offset: .25rem; overflow: visible; } .svf-word > * > div { display: inline; font-size: inherit; overflow: visible; text-decoration: underline .075em var(--accent-background-color); text-underline-offset: .22em; text-decoration-skip-ink: none; transition: text-decoration-thickness .15s var(--sv-ease); } .svf-word:hover > * > div, .svf-word.active > * > div { text-decoration-thickness: .12em; } .svf-word > * > svg { display: none; }
.svf-three { flex: 1; min-height: 0; display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); gap: 1.5rem; } .svf-slot { position: relative; min-width: 0; } .svf-pick { position: relative; border-radius: calc(var(--border-radius) * 2); } .svf-slot > .svf-pick { position: absolute; inset: 0; background-color: var(--sv-back); animation: svf-come .6s var(--sv-ease) both; } .svf-slot > .svf-pick.svf-leaving { animation: none; } .svf-slot:nth-child(2) > .svf-pick { animation-delay: .08s; } .svf-slot:nth-child(3) > .svf-pick { animation-delay: .16s; }
.svf-pick > .svf-say { left: 2rem; right: 2rem; bottom: 2rem; } .svf-pick:has(> .svf-art:hover) { box-shadow: 0 0 0 .2rem var(--foreground-color-primary); } .svf-pick > .svf-art:hover > .svf-picture { transform: scale(1.02); }

.svf-zap, .svf-channel, .svf-screen { position: absolute; inset: 0; } .svf-find .svf-zap { overflow: hidden; } .svf-channel { background-color: var(--sv-back); animation: svf-up .6s var(--sv-ease) both; } .svf-channel.svf-first { animation: svf-fade .45s both; } .svf-channel.svf-leaving { animation: svf-off .6s var(--sv-ease) both; } @keyframes svf-up { from { transform: translateY(100%); } } @keyframes svf-off { to { transform: translateY(-100%); } } .svf-channel > .svf-picture { position: absolute; inset: 0; }
.svf-find .svf-screen { overflow: hidden; container-type: size; } .svf-screen iframe { position: absolute; left: 50%; top: 50%; width: max(100cqw, 177.78cqh); height: max(100cqh, 56.25cqw); transform: translate(-50%, -50%); border: 0; pointer-events: none; opacity: 0; transition: opacity .5s; } .svf-screen iframe.svf-on { opacity: 1; }
.svf-channel::after { content: ''; position: absolute; inset: 0; pointer-events: none; background: radial-gradient(ellipse 62% 64% at 12% 92%, color-mix(in srgb, var(--sv-back) 92%, transparent), color-mix(in srgb, var(--sv-back) 56%, transparent) 48%, transparent 80%), linear-gradient(color-mix(in srgb, var(--sv-back) 88%, transparent), color-mix(in srgb, var(--sv-back) 64%, transparent) 12%, transparent 27%, transparent 66%, color-mix(in srgb, var(--sv-back) 84%, transparent)), linear-gradient(90deg, transparent 80%, color-mix(in srgb, var(--sv-back) 64%, transparent)); }
.svf-channel > .svf-say { left: calc(var(--sv-left) + 2rem); bottom: 7.75rem; width: min(40rem, 50%); } .svf-channel .svf-facts { font-size: 1.25rem; } .svf-about { display: -webkit-box; margin-top: .5rem; overflow: hidden; font-size: 1.0625rem; line-height: 1.5; color: var(--sv-second, rgba(255, 255, 255, .78)); -webkit-box-orient: vertical; -webkit-line-clamp: 3; } .svf-remote { position: absolute; z-index: 3; left: calc(var(--sv-left) + 2rem); bottom: 2.5rem; }
.svf-next { position: absolute; z-index: 3; right: 2rem; filter: brightness(.8); animation: svf-come .6s var(--sv-ease) both; transition: top .6s var(--sv-ease), width .6s var(--sv-ease), filter .15s var(--sv-ease); } .svf-zap { --sv-peek: min(15.4vh, max(9rem, min(6.4vw, 11.4vh))); } .svf-next-0 { top: 24%; width: var(--sv-peek); } .svf-next-1 { top: calc(24% + 1.464 * var(--sv-peek) + 1.5rem); width: calc(.84 * var(--sv-peek)); filter: brightness(.6); } .svf-next-2 { top: calc(24% + 2.694 * var(--sv-peek) + 3rem); width: calc(.7 * var(--sv-peek)); filter: brightness(.44); } .svf-next:hover, .svf-next:focus-within { filter: none; }
.svf-controls { position: absolute; z-index: 3; right: 2rem; bottom: 2.875rem; } .svf-controls > * { position: relative; }
:is(.svf-like, .svf-next, .svf-tile, .sv-map-poster) > [class*="meta-item-container"] { padding: 0; } :is(.svf-like, .svf-next, .svf-tile, .sv-map-poster) [class*="title-bar-container"] { display: none; } :is(.svf-like, .svf-next, .svf-tile, .sv-map-poster) [class*="menu-label-container"] { bottom: 0; width: 1px; height: 1px; padding: 0; pointer-events: none; visibility: hidden; }
.svf-progress { position: absolute; z-index: 4; left: 0; right: 0; bottom: 0; height: .1875rem; background-color: var(--sv-over); } .svf-progress i { display: block; width: 0; height: 100%; background-color: var(--accent-background-color); transition: width .3s linear; }

.svf-wall { position: absolute; inset: calc(var(--sv-body) - 1.5rem) 0 0 var(--sv-left); } .svf-find .svf-posters { position: absolute; inset: 0; overflow: hidden scroll; scrollbar-width: none; overscroll-behavior: contain; overflow-anchor: none; scroll-padding: 1.5rem 0 11rem; mask-image: linear-gradient(transparent, #000 1.5rem, #000 calc(100% - 11rem), transparent calc(100% - 5.5rem)); }   /* never under the choices above, nor under the line below */ .svf-tile { position: absolute; border-radius: var(--border-radius); background-color: var(--color-placeholder-background); opacity: var(--clear); transform-origin: 0 0; transition: opacity .15s var(--sv-ease); } .svf-hanging > .svf-tile { animation: svf-hang .6s var(--sv-ease) backwards; } @keyframes svf-hang { from { opacity: 0; transform: translateY(1.5rem); } } .svf-tile:hover, .svf-tile:focus-within { opacity: 1; z-index: 99 !important; } .svf-fading { pointer-events: none; } .svf-tile.svf-bone { border-radius: var(--border-radius); } .svf-looking .svf-tile:not(:hover) { opacity: calc(var(--clear) * .4); }
.svf-rated { position: absolute; z-index: 1; left: 0; right: 0; bottom: 0; padding: 1.75rem .625rem .375rem; border-radius: 0 0 var(--border-radius) var(--border-radius); background: linear-gradient(transparent, rgba(0, 0, 0, .7)); color: #fff; pointer-events: none; } .svf-find .svf-rated .svf-facts { --imdb-gap: .375rem; --imdb-height: 1.25rem; --imdb-size: 2.25rem; --imdb-margin: -1rem -.2rem; font-size: .8125rem; }
.svf-best-text { animation: svf-fade .5s .4s both; position: absolute; text-align: center; pointer-events: none; } .svf-best-text p { display: -webkit-box; overflow: hidden; font-size: 1.25rem; line-height: 1.4; font-weight: 600; -webkit-box-orient: vertical; -webkit-line-clamp: 2; } .svf-best-text .svf-hint { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.svf-line { pointer-events: none; position: absolute; z-index: 3; left: 1.5rem; right: 1.5rem; bottom: 1.75rem; display: flex; flex-direction: column; align-items: center; gap: .25rem; } .svf-line > .svf-hint { min-height: 1.5rem; } .svf-line > .svf-thinking { color: transparent; background: linear-gradient(90deg, var(--sv-third) 40%, var(--foreground-color-primary) 50%, var(--sv-third) 60%) 100% 0 / 300% 100%; background-clip: text; animation: svf-think 2.6s linear infinite; } @keyframes svf-think { to { background-position: 0 0; } } .svf-told { display: flex; flex-wrap: nowrap; align-items: center; justify-content: center; gap: .25em .9em; width: 100%; --sv-words: max(2.25rem, min(1.9vw, 3.4vh)); font-size: var(--sv-words); font-weight: 600; letter-spacing: -.01em; white-space: nowrap; }
.svf-part { flex: none; display: flex; align-items: center; gap: .3em; border-radius: .25rem; font-size: inherit; outline-offset: .25rem; } .svf-part span { font-size: inherit; } .svf-part svg { flex: none; width: 1rem; height: 1rem; opacity: .46; transition: opacity .15s var(--sv-ease); } .svf-part:hover svg { opacity: 1; } .svf-part.svf-lost { color: var(--sv-third); } .svf-part.svf-loose span { text-decoration: underline dotted .08em var(--sv-third); text-underline-offset: .3em; }
.svf-told > * { pointer-events: auto; } .svf-told input { field-sizing: content; flex: 0 1 auto; min-width: 1ch; max-width: 100%; font: inherit; letter-spacing: inherit; color: inherit; caret-color: var(--accent-background-color); } .svf-told input::placeholder { color: var(--foreground-color-primary); opacity: .46; }
.svf-find .svf-card { overflow: hidden; border-radius: var(--border-radius); background-color: var(--modal-background-color); box-shadow: var(--outer-glow); } .svf-wall > .svf-card { position: absolute; z-index: 4; animation: svf-come .24s cubic-bezier(.33, 1, .68, 1) both; } .svf-card { --sv-back: var(--modal-background-color); } .svf-card-top { position: relative; aspect-ratio: 16 / 9; } .svf-card-top > .svf-name { position: absolute; z-index: 1; left: 1.5rem; right: 1.5rem; bottom: .25rem; pointer-events: none; } .svf-card-top > .svf-name > * { --logo-height: min(4.5rem, calc(15rem / var(--logo-ratio)), calc(8rem * var(--logo-root))) !important; font-size: 1.875rem; }
.svf-card-text { position: relative; margin-top: -1px; background-color: var(--modal-background-color); display: flex; flex-direction: column; align-items: flex-start; gap: 1rem; padding: 1rem 1.5rem 1.5rem; } .svf-card-text .svf-why { font-size: 1rem; }

.sv-map-place { position: absolute; inset: var(--sv-body) 0 0 var(--sv-left); } .sv-map-box { position: absolute; inset: 0; } .svf-middle { position: absolute; left: 50%; top: 47.5%; width: 10rem; aspect-ratio: 2 / 3; border-radius: var(--border-radius); transform: translate(-50%, -50%); }

.svf-choose { display: flex; flex-direction: column; min-height: 100%; overflow: visible; color: var(--foreground-color-primary); } .svf-groups.svf-groups { flex: 1 0 auto; display: flex; flex-direction: column; align-items: stretch; gap: 1.75rem; padding: 1rem 2rem 2rem; } .svf-groups > section > :not(.svf-group) { max-width: 100%; } .svf-group { display: flex; align-items: center; justify-content: space-between; margin-bottom: .875rem; } .svf-group > div:first-child { display: flex; align-items: center; gap: .625rem; }
.svf-imdb { width: 2.75rem; height: 2.75rem; margin: -1rem 0; color: var(--color-imdb); background: linear-gradient(#000, #000) center / 66% 28% no-repeat; } .svf-pill.svf-on, .svf-pill.svf-on:hover { color: var(--accent-foreground-color); background-color: var(--accent-background-color); } .svf-pill.svf-no { color: var(--sv-third); background-color: transparent; box-shadow: inset 0 0 0 1px var(--sv-third); text-decoration: line-through; }
.svf-pair { display: flex; gap: 1rem; } .svf-pair > * { flex: 1; } .svf-select { background-color: var(--surface-background-color); } .svf-toggle { display: flex; align-items: center; justify-content: space-between; flex-direction: row-reverse; gap: 1rem; border-radius: var(--border-radius); } .svf-toggle > div:last-child { font-weight: 500; }
.svf-end.svf-end { position: sticky; bottom: 0; z-index: 2; display: flex; flex-direction: column; gap: .75rem; padding: 1rem 2rem 1.5rem; background-color: var(--modal-background-color); } .svf-offer { display: inline; font-weight: 600; color: var(--foreground-color-primary); text-decoration: underline; text-underline-offset: .25em; } .svf-done, .svf-clear { display: flex; align-items: center; justify-content: center; min-height: 3.25rem; border-radius: var(--border-radius); font-weight: 600; } .svf-clear { flex: 0 1 10rem; background-color: var(--surface-background-color); } .svf-clear:hover { background-color: var(--sv-over); }
@media (prefers-reduced-motion: reduce) { .svf-find *, .svf-find *::before, .svf-find *::after { animation: none !important; transition: none !important; } }
`);

    // ---------------------------------------------------------------- into Stremio's Discover, once the player has said that it can
    const working = shared(false);
    let joined = false;
    const join = () => {
        if (joined) return;
        joined = true;
        // The way its page adds to itself: as soon as it runs, it hands over what loads its parts.
        (self.webpackChunkstremio = self.webpackChunkstremio || []).push([['stremio-video'], {}, (load) => queueMicrotask(() => {
            try {
                const S = take(load), place = S.routes.find((r) => r.id === 'discover'), stremio = place.element, Ours = build(S);
                document.head.append(style);
                place.element = S.React.createElement(Ours, { stremio });
                if (sv.parts(location.hash).name !== 'discover') return;
                history.replaceState({ ...history.state, key: 'stremio-video' }, '');   // it is open: with another key the page takes its address for a new one and draws it again
                dispatchEvent(new PopStateEvent('popstate', { state: history.state }));
            } catch (e) { console.warn('Stremio Video: Discover stays as Stremio made it.', e); }
        })]);
    };
    sv.on('told', (told) => { const on = told.set?.find === true; if (on) join(); working.set(on); });
})();
