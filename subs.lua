-- How subtitles look and where they stand, as far as the user changed that. Stremio itself only has size, height, colours and bold. With Stremio's page, they can be moved with
-- the mouse, see page-look.js. In our build that page also keeps Stremio's own size and place back and says them here instead (page.js), so that only this sets them.
local mp = require 'mp'
local UNIT = 0.0066                                -- what Stremio makes of 1 % of size
local LATIN = {en = 'English', da = 'Danish', de = 'German', es = 'Spanish', fr = 'French', it = 'Italian', ja = 'Japanese', ko = 'Korean', nl = 'Dutch', no = 'Norwegian', pl = 'Polish', pt = 'Portuguese', sv = 'Swedish', fi = 'Finnish',
    zh = 'Chinese', ar = 'Arabic', ru = 'Russian', tr = 'Turkish', hi = 'Hindi'}
local SHORT = {eng = 'en', dan = 'da', ger = 'de', deu = 'de', spa = 'es', fre = 'fr', fra = 'fr', ita = 'it', jpn = 'ja', kor = 'ko', dut = 'nl', nld = 'nl', nor = 'no', nob = 'no', pol = 'pl', por = 'pt', swe = 'sv', fin = 'fi', chi = 'zh', zho = 'zh',
    ara = 'ar', rus = 'ru', tur = 'tr', hin = 'hi', nb = 'no', jp = 'ja'}
local IMAGES = {hdmv_pgs_subtitle = true, dvd_subtitle = true, dvb_subtitle = true}
local STYLED = {ass = true, ssa = true}
-- What Stremio has settings for as well: one truth, kept the same on both sides. ass is its "Style ASS subtitles".
local SHARED = {'size', 'y', 'color', 'edge', 'bold', 'ass'}
-- As Stremio keeps it: whole numbers, and a place inside the picture
local function theirs_way(field, v)
    if type(v) == 'number' then v = math.floor(v + 0.5) return field == 'y' and math.max(0, math.min(100, v)) or v end
    if type(v) == 'string' then return v:upper() end
    return v
end

-- settings(): what settings.json says. store(edit): changes that.
return function(dir, settings, store)
    local it, before, given, now = {}, {}, {}, {}  -- of each property: what it was without this, what this asked for, and what the player made of that
    local opened = false
    local ours = false                             -- our page is there: then size and place are set from here
    local place, scale, bar, dragged               -- what Stremio says for place and size, the place that clears its bar while that shows, and where the mouse holds them
    local heard = false                            -- the page has said what Stremio's settings are
    mp.set_property('sub-fonts-dir', dir..'fonts')

    local function language(t) local l = (t.lang or ''):lower():match('^%a+') or '' return SHORT[l] or l end

    -- The user's choices as the player's properties
    local function wanted()
        local s, p = settings().subs or {}, {}
        local function put(name, value) p[name] = type(value) == 'boolean' and (value and 'yes' or 'no') or tostring(value) end
        if ours then
            if s.size then put('sub-scale', s.size * UNIT) elseif scale then put('sub-scale', scale) end
            local y = dragged or s.y and math.min(s.y, bar or s.y) or place   -- the user's place, out of the way of the bar for as long as that is there
            if y then put('sub-pos', y) end
        end
        if s.x then put('sub-align-x', s.x) put('sub-margin-x', s.x == 'center' and 19 or 70) end
        if s.font then put('sub-font', s.font) end
        if s.bold ~= nil then put('sub-bold', s.bold) end
        if s.italic ~= nil then put('sub-italic', s.italic) end
        if s.color then put('sub-color', '#FF'..s.color:sub(2)) end
        if s.edge then put('sub-outline-color', '#FF'..s.edge:sub(2)) end
        if s.outline then put('sub-outline-size', s.outline) end
        if s.spacing then put('sub-spacing', s.spacing) end
        if s.box and s.box > 0 then
            put('sub-border-style', 'background-box')
            put('sub-back-color', ('#%02X000000'):format(s.box * 2.55))
            put('sub-shadow-offset', 5)
        elseif s.shadow then
            put('sub-border-style', 'outline-and-shadow')
            put('sub-back-color', s.shadow > 0 and '#B0000000' or '#00000000')
            put('sub-shadow-offset', s.shadow)
            put('sub-blur', s.shadow > 0 and 0.6 or 0)
        elseif s.box then put('sub-border-style', 'outline-and-shadow') put('sub-back-color', '#00000000') end
        if s.hdr then put('sub-hdr-peak', s.hdr) put('image-subs-hdr-peak', s.hdr) end
        if s.sounds == false then put('sub-filter-sdh', true) end
        if STYLED[mp.get_property('current-tracks/sub/codec') or ''] then   -- Stremio sets this when a video begins, here is for a change while it plays
            local as_made = s.ass
            if as_made == nil then as_made = (before['sub-ass-override'] or mp.get_property('sub-ass-override')) == 'no' end
            -- With "no", not even size and place would work.
            local chosen = false
            for _, field in ipairs({'font', 'color', 'edge', 'outline', 'shadow', 'box', 'bold', 'italic', 'spacing', 'size', 'x'}) do chosen = chosen or s[field] ~= nil end
            if as_made and (s.size or s.y) then put('sub-ass-override', 'scale')
            elseif not as_made and chosen then put('sub-ass-override', 'force')   -- "strip", which Stremio uses, would put signs among what is spoken
            elseif s.ass ~= nil then put('sub-ass-override', s.ass and 'no' or 'strip') end
        end
        return p
    end

    -- A text track with all that is said in that language, other than the one that shows
    local function text_track(lang)
        local sid = mp.get_property_number('sid')
        for _, t in ipairs(mp.get_property_native('track-list') or {}) do
            if t.type == 'sub' and t.id ~= sid and language(t) == lang and not t.forced and not IMAGES[t.codec] and not (t.title or ''):lower():find('sign') then return t.id end
        end
    end

    -- Another language below or above the first one
    local function second()
        local s = (settings().subs or {}).second
        local id = s and text_track(s) or 'no'
        if tostring(mp.get_property('secondary-sid', 'no')) ~= tostring(id) then mp.set_property('secondary-sid', tostring(id)) end
    end

    function it.apply()
        local want = wanted()
        for name, was in pairs(before) do
            if want[name] == nil then
                before[name], given[name], now[name] = nil, nil, nil
                mp.set_property(name, was)
            end
        end
        for name, value in pairs(want) do
            if before[name] == nil then before[name] = mp.get_property(name) or '' end
            if given[name] ~= value or mp.get_property(name) ~= now[name] then
                given[name] = value
                mp.set_property(name, value)
                now[name] = mp.get_property(name)
            end
        end
        second()
    end

    -- Stremio sets some of its own when a video begins and for styled subtitles: what was chosen here comes back.
    for _, name in ipairs({'sub-color', 'sub-back-color', 'sub-outline-color', 'sub-bold', 'sub-ass-override'}) do
        mp.observe_property(name, 'string', function(_, value)
            if before[name] == nil or value == now[name] or value == nil then return end
            before[name] = value
            it.apply()
        end)
    end
    mp.observe_property('track-list', 'native', function() if opened then second() end end)
    mp.observe_property('current-tracks/sub', 'native', function() if opened then it.apply() end end)
    mp.register_event('file-loaded', function() opened = true it.apply() end)
    mp.register_event('end-file', function() opened, bar, dragged = false, nil, nil end)

    -- What our page says instead of Stremio telling the player. pos, scale: Stremio's values. bar: the place just above its bar, nil while that is hidden.
    -- chose: the user has just set this in Stremio's own subtitle menu. Nothing else is taken for a choice.
    function it.stremio(m)
        ours = true
        local pos, size = tonumber(m.pos), tonumber(m.scale)
        if pos then place, bar = pos, tonumber(m.bar) end
        if size then scale = size end
        if m.chose == true and (size or pos and pos ~= bar) then
            store(function(s)
                s.subs = s.subs or {}
                if size then s.subs.size = math.floor(size / UNIT + 0.5) end
                if pos and pos ~= bar then s.subs.y = pos end
            end)
        end
        it.apply()
    end

    -- What Stremio's settings say, from the page: {size, y, color, edge, bold, ass, surround, audio, second}. What was changed there since the last time wins.
    -- At the very first time, what was chosen here stays, and is written into Stremio's (see push).
    function it.theirs(m)
        local new = {}
        for _, f in ipairs(SHARED) do new[f] = theirs_way(f, m[f]) end
        new.surround, new.audio, new.second = m.surround, m.audio, m.second
        heard = true
        local x = settings()
        local old, s = x.stremio, x.subs or {}
        local differs = not old or s.keep ~= nil
        for k, v in pairs(new) do differs = differs or old[k] ~= v end
        for k in pairs(old or {}) do differs = differs or new[k] == nil and old[k] ~= nil end
        if not differs then return end
        store(function(x)
            local old, s = x.stremio, x.subs or {}
            if s.keep ~= nil then s.ass, s.keep = s.keep, nil end   -- the switch "Keep the look of styled subtitles" was that of Stremio, the other way round
            for _, f in ipairs(SHARED) do
                if old and new[f] ~= nil and old[f] ~= nil and new[f] ~= old[f] then
                    s[f] = new[f]
                    if x.before then x.before[f] = nil end
                end
            end
            -- Headphone surround was chosen here before Stremio's own "Surround sound" had a say in it.
            if not old and x.surround == true and new.surround == false then x.turn_surround_on = true end
            x.subs, x.stremio = next(s) and s or nil, new
        end)
        it.apply()
    end
    -- What Stremio's settings have to be changed to, so that both say the same. Nil if nothing.
    function it.push()
        local x = settings()
        if not heard or not x.stremio then return end
        local out, s = {}, x.subs or {}
        for _, f in ipairs(SHARED) do
            local ours, before = theirs_way(f, s[f]), (x.before or {})[f]
            if ours ~= nil then
                if ours ~= x.stremio[f] then out[f] = ours end
            elseif before ~= nil then out[f] = before end   -- given up here: Stremio gets its own back
        end
        if x.turn_surround_on then out.surround = true end
        if not next(out) then return end
        store(function(x)
            x.before, x.turn_surround_on = x.before or {}, nil
            for f, v in pairs(out) do
                if (x.subs or {})[f] == nil then x.before[f] = nil elseif x.before[f] == nil then x.before[f] = x.stremio[f] end
                x.stremio[f] = v   -- so that it is not taken for a change made there, when it comes back
            end
        end)
        return out
    end
    -- What shows for one of them: the choice made here, or else what Stremio has
    function it.get(field)
        local v = (settings().subs or {})[field]
        if v == nil then v = (settings().stremio or {})[field] end
        return v
    end

    -- With the mouse: at once while it moves, and into the settings when it is let go
    function it.move(y, x, done)
        y = y and math.max(0, math.min(150, math.floor(y * 10 + 0.5) / 10))
        if done then
            dragged = nil
            store(function(s) s.subs = s.subs or {} s.subs.y, s.subs.x = y or s.subs.y, x or s.subs.x end)
            return it.apply()
        end
        if y then
            dragged = y
            if before['sub-pos'] == nil then before['sub-pos'] = mp.get_property('sub-pos') end
            now['sub-pos'] = tostring(y)
            mp.set_property('sub-pos', tostring(y))
            now['sub-pos'] = mp.get_property('sub-pos')
        end
    end
    -- In % as Stremio counts. Between two videos the player is back at its own, so then it is that of the last one.
    local size = 100
    function it.size()
        if opened then size = math.floor(mp.get_property_number('sub-scale', size * UNIT) / UNIT + 0.5) end
        return (settings().subs or {}).size or size
    end
    function it.y() return (settings().subs or {}).y or place or (settings().stremio or {}).y or 100 end
    -- For subtitles that are pictures, which only take size, place and brightness: {text = the track with the same language in text, if there is one}
    function it.picture()
        local t = opened and mp.get_property_native('current-tracks/sub')
        if not t or not IMAGES[t.codec] then return nil end
        return {text = language(t) ~= '' and text_track(language(t)) or nil}
    end
    -- What shows right now, for the page to know where it is
    function it.shows()
        local t = mp.get_property_native('current-tracks/sub')
        if not opened or not t or mp.get_property('sub-visibility', 'yes') == 'no' then return nil end
        return {text = mp.get_property('sub-text', ''), image = IMAGES[t.codec] or nil, y = mp.get_property_number('sub-pos', 100), x = mp.get_property('sub-align-x', 'center'), size = mp.get_property_number('sub-font-size', 38) * mp.get_property_number('sub-scale', 1),
            font = mp.get_property('sub-font', 'sans-serif'), bold = mp.get_property_native('sub-bold') or nil}
    end
    -- The languages that a second line could have in this video: {{'English', 'en'}}
    function it.languages()
        local list, seen = {}, {}
        for _, t in ipairs(opened and mp.get_property_native('track-list') or {}) do
            local l = t.type == 'sub' and not IMAGES[t.codec] and language(t) or ''
            if l ~= '' and not seen[l] and LATIN[l] then seen[l] = true list[#list+1] = {LATIN[l], l} end
        end
        local usual = (settings().stremio or {}).second   -- Stremio's secondary language comes first
        usual = usual and (SHORT[usual] or usual)
        table.sort(list, function(a, b) if (a[2] == usual) ~= (b[2] == usual) then return a[2] == usual end return a[1] < b[1] end)
        return list
    end
    return it
end
