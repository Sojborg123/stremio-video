-- Checks preset selection, stutter protection and the menu without a video or GPU:
--   C:\workspace\HyperMPV\mpv.com --no-config --idle --vo=null --script=C:/workspace/StremioVideo/test.lua
local real, utils = require 'mp', require 'mp.utils'
local dir = debug.getinfo(1, 'S').source:match('^@(.*[/\\])')
local file = io.open(dir..'recommended.json') local recommended = file:read('*a') file:close()
local failed = 0
-- Stand-ins for the files that a running Stremio uses, for Windows, and for the clock.
local shown, stored, listed, genres, open, clock = nil, nil, nil, nil, io.open, 0
local keys, queue, taken, front, drawing, aimed, card, saves = {}, {}, {}, true, nil, nil, 'NVIDIA GeForce RTX 4080', 0
local moved, copy = {}, nil   -- which drafts took the place of which file, and what was kept of a broken one
io.open = function(path, mode)
    if path:find('settings.broken.json', 1, true) then
        return {write = function(_, text) copy = text end, close = function() end}
    elseif path:find('status.json', 1, true) then
        return {write = function(_, text) shown = utils.parse_json(text) end, close = function() end}
    elseif path:find('later/list.json', 1, true) then
        return listed and {read = function() return listed end, close = function() end} or nil
    elseif path:find('genres.json', 1, true) then
        return (genres or mode == 'wb') and {read = function() return genres end, write = function(_, text) genres = text end, close = function() end} or nil
    elseif path:find('grain.json', 1, true) then
        return mode == 'wb' and {write = function() end, close = function() end} or nil
    elseif path:find('settings.json', 1, true) then
        return (stored or mode == 'wb') and {read = function() return stored end, write = function(_, text) stored, saves = text, saves + 1 end, close = function() end} or nil
    end
    return open(path, mode)
end
package.loaded.ffi = {cdef = function() end, new = function() return {} end, sizeof = function() end, string = function(s) return s end, load = function() return {
    EnumDisplayDevicesA = function(_, n, screen) screen.card = card return n == 0 and 1 or 0 end,
    GetAsyncKeyState = function(key) return keys[key] and -32768 or 0 end,
    GetForegroundWindow = function() end,
    GetWindowThreadProcessId = function(_, process) process[0] = front and 1 or 2 end,
    GetCurrentProcessId = function() return 1 end,
    RegisterHotKey = function(_, id) taken[id] = true end,
    UnregisterHotKey = function(_, id) taken[id] = nil end,
    PeekMessageA = function(message) message.id = table.remove(queue, 1) return message.id and 1 or 0 end,
    SetEnvironmentVariableA = function(name, value) assert(name == 'STREMIO_VIDEO_REST') aimed = value end,
    MoveFileExA = function(draft, file, how) assert(draft == file..'.tmp' and how == 1) moved[file:match('[^/\\]+$')] = (moved[file:match('[^/\\]+$')] or 0) + 1 return 1 end,
} end}

local function has(s, x) return s:find(x, 1, true) ~= nil end
local function working() return aimed ~= '-1 1e9' end   -- are the next pictures improved?

-- Opens a video. In video: animated and parts are what titles.py answers after `slow` seconds, nil if it does not know the title.
-- songs is what songs.py answers, {find = {}, offer = {}, new = true, learn = {}}, without it the listed parts. extra: the best engines are there. prepared: what later/list.json says about it,
-- match: what match_audio.py answers, flac = false: the sound to compare is not there yet. start: where Stremio lets it begin. empties: so many
-- seconds after opening, Stremio empties the filter list.
local function play(video, mode, tweak, portable)
    local props = {vf = {}, af = {}, deband = true, hwdec = video.decoding or 'auto-copy', ['glsl-shaders'] = {'own.glsl'}, duration = 1400, path = 'https://host/1'}
    local events, hooks, observed, timeouts, periodic = {}, {}, {}, {}, {}
    local settings, answers = utils.parse_json(recommended), {}
    settings.mode = mode or 'auto'
    if tweak then tweak(settings.presets, settings) end
    listed = video.prepared and utils.format_json({episodes = {video.prepared}})
    stored, shown, genres, copy = not video.fresh and (video.broken or utils.format_json(settings)) or nil, nil, nil, nil
    props['video-frame-info/interlaced'] = video.interlaced
    props['force-media-title'] = video.title or 'A Film'
    props['audio-params/format'], props['audio-params/channel-count'] = video.sound, video.channels or 2
    props['frame-drop-count'] = 0
    props['track-list'] = {{type = 'video', id = 1, ['demux-w'] = video.w, ['demux-h'] = video.h, ['demux-fps'] = video.fps or 23.976, ['dolby-vision-profile'] = video.dovi}}
    props['chapter-list'], props['demuxer-cache-duration'] = video.chapters, video.loaded or 90
    props['file-size'], props.start, props.pid = 5e8, video.start, 4711
    for _, lang in ipairs(video.langs or {'eng'}) do table.insert(props['track-list'], {type = 'audio', lang = lang, ['demux-channel-count'] = video.channels}) end
    if video.added then table.insert(props['track-list'], {type = 'audio', lang = video.added, external = true}) end
    local begun = false   -- before that, the player only knows what the file says about itself
    local function params()
        if props.vid ~= 2 then
            return {w = video.w, h = video.h, gamma = video.hdr and 'pq' or 'bt.1886', primaries = video.hdr and 'bt.2020' or video.w < 960 and 'bt.601-525' or 'bt.709'}
        end
        local size = (video.prepared.upscaler or 'janai') == 'janai' and 2 or 1
        return {w = 1920 * size, h = 1080 * size, gamma = 'bt.1886', primaries = 'bt.709'}
    end
    local function get(k, d)
        if k == 'video-params' then return begun and params() or d end
        if k == 'video-params/gamma' then return begun and params().gamma or d end
        if k == 'current-tracks/video' then
            for _, t in ipairs(begun and props['track-list'] or {}) do if t.type == 'video' and t.id == props.vid then return t end end
            return d
        end
        if k == 'current-tracks/audio' and video.atmos then return {type = 'audio', id = 1, codec = 'truehd', ['demux-channel-count'] = video.channels} end
        if props[k] == nil then return d end
        return props[k]
    end
    local function add(path, title)
        props.added = path:gsub('%%%d+%%', ''):gsub(dir:gsub('\\', '/'):gsub('%p', '%%%0'), '')
        table.insert(props['track-list'], {type = 'video', id = 2, external = true, title = title, ['demux-w'] = 3840, ['demux-h'] = 2160, ['demux-fps'] = video.prepared.motion ~= '1' and 48 or video.fps or 23.976})
    end
    local function ask(k, d)   -- like the real player: for what it does not know, it gives what was asked for in that case, and why
        local v = get(k)
        if v == nil then return d, 'property unavailable' end
        return v
    end
    local mock = {get_property = ask, set_property_number = function(k, v) props[k] = v end, get_time = function() return clock end,
        osd_message = function(text) props.message = text end,
        commandv = function(...)
            local args = {...}
            if args[1] == 'seek' then
                if args[3] == 'relative+exact' then props.back = (props.back or 0) + 1 else props.command, props['time-pos'] = table.concat(args, ' '), args[2] end
                props.arrives = clock + 0.3
                events.seek()
            elseif args[1] == 'loadfile' then props.opened = args[2]
            elseif args[1] == 'vf-command' then props.dropped = args[4] return true
            elseif args[1] == 'load-script' then props.script = args[2]
            elseif args[1] == 'video-add' then add(args[2], args[4]) props.vid = 2
            elseif args[1] == 'video-remove' then table.remove(props['track-list']) props.added = nil
            elseif args[1] == 'af' and args[2] == 'add' then table.insert(props.af, {label = args[3]:match('^@(%w+):')})
            elseif args[1] == 'af' and args[2] == 'remove' then for i, f in ipairs(props.af) do if '@'..f.label == args[3] then table.remove(props.af, i) end end end
        end,
        command_native = function() return 'C:/Stremio/' end, abort_async_command = function(answer) answer.at, answer.give = clock, answer.stop end,
        command_native_async = function(command, done)
            if command[1] == 'video-add' then
                add(command[2], command[4])
                return done(true)
            elseif has(command.args[2], 'grain.py') then
                props.grains = (props.grains or 0) + 1
                return done(true, {stdout = video.grain and utils.format_json({grain = video.grain * 2, level = video.grain}) or '{"grain": null, "level": 0}'})
            elseif has(command.args[1], 'AtmosBridge.exe') then
                return {}
            elseif (command.args[3] or ''):find('together.py', 1, true) then
                props.together = table.concat(command.args, ' ')
                return {}
            elseif (command.args[3] or ''):find('update.py', 1, true) then
                return {}
            elseif command.args[2] == '--inside' then
                props.inside = (props.inside or '')..command.args[1]:match('[^/\\]+$')..' '..command.args[3]..' '
                return
            elseif has(command.args[2], 'prepare.py') then
                props.prepare = table.concat(command.args, ' ', 3)
                return
            end
            local known = video.animated ~= nil and utils.format_json({animated = video.animated, parts = video.parts or {}}) or 'no such title'
            if has(command.args[2], 'songs.py') then
                local what, kind, given = command.args[3], command.args[4], utils.parse_json(command.args[11])
                props.songs, props.given = (props.songs or '')..what..' '..kind..' ', given
                local songs = video.songs or {find = given}   -- nobody speaks in what is listed
                known = utils.format_json({[kind] = (songs[what] or {})[kind], offer = what == 'find' and songs.offer or nil, new = what == 'find' and songs.new or nil})
                if songs.broken then known = 'Traceback' end
            elseif has(command.args[2], 'match_audio.py') then
                known = video.match or 'no soundtracks do not match'
            else
                props.asked = command.args
            end
            answers[#answers+1] = {at = clock + (has(command.args[2], 'songs.py') and video.thinking or video.slow or 0), give = function() done(true, {stdout = known}) end,
                stop = function() props.stopped = true done(true, {stdout = '', killed_by_us = true}) end}
            return answers[#answers]
        end,
        get_property_native = ask, get_property_number = function(k, d) if type(get(k)) == 'number' then return get(k) end return d, 'property unavailable' end, get_property_bool = ask,
        set_property_bool = function(k, v) props[k] = v end,
        set_property_native = function(k, v) if k == 'vf' then props.chain = '' end props[k] = v return true end,
        set_property = function(k, v)
            if k == 'user-data/stremio-video/tell' then for part, value in pairs(utils.parse_json(v)) do props.parts[part] = value end end   -- as page.js puts them together
            if k == 'deinterlace' then   -- frames that were deinterlaced no longer say that they were not
                props['deinterlace-active'] = v == 'auto' and video.interlaced
                props['video-frame-info/interlaced'] = video.interlaced and v ~= 'auto'
            end
            if k ~= 'vf' then props[k] = v return true end
            props.chain, props[k] = v, {}
            for label in v:gmatch('@(sv%d):') do table.insert(props[k], {label = label}) end
            return true
        end,
        create_osd_overlay = function() return {update = function(self) if not self.hidden then drawing = self.data end end, remove = function() drawing = nil end} end,
        register_script_message = function(k, f) events['message '..k] = f end, get_script_name = function() return 'video' end,
        register_event = function(k, f) local before = events[k] events[k] = before and function() before() f() end or f end,
        observe_property = function(k, _, f) observed[k] = f end, add_hook = function(when, priority, f) if when == 'on_preloaded' then hooks[#hooks+1] = {priority = priority, f = f} else props.fails = f end end,
        add_timeout = function(wait, f) local t = {at = clock + wait, f = f} timeouts[#timeouts+1] = t t.kill = function() t.f = nil end return t end,
        add_periodic_timer = function(every, f)
            if every == 0.01 then   -- until the first filter listens
                local t = {at = clock + 0.05, f = f} timeouts[#timeouts+1] = t t.kill = function() t.f = nil end return t
            end
            local t, before = {on = true}, periodic[every]
            periodic[every] = function() if before then before() end if t.on then f() end end
            t.stop, t.resume = function() t.on = false end, function() t.on = true end t.kill = t.stop
            return t
        end}
    package.loaded.mp = mock
    package.loaded['mp.utils'] = {format_json = utils.format_json, parse_json = utils.parse_json,
        join_path = utils.join_path, file_info = function(path)
            if path:match('AtmosBridge%.exe$') then return video.atmos
            elseif path:match('engine$') then return portable or nil elseif path:match('extra$') or path:match('videojanai$') or path:match('add%-on.txt$') then return video.extra
            elseif path:match('%.flac$') then return video.flac ~= false or nil end
            return utils.file_info(path)
        end}
    dofile(dir..'video.lua')
    table.sort(hooks, function(a, b) return a.priority < b.priority end)
    props.jump = function(to) props['time-pos'], props.arrives = to, clock + 0.3 events.seek() end
    -- What page.js says, and what it gets to know.
    local said = {}
    props.says = function(what, more)
        said[#said+1] = more or {}
        said[#said].what, said[#said].n = what, #said
        observed['user-data/stremio-video/ask'](nil, utils.format_json({page = 'a', list = said}))
        return props.told()
    end
    props.parts = {}
    props.told = function() return props.parts end
    props.event = function(name, more) events[name](more) end
    props.bridge = function(on) props['user-data/atmosbridge-ready'] = on observed['user-data/atmosbridge-ready']() end
    props.resize = function(w) props['osd-dimensions'] = {w = w, h = w * 9 / 16, ml = 0, mr = 0} observed['osd-dimensions']() end
    local function due()
        for i = #answers, 1, -1 do if answers[i].at <= clock then table.remove(answers, i).give() end end
        for i = 1, #timeouts do local t = timeouts[i] if t.f and t.at <= clock then local f = t.f t.f = nil f() end end
        if props.empties and props.empties <= clock then
            props.empties, props.vf, props.chain = nil, {}, ''
            observed.vf('vf', {})
        end
        if props.arrives and props.arrives <= clock then props.arrives = nil events['playback-restart']() end
    end
    local function watch(seconds, drops)   -- drops: frames dropped per second
        for _ = 1, seconds * 10 do
            clock = clock + 0.1
            if video.prepared and not props['core-idle'] and not props.arrives then props['time-pos'] = (props['time-pos'] or 0) + 0.1 end
            due()
            periodic[0.1]() periodic[0.03]() periodic[1/60]()
            if periodic[0.2] and math.floor(clock * 10 + 0.5) % 2 == 0 then periodic[0.2]() end
            if math.floor(clock * 10 + 0.5) % 10 == 0 then props['frame-drop-count'] = props['frame-drop-count'] + (drops or 0) periodic[1]() end
        end
        return props.chain or '', shown.eased
    end
    local function open_video()
        -- Another file has its own tracks. But the player keeps the number of the one that was chosen, also when the new file lacks that.
        begun, props.added, props.arrives, props.empties = false, nil, clock + 0.5, video.empties and clock + video.empties
        for i, t in ipairs(props['track-list']) do if t.type == 'video' and t.external then table.remove(props['track-list'], i) break end end
        props['time-pos'] = tonumber((video.start or '0'):match('[%d.]+'))
        for _, hook in ipairs(hooks) do hook.f({defer = function() end, cont = function() end}) end
        props.first = props.chain or ''   -- what is there before the first picture
        events['file-loaded']()
        watch(0.2)
        begun, props.vid = true, tonumber(props.vid) or 1
        observed['video-params']('video-params', params())
        watch(video.wait or 4)
    end
    open_video()
    local function press(key, wait)   -- "E", or the number of a key in menu.lua
        if key == 'E' then keys[0x45] = true else queue[1] = key end
        periodic[0.03]() keys[0x45] = nil periodic[0.03]()
        watch(wait or 1)
        return drawing or ''
    end
    return shown.preset, props.chain or '', props, watch, press, function() props.chain = nil events['end-file']() props.vf = {} open_video() return props.chain or '' end
end
local function check(label, ok, got)
    if not ok then failed = failed + 1 end
    print((ok and 'ok   ' or 'FAIL ')..label..(ok and '' or '  got: '..tostring(got)))
end

local hd, uhd = {w = 1920, h = 800}, {w = 3840, h = 2160, hdr = true}
local n, c, p = play(hd)
check('live 1080p: RIFE x2 and FSRCNNX', n == 'live1080' and has(c, 'multi=2,scene=1') and has(p['glsl-shaders'][1] or '', 'FSRCNNX'), n..' '..c)
check('with everything in place before the first picture', p.first == c and not p.command and not p.back, p.first)
_, c = play(hd, 'live', function(s) s.live1080.upscaler = 'rtx' end) check('RTX runs after RIFE, which leaves it no more than 10 bits', has(c, 'multi=2,scene=1,ten=1"') and has(c, 'd3d11vpp=scale=2:scaling-mode=nvidia'), c)
_, c = play(hd, 'live', function(s) s.live1080.upscaler, s.live1080.motion = 'rtx', 1 end) check('alone, it needs nothing else', c == '@sv1:d3d11vpp=scale=2:scaling-mode=nvidia', c)
n, c, p = play({w = 1440, h = 1080, langs = {'jpn'}})
check('unknown title: Japanese audio picks anime 1080p', n == 'anime1080' and has(c, 'multi=2') and has(p['glsl-shaders'][1] or '', 'FSRCNNX') and not has(c, 'd3d11vpp') and p.deband, n..' '..c)
n = play({w = 1920, h = 1080, langs = {'eng', 'ja-JP'}}) check('unknown title: dual audio is anime', n == 'anime1080', n)
n = play({w = 1920, h = 1080, langs = {'eng', 'jpn', 'fre'}}) check('unknown title: many dubs is live action', n == 'live1080', n)
n = play({w = 3840, h = 2160, langs = {'jpn', 'fre'}, added = 'eng'}) check('unknown title: added English changes nothing', n == 'anime4k', n)
n = play({w = 1920, h = 1080, animated = true}) check('the genre finds an English cartoon', n == 'anime1080', n)
n = play({w = 1920, h = 1080, animated = false, langs = {'jpn'}}) check('the genre finds a Japanese film', n == 'live1080', n)
local watch, press, again
n, c, p, watch, _, again = play({w = 1920, h = 1080, animated = true, slow = 2, wait = 1}) check('until the genre is known, the languages count', n == 'live1080' and has(p.first, 'multi=2'), n..' '..c)
watch(2) check('then the genre', shown.preset == 'anime1080', shown.preset) again() check('which is remembered', genres == '{"A Film":true}' and shown.preset == 'anime1080', genres)
n, c = play(uhd) check('4K live action untouched by default', n == 'live4k' and c == '', n..' '..c)
n, c = play({w = 3840, h = 1600, hdr = true, langs = {'jpn'}}) check('4K HDR anime: motion only', n == 'anime4k' and has(c, 'multi=2') and not has(c, 'd3d11vpp'), n..' '..c)
n = play(hd, 'anime') check('manual anime overrides audio', n == 'anime1080', n)
n, c, p = play(hd, 'off')
check('off leaves Stremio as it was', n == 'off' and c == '' and p.deband and p['glsl-shaders'][1] == 'own.glsl' and p.deinterlace == 'no', n..' '..c)
n, c = play({w = 1920, h = 1080, fresh = true}) check('works before any setting was changed', n == 'live1080' and has(c, 'multi=2'), n..' '..c)
local function three(s) s.live1080.motion = 3 end
_, _, p = play(hd, 'live', three, true) check('portable engine: its own filters', has(p['glsl-shaders'][1] or '', 'engine/fsrcnnx.glsl'), (p['glsl-shaders'] or {})[1])
_, c = play({w = 3840, h = 1600}, 'anime', nil, true) check('portable engine: no smooth motion in 4K', c == '', c)
_, c, p = play({w = 1920, h = 1080, fps = 59.94}) check('60 fps is upscaled, not interpolated', c == '' and has(p['glsl-shaders'][1] or '', 'FSRCNNX'), c)
_, c, p = play({w = 1920, h = 1080, hdr = true}, 'live', function(s) s.live1080.upscaler = 'rtx' end) check('1080p HDR is not upscaled, once the player knows that it is HDR', has(p.first, 'd3d11vpp') and not has(c, 'd3d11vpp') and has(c, 'multi=2'), c)
_, c = play({w = 3840, h = 2160, hdr = true, dovi = 5}, 'anime') check('Dolby Vision profile 5 is worked in first', has(c, 'apply_dolbyvision=1') and has(c, 'multi=2') and c:find('libplacebo') < c:find('vapoursynth'), c)
_, c = play({w = 3840, h = 2160, hdr = true, dovi = 8}, 'anime') check('Dolby Vision 8 uses HDR10 layer', has(c, 'format=dolbyvision=no'), c)
_, c, p = play(hd, 'live', function(s) s.live1080.upscaler = 'fsrcnnx' s.live1080.motion = 1 end)
check('FSRCNNX shader, no filters', c == '' and has(p['glsl-shaders'][1] or '', 'FSRCNNX'), c)
_, c = play(hd, 'live', function(s) s.live1080.upscaler = 'none' s.live1080.hdr = true s.live1080.motion = 3 end)
check('3x motion and RTX HDR', has(c, 'multi=3') and has(c, 'd3d11vpp=nvidia-true-hdr=yes'), c)

n, c, p = play({w = 720, h = 480}, 'anime', function(s) s.sd = nil end)
check('old shows have a preset, also with older settings', n == 'sd' and has(c, 'multi=2') and has(p['glsl-shaders'][1] or '', 'FSRCNNX') and p.deinterlace == 'auto', n..' '..c)
_, c, p = play({w = 640, h = 480, fps = 29.97, interlaced = true}, 'live', function(s) s.sd.upscaler = 'rtx' end)
check('interlaced: made smooth by deinterlacing alone', not has(c, 'multi=') and has(c, 'scale=4:scaling-mode=nvidia') and p.deinterlace == 'auto', c)
_, c = play({w = 640, h = 272}, 'live', function(s) s.sd.upscaler = 'rtx' end) check('RTX is never asked for 1088 lines', has(c, 'scale=3.5:'), c)

local both = function(s) s.live1080.upscaler = 'rtx' s.live1080.motion = 3 end
_, _, _, watch = play(hd, 'live', both)
c = watch(60, 1) check('a few dropped frames change nothing', has(c, 'multi=3'), c)
c = watch(9, 10) check('stuttering lowers motion one step', has(c, 'multi=2') and has(c, 'nvidia'), c)
c = watch(9, 10) check('still stuttering turns motion off', not has(c, 'multi=') and has(c, 'nvidia'), c)
local _, eased = watch(9, 10) check('then upscaling, and says so', eased == 'smooth motion and upscaling turned off', eased)
_, _, p, watch = play(hd, 'live', both) p['core-idle'] = true
c = watch(60, 10) check('pausing or buffering is not stuttering', has(c, 'multi=3'), c)
_, _, _, watch = play(hd, 'live', function(s, all) both(s) all.protect = false end)
c = watch(60, 10) check('protection can be turned off', has(c, 'multi=3'), c)

_, c, p, watch, press, again = play(uhd, 'anime') check('4K smooth motion starts in full', has(c, 'multi=2,scene=1"'), c)
c, eased = watch(9, 10) check('stuttering in 4K first makes it lighter', has(c, 'multi=2,scene=1,size=1080') and has(eased or '', 'lighter'), c)
c = again() check('the next video starts that way', has(c, 'size=1080'), c)
c, eased = watch(9, 10) check('still stuttering turns it off', c == '' and eased == 'smooth motion turned off', eased)
c = again() check('but only for that video', has(c, 'size=1080'), c)
local all = utils.parse_json(stored) all.night = true stored = utils.format_json(all) c = watch(2)
check('another setting does not undo it', has(c, 'size=1080') and p.af[1].label == 'svnight', c)
all.presets.anime4k.deband = false stored = utils.format_json(all) c = watch(2) check('a new picture setting does', has(c, 'multi=2') and not has(c, 'size'), c)

local mine = function(_, everything) everything.shows = {['My Show'] = {mode = 'anime', presets = {anime1080 = {motion = 3, upscaler = 'none'}}}} end
n, c = play({w = 1920, h = 1080, title = 'My Show - Part 1 - The End (2x13)'}, 'auto', mine)
check('a show uses its own settings', n == 'anime1080' and has(c, 'multi=3'), n..' '..c)
n, c = play({w = 1920, h = 1080, title = 'My Shower'}, 'auto', mine) check('other titles do not', n == 'live1080' and has(c, 'multi=2'), n..' '..c)

local loud = function(_, everything) everything.night = true everything.surround = true end
local function sounds() local out = {} for _, f in ipairs(p.af) do out[#out+1] = f.label end return table.concat(out, ' ') end
_, _, p = play(hd, 'live', loud) check('stereo sound gets night mode only', sounds() == 'svnight', sounds())
_, _, p, watch = play({w = 1920, h = 800, channels = 6}, 'live', loud) check('5.1 also surround, before night mode', sounds() == 'svsurround svnight', sounds())
all = utils.parse_json(stored) all.surround = false stored = utils.format_json(all) watch(2) check('and back', sounds() == 'svnight', sounds())
_, _, p = play({w = 1920, h = 800, channels = 8, sound = 'spdif-truehd'}, 'live', loud)
check('passthrough is left alone', sounds() == '' and shown.night_blocked == true, sounds())

_, _, p, watch, press = play({w = 1920, h = 1080, channels = 8, atmos = true, langs = {'jpn'}, title = 'My Show - One (1x01)'}, 'anime', function(_, everything) loud(_, everything) everything.atmos = true end)
c = press('E') check('Atmos waits for Windows: surround as before, and the menu says what to do', sounds() == 'svsurround svnight' and has(c, 'Dolby Atmos') and has(c, 'Headphone surround'), sounds()..c) press('E')
p.bridge(true) watch(1) c = press('E')
check('with Atmos, the other surround is out of the way', sounds() == 'svnight' and has(c, 'Dolby Atmos') and has(c, 'Night mode') and not has(c, 'Headphone surround'), sounds()..c) press('E')
p.bridge(false) watch(1) check('and back when Windows has it no more', sounds() == 'svsurround svnight', sounds())

local intro = {w = 1920, h = 1080, animated = true, parts = {intro = {{30, 120}}, ending = {{1300, 1400}}}, title = 'My Show - One (1x01)'}
_, _, p, watch, press, again = play(intro) p['time-pos'] = 29 watch(1) check('nothing is skipped before the intro', not has(p.command or '', 'seek'), p.command)
p['time-pos'] = 31 watch(0.1) check('the intro is skipped', p.command == 'seek 120 absolute+exact' and has(drawing, 'Intro skipped') and has(drawing, 'Go back'), p.command)
watch(1) c = press('E') check('E goes back to where it was', p.command == 'seek 31 absolute+exact' and c == '', p.command)
c = press('E') check('and is then the key of the menu again', has(c, 'Sharpen to 4K') and p.command == 'seek 31 absolute+exact', p.command) press('E')
again() p['time-pos'], p.command = 31, nil watch(9) c = press('E') check('also when nobody wanted to go back', has(c, 'Sharpen to 4K') and p.command == 'seek 120 absolute+exact', p.command) press('E')
again() p['time-pos'] = 31 watch(0.1)
p.jump(35) p.command = nil watch(3) check('going back to it works', p.command == nil, p.command)
again() p['time-pos'] = 31 watch(1) check('the next time it is skipped again', p.command == 'seek 120 absolute+exact', p.command)
p['time-pos'] = 1301 watch(1) check('an ending with nothing after it: just before the end', p.command == 'seek 1398 absolute+exact' and has(drawing, 'Outro skipped'), p.command)
_, _, p, watch = play(intro, 'auto', function(_, everything) everything.skip = false end) p['time-pos'] = 31 watch(2)
check('unless that is off, and then nobody is asked', p.command == nil and p.asked[5] == 'genre' and not p.songs, p.asked[5])
local function tuned(new) local video = {} for k, v in pairs(intro) do video[k] = v end for k, v in pairs(new) do video[k] = v end return video end
_, _, p, watch = play(tuned {songs = {find = {intro = {{40.5, 130.5}}}}}) p['time-pos'] = 35 watch(1)
check('the song is more exact than the list', p.songs == 'find intro find ending ' and p.given.intro[1][1] == 30 and p.command == nil, p.command)
p['time-pos'] = 41 watch(1) check('and is skipped', p.command == 'seek 130.5 absolute+exact', p.command)
_, _, p, watch, _, again = play(tuned {thinking = 6, songs = {find = {intro = {{0.5, 90}}}}, parts = {intro = {{0, 97}}}}) p['time-pos'] = 1 watch(1.5)
check('the list waits for that answer', p.command == nil, p.command) watch(3) check('and then the exact time counts', p.command == 'seek 90 absolute+exact', p.command)
p.songs = nil again() check('opened again, it is looked up again', has(p.songs or '', 'find intro'), p.songs)
_, _, p, watch = play(tuned {loaded = 30, songs = {new = true, offer = {ending = {{1300, 1400}}}, learn = {ending = {{1290, 1380}}}}}) watch(2)
check('only the intro cannot wait until enough is loaded', p.songs == 'find intro ', p.songs)
p['demuxer-cache-duration'] = 90 watch(5) p['time-pos'] = 1291 watch(1)
check('what is learned then helps this episode too', p.songs == 'find intro find ending learn intro learn ending ' and p.command == 'seek 1380 absolute+exact', p.songs..tostring(p.command))
p['time-pos'], p.command = 1381, nil watch(1) check('instead of what was offered before', p.command == nil and has(drawing, 'Go back'), drawing)
_, _, p, watch = play(tuned {thinking = 6}) watch(4) p['demuxer-cache-duration'] = 3 watch(1.5)
check('the video needs the connection itself: not now', p.songs == 'find intro find ending ' and p.stopped, p.songs) watch(5)
check('and only once enough is loaded', p.songs == 'find intro find ending ', p.songs) p['demuxer-cache-duration'] = 90 watch(8) p['time-pos'] = 1301 watch(1)
check('again', p.songs == 'find intro find ending find ending ' and p.command == 'seek 1398 absolute+exact', p.songs..tostring(p.command))
_, _, p, watch = play(tuned {thinking = 3, loaded = 1}) p['demuxer-cache-idle'] = true watch(8)
check('a file on this PC needs no buffer', p.songs == 'find intro find ending ' and not p.stopped, p.songs)
_, _, p, watch = play(tuned {songs = {find = {intro = {{30, 70}, {90, 120}}}}}) p['time-pos'] = 31 watch(1)
check('someone speaks in the middle of the song: up to there', p.command == 'seek 70 absolute+exact', p.command)
p['time-pos'] = 91 watch(1) check('and from there', p.command == 'seek 120 absolute+exact', p.command)
_, _, p, watch, press = play(tuned {songs = {broken = true}}) p['time-pos'] = 31 watch(1)
check('it could not listen: only offered', p.command == nil and has(drawing, 'Intro') and has(drawing, 'Skip'), p.command) press('E') check('with E', p.command == 'seek 120 absolute+exact', p.command)
_, _, p, watch, _, again = play(intro) p.path, p.songs = 'http://127.0.0.1:11470/'..('a1'):rep(20)..'/3', nil again() p['time-pos'] = 31 watch(1)
check('a torrent too', p.songs == nil and p.command == nil and has(drawing, 'Skip'), p.songs)
local function only(kind) return function(_, everything) everything['skip_'..kind] = false end end
_, _, p, watch = play(intro, 'auto', only('intro')) p['time-pos'] = 31 watch(1) check('outros only', p.command == nil and p.songs == 'find ending ', p.songs)
p['time-pos'] = 1301 watch(1) check('are skipped', p.command == 'seek 1398 absolute+exact', p.command)
_, _, p, watch = play(intro, 'auto', only('ending')) p['time-pos'] = 1301 watch(1) check('intros only', p.command == nil and p.songs == 'find intro ', p.songs)
all = utils.parse_json(stored) all.skip_ending = true stored = utils.format_json(all) watch(3)
check('turned on while it plays', p.command == 'seek 1398 absolute+exact' and p.songs == 'find intro find ending ', p.songs)
local list = {{title = 'Intro', time = 0}, {title = 'Opening', time = 50}, {title = 'Part A', time = 140}, {title = 'ED1', time = 1200}, {title = 'Preview', time = 1290}}
_, _, p, watch = play(tuned {chapters = list}) p['time-pos'] = 31 watch(1) check('named chapters win, and what comes before the opening stays', p.command == nil and p.given.named.intro and p.given.named.ending, p.command)
p['time-pos'] = 51 watch(1) check('the opening chapter is skipped', p.command == 'seek 140 absolute+exact', p.command)
p['time-pos'] = 1201 watch(1) check('and the one of the ending', p.command == 'seek 1290 absolute+exact', p.command)
-- Without names: the chapters of a real episode, whose list had a wrong second intro.
local function nameless(...) local out = {} for i, at in ipairs({...}) do out[i] = {title = ('Chapter %02d'):format(i), time = at} end return out end
local doubtful = {intro = {}, ending = {{1300, 1400}}, maybe = {intro = {{42.6, 132.2}, {236.2, 296}}}}
_, _, p, watch = play(tuned {chapters = nameless(0, 41.75, 132, 872, 1290, 1380), parts = doubtful}) p['time-pos'] = 237 watch(1)
check('what the list is not sure of is not skipped', p.command == nil, p.command)
p['time-pos'] = 42 watch(1) check('a chapter of a minute and a half is the opening of an anime', p.command == 'seek 132 absolute+exact', p.command)
p['time-pos'] = 1291 watch(1) check('or the ending', p.command == 'seek 1380 absolute+exact', p.command)
_, _, p, watch = play(tuned {chapters = nameless(0, 90, 180, 800), parts = {}}) p['time-pos'] = 91 watch(1)
check('unless there are two', p.command == nil and has(p.songs or '', 'find intro'), p.command)
_, _, p, watch = play(tuned {chapters = nameless(0, 90, 180, 800), parts = {intro = {{91.5, 178}}}}) p['time-pos'] = 90.5 watch(1)
check('then the list says which, and the chapter when', p.command == 'seek 180 absolute+exact', p.command)
_, _, p, watch = play(tuned {chapters = nameless(0, 30, 135, 800), parts = {maybe = {intro = {{31, 134}, {230, 300}}}}}) p['time-pos'] = 231 watch(1)
check('of two listed ones', p.command == nil, p.command) p['time-pos'] = 30.5 watch(1) check('the one that chapters confirm counts', p.command == 'seek 135 absolute+exact', p.command)
_, _, p, watch = play(tuned {chapters = nameless(0, 60, 135, 800), parts = {intro = {{200, 290}}}}) p['time-pos'] = 201 watch(1)
check('a listed one that no chapter confirms does not', p.command == nil, p.command)
_, _, p, watch = play(tuned {chapters = nameless(0, 60, 135, 800), parts = {intro = {{200, 290}}}, songs = {find = {intro = {{201, 289}}}}}) p['time-pos'] = 202 watch(1)
check('unless its song is there', p.command == 'seek 289 absolute+exact', p.command)
-- Another real episode: scenes with credits instead of the usual opening and ending, the first of them told from the chapters, the other from its end.
local special = {chapters = nameless(0, 236.15, 296.05, 671, 1260.4, 1380), parts = {intro = {}, ending = {{1319.3, 1380.6}}, maybe = {intro = {{65.6, 152}, {236.9, 296.1}}}}}
_, _, p, watch, press = play(tuned(special)) p['time-pos'] = 66 watch(1) check('a listed one of the next episode is ignored', p.command == nil, p.command)
p['time-pos'] = 237 watch(1) check('its own is not', p.command == 'seek 296.05 absolute+exact', p.command)
p['time-pos'] = 1320 watch(1) check('one end near a chapter will do where the list is sure', p.command == 'seek 1380 absolute+exact', p.command)
special.songs = {offer = {intro = {{236.9, 296.05}}, ending = {{1319.3, 1380}}}}
_, _, p, watch, press = play(tuned(special)) p['time-pos'] = 237 watch(1)
check('where it is not certain, it plays', p.command == nil and has(drawing, 'Intro') and has(drawing, 'Skip'), p.command)
p['time-pos'] = 239 press('E') check('and E skips it', p.command == 'seek 296.05 absolute+exact' and has(drawing, 'Intro skipped'), p.command)
press('E') check('or goes back', p.command == 'seek 239 absolute+exact' and not drawing, p.command)
p['time-pos'] = 1320 watch(12) check('the ending too', p.command == 'seek 239 absolute+exact' and not drawing, p.command)
c = press('E') check('after a while, E is the key of the menu again', has(c, 'Sharpen to 4K') and p.command == 'seek 239 absolute+exact', p.command) press('E')
_, _, p, watch = play(tuned {chapters = nameless(0, 300, 600, 900), parts = {intro = {{200, 290}}}}) p['time-pos'] = 201 watch(1)
check('or the chapters are only there every few minutes', p.command == 'seek 290 absolute+exact', p.command)
_, _, p, watch = play(tuned {animated = false, chapters = nameless(0, 60, 150, 800), parts = {intro = {{200, 230}}}}) p['time-pos'] = 61 watch(1)
check('in real footage, a scene can last a minute and a half', p.command == nil, p.command)
p['time-pos'] = 201 watch(1) check('and the opening need not be a chapter', p.command == 'seek 230 absolute+exact', p.command)
_, _, p, watch = play(tuned {title = 'A Film', chapters = list, parts = {}}) p['time-pos'] = 51 watch(1) check('films are never skipped through', p.command == nil and not p.songs, p.command)

local best = {w = 1920, h = 1080, animated = true, extra = true, title = 'My Show - One (1x01)'}
local function janai(s) s.anime1080.upscaler, s.anime1080.motion = 'janai', 1 end
_, c, p, watch = play(best, 'auto', janai) check('AnimeJaNai, and no other upscaler', has(c, ':buffered-frames=2:user-data="upscale=1"') and p['glsl-shaders'][1] == 'own.glsl', c)
c, eased = watch(9, 10) check('stuttering: a lighter one', c == '' and has(p['glsl-shaders'][1], 'FSRCNNX') and eased == 'lighter upscaling', eased)
_, eased = watch(9, 10) check('then none', eased == 'upscaling turned off', eased)
local function smooth(s) janai(s) s.anime1080.motion = 2 end
_, c, p, watch = play(best, 'auto', smooth) check('together with smooth motion', has(c, '"multi=2,scene=1,upscale=1"') and p['glsl-shaders'][1] == 'own.glsl', c)
c, eased = watch(9, 10) check('stuttering: without that first', has(c, '"upscale=1"') and eased == 'smooth motion turned off', eased)
_, c, p = play(best, 'auto', function(s) janai(s) s.anime1080.motion = 3 end) check('72 a second are too many', has(c, '"multi=3,scene=1"') and has(p['glsl-shaders'][1], 'FSRCNNX'), c)
local fast = {} for k, v in pairs(best) do fast[k] = v end fast.fps = 59.94
_, c = play(fast, 'auto', smooth) check('60 are not, without more in between', has(c, '"upscale=1"'), c)
_, c, p = play({w = 1920, h = 1080, animated = true}, 'auto', janai) check('not without its files', c == '' and has(p['glsl-shaders'][1], 'FSRCNNX'), c)
for _, w in ipairs({1920, 3840}) do
    _, c = play({w = w, h = w / 16 * 9, animated = false, extra = true}, 'auto', function(s) s.live4k.motion = 2 end) check('film gets its own smooth motion', has(c, 'multi=2,scene=1,film=1"'), c)
end
local function clean(s) for _, preset in pairs(s) do preset.noise, preset.motion = 2, 1 end s.anime1080.upscaler = 'fsrcnnx' end
_, c, p, watch = play(best, 'auto', clean) check('the best noise removal alone, with the many earlier frames that it needs', has(c, ':concurrent-frames=12:buffered-frames=6:user-data="noise=2"'), c)
c, eased = watch(9, 10) check('stuttering: a lighter one first', has(c, ':buffered-frames=2:user-data="noise=2,quick=1"') and eased == 'lighter noise removal', eased)
c, eased = watch(9, 10) check('then none of that', c == '' and eased == 'noise removal turned off', eased)
_, c = play(best, 'auto', function(s) janai(s) s.anime1080.noise = 1 end) check('also with the best upscaler', has(c, ':buffered-frames=6:user-data="noise=1,upscale=1"'), c)
_, c = play(best, 'auto', function(s) clean(s) s.anime1080.motion, s.anime1080.upscaler = 2, 'rtx' end) check('or with smooth motion', has(c, ':buffered-frames=6:user-data="noise=2,multi=2,scene=1,ten=1"'), c)
_, c = play(best, 'auto', function(s) janai(s) s.anime1080.hdr = true end) check('RTX HDR after the best upscaler', has(c, '"upscale=1,ten=1"') and has(c, 'd3d11vpp=nvidia-true-hdr=yes'), c)
_, c = play(best, 'auto', function(s) smooth(s) s.anime1080.noise = 1 end) check('with both: the lighter one', has(c, ':buffered-frames=2:user-data="noise=1,quick=1,multi=2,scene=1,upscale=1"'), c)
local film = {w = 3840, h = 2160, hdr = true}
local function calmed(p, strength) return has(p['glsl-shaders'][1], 'noise.glsl') and has(p['glsl-shader-opts'], 'sigma='..strength) end
_, c, p, watch, press = play(film, 'live', clean)
check('in 4K, the graphics card does it alone, one picture late', c == '@sv1:lavfi=[setpts=PTS-0.041708/TB]' and c == p.first and calmed(p, 200), c)
check('and 4K pictures stay inside it', p.hwdec == 'd3d11va,auto-copy' and shown.playing.live == true, p.hwdec)
p.jump(60) watch(1) local before = p['glsl-shader-opts'] p.pause = true p.jump(90) watch(1) check('paused, a jump draws twice: the first time still shows the picture before it', p['glsl-shader-opts'] ~= before and calmed(p, 200), before)
before = p['glsl-shader-opts'] p.jump(120) watch(1) check('each jump does', p['glsl-shader-opts'] ~= before and calmed(p, 200), before) p.pause = false
p.resize(960) c = watch(1) check('it rests in a small window', c == '' and p['glsl-shaders'][1] == 'own.glsl' and p.hwdec == 'd3d11va,auto-copy', c) p.resize(3840) watch(1)
c = press('E') check('the menu offers it', has(c, 'Remove noise and grain') and has(c, 'Strong'), c) press(ESC)
c, eased = watch(9, 10) check('and stutter protection turns it off', c == '' and p['glsl-shaders'][1] == 'own.glsl' and eased == 'noise removal turned off', eased)
_, c, p = play(film, 'live', function(s) s.live4k.noise, s.live4k.motion = 1, 2 end)
check('with smooth motion, it cleans what that makes', has(c, '"multi=2,scene=1"') and has(c, 'setpts=PTS-0.020854/TB') and calmed(p, 90) and p.hwdec == 'nvdec-copy,auto-copy', c)
_, c, p = play({w = 3840, h = 2160, hdr = true, dovi = 5}, 'live', clean) check('also for Dolby Vision profile 5', calmed(p, 200) and not has(c, 'format='), c)
_, c, p = play(film, 'live', clean, true) check('and for any graphics card', calmed(p, 200), c)
_, c, p = play({w = 7680, h = 4320}, 'live', clean) check('not in 8K', c == '' and p['glsl-shaders'][1] == 'own.glsl', c)
_, _, p = play({w = 3840, h = 2160, decoding = 'no'}, 'live', clean) check('hardware decoding that is off stays off', p.hwdec == 'no', p.hwdec)
_, _, p = play({w = 3840, h = 2160}, 'off') check('and that of Stremio when all is off', p.hwdec == 'auto-copy', p.hwdec)
_, c = play({w = 1920, h = 1080}, 'live', clean) check('nor without its files', c == '', c)

-- The small window that stays on top of a game: there the improvements cannot be seen, and would make both stutter.
_, c, p, watch, press, again = play(best, 'auto', function(s) janai(s) s.anime1080.noise = 2 end) p.back, p.command = nil, nil
local large = c p.resize(960) check('in a small window, all work rests at once', not working(), aimed)
c = watch(1) check('with everything still in place', c == large and not p.back and not p.command, c)
check('so the PC may work on the next one', shown.playing.live == false and has(shown.text, 'small window'), utils.format_json(shown))
p.jump(500) check('also during a jump', not working(), aimed) watch(1) check('and after it', not working(), aimed)
_, eased = watch(20, 10) check('what a game does to it is no reason to lower anything', eased == nil and p.chain == large, eased)
p.resize(3840) check('back in a large one, it goes on', working(), aimed) watch(1) check('at once', p.chain == large and not p.back and shown.playing.live == true, p.chain)
p.resize(960) p.resize(0) p.back = nil again() check('a video that opens in a small one does not even load them', p.first == '' and p.chain == '' and has(shown.text, 'small window') and shown.playing.live == false, p.first)
c = press('E') check('the menu says why', has(c, 'Small window') and has(c, 'Best'), c) press('E')
p.resize(3840) c = watch(1) check('only in a large one', c == large and p.back == 1 and working(), c)
p.resize(960) watch(1) check('and then they stay', p.chain == large and p.back == 1 and not working(), p.chain)
_, c, p, watch = play(best, 'auto', function(s) smooth(s) s.anime1080.noise = 2 end) p.resize(960) c = watch(1)
check('smooth motion stays, without the rest', has(c, ':buffered-frames=1:user-data="multi=2,scene=1"') and working() and shown.playing.live == true, c)
for _ = 1, 5 do p.resize(3840) watch(1) p.resize(960) watch(1) end p.resize(3840) c = watch(1) check('however often that changes', has(c, '"noise=2,quick=1,multi=2,scene=1,upscale=1"'), c)
_, c, p, watch = play({w = 1280, h = 720, animated = true, extra = true}, 'auto', janai) p.resize(960) check('a small video is not much larger than that window', working(), aimed)
_, c, p, watch = play({w = 3840, h = 2160, extra = true}, 'live', function(s) s.live4k.motion = 2 end) p.resize(2000) c = watch(1) check('4K is, up to half of the screen', not has(c, 'size=1080'), c)
p.resize(1900) c = watch(1) check('and then its smooth motion takes less work', has(c, 'multi=2,scene=0,film=1,size=1080') or has(c, 'size=1080'), c)

-- The keys of the menu.
local UP, DOWN, ENTER, LEFT, RIGHT, ESC = 1, 2, 3, 4, 5, 6
local function anime() return utils.parse_json(stored).presets.anime1080 end
_, c, p, watch, press = play(best, 'auto', janai)
press('E') press(DOWN) press(RIGHT)
check('smooth motion in the menu', anime().motion == 2 and anime().upscaler == 'janai' and has(p.chain, '"multi=2,scene=1,upscale=1"'), stored)
press(LEFT) check('and off again', anime().motion == 1 and anime().upscaler == 'janai' and has(p.chain, '"upscale=1"'), stored)
press(DOWN) c = press(RIGHT) check('noise removal in the menu', has(c, 'Remove noise and grain') and has(c, 'Removes fine noise and grain.') and has(p.chain, '"noise=1,upscale=1"'), c)
press(LEFT) check('and off again', not has(p.chain, 'noise'), p.chain)
press(UP) press(RIGHT) c = press(RIGHT) check('3x leaves no time for the best upscaler', anime().motion == 3 and anime().upscaler == 'rtx' and has(c, '72 frames per second.'), stored)
press(UP) c = press(RIGHT) check('nor the other way around', anime().upscaler == 'artcnn' and anime().motion == 2 and has(p['glsl-shaders'][1], 'ArtCNN') and has(c, 'Stronger lines'), stored)
all = saves press(LEFT, 0.1) press(LEFT, 0.1) c = press(LEFT, 0.1) check('several at once: each shows', has(c, 'Plain scaling') and saves == all, saves - all)
watch(1) check('but only the last one has to begin', anime().upscaler == 'none' and saves == all + 1 and p['glsl-shaders'][1] == 'own.glsl', saves - all)
press(LEFT) check('nothing comes before the first', anime().upscaler == 'none' and saves == all + 1, stored)
press(RIGHT, 0.1) press(ESC, 0.1) check('closed right after a choice: it counts at once', anime().upscaler == 'fsrcnnx', stored) watch(1) check('and begins', has(p['glsl-shaders'][1], 'FSRCNNX'), p['glsl-shaders'][1])
card = 'AMD Radeon RX 7800 XT'
_, c, p, watch, press = play(best, 'auto', janai) c = press('E') check('RTX Video only with an RTX card', has(c, 'Bold') and not has(c, 'Clean'), c)
press(DOWN) press(RIGHT) press(RIGHT) check('3x without one: no upscaler', anime().motion == 3 and anime().upscaler == 'none', stored)
check('and its own way to decode', p.hwdec == 'auto-copy', p.hwdec)
card = 'NVIDIA GeForce RTX 4080'
_, c, p, watch, press = play(best, 'auto', smooth) watch(9, 10) c = press('E') check('the menu says what stutter protection did', has(c, 'It stuttered: smooth motion turned off'), c)
press(DOWN) press(RIGHT) c = press(9) check('and choosing it again is a new try', has(p.chain, 'multi=2') and has(c, 'Anime 1080p') and not has(c, 'stuttered'), c) press(ESC)

-- Stremio's ways. It empties the filter list once, half a second after the video opened or later.
local from = {w = 1920, h = 1080, animated = true, start = '+100', title = 'My Show - One (1x01)'}
local function opened(new) local video = {} for k, v in pairs(from) do video[k] = v end for k, v in pairs(new) do video[k] = v end return video end
_, c, p, watch = play(opened {empties = 0.1}) check('emptied before a picture shows: they are put back', has(c, 'multi=2') and not p.command and not p.back, p.command)
_, c, p = play(opened {empties = 0.4}) check('emptied while it starts: also back to the beginning', has(c, 'multi=2') and p.command == 'seek 100 absolute+exact' and not p.back, p.command)
_, c, p = play(opened {empties = 1}) check('or right after it', has(c, 'multi=2') and p.command == 'seek 100 absolute+exact' and not p.back, p.command)
_, c, p = play(opened {empties = 3}) check('later: back to the same spot', has(c, 'multi=2') and not p.command and p.back == 1, p.command)
_, _, p, watch = play(from) check('jumps have a script of their own', p.script == dir..'jump.lua', p.script)
p.jump(500) watch(1) check('a jump: what comes before it is dropped', p.dropped == 'lt(t,499.800)', p.dropped)
p.jump(1400.5) watch(1) check('but not all of the video', p.dropped == 'lt(t,1399.800)', p.dropped)
p.jump(500) watch(2)
local function late(at, n) p['time-pos'], p['frame-drop-count'] = at, p['frame-drop-count'] + n watch(0.1) return aimed end
check('one picture that came late is no reason to change anything', late(510, 1) == '-1.000 -0.500', aimed) watch(1)
check('several: the next ones are plain until it is ahead again', late(520, 4) == '520.000 520.500', aimed)
check('nothing more until then', late(520.3, 4) == '520.000 520.500', aimed) watch(1)
check('soon after that again: for longer', late(525, 4) == '525.000 526.000', aimed) watch(1) check('and longer', late(530, 4) == '530.000 532.000', aimed) watch(1)
check('later: as the first time', late(600, 4) == '600.000 600.500', aimed)
for n = 1, 10 do late(601 + n / 10, 1.4) end check('without smooth motion there are fewer to leave out', aimed == '601.300 602.300', aimed)
p.jump(300) watch(1) check('further back: as the first time', late(305, 4) == '305.000 305.500', aimed)

-- jump.lua. It must never ask the player for anything: here that would be an error.
local told, heard, sees = {}, {}, {}
local before = {package.loaded.mp, package.loaded.ffi}
package.loaded.mp = {register_event = function(k, f) heard[k] = f end, observe_property = function(k, _, f) sees[k] = f end, enable_messages = function(level) heard.level = level end}
package.loaded.ffi = {cdef = function() end, load = function() return {SetEnvironmentVariableA = function(name, value) told[name:match('^STREMIO_VIDEO_(%u+)$')] = value end} end}
dofile(dir..'jump.lua')
package.loaded.mp, package.loaded.ffi = unpack(before)
local function jumps(what, target, plain) check(what, told.TARGET == target and told.JUMP == plain, told.TARGET..' '..told.JUMP) end
local function log(prefix, text, spot) heard['log-message'] {prefix = prefix, text = text:format(spot)..'\n'} end
local function to(spot) log('mkv', 'queuing seek to %.6f', spot) log('mkv', 'execute seek (to %.6f flags 32)', spot) log('cplayer', 'hr-seek, skipping to %.6f', spot) end
heard['start-file']() sees.pause('pause', false) sees.vf('vf', '') sees.duration('duration', 1400) check('it listens to what the player does', heard.level == 'v', heard.level)
jumps('a video begins with plain pictures', '-1.000', '0.500')
to(500) jumps('a jump: nothing from before its target, then plain ones', '499.950', '0.500')
to(100) log('mkv', 'queuing seek to %.6f (cascade)', 300) jumps('to the nearest full picture: all that comes', '-1.000', '0.500')
to(-3) jumps('to before the beginning', '-0.050', '0.500')
to(1400) jumps('to the very end: the last pictures show', '1399.500', '0.500')
sees.pause('pause', true) to(700) jumps('paused: there is time for an improved one', '699.800', '0.000') sees.pause('pause', false) jumps('only then', '699.800', '0.500')
sees.vf('vf', '@sv2:vapoursynth=...:user-data="noise=2,upscale=1"') to(500) jumps('the best noise removal takes longer to begin', '499.950', '1.500')
sees.vf('vf', '@sv2:vapoursynth=...:user-data="noise=2,quick=1"') jumps('the light one does not', '499.950', '0.500')
heard['start-file']() jumps('the next video knows nothing of that', '-1.000', '0.500')

-- The app inside Stremio.
local function inside(on) local s = utils.parse_json(stored) s.inside = on stored = utils.format_json(s) end
_, _, p, watch = play(from) check('the app keeps its own window', not p.inside, p.inside) inside(true) watch(2) check('until it is told to live in Stremio', p.inside == 'Stremio Video.exe 4711 ', p.inside)
watch(5) check('once', p.inside == 'Stremio Video.exe 4711 ', p.inside) inside(false) watch(2) inside(true) watch(2) check('and again later', p.inside == ('Stremio Video.exe 4711 '):rep(2), p.inside)
_, _, p = play(from, 'auto', function(_, s) s.inside = true end) check('or together with Stremio', p.inside == 'Stremio Video.exe 4711 ', p.inside)

-- Episodes that were prepared.
local function made(new, more)
    local entry = {name = 'tt1-1-1', show = 'My Show', season = 1, episode = 1, state = 'ready', file = 'tt1-1-1.mkv', bytes = 5e8, duration = 1400, done = 1400, gaps = {}}
    for k, v in pairs(new or {}) do entry[k] = v end
    local video = {w = 1920, h = 1080, animated = true, extra = true, title = 'My Show - One (1x01)', prepared = entry}
    for k, v in pairs(more or {}) do video[k] = v end
    return video
end
local function now(entry) listed = utils.format_json({episodes = {entry}}) end
_, c, p, watch, _, again = play(made()) check('a prepared episode shows at once, without live improvements', p.added == 'later/tt1-1-1.mkv' and p.vid == 2 and c == '' and shown.prepared, p.added)
check('and the PC may work on the next one', shown.playing.live == false and shown.playing.title == 'My Show - One (1x01)', utils.format_json(shown))
p['demuxer-cache-duration'], p['time-remaining'] = 8, 1000 watch(3) check('but not while this video has to load', shown.playing.short == true, utils.format_json(shown))
p['demuxer-cache-duration'] = 90 watch(3) check('only until it has', shown.playing.short == false, utils.format_json(shown))
local function early(p) return (p.prepare or ''):gsub('^early My Show %- One %(1x01%) 1400 500000000%.?0? ', '') end
watch(60) check('which it starts by itself', early(p) == 'janai 2 0', p.prepare)
p['time-pos'] = 1300 p.prepare = nil again() check('skimmed through: it stays', p.prepare == nil, p.prepare)
_, _, p, watch, _, again = play(made()) watch(710) p['time-pos'] = 1300 watch(1) again() check('watched to the end: it can go', p.prepare == 'watched tt1-1-1', p.prepare)
local mine = made() _, _, p, _, _, again = play(mine) mine.prepared.file, mine.prepared.state = nil, 'working' now(mine.prepared) c = again()
check('the next video without a prepared picture shows its own', p.vid == 1 and has(c, 'multi=2'), p.vid)
_, _, p = play(made({bytes = 4e8}, {match = 'ok 1.500'})) check('made from another version that starts earlier', p.added == 'edl://!no_chapters;later/tt1-1-1.mkv,start=0,length=1.500;later/tt1-1-1.mkv,start=0,length=1400.000' and p.vid == 2, p.added)
_, _, p = play(made({bytes = 4e8}, {match = 'ok -2.000'})) check('or later', p.added == 'edl://!no_chapters;later/tt1-1-1.mkv,start=2.000,length=1398.000' and p.vid == 2, p.added)
_, _, p = play(made {start = 0.083}) check('a video whose picture begins later', p.added == 'edl://!no_chapters;later/tt1-1-1.mkv,start=0,length=0.083;later/tt1-1-1.mkv,start=0,length=1400.000' and p.vid == 2, p.added)
_, _, p = play(made({bytes = 4e8, start = 0.5}, {match = 'ok -2.000'})) check('both at once', p.added == 'edl://!no_chapters;later/tt1-1-1.mkv,start=1.500,length=1398.500' and p.vid == 2, p.added)
_, c, p = play(made {bytes = 4e8}) check('or that does not fit: the usual improvements', not p.added and has(c, 'multi=2'), p.added)
_, _, p = play(made({bytes = 4e8}, {w = 3840, h = 2160, hdr = true, match = 'ok 0.000'})) check('it never replaces HDR', not p.added, p.added)
_, c, p = play(made {episode = 2, bytes = 4e8}) check('another episode is not shown', not p.added and has(c, 'multi=2'), p.added)
local late = made({bytes = 4e8}, {match = 'ok 1.500', flac = false}) _, c, p, watch = play(late) watch(9) c = watch(1)
check('its sound is not there yet: the usual improvements meanwhile', not p.added and has(c, 'multi=2'), p.added) late.flac = nil c = watch(1) check('and then the prepared picture', p.vid == 2 and c == '', p.added)
_, c, p = play(made({}, {start = '+500'})) check('where the user left off: there from the first picture on', p.first == '' and p.vid == 2 and not p.command and not p.back, p.command)
_, c, p = play(made({bytes = 4e8, total = 5e8}, {start = '+500'})) check('also when the addon said another size than the file has', p.first == '' and p.vid == 2 and not p.command and not p.back, p.command)
_, c, p = play(made({gaps = {{490, 580}}}, {start = '+500'})) check('unless that part was left out', has(p.first, 'multi=2') and p.vid == 1 and not p.added, p.added)
_, c, p = play(made({bytes = 4e8}, {match = 'ok 0.000', start = '+500'})) check('or it was made from another version, which takes a moment', p.first == '' and p.vid == 2 and c == '', p.first)
local half = {state = 'working', file = 'half.mkv', done = 300, speed = 0.5}
_, c, p, watch = play(made(half)) check('half done and too slow to stay ahead: not yet', not p.added and has(c, 'multi=2'), p.added)
half = made {state = 'working', file = 'half.mkv', done = 300, speed = 1.5} _, c, p, watch = play(half)
check('fast enough: already while it is being made', p.added == 'appending://later/half.mkv' and p.vid == 2 and c == '', p.added)
p['time-pos'] = 296 c = watch(1) check('where it ends, the usual picture is back', not p.added and p.vid == 1 and has(c, 'multi=2'), p.added)
half.prepared.done = 330 now(half.prepared) watch(2) check('not back and forth', not p.added, p.added)
half.prepared.done = 420 now(half.prepared) c = watch(2) check('but once there is enough again', p.added and p.vid == 2 and c == '', p.added)
half.prepared.state, half.prepared.done, half.prepared.file = 'ready', 1400, 'tt1-1-1.mkv' now(half.prepared) watch(1) p['time-pos'] = 1000 watch(1) check('finished meanwhile: it stays', p.added == 'appending://later/half.mkv' and p.vid == 2, p.added)
local function noskip(_, everything) everything.skip = false end
_, c, p, watch = play(made {gaps = {{100, 190}}}, 'auto', noskip) p['time-pos'] = 101 c = watch(1) check('an opening that was left out is shown as it is', not p.added and has(c, 'multi=2'), p.added)
p['time-pos'] = 189.5 c = watch(1) check('and after it the prepared picture again', p.added and c == '', p.added)
_, _, p, watch = play(made({gaps = {{100, 190}}}, {parts = {intro = {{99.8, 190.2}}}})) p['time-pos'] = 99.7 watch(0.3) check('a skipped one is not noticed at all', p.command == 'seek 190.2 absolute+exact' and p.vid == 2, p.command)
_, c, p, watch = play(made {gaps = {{100, 190}}}) p.jump(120) check('jumped back into it: to that spot in the original picture', p.vid == 1 and not p.added and p.command == 'seek 120 absolute+exact', p.command)
p.jump(300) watch(1) p.command = nil p.jump(200) check('other jumps are left alone', p.vid == 2 and p.command == nil, p.command)
for _ = 1, 5 do p.jump(120) c = watch(1) p.jump(300) watch(1) end check('however often it changes', has(c, 'multi=2') and p.vid == 2 and p.chain == '', c)
p.jump(120) watch(1) p.jump(300) p.arrives = clock + 2 watch(1.5) check('nothing changes on the way to another spot', p.vid == 1, p.vid) watch(1.5) check('but there', p.vid == 2, p.vid)
_, c, p, watch = play(made()) all = utils.parse_json(stored) all.mode = 'off' stored = utils.format_json(all) c = watch(2) check('turned off: the original picture', not p.added and c == '' and shown.preset == 'off', p.added)
_, c, p, watch = play(made()) all = utils.parse_json(stored) all.original = true stored = utils.format_json(all) c = watch(2) check('the original picture can still be seen', not p.added and c == '' and shown.original, p.added)
-- Made for an upscaler that works live: that one is added, and nothing else.
_, c, p, watch, press = play(made({upscaler = 'fsrcnnx', motion = '1', noise = 'best'}, {fps = 24}), 'auto', function(presets) presets.anime1080.noise = 2 end)
check('a prepared picture that is still 1080p gets its upscaler', p.vid == 2 and c == '' and has(p['glsl-shaders'][1], 'FSRCNNX') and shown.prepared == true and shown.playing.live, p['glsl-shaders'][1]..c)
c = press('E') check('the menu does not offer what is in that picture already', has(c, 'Original picture') and not has(c, 'Sharpen') and not has(c, 'Smooth motion') and not has(c, 'Remove noise') and has(c, 'Prepared'), c) press(ESC)
_, c, p = play(made {upscaler = 'rtx', motion = '3', noise = '1'}) check('or the one of the graphics card', p.vid == 2 and c == '@sv1:d3d11vpp=scale=2:scaling-mode=nvidia', c)
_, c, p = play(made {upscaler = 'none', motion = '2', noise = '0'}) check('or none', p.vid == 2 and c == '' and p['glsl-shaders'][1] == 'own.glsl', p['glsl-shaders'][1]..c)
local function film(more) return made({name = 'tt2', show = 'A Film', file = 'tt2.mkv'}, more) end
local video = film {title = 'A Film', animated = false} video.prepared.season, video.prepared.episode = nil, nil
_, c, p = play(video) check('films as well', p.added == 'later/tt2.mkv' and p.vid == 2 and c == '', p.added)
video = film {title = 'A Film - One (1x01)'} video.prepared.season, video.prepared.episode, video.prepared.bytes = nil, nil, 4e8
_, _, p = play(video) check('but not for a show with that name', not p.added, p.added)

_, _, p = play(made {state = 'waiting', file = nil}) check('what is still waiting goes on when Stremio starts', p.prepare == 'work', p.prepare)
_, _, p, watch = play({w = 3840, h = 2160, animated = true, extra = true, title = 'My Show - One (1x01)'}) watch(70) check('nothing is prepared next to 4K', p.prepare == nil, p.prepare)
check('and the window is told', shown.playing.uhd == true, utils.format_json(shown))
_, _, p, watch = play({w = 1920, h = 1080, animated = false, extra = true, title = 'My Show - One (1x01)'}) check('1080p can be prepared', shown.playing.uhd == false and shown.playing.drawn == false, utils.format_json(shown)) watch(70) check('real footage has choices of its own', early(p) == 'fsrcnnx 2 1', p.prepare)
_, _, p, watch = play({w = 1920, h = 1080, extra = true, title = 'My Show - One (1x01)'}) watch(70) check('it has to be known which it is', p.prepare == nil, p.prepare)
_, _, p, watch = play(best, 'auto', function(_, everything) everything.later.drawn = {upscaler = 'sharp', motion = 'best', noise = '2'} end) watch(70) check('with what the user chose', has(p.prepare or '', ' sharp best 2'), p.prepare)
_, _, p, watch = play(best, 'auto', function(_, everything) everything.later.drawn = {upscaler = 'rtx', motion = '1', noise = '0'} end) watch(70) check('unless all of that works live', p.prepare == nil, p.prepare)
_, _, p, watch = play(best, 'auto', function(_, everything) everything.later = nil end) watch(70) check('settings from before it could be chosen', has(p.prepare or '', ' janai 2 0'), p.prepare)
_, _, p, watch = play(best, 'auto', function(_, everything) everything.early = false end) watch(70) check('nor when that is off', p.prepare == nil, p.prepare)

_, _, p, watch, press = play({w = 1920, h = 1080, channels = 6, langs = {'jpn'}, title = 'My Show - One (1x01)'}, 'anime')
local seen = press('E')
check('E opens the menu', has(seen, 'Sharpen to 4K') and has(seen, 'Smooth motion') and has(seen, 'English audio') and has(seen, 'Night mode') and has(seen, 'Headphone surround')
    and has(seen, 'Original picture') and not has(seen, 'Remove noise') and has(seen, 'Closest to the original.') and #taken == 6, seen)
press(ENTER) check('Enter goes to the next option', anime().upscaler == 'rtx' and has(p.chain, 'd3d11vpp=scale=2'), stored)
press(DOWN) press(LEFT) check('one down is smooth motion', anime().motion == 1 and not has(p.chain, 'multi='), p.chain)
press(RIGHT) check('and on again', anime().motion == 2 and has(p.chain, 'multi=2'), p.chain)
press(DOWN) press(ENTER) check('English audio', utils.parse_json(stored).shows['My Show'].audio == 'english', stored)
press(ENTER) check('or the original', utils.parse_json(stored).shows['My Show'].audio == 'original', stored)
press(DOWN) press(RIGHT) check('night mode', utils.parse_json(stored).night == true and sounds() == 'svnight', stored)
press(DOWN) press(DOWN) c = press(RIGHT) check('the original picture, with everything else still there', shown.original == true and #p.vf == 0 and has(c, 'Smooth motion'), c)
press(DOWN) c = press(ENTER) check('down from the last is the first, and a choice shows at once', anime().upscaler == 'artcnn' and not shown.original and has(p.chain, 'multi=2') and has(c, 'Stronger lines'), stored)
check('Esc closes it and gives the keys back', press(ESC) == '' and next(taken) == nil, drawing)
press('E') front = false check('so does another program', press(9) == '' and next(taken) == nil, drawing) front = true
press('E') check('and doing nothing', press(9, 11) == '' and next(taken) == nil, drawing)
press('E') check('or E again', press('E') == '' and next(taken) == nil, drawing)
keys[0x11] = true check('Ctrl+E is not for us', press('E') == '', drawing) keys[0x11] = nil
_, _, p, watch, press = play({w = 1920, h = 1080, sound = 'spdif-ac3', title = 'My Show - One (1x01)'}, 'live', function(_, everything)
    everything.shows = {['My Show'] = {presets = utils.parse_json('{}')}}
end)
press('E') press(DOWN) c = press(LEFT) press(ESC) all = utils.parse_json(stored)
check('what is set for one show stays with that show', all.presets.live1080.motion == 2 and all.shows['My Show'].presets.live1080.motion == 1
    and all.shows['My Show'].presets.live1080.upscaler == 'fsrcnnx' and not has(p.chain, 'multi=') and has(c, 'Settings of this show'), stored)
_, _, p, watch, press = play({w = 640, h = 480, sound = 'spdif-ac3'}, 'off') check('no menu without choices', press('E') == '', drawing)

_, c = play(hd, 'live', function(_, everything) everything.original = true end) check('a new video always starts enhanced', has(c, 'multi=2'), c)

_, _, p, watch = play(hd) p.duration = nil p.jump(100) check('a jump in a video of unknown length', pcall(watch, 1) and p.dropped == 'lt(t,99.800)', p.dropped)
_, _, p, watch = play(hd) p['demuxer-max-bytes'] = 2^31 watch(25) check('a video begins: nothing disturbs the loading', p['demuxer-max-bytes'] == 2^31, p['demuxer-max-bytes'])
watch(2) check('then the player throws away what it kept of the last one', p['demuxer-max-bytes'] == 2^31 - 1, p['demuxer-max-bytes'])
watch(5) check('and may keep as much of this one', p['demuxer-max-bytes'] == 2^31, p['demuxer-max-bytes'])

-- page.lua: the menu and the settings in Stremio's own page.
_, _, p, watch, press = play({w = 1920, h = 1080, channels = 6, langs = {'jpn'}, title = 'My Show - One (1x01)'}, 'anime')
check('without our page, E shows the menu on the video', has(press('E'), 'Sharpen to 4K') and next(p.told()) == nil, drawing) press('E')
-- Watching together: who does not skip for all waits for the one who does, and then only offers it.
_, _, p, watch, press = play(intro) p.says('hello') p.says('together', {join = 'abcdefghijklmnop', name = 'Ben'})
check('the program for the room gets the player, the room and the name', has(p.together or '', 'together.py --script video -- ') and has(p.together, ' abcdefghijklmnop Ben'), p.together)
p.event('message together', '{"lead": false, "people": [], "wait": [], "notes": [], "state": "in"}') p.command = nil
p['time-pos'] = 31 watch(1) check('in a room, one skips for all', not has(p.command or '', 'seek') and not has(drawing or '', 'Skip'), p.command)
p['time-pos'] = 34 watch(0.1) check('and the others can, when that one has no such intro', not has(p.command or '', 'seek') and has(drawing, 'Skip Intro'), drawing) press('E') check('with E', p.command == 'seek 120 absolute+exact', p.command)
_, _, p, watch, press, again = play(intro) again() p['time-pos'] = 31 watch(0.1) watch(9)
p.says('hello') local page = p.says('show', {part = 'menu', on = true})
check('the page gets the same menu', page.hello ~= nil and page.menu.rows[1].label == 'Sharpen to 4K' and #page.menu.rows[1].options >= 4, utils.format_json(page))
p.says('set', {row = 2, label = 'Smooth motion', option = 1}) check('and can choose in it', anime().motion == 1, stored)
p.says('set', {row = 2, label = 'Another row', option = 2}) check('but not in a row that is another one by now', anime().motion == 1, stored)
c = press('E') page = p.told() check('E opens it there', c == '' and (page.toggle or 0) > 0, c)
page = p.says('show', {part = 'settings', on = true}) local function found(id) for _, q in ipairs(page.settings) do for _, s in ipairs(q.sections) do for _, r in ipairs(s.rows) do if r.id == id then return r end end end end end
check('the page has the settings', found('anime1080.upscaler') and found('skip_intro') and found('peak') and found('next_version').value == true, utils.format_json(page.settings))
p.says('change', {id = 'night', value = true}) check('a switch', utils.parse_json(stored).night == true, stored)
p.says('change', {id = 'night', value = 'rm'}) check('takes nothing else', utils.parse_json(stored).night == true, stored)
p.says('change', {id = 'anime1080.upscaler', value = 'artcnn'}) p.says('change', {id = 'anime1080.motion', value = 3})
check('what does not go together is settled as in the window', anime().motion == 3 and anime().upscaler == 'rtx', stored)
p.says('change', {id = 'anime1080.motion', value = 7}) check('nothing that is not offered', anime().motion == 3, stored)
p.says('change', {id = 'peak', value = 1000}) check('the brightness of the screen', p['target-peak'] == '1000', p['target-peak'])
p.says('change', {id = 'peak', value = 0}) check('and back to what Windows says', p['target-peak'] == 'auto', p['target-peak'])
page = p.says('show', {part = 'stats', on = true}) check('what really plays', page.stats[1][1] == 'Picture' and has(page.stats[1][2][1][2], '1920 × 1080'), utils.format_json(page.stats))
local goes_on, hook = 0, nil hook = {defer = function() end, cont = function() goes_on = goes_on + 1 end}
p.path = 'https://host/dead' p.fails(hook) page = p.told()
check('a version that does not load: the page looks for another', page.find.tried[1] == 'https://host/dead' and goes_on == 0, utils.format_json(page.find))
p.says('found', {url = 'https://host/next', name = 'Next'}) check('which opens', p.opened == 'https://host/next' and goes_on == 1, p.opened)
p.path, p.opened = 'https://host/next', nil p.fails(hook) p.says('left') check('unless nobody waits for it any more', p.opened == nil and goes_on == 2, p.opened)
p.fails(hook) p.says('found', {url = 'file://c:/x'}) check('only from the net', p.opened == nil and goes_on == 3, p.opened)
p.says('left') p.path, p.opened = 'https://host/slow', nil
p.event('start-file') watch(21) p.fails(hook) check('a server that never answers, and then fails while the page looks: that waits too', goes_on == 3 and p.opened == nil, goes_on)
p.says('found', {url = 'https://host/other'}) check('and then the next one opens', goes_on == 4 and p.opened == 'https://host/other', goes_on)
p.says('left') local before = p.told().find.n p.event('start-file') p.event('end-file') watch(25) check('nothing is looked for after the video was closed', p.told().find.n == before, p.told().find.n)

-- only what changed goes to the page
p.says('show', {part = 'settings', on = true}) p.says('show', {part = 'menu', on = true}) watch(2)
local function last() return utils.parse_json(p['user-data/stremio-video/tell']) end
p.says('change', {id = 'night', value = false}) p.says('change', {id = 'night', value = true})
check('two changes at once: the last value carries both', last().settings ~= nil and last().set ~= nil or last().settings ~= nil, utils.format_json(last()))
p.says('show', {part = 'stats', on = false}) watch(4) p.says('can', {downloads = true}) local now = last()
check('a part that did not change is not sent again', now.settings == nil and now.hello == nil, utils.format_json(now))
p.says('hello') check('a page that was loaded anew gets all of it', last().settings ~= nil and last().hello ~= nil and last().menu ~= nil, utils.format_json(last()))

-- Our files
check('written to a draft that then takes the place in one step', moved['settings.json'] and moved['status.json'], utils.format_json(moved))
local kept
_, c, p, watch = play({w = 1920, h = 1080, broken = '{"presets": {"anime', title = 'My Show - One (1x01)'})
check('a broken settings.json: the recommended ones, and the file stays as it is', c ~= '' and stored == '{"presets": {"anime' and copy == nil, stored)
p.says('hello') p.says('change', {id = 'night', value = true}) check('a change then keeps the broken one beside the new one', copy == '{"presets": {"anime' and utils.parse_json(stored).night == true, tostring(copy))

-- "Auto" for noise
local auto = function(s) s.anime1080.noise = 'auto' end
_, c, p, watch = play({w = 1920, h = 1080, langs = {'jpn'}, title = 'My Show - One (1x01)', extra = true, grain = 1}, 'anime', auto) check('noise: until it looked, nothing is taken away', not has(p.first, 'noise='), p.first)
watch(3) check('then what it found', has(p.chain, 'noise=1'), p.chain)
_, c, p, watch = play({w = 1920, h = 1080, langs = {'jpn'}, title = 'My Show - One (1x01)', extra = true, grain = 0}, 'anime', auto) watch(3) check('and nothing from a clean one', not has(p.chain, 'noise='), p.chain)

_, c, p, watch = play({w = 1920, h = 1080, langs = {'jpn'}, title = 'My Show - One (1x01)', extra = true, grain = false}, 'anime', auto) watch(20)
check('a video that shows nothing to measure is looked at once, not every second', p.grains == 1, p.grains)
do
    local _, _, q, wait, _, on = play(hd)
    q['demuxer-max-bytes'] = 2^31 wait(10) on() wait(17)
    check('what waits for one video does not hit the next', q['demuxer-max-bytes'] == 2^31, q['demuxer-max-bytes'])
end

-- english.lua. A version with English audio was open before, and this one lacks it. To compare the two takes longer than Stremio needs to choose the audio.
local function dub(wish, usual)
    stored = utils.format_json({english = true, shows = {['My Show'] = {audio = wish}}, stremio = {audio = usual or 'eng'}})
    local props, heard, tick, answer, now = {}, {}, nil, nil, 0
    local function get(k, d)
        if k == 'current-tracks/audio' then return props['track-list'][props.aid] end
        if props[k] == nil then return d end
        return props[k]
    end
    local function set(k, v) props[k] = v end
    local before, remove = package.loaded.mp, os.remove
    package.loaded.mp = {get_property = get, get_property_native = get, get_property_number = get, set_property = set, set_property_number = set, get_time = function() return now end,
        osd_message = function() end, observe_property = function() end, add_timeout = function() end, register_event = function(k, f) heard[k] = f end, add_periodic_timer = function(_, f) tick = f end,
        command_native = function() return 'C:/Stremio/' end, command_native_async = function(command, done) answer = done return command end,
        commandv = function(what, link)
            if what == 'audio-add' then table.insert(props['track-list'], {type = 'audio', id = 2, external = true, ['external-filename'] = link, ['ff-index'] = 2, lang = 'eng', title = 'English (added)'}) end
        end}
    os.remove = function() end
    dofile(dir..'english.lua')
    for path, langs in ipairs({{'jpn', 'eng'}, {'jpn'}}) do
        props.path, props.duration, props['force-media-title'], props.aid, props['track-list'] = tostring(path), 1424, 'My Show - One (1x01)', 1, {}
        for i, lang in ipairs(langs) do props['track-list'][i] = {type = 'audio', id = i, ['ff-index'] = i, lang = lang} end
        heard['file-loaded']()
        if path == 1 then heard['end-file']() end
    end
    for second = 1, 13 do
        now, props['time-pos'], props['audio-pts'] = second, second, second
        if second == 10 and answer then answer(true, {stdout = 'ok 0.000'}) end
        tick()
    end
    package.loaded.mp, os.remove = before, remove
    return get('current-tracks/audio').lang, props['user-data/stremio_video_english']
end
do
    local had = stored
    local lang, said = dub(nil, 'dan') check('English audio is on: another default in Stremio does not turn that off', said == 'English audio is now in the menus', said)
    lang = dub('english', 'dan') check('but it is for a show that was set to English', lang == 'eng', lang)
end
local lang, said = dub('english') check('English was chosen for this show: it switches as soon as it can', lang == 'eng' and said == 'English audio added in 10 s', said)
lang, said = dub() check('nothing was chosen: anime keeps its Japanese audio', lang == 'jpn' and said == 'English audio is now in the menus', said)
lang, said = dub('original') check('the original was chosen: nobody looks for another', lang == 'jpn' and said == 'Original audio, as you chose for this show', said)
-- atmos.lua: when does the sound go to the bridge, and how?
local function film(codec, channels, on, quiet, there)   -- there: after how many seconds the bridge is ready, nil if it never is
    local t = {props = {pid = 7, ao = 'auto', ['video-sync'] = 'audio', speed = 1, ['audio-delay'] = 0}, started = 0, went = 0}
    local p, heard, hooks, timers, done = t.props, {}, {}, {}, nil
    local function get(k, d) if p[k] == nil then return d end return p[k] end
    local function set(k, v)
        k = k:gsub('^file%-local%-options/', '')
        if p[k] == v then return end
        p[k] = v
        if heard[k] then heard[k](k, v) end
    end
    t.set = set
    local before = package.loaded.mp
    package.loaded.mp = {get_property = get, get_property_native = get, get_property_number = get, set_property = set, set_property_number = set, set_property_native = set,
        observe_property = function(k, _, f) heard[k] = f end, register_event = function(k, f) heard[k] = f end, register_script_message = function(k, f) heard[k] = f end,
        add_hook = function(_, _, f) hooks[1] = f end, commandv = function(what) t.seeks = (t.seeks or 0) + (what == 'seek' and 1 or 0) end,
        add_periodic_timer = function(every, f) local timer = {every = every, f = f} timers[#timers+1] = timer timer.kill = function() timer.f = nil end return timer end,
        command_native_async = function(command, f) t.started, t.args, done = t.started + 1, table.concat(command.args, ' '), f return {} end,
        abort_async_command = function() t.ended = true end}
    t.it = dofile(dir..'atmos.lua')(dir, function() t.went = t.went + 1 end)
    t.it.set(on, quiet)
    p['track-list'] = {{type = 'video', id = 1}, {type = 'audio', id = 1, codec = codec, ['demux-channel-count'] = channels, default = true}, {type = 'audio', id = 2, codec = 'aac', ['demux-channel-count'] = 2}}
    local waits = false
    hooks[1]({defer = function() waits = true end, cont = function() waits = false end})
    t.waited = 0
    while waits and t.waited < 5 do
        t.waited = t.waited + 0.02
        if there and t.waited >= there then set('user-data/atmosbridge-ready', true) end
        for _, timer in ipairs(timers) do if timer.f then timer.f() end end
    end
    set('current-tracks/audio', p['track-list'][2])
    p['time-pos'] = 1
    t.die = function() local f = done if f then f(false) end end
    t.stop = function() p['current-tracks/audio'], p['time-pos'] = nil, nil heard['end-file']() end
    t.cannot = function(codecs) heard['atmosbridge-decode'](codecs) end
    t.how = function() return ('%s %s %s %s'):format(p.ao, p['audio-spdif'] or '', p['audio-delay'], p['video-sync']) end
    t.close = function() package.loaded.mp = before end
    t.wait = function(n) for _ = 1, n do for _, timer in ipairs(timers) do if timer.f then timer.f() end end end end
    return t
end
local a = film('truehd', 8, true, false, 0.2)
check('Atmos goes to the bridge undecoded, before the sound begins', a.how() == 'pcm,wasapi eac3,truehd -0.13 desync' and a.started == 1 and a.waited < 0.3 and not a.seeks and a.it.on(), a.how())
check('the bridge knows the player and where to listen', has(a.args, 'atmos/AtmosBridge.exe --parent 7 --pipe stremio-video-7-1 --ipc stremio-video-7 '), a.args)
a.set('audio-delay', 0) check('Stremio sets its delay back to 0: the sound stays in time', a.props['audio-delay'] == -0.13, a.how())
a.set('speed', 2) c = a.props['audio-delay'] a.wait(150) check('another speed: still undecoded, and the delay follows step by step', c > -0.25 and math.abs(a.props['audio-delay'] + 0.13 + 10 / 24) < 0.001 and a.props['audio-spdif'] == 'eac3,truehd'
    and a.props['audio-pitch-correction'] == 'no' and a.props.mc == '1' and not a.seeks, c..' '..a.how())
a.set('speed', 1) a.wait(150) check('and back, without a jump', a.how() == 'pcm,wasapi eac3,truehd -0.13 desync' and not a.seeks, a.how())
a.set('current-tracks/audio', a.props['track-list'][3]) check('stereo stays with the player', a.how() == 'auto  0 audio' and not a.it.on(), a.how())
a.set('current-tracks/audio', a.props['track-list'][2]) a.cannot('truehd') check('what the bridge cannot decode, the player does', a.how() == 'pcm,wasapi  -0.075 desync', a.how())
a.set('audio-delay', 0.2) a.it.set(false, false) check('switched off: as it was, and a delay that the user chose stays', a.how() == 'auto  0.2 audio' and a.ended, a.how()) a.close()
a = film('eac3', 6, true, true, 0.1) check('night mode needs decoded sound', a.how() == 'pcm,wasapi  -0.075 desync', a.how())
a.stop() check('the delay ends with the film', a.props['audio-delay'] == 0 and not a.it.on(), a.how()) a.close()
a = film('eac3', 6, true, false, 0.1) for _ = 1, 5 do a.die() end
check('a bridge that keeps ending: three tries, then the sound is as usual', a.started == 3 and a.how() == 'auto  0 audio', a.started..' '..a.how()) a.close()
a = film('truehd', 8, true, false, 0.1) a.die() a.set('user-data/atmosbridge-ready', true)
check('if it ended because of this sound, the next one gets it decoded', a.started == 2 and a.how() == 'pcm,wasapi  -0.075 desync', a.started..' '..a.how()) a.close()
a = film('eac3', 6, true, false, 0.1) a.set('user-data/atmosbridge', 'E-AC-3 Atmos → 15 objects + LFE') c = a.how() a.set('user-data/atmosbridge', 'E-AC-3 → 5.1 (6 channels)')
check('Dolby Digital Plus stays undecoded only with Atmos in it', c == 'pcm,wasapi eac3,truehd -0.145 desync' and a.how() == 'pcm,wasapi  -0.075 desync', c..' / '..a.how()) a.close()
a = film('truehd', 8, true, false) check('Atmos is off in Windows: after a second the film begins as usual', a.waited < 1.1 and a.props.ao == 'auto' and a.props['audio-delay'] == 0, a.waited..' '..a.how())
a.set('user-data/atmosbridge-ready', true) check('until it is turned on', a.how() == 'pcm,wasapi eac3,truehd -0.13 desync', a.how()) a.close()
a = film('aac', 2, true, false, 0.1) check('for stereo nothing starts', a.started == 0 and a.waited == 0 and a.props.ao == 'auto', a.started) a.close()
a = film('truehd', 8, false, false, 0.1) check('nor when it is switched off', a.started == 0 and a.waited == 0 and a.props.ao == 'auto', a.started) a.close()
-- level.lua: how much louder or quieter is each video made?
local function sound(t, known)
    local p, heard, timers, sent, written = {['current-tracks/audio'] = t.track, ['volume-gain'] = 0, path = 'https://x/video', duration = 1400, ['file-size'] = 9e8, ['demuxer-cache-state'] = {idle = t.idle ~= false}, ['demuxer-cache-duration'] = t.ahead or 0}, {}, {}, nil, nil
    local function get(k, d) if p[k] == nil then return d end return p[k] end
    local before, open = package.loaded.mp, io.open
    package.loaded.mp = {get_property = get, get_property_native = get, get_property_number = get, set_property_number = function(k, v) p[k] = v end, register_event = function(k, f) heard[k] = f end, observe_property = function(k, _, f) heard[k] = f end,
        add_periodic_timer = function(every, f) local timer = {every = every, f = f} timers[#timers+1] = timer timer.kill = function() timer.f = nil end return timer end, command_native_async = function(c, f) sent = {args = table.concat(c.args, ' '), done = f} end}
    io.open = function(name, mode)
        if not name:find('loudness.json') then return open(name, mode) end
        if mode == 'wb' then return {write = function(_, text) written = text end, close = function() end} end
        return known and {read = function() return known end, close = function() end} or nil
    end
    local it = dofile(dir..'level.lua')(dir, 'python', 'ffmpeg', function() return t.show or 'My Show' end, function() return t.atmos == true end, function(_, text) written = text end)
    it.set(t.on ~= false, t.night == true)
    heard['file-loaded']()
    local r = {it = it, p = p, first = p['volume-gain'], tick = function(every, n) for _ = 1, n or 1 do for _, x in ipairs(timers) do if x.f and x.every == every then x.f() end end end end, sent = function() return sent end, written = function() return written end}
    r.tick(1)
    r.close = function() package.loaded.mp, io.open = before, open end
    return r
end
local two, six = {codec = 'aac', lang = 'jpn', ['demux-channel-count'] = 2, ['ff-index'] = 1}, {codec = 'truehd', lang = 'en', ['demux-channel-count'] = 8, ['ff-index'] = 2}
a = sound({track = two}, '{"My Show aac 2 jpn":-20}') check('a show that is known begins at its level, and nobody listens again', a.first == -8 and not a.sent() and a.it.says():find('^8 dB quieter'), a.first..' '..tostring(a.it.says())) a.close()
a = sound({track = two}) c = a.first a.sent().done(true, {stdout = '{"speech": -19.5, "heard": 40}'}) a.tick(0.1) local b = a.p['volume-gain'] a.tick(0.1, 20)
check('a new one begins as most are, and then goes there step by step', c == -5 and has(a.sent().args, 'loudness.py ffmpeg https://x/video 1400 1 2 900000000') and b > -6 and b < -5 and a.p['volume-gain'] == -8.5 and has(a.written(), '"My Show aac 2 jpn":-19.5'), c..' '..b..' '..a.p['volume-gain']..' '..tostring(a.written())) a.close()
a = sound({track = six, atmos = true}, '{"My Show truehd 8 en":-31}') check('never much louder: a film would lose its peaks', a.first == 4, a.first) a.close()
a = sound({track = two, night = true}, '{"My Show aac 2 jpn":-20}') check('night mode does that by itself', a.first == 0 and a.it.says() == nil, a.first) a.close()
a = sound({track = two, on = false}) check('switched off: as it is', a.first == 0 and not a.sent(), a.first) a.close()
a = sound({track = two, idle = false, ahead = 12}) c = a.sent() a.p['demuxer-cache-duration'] = 40 a.tick(1) check('the video loads first', not c and a.sent() ~= nil, tostring(c)) a.close()
a = sound({track = {codec = 'eac3', external = true, ['external-filename'] = 'edl://%11%https://y/z,start=1.5', ['demux-channel-count'] = 6, ['ff-index'] = 3}}) check('English from another version is measured there', has(a.sent().args, 'ffmpeg https://y/z 1400 3 6 '), a.sent().args) a.close()
-- page.lua: the rows of the subtitle page, and what the page says about size and place
do
    local _, _, q = play(hd)
    local function rows(told) local list = {} for _, page in ipairs(told.settings or {}) do if page.id == 'subs' then for _, section in ipairs(page.sections) do for _, r in ipairs(section.rows) do list[#list+1] = r.id end end end end return table.concat(list, ' ') end
    q.says('hello') local text = rows(q.says('show', {part = 'settings', on = true}))
    check('text subtitles have all the rows', text:find('subs.font') ~= nil and text:find('subs.ass') ~= nil, text)
    q['current-tracks/sub'] = {type = 'sub', id = 1, codec = 'hdmv_pgs_subtitle', lang = 'eng'}
    table.insert(q['track-list'], {type = 'sub', id = 2, codec = 'subrip', lang = 'eng'})
    text = rows(q.says('show', {part = 'settings', on = true}))
    check('pictures: only what works on them, and a way to the text ones', text == 'subs.picture subs.text subs.size subs.y subs.hdr', text)
    q.says('change', {id = 'subs.text', value = true}) check('which switches to them', q.sid == '2', q.sid)
    local told = q.says('theirs', {size = 85, y = 95, color = '#FFFFFF', surround = false})
    local size for _, page in ipairs(q.says('show', {part = 'settings', on = true}).settings) do for _, section in ipairs(page.sections or {}) do for _, r in ipairs(section.rows) do if r.id == 'subs.size' then size = r.value end end end end
    check('no size of their own: ours shows the one of Stremio', size == 85, tostring(size))
    local function sound_rows() local list = {} for _, page in ipairs(q.says('show', {part = 'settings', on = true}).settings) do if page.id == 'sound' then for _, r in ipairs(page.sections[1].rows) do list[#list+1] = r.id end end end return table.concat(list, ' ') end
    check('no headphone surround against Stremio\'s "Surround sound"', has(sound_rows(), 'surround.off') and told ~= nil, sound_rows())
    q.says('stremio', {pos = 92, bar = 92}) check('what Stremio wanted is set by the player script', q['sub-pos'] == '92', q['sub-pos'])
end
-- subs.lua: the user's look for subtitles, and Stremio's own settings for them. extras.lua: the test of the screen.
local function stage(p)
    local s = {p = p, heard = {}, said = {}, sent = {}}
    local function get(k, d) if p[k] == nil then return d end return p[k] end
    local function set(k, v) if p[k] ~= v then p[k] = v s.said[#s.said+1] = k end end
    s.set, s.before, s.time = set, package.loaded.mp, 0
    package.loaded.mp = {get_property = get, get_property_native = get, get_property_number = function(k, d) return tonumber(get(k, d)) end, set_property = set, get_time = function() return s.time end,
        observe_property = function(k, _, f) s.heard[k] = s.heard[k] or {} table.insert(s.heard[k], f) end, register_event = function(k, f) s.heard[k] = s.heard[k] or {} table.insert(s.heard[k], f) end, add_periodic_timer = function() end,
        commandv = function(...) s.sent[#s.sent+1] = table.concat({...}, ' ') end, command_native = function(c) s.sent[#s.sent+1] = c.name..' '..(c.url or '')..' pause='..tostring((c.options or {}).pause) end}
    function s.says(what, v) for _, f in ipairs(s.heard[what] or {}) do f(what, v) end end
    function s.settle() for _ = 1, 5 do local list = s.said s.said = {} for _, k in ipairs(list) do s.says(k, p[k]) end end end   -- the player tells of changes a moment later
    function s.close() package.loaded.mp = s.before end
    return s
end
local own = {subs = {size = 150, y = 90, color = '#FFE45C', box = 65, second = 'da'}}
local s = stage {['sub-scale'] = '0.66', ['sub-pos'] = '100', ['sub-color'] = '#FFFFFFFF', ['sub-border-style'] = 'outline-and-shadow', ['sub-back-color'] = '#00000000', ['sub-shadow-offset'] = '0', sid = 1, ['secondary-sid'] = 'no',
    ['track-list'] = {{type = 'sub', id = 1, lang = 'eng'}, {type = 'sub', id = 2, lang = 'dan', forced = true}, {type = 'sub', id = 3, lang = 'dan', title = 'Signs & Songs'}, {type = 'sub', id = 4, lang = 'dan'}}}
p = s.p
local it = dofile(dir..'subs.lua')(dir, function() return own end, function(edit) edit(own) end)
s.says('file-loaded') s.settle()
check('without our page, size and place are left to Stremio', p['sub-pos'] == '100' and p['sub-scale'] == '0.66' and p['sub-color'] == '#FFFFE45C', p['sub-pos']..' '..p['sub-scale'])
it.stremio({}) s.settle()
check('subtitles get the look that was chosen', tonumber(p['sub-scale']) == 0.99 and p['sub-pos'] == '90' and p['sub-color'] == '#FFFFE45C' and p['sub-border-style'] == 'background-box' and p['sub-back-color'] == '#A5000000', p['sub-scale']..' '..p['sub-pos']..' '..p['sub-back-color'])
check('and a second language, but not its signs', p['secondary-sid'] == '4', p['secondary-sid'])
it.stremio({scale = 0.66}) check('Stremio wants its own size: the chosen one stays, and nothing is saved', tonumber(p['sub-scale']) == 0.99 and own.subs.size == 150, p['sub-scale'])
it.stremio({pos = 92, bar = 92}) local up = p['sub-pos'] it.stremio({pos = 100}) check('the bar shows: above it, and goes: back, the saved place untouched', up == '90' and p['sub-pos'] == '90' and own.subs.y == 90, up..' '..p['sub-pos'])
own.subs.y = 97 it.apply() it.stremio({pos = 92, bar = 92}) up = p['sub-pos'] it.stremio({pos = 100}) check('a place that the bar would cover moves for as long as it shows', up == '92' and p['sub-pos'] == '97' and own.subs.y == 97, up..' '..p['sub-pos'])
it.stremio({pos = 92, bar = 92, chose = true}) check('the bar alone is no choice, even in the menu', own.subs.y == 97, own.subs.y)
it.stremio({pos = 70, bar = 92, chose = true}) it.stremio({scale = 0.825, chose = true}) check('a change in the menu of Stremio counts', own.subs.y == 70 and own.subs.size == 125 and p['sub-pos'] == '70' and p['sub-scale'] == '0.825', own.subs.y..' '..own.subs.size)
own.subs.y = nil it.apply() it.stremio({pos = 92, bar = 92}) up = p['sub-pos'] it.stremio({pos = 100}) check('no place of their own: where Stremio says', up == '92' and p['sub-pos'] == '100' and it.y() == 100, up..' '..p['sub-pos'])
own.subs.y = 90 it.apply() s.settle()
it.move(30.04, nil, false) s.settle() check('with the mouse: at once', tonumber(p['sub-pos']) == 30 and own.subs.y == 90, p['sub-pos']) it.move(30.04, 'left', true) it.apply() check('and kept when it is let go', own.subs.y == 30 and own.subs.x == 'left' and p['sub-align-x'] == 'left', own.subs.y)
it.stremio({pos = 92, bar = 92}) it.move(99, nil, false) local held = p['sub-pos'] it.stremio({pos = 92, bar = 92}) local still = p['sub-pos'] it.move(99, nil, true)
check('dragged where the bar is: held there, then out of its way', held == '99' and still == '99' and p['sub-pos'] == '92' and own.subs.y == 99, held..' '..still..' '..p['sub-pos'])
it.stremio({pos = 100}) own.subs.y = 30 it.apply()
check('the languages that there are', utils.format_json(it.languages()) == '[["Danish","da"],["English","en"]]', utils.format_json(it.languages()))
check('their size is that of Stremio when nothing plays', it.size() == 125, it.size()) own.subs.size = nil s.says('end-file') s.p['sub-scale'] = '1' check('also without one of our own', it.size() == 125, it.size()) s.says('file-loaded')
own.subs = nil it.apply() s.settle() check('back to Stremio: everything as it was', p['sub-pos'] == '100' and p['sub-color'] == '#FFFFFFFF' and p['sub-border-style'] == 'outline-and-shadow' and p['secondary-sid'] == 'no', p['sub-pos']..' '..p['sub-color'])
-- a styled one: Stremio sets "no" or "strip" when a video begins
s.set('current-tracks/sub/codec', 'ass') s.set('sub-ass-override', 'no') s.settle() it.apply() s.settle() check('styled, nothing chosen: as Stremio set it', p['sub-ass-override'] == 'no', p['sub-ass-override'])
own.subs = {y = 80} it.apply() s.settle() check('only a place: enough for that to work, their look stays', p['sub-ass-override'] == 'scale', p['sub-ass-override'])
own.subs = {color = '#FFE45C'} it.apply() s.settle() check('a look alone forces nothing: Stremio\'s "Style ASS subtitles" decides', p['sub-ass-override'] == 'scale' or p['sub-ass-override'] == 'no', p['sub-ass-override'])
own.subs = {ass = false} it.apply() s.settle() check('turned off here: plain at once', p['sub-ass-override'] == 'strip', p['sub-ass-override'])
own.subs = {ass = false, size = 120} it.apply() s.settle() check('with a look of their own: that one, and signs stay in their place', p['sub-ass-override'] == 'force', p['sub-ass-override']) own.subs = {ass = false} it.apply() s.settle()
own.subs = {ass = true, y = 80} it.apply() s.settle() check('turned on: their look, and size and place still work', p['sub-ass-override'] == 'scale', p['sub-ass-override'])
own.subs = nil it.apply() s.settle()
s.set('current-tracks/sub/codec', 'subrip') s.set('sub-ass-override', 'strip') it.apply() s.settle() check('plain text is left as it is', p['sub-ass-override'] == 'strip', p['sub-ass-override'])
s.set('current-tracks/sub', {codec = 'dvd_subtitle', lang = 'dan'}) s.set('sid', 5) s.settle()
check('subtitles that are pictures, with text ones in their language', (it.picture() or {}).text == 4, utils.format_json(it.picture()))
s.set('current-tracks/sub', {codec = 'dvd_subtitle', lang = 'ger'}) check('and without', it.picture() and it.picture().text == nil, utils.format_json(it.picture()))
s.set('current-tracks/sub', {codec = 'subrip', lang = 'eng'}) check('text ones are no pictures', it.picture() == nil)
s.close()
-- One truth with Stremio's settings
do
    local mine = {subs = {size = 150, color = '#FFE45C', keep = true}, surround = true}
    local t = stage {['sub-scale'] = '0.66', ['sub-pos'] = '100', sid = 1, ['secondary-sid'] = 'no'}
    local one = dofile(dir..'subs.lua')(dir, function() return mine end, function(edit) edit(mine) end)
    local function stremio(more) local all = {size = 100, y = 95, color = '#FFFFFF', edge = '#000000', bold = false, ass = false, surround = false, audio = 'eng'} for k, v in pairs(more or {}) do all[k] = v end return all end
    check('nothing is written into Stremio before it is known what it has', one.push() == nil)
    one.theirs(stremio())
    check('what was chosen before stays, and the old switch becomes Stremio\'s', mine.subs.size == 150 and mine.subs.color == '#FFE45C' and mine.subs.ass == true and mine.subs.keep == nil, utils.format_json(mine.subs))
    local push = one.push() or {}
    check('and is written into Stremio\'s settings, also its "Surround sound" for our headphone surround', push.size == 150 and push.color == '#FFE45C' and push.ass == true and push.surround == true and push.bold == nil, utils.format_json(push))
    one.theirs(stremio{size = 150, color = '#FFE45C', ass = true, surround = true})
    check('coming back from there it changes nothing', one.push() == nil and mine.subs.bold == nil, utils.format_json(mine.subs))
    one.theirs(stremio{size = 175, color = '#FFE45C', ass = true, bold = true, y = 80, surround = true})
    check('what is changed in Stremio\'s settings counts here', mine.subs.size == 175 and mine.subs.bold == true and mine.subs.y == 80 and one.push() == nil, utils.format_json(mine.subs))
    mine.subs.y = 30.6 push = one.push() or {} check('a place goes there as a whole number', push.y == 31 and one.push() == nil, utils.format_json(push))
    mine.subs.edge = '#1B2440' one.push() mine.subs.edge = nil push = one.push() or {}
    check('given up here: Stremio gets back what it had', push.edge == '#000000' and one.push() == nil, utils.format_json(push))
    t.says('file-loaded') one.stremio({}) one.stremio({pos = 92, bar = 92}) check('the place of the bar is not written anywhere', one.push() == nil and mine.subs.y == 30.6, utils.format_json(mine.subs))
    t.p['track-list'] = {{type = 'sub', id = 1, lang = 'eng'}, {type = 'sub', id = 2, lang = 'ger'}, {type = 'sub', id = 3, lang = 'dan'}}
    one.theirs(stremio{size = 175, color = '#FFE45C', ass = true, bold = true, y = 31, surround = true, second = 'ger'})
    check('Stremio\'s secondary language comes first for two at once', one.languages()[1][2] == 'de', utils.format_json(one.languages()))
    t.close()
end
s = stage {['idle-active'] = false} local lights, told, kept = {}, {}, {}
it = dofile(dir..'extras.lua')(dir, '', function(k, v) told[k] = v end, {settings = function() return kept end, store = function(edit) edit(kept) end, test = dir..'test.lua', bright = function(on) lights[#lights+1] = on and 'all' or 'own' end})
it.screen {on = true} check('no test of the screen while something plays', #s.sent == 0 and #lights == 0, utils.format_json(s.sent))
s.p['idle-active'] = true it.screen {on = true} s.says('file-loaded') check('the test shows its first picture, as bright as it is', s.sent[1] == 'loadfile '..dir..'test.lua pause=yes' and lights[1] == 'all' and told.screen ~= nil, utils.format_json(s.sent))
it.screen {at = 20} check('another brightness', s.sent[2] == 'seek 2 absolute+exact', s.sent[2])
it.screen {save = 800} s.says('end-file') check('what was found is kept, and counts from then on', kept.peak == 800 and s.sent[3] == 'stop' and lights[2] == 'own' and told.screen == nil, utils.format_json(kept))
it.screen {at = 3} it.screen {} check('and after that the page cannot touch what plays', #s.sent == 3, utils.format_json(s.sent)) s.close()
-- extras.lua: the actors. An answer counts only for the picture that was asked about.
do
    local s, sent, reply, timer, told = stage {['time-pos'] = 5}, {}, nil, nil, {}
    local own_utils, rename, remove, reads = package.loaded['mp.utils'], os.rename, os.remove, io.open
    package.loaded['mp.utils'] = {file_info = function() return {} end, readdir = function() return {} end, parse_json = utils.parse_json}
    local it = dofile(dir..'extras.lua')(dir, '', function(k, v) told[k] = v end, {settings = function() return {} end})
    package.loaded.mp.command_native_async = function() return {} end
    package.loaded.mp.add_periodic_timer = function(_, f) timer = {f = f, kill = function() end} return timer end
    os.rename, os.remove = function(_, to) sent[#sent+1] = to:match('[^/]+$') return true end, function() end
    io.open = function(path, mode) if path:find('answer.json', 1, true) then return reply and {read = function() return reply end, close = function() end} end return reads(path, mode) end
    it.who('tt1') it.who('tt1') reply = '{"request": "1", "people": []}' timer.f()
    check('the answer to an earlier picture is not shown for this one', sent[2] == 'ask-2.jpg' and told.who == nil, utils.format_json(sent))
    reply = '{"request": "2", "people": []}' timer.f() check('that to this one is', told.who and told.who.request == '2')
    package.loaded['mp.utils'], os.rename, os.remove, io.open = own_utils, rename, remove, reads
    s.close()
end
-- together.lua: what it says to together.py, and the player after the room.
do
    local s, job, ended, told = stage {['input-ipc-server'] = '', pid = 7}, nil, nil, {}
    local mock = package.loaded.mp
    mock.set_property_native, mock.set_property_number = mock.set_property, mock.set_property
    mock.get_script_name, mock.register_script_message = function() return 'video' end, function(k, f) s.heard[k] = {function(_, v) f(v) end} end
    mock.command_native_async, mock.abort_async_command = function(c, f) job = {args = table.concat(c.args, ' '), done = f} return job end, function(j) ended = j j.done() end
    local it = dofile(dir..'together.lua')({dir = '', root = ''}, function(k, v) told[k] = v or false end)
    local function room() local r = s.p['user-data/stremio-video/room'] or {} return tostring(r.at)..' '..tostring(r.loaded) end
    it.says {at = 'movie/tt1/tt1'} s.says('start-file') check('the title belongs to the file that begins', room() == 'movie/tt1/tt1 false', room()) s.says('file-loaded')
    it.says {at = 'movie/tt2/tt2'} check('and the next one not yet to this file', room() == 'movie/tt1/tt1 true', room()) s.says('end-file') s.says('start-file') check('but to the next', room() == 'movie/tt2/tt2 false', room())
    it.says {} check('nothing is open any more', room() == 'nil false', room())
    it.says {join = 'short', name = 'Ben'} it.says {join = 'abcdefghijkl; rm', name = 'Ben'} it.says {join = 'abcdefghijkl', name = ' '} check('no room without a proper code and a name', job == nil)
    it.says {join = 'abcdefghijkl', name = '--host'} check('a name is never taken for an option', has(job.args, '-- ') and has(job.args, ' abcdefghijkl --host') and has(s.p['input-ipc-server'], 'stremio-video-7'), job.args)
    s.says('together', '{"state": "in", "people": [{"name": "Ben"}], "wait": ["Ann"], "held": true, "lead": false}') s.set('pause', true) s.set('speed', 0.95)
    check('the page hears of it', told.together.room == 'abcdefghijkl' and told.together.wait[1] == 'Ann' and it.follows(), utils.format_json(told))
    it.says {leave = true} check('who leaves while waiting goes on, at normal speed', ended == job and s.p.pause == false and s.p.speed == 1 and told.together == false and told.left == nil and not it.follows(), utils.format_json(told))
    it.says {join = 'abcdefghijkl', name = 'Ben'} job.done() check('the page hears when it ends by itself', told.left ~= nil and told.together == false)
    s.says('together', '{"state": "in"}') check('and a late word of it is nothing', told.together == false) s.close()
end
-- update.lua: when it looks, when it may update, and what the page hears.
do
    local s, told, ran, waits, timer, file, rows = stage {pid = 7}, {}, {}, {}, nil, nil, nil
    local mock, own_utils, reads, app = package.loaded.mp, package.loaded['mp.utils'], io.open, {dir = '', root = '', state = {}}
    package.loaded['mp.utils'] = {file_info = function() return {} end, parse_json = utils.parse_json}
    mock.command_native_async = function(c, f) ran[#ran+1] = {args = table.concat(c.args, ' ', 3), alone = c.detach, done = f} end
    mock.add_timeout, mock.add_periodic_timer = function(_, f) waits[#waits+1] = f end, function(every, f) waits[every] = f timer = {kill = function() waits[every] = nil end} return timer end
    io.open = function(path, mode) if path == 'update.json' then return file and {read = function() return file end, close = function() end} end return reads(path, mode) end
    local it = dofile(dir..'update.lua')(app, function(k, v) told[k] = v end, function(id, _, label, help, value, act) return {id = id, label = label, help = help, value = value, act = act} end)
    local function show() rows = it.page().sections[1].rows return utils.format_json({rows[1].label, rows[1].help, rows[1].value or 'none'}) end
    local function answer(text) ran[#ran].done(true, {stdout = text}) end
    waits[1]() check('it looks by itself', ran[1].args == 'update.py look quiet', ran[1].args)
    it.says {go = true} check('nothing is ready: nothing to start', #ran == 1)
    answer('{"version": "2.0.0", "ready": null}') check('the newest', show() == '["Version 2.0.0","You have the newest.","Look now"]', show())
    rows[1].act() check('and when it is asked', ran[2].args == 'update.py look now' and has(show(), 'Looking'), ran[2].args)
    answer('{"version": "2.0.0", "ready": "2.1.0", "news": "Good things"}') check('a new one', told.update.ready == '2.1.0' and has(show(), '"2.1.0 is ready"') and has(show(), '"Update"') and rows[2].help == 'Good things', show())
    app.state.playing = {} it.says {go = true, url = 'https://evil.example/x.exe'} check('never while a film is open', #ran == 2 and has(show(), 'when nothing plays') and not has(show(), '"Update"'), show())
    app.state.playing = nil it.says {go = true, url = 'https://evil.example/x.exe'} it.says {go = true}
    local run = ran[3] and ran[3].args:match('^update.py update 7 (7%-%d+)$') check('then once, outside of the player, and the page can give it no address', #ran == 3 and run and ran[3].alone, ran[3] and ran[3].args)
    file = '{"run": "other", "doing": "ready"}' waits[0.5]() check('the word of another update is not its own', told.update.doing == 'loading', utils.format_json(told))
    file = '{"run": "'..tostring(run)..'", "doing": "loading", "part": 0.42}' waits[0.5]() check('how far it is', has(show(), 'Loading 2.1.0') and has(show(), '42 %'), show())
    file = file:gsub('loading', 'ready') waits[0.5]() check('loaded: the page may close Stremio', told.update.doing == 'ready')
    file = '{"run": "'..tostring(run)..'", "problem": "It broke."}' waits[0.5]() check('a problem is said, and it can be tried again', told.update.say.text == 'It broke.' and not told.update.doing and not waits[0.5] and has(show(), 'It broke.') and has(show(), '"Update"'), show())
    it.says {heard = told.update.say.n} check('and said once', told.update.say == nil)
    file = nil it.says {go = true} s.time = 181 waits[0.5]() check('one that died is not waited for', told.update.say.text == 'The update stopped by itself.' and not waits[0.5])
    waits[86400]() answer('{"version": "2.1.0", "say": "Updated to 2.1.0"}') check('after the update it is said', told.update.say.text == 'Updated to 2.1.0')
    package.loaded['mp.utils'], io.open = own_utils, reads s.close()
end
print(failed == 0 and 'ALL PASSED' or failed..' FAILED')
real.command('quit '..(failed == 0 and 0 or 1))
