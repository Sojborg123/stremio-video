-- The menu on top of the video, for video.lua. E opens it, the arrows use it. It looks like the settings window.
-- Stremio does not hand keys to its player, so this asks Windows for them: E only while Stremio is in front with a video open,
-- the others only while the menu shows.
local mp = require 'mp'
local ffi = require 'ffi'
ffi.cdef [[
    typedef struct { void *window; unsigned message; uintptr_t id; intptr_t key; unsigned time; long x, y; } SV_MESSAGE;
    short GetAsyncKeyState(int key);
    void *GetForegroundWindow();
    unsigned GetWindowThreadProcessId(void *window, unsigned *process);
    unsigned GetCurrentProcessId();
    int RegisterHotKey(void *window, int id, unsigned modifiers, unsigned key);
    int UnregisterHotKey(void *window, int id);
    int PeekMessageA(SV_MESSAGE *message, void *window, unsigned first, unsigned last, unsigned remove);
]]
local windows, kernel = ffi.load('user32'), ffi.load('kernel32')
local message, process = ffi.new('SV_MESSAGE'), ffi.new('unsigned[1]')
local HOTKEY, NO_REPEAT = 0x0312, 0x4000
local E, MODIFIERS = 0x45, {0x10, 0x11, 0x12, 0x5B, 0x5C}   -- Shift, Ctrl, Alt and both Windows keys
local KEYS = {{0x26, 'up'}, {0x28, 'down'}, {0x0D, 'next'}, {0x25, 'left'}, {0x27, 'right'}, {0x1B, 'close'}}

-- The font of the settings window in its two weights, and the icons that are used here.
if mp.get_property('osd-fonts-dir', '') == '' then mp.set_property('osd-fonts-dir', debug.getinfo(1, 'S').source:match('^@(.*[/\\])')..'fonts') end
-- Colours are written BBGGRR.
local WHITE, TEXT, MUTED, PANEL, ACCENT, BRIGHT, WARNING = 'FFFFFF', 'F3EDEE', 'B8A2A6', '2C1417', 'F24E6F', 'FF93A9', '4DB8FF'
local X, WIDTH, HEAD, ROW, FOOT = 64, 700, 104, 60, 114   -- in 1080ths of the height

local overlay, ruler = mp.create_osd_overlay('ass-events'), mp.create_osd_overlay('ass-events')
overlay.res_y, ruler.res_y, ruler.hidden, ruler.compute_bounds = 1080, 1080, true, true
local fade = 0   -- how much of it shows, from 0 to 1

local function paint(color, solid) return ('\\bord0\\shad0\\1c&H%s&\\1a&H%02X&'):format(color, math.floor(255.5 - 255 * solid * fade)) end
local function text(x, y, align, size, color, words, weight, font)
    return ('{\\an%d\\pos(%.1f,%.1f)\\fn%s\\b%d\\fs%d%s}%s'):format(align, x, y, font or 'Plus Jakarta Sans', weight or 500, size, paint(color, 1), words)
end
local function box(x, y, w, h, r, color, solid, more)   -- drawn in eighths, so that it can glide
    w, h, r = math.floor(w * 8), math.floor(h * 8), math.floor(r * 8)
    local k = math.floor(r * 0.45)
    local path = ('m %d 0 l %d 0 b %d 0 %d %d %d %d l %d %d b %d %d %d %d %d %d l %d %d b %d %d 0 %d 0 %d l 0 %d b 0 %d %d 0 %d 0'):format(
        r, w - r, w - k, w, k, w, r, w, h - r, w, h - k, w - k, h, w - r, h, r, h, k, h, h - k, h - r, r, k, k, r)
    return ('{\\an7\\pos(%.1f,%.1f)%s%s\\p4}%s'):format(x, y, paint(color, solid), more or '', path)
end
local widths = {}
local function width(words, size, weight)
    local key = words..size
    if not widths[key] then
        ruler.data = text(0, 0, 7, size, WHITE, words, weight)
        local seen = ruler:update()
        widths[key] = seen and seen.x1 and seen.x1 - seen.x0 or #words * size * 0.45
    end
    return widths[key]
end

-- items(): the rows, each {label, icon, options = {{name, what it does}}, at = the option in use, set = function(option), switch = is it on or off?}.
-- about(): what plays now, and whether that is a warning. answer(): what E does before anything else, true if there was something to do.
-- Returns a function that says whether a video is open, and one that shows a line in the corner.
-- elsewhere(): shows the menu in another place if that is possible, and says so.
return function(items, about, answer, elsewhere)
    local open, held, closes, drawn = false, false, 0, 0
    local chosen                     -- the row that is chosen, by its name: rows come and go with what the video allows
    local picked = {}                -- by row: {option, when}. It shows until that had the time to begin, then what is really in use shows again
    local waiting                    -- the row whose option has to be passed on, once no other one follows quickly
    local spots, part, moving = {}, 1, false

    local function current(list)
        for i, item in ipairs(list) do if item.label == chosen then return i end end
        return 1
    end
    local function shown(item)
        local pick = picked[item.label]
        return pick and mp.get_time() < pick.when + 2 and pick.option or item.at
    end
    -- With every picture, what moves goes a part of the rest of its way.
    local function glide(name, goal, near)
        local from = spots[name] or goal
        local to = math.abs(goal - from) < (near or 0.5) and goal or from + (goal - from) * part
        spots[name], moving = to, moving or to ~= goal
        return to
    end

    local function draw()
        local list, now = items(), mp.get_time()
        part, drawn, moving = 1 - math.exp(-22 * math.min(now - drawn, 0.05)), now, false
        fade = glide('fade', open and 1 or 0, 0.02)
        local h = HEAD + #list * ROW + FOOT
        local x, y, right = X - 20 * (1 - fade), (1080 - h) / 2, X - 20 * (1 - fade) + WIDTH - 36
        local out = {box(x, y + 8, WIDTH, h, 30, '000000', 0.5, '\\blur18'), box(x, y, WIDTH, h, 28, PANEL, 0.95)}
        local function add(what) out[#out+1] = what end
        -- The logo and what plays
        add(box(x + 28, y + 26, 52, 52, 13, 'A8283D', 1))
        add(box(x + 38, y + 37, 4, 30, 2, 'F55C7B', 1))
        add(box(x + 44, y + 37, 4, 30, 2, 'FF88B3', 1))
        add(('{\\an7\\pos(%.1f,%.1f)%s\\bord1.5\\3c&HFFEEF3&\\3a&H%02X&\\p4}m 0 0 l 168 104 l 0 208'):format(x + 52, y + 39, paint('FFEEF3', 1), math.floor(255.5 - 255 * fade)))
        local plays, warns = about()
        add(text(x + 96, y + 41, 4, 32, TEXT, 'Stremio Video', 600))
        add(text(x + 96, y + 70, 4, 23, warns and WARNING or MUTED, plays))
        -- The rows
        local at = current(list)
        add(box(x + 14, y + HEAD + glide('row', (at - 1) * ROW), WIDTH - 28, ROW - 4, 16, WHITE, 0.08))
        for i, item in ipairs(list) do
            local middle, here, option = y + HEAD + (i - 0.5) * ROW - 2, i == at, shown(item)
            add(text(x + 48, middle, 5, 29, here and BRIGHT or MUTED, item.icon, 400, 'lucide'))
            add(text(x + 76, middle, 4, 29, here and WHITE or TEXT, item.label))
            if item.switch then
                local on = glide(item.label, option - 1, 0.02)
                add(box(right - 50, middle - 14, 50, 28, 14, WHITE, 0.16))
                add(box(right - 50, middle - 14, 50, 28, 14, ACCENT, on))
                add(box(right - 46 + 22 * on, middle - 10, 20, 20, 10, WHITE, 1))
            elseif here then
                local all = 8
                for _, o in ipairs(item.options) do o.width = math.max(58, width(o[1], 26, 600) + 30) all = all + o.width end
                add(box(right - all, middle - 21, all, 42, 21, WHITE, 0.08))
                local left = right - all + 4
                local names = {}
                for n, o in ipairs(item.options) do
                    if n == option then
                        add(box(x + glide(item.label..' from', left - x), middle - 17, glide(item.label..' width', o.width), 34, 17, ACCENT, 1))
                    end
                    names[n] = text(left + o.width / 2, middle, 5, 26, n == option and WHITE or MUTED, o[1], 600)
                    left = left + o.width
                end
                for _, name in ipairs(names) do add(name) end
            else
                add(text(right, middle, 6, 27, MUTED, item.options[option][1]))
            end
        end
        -- What the chosen option does, and the keys
        local below = y + h - FOOT
        add(box(x + 30, below + 8, WIDTH - 60, 1, 0, WHITE, 0.1))
        if list[at] then add(text(x + 34, below + 22, 7, 25, TEXT, list[at].options[shown(list[at])][2])) end   -- one line: up to 80 letters
        local from = x + 34
        for _, key in ipairs({{'↑'}, {'↓', 'Choose'}, {'←'}, {'→', 'Change'}, {'E', 'Close'}}) do
            add(box(from, y + h - 47, 30, 28, 8, WHITE, 0.1))
            add(text(from + 15, y + h - 33, 5, 21, TEXT, key[1], 600))
            from = from + 36
            if key[2] then
                add(text(from + 4, y + h - 33, 4, 21, MUTED, key[2]))
                from = from + width(key[2], 21) + 30
            end
        end
        overlay.data = table.concat(out, '\n')
        overlay:update()
    end

    -- For so many seconds, also with what E does as long as it shows. Without words, it goes away.
    local note, hiding = mp.create_osd_overlay('ass-events'), nil
    note.res_y = 1080
    local function say(words, action, seconds)
        if hiding then hiding:kill() end
        if words == '' then return note:remove() end
        local size, menu = mp.get_property_native('osd-dimensions') or {}, fade
        local w = 56 + width(words, 27, 600) + (action and 62 + width(action, 23) or 0)
        local x, y = 1080 * math.max(size.w or 1920, 1) / math.max(size.h or 1080, 1) - X - w, 890   -- above the controls of Stremio
        fade = 1   -- the menu's own is another one
        local out = {box(x, y + 6, w, 62, 24, '000000', 0.5, '\\blur14'), box(x, y, w, 62, 22, PANEL, 0.95), text(x + 28, y + 31, 4, 27, TEXT, words, 600)}
        if action then
            local key = x + 28 + width(words, 27, 600) + 22
            out[4], out[5], out[6] = box(key, y + 16, 32, 30, 8, WHITE, 0.14), text(key + 16, y + 31, 5, 22, TEXT, 'E', 600), text(key + 40, y + 31, 4, 23, MUTED, action)
        end
        fade, note.data = menu, table.concat(out, '\n')
        note:update()
        hiding = mp.add_timeout(seconds, function() note:remove() end)
    end

    local ticker
    local function animate()
        draw()
        if moving then ticker:resume() return end
        ticker:stop()
        if not open then overlay:remove() end
    end
    ticker = mp.add_periodic_timer(1 / 60, animate)
    ticker:stop()

    -- An option that takes a moment to begin, such as another upscaler, is only passed on when the arrows rest.
    local function pass_on()
        local label = waiting
        waiting = nil
        for _, item in ipairs(label and items() or {}) do
            if item.label == label then item.set(picked[label].option) end
        end
    end

    local function close(at_once)
        if open then
            open = false
            for id in ipairs(KEYS) do windows.UnregisterHotKey(nil, id) end
            pass_on()
            animate()
        end
        if at_once then
            ticker:stop()
            overlay:remove()
            spots.fade = 0
        end
    end

    local function press(key)
        local list = items()
        local i = current(list)
        local item = list[i]
        if key == 'close' or not item then return close() end
        if key == 'up' or key == 'down' then
            pass_on()
            item = list[(i + (key == 'up' and -2 or 0)) % #list + 1]
        else
            local now, last = shown(item), #item.options
            local option = key == 'left' and math.max(1, now - 1) or key == 'right' and math.min(last, now + 1) or now % last + 1
            if option ~= now then
                picked[item.label], waiting = {option = option, when = mp.get_time()}, item.label
                if item.switch then pass_on() end
            end
        end
        chosen, closes = item.label, mp.get_time() + 10
        animate()
    end

    local function show()
        if #items() == 0 then return end
        open, closes, picked, drawn, spots = true, mp.get_time() + 10, {}, mp.get_time(), {fade = spots.fade or 0}
        -- Stremio would change the volume, seek, pause or leave fullscreen with these. While they are taken, it does not see them.
        for id, key in ipairs(KEYS) do windows.RegisterHotKey(nil, id, NO_REPEAT, key[1]) end
        animate()
    end

    local function down(key) return windows.GetAsyncKeyState(key) < 0 end
    local timer = mp.add_periodic_timer(0.03, function()
        process[0] = 0
        windows.GetWindowThreadProcessId(windows.GetForegroundWindow(), process)
        if process[0] ~= kernel.GetCurrentProcessId() then
            held = true   -- an E that is still down from typing elsewhere does not count
            return close()
        end
        local pressed = down(E)
        if pressed and not held then
            local combined = false
            for _, key in ipairs(MODIFIERS) do combined = combined or down(key) end
            if open then close() elseif not combined and not answer() and not (elsewhere and elsewhere()) then show() end
        end
        held = pressed
        while open and windows.PeekMessageA(message, nil, HOTKEY, HOTKEY, 1) ~= 0 do
            local key = KEYS[tonumber(message.id)]
            if key then press(key[2]) end
        end
        if waiting and mp.get_time() > picked[waiting].when + 0.4 then pass_on() end
        if open and mp.get_time() > closes then close() end
        if open and mp.get_time() > drawn + 0.3 then animate() end   -- what was changed can take a moment
    end)
    timer:stop()

    -- Only asks for keys while a video is open.
    return function(playing)
        if playing then timer:resume() else timer:stop() close(true) say('') end
    end, say
end
