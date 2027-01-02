// Watching together: a button in the player and on the page of a title, its window, and what happens in the room. together.lua runs the connection. page.js and page-title.js come first.
(() => {
    const sv = window.stremioVideo;
    if (!sv || !sv.lines) return;
    const { h, lines } = sv, KEY = 'stremioVideoName', SERVER = 'syncplay.pl:8999';
    const ID = /^[a-z]{1,16}\/[A-Za-z0-9][\w.:-]{0,99}\/[A-Za-z0-9][\w.:-]{0,99}$/, CODE = /^[a-z0-9]{12,35}$/;   // the first as in together.py
    const icon = (className) => {   // Lucide's "users" (ISC licence)
        const svg = lines('M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2', 'M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0z', 'M22 21v-2a4 4 0 0 0-3-3.87', 'M16 3.13a4 4 0 0 1 0 7.75');
        svg.setAttribute('viewBox', '-2 -2 28 28');
        if (className) svg.setAttribute('class', className);
        return svg;
    };
    document.head.append(h('style', {}, `
.tg-window { width: 29rem; } .tg-window.tg-player { right: 4rem; bottom: 7.5rem; max-height: calc(100% - 13rem); }
.tg-text { margin-top: .5rem; line-height: 1.45; } .tg-part { margin: 1.1rem 0 .4rem; font-size: .9rem; font-weight: 600; } .tg-line { display: flex; gap: .5rem; }
.tg-input { flex: 1; min-width: 0; height: 2.75rem; padding: 0 1rem; border: 0; border-radius: var(--border-radius); background-color: var(--surface-background-color); color: var(--foreground-color-primary); font: inherit; font-size: .95rem; outline: none; }
.tg-input:focus { box-shadow: inset 0 0 0 2px var(--foreground-color-primary); } .tg-input::placeholder { color: var(--foreground-color-primary); opacity: .4; }
.tg-main { background-color: var(--action-background-color); color: var(--action-foreground-color); } .tg-wide { width: 100%; }
.tg-person { display: flex; align-items: center; gap: .75rem; min-height: 2.4rem; font-weight: 600; } .tg-person > :first-child { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tg-dot { flex: none; width: .55rem; height: .55rem; border-radius: 50%; background-color: currentColor; opacity: .3; } .tg-dot.tg-here { background-color: var(--action-background-color); opacity: 1; } .tg-dot.tg-busy { background-color: var(--warning-color, #e5a93d); opacity: 1; }
.tg-in, .tg-in:hover { color: var(--accent-color, currentColor); } .tg-in svg { color: inherit; }
.tg-end { display: flex; justify-content: space-between; align-items: center; gap: 1rem; margin-top: 1.2rem; }
`));
    const room = () => (sv.connected() && sv.told().together) || null;
    const path = ({ type, id, video }) => { const p = [type, id, video || id].join('/'); return ID.test(p) ? p : null; };
    const address = (at) => `#/detail/${at.split('/').map(encodeURIComponent).join('/')}`;
    let title = null;                  // the last title page: {at, name}
    const current = () => { const here = sv.parts(location.hash); return here.name === 'player' ? path(here) : title?.at || null; };
    const named = async (at) => {      // how the invitation calls it
        const meta = (await sv.state(sv.parts(location.hash).name === 'player' ? 'player' : 'meta_details').catch(() => null))?.metaItem?.content;
        const m = meta?.content || meta;
        return m?.id === at.split('/')[1] && m.name || 'this';
    };

    // ---------------------------------------------------------------- an invitation
    const code = () => Array.from(crypto.getRandomValues(new Uint8Array(24)), (b) => (b % 32).toString(32)).join('');
    const read = (text) => {           // what somebody pasted, or the address that an invitation opened
        const found = /detail\/([^/?#\s]+)\/([^/?#\s]+)\/([^/?#\s]+)\?(?:[^\s#]*&)?together=([a-z0-9]+)/.exec(text);
        if (!found) return null;
        let at;
        try { at = found.slice(1, 4).map(decodeURIComponent).join('/'); } catch (_) { return null; }
        return ID.test(at) && CODE.test(found[4]) ? { at, room: found[4] } : null;
    };
    const invite = async (its = room()?.room) => {
        const at = current() || last?.at;
        if (!at || !its) return sv.note('Open a film or an episode first', 4);
        const text = `Watch ${await named(at)} with me!\nstremio:///${address(at).slice(2)}?together=${its}\n\nCopy this message. In Stremio, press "Watch together" and paste it there.\nWith the normal Syncplay: server ${SERVER}, room ${its}`;
        navigator.clipboard.writeText(text).then(() => sv.note('Invitation copied. Send it to your friend', 4), () => sv.note('Copying did not work', 4));
    };
    const join = (to) => {             // to: {at, room}, or nothing for a new room
        const name = (localStorage.getItem(KEY) || '').trim();
        if (!name) return sv.note('Write your name first', 4);
        const its = to?.room || code();
        last = { at: to?.at || current(), opened: null };
        sv.ask('together', { name, join: its });
        if (to) { close(); go(to.at); } else invite(its);
    };
    let last = null;                   // the title this room is at, as far as this page knows

    // ---------------------------------------------------------------- to the title of the others, with the user's own add-ons
    const go = async (at) => {
        const here = sv.parts(location.hash), [, , video] = at.split('/');
        if (here.name === 'player' && path(here) === at) return;
        const next = here.name === 'player' && (await sv.state('player').catch(() => null))?.nextVideo;
        const url = next?.streams?.[0]?.url || '', direct = /^https?:/.test(url) && !/^https?:\/\/[^/]+\/[0-9a-f]{40}\//i.test(url);   // as in page-player.js: a torrent never begins by itself
        if (direct && next.id === video && next.deepLinks?.player) { location.hash = next.deepLinks.player; return; }   // as Stremio goes on by itself
        if (path(here) !== at || here.name !== 'detail') location.hash = address(at);
        setTimeout(() => sv.begin(video), 0);
    };

    // ---------------------------------------------------------------- the window
    let box = null, button = null, draft = null;   // draft: an invitation that waits for the name
    const close = () => { box?.remove(); button?.classList.remove('sv-on'); box = button = draft = null; };
    const open = (from) => {
        if (box) return close();
        const player = location.hash.startsWith('#/player/'), rect = !player && from?.getBoundingClientRect(), by = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--interface-scale')) || 1;
        const where = player ? '' : rect ? `left: ${Math.max(16, Math.min(rect.left / by, innerWidth / by - 480))}px; ${rect.top < innerHeight / 2 ? `top: ${rect.bottom / by + 10}px` : `bottom: ${(innerHeight - rect.top) / by + 10}px`}` : 'left: 50%; top: 20%; transform: translateX(-50%)';
        sv.closeMenu();
        button = from || null;
        box = h('div', { class: 'sv-layer sv-pop tg-window' + (player ? ' tg-player' : ''), tabindex: '-1', role: 'dialog', 'aria-label': 'Watch together', style: where, onkeydown: (e) => { e.stopPropagation(); if (e.key === 'Escape') close(); } });
        if (!player) button?.classList.add('sv-on');
        document.body.append(box);
        fill();
        (box.querySelector('input') && !localStorage.getItem(KEY) ? box.querySelector('input') : box).focus({ preventScroll: true });
    };
    const keep = (e) => { const name = [...e.target.value.trim()].slice(0, 16).join(''); name ? localStorage.setItem(KEY, name) : localStorage.removeItem(KEY); };
    const WHAT = { here: 'Watching', busy: 'Loading…', away: 'Not in the film' };
    const STATE = { connecting: 'Connecting…', lost: 'The connection is lost. Trying again…', failed: 'The server does not answer. Trying again…' };
    const fill = () => {
        if (!box) return;
        const r = room();
        sv.draw(box, [!!r, r?.state, r?.people, draft, sv.connected()], () => r && !draft ? [
            h('div', { class: 'sv-title' }, 'Watch together'),
            STATE[r.state] && h('div', { class: 'sv-dim tg-text' + (r.state === 'connecting' ? '' : ' sv-warn'), role: 'status' }, STATE[r.state]),
            h('div', { style: 'margin-top: .75rem' }, (r.people || []).map((p) => h('div', { class: 'tg-person' }, h('div', {}, p.name, p.me && h('span', { class: 'sv-dim' }, ' (you)')), h('span', { class: 'sv-dim' }, r.state === 'in' || !p.me ? WHAT[p.what] : ''), h('span', { class: `tg-dot tg-${p.what}` })))),
            r.state === 'in' && (r.people || []).length < 2 && h('div', { class: 'sv-dim tg-text' }, 'Nobody else is here yet. Send the invitation to a friend, and start the film when you like.'),
            h('div', { class: 'tg-end' }, h('button', { class: 'sv-button tg-main', 'data-key': 'invite', onclick: () => invite() }, 'Copy invitation'), h('button', { class: 'sv-button', 'data-key': 'leave', onclick: () => { sv.ask('together', { leave: true }); close(); } }, 'Leave')),
        ] : [
            h('div', { class: 'sv-title' }, 'Watch together'),
            h('div', { class: 'sv-dim tg-text' }, 'The same film at the same second, each at home with their own Stremio and their own add-ons. Pause, play and jumps count for everybody.'),
            h('div', { class: 'tg-part' }, 'Your name'),
            h('input', { class: 'tg-input tg-wide', type: 'text', maxlength: 16, 'aria-label': 'Your name', placeholder: 'What your friends see', value: localStorage.getItem(KEY) || '', 'data-key': 'name', oninput: keep, onkeydown: (e) => { if (e.key === 'Enter' && draft) join(draft); } }),
            draft && r && h('div', { class: 'sv-dim tg-text' }, 'You are in another room now. You leave it when you join.'),
            draft ? h('button', { class: 'sv-button tg-main tg-wide', style: 'margin-top: 1rem', 'data-key': 'join', onclick: () => join(draft) }, 'Join') : [
                h('button', { class: 'sv-button tg-main tg-wide', style: 'margin-top: 1rem', 'data-key': 'new', onclick: () => join() }, 'Invite a friend'),
                h('div', { class: 'tg-part' }, 'Or did you get an invitation?'),
                h('input', { class: 'tg-input tg-wide', type: 'text', 'aria-label': 'Invitation', placeholder: 'Paste it here', 'data-key': 'paste', autocomplete: 'off', oninput: (e) => {
                    const to = read(e.target.value);
                    if (to) { if (localStorage.getItem(KEY)) join(to); else { draft = to; fill(); box.querySelector('input').focus(); } } else if (e.target.value.length > 20) sv.note('This is not an invitation', 4);
                } })],
            h('div', { class: 'sv-dim tg-text', style: 'margin-top: 1rem' }, `This goes over the free server of the Syncplay project (${SERVER.split(':')[0]}). It sees your name, the title you watch and your internet address. It never gets a link or anything of your account.`),
        ]);
    };
    document.addEventListener('mousedown', (e) => { if (box && !box.contains(e.target) && !button?.contains(e.target) && !e.target.closest?.('.tg-bar, .sv-note')) close(); }, true);

    // ---------------------------------------------------------------- the buttons
    const mark = () => document.querySelectorAll('.tg-button').forEach((b) => b.classList.toggle('tg-in', !!room()));
    sv.titled = (more, meta, video) => {   // page-title.js calls it for each title
        const at = path({ type: meta.type, id: meta.id, video });
        title = at && { at };
        if (!at || more.querySelector('.tg-button')) return;
        more.append(h('button', { class: 'sv-after tg-button', title: 'Watch together', 'aria-label': 'Watch together', onclick: (e) => open(e.currentTarget) }, icon()));
        mark();
    };
    sv.on('place', () => {
        const bar = sv.find('control-bar-buttons-menu-container'), like = bar && !bar.querySelector('.tg-bar') && bar.querySelector('.sv-own');
        if (!like) return;
        like.after(h('div', { class: like.className.replace('sv-own', '') + ' tg-bar tg-button', title: 'Watch together', role: 'button', tabindex: '-1', onclick: (e) => open(e.currentTarget) }, icon(like.querySelector('svg')?.getAttribute('class'))));
        mark();
    });

    // ---------------------------------------------------------------- what happens in the room
    let heard = null, waits = '', waiting = null, known = !!sv.told().hello, gone = sv.told().left;
    sv.on('told', (told) => {
        const r = told.together || null;
        mark();
        if (told.left !== gone) { gone = told.left; if (gone && known) sv.note('Watching together has ended: the connection stopped', 6); }
        known = true;   // what the player says first is from before the page was loaded
        if (!r) heard = null;
        else {
            const newest = Math.max(0, ...(r.notes || []).map((n) => n.n));
            if (heard?.room !== r.room) heard = { room: r.room, n: last ? 0 : newest };   // not again what was said before the page was loaded anew
            for (const n of r.notes || []) if (n.n > heard.n) { heard.n = n.n; sv.note(n.text, n.text.length > 60 ? 12 : 4); }
            if (r.open && last?.opened !== r.open) { last = { at: r.open, opened: r.open }; go(r.open); }
            if (!r.open && last) last.opened = null;
        }
        const now = (r?.wait || []).join(', ');
        if (now !== waits) {
            waits = now;
            waiting?.();
            waiting = now ? sv.note(`Waiting for ${now}…`, 0, h('button', { class: 'sv-button', onclick: () => sv.ask('together', { go: true }) }, 'Go on without them')) : null;
        }
        fill();
    });
    const where = () => { const here = sv.parts(location.hash); sv.ask('together', { at: (here.name === 'player' && path(here)) || null }); };
    const arrived = () => {            // an invitation that was opened as a link
        const to = read(location.hash);
        if (!to) return;
        history.replaceState(history.state, '', address(to.at));
        setTimeout(() => { sv.stay(); close(); open(); draft = to.room === room()?.room ? null : to; fill(); box.querySelector('input')?.focus(); }, 0);
    };
    sv.on('route', () => { close(); where(); arrived(); });
    if (location.hash.startsWith('#/player/')) where();
    arrived();
})();
