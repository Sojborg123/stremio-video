-- Applies the active preset from settings.json to Stremio's player. Edit it with "Stremio Video.exe".
local mp = require 'mp'
local utils = require 'mp.utils'
local dir = debug.getinfo(1, 'S').source:match('^@(.*[/\\])')
-- The installer brings a small engine for any graphics card. Without it, HyperMPV's faster NVIDIA engine is used.
local portable = utils.file_info(dir..'engine') ~= nil
local root = portable and dir..'engine/' or 'C:/workspace/HyperMPV/'
-- The strongest upscaler, noise removal and film model: too big for the installer, and too heavy for most graphics cards.
local extra = not portable and utils.file_info(dir..'extra') ~= nil
local ffmpeg = utils.join_path(mp.command_native({'expand-path', '~~exe_dir/'}), 'ffmpeg.exe')   -- Stremio's own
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
local settings, stamp, original, timer, last_status, ready, menu, later
local has_ffi, ffi = pcall(require, 'ffi')   -- Stremio's player runs LuaJIT, which can ask Windows for things. Other builds go without the menu.
local windows = has_ffi and ffi.load('kernel32')
if windows then ffi.cdef('int SetEnvironmentVariableA(const char *, const char *);') end
local loaded, applied, attempts = false, '', 0
local state = {preset = 'off', text = 'Ready'}   -- what the settings window shows
local compare = false                            -- show the original picture; only until the next video
local active, ease, steady, mark = false, 0, 0, 0   -- stutter protection: steps lowered, steady seconds, dropped frames
local light, eased_for = false, {}               -- lighter smooth motion in 4K, and the settings that this and ease are for
-- What titles.py said: per show if it is animated, which genres.json keeps, per episode when its intro and ending run, {intro = {{from, to}}, ending = {}}.
-- And what it was asked.
local animated, parts, asked = {}, {}, {}
local jumping, target, there = false, 0, 0       -- since when the player is on its way to another spot, also right after opening, and when it got there
local opened, skipped = 0, {}                    -- when the video opened, and the parts that were skipped in it
local named, lesson, learning = {}, nil, nil     -- parts that chapters name, what is known of an episode to learn its songs from, songs.py at that
local searched, patience = nil, 0                -- the opening that songs.py was asked about, and how long to wait for its answer
-- For the menu: smooth motion and noise removal now, nil if not possible. More than stereo sound?
local moving, calming, surround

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

-- Written on every change, and every 2 seconds so the window can tell that Stremio is open.
local function publish()
    state.english = mp.get_property_native('user-data/stremio_video_english')
    state.prepared = later and later.showing() and true or nil
    -- For prepare.py: what to go on from, and if the graphics card or the connection is busy with it.
    local title = mp.get_property('force-media-title', '')
    state.playing = loaded and title ~= '' and {title = title, duration = mp.get_property_number('duration', 0), bytes = mp.get_property_number('file-size', 0),
        live = active, drawn = animated[show_name()], uhd = too_good(), short = mp.get_property_number('demuxer-cache-duration', 99) < 20 and mp.get_property_number('time-remaining', 0) > 30, paused = mp.get_property_native('pause'), drops = mp.get_property_number('frame-drop-count', 0),
        begun = mp.get_property_number('time-pos', 0) > 120} or nil
    local text = utils.format_json(state)
    if last_status and text == last_status.text and mp.get_time() - last_status.time < 2 then return end
    local f = io.open(dir..'status.json', 'w')
    if f then f:write(text) f:close() last_status = {text = text, time = mp.get_time()} end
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
animated = utils.parse_json(read('genres.json') or '{}') or {}   -- so that the next video of a show begins with the right settings

-- Returns true when settings.json changed. A half-written file fails to parse and is retried.
local function reload()
    -- Nothing was changed yet after installing: there is no settings.json.
    local text = read('settings.json') or not stamp and recommended
    if not text or text == stamp then return false end
    local new = utils.parse_json(text)
    if type(new) ~= 'table' or type(new.presets) ~= 'table' then return false end
    local advice = utils.parse_json(recommended)   -- for what is newer than the file
    for name, preset in pairs(advice.presets) do new.presets[name] = new.presets[name] or preset end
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

-- The picture that shows. Before the player begins, it is the one that will, with what its file says about it.
local function picture()
    local v, chosen = mp.get_property_native('video-params') or {}, mp.get_property_native('current-tracks/video')
    local id = not chosen and mp.get_property_number('vid')
    for _, t in ipairs(not chosen and mp.get_property_native('track-list') or {}) do
        if t.type == 'video' and (t.id == id or not id and not t.image) then chosen = t break end
    end
    return chosen or {}, v.w or chosen and chosen['demux-w'], v.h or chosen and chosen['demux-h'], v.gamma or 'bt.1886', v.primaries or 'bt.709'
end

-- What this video should get: preset name, filter chain, deband, shader. Nil while the video is still opening.
local function plan()
    local track, w, h, gamma, primaries = picture()
    if not settings or not w or not h then return end
    local show, uhd, old = show_name(), w > 1920 or h > 1088, w < 960
    local kind = own(show).mode or settings.mode
    moving, calming = nil, nil
    if kind == 'off' or track.image then
        return 'off', {}, own_deband, ''
    end
    if kind == 'auto' and not old then
        local drawn = animated[show]
        if drawn == nil then drawn = is_anime() end   -- until titles.py knows better, which takes it a second or two
        kind = drawn and 'anime' or 'live'
    end
    local name = old and 'sd' or kind..(uhd and '4k' or '1080')
    local p = preset(name)
    if not p then return 'off', {}, own_deband, '' end
    if compare then return name, {}, own_deband, '' end
    local made = later and later.showing()
    if made then   -- only an upscaler that works live is left to do
        p = {upscaler = (shaders[made.upscaler] or made.upscaler == 'rtx') and made.upscaler or 'none', motion = 1, deband = p.deband}
    elseif later and later.expected() then return end

    local fps = track['demux-fps'] or 0
    local sdr = gamma == 'bt.1886' and (primaries == 'bt.709' or old)
    local dovi = track['dolby-vision-profile'] or 0
    -- Dolby Vision profile 5 has no normal picture underneath, so its frames cannot be processed.
    -- The portable engine is only fast enough for 2x, and not for 4K. Interlaced video turns into 50 or 60 fps by itself.
    local possible = fps >= 23 and fps <= 30.1 and dovi ~= 5 and not (portable and uhd)
        and not (old and (mp.get_property_native('video-frame-info/interlaced') or mp.get_property_native('deinterlace-active')))
    local motion = possible and p.motion > 1 and has_vapoursynth() and (portable and 2 or p.motion) or 1
    local upscaler = not uhd and sdr and p.upscaler or 'none'
    local cleanable = extra and dovi ~= 5 and fps <= 60.1 and has_vapoursynth()
    -- An RTX 4080 enlarges 131 pictures per second with AnimeJaNai, and 100 when half of them are made in between.
    if upscaler == 'janai' and not (cleanable and fps * motion < 65) then upscaler = 'fsrcnnx' end
    local noise = cleanable and p.noise or 0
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
    if possible and not made then moving = motion end
    if cleanable and not made then calming = noise end

    local work = {}   -- for enhance.vpy
    if noise > 0 then work[1] = 'noise='..noise..(quick and ',quick=1' or '') end
    if motion > 1 then
        work[#work+1] = ('multi=%d,scene=%d%s%s'):format(motion, p.scene and 1 or 0, smaller and ',size=1080' or '',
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
    local chain, shader = {}, not uhd and sdr and shaders[upscaler] or ''
    if #work > 0 then
        chain[1] = skip_filter
        if dovi > 0 then chain[#chain+1] = 'format=dolbyvision=no' end
        -- The player keeps so many times 12 frames, and fills that up first. It must hold every frame that is asked for again, or this whole filter is
        -- dropped: the best noise removal goes back 34 frames, the rest 8.
        chain[#chain+1] = string.format('vapoursynth=file=%%%d%%%s:concurrent-frames=12:buffered-frames=%d:user-data="%s"', #vpy, vpy,
            noise > 0 and not quick and 6 or 2, table.concat(work, ','))
    end
    if #vpp > 0 then chain[#chain+1] = 'd3d11vpp='..table.concat(vpp, ':') end
    return name, chain, p.deband, shader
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

local function title() return mp.get_property('force-media-title', '') end
-- Another version of an episode can have its intro at another time.
local function episode() return title()..' '..math.floor(mp.get_property_number('duration', 0)) end

-- Looks for the songs of the opening and the ending with songs.py. "find" takes seconds, "learn" listens to minutes of the episode.
local listen
listen = function(what, kinds, listed)
    local this, path, own, id = episode(), mp.get_property('path', ''), nil, nil
    for _, t in ipairs(mp.get_property_native('track-list') or {}) do
        if t.type == 'audio' and not t.external then own = own or t end
    end
    if path:find('^https?://[^/]+/'..('%x'):rep(40)..'/') then own = nil end   -- a torrent would have to fetch those parts first
    if not own or not title():find('%(%d+x%d+%)$') then patience = 0 return end
    id = mp.command_native_async({name = 'subprocess', playback_only = true, capture_stdout = true, args = {
        root..'python.exe', dir..'songs.py', what, kinds, ffmpeg, path, tostring(own['ff-index']), tostring(mp.get_property_number('duration', 0)),
        tostring(mp.get_property_number('file-size', 0)), title(), utils.format_json(listed)}}, function(ok, r)
        local found = ok and utils.parse_json(r.stdout or '')
        learning, patience = nil, 0
        if type(found) ~= 'table' or this ~= episode() then return end
        for _, kind in ipairs({'intro', 'ending'}) do parts[this][kind] = found[kind] or parts[this][kind] end
        if what == 'learn' then return end
        if found.new then lesson = {kinds = (lesson and lesson.kinds..',' or '')..kinds, listed = listed} end
        if kinds == 'intro' and not named.ending then listen('find', 'ending', listed) end
    end)
    learning = what == 'learn' and id or nil
end

local function search()
    local kind = not named.intro and 'intro' or not named.ending and 'ending'
    if not kind or searched == opened then return end
    searched, patience = opened, mp.get_time() + 8
    listen('find', kind, parts[episode()])
end

-- Learning must not take the connection away from the video that plays.
local function study()
    local ahead = mp.get_property_number('demuxer-cache-duration', 0)
    if lesson and not learning and ahead >= 60 then
        local this = lesson
        lesson = nil
        listen('learn', this.kinds, this.listed)
    elseif learning and ahead < 5 and mp.get_property_number('time-remaining', 0) > 30 then
        mp.abort_async_command(learning)
    end
end

local schedule, sync
-- Asks titles.py about the video: its genre, and when the intro and the ending run.
local function learn()
    local this, show, duration = episode(), show_name(), mp.get_property_number('duration', 0)
    if not settings or title() == '' or duration < 300 then return end
    local extent = settings.skip ~= false and 'skip' or 'genre'
    if asked[this] == 'skip' or asked[this] == extent then
        if parts[this] and extent == 'skip' then search() end   -- opened again
        return
    end
    asked[this] = extent
    local command = {root..'python.exe', dir..'titles.py', title(), tostring(duration), extent}
    mp.command_native_async({name = 'subprocess', playback_only = false, capture_stdout = true, args = command}, function(ok, r)
        local found = ok and utils.parse_json(r.stdout or '')
        if type(found) ~= 'table' then found = {} end
        if found.animated ~= nil and found.animated ~= animated[show] then
            animated[show] = found.animated
            local f = io.open(dir..'genres.json', 'wb')
            if f then f:write(utils.format_json(animated)) f:close() end
        end
        parts[this] = found.parts or {}
        if extent == 'skip' and this == episode() then search() end
        schedule()
    end)
end

-- Chapters that name the opening and the ending are exact. An "Intro" next to an "Opening" is what comes before that.
local function chapters()
    local list, length, found = mp.get_property_native('chapter-list') or {}, mp.get_property_number('duration', 0), {}
    for i, chapter in ipairs(list) do
        local name, from, to = (chapter.title or ''):lower(), chapter.time, (list[i+1] or {time = length}).time
        local function is(word) return name:find('%f[%a]'..word..'%f[%A]') end
        local kind = (is('opening') or name:find('^%W*op%f[%A]')) and 'intro' or is('intro') and 'before'
            or (is('ending') or is('outro') or is('credits') or name:find('^%W*ed%f[%A]')) and 'ending'
        if kind and to - from >= 10 and to - from <= (kind == 'ending' and 600 or 240) and (kind == 'ending') == (from > length / 2) then
            found[kind] = found[kind] or {}
            table.insert(found[kind], {from, to})
        end
    end
    found.intro = found.intro or found.before
    return found
end

-- Jumps over the intro and the ending, once each: whoever goes back to them wants to see them.
local function skip_parts()
    -- Just after opening, the title can still be that of the previous video.
    if not loaded or jumping or not settings or settings.skip == false or mp.get_time() < math.max(opened + 2, patience) or mp.get_property_native('core-idle')
        or not title():find('%(%d+x%d+%)$') then return end
    local at, length = mp.get_property_number('time-pos', 0), mp.get_property_number('duration', 0)
    for kind, text in pairs({intro = 'Intro skipped', ending = 'Ending skipped'}) do
        for _, part in ipairs(named[kind] or (parts[episode()] or {})[kind] or {}) do
            local from, to = unpack(part)
            if at >= from and at < to - 2 and not skipped[from] then
                skipped[from] = true
                -- Stremio only goes on to the next episode from the last minute of this one, so with nothing left, to just before the end.
                mp.commandv('seek', to > length - 5 and length - 2 or to, 'absolute+exact')
                mp.osd_message(text, 3)
            end
        end
    end
end

-- Tells enhance.vpy which pictures it need not improve: those before a jump's target. That works at once, but it still has to pass them on.
local function aim(spot)
    if windows then windows.SetEnvironmentVariableA('STREMIO_VIDEO_JUMP', ('%.3f'):format(spot and spot - 0.1 or -1)) end
end

local skipping
-- Tells the first filter as well, which then drops them. It only listens once the first frame after the jump has reached it.
local function jump(spot)
    aim(spot)
    jumping, target = mp.get_time(), spot
    if later then later.jumping = true end
    if skipping then skipping:kill() end
    if not applied:find(skip_filter, 1, true) then return end
    skipping = mp.add_periodic_timer(0.01, function()
        if mp.commandv('vf-command', 'sv1', 'enable', ('lt(t,%.3f)'):format(spot - 0.2), 'shuffleframes') then skipping:kill() end
    end)
end
local function arrived()
    aim()
    jumping, there = false, mp.get_time()
    if later then later.jumping = false end
    if skipping then skipping:kill() end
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
    local name, chain, deband, shader = plan()
    if not name then return end
    state.show, state.original = show_name(), compare or nil
    active = #chain > 0 or shader ~= ''
    mp.set_property('deinterlace', name == 'sd' and not compare and 'auto' or own_deinterlace)
    mp.set_property_bool('deband', deband and true or false)
    mp.set_property_native('glsl-shaders', shader ~= '' and {shader} or own_shaders)
    if #chain == 0 then
        restore()
        status(name, compare and 'original picture' or later and later.showing() and 'prepared picture' or shader ~= '' and 'upscaling' or 'normal playback')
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
        if jumping or vf:find(skip_filter, 1, true) then again() end   -- the others are there at once
        status(name, 'starting')
    else
        restore()
        status(name, 'filters could not start, normal playback')
    end
end

schedule = function()
    if not loaded or timer or jumping and applied ~= '' then return end   -- it looks again after the jump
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
    local function picture()   -- the preset to change: what is changed for one show stays with it
        local p, mine = preset(state.preset), own(show).presets
        if mine and not mine[state.preset] then
            mine[state.preset] = {}
            for k, v in pairs(p) do mine[state.preset][k] = v end
            p = mine[state.preset]
        end
        return p
    end
    if moving then
        item('Smooth motion', moving > 1 and moving..'x' or 'Off', function()
            local p = picture()
            if moving > 1 then
                was[state.preset], p.motion = p.motion, 1
            else   -- also a new start when stutter protection had turned it off
                p.motion, ease, light = math.max(p.motion, was[state.preset] or 2), 0, false
            end
        end)
    end
    if calming then
        item('Noise removal', ({[0] = 'Off', 'Light', 'Strong'})[calming], function()
            local p = picture()
            p.noise = (calming + 1) % 3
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

-- Starts on the next episode while this one plays: prepare.py only uses what is left of the graphics card.
local started
local function next_one()
    local name, drawn = title(), animated[show_name()]
    local how = drawn ~= nil and (settings.later or {})[drawn and 'drawn' or 'live']
    if not later or started == name or settings.early == false or not how or mp.get_time() < opened + 60 or mp.get_property_native('core-idle')
        or how.motion == '1' and how.noise == '0' and how.upscaler ~= 'janai' and how.upscaler ~= 'sharp'   -- all of that works live
        or not name:find('%(%d+x%d+%)$') or not (utils.file_info(dir..'extra/videojanai') and utils.file_info(dir..'add-on.txt'))
        or too_good() ~= false then return end
    started = name
    mp.command_native_async({name = 'subprocess', playback_only = false, detach = true, args = {root..'python.exe', dir..'prepare.py', 'early', name,
        tostring(mp.get_property_number('duration', 0)), tostring(mp.get_property_number('file-size', 0)), how.upscaler, how.motion, how.noise}}, function() end)
end

-- Right before the player begins, and after later.lua. With everything in place by then, the first picture that shows is an improved one, and the sound
-- begins together with it.
mp.add_hook('on_preloaded', 60, function()
    loaded, attempts, ease, steady, opened, skipped, named, lesson = true, 0, 0, 0, mp.get_time(), {}, {}, nil
    jumping = opened
    reload()
    compare = false
    if settings then settings.original = nil end
    sync()
    jump(tonumber(mp.get_property('start', ''):match('^%+?([%d.]+)$')) or 0)
end)
mp.register_event('file-loaded', function()
    named = chapters()
    sound()
    if menu then menu(true) end
end)
mp.register_event('end-file', function()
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
mp.observe_property('video-params', 'native', function(_, v)
    if v and v.gamma and v.gamma ~= 'bt.1886' and jumping then sync() else schedule() end   -- its file did not say that this is HDR
end)
mp.observe_property('container-fps', 'number', schedule)
mp.observe_property('track-list', 'native', schedule)
mp.observe_property('force-media-title', 'string', schedule)
mp.observe_property('audio-params/format', 'string', sound)
mp.observe_property('audio-params/channel-count', 'number', sound)
mp.add_periodic_timer(0.1, skip_parts)
mp.add_periodic_timer(1, function()
    if jumping and mp.get_time() < jumping + 3 then return end
    if reload() then follow() end
    if loaded and settings then
        protect()
        study()
        next_one()
    end
    if loaded and (applied ~= '' or later and later.showing()) then
        local fps = mp.get_property_number('estimated-vf-fps', 0)
        if fps > 0 then
            state.text = string.format('%dx%d at %.0f fps, %d dropped frames', mp.get_property_number('video-out-params/w', 0),
                mp.get_property_number('video-out-params/h', 0), fps, mp.get_property_number('frame-drop-count', 0))
        end
    end
    publish()
end)
reload()
aim()
if extra then
    later = dofile(dir..'later.lua')(root..'python.exe', ffmpeg, function() attempts = 0 sync() end, function(show) return not settings or (own(show).mode or settings.mode) == 'off' end)
end
if windows then
    menu = dofile(dir..'menu.lua')(choices)
    state.menu = true
end
publish()
