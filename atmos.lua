-- Dolby Atmos on headphones. This player cannot place sounds, it mixes all of them down to two channels. So surround sound goes undecoded to AtmosBridge, which gives every
-- object and its place to Windows, where Dolby Atmos for Headphones turns that into headphone sound. If that is off in Windows, or something fails, the player does it as before.
local mp = require 'mp'

-- How many seconds later the sound comes this way than usual, measured with Dolby's test films and Stremio's player.
local LATE = {truehd = 0.13, eac3 = 0.145, pcm = 0.075}

-- changed: called when the sound begins or ends to go there
return function(dir, changed)
    local wanted, night = false, false             -- the settings
    local open, job, starts, failed = false, nil, 0, 0
    local refused, now = {}, nil                   -- what the bridge cannot decode in this video, and how the sound goes there: undecoded, as 'pcm', or nil for not at all
    local shifted = 0                              -- what the delay of the sound is because of that
    local behind, pacer = 0, nil                   -- seconds that the player falls behind with undecoded sound because of another speed, see pace()
    local usual, clock = mp.get_property('ao', ''), mp.get_property('video-sync', 'audio')
    local server = [[\\.\pipe\stremio-video-]]..tostring(mp.get_property('pid'))

    local function ready() return mp.get_property_native('user-data/atmosbridge-ready') == true end
    local function needed(t) return wanted and t and (t['demux-channel-count'] or 0) > 2 end
    local function playing() return open and mp.get_property_native('current-tracks/audio') or nil end

    -- Stremio sets its own delay when a video begins. Only that 0 is corrected, anything else was chosen in its menu.
    local function in_time()
        local is, due = mp.get_property_number('audio-delay', 0), now and LATE[now] or 0
        if now and now ~= 'pcm' then due = due + behind end
        if math.abs(is) > 0.0005 and math.abs(is + shifted) > 0.0005 then return end
        shifted = due
        if math.abs(is + due) > 0.0005 then mp.set_property_number('audio-delay', 0 - due) end
    end

    -- At another speed the player counts undecoded sound wrongly. It makes up for a tenth of what it lacks with every picture, so it ends ten pictures behind per step of
    -- speed. The delay goes along with that, picture by picture, and the sound stays with the video.
    local function pace()
        local speed, fps = mp.get_property_number('speed', 1), math.max(mp.get_property_number('estimated-vf-fps', 24), 10)
        local goal = now and now ~= 'pcm' and (speed - 1) * 10 / fps or 0
        behind = behind + (goal - behind) * (1 - 0.9 ^ (fps * speed * 0.02))
        if math.abs(goal - behind) < 0.002 then
            behind = goal
            if pacer then pacer:kill() pacer = nil end
        elseif not pacer then pacer = mp.add_periodic_timer(0.02, pace) end
        in_time()
    end

    local function set(name, value) mp.set_property('file-local-options/'..name, value) end

    local function send(t)
        local how
        if needed(t) and ready() then
            -- The player cannot change undecoded sound, so there is no night mode. Another speed is up to the bridge, see TimeStretch.cs.
            how = not night and (t.codec == 'truehd' or t.codec == 'eac3') and not refused[t.codec] and t.codec or 'pcm'
        end
        if how == now then return end
        local before = now
        now = how
        -- The sound device never gets anything undecoded, it would stay silent.
        if not how or how == 'pcm' then set('audio-spdif', '') end
        set('audio-samplerate', how == 'pcm' and '192000' or '0')   -- the player sends a fixed number of samples ahead, so this way it is less time
        set('audio-format', how == 'pcm' and 'float' or 'no')
        if not how then
            set('ao', usual)
            set('audio-buffer', '0.2')
            set('video-sync', clock)
        elseif not before then
            set('audio-buffer', '0.05')
            set('video-sync', 'desync')   -- the sound comes in uneven portions. Following them drops pictures, and the bridge keeps the sound in step with the picture
            set('ao', 'pcm,wasapi')
        end
        -- Undecoded: or the player would leave out pieces of it at another speed, and could not keep up with the picture.
        set('audio-pitch-correction', how and how ~= 'pcm' and 'no' or 'yes')
        set('mc', how and how ~= 'pcm' and '1' or '-1')
        if how and how ~= 'pcm' then set('audio-spdif', 'eac3,truehd') end
        pace()
        changed()
        -- In the middle of a film, the undecoded sound can only begin where the player jumps to.
        if how and how ~= 'pcm' and mp.get_property_number('time-pos') then mp.commandv('seek', 0, 'relative+exact') end
    end

    local follow
    local function start()
        if job or failed > 2 then return end
        starts = starts + 1
        mp.set_property_native('user-data/atmosbridge-ready', false)
        mp.set_property('input-ipc-server', server)
        local pipe = ('stremio-video-%s-%d'):format(tostring(mp.get_property('pid')), starts)
        set('ao-pcm-file', [[\\.\pipe\]]..pipe)
        local this
        this = mp.command_native_async({name = 'subprocess', playback_only = true, args = {dir..'atmos/AtmosBridge.exe', '--parent', tostring(mp.get_property('pid')),
            '--pipe', pipe, '--ipc', server:match('[^\\]+$'), '--log', dir..'atmos/log.txt'}}, function()
            if job ~= this then return end
            job, failed = nil, failed + 1
            if now then refused[now] = true end   -- in case it is because of this sound
            mp.set_property_native('user-data/atmosbridge-ready', false)
            send(playing())
            follow()   -- once more, up to three times per video
        end)
        job = this
    end

    local function stop()
        local old = job
        job = nil
        mp.set_property_native('user-data/atmosbridge-ready', false)
        send(nil)
        if old then mp.abort_async_command(old) end
    end

    follow = function()
        local t = playing()
        if needed(t) then start() elseif not wanted and job then return stop() end
        if t then send(t) end
    end

    -- The track that the player is about to take. Should it be another one in the end, follow() changes it.
    local function next_track()
        local aid, best = tostring(mp.get_property('aid', 'auto')), nil
        for _, t in ipairs(mp.get_property_native('track-list') or {}) do
            if t.type == 'audio' then
                if tostring(t.id) == aid then return t end
                if not best or t.default and not best.default then best = t end
            end
        end
        return aid ~= 'no' and best or nil
    end

    -- After video.lua and later.lua. With the bridge there before the sound begins, nothing has to change while it plays. It needs about 0.2 seconds.
    mp.add_hook('on_preloaded', 70, function(hook)
        open, refused, now, failed, job = true, {}, nil, 0, nil
        local t = next_track()
        if not needed(t) then return end
        start()
        hook:defer()
        local waited, timer = 0, nil
        timer = mp.add_periodic_timer(0.02, function()
            waited = waited + 0.02
            if not ready() and job and waited < 1 then return end
            timer:kill()
            if open then send(t) end
            hook:cont()
        end)
    end)
    mp.register_event('end-file', function()   -- the options of this file and the bridge end by themselves
        open, now, job, behind = false, nil, nil, 0
        pace()
    end)
    mp.observe_property('current-tracks/audio', 'native', function(_, t) if t then follow() end end)
    mp.observe_property('user-data/atmosbridge-ready', 'native', follow)
    mp.observe_property('speed', 'number', pace)
    mp.observe_property('audio-delay', 'number', in_time)
    local function refuse(codecs)
        for codec in codecs:gmatch('[^,]+') do refused[codec] = true end
        send(playing())
    end
    mp.register_script_message('atmosbridge-decode', refuse)
    -- Only the bridge can tell if Dolby Digital Plus has Atmos in it. If not, the player's own decoder is the better one.
    mp.observe_property('user-data/atmosbridge', 'string', function(_, says)
        if now == 'eac3' and (says or ''):find('E-AC-3 →', 1, true) then refuse('eac3') end
    end)

    return {
        set = function(on, quiet)
            wanted, night = on, quiet
            follow()
        end,
        on = function() return now ~= nil end,
        offered = function() return open and ((mp.get_property_native('current-tracks/audio') or {})['demux-channel-count'] or 0) > 2 end,
        ready = ready,
        says = function() return now and mp.get_property_native('user-data/atmosbridge') or nil end,
    }
end
