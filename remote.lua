-- One relay per player. The phone key stays in Python.
local mp, utils = require 'mp', require 'mp.utils'

return function(app, tell, row)
    local pid = mp.get_property('pid')
    local ready = app.dir..'remote-'..pid..'.json'
    local process, waiting, error
    local function volume()
        tell('remoteSound', {volume = mp.get_property_number('volume'), muted = mp.get_property_bool('mute')})
    end
    local function stop()
        mp.unobserve_property(volume)
        if waiting then waiting:kill() waiting = nil end
        if process then mp.abort_async_command(process) process = nil end
        os.remove(ready)
        tell('remote', nil)
    end
    local function failed()
        stop()
        error = 'Could not start the remote. Check that port 11480 is free, then turn the remote off and on.'
    end
    local function start()
        stop()
        error = nil
        mp.observe_property('volume', 'number', volume)
        mp.observe_property('mute', 'bool', volume)
        local python = package.config:sub(1, 1) == '\\' and app.root..'python.exe' or 'python3'
        local args = {python, '-B', app.dir..'remote.py', pid}
        local this
        this = mp.command_native_async({name = 'subprocess', playback_only = false, args = args}, function()
            if process == this then process = nil failed() end
        end)
        process = this
        local since = mp.get_time()
        waiting = mp.add_periodic_timer(0.15, function()
            local f = io.open(ready, 'rb')
            local info = f and utils.parse_json(f:read('*a'))
            if f then f:close() end
            if type(info) == 'table' and info.port and info.token then
                waiting:kill()
                waiting = nil
                tell('remote', {port = info.port, token = info.token})
            elseif mp.get_time() - since > 15 then failed() end
        end)
    end
    mp.register_event('shutdown', stop)
    if app.settings().phone_remote == true then start() end
    return function()
        local on = app.settings().phone_remote == true
        local rows = {row('phone_remote', 'switch', 'Phone remote', 'Use a trusted home network. People who can see its traffic may see what you watch.', on, function(value)
            app.store(function(s) s.phone_remote = value end)
            if value then start() else stop() end
        end)}
        if on then
            rows[2] = {id = 'remote.pair', kind = 'pair', label = 'Pair a phone', help = error or waiting and 'Starting the remote…' or
                'On the same Wi-Fi, scan this code in the remote app on your iPhone. Windows may ask once about its firewall. Choose Private networks. Anyone with this picture can control Stremio.'}
        end
        return {id = 'remote', sections = {{title = 'Remote control', rows = rows}}}
    end
end
