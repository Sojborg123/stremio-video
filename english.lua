-- Adds English audio and subtitles to a video that lacks them: play an English version of the same film or episode first,
-- then the version you want to watch. Or insert a link to the English version in the settings window.
-- Links are never stored or logged, because they can contain account keys.
local mp = require 'mp'
local utils = require 'mp.utils'
local dir = debug.getinfo(1, 'S').source:match('^@(.*[/\\])')
local python = (utils.file_info(dir..'engine') and dir..'engine/' or 'C:/workspace/HyperMPV/')..'python.exe'
local stremio = mp.command_native({'expand-path', '~~exe_dir/'})   -- brings its own ffmpeg and ffprobe
local inbox = dir..'english-link.txt'   -- a link from the settings window
local english            -- {path, track, subtitles, duration, tagged}: the last video with English audio
local running, reading   -- the comparison, and the look at an inserted link, in progress

-- Shown on the video, and in the settings window through video.lua.
local function report(text, quiet)
    mp.set_property('user-data/stremio_video_english', text)
    if not quiet then mp.osd_message(text, 5) end
end

local function enabled()
    local f = io.open(dir..'settings.json', 'rb')
    local settings = f and utils.parse_json(f:read('*a'))
    if f then f:close() end
    return not settings or settings.english ~= false
end

-- The first full English track, not one with only comments or signs.
local function pick(tracks)
    for _, t in ipairs(tracks) do
        local lang, title = (t.lang or ''):lower(), (t.title or ''):lower()
        local partial = t.forced or title:find('comment') or title:find('forced') or title:find('sign')
        if not partial and (lang:match('^en$') or lang:match('^eng$') or lang:match('^en%-')) then return t end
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

-- Of the tracks that were just added, keeps the one with this index and returns its id.
local name = 'English (added)'
local function keep(kind, index)
    local kept
    local _, added = find(kind)
    for _, t in ipairs(added) do
        if t.title == name then
            if t['ff-index'] == index then kept = t.id else mp.commandv(kind..'-remove', t.id) end
        end
    end
    return kept
end

local function add(result, select)
    local shift = tonumber(result:match('^ok ([%-%d%.]+)'))
    if not shift then
        return report('English audio not added: '..(result:match('^no ([^\r\n]+)') or 'the versions could not be compared'))
    end
    local own = pick((find('sub')))
    keep('audio') keep('sub')   -- drops what an earlier link added
    -- Shifts the tracks themselves (edl), because Stremio saves and restores its own audio-delay.
    local shifted = ('edl://%%%d%%%s,start=%.3f'):format(#english.path, english.path, -shift)
    -- Brings all audio and subtitle tracks along, whatever their language, all labelled English.
    mp.commandv('audio-add', shifted, 'auto', name, 'eng')
    local id = keep('audio', english.track)
    local both = keep('sub', not own and english.subtitles or nil)
    if not id then return report('English audio not added: its stream could not be opened') end
    if select then mp.set_property_number('aid', id) end
    report((both and 'English audio and subtitles ' or 'English audio ')..
        (select and 'added' or (both and 'are' or 'is')..' now in the menus'))
end

-- Compares the remembered English version with the playing video, and adds its audio if they match.
local function compare(inserted)
    local path, own = mp.get_property('path'), find('audio')
    local current = own[1]
    for _, t in ipairs(own) do if t.selected then current = t end end
    local lang = (current.lang or ''):lower()
    -- Anime keeps its Japanese audio, with English in the audio menu, unless English was asked for with a link.
    local select = inserted or not (lang:match('^ja') or lang == 'jpn' or lang == 'jp')
    if running then mp.abort_async_command(running) end
    report('Comparing with the English version...')
    local this
    this = mp.command_native_async({name = 'subprocess', playback_only = true, capture_stdout = true, args = {
        python, dir..'match_audio.py', utils.join_path(stremio, 'ffmpeg.exe'), path, tostring(current['ff-index']), english.path, tostring(english.track),
        tostring(mp.get_property_number('duration', 0))}},
        function(ok, r)
            if running ~= this then return end
            running = nil
            if ok and not r.killed_by_us and mp.get_property('path') == path then add(r.stdout or '', select) end
        end)
    running = this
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
            local subtitles = pick(tracks.subtitle)
            english = {path = link, track = spoken['ff-index'], subtitles = subtitles and subtitles['ff-index'],
                duration = tonumber((info.format or {}).duration) or 0, tagged = true}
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

mp.register_event('file-loaded', function()
    local path, duration = mp.get_property('path'), mp.get_property_number('duration', 0)
    local own = find('audio')
    local spoken, subtitles = pick(own), pick((find('sub')))
    subtitles = subtitles and subtitles['ff-index']
    if not reading then report('', true) end
    if #own == 0 or duration < 300 or not enabled() then return end
    if spoken then
        english = {path = path, track = spoken['ff-index'], subtitles = subtitles, duration = duration, tagged = true}
        return report('English version remembered', true)
    end
    if not english or english.path == path or math.abs(english.duration - duration) > 60 then
        -- A single track without a language may well be the English version.
        if #own == 1 and not own[1].lang and not (english and english.tagged) then
            english = {path = path, track = own[1]['ff-index'], subtitles = subtitles, duration = duration}
            return report('This version is remembered in case it is in English', true)
        end
        return report('No English audio here. Open a version with English audio first, then this one again', true)
    end
    compare(false)
end)
mp.register_event('end-file', function()
    if running then mp.abort_async_command(running) running = nil end
end)
os.remove(inbox)
mp.add_periodic_timer(1, function()
    local f = io.open(inbox, 'rb')
    if not f then return end
    local link = f:read('*l') or ''
    f:close()
    os.remove(inbox)
    if link:lower():match('^https?://') then use_link(link) end
end)
