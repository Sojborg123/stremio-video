// The page keeps one open connection. Only phones watching /events need player updates.
(() => {
    const sv = window.stremioVideo;
    if (!sv?.h) return;
    const { h, find } = sv, here = () => sv.parts(location.hash);
    const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
    const failure = (error) => ({ ok: false, error }), ok = { ok: true };
    const unavailable = failure('That control is not available here.');
    let link;
    const post = async (target, path, body, signal = AbortSignal.timeout(6000)) => {
        const response = await fetch('http://127.0.0.1:' + target.port + '/' + path, {
            method: 'POST', headers: { 'X-Page': target.token }, body: JSON.stringify(body || {}),
            credentials: 'omit', cache: 'no-store', redirect: 'error', referrerPolicy: 'no-referrer', signal,
        });
        if (!response.ok) throw new Error('Remote unavailable');
        return response;
    };

    sv.pair = (row) => {
        const box = h('div', { class: 'svr-pair', style: 'margin-top: 1rem' });
        const draw = async (path) => {
            const target = sv.told().remote;
            if (!target) return;
            box.replaceChildren();
            try {
                const grid = await (await post(target, path)).json();
                const canvas = h('canvas', { width: 366, height: 366, style: 'display: block; width: min(100%, 16rem); margin-bottom: 1rem', 'aria-label': 'Scan to pair a phone' });
                const ctx = canvas.getContext('2d');
                ctx.fillStyle = 'white';
                ctx.fillRect(0, 0, 366, 366);
                ctx.fillStyle = 'black';
                grid.forEach((line, y) => [...line].forEach((v, x) => { if (v === '1') ctx.fillRect(24 + x * 6, 24 + y * 6, 6, 6); }));
                box.replaceChildren(canvas, h('button', { class: 'sv-button', onclick: () => draw('forget') }, 'Forget all phones'));
                if (path === 'forget') sv.note('All phones forgotten. Scan the new code to pair again.');
            } catch {
                box.replaceChildren(path === 'forget' ? 'Could not confirm that phones were forgotten. ' : 'Could not load the code. ',
                    h('button', { class: 'sv-button', onclick: () => draw(path) }, 'Try again'));
            }
        };
        if (sv.told().remote) draw('pair');
        return sv.set.row(row.label, row.help, null, { id: row.id, more: box });
    };

    // Never pass a stream, an add-on track id (sometimes a URL) or a signed artwork URL.
    const words = (s) => typeof s === 'string' && !/[:][/][/]|magnet:|www\.|[?&]\w+=/i.test(s) ? s.slice(0, 240) : undefined;
    const id = (s) => typeof s === 'string' && /^[a-z0-9_-][a-z0-9_:-]{0,127}$/i.test(s) ? s : undefined;
    const art = (s) => typeof s === 'string' && /^https:\/\/(?:images\.metahub\.space\/(?:poster|background|logo)\/[a-z]+\/tt\d+\/img|image\.tmdb\.org\/t\/p\/(?:w\d+|original)\/[\w-]+\.(?:jpg|png))$/i.test(s) ? s : undefined;
    const label = (v) => {
        const episode = v?.seriesInfo || v;
        return [episode?.season != null && episode?.episode != null && episode.season + 'x' + String(episode.episode).padStart(2, '0'), words(v?.title)].filter(Boolean).join(' · ') || undefined;
    };
    const title = (t, notices = {}) => {
        const key = id(t._id || t.id), name = words(t.name), state = t.state || {};
        if (!key || !name || !['movie', 'series'].includes(t.type)) return;
        const video = id(state.video_id), episode = video?.match(/:(\d+):(\d+)$/);
        const progress = state.duration > 0 ? state.timeOffset / state.duration : t.progress;
        return { id: key, type: t.type, name, poster: art(t.poster), year: String(t.releaseInfo || '').match(/^\d{4}/)?.[0],
            video, label: episode ? label({ season: episode[1], episode: episode[2] }) : undefined,
            progress: progress > 0 && progress <= 1 ? progress : undefined, new: notices[key]?.length || undefined };
    };
    const home = async (follow) => {
        const notices = (await sv.state('ctx')).notifications?.items || {};
        // Stremio splits the complete library and recent changes across these two stores.
        const items = Object.assign({}, ...['library', 'library_recent'].map((k) => JSON.parse(localStorage.getItem(k) || '{}').items));
        const active = Object.values(items).filter((t) => !t.removed && !t.temp).sort((a, b) => new Date(b._mtime) - new Date(a._mtime));
        if (follow) {
            const series = [];
            for (const t of active) {
                if (t.type !== 'series' || t.state?.noNotif || !/^tt\d+$/.test(t._id) || !words(t.name)) continue;
                const dates = [t.state?.lastVidReleased, ...(notices[t._id] || []).map((n) => n.videoReleased)];
                const last = Math.max(...dates.filter(Boolean).map(Date.parse).filter(Number.isFinite));
                series.push({ id: t._id, name: words(t.name), poster: art(t.poster), last: Number.isFinite(last) ? new Date(last).toISOString() : undefined });
            }
            return { series };
        }
        const preview = await sv.state('continue_watching_preview');
        const list = (rows, max) => rows.map((t) => title(t, notices)).filter(Boolean).slice(0, max);
        return { continue: list(preview.items, 30), library: list(active, 200) };
    };

    const load = (q) => sv.dispatch({ action: 'Load', args: { model: 'CatalogsWithExtra', args: { extra: [['search', q]] } } }, 'search');
    const query = (state) => state.selected?.extra?.find(([key]) => key === 'search')?.[1];
    let searching = Promise.resolve();
    const search = async (q, until) => {
        if (Date.now() >= until) return failure('Try searching again.');
        const old = query(await sv.state('search')), route = location.hash;
        const results = new Map();
        await load(q);
        try {
            let asked = false;
            while (Date.now() < until - 300) {
                const state = await sv.state('search');
                if (query(state) !== q) break;
                const rows = state.catalogs.slice(0, 8);
                if (rows.length && !asked) {
                    asked = true;
                    await sv.dispatch({ action: 'CatalogsWithExtra', args: { action: 'LoadRange', args: { start: 0, end: rows.length - 1 } } }, 'search');
                }
                for (const row of rows) if (row.content?.type === 'Ready') for (const t of row.content.content) {
                    const item = title(t);
                    if (item) results.set(item.type + ':' + item.id, item);
                }
                if (results.size >= 30 || rows.length && rows.every((r) => r.content && r.content.type !== 'Loading')) break;
                await sleep(120);
            }
            return { items: [...results.values()].slice(0, 30) };
        } finally {
            if (location.hash === route && old !== q && query(await sv.state('search')) === q) {
                if (old) load(old);
                else sv.dispatch({ action: 'Unload' }, 'search');
            }
        }
    };

    // Stremio's own ControlBar and the menus it keeps ready even while closed.
    const controls = () => {
        let bar, video, subtitles, audio;
        sv.walk((fiber) => {
            if (!fiber.memoizedProps?.onSeekRequested || !fiber.memoizedProps.onPlayRequested) return;
            bar = fiber.memoizedProps;
            for (let sibling = fiber.return?.child; sibling; sibling = sibling.sibling) {
                const props = sibling.memoizedProps?.children?.props;
                if (props?.onAudioTrackSelected) audio = props;
                if (props?.onSubtitlesTrackSelected) subtitles = props;
            }
            for (let parent = fiber.return; parent && !video; parent = parent.return) {
                for (let h = parent.memoizedState; h; h = h.next) {
                    const value = h.memoizedState;
                    if (value?.current?.setAudioTrack) video = value.current;
                    if (value?.[0]?.onSubtitlesTrackSelected) subtitles = value[0];
                }
            }
            return true;
        });
        return { bar, video, subtitles, audio };
    };
    // Add-on lists can arrive out of order. An id already shown must stay on the same track.
    const numbers = new Map();
    sv.on('route', () => numbers.clear());
    const tracks = ({ bar, video, subtitles, audio }) => {
        const state = video?.state || {}, selections = { audio: [], subs: [] };
        const add = (kind, list, selected, pick, source = kind) => {
            for (const t of list || []) {
                const key = source + ':' + t.id;
                if (!numbers.has(key)) {
                    if (numbers.size >= 9999) break;
                    numbers.set(key, String(numbers.size + 1));
                }
                const id = numbers.get(key);
                selections[kind].push({ id, name: words(t.label) || words(t.lang) || words(t.title) || id, on: t.id === selected, pick: () => pick(t) });
            }
        };
        add('audio', bar?.audioTracks, state.selectedAudioTrackId, (t) => audio ? audio.onAudioTrackSelected(t.id) : video.setAudioTrack(t.id));
        add('subs', subtitles?.subtitlesTracks, subtitles?.selectedSubtitlesTrackId, subtitles?.onSubtitlesTrackSelected);
        add('subs', subtitles?.extraSubtitlesTracks, subtitles?.selectedExtraSubtitlesTrackId, subtitles?.onExtraSubtitlesTrackSelected, 'extra');
        if (subtitles) selections.subs.unshift({ id: 'no', name: 'Off', on: !selections.subs.some((t) => t.on), pick: () => subtitles.onSubtitlesTrackSelected(null) });
        return selections;
    };
    const skip = () => find('intro-outro-popup')?.querySelectorAll('[class*="intro-outro-button"]')[1];
    const snapshot = () => {
        const route = here(), sound = sv.told().remoteSound;
        if (route.name !== 'player') return { screen: 'page', ...sound };
        const current = controls(), { bar, video } = current;
        if (!bar) return { screen: 'player', ...sound };
        const meta = bar.metaItem?.type === 'Ready' && bar.metaItem.content, episode = meta?.videos?.find((v) => v.id === route.video);
        return { screen: 'player', paused: bar.paused, position: bar.time == null ? null : bar.time / 1000, duration: bar.duration == null ? null : bar.duration / 1000,
            speed: bar.playbackSpeed, buffering: video?.state.buffering, volume: bar.volume ?? sound?.volume, muted: bar.muted ?? sound?.muted,
            title: words(meta?.name), subtitle: route.type === 'series' ? label(episode) : undefined, type: id(route.type), id: id(route.id), video: id(route.video),
            picture: art(meta?.background), poster: art(meta?.poster), logo: art(meta?.logo), ...tracks(current),
            next: bar.nextVideo ? { title: label(bar.nextVideo) } : undefined, skip: words(skip()?.textContent),
            chapters: (sv.told().video?.chapters || []).map(([at, name]) => ({ at, name: words(name) || '' })) };
    };

    const key = (name) => {
        if (name === 'home') { location.hash = '#/'; return ok; }
        if (name === 'enter' && document.activeElement?.closest('[data-from="remote"]')) return unavailable;
        if (name === 'enter' && document.activeElement?.matches('input, textarea')) {
            document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true, cancelable: true }));
            return ok;
        }
        if (name === 'back' && here().name === 'search') {
            const close = document.querySelector('[class*="search-layer-visible"] [class*="search-button"]');
            if (close) close.click();
            else location.hash = '#/';
            return ok;
        }
        const event = name === 'enter' ? 'buttonA' : name === 'back' ? 'buttonB' : 'dpad';
        let handler;
        sv.walk((f) => {
            if (!f.memoizedProps?.value?.controllerType) return;
            for (let hook = f.return?.memoizedState; hook; hook = hook.next) {
                const handlers = hook.memoizedState?.current;
                if (!(handlers instanceof Map) || !handlers.has(event)) continue;
                const lock = hook.next?.memoizedState?.current;
                handler = [...handlers.get(event)].filter(([k]) => !lock || k.startsWith(lock)).at(-1)?.[1];
                break;
            }
            return true;
        });
        if (handler) handler(name);
        else if (name === 'back') history.back();
        else return unavailable;
        return ok;
    };
    const action = (a, until) => {
        if (a.do === 'home' || a.do === 'follow') return home(a.do === 'follow');
        if (a.do === 'search') return searching = searching.catch(() => {}).then(() => search(a.q, until));
        if (a.do === 'open') {
            const path = '#/detail/' + a.type + '/' + encodeURIComponent(a.id);
            if (a.play && a.video) sv.openVideo(a.video, path + '/' + encodeURIComponent(a.video));
            else location.hash = path;
            return ok;
        }
        if (a.do === 'key') return key(a.key);
        if (a.do === 'type') {
            const field = document.activeElement;
            if (!field?.matches('input[type="text"], input[type="search"], input:not([type]), textarea') || field.readOnly || field.disabled) return failure('Select a text field in Stremio first.');
            const prototype = field instanceof HTMLInputElement ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype;
            Object.getOwnPropertyDescriptor(prototype, 'value').set.call(field, a.text);
            field.dispatchEvent(new Event('input', { bubbles: true }));
            return ok;
        }
        if (a.do === 'fullscreen') {
            const button = document.querySelector('[class*="player-actions"] [class*="player-button"]') || find('fullscreen-button');
            if (button) button.click();
            else {
                const toggle = sv.kept(find('video-layer'), 'onDoubleClick');
                if (!toggle) return unavailable;
                toggle();
            }
            return ok;
        }
        if (here().name !== 'player') {
            if (a.do !== 'volume' && a.do !== 'mute') return unavailable;
            sv.ask('remoteSound', a.do === 'mute' ? { mute: a.on } : { volume: a.to });
            return ok;
        }
        if (a.do === 'stop') {
            const back = document.querySelector('[class*="player-nav"] > [class*="player-button"]');
            if (back) back.click();
            else location.hash = '#/';
            return ok;
        }
        const current = controls(), { bar } = current;
        if (!bar) return unavailable;
        switch (a.do) {
            case 'play': bar.onPlayRequested(); break;
            case 'pause': bar.onPauseRequested(); break;
            case 'mute': (a.on ? bar.onMuteRequested : bar.onUnmuteRequested)(); break;
            case 'volume': bar.onVolumeChangeRequested(a.to); break;
            case 'seek': case 'step':
                if (bar.time == null || !bar.duration) return unavailable;
                bar.onSeekRequested(Math.max(0, Math.min(bar.duration, Math.round(a.do === 'step' ? bar.time + 1000 * a.by : 1000 * a.to))));
                break;
            case 'audio': case 'subs': {
                const track = tracks(current)[a.do].find((t) => t.id === a.id);
                if (!track) return unavailable;
                track.pick();
                break;
            }
            case 'next':
                if (!bar.nextVideo) return unavailable;
                bar.onNextVideoRequested();
                break;
            case 'skip':
                if (!skip()) return unavailable;
                skip().click();
                break;
            default: return unavailable;
        }
        return ok;
    };

    const listen = async (target) => {
        const controller = new AbortController();
        link = { token: target.token, stop: () => controller.abort() };
        let timer, watchdog, last, since, previous, sending = false, force = false;
        const expectData = () => {
            clearTimeout(watchdog);
            watchdog = setTimeout(() => controller.abort(), 35000);
        };
        const update = async () => {
            if (sending || !timer || controller.signal.aborted) return;
            sending = true;
            try {
                const state = snapshot(), now = Date.now(), description = JSON.stringify({ ...state, position: undefined });
                const expected = previous?.position + (previous?.paused || previous?.buffering ? 0 : (now - since) * (previous?.speed || 1) / 1000);
                if (force || description !== last || now - since >= 10000 || Math.abs(state.position - expected) > 1) {
                    last = description;
                    since = now;
                    previous = state;
                    force = false;
                    await post(target, 'answer', { state });
                }
            } catch { controller.abort(); }
            finally { sending = false; }
        };
        const receive = async (message) => {
            if ('watch' in message) {
                clearInterval(timer);
                timer = message.watch && setInterval(update, 400);
                force = true;
                update();
                return;
            }
            let result;
            try {
                result = Date.now() < message.until ? await action(message.action, message.until) : unavailable;
            } catch { result = failure('Stremio could not do that. Try again.'); }
            if (!controller.signal.aborted) await post(target, 'answer', { id: message.id, result });
        };
        try {
            expectData();
            const response = await post(target, 'listen', {}, controller.signal);
            let line = '';
            const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
            while (!controller.signal.aborted) {
                const { done, value } = await reader.read();
                if (done) break;
                expectData();
                const lines = (line + value).split('\n');
                line = lines.pop();
                for (const part of lines) if (part) receive(JSON.parse(part)).catch(() => controller.abort());
            }
        } catch { /* a restart or a closed page */ }
        finally {
            clearInterval(timer);
            clearTimeout(watchdog);
            controller.abort();
            await sleep(1000);
            if (sv.told().remote?.token === target.token) listen(target);
        }
    };
    sv.on('told', ({ remote }) => {
        if (link?.token === remote?.token) return;
        link?.stop();
        link = null;
        if (remote) listen(remote);
    });
})();
