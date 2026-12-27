-- Checks preset selection, stutter protection and the menu without a video or GPU:
--   C:\workspace\HyperMPV\mpv.com --no-config --idle --vo=null --script=C:/workspace/StremioVideo/test.lua
local real, utils = require 'mp', require 'mp.utils'
local dir = debug.getinfo(1, 'S').source:match('^@(.*[/\\])')
local file = io.open(dir..'recommended.json') local recommended = file:read('*a') file:close()
local failed = 0
-- Stand-ins for the files that a running Stremio uses, for Windows' keyboard, and for the clock.
local shown, stored, open, clock = nil, nil, io.open, 0
local keys, queue, taken, front, drawing = {}, {}, {}, true, nil
io.open = function(path, mode)
    if path:find('status.json', 1, true) then
        return {write = function(_, text) shown = utils.parse_json(text) end, close = function() end}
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
} end}

-- Opens a video. In video: animated and intros are what titles.py answers after `slow` seconds, nil if it does not know the title.
local function play(video, mode, tweak, portable)
    local props, events, timeouts, periodic = {vf = {}, af = {}, deband = true, ['glsl-shaders'] = {'own.glsl'}, duration = 1400}, {}, {}, {}
    local settings, answer = utils.parse_json(recommended), nil
    settings.mode = mode or 'auto'
    if tweak then tweak(settings.presets, settings) end
    stored, shown = not video.fresh and utils.format_json(settings) or nil, nil
    props['video-params'] = {w = video.w, h = video.h, gamma = video.hdr and 'pq' or 'bt.1886',
        primaries = video.hdr and 'bt.2020' or video.w < 960 and 'bt.601-525' or 'bt.709'}
    props['video-frame-info/interlaced'] = video.interlaced
    props['force-media-title'] = video.title or 'A Film'
    props['audio-params/format'], props['audio-params/channel-count'] = video.sound, video.channels or 2
    props['frame-drop-count'] = 0
    props['container-fps'] = video.fps or 23.976
    props['current-tracks/video/dolby-vision-profile'] = video.dovi
    props['track-list'] = {}
    for _, lang in ipairs(video.langs or {'eng'}) do table.insert(props['track-list'], {type = 'audio', lang = lang}) end
    if video.added then table.insert(props['track-list'], {type = 'audio', lang = video.added, external = true}) end
    local get = function(k, d) if props[k] == nil then return d end return props[k] end
    local mock = {get_property = get, set_property_number = function() end, get_time = function() return clock end,
        osd_message = function(text) props.message = text end,
        commandv = function(...)
            local args = {...}
            props.command = table.concat(args, ' ')
            if args[1] == 'af' and args[2] == 'add' then table.insert(props.af, {label = args[3]:match('^@(%w+):')}) end
            if args[1] == 'af' and args[2] == 'remove' then for i, f in ipairs(props.af) do if '@'..f.label == args[3] then table.remove(props.af, i) end end end
        end,
        command_native_async = function(command, done)
            props.asked = command.args
            local known = video.animated ~= nil and utils.format_json({animated = video.animated, intros = video.intros or {}}) or 'no such title'
            answer = {at = clock + (video.slow or 0), give = function() done(true, {stdout = known}) end}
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
        register_event = function(k, f) events[k] = f end, observe_property = function() end,
        add_timeout = function(wait, f) local t = {at = clock + wait, f = f} timeouts[#timeouts+1] = t t.kill = function() t.f = nil end return t end,
        add_periodic_timer = function(every, f) periodic[every] = f return {stop = function() end, resume = function() end, kill = function() end} end}
    package.loaded.mp = mock
    package.loaded['mp.utils'] = {format_json = utils.format_json, parse_json = utils.parse_json,
        file_info = function(path) if path:match('engine$') then return portable or nil end return utils.file_info(path) end}
    dofile(dir..'video.lua')
    local function due()
        if answer and answer.at <= clock then local a = answer answer = nil a.give() end
        for _, t in ipairs(timeouts) do if t.f and t.at <= clock then local f = t.f t.f = nil f() end end
    end
    local function watch(seconds, drops)   -- drops: frames dropped per second
        for _ = 1, seconds * 10 do
            clock = clock + 0.1
            due()
            if math.floor(clock * 10 + 0.5) % 10 == 0 then props['frame-drop-count'] = props['frame-drop-count'] + (drops or 0) periodic[1]() end
        end
        return props.chain or '', shown.eased
    end
    local function open_video() events['file-loaded']() watch(video.wait or 4) end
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
local function has(s, x) return s:find(x, 1, true) ~= nil end

local hd, uhd = {w = 1920, h = 800}, {w = 3840, h = 2160, hdr = true}
local n, c, p = play(hd)
check('live 1080p: RIFE x2 and FSRCNNX', n == 'live1080' and has(c, 'multi=2,scene=1') and has(p['glsl-shaders'][1] or '', 'FSRCNNX'), n..' '..c)
_, c = play(hd, 'live', function(s) s.live1080.upscaler = 'rtx' end) check('RTX runs after RIFE', has(c, 'd3d11vpp=scale=2:scaling-mode=nvidia'), c)
n, c, p = play({w = 1440, h = 1080, langs = {'jpn'}})
check('unknown title: Japanese audio picks anime 1080p', n == 'anime1080' and has(c, 'multi=2') and has(p['glsl-shaders'][1] or '', 'FSRCNNX') and not has(c, 'd3d11vpp') and p.deband, n..' '..c)
n = play({w = 1920, h = 1080, langs = {'eng', 'ja-JP'}}) check('unknown title: dual audio is anime', n == 'anime1080', n)
n = play({w = 1920, h = 1080, langs = {'eng', 'jpn', 'fre'}}) check('unknown title: many dubs is live action', n == 'live1080', n)
n = play({w = 3840, h = 2160, langs = {'jpn', 'fre'}, added = 'eng'}) check('unknown title: added English changes nothing', n == 'anime4k', n)
n = play({w = 1920, h = 1080, animated = true}) check('the genre finds an English cartoon', n == 'anime1080', n)
n = play({w = 1920, h = 1080, animated = false, langs = {'jpn'}}) check('the genre finds a Japanese film', n == 'live1080', n)
n, c = play({w = 1920, h = 1080, animated = true, slow = 2, wait = 1.5}) check('waits a moment for the genre', c == '', n..' '..c)
n, c = play({w = 1920, h = 1080, animated = true, slow = 9}) check('but not longer than 3 seconds', n == 'live1080' and c ~= '', n..' '..c)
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
_, c = play({w = 1920, h = 1080, hdr = true}) check('1080p HDR is not upscaled', not has(c, 'd3d11vpp') and has(c, 'multi=2'), c)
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
local _, _, _, watch = play(hd, 'live', both)
c = watch(60, 1) check('a few dropped frames change nothing', has(c, 'multi=3'), c)
c = watch(9, 10) check('stuttering lowers motion one step', has(c, 'multi=2') and has(c, 'nvidia'), c)
c = watch(9, 10) check('still stuttering turns motion off', not has(c, 'multi=') and has(c, 'nvidia'), c)
local _, eased = watch(9, 10) check('then upscaling, and says so', eased == 'smooth motion and upscaling turned off', eased)
_, _, p, watch = play(hd, 'live', both) p['core-idle'] = true
c = watch(60, 10) check('pausing or buffering is not stuttering', has(c, 'multi=3'), c)
_, _, _, watch = play(hd, 'live', function(s, all) both(s) all.protect = false end)
c = watch(60, 10) check('protection can be turned off', has(c, 'multi=3'), c)

local press, again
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

local intro = {w = 1920, h = 1080, animated = true, intros = {{30, 120}}, title = 'My Show - One (1x01)'}
_, _, p, watch, _, again = play(intro) p['time-pos'] = 29 watch(1) check('nothing is skipped before the intro', not has(p.command or '', 'seek'), p.command)
p['time-pos'] = 31 watch(1) check('the intro is skipped', p.command == 'seek 120 absolute+exact' and p.message == 'Intro skipped', p.command)
p.command, p['time-pos'] = nil, 35 watch(3) check('going back to it works', p.command == nil, p.command)
again() check('the next time it is skipped again', p.command == 'seek 120 absolute+exact', p.command)
_, _, p, watch = play(intro, 'auto', function(_, everything) everything.skip = false end) p['time-pos'] = 31 watch(2)
check('unless that is off, and then nobody is asked', p.command == nil and p.asked[5] == 'genre', p.asked[5])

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
