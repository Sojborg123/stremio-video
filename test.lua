-- Checks preset selection without a video or GPU:
--   C:\workspace\HyperMPV\mpv.com --no-config --idle --vo=null --script=C:/workspace/StremioVideo/test.lua
local real, utils = require 'mp', require 'mp.utils'
local dir = debug.getinfo(1, 'S').source:match('^@(.*[/\\])')
local file = io.open(dir..'recommended.json') local recommended = utils.parse_json(file:read('*a')) file:close()
local failed = 0
-- Catch what video.lua reports instead of overwriting the status of a running Stremio.
local shown, open = nil, io.open
io.open = function(path, mode)
    if not path:find('status.json', 1, true) then return open(path, mode) end
    return {write = function(_, text) shown = utils.parse_json(text) end, close = function() end}
end

local function play(video, mode, tweak, portable)
    local props, events, timeouts, periodic = {vf = {}, deband = true, ['glsl-shaders'] = {'own.glsl'}}, {}, {}
    local settings = utils.parse_json(utils.format_json(recommended))
    settings.mode = mode or 'auto'
    if tweak then tweak(settings.presets, settings) end
    props['video-params'] = {w = video.w, h = video.h, gamma = video.hdr and 'pq' or 'bt.1886', primaries = video.hdr and 'bt.2020' or 'bt.709'}
    props['force-media-title'] = video.title
    props['audio-params/format'] = video.sound
    props['frame-drop-count'] = 0
    props['container-fps'] = video.fps or 23.976
    props['current-tracks/video/dolby-vision-profile'] = video.dovi
    props['track-list'] = {}
    for _, lang in ipairs(video.langs or {'eng'}) do table.insert(props['track-list'], {type = 'audio', lang = lang}) end
    local get = function(k, d) if props[k] == nil then return d end return props[k] end
    local mock = {get_property = get, set_property_number = function() end, osd_message = function() end, get_time = os.clock,
        commandv = function(...) props.command = table.concat({...}, ' ') end,
        get_property_native = get, get_property_number = get, get_property_bool = get,
        set_property_bool = function(k, v) props[k] = v end,
        set_property_native = function(k, v) props[k] = v return true end,
        set_property = function(k, v)
            props.chain, props[k] = v, {}
            for label in v:gmatch('@(sv%d):') do table.insert(props[k], {label = label}) end
            return true
        end,
        register_event = function(k, f) events[k] = f end, observe_property = function() end,
        add_timeout = function(_, f) table.insert(timeouts, f) return {kill = function() end} end,
        add_periodic_timer = function(_, f) periodic = f end}
    package.loaded.mp = mock
    package.loaded['mp.utils'] = {format_json = utils.format_json, parse_json = function() return settings end,
        file_info = function(path) if path:match('engine$') then return portable or nil end return utils.file_info(path) end}
    dofile(dir..'video.lua')
    events['file-loaded']()
    timeouts[1]()
    local function watch(seconds, drops)   -- drops: frames dropped per second
        for _ = 1, seconds do props['frame-drop-count'] = props['frame-drop-count'] + drops periodic() end
        return props.chain or '', shown.eased
    end
    return shown.preset, props.chain or '', props, watch, events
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
check('Japanese audio picks anime 1080p', n == 'anime1080' and has(c, 'multi=2') and has(p['glsl-shaders'][1] or '', 'FSRCNNX') and not has(c, 'd3d11vpp') and p.deband, n..' '..c)
n = play({w = 1920, h = 1080, langs = {'eng', 'ja-JP'}}) check('dual audio is anime', n == 'anime1080', n)
n = play({w = 1920, h = 1080, langs = {'eng', 'jpn', 'fre'}}) check('many dubs is live action', n == 'live1080', n)
n, c = play(uhd) check('4K live action untouched by default', n == 'live4k' and c == '', n..' '..c)
n, c = play({w = 3840, h = 1600, hdr = true, langs = {'jpn'}}) check('4K HDR anime: motion only', n == 'anime4k' and has(c, 'multi=2') and not has(c, 'd3d11vpp'), n..' '..c)
n = play(hd, 'anime') check('manual anime overrides audio', n == 'anime1080', n)
n, c, p = play(hd, 'off')
check('off leaves Stremio as it was', n == 'off' and c == '' and p.deband and p['glsl-shaders'][1] == 'own.glsl', n..' '..c)
local function three(s) s.live1080.motion = 3 end
_, _, p = play(hd, 'live', three, true) check('portable engine: its own filters', has(p['glsl-shaders'][1] or '', 'engine/fsrcnnx.glsl'), (p['glsl-shaders'] or {})[1])
_, c = play({w = 3840, h = 1600}, 'anime', nil, true) check('portable engine: no smooth motion in 4K', c == '', c)
_, c, p = play({w = 1920, h = 1080, fps = 59.94}) check('60 fps is upscaled, not interpolated', c == '' and has(p['glsl-shaders'][1] or '', 'FSRCNNX'), c)
_, c = play({w = 1920, h = 1080, hdr = true}) check('1080p HDR is not upscaled', not has(c, 'd3d11vpp') and has(c, 'multi=2'), c)
_, c = play({w = 3840, h = 2160, hdr = true, dovi = 5}, 'anime') check('Dolby Vision profile 5 untouched', c == '', c)
_, c = play({w = 3840, h = 2160, hdr = true, dovi = 8}, 'anime') check('Dolby Vision 8 uses HDR10 layer', has(c, 'format=dolbyvision=no'), c)
_, c = play({w = 640, h = 480}) check('SD untouched', c == '', c)
_, c, p = play(hd, 'live', function(s) s.live1080.upscaler = 'fsrcnnx' s.live1080.motion = 1 end)
check('FSRCNNX shader, no filters', c == '' and has(p['glsl-shaders'][1] or '', 'FSRCNNX'), c)
_, c = play(hd, 'live', function(s) s.live1080.upscaler = 'none' s.live1080.hdr = true s.live1080.motion = 3 end)
check('3x motion and RTX HDR', has(c, 'multi=3') and has(c, 'd3d11vpp=nvidia-true-hdr=yes'), c)

local three = function(s) s.live1080.upscaler = 'rtx' s.live1080.motion = 3 end
local _, _, _, watch = play(hd, 'live', three)
c = watch(60, 1) check('a few dropped frames change nothing', has(c, 'multi=3'), c)
c = watch(9, 10) check('stuttering lowers motion one step', has(c, 'multi=2') and has(c, 'nvidia'), c)
c = watch(9, 10) check('still stuttering turns motion off', not has(c, 'multi=') and has(c, 'nvidia'), c)
local _, eased = watch(9, 10) check('then upscaling, and says so', eased == 'smooth motion and upscaling turned off', eased)
_, _, p, watch = play(hd, 'live', three) p['core-idle'] = true
c = watch(60, 10) check('pausing or buffering is not stuttering', has(c, 'multi=3'), c)
_, _, _, watch = play(hd, 'live', function(s, all) three(s) all.protect = false end)
c = watch(60, 10) check('protection can be turned off', has(c, 'multi=3'), c)

local own = function(s, all) all.shows = {['My Show'] = {mode = 'anime', presets = {anime1080 = {motion = 3, upscaler = 'none'}}}} end
n, c = play({w = 1920, h = 1080, title = 'My Show - Part 1 - The End (2x13)'}, 'auto', own)
check('a show uses its own settings', n == 'anime1080' and has(c, 'multi=3'), n..' '..c)
n, c = play({w = 1920, h = 1080, title = 'My Shower'}, 'auto', own) check('other titles do not', n == 'live1080' and has(c, 'multi=2'), n..' '..c)

local loud = function(_, all) all.night = true end
_, _, p = play(hd, 'live', loud) check('night mode adds its filter', has(p.command or '', 'af add @svnight'), p.command)
_, _, p = play({w = 1920, h = 800, sound = 'spdif-truehd'}, 'live', loud)
check('night mode leaves passthrough alone', p.command == nil and shown.night_blocked == true, p.command)
_, c = play(hd, 'live', function(_, all) all.original = true end) check('a new video always starts enhanced', has(c, 'multi=2'), c)
print(failed == 0 and 'ALL PASSED' or failed..' FAILED')
real.command('quit '..(failed == 0 and 0 or 1))
