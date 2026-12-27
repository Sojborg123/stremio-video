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
-- Quiet speech +8 dB, loud effects down. On a real film this cut the loudness range from 21 to 8 LU.
local night_filter = '@svnight:lavfi=[acompressor=threshold=-30dB:ratio=4:attack=15:release=300:makeup=8dB:knee=6,alimiter=limit=0.89:level=false]'
-- Must stay the first filter. Drops the frames before the spot that was jumped to: nobody sees them, and smooth motion
-- would need seconds for them.
local skip_filter = 'lavfi=[shuffleframes=-1:enable=0]'
local settings, stamp, original, timer, last_status, ready
local loaded, resync, applied, attempts = false, false, '', 0
local state = {preset = 'off', text = 'Ready'}   -- what the settings window shows
local compare = false                            -- show the original picture; only until the next video
local active, ease, steady, mark = false, 0, 0, 0   -- stutter protection: steps lowered, steady seconds, dropped frames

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

-- Returns true when settings.json changed. A half-written file fails to parse and is retried.
local function reload()
    local info = utils.file_info(dir..'settings.json')
    if not info then return false end
    local f = io.open(dir..'settings.json', 'rb')
    if not f then return false end
    local text = f:read('*a')
    f:close()
    if text == stamp then return false end
    local new = utils.parse_json(text)
    if type(new) ~= 'table' or type(new.presets) ~= 'table' then return false end
    compare = stamp ~= nil and new.original == true
    settings, stamp = new, text
    return true
end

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

-- shortcut: Japanese audio in at most two languages counts as anime; Japanese live action needs the manual switch.
local function is_anime()
    local langs, count, japanese = {}, 0, false
    for _, t in ipairs(mp.get_property_native('track-list') or {}) do
        local lang = t.type == 'audio' and (t.lang or ''):lower():match('^%a+')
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
    local show = (settings.shows or {})[show_name()] or {}
    local kind = show.mode or settings.mode
    if kind == 'off' or v.w < 960 or mp.get_property_native('current-tracks/video/image') then
        return 'off', {}, own_deband, ''
    end
    if kind == 'auto' then kind = is_anime() and 'anime' or 'live' end
    local uhd = v.w > 1920 or v.h > 1088
    local name = kind..(uhd and '4k' or '1080')
    local p = (show.presets or {})[name] or settings.presets[name]
    if not p then return 'off', {}, own_deband, '' end
    if compare then return name, {}, own_deband, '' end

    local fps = mp.get_property_number('container-fps', 0)
    local sdr = v.gamma == 'bt.1886' and v.primaries == 'bt.709'
    local dovi = mp.get_property_number('current-tracks/video/dolby-vision-profile', 0)
    -- Dolby Vision profile 5 has no normal picture underneath, so its frames cannot be processed.
    -- The portable engine is only fast enough for 2x, and not for 4K.
    local wanted = portable and (uhd and 1 or math.min(p.motion, 2)) or p.motion
    local motion = wanted > 1 and fps >= 23 and fps <= 30.1 and dovi ~= 5 and has_vapoursynth() and wanted or 1
    local upscaler = not uhd and sdr and p.upscaler or 'none'
    local left, eased = ease, nil
    while left > 0 and motion > 1 do
        motion, left = motion - 1, left - 1
        eased = motion > 1 and 'smooth motion lowered to 2x' or 'smooth motion turned off'
    end
    if left > 0 and upscaler ~= 'none' then
        upscaler, left, eased = 'none', left - 1, (eased and 'smooth motion and ' or '')..'upscaling turned off'
    end
    ease, state.eased = ease - left, eased

    local chain, shader = {}, ''
    if motion > 1 then
        chain[1] = skip_filter
        if dovi > 0 then chain[#chain+1] = 'format=dolbyvision=no' end
        chain[#chain+1] = string.format('vapoursynth=file=%%%d%%%s:concurrent-frames=12:user-data="multi=%d,scene=%d"',
            #vpy, vpy, motion, p.scene and 1 or 0)
    end
    if not uhd and sdr then
        local vpp = {}
        if upscaler == 'rtx' then
            local scale = math.min(3840 / v.w, 2176 / v.h, 4)
            vpp[1] = string.format('scale=%g:scaling-mode=nvidia', math.floor(scale * 2) / 2)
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

local function night()
    if not settings then return end
    -- Undecoded sound sent straight to a receiver cannot be changed.
    local passthrough = mp.get_property('audio-params/format', ''):find('spdif', 1, true) ~= nil
    state.night_blocked = settings.night == true and passthrough or nil
    local on, want = false, settings.night == true and not passthrough
    for _, f in ipairs(mp.get_property_native('af') or {}) do on = on or f.label == 'svnight' end
    if want and not on then mp.commandv('af', 'add', night_filter) end
    if on and not want then mp.commandv('af', 'remove', '@svnight') end
end

local function restore()
    if original and ours() > 0 then mp.set_property_native('vf', original) end
    original, applied = nil, ''
end

local function sync()
    if not loaded then return end
    local name, chain, deband, shader = plan()
    if not name then return end
    state.show, state.original = show_name(), compare or nil
    active = #chain > 0 or shader ~= ''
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

local function schedule()
    if not loaded or timer then return end
    timer = mp.add_timeout(0.08, function() timer = nil sync() end)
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
    loaded, attempts, ease, steady = true, 0, 0, 0
    reload()
    compare = false
    night()
    -- Wait for Stremio's first display-mode update before attaching filters.
    if timer then timer:kill() end
    timer = mp.add_timeout(0.7, function() timer = nil sync() end)
end)
mp.register_event('end-file', function()
    loaded = false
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
mp.observe_property('audio-params/format', 'string', night)
mp.add_periodic_timer(1, function()
    if reload() then
        attempts, ease = 0, 0
        night()
        schedule()
    end
    if loaded and settings then protect() end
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
publish()
