-- srt-catchup: keep a live SRT stream close to realtime.
--
-- A live stream plays at exactly 1x, so every network hiccup (mpv waits,
-- data piles up) adds delay that never goes away -- about 10s after an
-- hour. This watches how much is buffered ahead of playback
-- (demuxer-cache-duration) and drains it:
--   more than BOOST_ABOVE s buffered -> play at 1.1x (pitch-corrected)
--   more than FAST_ABOVE s           -> 1.25x
--   more than JUMP_ABOVE s           -> skip straight to near-live
--   under RESTORE_BELOW s            -> back to 1x
--
-- Only acts on srt:// URLs: on ordinary files and other streams the
-- demuxer's normal read-ahead would look like a backlog. live-catchup.lua
-- handles HLS (it measures lag from the playlist end, which SRT lacks);
-- its L key (reload) also brings an SRT stream back to live.
--
-- Auto-loaded from ~/.config/mpv/scripts/. Standalone use on another
-- machine (e.g. a viewer of obs-stream):
--   mpv --profile=low-latency --script=srt-catchup.lua 'srt://HOST:PORT'

local BOOST_ABOVE   = 1.0
local FAST_ABOVE    = 3.0
local JUMP_ABOVE    = 8.0
local RESTORE_BELOW = 0.4
local KEEP          = 0.3   -- seconds left buffered after a jump

local active = false

local function buffered()
    return mp.get_property_native("demuxer-cache-duration") or 0
end

local function set_speed(v)
    if math.abs((mp.get_property_native("speed") or 1) - v) > 0.001 then
        mp.set_property_number("speed", v)
        mp.msg.info(string.format("speed %.2fx (%.1fs buffered)", v, buffered()))
    end
end

mp.register_event("file-loaded", function()
    local path = mp.get_property("path") or ""
    active = path:lower():match("^srt://") ~= nil
end)

mp.add_periodic_timer(0.5, function()
    if not active or mp.get_property_native("pause")
        or mp.get_property_native("paused-for-cache") then
        return
    end
    local b = buffered()
    local speed = mp.get_property_native("speed") or 1
    if b > JUMP_ABOVE then
        mp.msg.info(string.format("jumping %.1fs ahead to live", b - KEEP))
        mp.commandv("seek", tostring(b - KEEP), "relative+exact")
        set_speed(1.0)
    elseif b > FAST_ABOVE then
        set_speed(1.25)
    elseif b > BOOST_ABOVE then
        if speed < 1.1 then set_speed(1.1) end
    elseif b < RESTORE_BELOW and speed ~= 1.0 then
        set_speed(1.0)
    end
end)
