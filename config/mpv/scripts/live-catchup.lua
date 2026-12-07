-- live-catchup: keep a live stream (HLS, SRT, ...) near the live edge.
--
-- For HLS, the demuxer timeline's `duration` tracks the playlist end, so
-- lag = duration - time-pos. When lag grows (network stutter, buffer
-- buildup after a resize, ...) playback speeds up to CATCHUP_SPEED until
-- caught up, then returns to normal. Inert on ordinary files and on
-- streams without a duration.
--
-- Manual fallback: press L to reload the stream from the live edge in
-- the same window (no restart, keeps position/size/stickiness).
--
-- Auto-loaded from ~/.config/mpv/scripts/ (mpv's script directory).
--
-- Fullscreen stickiness is handled compositor-side by
-- ~/.config/sway/scripts/mpv-sticky-watch.sh instead.

local lag_boost_above = 3.0   -- seconds behind before speeding up
local lag_restore_below = 1.5 -- seconds behind before returning to 1x
local lag_sane_max = 60       -- ignore "lag" larger than this (not a live stream)
local catchup_speed = 1.5

local boosted = false

local function set_speed(v)
    if mp.get_property_native("speed") ~= v then
        mp.set_property("speed", v)
    end
end

mp.add_periodic_timer(1, function()
    if mp.get_property_native("pause") == true then return end
    local dur = mp.get_property_native("duration")
    local pos = mp.get_property_native("time-pos")
    if not dur or not pos then return end
    local lag = dur - pos
    if lag > lag_boost_above and lag < lag_sane_max then
        if not boosted then
            set_speed(catchup_speed)
            boosted = true
        end
    elseif lag < lag_restore_below and boosted then
        set_speed(1.0)
        boosted = false
    end
end)

-- Manual: reload the current URL in-place; live_start_index=-1 (HLS) makes
-- the demuxer reopen at the live edge.
mp.add_key_binding("L", "reload-live", function()
    local path = mp.get_property("path")
    if path and path ~= "" then
        mp.commandv("loadfile", path, "replace")
    end
end)