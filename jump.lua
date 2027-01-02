-- Tells enhance.vpy about jumps, in variables of the player's process: what comes before the target is not made at all, and the first pictures from there on
-- stay plain, because those show at once. This has a script of its own, that never asks the player for anything: during a jump each answer takes a fifth of a
-- second, and video.lua waits for some all the time. What this has to know, the player says by itself. The target it writes into its log.
local mp = require 'mp'
local has_ffi, ffi = pcall(require, 'ffi')
if not has_ffi then return end
ffi.cdef 'int SetEnvironmentVariableA(const char *, const char *);'
local windows = ffi.load('kernel32')
local paused, slow, length = false, false, nil

local function tell(what, seconds) windows.SetEnvironmentVariableA('STREMIO_VIDEO_'..what, ('%.3f'):format(seconds)) end
-- For how long they stay plain: half a second, so that work on the improved ones gets ahead. The best noise removal takes longer to begin. A paused video
-- has time.
local function aim() tell('JUMP', paused and 0 or slow and 1.5 or 0.5) end

aim()
mp.observe_property('pause', 'bool', function(_, on) paused = on aim() end)
mp.observe_property('duration', 'number', function(_, seconds) length = seconds end)
mp.observe_property('vf', 'string', function(_, vf)
    slow = vf ~= nil and vf:find('noise=', 1, true) ~= nil and not vf:find('quick=', 1, true)
    aim()
end)
mp.register_event('start-file', function() tell('TARGET', -1) end)
mp.enable_messages('v')
mp.register_event('log-message', function(line)
    -- Every jump begins with the first of these lines. The second follows if it goes to an exact spot, and not to the nearest full picture.
    local rough = line.text:match('^queuing seek to (%-?[%d.]+)')
    local exact = line.prefix == 'cplayer' and line.text:match('^hr%-seek, skipping to (%-?[%d.]+)')
    if not rough and not exact then return end
    local target = math.max(0, tonumber(exact or rough))
    -- Improved pictures are made with those before them. And without any, the end of the video would show nothing.
    tell('TARGET', exact and math.min(target - (paused and 0.2 or 0.05), (length or 1e9) - 0.5) or -1)
end)
