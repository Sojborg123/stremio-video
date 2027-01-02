-- Applies the active preset from settings.json to Stremio's player. Edit it with "Stremio Video.exe".
local mp = require 'mp'
local utils = require 'mp.utils'
local dir = debug.getinfo(1, 'S').source:match('^@(.*[/\\])')
-- The installer brings a small engine for any graphics card. Without it, HyperMPV's faster NVIDIA engine is used.
local mac = os.getenv('STREMIO_MAC_RESOURCES')
local portable = mac or utils.file_info(dir..'engine') ~= nil
local root = mac or portable and dir..'engine/' or 'C:/workspace/HyperMPV/'
-- The strongest upscaler, noise removal and film model: too big for the installer, and too heavy for most graphics cards.
local extra = not portable and utils.file_info(dir..'extra') ~= nil
local bin = mac or mp.command_native({'expand-path', '~~exe_dir/'})
local tools = {
    python = root..(mac and 'python/bin/python3' or 'python.exe'),
    player = root..(mac and 'mpv' or 'mpv.com'),
    ffmpeg = utils.join_path(bin, mac and 'ffmpeg' or 'ffmpeg.exe'),
    ffprobe = utils.join_path(bin, mac and 'ffprobe' or 'ffprobe.exe'),
}
if ... == 'tools' then return tools end   -- english.lua runs in another player script
local ffmpeg = tools.ffmpeg
local vpy = dir..'enhance.vpy'
local shaders = {
    artcnn = root..(portable and 'artcnn.glsl' or 'portable_config/shaders/Ani4Kv2_ArtCNN_C4F32_i2.glsl'),
    fsrcnnx = root..(portable and 'fsrcnnx.glsl' or 'portable_config/shaders/FSRCNNX_x2_16_0_4_1.glsl'),
}
-- In 4K the graphics card removes noise by itself: the trip of such large pictures through the PC's memory takes too long. See installer/noise.py.
local calm = dir..'noise.glsl'
-- The player keeps its finished shaders there. Without a place for them it makes them anew for every video, which takes seconds.
mp.set_property('gpu-shader-cache-dir', dir..'compiled')
-- What Stremio and the user's own config chose, for videos that are left alone.
local own_deband, own_shaders = mp.get_property_bool('deband', false), mp.get_property_native('glsl-shaders') or {}
local own_deinterlace = mp.get_property('deinterlace', 'no')
-- Film sound as if from speakers around the listener, see installer/surround.py. As loud as without it, and speech keeps its tone.
-- ffmpeg reads the path twice: first the quotes come off, then the backslashes.
local around = ("aformat=channel_layouts=7.1:sample_rates=48000[a];amovie=filename='%s'[ears];[a][ears]"
    .."headphone=map=FL|FR|FC|LFE|BL|BR|SL|SR:hrir=multich:gain=30:lfe=-6,alimiter=limit=0.94:level=false")
    :format(((dir..'surround.wav'):gsub("[\\:']", '\\%0'):gsub("'", "'\\''")))
local sound_filters = {
    svsurround = ('lavfi=graph=%%%d%%%s'):format(#around, around),
    -- Quiet speech +8 dB, loud effects down. On a real film this cut the loudness range from 21 to 8 LU.
    svnight = 'lavfi=[acompressor=threshold=-30dB:ratio=4:attack=15:release=300:makeup=8dB:knee=6,alimiter=limit=0.89:level=false]',
}
-- Must stay the first filter. Drops the frames before the spot that was jumped to: nobody sees them, and smooth motion
-- would need seconds for them.
local skip_filter = 'lavfi=[shuffleframes=-1:enable=0]'
local settings, stamp, original, timer, last_status, ready, menu, later
local function say(words, action, seconds) mp.osd_message(mac and action and words..'   E: '..action or words, seconds) end   -- the menu has a better one
local has_ffi, ffi = pcall(require, 'ffi')   -- Stremio's player runs LuaJIT, which can ask Windows for things. Other builds go without the menu.
local windows = not mac and has_ffi and ffi.load('kernel32')
local rtx = false   -- does a card for RTX Video drive a screen?
if windows then
    ffi.cdef [[
        int SetEnvironmentVariableA(const char *, const char *);
        int MoveFileExA(const char *, const char *, unsigned);
        typedef struct { unsigned size; char name[32], card[128]; unsigned flags; char id[128], key[128]; } SV_SCREEN;
        int EnumDisplayDevicesA(const char *, unsigned, SV_SCREEN *, unsigned);
    ]]
    local screen, user = ffi.new('SV_SCREEN'), ffi.load('user32')
    screen.size = ffi.sizeof(screen)
    for n = 0, 31 do
        if user.EnumDisplayDevicesA(nil, n, screen, 0) == 0 then break end
        rtx = rtx or ffi.string(screen.card):find(' RTX ', 1, true) ~= nil
    end
end
local loaded, applied, attempts = false, '', 0
local state = {preset = 'off', text = 'Ready'}   -- what the settings window shows
local compare = false                            -- show the original picture; only until the next video
local calmness                                   -- how much noise.glsl takes away, nil if it is not in use
local active, ease, steady, mark = false, 0, 0, 0   -- stutter protection: steps lowered, steady seconds, dropped frames
local light, eased_for = false, {}               -- lighter smooth motion in 4K, and the settings that this and ease are for
-- What titles.py said: per show if it is animated, which genres.json keeps, per episode when its intro and ending run, {intro = {{from, to}}, ending = {}}.
-- And what it was asked.
local animated, parts, asked = {}, {}, {}
local jumping, target, there = false, 0, 0       -- since when the player is on its way to another spot, also right after opening, and when it got there
local late, dropped, plain, rest = 0, 0, -1, 0.5   -- pictures that came late, all that were dropped, and from where on the next ones are plain for that, for how long
local opened, skipped, offer = 0, {}, nil        -- when the video opened, the parts that were dealt with in it, and what E does for now: {till, act}
local shown, tiny, spared = math.huge, false, false   -- how wide the picture is, if that is too small to see improvements, and if some rest for that
local KINDS = {intro = 'Intro', ending = 'Outro'}
-- For the menu: the upscaler, smooth motion and noise removal that are in use, nil if not possible. More than stereo sound?
local sharpening, moving, calming, surround
local page                                       -- the menu, the panel and the settings in Stremio's own page, in our build of Stremio, see page.lua
local level                                      -- makes all videos equally loud, see level.lua
local subs                                       -- how subtitles look and where they stand, see subs.lua
local atmos                                      -- hands film sound to Dolby Atmos for Headphones, see atmos.lua, nil if that is not there

-- "Show - Episode (1x02)" is remembered as "Show". Never falls back to the file name: links can contain account keys.
local function show_name()
    local title = mp.get_property('force-media-title', '')
    return title:match('^(.-) %- .* %(%d+x%d+%)$') or title
end

-- 4K and HDR are better than what prepare.py makes, which starts from normal 1080p. Nil while the video is still opening.
local function too_good()
    local v = mp.get_property_native('video-params') or {}
    if later and later.showing() then return false end
    return v.gamma and (v.gamma ~= 'bt.1886' or v.w > 1920 or v.h > 1088)
end

-- In a window much smaller than the video, such as the one that stays on top of a game, nobody sees what the improvements do, and they make both stutter.
-- There they rest, but smooth motion shows at any size.
local function resting() return tiny and not applied:find('multi=', 1, true) end

-- Our files are written to a draft that then takes their place in one step: nobody reads half of one, and closing Stremio in the middle leaves the old one.
-- os.rename does not replace a file on Windows, MoveFileEx does.
local function save(name, text)
    local file, draft = dir..name, dir..name..'.tmp'
    local f = io.open(draft, 'wb')
    if not f then return end
    local _, unwritten = f:write(text)
    local _, unclosed = f:close()
    if unwritten or unclosed then return os.remove(draft) and nil end   -- a full disk: the old one stays
    if mac then return os.rename(draft, file) end
    if windows and windows.MoveFileExA(draft, file, 1) ~= 0 then return true end
    -- A program that reads it just now can stop the step: then as it was before.
    os.remove(draft)
    f = io.open(file, 'wb')
    if f then f:write(text) f:close() return true end
end

-- Written on every change, and every 2 seconds so the window can tell that Stremio is open.
local function publish()
    state.english = mp.get_property_native('user-data/stremio_video_english')
    state.prepared = later and later.showing() and true or nil
    state.atmos = atmos and atmos.says() or nil
    -- For prepare.py: what to go on from, and if the graphics card or the connection is busy with it.
    local title = mp.get_property('force-media-title', '')
    state.playing = loaded and title ~= '' and {title = title, duration = mp.get_property_number('duration', 0), bytes = mp.get_property_number('file-size', 0),
        live = active and not resting(), drawn = animated[show_name()], uhd = too_good(), short = mp.get_property_number('demuxer-cache-duration', 99) < 20 and mp.get_property_number('time-remaining', 0) > 30, paused = mp.get_property_native('pause'), drops = mp.get_property_number('frame-drop-count', 0),
        begun = mp.get_property_number('time-pos', 0) > 120} or nil
    local text = utils.format_json(state)
    if last_status and text == last_status.text and mp.get_time() - last_status.time < 2 then return end
    if save('status.json', text) then last_status = {text = text, time = mp.get_time()} end
end
local function status(preset, text)
    state.preset, state.text = preset, text
    publish()
end

local function read(name)
    local f = io.open(dir..name, 'rb')
    if not f then return end
    local text = f:read('*a')
    f:close()
    return text
end
local recommended = read('recommended.json') or '{"presets": {}}'
local grainy = utils.parse_json(read('grain.json') or '{}') or {}   -- by show and preset: what "Auto" found out about its noise, see grain.py
local unknown                                    -- what grain.py has to look at
animated = utils.parse_json(read('genres.json') or '{}') or {}   -- so that the next video of a show begins with the right settings

local function whole(new) return type(new) == 'table' and type(new.presets) == 'table' end
-- Returns true when settings.json changed. A half-written file fails to parse and is retried.
local function reload()
    -- Nothing was changed yet after installing: there is no settings.json.
    local text = read('settings.json') or not stamp and recommended
    if not text or text == stamp then return false end
    local new = utils.parse_json(text)
    if not whole(new) then
        if stamp then return false end   -- half written: the next look finds all of it
        new = utils.parse_json(recommended)   -- broken from the start: the file stays as it is until something is changed, see store()
    end
    local advice = utils.parse_json(recommended)   -- for what is newer than the file
    for name, preset in pairs(advice.presets) do new.presets[name] = new.presets[name] or preset end
    if mac then
        for _, p in pairs(new.presets) do
            p.motion, p.noise, p.hdr = 1, 0, false
            if p.upscaler == 'janai' then p.upscaler = 'artcnn' end
            if p.upscaler == 'rtx' then p.upscaler = 'fsrcnnx' end
        end
    end
    new.later = new.later or advice.later
    compare = stamp ~= nil and new.original == true
    settings, stamp = new, text
    return true
end

local function own(show) return (settings.shows or {})[show] or {} end
local function preset(name) return (own(show_name()).presets or {})[name] or settings.presets[name] end

local function has_vapoursynth()
    if ready == nil then
        -- Windows would look for these in Stremio's folder, not in the engine's. Load them by full path first.
        for _, name in ipairs(portable and {'vcruntime140', 'vcruntime140_1', 'msvcp140', 'msvcp140_atomic_wait', 'vcomp140'} or {}) do
            package.loadlib(root..name..'.dll', '*')
        end
        ready = utils.file_info(vpy) ~= nil and package.loadlib(root..'VSScript.dll', '*') ~= nil
    end
    return ready
end

-- shortcut: for titles that Stremio's catalogue lacks, and before it answers, Japanese audio in at most two languages counts as anime.
local function is_anime()
    local known, langs, count, japanese = animated[show_name()], {}, 0, false
    if known ~= nil then return known end
    for _, t in ipairs(mp.get_property_native('track-list') or {}) do
        local lang = t.type == 'audio' and not t.external and (t.lang or ''):lower():match('^%a+')
        if lang and not langs[lang] then
            langs[lang], count = true, count + 1
            japanese = japanese or lang == 'ja' or lang == 'jpn' or lang == 'jp'
        end
    end
    return japanese and count <= 2
end

-- The picture that shows. Before the player begins, it is the one that will, with what its file says about it.
local function picture()
    local v, chosen = mp.get_property_native('video-params') or {}, mp.get_property_native('current-tracks/video')
    local id = not chosen and mp.get_property_number('vid')
    for _, t in ipairs(not chosen and mp.get_property_native('track-list') or {}) do
        if t.type == 'video' and (t.id == id or not id and not t.image) then chosen = t break end
    end
    return chosen or {}, v.w or chosen and chosen['demux-w'], v.h or chosen and chosen['demux-h'], v.gamma or 'bt.1886', v.primaries or 'bt.709'
end

-- What this video should get: preset name, filter chain, deband, shader, strength for noise.glsl. Nil while the video is still opening.
local function plan()
    local track, w, h, gamma, primaries = picture()
    if not settings or not w or not h then return end
    spared = false
    local show, uhd, old = show_name(), w > 1920 or h > 1088, w < 960
    local kind = own(show).mode or settings.mode
    if kind == 'off' or track.image then
        sharpening, moving, calming, unknown = nil, nil, nil, nil
        return 'off', {}, own_deband, ''
    end
    if kind == 'auto' and not old then kind = is_anime() and 'anime' or 'live' end
    local name = old and 'sd' or kind..(uhd and '4k' or '1080')
    local p = preset(name)
    if not p then return 'off', {}, own_deband, '' end
    if compare then return name, {}, own_deband, '' end   -- the menu keeps offering what it did
    sharpening, moving, calming = nil, nil, nil
    local made = later and later.showing()
    if made then   -- only an upscaler that works live is left to do
        p = {upscaler = (shaders[made.upscaler] or made.upscaler == 'rtx') and made.upscaler or 'none', motion = 1, deband = p.deband}
    elseif later and later.expected() then return end

    local fps = track['demux-fps'] or 0
    local sdr = gamma == 'bt.1886' and (primaries == 'bt.709' or old)
    local dovi = track['dolby-vision-profile'] or 0
    -- The portable engine is only fast enough for 2x, and not for 4K. Interlaced video turns into 50 or 60 fps by itself.
    local possible = not mac and fps >= 23 and fps <= 30.1 and not (portable and uhd)
        and not (old and (mp.get_property_native('video-frame-info/interlaced') or mp.get_property_native('deinterlace-active')))
    local motion = possible and p.motion > 1 and has_vapoursynth() and (portable and 2 or p.motion) or 1
    local upscaler = not uhd and sdr and p.upscaler or 'none'
    local cleanable = not mac and fps <= 60.1
    if uhd then cleanable = cleanable and w <= 4096 and h <= 2304 else cleanable = cleanable and extra and has_vapoursynth() end
    -- An RTX 4080 enlarges 131 pictures per second with AnimeJaNai, and 100 when half of them are made in between.
    if upscaler == 'janai' and not (cleanable and fps * motion < 65) then upscaler = 'fsrcnnx' end
    local amount = p.noise
    unknown = nil
    if amount == 'auto' then
        amount = grainy[show..' '..name]
        unknown = not amount and cleanable and show..' '..name or nil
    end
    local noise = cleanable and amount or 0
    -- The best noise removal takes as long as each of those, so there is no time for both, nor for more pixels or frames.
    local quick = uhd or fps > 30.1 or motion > 1 and upscaler == 'janai'

    local key = {tostring(settings.protect)}
    for k, v in pairs(p) do key[#key+1] = k..'='..tostring(v) end
    table.sort(key)   -- the order of pairs() can differ after reading the same settings again
    key = table.concat(key, ' ')
    if eased_for[name] ~= key then eased_for[name], ease, light = key, 0, light and not uhd end
    -- The first step in 4K only makes smooth motion work on a smaller picture. The next videos then start that way.
    if uhd and motion > 1 and ease > 0 and not light then light, ease = true, ease - 1 end
    local smaller = uhd and motion > 1 and light
    -- Gives up one thing per step, the heaviest first.
    local left, gone, eased = ease, {}, smaller and 'lighter smooth motion, slightly softer' or nil
    local function step(possible)
        if left > 0 and possible then left = left - 1 return true end
    end
    while step(motion > 1) do
        motion = motion - 1
        if motion > 1 then eased = 'smooth motion lowered to 2x' else gone[1] = 'smooth motion' end
    end
    if step(noise > 0 and not quick) then quick, eased = true, 'lighter noise removal' end
    if step(noise > 0) then noise, gone[#gone+1] = 0, 'noise removal' end
    if step(upscaler == 'janai') then upscaler, eased = 'fsrcnnx', 'lighter upscaling' elseif #gone > 0 then eased = nil end
    if step(upscaler ~= 'none') then upscaler, gone[#gone+1], eased = 'none', 'upscaling', nil end
    ease, state.eased = ease - left, eased or #gone > 0 and table.concat(gone, ' and ')..' turned off' or nil
    if not uhd and sdr and not made then sharpening = upscaler end
    if possible and not made then moving = motion end
    if cleanable and not made then calming = noise end

    -- What was loaded already is kept, so that it is there at once in a large window again, see aim(). RTX Video costs next to nothing.
    spared = tiny and (noise > 0 or upscaler == 'janai')
    if spared and (motion > 1 or not applied:find('vapoursynth', 1, true)) then
        noise = 0
        if upscaler == 'janai' then upscaler = 'none' end
    end

    local work = {}   -- for enhance.vpy
    if noise > 0 and not uhd then work[1] = 'noise='..noise..(quick and ',quick=1' or '') end
    if motion > 1 then
        work[#work+1] = ('multi=%d,scene=%d%s%s'):format(motion, p.scene and 1 or 0, (smaller or uhd and tiny) and ',size=1080' or '',
            extra and name:find('^live') and ',film=1' or '')
    end
    if upscaler == 'janai' then work[#work+1] = 'upscale=1' end
    local vpp = {}   -- for the graphics card's own video processor
    if not uhd and sdr and upscaler == 'rtx' then
        local scale = math.floor(math.min(3840 / w, 2176 / h, 4) * 2) / 2
        if scale * h == 1088 then scale = scale - 0.5 end   -- the driver leaves the last 8 of 1088 lines green
        vpp[1] = string.format('scale=%g:scaling-mode=nvidia', scale)
    end
    if not uhd and sdr and p.hdr then vpp[#vpp+1] = 'nvidia-true-hdr=yes' end
    if #vpp > 0 and motion > 1 or #vpp > 0 and upscaler == 'janai' then work[#work+1] = 'ten=1' end
    local chain, shader = {}, uhd and noise > 0 and calm or not uhd and sdr and shaders[upscaler] or ''
    if #work > 0 then
        chain[1] = skip_filter
        -- Filters lose what Dolby Vision says about each picture. Profile 5 has no normal picture underneath, so there it is worked in first: that comes within 1 of
        -- 1023 levels of how the player shows it itself. The others have HDR10 underneath, which comes closer than working it in (1 against 2.5 levels).
        if dovi == 5 then chain[#chain+1] = 'lavfi=[libplacebo=format=p010:colorspace=bt2020nc:color_primaries=bt2020:color_trc=smpte2084:tonemapping=clip:apply_dolbyvision=1]'
        elseif dovi > 0 then chain[#chain+1] = 'format=dolbyvision=no' end
        -- The player keeps so many times 12 frames, and fills that up first: the fewer, the sooner the picture is back after a jump. But it must hold every
        -- frame that is asked for again (the best noise removal goes back 34, the light one 8), or this whole filter is dropped. And every frame that
        -- is still being worked on, or the player crashes. For smooth motion those are only 6: it makes two pictures or more of each.
        chain[#chain+1] = string.format('vapoursynth=file=%%%d%%%s:concurrent-frames=12:buffered-frames=%d:user-data="%s"', #vpy, vpy,
            work[1]:find('^multi') and 1 or noise > 0 and not quick and 6 or 2, table.concat(work, ','))
    end
    if #vpp > 0 then chain[#chain+1] = 'd3d11vpp='..table.concat(vpp, ':') end
    -- It looks at the next picture as well, so it shows each one when that has come. This keeps them together with the sound.
    if shader == calm and fps > 0 then chain[#chain+1] = ('lavfi=[setpts=PTS-%.6f/TB]'):format(1 / fps / motion) end
    -- Smooth motion makes its pictures from the ones next to them, noise included. Those tell less about what is noise, so more of it is left to take away.
    return name, chain, p.deband, shader, shader == calm and (noise > 1 and 200 or 60) * (motion > 1 and 1.5 or 1) or nil
end

local function ours(list)
    local n = 0
    for _, f in ipairs(list or mp.get_property_native('vf') or {}) do
        if (f.label or ''):match('^sv%d') then n = n + 1 end
    end
    return n
end

-- Undecoded sound sent straight to a receiver cannot be changed.
local function passthrough() return mp.get_property('audio-params/format', ''):find('spdif', 1, true) ~= nil end

local function sound()
    if not settings then return end
    surround = not passthrough() and not (atmos and atmos.on()) and mp.get_property_number('audio-params/channel-count', 0) >= 5
    state.night_blocked = settings.night == true and passthrough() or nil
    local wanted, present = {}, {}
    if settings.surround and surround and (settings.stremio or {}).surround ~= false then wanted[1] = 'svsurround' end
    if settings.night and not passthrough() then wanted[#wanted+1] = 'svnight' end
    for _, f in ipairs(mp.get_property_native('af') or {}) do
        if sound_filters[f.label or ''] then present[#present+1] = f.label end
    end
    if table.concat(wanted) == table.concat(present) then return end
    for _, label in ipairs(present) do mp.commandv('af', 'remove', '@'..label) end
    for _, label in ipairs(wanted) do mp.commandv('af', 'add', '@'..label..':'..sound_filters[label]) end
end

local function restore()
    if original and ours() > 0 then mp.set_property_native('vf', original) end
    original, applied = nil, ''
end

local function title() return mp.get_property('force-media-title', '') end
-- Another version of an episode can have its intro at another time.
local function episode() return title()..' '..math.floor(mp.get_property_number('duration', 0)) end

-- Chapters that name the opening and the ending are exact. An "Intro" next to an "Opening" is what comes before that. In an anime both last a minute and
-- a half, so a chapter that does is one of them without a name as well, unless there are two.
local function chapters()
    local list, length, found, nameless = mp.get_property_native('chapter-list') or {}, mp.get_property_number('duration', 0), {}, {}
    for i, chapter in ipairs(list) do
        local name, from, to = (chapter.title or ''):lower(), chapter.time, (list[i+1] or {time = length}).time
        local half = from > length / 2 and 'ending' or 'intro'
        local function is(word) return name:find('%f[%a]'..word..'%f[%A]') end
        local kind = (is('opening') or name:find('^%W*op%f[%A]')) and 'intro' or is('intro') and 'before'
            or (is('ending') or is('outro') or is('credits') or name:find('^%W*ed%f[%A]')) and 'ending'
        if kind and to - from >= 10 and to - from <= (kind == 'ending' and 600 or 240) and (kind == 'ending') == (half == 'ending') then
            found[kind] = found[kind] or {}
            table.insert(found[kind], {from, to})
        elseif math.abs(to - from - 90) < 2 and not name:gsub('chapter', ''):find('%a') and is_anime() then
            nameless[half] = nameless[half] and {} or {{from, to}}
        end
    end
    found.intro = found.intro or found.before
    for half, times in pairs(nameless) do found[half] = found[half] or times[1] and times end
    return found
end

-- Times that begin or end near a chapter do so exactly there. With sure, those that do not are left out.
local function fit(times, sure)   -- sure: how many of its two ends have to be near a border
    local list, length, fitting = mp.get_property_native('chapter-list') or {}, mp.get_property_number('duration', 0), {}
    local function near(at)
        local border, gap = nil, 3   -- seconds
        for i = 1, #list + 1 do
            local this = list[i] and list[i].time or length
            if math.abs(this - at) < gap then border, gap = this, math.abs(this - at) end
        end
        return border
    end
    for _, part in ipairs(times or {}) do
        local from, to = near(part[1]), near(part[2])
        if (from and 1 or 0) + (to and 1 or 0) >= sure then fitting[#fitting+1] = {from or part[1], to or part[2]} end
    end
    return fitting
end

-- Until 1.3.0, one setting stood for both.
local function skips(kind)
    local own = settings['skip_'..kind]
    if own == nil then own = settings.skip end
    return own ~= false
end

-- What songs.py does for this video. skip, offer: the parts it found, {intro = {{from, to}}}. jobs: what it still has to listen to, busy: what it listens
-- to now, sought: the kinds it was asked for.
local hunt
local function start_hunt() hunt = {of = episode(), skip = {}, offer = {}, jobs = {}, sought = {}} end

-- In job: what is "find", which takes seconds, or "learn", which listens to minutes of the video. kind: intro or ending. listed: all times that chapters or
-- the list say.
local function listen(job)
    local mine, path, own = hunt, mp.get_property('path', ''), nil
    for _, t in ipairs(mp.get_property_native('track-list') or {}) do
        if t.type == 'audio' and not t.external then own = own or t end
    end
    -- A torrent would have to fetch those parts first.
    if not own or path:find('^https?://[^/]+/'..('%x'):rep(40)..'/') then mine.offer[job.kind] = job.listed[job.kind] return end
    mine.busy = job
    job.id = mp.command_native_async({name = 'subprocess', playback_only = true, capture_stdout = true, args = {
        tools.python, dir..'songs.py', job.what, job.kind, ffmpeg, path, tostring(own['ff-index']), tostring(mp.get_property_number('duration', 0)),
        tostring(mp.get_property_number('file-size', 0)), title(), utils.format_json(job.listed)}}, function(ok, r)
        mine.busy = nil
        if job.stopped and job.what == 'find' then   -- again as soon as enough is loaded
            job.stopped = nil
            table.insert(mine.jobs, 1, job)
            return
        end
        local found = ok and utils.parse_json(r.stdout or '')
        if type(found) ~= 'table' then found = job.what == 'find' and {offer = job.listed} or {} end
        if job.what == 'find' or found[job.kind] then mine.skip[job.kind], mine.offer[job.kind] = found[job.kind], (found.offer or {})[job.kind] end
        if found.new then mine.jobs[#mine.jobs+1] = {what = 'learn', kind = job.kind, listed = job.listed} end
    end)
end

-- It must not take the connection away from the video that plays, so it waits until enough of that is loaded. Only the intro cannot wait.
local function study()
    local left, job, busy = mp.get_property_number('time-remaining', 1e9), hunt.jobs[1], hunt.busy
    local ahead = mp.get_property_native('demuxer-cache-idle') and 1e9 or mp.get_property_number('demuxer-cache-duration', 0)   -- idle: it needs no more
    if job and not busy and (job.what == 'find' and job.kind == 'intro' or ahead >= math.min(60, left - 5)) then
        listen(table.remove(hunt.jobs, 1))
    elseif busy and not busy.stopped and (busy.what == 'learn' or busy.kind == 'ending') and ahead < 5 and left > 30 then
        busy.stopped = true
        mp.abort_async_command(busy.id)
    end
end

-- Lets it look for the opening and the ending of this video. A switch that is turned on later adds its kind then.
local function search()
    if not title():find('%(%d+x%d+%)$') then return end   -- films are never skipped through
    if hunt.of ~= episode() then start_hunt() end   -- just after opening, the title can still be that of the previous video
    local known, list, short, named = parts[episode()], mp.get_property_native('chapter-list') or {}, false, chapters()
    local listed = {maybe = known.maybe, named = {intro = named.intro ~= nil, ending = named.ending ~= nil}, drawn = is_anime()}
    for i = 2, #list do short = short or list[i].time - list[i-1].time < 120 end
    for _, kind in ipairs({'intro', 'ending'}) do
        -- Where an anime's chapters mark parts as short as an opening, one that no chapter confirms is another episode's.
        local unsure = fit((known.maybe or {})[kind], 2)
        listed[kind] = named[kind] or #unsure == 1 and unsure or fit(known[kind], short and is_anime() and 1 or 0)
        if skips(kind) and not hunt.sought[kind] then
            hunt.sought[kind] = true
            table.insert(hunt.jobs, kind == 'intro' and 1 or #hunt.jobs + 1, {what = 'find', kind = kind, listed = listed})
        end
    end
    study()
end

local schedule, sync
local SPARED = 'improvements rest in a small window'
-- Asks titles.py about the video: its genre, and when the intro and the ending run.
local function learn()
    local this, show, duration = episode(), show_name(), mp.get_property_number('duration', 0)
    if not settings or title() == '' or duration < 300 then return end
    local extent = (skips('intro') or skips('ending')) and 'skip' or 'genre'
    if asked[this] == 'skip' or asked[this] == extent then
        if parts[this] and extent == 'skip' then search() end   -- opened again
        return
    end
    asked[this] = extent
    local command = {tools.python, dir..'titles.py', title(), tostring(duration), extent}
    mp.command_native_async({name = 'subprocess', playback_only = false, capture_stdout = true, args = command}, function(ok, r)
        local found = ok and utils.parse_json(r.stdout or '')
        if type(found) ~= 'table' then found = {} end
        if found.animated ~= nil and found.animated ~= animated[show] then
            animated[show] = found.animated
            save('genres.json', utils.format_json(animated))
        end
        parts[this] = found.parts or {}
        if extent == 'skip' and this == episode() then search() end
        schedule()
    end)
end

-- Shows a line, and what E does as long as it is there.
local function ask(words, action, seconds, act)
    offer = {till = mp.get_time() + seconds, act = act}
    say(words, action, seconds)
end
local function go(to) mp.commandv('seek', to, 'absolute+exact') end

-- Jumps over the intro and the ending where nobody speaks, once each: whoever goes back to them wants to see them. What is less certain is up to E.
local function skip_parts()
    if not loaded or jumping or not settings or mp.get_property_native('core-idle') then return end
    local at, length = mp.get_property_number('time-pos', 0), mp.get_property_number('duration', 0)
    for kind, name in pairs({intro = 'Intro', ending = 'Outro'}) do
        for _, way in ipairs({'skip', 'offer'}) do
            for _, part in ipairs(skips(kind) and hunt[way][kind] or {}) do
                local from, to = unpack(part)
                if at >= from and at < to - 2 and not skipped[from] then
                    skipped[from] = true
                    local function skip()
                        local left = mp.get_property_number('time-pos', 0)
                        -- Stremio only goes on to the next episode from the last minute of this one, so with nothing left, to just before the end.
                        go(to > length - 5 and length - 2 or to)
                        ask(name..' skipped', 'Go back', 7, function() go(left) say('') end)
                    end
                    if way == 'offer' then ask(name, 'Skip '..name, 10, skip) else skip() end
                end
            end
        end
    end
end

-- For the menu's key. Says whether it did something.
local function answer()
    local this = offer
    offer = nil
    if not this or mp.get_time() > this.till then return false end
    this.act()
    return true
end

-- Tells enhance.vpy which part of the video needs no improvement. That works at once, but it still has to pass those pictures on. For jumps see jump.lua.
local function aim()
    if windows then windows.SetEnvironmentVariableA('STREMIO_VIDEO_REST', resting() and '-1 1e9' or ('%.3f %.3f'):format(plain, plain + rest)) end
end

local skipping
-- Drops what comes before the spot in the first filter. That only listens once the first frame after the jump has reached it.
local function jump(spot)
    jumping, target = mp.get_time(), spot
    if later then later.jumping = true end
    if skipping then skipping:kill() end
    if not applied:find(skip_filter, 1, true) then return end
    -- Improved pictures are made with those before them. The second pair of brackets keeps only the first of two values that come when the length is unknown.
    spot = math.min(spot, (mp.get_property_number('duration', spot))) - 0.2
    skipping = mp.add_periodic_timer(0.01, function()
        if mp.commandv('vf-command', 'sv1', 'enable', ('lt(t,%.3f)'):format(spot), 'shuffleframes') then skipping:kill() end
    end)
end
local function arrived()
    jumping, there = false, mp.get_time()
    if later then later.jumping = false end
    if skipping then skipping:kill() end
end

-- The player leaves out pictures that come too late, but the filters make them all the same, and stay late. So the next ones are plain until it is ahead
-- again: for half a second, or twice as long as the last time if that was a moment ago.
local function catch_up()
    if not loaded then return end
    local drops = mp.get_property_number('frame-drop-count', 0)
    late, dropped = math.max(0, late - 0.5) + math.max(0, drops - dropped), drops
    if late < 3 or jumping or resting() or not applied:find('vapoursynth', 1, true) then return end
    local at = mp.get_property_number('time-pos', 0)
    late = 0
    if at >= plain and at < plain + rest then return end   -- those were begun before
    local again = at >= plain and at < plain + rest + 10
    rest = again and math.min(rest * 2, 30) or 0.5
    if again then mark = mark - 1000 end   -- for protect(): plain pictures are none to be content with
    plain = at
    aim()
end

-- After the filters changed. The frames that had reached the old ones are lost, so the video goes back for them. Then picture and sound begin together.
local function again()
    if not jumping and mp.get_time() > there + 1 then mp.commandv('seek', 0, 'relative+exact')
    elseif (mp.get_property_native('video-params') or {}).gamma then mp.commandv('seek', target, 'absolute+exact')
    else jump(target) end   -- no frame has been here yet
end

sync = function()
    if not loaded then return end
    learn()
    if later then later.hidden = compare or settings ~= nil and (own(show_name()).mode or settings.mode) == 'off' end
    local name, chain, deband, shader, strength = plan()
    if not name then return end
    state.show, state.original = show_name(), compare or nil
    active = #chain > 0 or shader ~= ''
    mp.set_property('deinterlace', name == 'sd' and not compare and 'auto' or own_deinterlace)
    mp.set_property_bool('deband', deband and true or false)
    mp.set_property_native('glsl-shaders', shader ~= '' and {shader} or own_shaders)
    if strength and strength ~= calmness then mp.set_property('glsl-shader-opts', 'sigma='..strength) end
    calmness = strength
    -- 4K pictures stay inside the graphics card, unless a filter outside of it needs them. NVIDIA's own decoder brings those out twice as fast.
    -- Whoever turned hardware decoding off in Stremio keeps that.
    local _, w, h = picture()
    local outside = table.concat(chain):find('vapoursynth', 1, true)
    local decoder = mac and 'auto-safe' or outside and rtx and 'nvdec-copy,auto-copy' or not outside and name ~= 'off' and (w > 1920 or h > 1088) and 'd3d11va,auto-copy' or 'auto-copy'
    local now = mp.get_property('hwdec', 'no')
    if now ~= 'no' and now ~= decoder then mp.set_property('hwdec', decoder) end
    if #chain == 0 then
        restore()
        status(name, compare and 'original picture' or later and later.showing() and 'prepared picture' or spared and SPARED or shader ~= '' and 'upscaling' or 'normal playback')
        return
    end
    for i, f in ipairs(chain) do chain[i] = '@sv'..i..':'..f end
    local vf, present = table.concat(chain, ','), ours()
    if vf == applied and present == #chain then
        if name ~= state.preset then status(name, state.text) end   -- the genre was guessed wrong, but both presets do the same
        return
    end
    -- Stremio replaces the filter list when it refreshes the display mode; stop fighting it after a few tries.
    if attempts >= 4 then return end
    attempts = attempts + 1
    if present == 0 then original = mp.get_property_native('vf') or {} end
    if mp.set_property('vf', vf) then
        applied, steady = vf, 0
        aim()
        if jumping or vf:find(skip_filter, 1, true) then again() end   -- the others are there at once
        status(name, 'starting')
    else
        restore()
        status(name, 'filters could not start, normal playback')
    end
end

local function resized()
    local size, _, w = mp.get_property_native('osd-dimensions') or {}, picture()
    local wide = (size.w or 0) - (size.ml or 0) - (size.mr or 0)
    if wide > 0 then shown = wide end   -- between two videos there is no window, and the next one will be as large
    local small = w ~= nil and shown <= math.min(w * 2 / 3, 1920)
    if small == tiny then return end
    tiny, attempts = small, 0
    aim()
    schedule()
end

schedule = function()
    if not loaded or timer or jumping and applied ~= '' then return end   -- it looks again after the jump
    timer = mp.add_timeout(0.08, function() timer = nil sync() end)
end

-- With "Only inside Stremio", the app is a button in this window, see inside.rs. It ends by itself.
local attached
local own_build = mac or utils.file_info(mp.command_native({'expand-path', '~~exe_dir/stremio-video.txt'}) or '') ~= nil   -- our build has all of that in its page
local function attach()
    if settings and settings.inside == true and not attached and not own_build then
        mp.command_native_async({name = 'subprocess', playback_only = false, detach = true, args = {dir..'Stremio Video.exe', '--inside', tostring(mp.get_property('pid'))}}, function() end)
    end
    attached = settings and settings.inside == true
end

-- How bright the screen can get. Windows passes on what the monitor says, and some say the same in every mode: an ASUS PG32UCDM(R) 450, also where it reaches 1000.
local told_peak
local TEST = dir..'hdr-test.mkv'                -- it must reach the screen as it is, see extras.lua
local function bright(test)
    local peak = test and 10000 or settings and tonumber(settings.peak) or 0
    if peak == (told_peak or 0) then return end
    told_peak = peak
    mp.set_property('target-peak', peak > 0 and tostring(peak) or 'auto')
end

-- Applies settings that changed.
local function follow()
    attempts = 0
    attach()
    if atmos then atmos.set(settings.atmos == true, settings.night == true) end
    if level then level.set(settings.level ~= false, settings.night == true) end
    if subs then subs.apply() end
    bright()
    sound()
    schedule()
end

-- The names, values and explanations of the settings window, see main.rs.
local UPSCALERS = {
    {'Off', 'none', 'Plain scaling to your screen.'},
    {'Natural', 'fsrcnnx', 'Closest to the original. Best for good streams. (FSRCNNX)'},
    {'Clean', 'rtx', 'Cleans up blocky, compressed streams. (RTX Video)'},
    {'Bold', 'artcnn', 'Stronger lines for rough anime. (ArtCNN)'},
    {'Best', 'janai', 'The cleanest and sharpest lines. (AnimeJaNai)'},
}
local PRESETS = {anime1080 = 'Anime 1080p', anime4k = 'Anime 4K', live1080 = 'Live action 1080p', live4k = 'Live action 4K', sd = 'DVD quality'}

-- Changes settings.json like the settings window does. That window reads the file again when it changed.
local function store(edit)
    reload()
    local found = read('settings.json')
    if found and found ~= '' and not whole(utils.parse_json(found)) then save('settings.broken.json', found) end   -- a mistake made by hand is not lost
    edit(settings)
    compare, stamp = settings.original == true, utils.format_json(settings)
    save('settings.json', stamp)
    follow()
end

-- What is being done to the picture right now, in words.
local function doing()
    local list = {}
    if later and later.showing() then list[1] = 'what was prepared' end
    if not active or compare then return list end
    for _, u in ipairs(UPSCALERS) do if u[2] == sharpening and u[2] ~= 'none' then list[#list+1] = 'sharpening to 4K ('..u[1]..')' end end
    if (moving or 1) > 1 then list[#list+1] = 'smooth motion '..moving..'x' end
    if (calming or 0) > 0 then list[#list+1] = calming > 1 and 'strong noise removal' or 'light noise removal' end
    return list
end

-- For "Auto": looks at six places of the video, once per show. Until it knows, nothing is taken away.
local function look_for_grain()
    local key, _, w, h = unknown, picture()
    local path = mp.get_property('path')
    if not key or grainy[key] or asked[key] == path or not w or mp.get_property_native('core-idle') then return end
    asked[key] = path
    mp.command_native_async({name = 'subprocess', playback_only = true, capture_stdout = true, args = {tools.python, dir..'grain.py', ffmpeg, path,
        tostring(mp.get_property_number('duration', 0)), tostring(w), tostring(h)}}, function(ok, r)
        local said = ok and r and utils.parse_json(r.stdout or '')
        if not ok or r.killed_by_us then asked[key] = nil return end   -- closed too early: the next time
        if type(said) ~= 'table' or not said.grain then return end   -- too dark, or no connection: not again and again while this one plays
        grainy[key] = said.level
        save('grain.json', utils.format_json(grainy))
        schedule()
    end)
end

-- What the menu on the video offers: only what this video can have.
local function choices()
    local list, show = {}, show_name()
    local function item(label, icon, options, at, switch, edit)
        list[#list+1] = {label = label, icon = icon, options = options, at = at, switch = switch, set = function(n) store(function() edit(n) end) end}
    end
    local function picture()   -- the preset to change: what is changed for one show stays with it
        local p, mine = preset(state.preset), own(show).presets
        if mine and not mine[state.preset] then
            mine[state.preset] = {}
            for k, v in pairs(p) do mine[state.preset][k] = v end
            p = mine[state.preset]
        end
        return p
    end
    -- values: {name, value, explanation}. What was chosen here shows at once, and gets a new try when stutter protection had turned it off.
    local function pick(label, icon, values, now, edit)
        local options, at = {}, 1
        for n, v in ipairs(values) do
            options[n] = {v[1], v[3]}
            if v[2] == now then at = n end
        end
        item(label, icon, options, at, false, function(n)
            ease, light, settings.original = 0, false, false
            edit(picture(), values[n][2])
        end)
    end
    local function switch(label, icon, key, off, on)
        item(label, icon, {{'Off', off}, {'On', on or off}}, settings[key] and 2 or 1, true, function(n) settings[key] = n == 2 end)
    end
    -- The icons are letters of Lucide's font.
    if sharpening then
        local values = {}
        for _, u in ipairs(UPSCALERS) do
            if u[2] == sharpening or (u[2] ~= 'rtx' or rtx) and (u[2] ~= 'janai' or extra and state.preset == 'anime1080') then values[#values+1] = u end
        end
        pick('Sharpen to 4K', '\238\144\146', values, sharpening, function(p, value)   -- sparkles
            p.upscaler = value
            if value ~= 'none' and value ~= 'rtx' then   -- what these do not go together with, see settle() in main.rs
                if p.motion == 3 then p.motion = 2 end
                if value ~= 'janai' then p.hdr = false end
            end
        end)
    end
    if moving then
        local fps, values = mp.get_property_number('container-fps', 24), {{'Off', 1, 'The original film look.'}}
        for n = 2, math.max(moving, (portable or state.preset:find('4k')) and 2 or 3) do values[n] = {n..'x', n, ('%.0f frames per second.'):format(fps * n)} end
        pick('Smooth motion', '\238\134\176', values, moving, function(p, value)   -- wind
            p.motion = value
            if value == 3 and p.upscaler ~= 'none' then p.upscaler = rtx and 'rtx' or 'none' end
        end)
    end
    if calming then
        pick('Remove noise and grain', '\238\153\166', {{'Off', 0, 'Film grain stays as it was made.'}, {'Light', 1, 'Removes fine noise and grain.'},
            {'Strong', 2, 'Removes heavy noise and grain, and a little detail with it.'}, {'Auto', 'auto', unknown and not grainy[unknown] and 'Looks at this video now.' or calming > 1 and 'This one is very noisy.' or calming > 0 and 'This one has some noise.' or 'This one is clean.'}},
            (preset(state.preset) or {}).noise == 'auto' and 'auto' or calming, function(p, value) p.noise = value end)   -- brush-cleaning
    end
    for _, t in ipairs(show ~= '' and mp.get_property_native('track-list') or {}) do
        if t.type == 'audio' and not t.external and not (t.lang or ''):lower():find('^en') then
            local wish = own(show).audio
            local english = wish == 'english' or wish ~= 'original' and mp.get_property('current-tracks/audio/lang', ''):lower():find('^en')
            item('English audio', '\238\131\190', {{'Off', 'This show in its original language.'}, {'On', 'This show in English.'}}, english and 2 or 1, true, function(n)   -- languages
                settings.shows = settings.shows or {}
                settings.shows[show] = settings.shows[show] or {}
                settings.shows[show].audio = n == 2 and 'english' or 'original'
            end)
            break
        end
    end
    if not passthrough() or atmos and atmos.on() then switch('Night mode', '\238\132\158', 'night', 'Louder speech, softer explosions.') end   -- moon
    if atmos and atmos.offered() then
        switch('Dolby Atmos', '\238\131\177', 'atmos', 'Film sound from around and above you.', not atmos.on() and 'First turn on Dolby Atmos for Headphones in Windows.')
    end
    if surround and (settings.stremio or {}).surround ~= false then switch('Headphone surround', '\238\131\177', 'surround', 'Makes 5.1 film sound come from around you.') end   -- headphones
    if state.preset ~= 'off' then switch('Original picture', '\238\130\186', 'original', 'Shows the video without any improvement, to compare.') end   -- eye
    return list
end

-- What the menu says about the video, and whether that is a warning.
local function about()
    if state.eased then return 'It stuttered: '..state.eased, true end
    local fps = mp.get_property_number('estimated-vf-fps', 0)
    local what = compare and 'Original picture' or spared and 'Small window: improvements rest' or later and later.showing() and 'Prepared' or own(show_name()).presets and 'Settings of this show' or PRESETS[state.preset] or 'Not improved'
    return what..(fps > 0 and ('  ·  %.0f fps'):format(fps) or '')
end

-- Lowers one setting as soon as more than 5% of the frames of a ten-second stretch are dropped.
local function protect()
    if settings.protect == false or not active or resting() or mp.get_property_native('core-idle') then steady = 0 return end
    steady = steady + 1
    local drops = mp.get_property_number('frame-drop-count', 0)
    if steady <= 8 or drops < mark then mark = drops return end   -- filters need a few seconds to settle
    if drops - mark > mp.get_property_number('estimated-vf-fps', 24) * 10 * 0.05 then
        ease, attempts, steady = ease + 1, 0, 0
        sync()
        if state.eased then say('Stuttering: '..state.eased, nil, 5) end
    elseif steady >= 18 then
        steady, mark = 8, drops
    end
end

-- Starts on the next episode while this one plays: prepare.py only uses what is left of the graphics card.
local started
local function next_one()
    local name, drawn = title(), animated[show_name()]
    local how = drawn ~= nil and (settings.later or {})[drawn and 'drawn' or 'live']
    if not later or started == name or settings.early == false or not how or mp.get_time() < opened + 60 or mp.get_property_native('core-idle')
        or how.motion == '1' and (how.noise == '0' or how.noise == 'auto') and how.upscaler ~= 'janai' and how.upscaler ~= 'sharp'   -- all of that works live
        or not name:find('%(%d+x%d+%)$') or not (utils.file_info(dir..'extra/videojanai') and utils.file_info(dir..'add-on.txt'))
        or too_good() ~= false then return end
    started = name
    mp.command_native_async({name = 'subprocess', playback_only = false, detach = true, args = {tools.python, dir..'prepare.py', 'early', name,
        tostring(mp.get_property_number('duration', 0)), tostring(mp.get_property_number('file-size', 0)), how.upscaler, how.motion, how.noise}}, function() end)
end

-- Right before the player begins, and after later.lua. With everything in place by then, nothing has to change while it plays, and the sound begins together
-- with the first picture.
mp.add_hook('on_preloaded', 60, function()
    if mp.get_property('path') == TEST then return end
    loaded, attempts, ease, steady, opened, skipped, offer = true, 0, 0, 0, mp.get_time(), {}, nil
    start_hunt()
    jumping = opened
    reload()
    compare = false
    if settings then settings.original = nil end
    resized()
    sync()
    jump(tonumber(mp.get_property('start', ''):match('^%+?([%d.]+)$')) or 0)
end)
-- The player keeps up to 2 GB of a video for jumps back. When the next one follows at once, as after an outro, all of that stays in its memory as well. It throws
-- it away when it may keep less, and loads nothing for that moment.
local function tidy()
    local most = mp.get_property_number('demuxer-max-bytes', 0)
    if most < 2 then return end
    mp.set_property_number('demuxer-max-bytes', most - 1)
    mp.add_timeout(5, function() mp.set_property_number('demuxer-max-bytes', most) end)
end
local tidying
mp.register_event('file-loaded', function()
    if not loaded then return end
    sound()
    if menu then menu(true) end
    tidying = mp.add_timeout(30, tidy)
end)
mp.register_event('end-file', function()
    if tidying then tidying:kill() tidying = nil end   -- or it would stop the next one from loading for a moment
    loaded = false
    arrived()
    if menu then menu(false) end
    if timer then timer:kill() timer = nil end
    restore()
    active, state.show, state.eased, state.original = false, nil, nil, nil
    status('off', 'Ready')
end)
mp.register_event('seek', function()
    steady = 0
    jump(mp.get_property_number('time-pos', 0))
end)
mp.register_event('playback-restart', function()
    arrived()
    schedule()
    -- While the video is paused no next picture comes, so noise.glsl would still show the one from before the jump. When it draws again, it shows the new one.
    mp.add_timeout(0.1, function()
        if not calmness or not mp.get_property_native('pause') then return end
        local same = 'sigma='..calmness   -- written in another way, which is reason enough to draw
        mp.set_property('glsl-shader-opts', mp.get_property('glsl-shader-opts') == same and same..'.0' or same)
    end)
end)
-- Up to half a second after a video begins, Stremio empties the filter list, or puts its own filter there. In most cases that is still before the first
-- picture shows.
mp.observe_property('vf', 'native', function(_, list)
    if loaded and applied ~= '' and attempts < 4 and ours(list) == 0 then
        attempts, original = attempts + 1, list
        mp.set_property('vf', applied)
        again()
    else
        schedule()
    end
end)
mp.observe_property('osd-dimensions', 'native', resized)
mp.observe_property('video-params', 'native', function(_, v)
    resized()
    if v and v.gamma and v.gamma ~= 'bt.1886' and jumping then sync() else schedule() end   -- its file did not say that this is HDR
end)
mp.observe_property('container-fps', 'number', schedule)
mp.observe_property('track-list', 'native', schedule)
mp.observe_property('force-media-title', 'string', schedule)
mp.observe_property('audio-params/format', 'string', sound)
mp.observe_property('audio-params/channel-count', 'number', sound)
mp.add_periodic_timer(0.1, skip_parts)
mp.add_periodic_timer(0.1, catch_up)
mp.add_periodic_timer(1, function()
    if jumping and mp.get_time() < jumping + 3 then return end
    if reload() then follow() end
    if loaded and settings then
        protect()
        study()
        next_one()
        look_for_grain()
    end
    if loaded and (applied ~= '' or later and later.showing()) then
        local fps = mp.get_property_number('estimated-vf-fps', 0)
        if spared then
            state.text = SPARED
        elseif fps > 0 then
            state.text = string.format('%dx%d at %.0f fps, %d dropped frames', mp.get_property_number('video-out-params/w', 0),
                mp.get_property_number('video-out-params/h', 0), fps, mp.get_property_number('frame-drop-count', 0))
        end
    end
    publish()
end)
reload()
bright()
aim()
if windows then mp.commandv('load-script', dir..'jump.lua') end
if windows and utils.file_info(dir..'atmos/AtmosBridge.exe') then
    atmos = dofile(dir..'atmos.lua')(dir, function() sound() if level then level.again(true) end end)
    if settings then atmos.set(settings.atmos == true, settings.night == true) end
end
if utils.file_info(dir..'loudness.py') and utils.file_info(dir..'speech.npz') then
    level = dofile(dir..'level.lua')(dir, tools.python, ffmpeg, show_name, function() return atmos ~= nil and atmos.on() end, save)
    if settings then level.set(settings.level ~= false, settings.night == true) end
end
if utils.file_info(dir..'subs.lua') then
    subs = dofile(dir..'subs.lua')(dir, function() return settings or {} end, store)
    subs.apply()
end
attach()
if extra then
    later = dofile(dir..'later.lua')(tools.python, ffmpeg, function() attempts = 0 sync() end, function(show) return not settings or (own(show).mode or settings.mode) == 'off' end)
end
if windows then
    menu, say = dofile(dir..'menu.lua')(choices, about, answer, function() return page and page.here() and page.toggle() end)
    state.menu = true
end
if utils.file_info(dir..'page.lua') then
    page = dofile(dir..'page.lua')({dir = dir, root = root, mac = mac ~= nil, answer = answer, python = tools.python, player = tools.player, choices = choices, about = about, doing = doing, store = store, show = show_name, state = state, UPSCALERS = UPSCALERS, test = TEST, bright = bright, rtx = rtx, extra = extra ~= nil and extra ~= false,
        atmos = atmos ~= nil, level = level, subs = subs, settings = function() return settings or {} end, addon = function() return utils.file_info(dir..'add-on.txt') ~= nil end, list = function() return utils.parse_json(read('later/list.json') or '{}') end,
        prepare = function(arguments)
            if not extra then return end
            mp.command_native_async({name = 'subprocess', playback_only = false, detach = true, args = {tools.python, dir..'prepare.py', unpack(arguments)}}, function() end)
        end})
end
publish()
