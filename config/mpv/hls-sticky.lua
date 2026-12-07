-- hls-sticky: windowed mpv sticks to all workspaces; when mpv goes
-- fullscreen it stays on a single workspace instead (a fullscreen window
-- stuck everywhere is more annoying than helpful).
--
-- Used by the hls-stream launcher (passed via --script); requires swaymsg
-- (sway/scroll/i3). Silently does nothing elsewhere.

local utils = require "mp.utils"

local function set_sticky(fullscreen)
    utils.subprocess({
        args = {
            "swaymsg",
            string.format("[pid=%d] sticky %s", utils.getpid(),
                          fullscreen and "disable" or "enable"),
        },
        playback_only = false,
    })
end

mp.observe_property("fullscreen", "bool", function(_, value)
    set_sticky(value == true)
end)

-- Sync on load in case mpv started fullscreen.
mp.register_event("file-loaded", function()
    set_sticky(mp.get_property_native("fullscreen") == true)
end)