-- The part of Stremio Video that lives in Stremio's own page, for our build of Stremio: page.js draws what is said here, and asks back. The player passes only the last value
-- of a property on when there are several at once. So the page repeats its last messages, and what goes to the page carries each part that changed for 2 more seconds.
local mp, utils = require 'mp', require 'mp.utils'
local ASK, TELL = 'user-data/stremio-video/ask', 'user-data/stremio-video/tell'

local PRESETS = {{'anime1080', 'Anime 1080p'}, {'anime4k', 'Anime 4K'}, {'live1080', 'Live action 1080p'}, {'live4k', 'Live action 4K'}, {'sd', 'DVD quality'}}

-- app: what video.lua gives, see there.
return function(app)
    local sent, changed, count, last, session, here = {}, {}, 0, 0, nil, false   -- each part for the page as text, and when it last changed
    local open = {}                  -- which parts show in the page: menu, stats, settings
    local finding                    -- while the page looks for another version: what to do with it
    local tried, loading = {}, nil   -- the links that did not work for this video, and the timer of the one that is being opened

    -- The player passes a value on within milliseconds, so 2 seconds are plenty for the next one to still carry what was passed over.
    local function send()
        count = count + 1
        if not here then return end
        local now, list = mp.get_time(), {'"n":'..count}
        for key, at in pairs(changed) do
            if now < at + 2 then list[#list+1] = ('"%s":%s'):format(key, sent[key]) else changed[key] = nil end
        end
        mp.set_property(TELL, '{'..table.concat(list, ',')..'}')
    end
    local function tell(key, value)   -- only what changed is sent
        local text = value == nil and 'null' or utils.format_json(value)
        if text == sent[key] then return end
        sent[key], changed[key] = text, mp.get_time()
        send()
    end
    local extras = dofile(app.dir..'extras.lua')(app.dir, app.root, tell, app)
    local together = utils.file_info(app.dir..'together.lua') and dofile(app.dir..'together.lua')(app, tell)

    -- ---------------------------------------------------------------- what the page needs to know all the time: the switches for its own part, and what is on the list for later
    local can = {}                   -- what the page says that Stremio can do
    local listed, lists = nil, 0
    local fillers = {}               -- the shows that were looked up already
    local ratings_db, ratings_wait, ratings_mtime, ratings_buf, ratings_n = app.dir..'extra/discover/episodes.db', {}, nil, {}, 0
    local function in_words(how)
        local list = {}
        if how.upscaler and how.upscaler ~= 'none' then list[1] = 'sharpened to 4K' end
        if how.motion and how.motion ~= '1' then list[#list+1] = 'smooth motion' end
        if how.noise and how.noise ~= '0' then list[#list+1] = 'less noise' end
        return table.concat(list, ', ')
    end
    local pushes = 0
    local function share()
        local push = app.subs and app.subs.push()
        if push then pushes = pushes + 1 tell('push', {n = pushes, set = push}) end
        local s, list, how, follow = app.settings(), {}, {}, {}
        for kind, choice in pairs(s.later or {}) do how[kind] = in_words(choice) end
        for id in pairs(s.follow or {}) do follow[id] = true end
        local set = {find = extras.findable, who = extras.faces and s.who ~= false, one_click = s.one_click ~= false, recap = s.recap ~= false, filler = s.filler ~= false, ratings = s.ratings ~= false, notices = s.notices ~= false, later = app.extra and app.addon(), how = how, follow = follow}
        if can.downloads then set.keeps = s.keeps == true end
        set.themes = s.themes
        tell('set', set)
        for i, e in ipairs((app.extra and app.list() or {}).episodes or {}) do
            list[i] = {id = e.id, state = e.state, text = e.text, bytes = e.bytes, part = e.state == 'working' and math.floor((e.part or 0) * 100) / 100 or nil}
        end
        local text = utils.format_json(list)
        if text ~= listed then
            listed, lists = text, lists + 1
            tell('later', list)
            tell('laterN', lists)
        end
    end

    -- ---------------------------------------------------------------- what really plays
    local function number(name) return mp.get_property_number(name) end
    local function millions(bits) return bits and bits > 0 and ('%.0f Mbit/s'):format(bits / 1e6) or nil end
    local CODECS = {hevc = 'HEVC', h264 = 'AVC', av1 = 'AV1', vp9 = 'VP9', mpeg2video = 'MPEG-2', vc1 = 'VC-1', truehd = 'Dolby TrueHD', eac3 = 'Dolby Digital Plus', ac3 = 'Dolby Digital',
        dts = 'DTS', flac = 'FLAC', aac = 'AAC', opus = 'Opus', mp3 = 'MP3', pcm_s24le = 'PCM', pcm_s16le = 'PCM', pcm_bluray = 'PCM'}

    local function stats()
        local v, o, t = mp.get_property_native('video-params') or {}, mp.get_property_native('video-target-params') or {}, mp.get_property_native('current-tracks/video') or {}
        local a, s = mp.get_property_native('current-tracks/audio') or {}, app.state
        local dv = t['dolby-vision-profile']
        local range = v.colormatrix == 'dolbyvision' and 'Dolby Vision' or v['scene-max-r'] and 'HDR10+' or v.gamma == 'pq' and 'HDR10' or v.gamma == 'hlg' and 'HLG' or 'Standard'
        local fps, shown = number('container-fps') or 0, number('estimated-vf-fps') or 0
        local picture = {{'Source', ('%d × %d, %s%s'):format(v.w or 0, v.h or 0, CODECS[t.codec] or t.codec or '?', (v['hw-pixelformat'] or v.pixelformat or ''):find('p?010') and ' 10 bit' or '')}}
        picture[#picture+1] = {'Dynamic range', range..(dv and range ~= 'Dolby Vision' and (' (the file also has Dolby Vision, profile %d)'):format(dv) or '')}
        if v['max-luma'] and v['max-luma'] > 250 then
            picture[#picture+1] = {'Brightness', ('made for up to %.0f nits, your screen shows %.0f'):format(v['max-cll'] and v['max-cll'] > 0 and v['max-cll'] or v['max-luma'], o['max-luma'] or 0)}
        end
        local doing = app.doing()
        picture[#picture+1] = {'Improved by', #doing > 0 and table.concat(doing, ', ') or 'nothing, it shows as it is'}
        picture[#picture+1] = {'Pictures per second', shown > fps + 2 and ('%.3g, made into %.3g'):format(fps, shown) or ('%.5g'):format(fps)}
        local out_channels = mp.get_property('audio-out-params/channels') or ''
        local sound = {{'Source', ('%s%s, %s'):format(CODECS[a.codec] or a.codec or 'none', (a['codec-profile'] or ''):find('Atmos') and ' with Atmos' or '', a['demux-channels'] or '?')}}
        sound[#sound+1] = {'You hear', s.atmos and s.atmos:gsub('^.-→ ', 'Dolby Atmos: ') or s.surround and 'headphone surround' or out_channels}
        if a.lang then sound[#sound+1] = {'Language', a.lang} end
        if app.level and app.level.says() then sound[#sound+1] = {'Loudness', app.level.says()} end
        local ahead, speed = number('demuxer-cache-duration'), number('cache-speed')
        local stream = {{'Data', table.concat({millions(number('video-bitrate')) or '?', 'picture,', millions(number('audio-bitrate')) or '?', 'sound'}, ' ')}, {'File', ('%.1f GB'):format((number('file-size') or 0) / 1e9)}}
        stream[#stream+1] = {'Loaded ahead', ahead and ('%d:%02d minutes%s'):format(ahead / 60, ahead % 60, speed and speed > 0 and (', now %s'):format(millions(speed * 8)) or '') or '?'}
        local dropped = (number('frame-drop-count') or 0) + (number('decoder-frame-drop-count') or 0)
        stream[#stream+1] = {'Dropped pictures', ('%d%s'):format(dropped, s.eased and ' ('..s.eased..')' or '')}
        return {{'Picture', picture}, {'Sound', sound}, {'Stream', stream}}
    end

    -- ---------------------------------------------------------------- the settings, as rows that page.js can draw without knowing them
    -- row: {id, label, help, kind, value, options = {{name, value, help}}}. ids are checked again when one comes back.
    local acts = {}   -- what a row does, by its id
    local function row(id, kind, label, help, value, act, options)
        acts[id] = {act = act, options = options, kind = kind}
        return {id = id, kind = kind, label = label, help = help, value = value, options = options}
    end
    local function switch(key, label, help, usual) return row(key, 'switch', label, help, app.settings()[key] == nil and usual or app.settings()[key] == true, function(v) app.store(function(s) s[key] = v end) end) end

    -- Keeps what goes together. The last choice wins. The same as settle() in main.rs.
    local function settle(p, changed)
        if p.upscaler ~= 'artcnn' and p.upscaler ~= 'fsrcnnx' and p.upscaler ~= 'janai' then return end
        local hdr, triple = p.hdr == true and p.upscaler ~= 'janai', p.motion == 3
        if hdr and changed == 'hdr' or triple and changed == 'motion' then p.upscaler = app.rtx and 'rtx' or 'none' return end
        if hdr then p.hdr = false end
        if triple then p.motion = 2 end
    end

    local function upscalers(best)
        local list = {}
        for _, u in ipairs(app.UPSCALERS) do if (u[2] ~= 'rtx' or app.rtx) and (u[2] ~= 'janai' or best) then list[#list+1] = u end end
        return list
    end

    local function picture()
        local s = app.settings()
        local on = s.mode ~= 'off'
        local sections = {{rows = {row('mode.on', 'switch', 'Improve videos', 'Sharper and smoother while you watch. Changes show right away.', on, function(v) app.store(function(x) x.mode = v and 'auto' or 'off' end) end)}}}
        for _, name in ipairs(on and PRESETS or {}) do
            local key, p, uhd = name[1], s.presets[name[1]], name[1]:find('4k') ~= nil
            local function set(what) return function(v) app.store(function(x) x.presets[key][what] = v settle(x.presets[key], what) end) end end
            local rows = {}
            if not uhd then rows[#rows+1] = row(key..'.upscaler', 'choice', 'Sharpen to 4K', nil, p.upscaler or 'none', set('upscaler'), upscalers(app.extra and key == 'anime1080')) end
            local motions = {{'Off', 1, 'The original film look.'}, {'2x', 2, '48 pictures per second.'}, {'3x', 3, '72 pictures per second.'}}
            if uhd then motions[3] = nil end
            rows[#rows+1] = row(key..'.motion', 'choice', 'Smooth motion', nil, p.motion or 1, set('motion'), motions)
            rows[#rows+1] = row(key..'.noise', 'choice', 'Remove noise and grain', nil, p.noise or 0, set('noise'), {{'Off', 0, 'Film grain stays as it was made.'}, {'Light', 1, 'Removes fine noise and grain.'},
                {'Strong', 2, 'Removes heavy noise and grain, and a little detail with it.'}, {'Auto', 'auto', 'Looks at each video, and removes only what is there.'}})
            rows[#rows+1] = row(key..'.deband', 'switch', 'Smooth gradients', 'Removes stripes in skies and dark scenes.', p.deband == true, set('deband'))
            if app.rtx and not uhd then rows[#rows+1] = row(key..'.hdr', 'switch', 'RTX HDR', 'Turns normal video into HDR. Needs HDR on in Windows.', p.hdr == true, set('hdr')) end
            rows[#rows+1] = row(key..'.scene', 'switch', 'Scene-cut detection', 'Keeps smooth motion from blending two shots together.', p.scene == true, set('scene'))
            sections[#sections+1] = {title = name[2], fold = true, rows = rows}
        end
        local peaks = {{'As Windows says', 0, 'Right for most screens. Others say the same in each of their HDR modes: the test below finds out.'}, {'1000 nits', 1000, 'If your monitor can do that in its HDR mode, but Windows says less.'}}
        if (s.peak or 0) ~= 0 and s.peak ~= 1000 then peaks[3] = {('%d nits'):format(s.peak), s.peak, 'What you found with the test.'} end
        local hdr = {row('peak', 'choice', 'Brightest highlights', nil, s.peak or 0, function(v) app.store(function(x) x.peak = v end) end, peaks)}
        if extras.testable then hdr[2] = row('peak.test', 'button', 'Find out what your screen can do', 'Takes half a minute. Do it in the HDR mode of your screen that you use for films.', 'Test', function() extras.screen({on = true}) end) end
        sections[#sections+1] = {title = 'HDR', rows = hdr}
        return {id = 'picture', title = 'Picture', sections = sections}
    end

    local function sound()
        local s, rows = app.settings(), {}
        if app.atmos then rows[#rows+1] = switch('atmos', 'Dolby Atmos', app.state.atmos and 'Now: '..app.state.atmos or 'Film sound from around and above you. Needs Dolby Atmos for Headphones, turned on in Windows.') end
        if (s.stremio or {}).surround == false then
            rows[#rows+1] = {id = 'surround.off', kind = 'text', label = 'Headphone surround', help = 'Comes on top of "Surround sound", which is off in Stremio (Settings, Playback).'}
        else
            rows[#rows+1] = switch('surround', 'Headphone surround', 'Added to Stremio\'s "Surround sound": on headphones, 5.1 comes from around you.')
        end
        if app.level then rows[#rows+1] = switch('level', 'Same loudness everywhere', 'Voices are equally loud in every film and show, and explosions keep their punch. Rests in night mode.', true) end
        rows[#rows+1] = switch('night', 'Night mode', 'Louder speech, softer explosions.')
        local english = {switch('english', 'English audio', app.state.english and app.state.english..'.' or 'Added by itself to versions that lack it.'),
            switch('signs', 'Subtitles for signs only', 'With English audio on, if the version has them.')}
        local show = app.show()
        if s.english and show ~= '' then
            english[#english+1] = row('show.audio', 'switch', 'Not for '..show, 'Keeps this show in its original language.', ((s.shows or {})[show] or {}).audio == 'original', function(v)
                app.store(function(x)
                    x.shows = x.shows or {}
                    x.shows[show] = x.shows[show] or {}
                    x.shows[show].audio = v and 'original' or nil
                    if next(x.shows[show]) == nil then x.shows[show] = nil end
                end)
            end)
        end
        return {id = 'sound', title = 'Sound', sections = {{title = 'Everything you hear', rows = rows}, {title = 'English audio', rows = english}}}
    end

    local function playback()
        local s = app.settings()
        local rows = {switch('skip_intro', 'Skip Intro', 'Only where nobody speaks. Learns the songs of each show, and until then uses times from theintrodb.org.'),
            switch('skip_ending', 'Skip Outro', 'Works the same way. If nothing follows the song, Stremio goes on to the next episode.'),
            switch('one_click', 'Play with one click', 'An episode begins at once, in the best version of your addon. The icon next to it still shows all versions.', true),
            switch('ahead', 'Load the next episode ahead', 'In the last minutes of this one, so that it begins without a wait.', true),
            switch('next_version', 'Another version if one does not load', 'Opens the next best one by itself.', true),
            switch('protect', 'Stutter protection', 'Eases the picture settings when your graphics card cannot keep up.'),
            switch('recap', 'Last time', 'Reminds you of the previous episode when you come back to a show after two weeks.', true),
            switch('filler', 'Mark filler episodes', 'Shows which episodes of an anime are not from its manga. From animefillerlist.com.', true),
            switch('ratings', 'IMDb ratings on episodes', 'Shows the IMDb rating next to each episode and sequel. From IMDb.', true),
            switch('previews', 'Pictures on the timeline', 'Shows the scene under the mouse. Made in the background, over a second connection.', true)}
        if extras.faces then rows[#rows+1] = switch('who', 'Actors when you pause', 'Shows who is on the screen and whom they play. Only on this PC, and only people from the cast. X does it at any time.', true) end
        if s.mode ~= 'off' then
            local help = 'Decides which picture settings a video gets. Auto recognises anime and cartoons by their genre.'
            rows[#rows+1] = row('mode', 'choice', 'Type of video', nil, s.mode, function(v) app.store(function(x) x.mode = v end) end, {{'Auto', 'auto', help}, {'Anime', 'anime', help}, {'Live action', 'live', help}})
        end
        return {id = 'playback', title = 'Playback', sections = {{rows = rows}}}
    end

    -- Whole looks to begin with
    local LOOKS = {
        {'Stremio', nil, 'As chosen in Stremio\'s own settings.'},
        {'Clean', {size = 110, font = 'Plus Jakarta Sans', bold = false, color = '#FFFFFF', edge = '#000000', outline = 0.9, shadow = 2, box = 0}, 'White with a soft shadow.'},
        {'Cinema', {size = 100, font = 'Arial', bold = false, color = '#F2F2F2', edge = '#000000', outline = 1.65, shadow = 0, box = 0, y = 103}, 'Small, low and quiet.'},
        {'Classic', {size = 115, font = 'Arial', bold = true, color = '#FFE45C', edge = '#000000', outline = 2.2, shadow = 1.5, box = 0}, 'Yellow, easy to see on everything.'},
        {'Box', {size = 105, font = 'Segoe UI', bold = false, color = '#FFFFFF', edge = '#000000', outline = 0, shadow = 0, box = 65}, 'On a dark box, the easiest to read.'},
    }
    local function subtitles()
        local s = app.settings().subs or {}
        local function set(field) return function(v) app.store(function(x) x.subs = x.subs or {} x.subs[field] = v end) end end
        local at = 1
        for i, look in ipairs(LOOKS) do
            local same = look[2] ~= nil
            for field, v in pairs(look[2] or {}) do same = same and (field == 'y' or s[field] == v) end
            if same then at = i end
        end
        local names = {}
        for i, look in ipairs(LOOKS) do names[i] = {look[1], i, look[3]} end
        if at == 1 and next(s) then names[#names+1] = {'Your own', 0, 'What you chose below.'} at = 0 end
        local rows = {row('subs.look', 'choice', 'Look', nil, at, function(i)
            app.store(function(x)
                local look, old = LOOKS[i], x.subs or {}
                if not look then return end
                if not look[2] then x.subs = nil return end
                x.subs = {y = old.y, x = old.x, hdr = old.hdr, second = old.second, sounds = old.sounds, ass = old.ass}   -- that has nothing to do with the look
                for field, v in pairs(look[2]) do x.subs[field] = v end
            end)
        end, names)}
        local place = {row('subs.size', 'step', 'Size', nil, app.subs.get('size') or app.subs.size(), set('size'), {min = 50, max = 300, step = 5, unit = ' %'}),
            row('subs.y', 'step', 'Height', 'Or drag them with the mouse while a video plays.', app.subs.y(), set('y'), {min = 0, max = 110, step = 1, unit = ''}),
            row('subs.x', 'choice', 'Side', nil, s.x or 'center', set('x'), {{'Left', 'left', ''}, {'Middle', 'center', ''}, {'Right', 'right', ''}})}
        local letters = {row('subs.font', 'choice', 'Font', nil, s.font or 'Arial', set('font'), {{'Arial', 'Arial', ''}, {'Jakarta', 'Plus Jakarta Sans', ''}, {'Segoe', 'Segoe UI', ''}, {'Verdana', 'Verdana', ''}, {'Trebuchet', 'Trebuchet MS', ''},
                {'Bahnschrift', 'Bahnschrift', ''}, {'Georgia', 'Georgia', ''}, {'Comic Sans', 'Comic Sans MS', ''}}),
            row('subs.bold', 'switch', 'Bold', nil, app.subs.get('bold') == true, set('bold')), row('subs.italic', 'switch', 'Slanted', nil, s.italic == true, set('italic')),
            row('subs.spacing', 'choice', 'Space between letters', nil, s.spacing or 0, set('spacing'), {{'Normal', 0, ''}, {'Wide', 1, ''}, {'Wider', 2, ''}}),
            row('subs.color', 'colour', 'Colour', nil, app.subs.get('color') or '#FFFFFF', set('color'), {'#FFFFFF', '#F2F2F2', '#FFE45C', '#9BE8FF', '#B6F5B0', '#FFC2DD'}),
            row('subs.edge', 'colour', 'Colour of the edge', nil, app.subs.get('edge') or '#000000', set('edge'), {'#000000', '#1B2440', '#4A1030', '#FFFFFF'}),
            row('subs.outline', 'choice', 'Edge', nil, s.outline or 1.65, set('outline'), {{'Off', 0, ''}, {'Thin', 0.9, ''}, {'Normal', 1.65, ''}, {'Thick', 3, ''}}),
            row('subs.shadow', 'choice', 'Shadow', nil, s.shadow or 0, set('shadow'), {{'Off', 0, ''}, {'Soft', 2, ''}, {'Strong', 3.5, ''}}),
            row('subs.box', 'choice', 'Box behind them', nil, s.box or 0, set('box'), {{'Off', 0, ''}, {'Light', 40, ''}, {'Dark', 65, ''}, {'Black', 100, ''}})}
        local more = {row('subs.hdr', 'choice', 'Brightness in HDR', 'White subtitles can be glaring in HDR films. 203 nits is normal white.', s.hdr or 203, set('hdr'), {{'203', 203, ''}, {'150', 150, ''}, {'100', 100, ''}, {'70', 70, ''}}),
            row('subs.sounds', 'switch', 'Hide sounds and names', 'Leaves out things like [door creaks] and MAN:, which are meant for the deaf.', s.sounds == false, function(v) app.store(function(x) x.subs = x.subs or {} x.subs.sounds = not v and nil or false end) end),
            row('subs.ass', 'switch', 'Style ASS subtitles', 'Keeps the look that anime often bring. Off: they look like all others.', app.subs.get('ass') == true, set('ass'))}
        local second = {{'Off', 'no', ''}}
        for _, l in ipairs(app.subs.languages()) do second[#second+1] = {l[1], l[2], ''} end
        if s.second and #second == 1 then second[2] = {'On', s.second, 'If the video has it.'} end
        if #second > 1 then more[#more+1] = row('subs.second', 'choice', 'Two languages at once', 'The second one shows above the first, for learning a language.', s.second or 'no', function(v) app.store(function(x) x.subs = x.subs or {} x.subs.second = v ~= 'no' and v or nil end) end, second) end
        local picture = app.subs.picture()
        if picture then   -- more[1] is the brightness
            local first = {{id = 'subs.picture', kind = 'text', label = 'These subtitles are pictures from the disc, so only their size, place and brightness can change.'}}
            if picture.text then first[2] = row('subs.text', 'button', 'There are text ones in this language too', nil, 'Use the text ones', function() mp.set_property('sid', tostring(picture.text)) end) end
            return {id = 'subs', title = 'Subtitles', sections = {{rows = first}, {rows = {place[1], place[2], more[1]}}}}
        end
        return {id = 'subs', title = 'Subtitles', look = {size = app.subs.get('size') or app.subs.size(), font = s.font or 'Arial', bold = app.subs.get('bold') == true, italic = s.italic == true, spacing = s.spacing or 0, color = app.subs.get('color') or '#FFFFFF', edge = app.subs.get('edge') or '#000000', outline = s.outline or 1.65, shadow = s.shadow or 0, box = s.box or 0,
            x = s.x or 'center', y = app.subs.y()}, sections = {{rows = rows}, {title = 'Place', rows = place}, {title = 'Letters', rows = letters}, {title = 'More', rows = more}}}
    end

    local kind, many, from_here = 'drawn', 1, nil   -- what was chosen on the page for later
    local function later()
        local s, list, playing = app.settings(), app.list() or {}, app.state.playing or nil
        local title = playing and playing.title or ''
        if title ~= '' then kind = playing.drawn == false and 'live' or 'drawn' end
        local how, rows = (s.later or {})[kind] or {}, {}
        local episode = title:find('%(%d+x%d+%)$') ~= nil
        if title == '' then
            rows[#rows+1] = row('later.kind', 'choice', 'Choices for', nil, kind, function(v) kind = v end, {{'Anime', 'drawn', ''}, {'Live action', 'live', ''}})
        elseif episode then
            local here_ = from_here == nil and not playing.begun or from_here == true
            rows[#rows+1] = row('later.from', 'choice', 'Start with', nil, here_, function(v) from_here = v end, {{'This episode', true, title}, {'The next one', false, title}})
            rows[#rows+1] = row('later.many', 'choice', 'How many episodes', nil, many, function(v) many = v end, {{'1', 1, ''}, {'3', 3, ''}, {'6', 6, ''}, {'12', 12, ''}, {'24', 24, ''}})
        end
        local function set(what) return function(v) app.store(function(x) x.later[kind][what] = v end) end end
        local ups, motions, noises = {}, {{'Off', '1', 'The original film look.'}, {'2x', '2', '48 pictures per second. (RIFE)'}, {'3x', '3', '72 pictures per second. (RIFE)'}},
            {{'Off', '0', 'Film grain stays as it was made.'}, {'Light', '1', 'Removes fine noise and grain. (NL4D)'}, {'Strong', '2', 'Removes heavy noise and grain, and a little detail with it. (NL4D)'},
            {'Auto', 'auto', 'Looks at each episode, and removes only what is there.'}}
        for _, u in ipairs(upscalers(false)) do ups[#ups+1] = u end
        if kind == 'drawn' then
            ups[#ups+1] = {'Sharp', 'sharp', 'The crispest lines, a bit harder than they were drawn. (AnimeJaNai Sharp)'}
            ups[#ups+1] = {'Best', 'janai', 'Clean and sharp lines, true to the drawing. (AnimeJaNai)'}
            motions[#motions+1] = {'Best', 'best', '48 pictures per second, with the most natural ones in between. Takes about an hour. (GMFSS)'}
            noises[#noises+1] = {'Extreme', 'best', 'Only for old videos full of noise. Takes over an hour. (SCUNet)'}
        else
            ups[#ups+1] = {'Sharp', 'sharp', 'Crisper detail than Natural, but less true to the original. (Live Action SPAN)'}
        end
        rows[#rows+1] = row('later.upscaler', 'choice', 'Sharpen to 4K', nil, how.upscaler, set('upscaler'), ups)
        rows[#rows+1] = row('later.motion', 'choice', 'Smooth motion', nil, how.motion, set('motion'), motions)
        rows[#rows+1] = row('later.noise', 'choice', 'Remove noise and grain', nil, how.noise, set('noise'), noises)
        local obstacle = title == '' and 'Open an episode or a film in Stremio to prepare it.' or (playing.duration or 0) == 0 and 'One moment, it is still opening.'
        rows[#rows+1] = row('later.add', 'button', episode and many > 1 and ('Prepare %d episodes'):format(many) or 'Prepare', obstacle or 'Made from the best version there is. Goes on after a restart of the PC, and waits while you play a game.', not obstacle and 'Prepare' or nil, function()
            if obstacle then return end
            local arguments = {'add', title, tostring(playing.duration), tostring(playing.bytes), tostring(episode and many or 1), how.upscaler, how.motion, how.noise}
            if not episode or from_here == true or from_here == nil and not playing.begun then arguments[#arguments+1] = 'this' end
            app.prepare(arguments)
        end)
        local sections, made, to_go = {{title = title ~= '' and title or nil, rows = rows}}, {}, 0
        for _, e in ipairs(list.episodes or {}) do
            if e.state == 'waiting' or e.state == 'working' then to_go = to_go + 1 end
            local name = e.season and ('%s S%d E%d %s'):format(e.show or '', e.season, e.episode or 0, e.called or '') or e.show or ''
            local what = e.state == 'ready' and ('%s · %.1f GB'):format(e.watched and 'Watched' or 'Ready', (e.size or 0) / 1e9) or e.state == 'failed' and 'Not prepared: '..(e.text or '') or e.text or ''
            if e.state == 'working' and (e.part or 0) > 0 then what = ('%s · %d%%'):format(what, e.part * 100) end
            local r = row('later.remove.'..(e.name or ''), 'button', name, what, 'Remove', function() app.prepare({'remove', e.name}) end)
            r.part = e.state == 'working' and e.part or nil
            made[#made+1] = r
        end
        if list.problem then table.insert(made, 1, {id = 'later.problem', kind = 'text', label = 'That did not work', help = list.problem..'.'}) end
        if to_go > 0 then table.insert(made, 1, row('later.pause', 'button', ('%d to go'):format(to_go), list.paused and 'Nothing is being made now.' or 'You can close Stremio.', list.paused and 'Go on' or 'Pause', function() app.prepare({list.paused and 'go' or 'pause'}) end)) end
        if #made > 0 then sections[#sections+1] = {title = 'On the list', rows = made} end
        local always = {switch('early', 'Next episode early', 'Starts on it while you watch, with your choices and what is left of the graphics card.')}
        if s.early then always[2] = switch('away', 'More while you are away', 'Prepares the two after that as well, once nobody has used the PC for 5 minutes.') end
        if can.downloads then
            always[#always+1] = switch('stored', 'Improve Stremio\'s downloads', 'What you save with Stremio\'s own download button is improved as well, if it is in 1080p or less.', true)
            always[#always+1] = switch('keeps', 'Keep the videos on this PC too', 'Watch later then uses Stremio\'s downloads, so they play without the internet. Takes more room on the disk.')
        end
        local last = 'The last ones you watched stay, about 1 GB each. Older ones are deleted.'
        always[#always+1] = row('keep', 'choice', 'Keep watched episodes', nil, s.keep or 0, function(v) app.store(function(x) x.keep = v end) app.prepare({'watched'}) end,
            {{'None', 0, 'Deleted as soon as you have watched them.'}, {'1', 1, last}, {'3', 3, last}, {'5', 5, last}, {'10', 10, last}, {'All', 1000, 'They stay until the disk has less than 20 GB left. Then the oldest go.'}})
        sections[#sections+1] = {title = 'By itself', rows = always}
        return {id = 'later', title = 'Watch later', sections = sections}
    end

    local notice_chunks, notice_playing, notice_seq = {}, false, 0
    local function notices_run(...)
        if utils.file_info(app.dir..'notices.py') == nil then return end
        local args = {app.root..'python.exe', '-B', app.dir..'notices.py', ...}
        mp.command_native_async({name = 'subprocess', playback_only = false, detach = true, args = args}, function() end)
    end
    local function save_notices_in(payload)
        notice_seq = notice_seq + 1
        local name = ('notices-in-%d.json'):format(notice_seq)
        local path, tmp = app.dir..name, app.dir..name..'.tmp'
        local f = io.open(tmp, 'wb')
        if not f then return end
        f:write(utils.format_json(payload))
        f:close()
        os.remove(path)
        os.rename(tmp, path)
        notices_run('sync', name)
    end
    local remote = utils.file_info(app.dir..'remote.lua') and dofile(app.dir..'remote.lua')(app, tell, row)
    local update = utils.file_info(app.dir..'update.lua') and dofile(app.dir..'update.lua')(app, tell, row)
    local function settings()
        acts = {}
        local pages = {picture(), sound(), playback()}
        if app.subs then table.insert(pages, 3, subtitles()) end
        if app.extra then table.insert(pages, #pages, later()) end
        if utils.file_info(app.dir..'notices.py') ~= nil then
            pages[#pages+1] = {id = 'notices', title = 'New episodes', sections = {{title = 'New episodes', rows = {
                row('notices', 'switch', 'New episode notices', 'Windows tells you when a series in your library has a new episode, also when Stremio is closed.', app.settings().notices ~= false, function(v)
                    app.store(function(x) x.notices = v end)
                    notices_run('setup', v and 'yes' or 'no')
                end)}}}}
        end
        if remote then pages[#pages+1] = remote() end
        if update then pages[#pages+1] = update.page() end
        return pages
    end

    local function menu()
        local rows = {}
        for i, item in ipairs(app.choices()) do rows[i] = {label = item.label, options = item.options, at = item.at, switch = item.switch} end
        local text, warns = app.about()
        return {text = text, warns = warns or nil, rows = rows}
    end

    -- ---------------------------------------------------------------- another version, when one does not load
    local function stop_waiting() if loading then loading:kill() loading = nil end end
    -- Asks the page for the next best version. It knows the addon and which video this is.
    local function find(use)
        local path = mp.get_property('path')
        if not here or not path or app.settings().next_version == false or #tried >= 4 then return use(nil) end
        tried[#tried+1] = path
        local timer
        finding = function(url, name)
            finding = nil
            timer:kill()
            use(url, name)
        end
        timer = mp.add_timeout(25, function() if finding then finding(nil) end end)   -- the addon does not answer
        tell('find', {n = count + 1, tried = tried})
    end
    local function open_next(url, name)
        if url == false then return end   -- nobody waits for it any more
        if not url then return tell('note', {n = count + 1, text = 'This version does not load. Choose another one.'}) end
        tell('note', {n = count + 1, text = ('This version does not load. Opening the next one: %s'):format(name or '')})
        mp.commandv('loadfile', url, 'replace', -1, 'start='..mp.get_property('start', 'none'))
    end
    mp.add_hook('on_load_fail', 50, function(hook)
        stop_waiting()
        hook:defer()
        local waiting = finding
        if waiting then   -- the server never answered and the search is on: this one waits for it as well
            finding = function(url, name) waiting(url, name) hook:cont() end
            return
        end
        find(function(url, name) open_next(url, name) hook:cont() end)
    end)
    mp.register_event('start-file', function()
        stop_waiting()
        local path = mp.get_property('path', '')
        if not path:match('^https?://') then return end
        loading = mp.add_timeout(20, function() if not finding then find(open_next) end end)   -- a server that never answers
    end)
    mp.add_hook('on_preloaded', 10, stop_waiting)
    mp.register_event('end-file', stop_waiting)   -- or a video that was closed could be replaced 20 s later
    mp.register_event('file-loaded', function() tried = {} end)

    -- ---------------------------------------------------------------- the next episode, loaded ahead
    -- The player can open the next entry of its list as soon as it has all of this one, and then uses that when the same link is opened. Stremio keeps no list, so the next one
    -- is only in there for that moment: or the player would go on to it by itself.
    local coming, queued
    local function unqueue()
        if not queued then return end
        mp.enable_messages('no')
        for i = mp.get_property_number('playlist-count', 1) - 1, 1, -1 do mp.commandv('playlist-remove', i) end
        queued = nil
    end
    local function load_ahead()
        if queued and mp.get_time() > queued + 2 then unqueue() end
        if not coming or app.settings().ahead == false then return end
        local cache, left = mp.get_property_native('demuxer-cache-state') or {}, mp.get_property_number('time-remaining', 1e9)
        if not cache.eof or not cache.idle or left > 150 or left < 4 or mp.get_property('path') == coming then return end
        mp.set_property('prefetch-playlist', 'yes')
        mp.enable_messages('v')
        queued = mp.get_time()
        mp.commandv('loadfile', coming, 'append')
        coming = nil
    end
    mp.register_event('log-message', function(e) if e.prefix == 'cplayer' and (e.text or ''):find('^Prefetching') then unqueue() end end)
    mp.register_event('end-file', function() coming = nil unqueue() end)

    -- ---------------------------------------------------------------- what the page says
    local function emit_ratings(data)
        local now, merged = mp.get_time(), {}
        for k, v in pairs(ratings_buf) do
            if now - v.at > 10 then ratings_buf[k] = nil
            else for id, r in pairs(v.data) do merged[id] = r end end
        end
        ratings_n = ratings_n + 1
        ratings_buf[ratings_n] = {at = now, data = data}
        for id, r in pairs(data) do merged[id] = r end
        tell('ratings', {n = ratings_n, data = merged})
    end
    local function ask_ratings(ids)
        if app.settings().ratings == false or utils.file_info(app.dir..'ratings.py') == nil then return end
        local todo = {}
        for _, id in ipairs(ids) do
            if type(id) == 'string' and id:match('^tt%d+$') and #todo < 60 then
                todo[#todo+1] = id
            end
        end
        if #todo == 0 then return end
        local info = utils.file_info(ratings_db)
        if not info then for _, id in ipairs(todo) do ratings_wait[id] = true end end
        local args = {app.root..'python.exe', '-B', app.dir..'ratings.py'}
        for _, id in ipairs(todo) do args[#args+1] = id end
        mp.command_native_async({name = 'subprocess', playback_only = false, capture_stdout = true, args = args}, function(ok, r)
            local data = ok and utils.parse_json(r.stdout or '')
            if type(data) == 'table' then
                local now = utils.file_info(ratings_db)
                if now then
                    ratings_mtime = now.mtime
                    for _, id in ipairs(todo) do ratings_wait[id] = nil end
                end
                if next(data) then emit_ratings(data) end
            end
        end)
    end
    local function refresh()
        if not here then return end
        if open.menu then tell('menu', menu()) end
        if open.stats then tell('stats', stats()) end
        if open.settings then tell('settings', settings()) end
        if next(ratings_wait) and app.settings().ratings ~= false then
            local info = utils.file_info(ratings_db)
            if info and (not ratings_mtime or info.mtime ~= ratings_mtime) then
                local retry = {}
                for id in pairs(ratings_wait) do retry[#retry+1] = id end
                ratings_mtime = info.mtime
                if #retry > 0 then ask_ratings(retry) end
            end
        end
        share()
        load_ahead()
        local now_playing = app.state.playing ~= nil and not app.state.playing.paused
        if notice_playing and not now_playing and app.settings().notices ~= false then notices_run('check') end
        notice_playing = now_playing
    end
    if app.subs then
        local last
        local function shows()
            local now = here and app.subs.shows() or nil
            local text = utils.format_json(now or {})
            if here and text ~= last then last = text tell('sub', now) end
        end
        for _, name in ipairs({'sub-text', 'sid', 'sub-pos', 'sub-scale', 'sub-visibility', 'sub-align-x'}) do mp.observe_property(name, 'string', shows) end
    end
    local function link(text) return type(text) == 'string' and text:match('^https?://%S+$') or nil end
    local SAYS = {
        hello = function()
            here, open = true, {}
            if app.subs then app.subs.stremio({}) end
            tell('push', nil)   -- an old one must not be written again
            tell('hello', {n = count + 1, subs = app.subs ~= nil})
            share()
            for key in pairs(sent) do changed[key] = mp.get_time() end   -- a page that was loaded anew has nothing yet
            send()
        end,
        stremio = function(m) if app.subs then app.subs.stremio(m) end end,
        theirs = function(m) if app.subs then app.subs.theirs(m) share() refresh() end end,   -- Stremio's own settings
        can = function(m) can = {downloads = m.downloads == true} share() end,
        next = function(m) coming = link(m.url) end,
        prepare = function(m)   -- episodes or a film, chosen on their own page
            local how, videos = ((app.settings().later or {})[m.drawn and 'drawn' or 'live']) or {}, {}
            for i, v in ipairs(type(m.videos) == 'table' and m.videos or {}) do
                if type(v.id) == 'string' and i <= 100 then videos[#videos+1] = {id = v.id, season = tonumber(v.season), episode = tonumber(v.episode), called = v.called and tostring(v.called) or nil} end
            end
            if #videos == 0 then return end
            app.prepare({'these', utils.format_json({show = tostring(m.show), drawn = m.drawn == true, length = tonumber(m.length) or 0, videos = videos}), how.upscaler, how.motion, how.noise})
        end,
        follow = function(m)   -- new episodes of this show, from now on
            if type(m.of) ~= 'string' then return end
            app.store(function(s)
                s.follow = s.follow or {}
                s.follow[m.of] = m.on == true and {show = tostring(m.show), drawn = m.drawn == true, length = tonumber(m.length) or 0, since = os.date('!%Y-%m-%dT%H:%M:%SZ')} or nil
            end)
            app.prepare({'follow', (next(app.settings().follow) or app.settings().notices ~= false) and 'yes' or 'no'})
            share()
        end,
        notices = function(m)   -- non-account series list and live counts from Stremio's page
            local source, part, total = type(m.source) == 'string' and m.source or 'live', tonumber(m.part) or 1, tonumber(m.total) or 1
            if part == 1 then notice_chunks[source] = {} end
            local buf = notice_chunks[source] or {}
            notice_chunks[source] = buf
            if type(m.series) == 'table' then
                buf.series = buf.series or {}
                for _, item in ipairs(m.series) do buf.series[#buf.series+1] = item end
            end
            if type(m.watched) == 'table' then buf.watched = m.watched end
            if type(m.live) == 'table' then buf.live = m.live end
            if m.complete ~= nil then buf.complete = m.complete == true end
            if part >= total then
                notice_chunks[source] = nil
                buf.source = source
                save_notices_in(buf)
            end
        end,
        downloads = function() if app.extra then app.prepare({'downloads'}) end end,
        filler = function(m)   -- for the page of an anime: which episodes are not from the manga
            if app.settings().filler == false or type(m.of) ~= 'string' or not m.of:match('^tt%d+$') or fillers[m.of] then return end
            fillers[m.of] = true
            mp.command_native_async({name = 'subprocess', playback_only = false, capture_stdout = true, args = {app.root..'python.exe', app.dir..'filler.py', m.of, tostring(m.show)}}, function(ok, r)
                local marks = ok and utils.parse_json(r.stdout or '')
                if type(marks) == 'table' and next(marks) then tell('filler', {of = m.of, marks = marks}) else fillers[m.of] = nil end
            end)
        end,
        ratings = function(m)
            if type(m.ids) == 'table' then ask_ratings(m.ids) end
        end,
        move = function(m) if app.subs then app.subs.move(tonumber(m.y), (m.x == 'left' or m.x == 'center' or m.x == 'right') and m.x or nil, m.done == true) end end,
        themes = function(m) if type(m.themes) == 'table' then app.store(function(s) s.themes = m.themes end) share() end end,
        who = function(m) extras.who(m.of) end,
        remoteSound = function(m)
            if app.settings().phone_remote ~= true then return end
            if type(m.mute) == 'boolean' then mp.set_property_bool('mute', m.mute) end
            if type(m.volume) == 'number' and m.volume >= 0 and m.volume <= 100 then mp.set_property_number('volume', m.volume) end
        end,
        find = extras.find,
        screen = function(m) extras.screen({at = tonumber(m.at), save = tonumber(m.save)}) end,
        look = function(m) if m.at then extras.look(tonumber(m.at)) else tell('look', nil) end end,
        show = function(m) open[m.part] = m.on == true or nil refresh() end,
        set = function(m)
            local item = app.choices()[m.row]
            if item and item.label == m.label and item.options[m.option] then item.set(m.option) end
            refresh()
        end,
        change = function(m)
            settings()
            local a = acts[m.id]
            if not a then return end
            if a.kind == 'switch' and type(m.value) == 'boolean' or a.kind == 'button' then a.act(m.value) end
            if a.kind == 'colour' and type(m.value) == 'string' and m.value:match('^#%x%x%x%x%x%x$') then a.act(m.value:upper()) end
            if a.kind == 'step' and type(m.value) == 'number' and m.value >= a.options.min and m.value <= a.options.max then a.act(m.value) end
            for _, o in ipairs(a.kind == 'choice' and a.options or {}) do if o[2] == m.value then a.act(m.value) break end end
            refresh()
        end,
        together = function(m) if together then together.says(m) end end,
        update = function(m) if update then update.says(m) end end,
        left = function() stop_waiting() tried = {} if finding then finding(false) end end,
        found = function(m) if finding then finding(link(m.url), tostring(m.name or '')) end end,
    }
    mp.observe_property(ASK, 'native', function(_, text)
        local said = type(text) == 'string' and utils.parse_json(text)
        if type(said) ~= 'table' then return end
        if said.page ~= session then session, last = said.page, 0 end   -- the page was loaded anew
        for _, m in ipairs(said.list or {}) do
            if type(m.n) == 'number' and m.n > last then
                last = m.n
                if SAYS[m.what] then SAYS[m.what](m) end
            end
        end
    end)
    mp.add_periodic_timer(1, refresh)
    local function news() if app.extra and next(app.settings().follow or {}) then app.prepare({'news'}) end end   -- Windows does that as well, when Stremio is closed
    mp.add_timeout(90, news)
    mp.add_periodic_timer(7200, news)

    return {
        here = function() return here end,
        follows = function() return together and together.follows() end,   -- somebody else in the room skips for all
        toggle = function() tell('toggle', count + 1) return true end,   -- E was pressed
    }
end
