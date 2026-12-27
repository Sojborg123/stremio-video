-- Applies the active preset from settings.json to Stremio's player. Edit it with "Stremio Video.exe".
local mp = require 'mp'
local utils = require 'mp.utils'
local dir = debug.getinfo(1, 'S').source:match('^@(.*[/\\])')
-- The installer brings a small engine for any graphics card. Without it, HyperMPV's faster NVIDIA engine is used.
local portable = utils.file_info(dir..'engine') ~= nil
local root = portable and dir..'engine/' or 'C:/workspace/HyperMPV/'
local vpy = dir..'enhance.vpy'
local shaders = {
    artcnn = root..(portable and 'artcnn.glsl' or 'portable_config/shaders/Ani4Kv2_ArtCNN_C4F32_i2.glsl'),
    fsrcnnx = root..(portable and 'fsrcnnx.glsl' or 'portable_config/shaders/FSRCNNX_x2_16_0_4_1.glsl'),
}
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
local settings, stamp, original, timer, last_status, ready, menu
local loaded, resync, applied, attempts = false, false, '', 0
local state = {preset = 'off', text = 'Ready'}   -- what the settings window shows
local compare = false                            -- show the original picture; only until the next video
local active, ease, steady, mark = false, 0, 0, 0   -- stutter protection: steps lowered, steady seconds, dropped frames
local light, eased_for = false, {}               -- lighter smooth motion in 4K, and the settings that this and ease are for
-- What titles.py said: per show if it is animated, per title when the intro runs. And what it was asked, and is busy with.
local animated, intros, asked, asking = {}, {}, {}, nil
local opened, skipped = 0, {}                    -- when the video opened, and the intros that were skipped in it
local moving, surround                           -- for the menu: smooth motion now, nil if not possible. More than stereo sound?

-- Written on every change, and every 2 seconds so the window can tell that Stremio is open.
local function publish()
    state.english = mp.get_property_native('user-data/stremio_video_english')
    local text = utils.format_json(state)
    if last_status and text == last_status.text and mp.get_time() - last_status.time < 2 then return end
    local f = io.open(dir..'status.json', 'w')
    if f then f:write(text) f:close() last_status = {text = text, time = mp.get_time()} end
end
local function status(preset, text)
    state.preset, state.text = preset, text
    publish()
end

-- "Show - Episode (1x02)" is remembered as "Show". Never falls back to the file name: links can contain account keys.
local function show_name()
    local title = mp.get_property('force-media-title', '')
    return title:match('^(.-) %- .* %(%d+x%d+%)$') or title
end

local function read(name)
    local f = io.open(dir..name, 'rb')
    if not f then return end
    local text = f:read('*a')
    f:close()
    return text
end
local recommended = read('recommended.json') or '{"presets": {}}'

-- Returns true when settings.json changed. A half-written file fails to parse and is retried.
local function reload()
    -- Nothing was changed yet after installing: there is no settings.json.
    local text = read('settings.json') or not stamp and recommended
    if not text or text == stamp then return false end
    local new = utils.parse_json(text)
    if type(new) ~= 'table' or type(new.presets) ~= 'table' then return false end
    for name, preset in pairs(utils.parse_json(recommended).presets) do   -- presets that are newer than the file
        new.presets[name] = new.presets[name] or preset
    end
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

-- shortcut: for titles that Stremio's catalogue lacks, Japanese audio in at most two languages counts as anime.
local function is_anime()
    local langs, count, japanese = {}, 0, false
    for _, t in ipairs(mp.get_property_native('track-list') or {}) do
        local lang = t.type == 'audio' and not t.external and (t.lang or ''):lower():match('^%a+')
        if lang and not langs[lang] then
            langs[lang], count = true, count + 1
            japanese = japanese or lang == 'ja' or lang == 'jpn' or lang == 'jp'
        end
    end
    return japanese and count <= 2
end

-- What this video should get: preset name, filter chain, deband, shader. Nil while the video is still opening.
local function plan()
    local v = mp.get_property_native('video-params')
    if not settings or not v or not v.w or not v.h then return end
    local show, uhd, old = show_name(), v.w > 1920 or v.h > 1088, v.w < 960
    local kind = own(show).mode or settings.mode
    moving = nil
    if kind == 'off' or mp.get_property_native('current-tracks/video/image') then
        return 'off', {}, own_deband, ''
    end
    if kind == 'auto' and not old then
        local drawn = animated[show]
        if drawn == nil then
            if asking == show and mp.get_time() < opened + 3 then return end   -- the answer is on its way
            drawn = is_anime()
        end
        kind = drawn and 'anime' or 'live'
    end
    local name = old and 'sd' or kind..(uhd and '4k' or '1080')
    local p = preset(name)
    if not p then return 'off', {}, own_deband, '' end
    if compare then return name, {}, own_deband, '' end

    local fps = mp.get_property_number('container-fps', 0)
    local sdr = v.gamma == 'bt.1886' and (v.primaries == 'bt.709' or old)
    local dovi = mp.get_property_number('current-tracks/video/dolby-vision-profile', 0)
    -- Dolby Vision profile 5 has no normal picture underneath, so its frames cannot be processed.
    -- The portable engine is only fast enough for 2x, and not for 4K. Interlaced video turns into 50 or 60 fps by itself.
    local possible = fps >= 23 and fps <= 30.1 and dovi ~= 5 and not (portable and uhd)
        and not (old and (mp.get_property_native('video-frame-info/interlaced') or mp.get_property_native('deinterlace-active')))
    local motion = possible and p.motion > 1 and has_vapoursynth() and (portable and 2 or p.motion) or 1
    local upscaler = not uhd and sdr and p.upscaler or 'none'

    local key = {tostring(settings.protect)}
    for k, v in pairs(p) do key[#key+1] = k..'='..tostring(v) end
    table.sort(key)   -- the order of pairs() can differ after reading the same settings again
    key = table.concat(key, ' ')
    if eased_for[name] ~= key then eased_for[name], ease, light = key, 0, light and not uhd end
    -- The first step in 4K only makes smooth motion work on a smaller picture. The next videos then start that way.
    if uhd and motion > 1 and ease > 0 and not light then light, ease = true, ease - 1 end
    local smaller = uhd and motion > 1 and light
    local left, eased = ease, smaller and 'lighter smooth motion, slightly softer' or nil
    while left > 0 and motion > 1 do
        motion, left = motion - 1, left - 1
        eased = motion > 1 and 'smooth motion lowered to 2x' or 'smooth motion turned off'
    end
    if left > 0 and upscaler ~= 'none' then
        upscaler, left, eased = 'none', left - 1, (eased and 'smooth motion and ' or '')..'upscaling turned off'
    end
    ease, state.eased = ease - left, eased
    if possible then moving = motion end

    local chain, shader = {}, ''
    if motion > 1 then
        chain[1] = skip_filter
        if dovi > 0 then chain[#chain+1] = 'format=dolbyvision=no' end
        chain[#chain+1] = string.format('vapoursynth=file=%%%d%%%s:concurrent-frames=12:user-data="multi=%d,scene=%d%s"',
            #vpy, vpy, motion, p.scene and 1 or 0, smaller and ',size=1080' or '')
    end
    if not uhd and sdr then
        local vpp = {}
        if upscaler == 'rtx' then
            local scale = math.floor(math.min(3840 / v.w, 2176 / v.h, 4) * 2) / 2
            if scale * v.h == 1088 then scale = scale - 0.5 end   -- the driver leaves the last 8 of 1088 lines green
            vpp[1] = string.format('scale=%g:scaling-mode=nvidia', scale)
        else
            shader = shaders[upscaler] or ''
        end
        if p.hdr then vpp[#vpp+1] = 'nvidia-true-hdr=yes' end
        if #vpp > 0 then chain[#chain+1] = 'd3d11vpp='..table.concat(vpp, ':') end
    end
    return name, chain, p.deband, shader
end

local function ours()
    local n = 0
    for _, f in ipairs(mp.get_property_native('vf') or {}) do
        if (f.label or ''):match('^sv%d') then n = n + 1 end
    end
    return n
end

-- Undecoded sound sent straight to a receiver cannot be changed.
local function passthrough() return mp.get_property('audio-params/format', ''):find('spdif', 1, true) ~= nil end

local function sound()
    if not settings then return end
    surround = not passthrough() and mp.get_property_number('audio-params/channel-count', 0) >= 5
    state.night_blocked = settings.night == true and passthrough() or nil
    local wanted, present = {}, {}
    if settings.surround and surround then wanted[1] = 'svsurround' end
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

local schedule
-- Asks titles.py about the video: its genre, and when the intro runs.
local function learn()
    local title, show, duration = mp.get_property('force-media-title', ''), show_name(), mp.get_property_number('duration', 0)
    if not settings or title == '' or duration < 300 then return end
    local extent = settings.skip ~= false and 'skip' or 'genre'
    if asked[title] == 'skip' or asked[title] == extent then return end
    asked[title], asking = extent, show
    local command = {root..'python.exe', dir..'titles.py', title, tostring(duration), extent}
    mp.command_native_async({name = 'subprocess', playback_only = false, capture_stdout = true, args = command}, function(ok, r)
        local found = ok and utils.parse_json(r.stdout or '')
        if type(found) == 'table' then animated[show], intros[title] = found.animated, found.intros end
        if asking == show then asking = nil end
        schedule()
    end)
end

-- Jumps over the intro, once: whoever goes back to it wants to see it.
local function skip_intro()
    -- Just after opening, the title can still be that of the previous video.
    if settings.skip == false or mp.get_time() < opened + 2 or mp.get_property_native('core-idle') then return end
    local at = mp.get_property_number('time-pos', 0)
    for _, intro in ipairs(intros[mp.get_property('force-media-title', '')] or {}) do
        local from, to = unpack(intro)
        if at >= from and at < to - 2 and not skipped[from] then
            skipped[from] = true
            mp.commandv('seek', to, 'absolute+exact')
            mp.osd_message('Intro skipped', 3)
        end
    end
end

local function sync()
    if not loaded then return end
    learn()
    local name, chain, deband, shader = plan()
    if not name then return end
    state.show, state.original = show_name(), compare or nil
    active = #chain > 0 or shader ~= ''
    mp.set_property('deinterlace', name == 'sd' and not compare and 'auto' or own_deinterlace)
    mp.set_property_bool('deband', deband and true or false)
    mp.set_property_native('glsl-shaders', shader ~= '' and {shader} or own_shaders)
    if #chain == 0 then
        restore()
        status(name, compare and 'original picture' or shader ~= '' and 'upscaling' or 'normal playback')
        return
    end
    for i, f in ipairs(chain) do chain[i] = '@sv'..i..':'..f end
    local vf, present = table.concat(chain, ','), ours()
    if vf == applied and present == #chain then return end
    -- Stremio replaces the filter list when it refreshes the display mode; stop fighting it after a few tries.
    if attempts >= 4 then return end
    attempts = attempts + 1
    if present == 0 then original = mp.get_property_native('vf') or {} end
    if mp.set_property('vf', vf) then
        applied, resync, steady = vf, true, 0
        status(name, 'starting')
    else
        restore()
        status(name, 'filters could not start, normal playback')
    end
end

schedule = function()
    if not loaded or timer then return end
    timer = mp.add_timeout(0.08, function() timer = nil sync() end)
end

-- Applies settings that changed.
local function follow()
    attempts = 0
    sound()
    schedule()
end

local was = {}   -- the smooth motion that was turned off in the menu, for turning it on again
-- What the menu on the video offers: only what this video can have.
local function choices()
    local list, show = {}, show_name()
    -- Changes settings.json like the settings window does. That window reads the file again when it changed.
    local function item(label, value, edit)
        list[#list+1] = {label = label, value = value, act = function()
            reload()
            edit()
            compare, stamp = settings.original == true, utils.format_json(settings)
            local f = io.open(dir..'settings.json', 'wb')
            if f then f:write(stamp) f:close() end
            follow()
        end}
    end
    local function switch(label, key) item(label, settings[key] and 'On' or 'Off', function() settings[key] = not settings[key] end) end
    if not passthrough() then switch('Night mode', 'night') end
    if surround then switch('Headphone surround', 'surround') end
    if moving then
        item('Smooth motion', moving > 1 and moving..'x' or 'Off', function()
            local p, mine = preset(state.preset), own(show).presets
            if mine and not mine[state.preset] then   -- what is changed for one show stays with it
                mine[state.preset] = {}
                for k, v in pairs(p) do mine[state.preset][k] = v end
                p = mine[state.preset]
            end
            if moving > 1 then
                was[state.preset], p.motion = p.motion, 1
            else   -- also a new start when stutter protection had turned it off
                p.motion, ease, light = math.max(p.motion, was[state.preset] or 2), 0, false
            end
        end)
    end
    if state.preset ~= 'off' then switch('Original picture', 'original') end
    for _, t in ipairs(show ~= '' and mp.get_property_native('track-list') or {}) do
        if t.type == 'audio' and not t.external and not (t.lang or ''):lower():find('^en') then
            local wish = own(show).audio
            local english = wish == 'english' or wish ~= 'original' and mp.get_property('current-tracks/audio/lang', ''):lower():find('^en')
            item('English audio', english and 'On' or 'Off', function()
                settings.shows = settings.shows or {}
                settings.shows[show] = settings.shows[show] or {}
                settings.shows[show].audio = english and 'original' or 'english'
            end)
            break
        end
    end
    return list
end

-- Lowers one setting as soon as more than 5% of the frames of a ten-second stretch are dropped.
local function protect()
    if settings.protect == false or not active or mp.get_property_native('core-idle') then steady = 0 return end
    steady = steady + 1
    local drops = mp.get_property_number('frame-drop-count', 0)
    if steady <= 8 or drops < mark then mark = drops return end   -- filters need a few seconds to settle
    if drops - mark > mp.get_property_number('estimated-vf-fps', 24) * 10 * 0.05 then
        ease, attempts, steady = ease + 1, 0, 0
        sync()
        if state.eased then mp.osd_message('Stuttering: '..state.eased, 5) end
    elseif steady >= 18 then
        steady, mark = 8, drops
    end
end

mp.register_event('file-loaded', function()
    loaded, attempts, ease, steady, opened, skipped = true, 0, 0, 0, mp.get_time(), {}
    reload()
    compare = false
    if settings then settings.original = nil end
    sound()
    learn()
    -- Wait for Stremio's first display-mode update before attaching filters.
    if timer then timer:kill() end
    timer = mp.add_timeout(0.7, function() timer = nil sync() end)
    mp.add_timeout(3.1, schedule)   -- does not wait any longer for the genre
    if menu then menu(true) end
end)
mp.register_event('end-file', function()
    loaded = false
    if menu then menu(false) end
    if timer then timer:kill() timer = nil end
    restore()
    active, state.show, state.eased, state.original = false, nil, nil, nil
    status('off', 'Ready')
end)
local skipping
mp.register_event('seek', function()
    steady = 0
    if skipping then skipping:kill() end
    if not applied:find(skip_filter, 1, true) then return end
    local target, tries = mp.get_property_number('time-pos', 0), 0
    -- The filter can only be told once the first frame after the jump has reached it.
    skipping = mp.add_periodic_timer(0.01, function()
        tries = tries + 1
        if mp.commandv('vf-command', 'sv1', 'enable', ('lt(t,%.3f)'):format(target - 0.2), 'shuffleframes') or tries > 300 then skipping:kill() end
    end)
end)
mp.register_event('playback-restart', function()
    if skipping then skipping:kill() end
end)
mp.observe_property('vf', 'native', schedule)
mp.observe_property('video-params', 'native', schedule)
mp.observe_property('container-fps', 'number', schedule)
mp.observe_property('track-list', 'native', schedule)
mp.observe_property('force-media-title', 'string', schedule)
mp.observe_property('audio-params/format', 'string', sound)
mp.observe_property('audio-params/channel-count', 'number', sound)
mp.add_periodic_timer(1, function()
    if reload() then follow() end
    if loaded and settings then
        protect()
        skip_intro()
    end
    if loaded and applied ~= '' then
        -- Audio runs on while the filters load. Re-sync once instead of dropping frames for seconds to catch up.
        if resync and math.abs(mp.get_property_number('avsync', 0)) > 0.2 then
            resync = false
            mp.commandv('seek', 0, 'relative+exact')
        end
        local fps = mp.get_property_number('estimated-vf-fps', 0)
        if fps > 0 then
            state.text = string.format('%dx%d at %.0f fps, %d dropped frames', mp.get_property_number('video-out-params/w', 0),
                mp.get_property_number('video-out-params/h', 0), fps, mp.get_property_number('frame-drop-count', 0))
        end
    end
    publish()
end)
reload()
-- Stremio's player runs LuaJIT, which can ask Windows for keys. Other builds go without the menu.
if pcall(require, 'ffi') then
    menu = dofile(dir..'menu.lua')(choices)
    state.menu = true
end
publish()
