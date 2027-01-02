-- New versions of Stremio Custom: update.py looks for them and installs them. page.lua loads this, page-update.js shows the notice and closes Stremio.
local mp, utils = require 'mp', require 'mp.utils'

-- app: what video.lua gives, see there. tell(key, value): to the page. row: a row of the settings, see page.lua.
return function(app, tell, row)
    if not utils.file_info(app.dir..'version.txt') then return end   -- not an installed copy
    local script, state, says = app.dir..'update.py', {}, 0
    local looking, updating = false, nil   -- updating: the name of the update that runs
    local function start(then_, ...)
        mp.command_native_async({name = 'subprocess', playback_only = false, capture_stdout = then_ ~= nil, detach = not then_, args = {app.python or app.root..'python.exe', '-B', script, ...}}, then_ or function() end)
    end
    local function share() tell('update', {ready = state.ready, doing = state.doing, say = state.say and {n = says, text = state.say}}) end
    local function say(text) says = says + 1 state.say = text end

    local function look(now)
        if looking or updating then return end
        looking = true
        start(function(ok, r)
            looking = false
            local found = ok and utils.parse_json(r.stdout or '')
            if updating or type(found) ~= 'table' then return end
            state = found
            if found.say then say(found.say) end
            share()
        end, 'look', now and 'now' or 'quiet')
    end

    local function update()
        if updating or not state.ready or app.state.playing then return end
        updating = tostring(mp.get_property('pid'))..'-'..tostring(mp.get_time())
        state.doing, state.part, state.problem = 'loading', 0, nil
        start(nil, 'update', tostring(mp.get_property('pid')), updating)
        share()
        local last, since, timer = nil, mp.get_time(), nil
        timer = mp.add_periodic_timer(0.5, function()
            local f = io.open(app.dir..'update.json', 'rb')
            local text = f and f:read('*a')
            if f then f:close() end
            local found = text and utils.parse_json(text)
            if type(found) == 'table' and found.run == updating then
                if text ~= last then last, since = text, mp.get_time() end
                state.doing, state.part, state.problem = found.doing, found.part, found.problem
            end
            if state.doing == 'loading' and mp.get_time() - since > 180 then state.doing, state.problem = nil, 'The update stopped by itself.' end
            if not state.doing then
                timer:kill()
                updating = nil
                if state.problem then say(state.problem) end
            end
            share()
        end)
    end

    mp.add_timeout(10, look)   -- not in the busiest moment of the start
    mp.add_periodic_timer(86400, look)
    return {
        page = function()
            local rows, version = {}, state.version or '…'
            if state.doing then
                rows[1] = {id = 'update.go', kind = 'text', label = state.doing == 'ready' and 'Stremio closes, updates and opens again' or ('Loading %s'):format(state.ready or ''),
                    help = state.doing == 'ready' and 'If it stays open, close it yourself.' or ('%d %%'):format((state.part or 0) * 100), part = state.part}
            elseif state.ready then
                rows[1] = row('update.go', 'button', state.ready..' is ready', state.problem or app.state.playing and 'Can be installed when nothing plays.' or ('You have %s. Stremio closes, updates and opens again.'):format(version), not app.state.playing and 'Update' or nil, update)
            else
                rows[1] = row('update.look', 'button', 'Version '..version, looking and 'Looking…' or state.problem or state.version and 'You have the newest.' or nil, 'Look now', function() look(true) end)
            end
            if state.ready and (state.news or '') ~= '' then rows[2] = {id = 'update.news', kind = 'text', label = 'What is new', help = state.news} end
            return {id = 'update', title = 'Updates', sections = {{title = 'Updates', rows = rows}}}
        end,
        -- All that the page can say. It can give no address and no file.
        says = function(m)
            if m.go == true then update() elseif m.heard == says then state.say = nil share() end
        end,
    }
end
