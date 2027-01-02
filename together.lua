-- Watching together: runs together.py while somebody is in a room, and tells it what plays here. page.lua loads it, page-together.js shows it.
local mp, utils = require 'mp', require 'mp.utils'
local ROOM = 'user-data/stremio-video/room'

-- app: what video.lua gives, see there. tell(key, value): to the page.
return function(app, tell)
    local job, room, said                       -- the program, the room, and what the program last said about it
    local at, coming, loaded, began = nil, nil, false, -99   -- "type/id/video" of what plays, of what the page is about to open, and when the last file began

    local function here() mp.set_property_native(ROOM, {at = at, loaded = loaded}) end
    mp.register_event('start-file', function() at, loaded, began = coming, false, mp.get_time() here() end)
    mp.register_event('file-loaded', function() loaded = true here() end)
    mp.register_event('end-file', function() loaded = false here() end)

    local function share() tell('together', room and {room = room, state = said and said.state or 'connecting', people = said and said.people, wait = said and said.wait, notes = said and said.notes, open = said and said.open} or nil) end
    local function done()                       -- out of the room: the player is the user's own again
        mp.set_property_number('speed', 1)
        if said and said.held then mp.set_property_native('pause', false) end
        job, room, said = nil, nil, nil
        share()
    end
    mp.register_script_message('together', function(text)
        local news = job and utils.parse_json(text)
        if type(news) == 'table' then said = news share() end
    end)

    local function leave()
        local old = job
        if not old then return end
        done()
        mp.abort_async_command(old)
    end
    local function join(name, which)
        if type(name) ~= 'string' or not name:find('%S') or type(which) ~= 'string' or not which:match('^[%w-]+$') or #which < 12 or #which > 35 then return end
        leave()
        local pipe = mp.get_property('input-ipc-server', '')
        if pipe == '' then   -- the name that atmos.lua takes as well
            pipe = (package.config:sub(1, 1) == '\\' and [[\\.\pipe\stremio-video-]] or (os.getenv('TMPDIR') or '/tmp')..'/stremio-video-')..tostring(mp.get_property('pid'))
            mp.set_property('input-ipc-server', pipe)
        end
        local args, host, port = {app.python or app.root..'python.exe', '-B', app.dir..'together.py', '--script', mp.get_script_name()}, (os.getenv('STREMIO_VIDEO_TOGETHER') or ''):match('^([%w.-]+):(%d+)$')   -- another server than Syncplay's own
        for _, a in ipairs(host and {'--host', host, '--port', port} or {}) do args[#args+1] = a end
        for _, a in ipairs({'--', pipe, which, name}) do args[#args+1] = a end
        room = which
        here()
        local this
        this = mp.command_native_async({name = 'subprocess', playback_only = false, args = args}, function()
            if job ~= this then return end
            done()
            tell('left', mp.get_time())         -- not because the user wanted to
        end)
        job = this
        share()
    end

    return {
        -- One of us skips for all. The others get the offer when that one has other parts than we do.
        follows = function() return said ~= nil and said.lead == false end,
        says = function(m)
            if m.join then join(m.name, m.join)
            elseif m.leave then leave()
            elseif m.go then mp.set_property_native('pause', false)
            else
                coming = type(m.at) == 'string' and m.at or nil
                -- The page says it a moment before the file begins, or a moment after.
                if not coming or not loaded and mp.get_time() < began + 5 then at = coming here() end
            end
        end,
    }
end
