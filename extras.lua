-- What the player does for Stremio's page while a video plays: pictures and chapters for the timeline, and the actors on the screen. page.lua loads it, page-player.js shows it.
local mp, utils = require 'mp', require 'mp.utils'

-- tell(key, value): to the page. app: what video.lua gives, see there.
return function(dir, root, tell, app)
    local it = {}
    local TORRENT = '^https?://[^/]+/'..('%x'):rep(40)..'/'   -- the rest of one would have to be fetched from strangers first
    local number = 0                                          -- so that the page can tell one answer from the next
    local function answer(key, value) number = number + 1 value.n = number tell(key, value) end

    -- ---------------------------------------------------------------- the timeline
    local folder, maker, since                                -- where the pictures of this video are, the program that makes them, and when the video began
    local player = app.player or root..'mpv.com'                            -- shortcut: the small engine of the installer has none, so there are no pictures
    local able = utils.file_info(player) ~= nil and utils.file_info(dir..'pictures.py') ~= nil

    local function make()
        if maker or not folder then return end
        maker = mp.command_native_async({name = 'subprocess', playback_only = true, args = {app.python, dir..'pictures.py', player, mp.get_property('path'), tostring(mp.get_property_number('duration', 0)), folder}}, function() end)
    end
    local function chapters()
        local list = {}
        for i, c in ipairs(mp.get_property_native('chapter-list') or {}) do list[i] = {c.time, c.title or ''} end
        tell('video', {length = mp.get_property_number('duration', 0), chapters = list, pictures = folder ~= nil})
    end
    mp.register_event('file-loaded', function()
        local path, length, size = mp.get_property('path', ''), mp.get_property_number('duration', 0), mp.get_property_number('file-size', 0)
        maker, since, folder = nil, mp.get_time(), nil
        if able and length > 20 and size > 0 and not path:find(TORRENT) and mp.get_property('current-tracks/video/image', 'no') ~= 'yes' then folder = ('%spictures/%.0f-%.0f'):format(dir, size, length) end
        chapters()
    end)
    mp.register_event('end-file', function() folder, maker, since = nil, nil, nil tell('look', nil) tell('video', nil) end)
    mp.observe_property('chapter-list', 'native', function() if since then chapters() end end)
    -- By themselves a while after the beginning, when the connection has nothing more urgent to do.
    mp.add_periodic_timer(2, function()
        if maker or not folder or app.settings().previews == false or mp.get_time() < since + 15 then return end
        local cache = mp.get_property_native('demuxer-cache-state') or {}
        if cache.idle or mp.get_property_number('demuxer-cache-duration', 0) > 60 then make() end
    end)

    local LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
    local function base64(data)
        local out, floor = {}, math.floor
        for i = 1, #data, 3 do
            local a, b, c = data:byte(i, i + 2)
            local n = a * 65536 + (b or 0) * 256 + (c or 0)
            local w, x, y, z = floor(n / 262144), floor(n / 4096) % 64, floor(n / 64) % 64, n % 64
            out[#out+1] = LETTERS:sub(w + 1, w + 1)..LETTERS:sub(x + 1, x + 1)..(b and LETTERS:sub(y + 1, y + 1) or '=')..(c and LETTERS:sub(z + 1, z + 1) or '=')
        end
        return table.concat(out)
    end
    it.base64 = base64
    -- The picture nearest to that second. One that is not near enough yet is made next.
    function it.look(at)
        if not folder or not at or app.settings().previews == false then return end
        make()
        local best, length = nil, mp.get_property_number('duration', 0)
        for _, name in ipairs(utils.readdir(folder, 'files') or {}) do
            local second = tonumber(name:match('^(%d+)%.jpg$'))
            if second and (not best or math.abs(second - at) < math.abs(best - at)) then best = second end
        end
        if not best or math.abs(best - at) > math.max(10, length / 150) then
            local f = io.open(folder..'/want', 'w')
            if f then f:write(('%.0f'):format(at)) f:close() end
        end
        if not best or math.abs(best - at) > length / 12 then return answer('look', {at = at}) end   -- one from somewhere else would only confuse
        local f = io.open(('%s/%d.jpg'):format(folder, best), 'rb')
        if not f then return end
        answer('look', {at = at, of = best, image = 'data:image/jpeg;base64,'..base64(f:read('*a'))})
        f:close()
    end


    -- ---------------------------------------------------------------- who is on the screen
    -- faces.py stays as long as the film is open: its networks take a moment to load. It gets a picture of this moment, and looks for the actors of this film in it.
    local corner, helper, waiting, asks = dir..'faces/', nil, nil, 0   -- each picture has a number, which the answer to it says as well
    it.faces = utils.file_info(dir..'faces.py') ~= nil and utils.file_info(dir..'extra/faces/glintr100.onnx') ~= nil
    function it.who(id)
        if not it.faces or type(id) ~= 'string' or not id:match('^tt%d+$') or not mp.get_property_number('time-pos') then return end
        if not helper then
            if not app.mac and not utils.file_info(dir..'faces') then
                local made = (dir..'faces'):gsub('/', '\\')
                mp.command_native({name = 'subprocess', playback_only = false, args = {'cmd', '/c', 'mkdir', made}})
            end
            for _, name in ipairs(utils.readdir(corner, 'files') or {}) do if name:match('^ask') then os.remove(corner..name) end end   -- of an earlier film
            local this
            this = mp.command_native_async({name = 'subprocess', playback_only = true, args = {app.python, dir..'faces.py', id, corner}}, function() if helper == this then helper = nil end end)
            helper = this
        end
        os.remove(corner..'answer.json')
        os.remove(corner..'next.jpg')
        mp.commandv('screenshot-to-file', corner..'next.jpg', 'video')
        os.remove(corner..'ask-'..asks..'.jpg')   -- the one before it is not wanted any more, if it was not taken yet
        asks = asks + 1
        if not os.rename(corner..'next.jpg', corner..'ask-'..asks..'.jpg') then return answer('who', {problem = 'there is no picture'}) end
        if waiting then waiting:kill() end
        local since = mp.get_time()
        waiting = mp.add_periodic_timer(0.05, function()
            local f = io.open(corner..'answer.json', 'rb')
            local said = f and utils.parse_json(f:read('*a'))
            if f then f:close() end
            if type(said) ~= 'table' or said.request ~= tostring(asks) then said = nil end   -- that to an earlier picture
            if not said and mp.get_time() < since + 45 then return end   -- the first time in a film, the photos have to be fetched
            waiting:kill()
            waiting = nil
            os.remove(corner..'answer.json')
            answer('who', said or {problem = 'it took too long'})
        end)
    end
    mp.register_event('end-file', function() helper = nil if waiting then waiting:kill() waiting = nil end tell('who', nil) end)

    -- ---------------------------------------------------------------- what to watch
    -- discover.py knows films and series. It runs from when "Find" is first opened until Stremio closes or nobody asked for half an hour, and says itself where it listens.
    local engine, where = nil, dir..'extra/discover/server.json'
    it.findable = utils.file_info(dir..'discover.py') ~= nil
    function it.find()
        if not it.findable or engine then return end
        os.remove(where)   -- of one that was ended
        local this, look, ended
        this = mp.command_native_async({name = 'subprocess', playback_only = false, args = {app.python, dir..'discover.py'}}, function()
            ended = mp.get_time()
            if engine == this then engine = nil tell('engine', nil) end
        end)
        engine = this
        look = mp.add_periodic_timer(0.1, function()
            local f = io.open(where, 'rb')
            local said = f and utils.parse_json(f:read('*a'))
            if f then f:close() end
            if type(said) == 'table' and said.base then look:kill() tell('engine', {base = said.base})
            elseif ended and mp.get_time() > ended + 3 then look:kill() end   -- if one from before a crash still runs, ours ends at once, and that one says again where it is
        end)
    end

    -- ---------------------------------------------------------------- how bright the screen can get
    -- A file with one picture for each brightness, see installer/hdr_test.py. The page chooses one, tenths of a second apart.
    local TEST = app.test
    it.testable = TEST ~= nil and utils.file_info(TEST) ~= nil
    local running
    function it.screen(m)
        if m.on and it.testable and mp.get_property_native('idle-active') then
            running = true
            app.bright(true)
            mp.command_native({name = 'loadfile', url = TEST, flags = 'replace', options = {pause = 'yes', scale = 'nearest', dscale = 'nearest', ['tone-mapping'] = 'clip', ['hdr-compute-peak'] = 'no', ['osd-level'] = '0', start = 'none'}})
        elseif running and m.at then mp.commandv('seek', m.at / 10, 'absolute+exact')
        elseif running and not m.on then
            running = nil
            mp.commandv('stop')
            if m.save then app.store(function(s) s.peak = math.max(100, math.min(10000, m.save)) end) end
            app.bright()
        end
    end
    mp.register_event('file-loaded', function() if running then answer('screen', {}) end end)
    mp.register_event('end-file', function() tell('screen', nil) end)
    return it
end
