// Hands over Stremio's own new-episode counts and the list of library series whose notices are on.
// Never reads or sends account info, auth keys, emails or addon links. page.js comes first.
(() => {
    const sv = window.stremioVideo;
    if (!sv || !sv.h) return;

    const CHUNK = 40;
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const safeId = (s) => typeof s === 'string' && /^[A-Za-z0-9._:-]+$/.test(s);
    const enabled = () => (sv.told().set || {}).notices !== false;
    const onLibraryRoute = () => /^#\/(library|continuewatching)(\/|$|\?)/.test(location.hash);

    let lastLive = '', lastLib = '', lastMeta = {}, libLoaded = false, libBusy = false, liveTimer = null;

    const sendChunks = (source, list, extra = {}) => {
        const total = Math.max(1, Math.ceil(list.length / CHUNK));
        for (let i = 0; i < total; i++) {
            const slice = list.slice(i * CHUNK, (i + 1) * CHUNK);
            sv.ask('notices', { source, part: i + 1, total, series: slice, ...(i === total - 1 ? extra : {}) });
        }
    };

    const readLive = async () => {
        if (!sv.connected() || !enabled()) return;
        const ctx = await sv.state('ctx').catch(() => null);
        const items = ctx?.notifications?.items;
        if (!items || typeof items !== 'object') return;
        const live = {};
        for (const [sid, list] of Object.entries(items)) {
            if (!safeId(sid) || !Array.isArray(list) || !list.length) continue;
            live[sid] = list
                .filter((x) => x && safeId(x.videoId))
                .map((x) => ({ id: x.videoId, released: typeof x.videoReleased === 'string' ? x.videoReleased : '' }));
            if (!live[sid].length) delete live[sid];
        }
        const key = JSON.stringify(live);
        if (key === lastLive) return;
        lastLive = key;
        sv.ask('notices', { source: 'live', part: 1, total: 1, live });
    };

    const queueLive = () => {
        clearTimeout(liveTimer);
        liveTimer = setTimeout(() => readLive().catch(() => {}), 400);
    };

    const itemFromLibrary = (item) => {
        if (!item || item.type !== 'series' || !safeId(item._id) || item.removed) return null;
        return {
            id: item._id,
            name: typeof item.name === 'string' ? item.name : '',
            poster: typeof item.poster === 'string' && /^https?:\/\//.test(item.poster) ? item.poster : '',
            notif: !(item.state && item.state.noNotif === true),
        };
    };

    const collectLibrary = async (state) => {
        const out = new Map();
        for (const item of state?.catalog || []) {
            const clean = itemFromLibrary(item);
            if (clean) out.set(clean.id, clean);
        }
        return out;
    };

    const sendLibrary = (map, complete) => {
        const list = [...map.values()].sort((a, b) => a.id.localeCompare(b.id));
        const key = JSON.stringify([complete, list]);
        if (key === lastLib) return;
        lastLib = key;
        sendChunks('library', list, { complete: !!complete });
    };

    const readLibrary = async (allowLoad) => {
        if (libBusy || !sv.connected() || !enabled()) return;
        libBusy = true;
        try {
            let state = await sv.state('library').catch(() => null);
            const hasSeriesFilter = state?.selected?.request?.type === 'series' && !state?.selected?.request?.sort;
            if (allowLoad && !onLibraryRoute() && !libLoaded && !hasSeriesFilter) {
                const ctx = await sv.state('ctx').catch(() => null);
                if (!ctx?.profile?.auth) return;
                sv.dispatch({
                    action: 'Load',
                    args: { model: 'LibraryWithFilters', args: { request: { type: 'series', sort: 'lastwatched' } } },
                }, 'library');
                for (let i = 0; i < 20; i++) {
                    await sleep(150);
                    state = await sv.state('library').catch(() => null);
                    if (state?.selected?.request?.type === 'series') break;
                }
            }
            if (!state || state?.selected?.request?.type !== 'series') return;
            const collected = await collectLibrary(state);
            let pages = 1;
            while (allowLoad && !onLibraryRoute() && state?.selectable?.nextPage && pages < 20) {
                const before = state.catalog?.length || 0;
                sv.dispatch({ action: 'LibraryWithFilters', args: { action: 'LoadNextPage' } }, 'library');
                for (let i = 0; i < 15; i++) {
                    await sleep(120);
                    state = await sv.state('library').catch(() => null);
                    if ((state?.catalog?.length || 0) > before || !state?.selectable?.nextPage) break;
                }
                for (const [id, entry] of await collectLibrary(state)) collected.set(id, entry);
                pages++;
            }
            libLoaded = true;
            sendLibrary(collected, !state?.selectable?.nextPage);
        } finally {
            libBusy = false;
        }
    };

    const readMeta = async () => {
        if (!sv.connected() || !enabled()) return;
        const details = await sv.state('meta_details').catch(() => null);
        const meta = details?.metaItem?.content?.type === 'Ready' ? details.metaItem.content.content : null;
        const lib = details?.libraryItem;
        if (!meta || meta.type !== 'series' || !safeId(meta.id)) return;
        const watched = (Array.isArray(meta.videos) ? meta.videos : [])
            .filter((v) => v && v.watched === true && safeId(v.id))
            .map((v) => v.id);
        const entry = {
            id: meta.id,
            name: typeof meta.name === 'string' ? meta.name : '',
            poster: typeof meta.poster === 'string' && /^https?:\/\//.test(meta.poster) ? meta.poster : '',
            ...(meta.inLibrary === false ? { notif: false } : lib && lib.state ? { notif: lib.state.noNotif !== true } : {}),
        };
        const payload = { series: [entry], ...(watched.length ? { watched: { [meta.id]: watched } } : {}) };
        const key = JSON.stringify(payload);
        if (lastMeta[meta.id] === key) return;
        lastMeta[meta.id] = key;
        sv.ask('notices', { source: 'meta', part: 1, total: 1, ...payload });
    };

    sv.on('core', (models) => {
        if (!sv.connected()) return;
        if (!models.length || models.includes('ctx')) queueLive();
        if (models.includes('meta_details')) readMeta().catch(() => {});
        if (models.includes('library') && onLibraryRoute()) readLibrary(false).catch(() => {});
    });
    sv.on('told', (told) => {
        if (!sv.connected() || !told.set) return;
        if (told.set.notices === false) { lastLive = ''; lastLib = ''; return; }
        queueLive();
        if (!libLoaded) setTimeout(() => readLibrary(true).catch(() => {}), 2500);
    });
})();
