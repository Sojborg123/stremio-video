-- Same loudness everywhere: makes every film and show as much louder or quieter as it takes for voices to be equally loud. loudness.py listens to some places of it, once per
-- show and kind of sound, and explosions stay as much louder than the voices as they were made.
local mp, utils = require 'mp', require 'mp.utils'
local VOICES = -28          -- LUFS: as loud as in quiet films, so that hardly anything has to be made louder and lose its peaks
local MOST, LEAST = 4, -20  -- decibels
-- Measured with a voice from the middle on headphones with Dolby Atmos for Headphones: objects come out 2.5 quieter than stereo, and up to 6 where Dolby evens out the volume itself.
local ATMOS = 3.5

-- show: what to remember it for. atmos: does the sound go to the bridge? save(name, text): writes a file of ours, see video.lua.
return function(dir, python, ffmpeg, show, atmos, save)
    local wanted, night = false, false
    local f = io.open(dir..'loudness.json', 'rb')
    local known = f and utils.parse_json(f:read('*a')) or {}
    if f then f:close() end
    local open, asked, ramp = false, {}, nil
    local it = {}

    local function key()
        local t = mp.get_property_native('current-tracks/audio')
        if not open or not t or show() == '' then return end
        return ('%s %s %s %s'):format(show(), t.codec or '?', t['demux-channel-count'] or 0, t.external and 'added' or t.lang or ''), t
    end

    -- Not at once, or it would be a jump. 0.5 decibels are the least that can be heard.
    local function go(to, quick)
        if ramp then ramp:kill() ramp = nil end
        local from = mp.get_property_number('volume-gain', 0)
        if quick or math.abs(to - from) < 0.3 then
            if math.abs(to - from) > 0.01 then mp.set_property_number('volume-gain', to) end
            return
        end
        local step, steps = 0, math.ceil(math.abs(to - from) / 0.5)
        ramp = mp.add_periodic_timer(0.1, function()
            step = step + 1
            mp.set_property_number('volume-gain', from + (to - from) * step / steps)
            if step >= steps then ramp:kill() ramp = nil end
        end)
    end

    local function apply(quick)
        local k, t = key()
        if not k and open then return end
        local to = 0
        if wanted and not night and k then
            local speech = known[k] or t['demux-channel-count'] and t['demux-channel-count'] > 2 and -27 or -23   -- until it is known: what most of that kind have
            to = math.max(LEAST, math.min(MOST, VOICES - speech + (atmos() and ATMOS or 0)))
        end
        it.now = to
        go(to, quick)
    end

    local function measure()
        local k, t = key()
        if not wanted or night or not k or known[k] or asked[k] or mp.get_property_native('core-idle') then return end
        local cache, path = mp.get_property_native('demuxer-cache-state') or {}, mp.get_property('path', '')
        if not cache.idle and mp.get_property_number('demuxer-cache-duration', 0) < 30 then return end   -- the video comes first
        local from, length, rest = t.external and t['external-filename'] or '', nil, nil
        if from ~= '' then   -- English from another version, which begins a bit earlier or later: "edl://%length%link,start=…"
            length, rest = from:match('^edl://%%(%d+)%%(.*)$')
            path = length and rest:sub(1, tonumber(length)) or from
        end
        if path:find('^https?://[^/]+/'..('%x'):rep(40)..'/') then return end   -- of a torrent, those parts would have to be fetched first
        asked[k] = true
        mp.command_native_async({name = 'subprocess', playback_only = true, capture_stdout = true, args = {python, dir..'loudness.py', ffmpeg, path, tostring(mp.get_property_number('duration', 0)),
            tostring(t['ff-index'] or 0), tostring(t['demux-channel-count'] or 2), tostring(mp.get_property_number('file-size', 0))}}, function(ok, r)
            local said = ok and r and utils.parse_json(r.stdout or '')
            if type(said) ~= 'table' then asked[k] = nil return end   -- closed too early: with the next video
            if not said.speech then return end
            known[k] = said.speech
            save('loudness.json', utils.format_json(known))
            apply()
        end)
    end

    mp.register_event('file-loaded', function() open = true apply(true) end)
    mp.register_event('end-file', function() open = false if ramp then ramp:kill() ramp = nil end end)
    mp.observe_property('current-tracks/audio', 'native', function(_, t) if open and t then apply(true) end end)
    mp.add_periodic_timer(1, measure)

    function it.set(on, quiet)
        if on == wanted and quiet == night then return end
        wanted, night = on, quiet
        apply()
    end
    it.again = apply
    -- For the panel: nil if nothing is changed
    function it.says()
        local k = key()
        if not wanted or night or not k then return end
        local now = it.now or 0
        return known[k] and (math.abs(now) < 0.3 and 'as it is' or ('%.0f dB %s, as loud as the others'):format(math.abs(now), now < 0 and 'quieter' or 'louder')) or 'listening to it'
    end
    return it
end
