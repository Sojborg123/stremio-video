-- Checks preset selection, stutter protection and the menu without a video or GPU:
--   C:\workspace\HyperMPV\mpv.com --no-config --idle --vo=null --script=C:/workspace/StremioVideo/test.lua
local real, utils = require 'mp', require 'mp.utils'
local dir = debug.getinfo(1, 'S').source:match('^@(.*[/\\])')
local file = io.open(dir..'recommended.json') local recommended = file:read('*a') file:close()
local failed = 0
-- Stand-ins for the files that a running Stremio uses, for Windows, and for the clock.
local shown, stored, listed, genres, open, clock = nil, nil, nil, nil, io.open, 0
local keys, queue, taken, front, drawing, aimed = {}, {}, {}, true, nil, nil
io.open = function(path, mode)
    if path:find('status.json', 1, true) then
        return {write = function(_, text) shown = utils.parse_json(text) end, close = function() end}
    elseif path:find('later/list.json', 1, true) then
        return listed and {read = function() return listed end, close = function() end} or nil
    elseif path:find('genres.json', 1, true) then
        return (genres or mode == 'wb') and {read = function() return genres end, write = function(_, text) genres = text end, close = function() end} or nil
    elseif path:find('settings.json', 1, true) then
        return (stored or mode == 'wb') and {read = function() return stored end, write = function(_, text) stored = text end, close = function() end} or nil
    end
    return open(path, mode)
end
package.loaded.ffi = {cdef = function() end, new = function() return {} end, load = function() return {
    GetAsyncKeyState = function(key) return keys[key] and -32768 or 0 end,
    GetForegroundWindow = function() end,
    GetWindowThreadProcessId = function(_, process) process[0] = front and 1 or 2 end,
    GetCurrentProcessId = function() return 1 end,
    RegisterHotKey = function(_, id) taken[id] = true end,
    UnregisterHotKey = function(_, id) taken[id] = nil end,
    PeekMessageA = function(message) message.id = table.remove(queue, 1) return message.id and 1 or 0 end,
    SetEnvironmentVariableA = function(_, value) aimed = value end,
} end}

local function has(s, x) return s:find(x, 1, true) ~= nil end

-- Opens a video. In video: animated and parts are what titles.py answers after `slow` seconds, nil if it does not know the title.
-- songs is what songs.py answers, {find = {}, learn = {}}. extra: the best engines are there. prepared: what later/list.json says about it,
-- match: what match_audio.py answers, flac = false: the sound to compare is not there yet. start: where Stremio lets it begin. empties: so many
-- seconds after opening, Stremio empties the filter list.
local function play(video, mode, tweak, portable)
    local props = {vf = {}, af = {}, deband = true, ['glsl-shaders'] = {'own.glsl'}, duration = 1400, path = 'https://host/1'}
    local events, hooks, observed, timeouts, periodic = {}, {}, {}, {}, {}
    local settings, answers = utils.parse_json(recommended), {}
    settings.mode = mode or 'auto'
    if tweak then tweak(settings.presets, settings) end
    listed = video.prepared and utils.format_json({episodes = {video.prepared}})
    stored, shown, genres = not video.fresh and utils.format_json(settings) or nil, nil, nil
    props['video-frame-info/interlaced'] = video.interlaced
    props['force-media-title'] = video.title or 'A Film'
    props['audio-params/format'], props['audio-params/channel-count'] = video.sound, video.channels or 2
    props['frame-drop-count'] = 0
    props['track-list'] = {{type = 'video', id = 1, ['demux-w'] = video.w, ['demux-h'] = video.h, ['demux-fps'] = video.fps or 23.976, ['dolby-vision-profile'] = video.dovi}}
    props['chapter-list'], props['demuxer-cache-duration'] = video.chapters, video.loaded or 90
    props['file-size'], props.start = 5e8, video.start
    for _, lang in ipairs(video.langs or {'eng'}) do table.insert(props['track-list'], {type = 'audio', lang = lang}) end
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
        if props[k] == nil then return d end
        return props[k]
    end
    local function add(path, title)
        props.added = path:gsub('%%%d+%%', ''):gsub(dir:gsub('\\', '/'):gsub('%p', '%%%0'), '')
        table.insert(props['track-list'], {type = 'video', id = 2, external = true, title = title, ['demux-w'] = 3840, ['demux-h'] = 2160, ['demux-fps'] = video.prepared.motion ~= '1' and 48 or video.fps or 23.976})
    end
    local mock = {get_property = get, set_property_number = function(k, v) props[k] = v end, get_time = function() return clock end,
        osd_message = function(text) props.message = text end,
        commandv = function(...)
            local args = {...}
            if args[1] == 'seek' then
                if args[3] == 'relative+exact' then props.back = (props.back or 0) + 1 else props.command, props['time-pos'] = table.concat(args, ' '), args[2] end
                props.arrives = clock + 0.3
                events.seek()
            elseif args[1] == 'vf-command' then props.dropped = args[4] return true
            elseif args[1] == 'video-add' then add(args[2], args[4]) props.vid = 2
            elseif args[1] == 'video-remove' then table.remove(props['track-list']) props.added = nil
            elseif args[1] == 'af' and args[2] == 'add' then table.insert(props.af, {label = args[3]:match('^@(%w+):')})
            elseif args[1] == 'af' and args[2] == 'remove' then for i, f in ipairs(props.af) do if '@'..f.label == args[3] then table.remove(props.af, i) end end end
        end,
        command_native = function() return 'C:/Stremio/' end, abort_async_command = function() props.aborted = true end,
        command_native_async = function(command, done)
            if command[1] == 'video-add' then
                add(command[2], command[4])
                return done(true)
            elseif has(command.args[2], 'prepare.py') then
                props.prepare = table.concat(command.args, ' ', 3)
                return
            end
            local known = video.animated ~= nil and utils.format_json({animated = video.animated, parts = video.parts or {}}) or 'no such title'
            if has(command.args[2], 'songs.py') then
                local what, kinds = command.args[3], command.args[4]
                props.songs = (props.songs or '')..what..' '..kinds..' '
                local all, some = (video.songs or {})[what] or {}, {new = (video.songs or {}).new}
                for kind in kinds:gmatch('%a+') do some[kind] = all[kind] end
                known = utils.format_json(some)
            elseif has(command.args[2], 'match_audio.py') then
                known = video.match or 'no soundtracks do not match'
            else
                props.asked = command.args
            end
            answers[#answers+1] = {at = clock + (has(command.args[2], 'songs.py') and video.thinking or video.slow or 0), give = function() done(true, {stdout = known}) end}
        end,
        get_property_native = get, get_property_number = get, get_property_bool = get,
        set_property_bool = function(k, v) props[k] = v end,
        set_property_native = function(k, v) if k == 'vf' then props.chain = '' end props[k] = v return true end,
        set_property = function(k, v)
            if k == 'deinterlace' then   -- frames that were deinterlaced no longer say that they were not
                props['deinterlace-active'] = v == 'auto' and video.interlaced
                props['video-frame-info/interlaced'] = video.interlaced and v ~= 'auto'
            end
            if k ~= 'vf' then props[k] = v return true end
            props.chain, props[k] = v, {}
            for label in v:gmatch('@(sv%d):') do table.insert(props[k], {label = label}) end
            return true
        end,
        create_osd_overlay = function() return {update = function(self) drawing = self.data end, remove = function() drawing = nil end} end,
        register_event = function(k, f) local before = events[k] events[k] = before and function() before() f() end or f end,
        observe_property = function(k, _, f) observed[k] = f end, add_hook = function(_, priority, f) hooks[#hooks+1] = {priority = priority, f = f} end,
        add_timeout = function(wait, f) local t = {at = clock + wait, f = f} timeouts[#timeouts+1] = t t.kill = function() t.f = nil end return t end,
        add_periodic_timer = function(every, f)
            if every == 0.01 then   -- until the first filter listens
                local t = {at = clock + 0.05, f = f} timeouts[#timeouts+1] = t t.kill = function() t.f = nil end return t
            end
            local before = periodic[every] periodic[every] = before and function() before() f() end or f return {stop = function() end, resume = function() end, kill = function() end}
        end}
    package.loaded.mp = mock
    package.loaded['mp.utils'] = {format_json = utils.format_json, parse_json = utils.parse_json,
        join_path = utils.join_path, file_info = function(path)
            if path:match('engine$') then return portable or nil elseif path:match('extra$') or path:match('videojanai$') or path:match('add%-on.txt$') then return video.extra
            elseif path:match('%.flac$') then return video.flac ~= false or nil end
            return utils.file_info(path)
        end}
    dofile(dir..'video.lua')
    table.sort(hooks, function(a, b) return a.priority < b.priority end)
    props.jump = function(to) props['time-pos'], props.arrives = to, clock + 0.3 events.seek() end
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
            periodic[0.1]()
            if periodic[0.2] and math.floor(clock * 10 + 0.5) % 2 == 0 then periodic[0.2]() end
            if math.floor(clock * 10 + 0.5) % 10 == 0 then props['frame-drop-count'] = props['frame-drop-count'] + (drops or 0) periodic[1]() end
        end
        return props.chain or '', shown.eased
    end
    local function open_video()
        begun, props.vid, props.arrives, props.empties = false, nil, clock + 0.5, video.empties and clock + video.empties
        props['time-pos'] = tonumber((video.start or '0'):match('[%d.]+'))
        for _, hook in ipairs(hooks) do hook.f() end
        props.first = props.chain or ''   -- what is there before the first picture
        events['file-loaded']()
        watch(0.2)
        begun, props.vid = true, props.vid or 1
        observed['video-params']('video-params', params())
        watch(video.wait or 4)
    end
    open_video()
    local function press(key)   -- "E", or the number of a key in menu.lua
        if key == 'E' then keys[0x45] = true else queue[1] = key end
        periodic[0.03]() keys[0x45] = nil periodic[0.03]()
        watch(0.3)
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
_, c = play({w = 3840, h = 2160, hdr = true, dovi = 5}, 'anime') check('Dolby Vision profile 5 untouched', c == '', c)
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

local intro = {w = 1920, h = 1080, animated = true, parts = {intro = {{30, 120}}, ending = {{1300, 1400}}}, title = 'My Show - One (1x01)'}
_, _, p, watch, _, again = play(intro) p['time-pos'] = 29 watch(1) check('nothing is skipped before the intro', not has(p.command or '', 'seek'), p.command)
p['time-pos'] = 31 watch(0.1) check('the intro is skipped', p.command == 'seek 120 absolute+exact' and p.message == 'Intro skipped', p.command)
p.jump(35) p.command = nil watch(3) check('going back to it works', p.command == nil, p.command)
again() p['time-pos'] = 31 watch(1) check('the next time it is skipped again', p.command == 'seek 120 absolute+exact', p.command)
p['time-pos'] = 1301 watch(1) check('an ending with nothing after it: just before the end', p.command == 'seek 1398 absolute+exact' and p.message == 'Ending skipped', p.command)
_, _, p, watch = play(intro, 'auto', function(_, everything) everything.skip = false end) p['time-pos'] = 31 watch(2)
check('unless that is off, and then nobody is asked', p.command == nil and p.asked[5] == 'genre' and not p.songs, p.asked[5])
local function tuned(new) local video = {} for k, v in pairs(intro) do video[k] = v end for k, v in pairs(new) do video[k] = v end return video end
_, _, p, watch = play(tuned {songs = {find = {intro = {{40.5, 130.5}}}}}) p['time-pos'] = 35 watch(1)
check('the song is more exact than the list', p.songs == 'find intro find ending ' and p.command == nil, p.command)
p['time-pos'] = 41 watch(1) check('and is skipped', p.command == 'seek 130.5 absolute+exact', p.command)
_, _, p, watch, _, again = play(tuned {thinking = 6, songs = {find = {intro = {{0.5, 90}}}}, parts = {intro = {{0, 97}}}}) p['time-pos'] = 1 watch(1.5)
check('the list waits for that answer', p.command == nil, p.command) watch(3) check('and then the exact time counts', p.command == 'seek 90 absolute+exact', p.command)
p.songs = nil again() check('opened again, it is looked up again', has(p.songs or '', 'find intro'), p.songs)
_, _, p, watch = play(tuned {loaded = 30, songs = {new = true, learn = {ending = {{1290, 1380}}}}}) watch(2)
check('learning waits until enough is loaded', p.songs == 'find intro find ending ', p.songs)
p['demuxer-cache-duration'] = 90 watch(3) p['time-pos'] = 1291 watch(1)
check('then it helps this episode too', p.songs == 'find intro find ending learn intro,ending ' and p.command == 'seek 1380 absolute+exact', p.songs..p.command)
local list = {{title = 'Intro', time = 0}, {title = 'Opening', time = 50}, {title = 'Part A', time = 140}, {title = 'ED1', time = 1200}, {title = 'Preview', time = 1290}}
_, _, p, watch = play(tuned {chapters = list}) p['time-pos'] = 31 watch(1) check('named chapters win, and what comes before the opening stays', p.command == nil and not p.songs, p.command)
p['time-pos'] = 51 watch(1) check('the opening chapter is skipped', p.command == 'seek 140 absolute+exact', p.command)
p['time-pos'] = 1201 watch(1) check('and the one of the ending', p.command == 'seek 1290 absolute+exact', p.command)
_, _, p, watch = play(tuned {title = 'A Film', chapters = list, parts = {}}) p['time-pos'] = 51 watch(1) check('films are never skipped through', p.command == nil and not p.songs, p.command)

local best = {w = 1920, h = 1080, animated = true, extra = true, title = 'My Show - One (1x01)'}
local function janai(s) s.anime1080.upscaler, s.anime1080.motion = 'janai', 1 end
_, c, p, watch = play(best, 'auto', janai) check('AnimeJaNai, and no other upscaler', has(c, 'user-data="upscale=1"') and p['glsl-shaders'][1] == 'own.glsl', c)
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
_, c = play({w = 3840, h = 2160, hdr = true, extra = true}, 'live', clean) check('and in 4K', has(c, '"noise=2,quick=1"'), c)
_, c = play({w = 3840, h = 2160, hdr = true, extra = true, dovi = 5}, 'live', clean) check('never for Dolby Vision profile 5', c == '', c)
_, c = play({w = 1920, h = 1080}, 'live', clean) check('nor without its files', c == '', c)

_, c, p, watch, press = play(best, 'auto', janai)
press('E') press(2) press(3) all = utils.parse_json(stored).presets.anime1080
check('smooth motion in the menu', all.motion == 2 and all.upscaler == 'janai' and has(p.chain, '"multi=2,scene=1,upscale=1"'), stored)
press(3) all = utils.parse_json(stored).presets.anime1080 check('and off again', all.motion == 1 and all.upscaler == 'janai' and has(p.chain, '"upscale=1"'), stored)
press(2) press(3) watch(0.1) c = press(9) check('noise removal in the menu', has(c, 'Noise removal') and has(c, 'Light') and has(p.chain, '"noise=1,upscale=1"'), c)
press(3) press(3) check('and off again', not has(p.chain, 'noise'), p.chain) press(6)

-- Stremio's ways. It empties the filter list once, half a second after the video opened or later.
local from = {w = 1920, h = 1080, animated = true, start = '+100', title = 'My Show - One (1x01)'}
local function opened(new) local video = {} for k, v in pairs(from) do video[k] = v end for k, v in pairs(new) do video[k] = v end return video end
_, c, p, watch = play(opened {empties = 0.1}) check('emptied before a picture shows: they are put back', has(c, 'multi=2') and not p.command and not p.back, p.command)
_, c, p = play(opened {empties = 0.4}) check('emptied while it starts: also back to the beginning', has(c, 'multi=2') and p.command == 'seek 100 absolute+exact' and not p.back, p.command)
_, c, p = play(opened {empties = 1}) check('or right after it', has(c, 'multi=2') and p.command == 'seek 100 absolute+exact' and not p.back, p.command)
_, c, p = play(opened {empties = 3}) check('later: back to the same spot', has(c, 'multi=2') and not p.command and p.back == 1, p.command)
_, _, p, watch = play(from) p.jump(500) check('a jump: what comes before that spot is left out', aimed == '499.900', aimed)
watch(1) check('until it is there', aimed == '-1.000' and p.dropped == 'lt(t,499.800)', aimed)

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
c = press('E') check('the menu does not offer what is in that picture already', has(c, 'Original picture') and not has(c, 'Smooth motion') and not has(c, 'Noise removal'), c) press(6)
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
check('E opens the menu', has(seen, 'Night mode') and has(seen, 'Headphone surround') and has(seen, 'English audio') and #taken == 6, seen)
press(3) check('Enter changes the first', utils.parse_json(stored).night == true and sounds() == 'svnight', stored)
press(2) press(2) c = press(3) and p.chain check('two down is smooth motion', utils.parse_json(stored).presets.anime1080.motion == 1 and not has(c, 'multi='), c)
press(3) check('and on again', has(p.chain, 'multi=2'), p.chain)
press(2) press(3) check('the original picture', shown.original == true and #p.vf == 0, #p.vf)
press(1) press(1) press(1) press(3) check('up from the first is the last: English audio', utils.parse_json(stored).shows['My Show'].audio == 'english', stored)
press(3) check('or the original', utils.parse_json(stored).shows['My Show'].audio == 'original', stored)
check('Esc closes it and gives the keys back', press(6) == '' and next(taken) == nil, drawing)
press('E') front = false watch(0.1) press(9) check('so does another program', drawing == nil and next(taken) == nil, drawing) front = true
press('E') watch(9) press(9) check('and doing nothing', drawing == nil and next(taken) == nil, drawing)
keys[0x11] = true check('Ctrl+E is not for us', press('E') == '', drawing) keys[0x11] = nil
_, _, p, watch, press = play({w = 1920, h = 1080, sound = 'spdif-ac3', title = 'My Show - One (1x01)'}, 'live', function(_, everything)
    everything.shows = {['My Show'] = {presets = utils.parse_json('{}')}}
end)
press('E') press(3) press(6) all = utils.parse_json(stored)
check('what is set for one show stays with that show', all.presets.live1080.motion == 2 and all.shows['My Show'].presets.live1080.motion == 1
    and all.shows['My Show'].presets.live1080.upscaler == 'fsrcnnx' and not has(p.chain, 'multi='), stored)
_, _, p, watch, press = play({w = 640, h = 480, sound = 'spdif-ac3'}, 'off') check('no menu without choices', press('E') == '', drawing)

_, c = play(hd, 'live', function(_, everything) everything.original = true end) check('a new video always starts enhanced', has(c, 'multi=2'), c)
print(failed == 0 and 'ALL PASSED' or failed..' FAILED')
real.command('quit '..(failed == 0 and 0 or 1))
