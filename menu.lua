-- The menu on top of the video, for video.lua. E opens it, the arrows and Enter use it.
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
local KEYS = {{0x26, 'up'}, {0x28, 'down'}, {0x0D, 'change'}, {0x25, 'change'}, {0x27, 'change'}, {0x1B, 'close'}}

local overlay = mp.create_osd_overlay('ass-events')
overlay.res_y = 1080
local open, held, chosen, closes, drawn = false, false, nil, 0, 0

local function text(x, y, align, size, color, words)
    return ('{\\an%d\\pos(%d,%d)\\bord0\\shad0\\fnSegoe UI\\fs%d\\1c&H%s&}%s'):format(align, x, y, size, color, words)
end
-- Colours are written BBGGRR, and FF is see-through.
local function box(x, y, w, h, r, color, alpha)
    local k = r * 0.45
    local path = ('m %d 0 l %d 0 b %d 0 %d %d %d %d l %d %d b %d %d %d %d %d %d l %d %d b %d %d 0 %d 0 %d l 0 %d b 0 %d %d 0 %d 0'):format(
        r, w - r, w - k, w, k, w, r, w, h - r, w, h - k, w - k, h, w - r, h, r, h, k, h, h - k, h - r, r, k, k, r)
    return ('{\\an7\\pos(%d,%d)\\bord0\\shad0\\1c&H%s&\\1a&H%s&\\p1}%s'):format(x, y, color, alpha, path)
end

return function(items)
    -- The row that is chosen, by its name: rows come and go with what the video allows.
    local function current(list)
        for i, item in ipairs(list) do if item.label == chosen then return i end end
        return 1
    end

    local function draw()
        local list, row, w = items(), 62, 600
        local h = 150 + #list * row
        local x, y = 70, math.floor((1080 - h) / 2)
        local out = {box(x, y, w, h, 26, '2C1417', '14'), text(x + 34, y + 44, 4, 30, 'F3EDEE', '{\\b1}Stremio Video')}
        local at = current(list)
        for i, item in ipairs(list) do
            local top = y + 78 + (i - 1) * row
            if i == at then out[#out+1] = box(x + 14, top, w - 28, row - 4, 18, 'F24E6F', '00') end
            out[#out+1] = text(x + 34, top + row / 2 - 2, 4, 32, 'F3EDEE', item.label)
            out[#out+1] = text(x + w - 34, top + row / 2 - 2, 6, 32, i == at and 'FFFFFF' or 'B8A2A6', item.value)
        end
        out[#out+1] = text(x + 34, y + h - 34, 4, 24, 'B8A2A6', '↑ ↓  choose      Enter  change      E  close')
        overlay.data, drawn = table.concat(out, '\n'), mp.get_time()
        overlay:update()
    end

    local function close()
        if not open then return end
        open = false
        for id in ipairs(KEYS) do windows.UnregisterHotKey(nil, id) end
        overlay:remove()
    end

    local function press(key)
        local list = items()
        local at = current(list)
        if key == 'close' or #list == 0 then return close() end
        if key == 'change' then list[at].act() else at = (at + (key == 'up' and -2 or 0)) % #list + 1 end
        chosen, closes = list[at].label, mp.get_time() + 8
        draw()
    end

    local function show()
        if #items() == 0 then return end
        open, closes = true, mp.get_time() + 8
        -- Stremio would change the volume, seek, pause or leave fullscreen with these. While they are taken, it does not see them.
        for id, key in ipairs(KEYS) do windows.RegisterHotKey(nil, id, NO_REPEAT, key[1]) end
        draw()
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
            if open then close() elseif not combined then show() end
        end
        held = pressed
        while open and windows.PeekMessageA(message, nil, HOTKEY, HOTKEY, 1) ~= 0 do
            local key = KEYS[tonumber(message.id)]
            if key then press(key[2]) end
        end
        if open and mp.get_time() > closes then close() end
        if open and mp.get_time() > drawn + 0.3 then draw() end   -- what was changed can take a moment
    end)
    timer:stop()

    -- Only asks for keys while a video is open.
    return function(playing)
        if playing then timer:resume() else timer:stop() close() end
    end
end
