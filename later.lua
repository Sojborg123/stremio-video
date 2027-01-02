-- Shows the picture that prepare.py made of an episode or a film, for video.lua.
-- The video that Stremio opened keeps playing, with its sound and subtitles: the better picture is a second video track next to its own.
-- So Stremio notices nothing, and wherever that picture is missing, the video's own is there again after a moment.
local mp = require 'mp'
local utils = require 'mp.utils'
local dir = debug.getinfo(1, 'S').source:match('^@(.*[/\\])'):gsub('\\', '/')

-- changed() is called right before another picture is shown.
return function(python, ffmpeg, changed, off)
    local later = {hidden = false, jumping = false}   -- hidden: show the video's own picture. jumping: the player is on its way to another spot
    local text, list                 -- of later/list.json
    local opened = nil               -- when the video opened, nil without one
    local entry                      -- what the list says about it
    local turn = {}                  -- another one for each video and entry, so that late answers can be told
    local shift                      -- seconds from the time in the prepared picture to that in the video. False if it does not fit, nil if not known yet
    local matching, adding = false, false
    local track                      -- the added video track
    local waiting                    -- the same, as long as it cannot be shown yet
    local missing, scarce            -- since when the picture is missing here, and whether it ran out before
    local hoped = false              -- what expected() said last
    local at, length, seen = 0, 0, 0 -- the position in the video, its length, and the seconds that were really watched

    -- Was it made from the file that plays? Addons can say another size (bytes) than the file really has (total).
    local function own(e)
        local size = mp.get_property_number('file-size', 0)
        return size > 0 and (e.bytes == size or e.total == size)
    end
    -- What the list says about the picture that shows now.
    function later.showing() return track and entry end
    -- Can it be lined up with this video? If it was made from another version, that takes its sound, which is there once all of that one is downloaded.
    local function known()
        return own(entry) or utils.file_info(dir..'later/'..entry.name..'.flac') ~= nil
    end
    -- Is it probably shown in a moment? Then nothing else has to start for these seconds.
    function later.expected()
        return entry ~= nil and entry.file ~= nil and known() and not track and not later.hidden and (shift == nil or adding) and mp.get_time() < opened + 10
    end

    local function find()
        local f = io.open(dir..'later/list.json', 'rb')
        local new = f and f:read('*a')
        if f then f:close() end
        if new ~= text then
            local read = new and utils.parse_json(new)
            if type(read) ~= 'table' then return entry end   -- it is being written at this very moment
            text, list = new, read
        end
        -- The very file that it was made from is known by its size, also while the title is still that of the previous video.
        local title = mp.get_property('force-media-title', '')
        for _, e in ipairs(list and list.episodes or {}) do
            if own(e) then return e end
        end
        local show, season, number = title:match('^(.-) %- .* %((%d+)x(%d+)%)$')
        for _, e in ipairs(list and list.episodes or {}) do
            if e.show == (show or title) and e.season == tonumber(season) and e.episode == tonumber(number) then return e end
        end
    end

    -- Another version of the episode can start earlier or later. The sound tells by how much.
    local function match()
        local path, sound, this, start = mp.get_property('path', ''), nil, turn, entry.start or 0
        for _, t in ipairs(mp.get_property_native('track-list') or {}) do
            if t.type == 'audio' and not t.external then sound = sound or t end
        end
        if own(entry) then
            shift = start
        elseif not sound or path:find('^https?://[^/]+/'..('%x'):rep(40)..'/') then   -- a torrent would have to fetch those parts first
            shift = false
        else
            matching = true
            mp.command_native_async({name = 'subprocess', playback_only = true, capture_stdout = true, args = {python, dir..'match_audio.py', ffmpeg, path,
                tostring(sound['ff-index']), dir..'later/'..entry.name..'.flac', '0', tostring(length)}}, function(ok, r)
                if this ~= turn then return end
                local found = tonumber(ok and (r.stdout or ''):match('^ok (%S+)') or nil)
                matching, shift = false, found and found + start or false
            end)
        end
    end

    local function place()
        local file = (entry.state == 'ready' and '' or 'appending://')..dir..'later/'..entry.file
        if math.abs(shift) > 0.02 then
            file = ('%%%d%%%s'):format(#file, file)
            file = 'edl://!no_chapters;'..(shift < 0 and ('%s,start=%.3f,length=%.3f'):format(file, -shift, entry.duration + shift)
                or ('%s,start=0,length=%.3f;%s,start=0,length=%.3f'):format(file, shift, file, entry.duration))
        end
        return file
    end

    local function prepared()
        for _, t in ipairs(mp.get_property_native('track-list') or {}) do
            if t.type == 'video' and t.external and t.title == 'Prepared' then return t.id end
        end
    end

    -- In the middle of a jump, the player would first go through all of it from the beginning up to there. That takes minutes.
    local function show()
        if not waiting or later.jumping or mp.get_property_native('seeking') then return end
        track, waiting, adding = waiting, nil, false
        changed()   -- takes the live improvements away first, or they would start anew for this picture
        mp.set_property_number('vid', track)
    end

    local function enter()
        local this = turn
        adding = true
        mp.command_native_async({'video-add', place(), 'auto', 'Prepared'}, function(ok)
            if this ~= turn then return end
            waiting = ok and prepared()
            if not waiting then adding, shift = false, false end
            show()
        end)
    end

    local function leave()
        local id = track
        track, missing = nil, nil
        for _, t in ipairs(mp.get_property_native('track-list') or {}) do
            if t.type == 'video' and not t.external and not t.image then mp.set_property_number('vid', t.id) break end
        end
        mp.commandv('video-remove', id)
        changed()
    end

    -- prepare.py, in a process of its own.
    local function run(...)
        mp.command_native_async({name = 'subprocess', playback_only = false, detach = true, args = {python, dir..'prepare.py', ...}}, function() end)
    end

    local function renew()
        local new = opened and find()
        if (new and new.name) ~= (entry and entry.name) then
            if track then leave() end
            turn, shift, matching, adding, waiting, scarce = {}, nil, false, false, nil, false
        end
        entry = new or nil
    end

    -- Is that time inside a part that was left out, or at most so many seconds before one?
    local function left_out(here, before)
        for _, g in ipairs(entry.gaps or {}) do
            if here > g[1] - before and here < g[2] - 0.1 then return true end
        end
        return false
    end

    -- Is it there from that time on? While it is still being made: only if it stays ahead until the end.
    local function there(here)
        local done = entry.done or 0
        local ahead = entry.state == 'ready' and 5 or (entry.duration - done) * math.max(0, 1 / math.max(entry.speed or 1, 0.01) - 1) + (scarce and 60 or 15)
        return here >= 0 and not left_out(here, 10) and done - here > ahead
    end

    local function step()
        if not opened or later.jumping then return end
        show()
        local hope = later.expected()
        if hoped and not hope and not track then changed() end   -- it does not come after all, so the live improvements have to start
        hoped = hope
        at, length = mp.get_property_number('time-pos', at), mp.get_property_number('duration', length)
        if not mp.get_property_native('core-idle') then seen = seen + 0.2 end
        if not entry or not entry.file or matching or adding or mp.get_property_native('seeking') then return end
        if shift == nil then
            local gamma = mp.get_property('video-params/gamma')
            if not gamma or not known() then return end   -- it is still opening, or that one is still coming
            if gamma == 'bt.1886' then match() else shift = false end   -- not instead of HDR
        end
        if not shift then return end
        local here = at - shift
        if track then
            missing = left_out(here, 0) and at < length - 5 and (missing or mp.get_time()) or nil
            if entry.state ~= 'ready' and here > (entry.done or 0) - 5 then
                scarce = true
                leave()
            elseif later.hidden or missing and mp.get_time() > missing + 0.6 then   -- an opening is usually skipped by then
                leave()
            end
        elseif not later.hidden and there(here) then
            enter()
        end
    end

    -- Made from this very file: then the player gets it before it goes to where the user left off. So it only goes there once, with the right picture.
    mp.add_hook('on_preloaded', 50, function()
        -- The player keeps the number of the chosen track for the next video. Without a prepared picture, that has no second one, and there would only be sound.
        if mp.get_property_number('vid') then mp.set_property('vid', 'auto') end
        opened, entry, turn, shift, matching, adding, waiting, track, missing, scarce, at, seen = mp.get_time(), nil, {}, nil, false, false, nil, nil, nil, false, 0, 0
        entry = find()
        if not entry or not entry.file or not own(entry) or off(entry.show) then return end
        local begin = tonumber(mp.get_property('start', ''):match('^%+?([%d.]+)$')) or 0
        shift = entry.start or 0
        if there(begin - shift) or begin < shift and there(0) then
            mp.commandv('video-add', place(), 'select', 'Prepared')
            track = prepared()
        end
    end)
    mp.register_event('file-loaded', renew)
    -- The player would go on to the next picture that there is, so it has to jump there again with the video's own.
    mp.register_event('seek', function()
        local target = mp.get_property_number('time-pos', 0)
        if track and (left_out(target - shift, 0) or entry.state ~= 'ready' and target - shift > (entry.done or 0) - 5) then
            leave()
            mp.commandv('seek', target, 'absolute+exact')
        end
    end)
    mp.register_event('end-file', function()
        -- Watched to the end: it need not be made any more, and its file goes when the user keeps no more of them.
        if entry and seen > length * 0.5 and at > length * 0.9 then run('watched', entry.name) end
        opened, entry, track, waiting, turn = nil, nil, nil, nil, {}
    end)
    find()
    if text and text:find('"state": ?"w') then run('work') end   -- waiting or working: goes on, if it is not at it already
    mp.add_periodic_timer(1, renew)
    mp.add_periodic_timer(0.2, step)
    return later
end
