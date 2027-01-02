-- Adds English audio and subtitles to a video that lacks them. The English version is found with the Stremio add-on whose link
-- was inserted in the settings window. Without one: play an English version of the same film or episode first, then the version
-- you want to watch, or insert a link to the English version.
-- Links are never stored or logged, because they can contain account keys.
local mp = require 'mp'
local utils = require 'mp.utils'
local dir = debug.getinfo(1, 'S').source:match('^@(.*[/\\])')
local python = (utils.file_info(dir..'engine') and dir..'engine/' or 'C:/workspace/HyperMPV/')..'python.exe'
local stremio = mp.command_native({'expand-path', '~~exe_dir/'})   -- brings its own ffmpeg and ffprobe
local ffmpeg = utils.join_path(stremio, 'ffmpeg.exe')
local inbox = dir..'english-link.txt'   -- a link from the settings window, or "search"
local english            -- {path, track, subtitles, signs, duration, tagged, title, asked}: the last video with English audio.
                         -- From the add-on also link: path is then where that leads. Once added also {id, both, shift, longer}
local ahead              -- the same for the next episode, found while this one plays. Its number is in .episode
local running, reading   -- the comparison or search, and the look at an inserted link, in progress
local looked             -- the title of the video that was last looked at
local played = 0         -- seconds since it opened, without pauses and loading
local began              -- when the work on English audio for it began
local added_signs        -- the subtitle track with only signs that came along with the English audio

-- Shown on the video, and in the settings window through video.lua.
local function report(text, quiet)
    mp.set_property('user-data/stremio_video_english', text)
    if not quiet then mp.osd_message(text, 5) end
end

local function title() return mp.get_property('force-media-title', '') end
-- "Show - Episode (1x02)" is remembered as "Show", like in video.lua.
local function show_name() return title():match('^(.-) %- .* %(%d+x%d+%)$') or title() end

local seen, chosen = nil, {}   -- the text of settings.json, and what it says
local applied                  -- the text that the playing video follows
-- A half-written file fails to parse and is read again the next time.
local function settings()
    local f = io.open(dir..'settings.json', 'rb')
    local text = f and f:read('*a')
    if f then f:close() end
    local new = text and text ~= seen and utils.parse_json(text)
    if type(new) == 'table' then seen, chosen = text, new end
    return chosen
end
-- "original" or "english" if that was chosen for this show, in the menu on the video or in the settings window.
local function choice() return ((settings().shows or {})[show_name()] or {}).audio end

local function is_english(t) return t ~= nil and (t.lang or ''):lower():find('^en') ~= nil end

-- The first full English track, not one with only comments or signs. Or the first with only signs.
local function pick(tracks, signs)
    for _, t in ipairs(tracks) do
        local lang, title = (t.lang or ''):lower(), (t.title or ''):lower()
        local only_signs = t.forced or title:find('forced') or title:find('sign') and not (title:find('full') or title:find('dialog'))
        if (lang:match('^en$') or lang:match('^eng$') or lang:match('^en%-')) and not title:find('comment') and not only_signs == not signs then return t end
    end
end

-- The first track in another language than English.
local function original(tracks)
    for _, t in ipairs(tracks) do
        if not is_english(t) and not (t.title or ''):lower():find('comment') then return t end
    end
end

-- The video's own tracks of a kind, and the tracks added to it.
local function find(kind)
    local own, added = {}, {}
    for _, t in ipairs(mp.get_property_native('track-list') or {}) do
        if t.type == kind then table.insert(t.external and added or own, t) end
    end
    return own, added
end

-- Removes what an English version brought along, except the tracks with these numbers in it. Returns the ids of those.
local function keep(...)
    local wanted, kept = {}, {}
    for _, index in pairs({...}) do wanted[index] = true end
    for _, kind in ipairs({'audio', 'sub'}) do
        local _, added = find(kind)
        for _, t in ipairs(added) do
            -- mpv 0.42 no longer gives added tracks an ff-index, but still numbers them in the same order.
            local index = t['ff-index'] or (t['src-id'] or 0) - 1
            if (t['external-filename'] or ''):find('^edl://') then
                if wanted[index] then kept[index] = t.id else mp.commandv(kind..'-remove', t.id) end
            end
        end
    end
    return kept
end

-- Goes back from where the add-on's link led to that link itself. False if that was done already.
local function use_own_link()
    if not english.link or english.path == english.link then return false end
    english.path = english.link
    return true
end

-- Returns true if it worked.
local function add(result, select, quiet)
    local shift = tonumber(result:match('^ok ([%-%d%.]+)'))
    if not shift then
        return report('English audio not added: '..(result:match('^no ([^\r\n]+)') or 'the versions could not be compared'))
    end
    -- Already there, and right to within a frame.
    if english.id and math.abs(shift - english.shift) < 0.045 then
        if select then mp.set_property_number('aid', english.id) end
        return true
    end
    keep()   -- drops what an earlier link added
    local own = find('sub')
    -- Shifts the tracks themselves (edl), because Stremio saves and restores its own audio-delay.
    local shifted = ('edl://%%%d%%%s,start=%.3f'):format(#english.path, english.path, -shift)
    -- Brings all audio and subtitle tracks along, whatever their language, all labelled English.
    mp.commandv('audio-add', shifted, 'auto', 'English (added)', 'eng')
    local kept = keep(english.track, not pick(own) and english.subtitles or nil, not pick(own, true) and english.signs or nil)
    local id, both = kept[english.track], kept[english.subtitles]
    added_signs = kept[english.signs]
    if not id then
        if use_own_link() then return add(result, select, quiet) end
        return report('English audio not added: its stream could not be opened')
    end
    english.id, english.both, english.shift, english.longer = id, both, shift, english.duration - mp.get_property_number('duration', 0)
    if select then mp.set_property_number('aid', id) end
    if quiet then return true end
    local took = mp.get_time() - began
    report((both and 'English audio and subtitles ' or 'English audio ')..
        (select and 'added'..(took > 0.5 and (' in %.0f s'):format(took) or '') or (both and 'are' or 'is')..' now in the menus'))
    began = nil
    return true
end

-- Where a link leads often works for a few hours only. After a long pause, or when the sound stops, the add-on's own link takes over.
local function go_on()
    local ours = (mp.get_property('current-tracks/audio/external-filename') or ''):find('^edl://')
    if ours and english and english.id and use_own_link() then
        english.id = nil
        add('ok '..english.shift, true, true)
    end
end
local silent = 0   -- seconds
local function listen()
    local now, sound = mp.get_property_number('time-pos', 0), mp.get_property_number('audio-pts')
    silent = english and now < english.duration - 10 and (not sound or now - sound > 2) and silent + 1 or 0
    if silent == 5 then go_on() end
end
local paused   -- when, by the clock
mp.observe_property('pause', 'bool', function(_, pause)
    if paused and not pause and os.time() - paused > 1800 then go_on() end
    paused = pause and os.time() or nil
end)

-- Runs a script on the playing video and its current soundtrack, until the video closes.
local function run(script, args, done)
    local path, own = mp.get_property('path'), find('audio')
    local current = own[1]
    for _, t in ipairs(own) do if t.selected then current = t end end
    if not current then return end   -- a video without a soundtrack of its own
    if running then mp.abort_async_command(running) end
    began = began or mp.get_time()
    local command, this = {python, dir..script, ffmpeg, path, tostring(current['ff-index'])}
    for _, arg in ipairs(args) do if arg then table.insert(command, tostring(arg)) end end
    this = mp.command_native_async({name = 'subprocess', playback_only = true, capture_stdout = true, args = command}, function(ok, r)
        if running ~= this then return end
        running = nil
        if ok and not r.killed_by_us and mp.get_property('path') == path then done(r.stdout or '', (current.lang or ''):lower()) end
    end)
    running = this
end

-- Finds an English version with the user's add-on and adds its audio. False without an add-on.
local function search()
    if title() == '' or #find('audio') == 0 or not utils.file_info(dir..'add-on.txt') then return false end
    local name = title()
    report('Looking for an English version...')
    run('find_english.py', {mp.get_property_number('duration', 0), name}, function(out)
        local found = utils.parse_json(out)
        if type(found) ~= 'table' then
            return report('No English audio added: '..(out:match('^no ([^\r\n]+)') or 'the search did not work'))
        end
        english, found.title, found.tagged, found.asked = found, name, true, true
        add('ok '..found.shift, true)
    end)
    return true
end

-- Compares the remembered English version with the playing video, and adds its audio if they match.
local function compare(inserted, prepared)
    if not english.id then report('Comparing with the English version...') end
    run('match_audio.py', {english.path, english.track, prepared and english.duration or mp.get_property_number('duration', 0), prepared and 'ready'}, function(out, lang)
        if english.id and not out:match('^ok') then   -- it was added too soon
            keep()
            english.id = nil
            local own = original(find('audio')) or find('audio')[1]
            if own then mp.set_property_number('aid', own.id) end
        end
        if not inserted and not out:match('^ok') and search() then return end
        -- Anime keeps its Japanese audio, with English in the audio menu, unless English was asked for: for this show, with a link or with an add-on.
        local added = add(out, inserted or english.asked or choice() == 'english' or not (lang:match('^ja') or lang == 'jpn' or lang == 'jp'), english.id)
        if prepared and not added then search() end   -- a link that was found yesterday can have expired
    end)
end

local function use_link(link)
    if link == mp.get_property('path') then return report('That link is the video you are watching. Insert the English version') end
    report('Reading the link...')
    if reading then mp.abort_async_command(reading) end
    local this
    this = mp.command_native_async({name = 'subprocess', playback_only = false, capture_stdout = true, args = {
        utils.join_path(stremio, 'ffprobe.exe'), '-v', 'quiet', '-rw_timeout', '20000000', '-show_entries',
        'stream=index,codec_type:stream_tags=language,title:stream_disposition=forced:format=duration', '-of', 'json', link}},
        function(ok, r)
            if reading ~= this then return end
            reading = nil
            local info, tracks = ok and utils.parse_json(r.stdout or '') or {}, {audio = {}, subtitle = {}}
            for _, s in ipairs(info.streams or {}) do
                local tags = s.tags or {}
                table.insert(tracks[s.codec_type] or {}, {['ff-index'] = s.index, lang = tags.language, title = tags.title,
                    forced = (s.disposition or {}).forced == 1})
            end
            if #tracks.audio == 0 then return report('The link could not be opened. It may have expired') end
            local spoken = pick(tracks.audio) or #tracks.audio == 1 and tracks.audio[1]
            if not spoken then return report('The link has no English audio') end
            english = {path = link, track = spoken['ff-index'], subtitles = (pick(tracks.subtitle) or {})['ff-index'],
                signs = (pick(tracks.subtitle, true) or {})['ff-index'], duration = tonumber((info.format or {}).duration) or 0, tagged = true}
            local own = find('audio')
            if #own == 0 or mp.get_property_number('duration', 0) < 300 then
                return report('The link works. Now open the version you want to watch')
            elseif pick(own) then
                return report('This video already has English audio. The link is ready for the next one')
            end
            compare(true)
        end)
    reading = this
end

local function look()
    local path, duration = mp.get_property('path'), mp.get_property_number('duration', 0)
    local own, wish = find('audio'), choice()
    local spoken = pick(own)
    looked = title()
    if not reading then report('', true) end
    if #own == 0 or duration < 300 or settings().english == false and wish ~= 'english' then return end
    if wish == 'original' and original(own) then return report('Original audio, as you chose for this show', true) end
    local last = english or {}
    -- What was remembered from another film or episode is of no use here.
    if english and english.title and english.title ~= looked then english = nil end
    local season, number = looked:match(' %((%d+)x(%d+)%)$')
    local prepared = ahead and season and ahead.show == show_name() and ahead.episode == ('%dx%d'):format(season, number)
    if prepared then
        english, ahead = ahead, nil
        english.title, english.tagged, english.asked = looked, true, true
    end
    -- The same episode again, or the next one. That is nearly always shifted like the one before it if it is also as much longer
    -- than the video. So it starts like that at once, and compare() puts it right if it was not.
    if english and english.asked and last.shift and not spoken and math.abs(english.duration - duration - last.longer) < 2 then
        began = mp.get_time()
        add('ok '..last.shift, true)
    end
    local texts = find('sub')
    local this = {path = path, subtitles = (pick(texts) or {})['ff-index'], signs = (pick(texts, true) or {})['ff-index'], duration = duration, title = looked}
    if spoken then
        english, this.track, this.tagged = this, spoken['ff-index'], true
        return report('English version remembered', true)
    end
    if not english or path == (english.link or english.path) or math.abs(english.duration - duration) > 60 then
        -- A single track without a language may well be the English version.
        if #own == 1 and not own[1].lang and not (english and english.tagged) then
            english, this.track = this, own[1]['ff-index']
            return report('This version is remembered in case it is in English', true)
        end
        if search() then return end
        return report('No English audio here. Open a version with English audio first, then this one again', true)
    end
    compare(false, prepared)
end

-- Halfway through an episode that needed another version for its English audio, looks for the English version of the next one.
local tried
local function prepare()
    local now = title()
    if tried == now or running or not now:find('%(%d+x%d+%)$') or not (english and english.asked and english.title == now)
        or mp.get_property_number('percent-pos', 0) < 50 then return end
    tried = now
    run('find_english.py', {mp.get_property_number('duration', 0), now, 'next'}, function(out)
        local found = utils.parse_json(out)
        if type(found) == 'table' then ahead, found.show = found, show_name() end
    end)
end

-- With English audio on, subtitles are only needed for signs and letters. They change back with the audio.
local signs, before   -- the track that was switched on for that, and what was shown until then
local function show_signs()
    local shown, track = mp.get_property_native('current-tracks/sub'), nil
    if settings().signs ~= false and is_english(mp.get_property_native('current-tracks/audio')) then
        track = (pick(find('sub'), true) or {}).id or added_signs
    end
    if track and not signs then
        signs, before = track, shown and shown.id or 'no'
        mp.set_property('sid', signs)
    elseif signs and not track then
        -- Someone who picked other subtitles since keeps those.
        if shown and shown.id == signs then mp.set_property('sid', before) end
        signs = nil
    end
end

-- Switches to the audio that was chosen for this show.
local function choose_audio()
    local own, added = find('audio')
    local wish, spoken, track = choice(), is_english(mp.get_property_native('current-tracks/audio')), nil
    if wish == 'original' then
        if running then mp.abort_async_command(running) running = nil report('', true) end
        track = spoken and original(own)
    elseif wish == 'english' and not spoken then
        track = pick(own) or pick(added)
        if not track and not running and played > 4 then look() end
    end
    if track then mp.set_property_number('aid', track.id) end
end

mp.register_event('file-loaded', function()
    played, signs, added_signs, applied, silent, began = 0, nil, nil, nil, 0, nil
    if english then english.id = nil end
    look()
    choose_audio()   -- before the first sound
end)
-- When Stremio goes on to the next episode, its title can follow just after the video.
mp.observe_property('force-media-title', 'string', function()
    mp.add_timeout(1, function()   -- by then the previous video is closed
        if looked and looked ~= title() then look() end
    end)
end)
mp.observe_property('aid', 'native', function()
    if played >= 4 then mp.add_timeout(0.5, show_signs) end
end)
mp.register_event('end-file', function()
    looked = nil
    if running then mp.abort_async_command(running) running = nil end
end)
os.remove(inbox)
mp.add_periodic_timer(1, function()
    settings()
    if looked and not mp.get_property_native('core-idle') then
        played = played + 1
        -- Stremio chooses audio and subtitles itself when a video opens. By now it has.
        if played >= 4 and (not applied or applied ~= seen) then
            applied = seen or ''
            choose_audio()
            show_signs()
        end
        prepare()
        listen()
    end
    local f = io.open(inbox, 'rb')
    if not f then return end
    local link = f:read('*l') or ''
    f:close()
    os.remove(inbox)
    if link:lower():match('^https?://') then
        use_link(link)
    elseif link == 'search' and looked and not pick((find('audio'))) then
        search()
    end
end)
