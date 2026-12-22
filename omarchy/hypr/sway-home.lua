-- sway-home overrides for Omarchy's Hyprland.
--
-- setup.sh links this file to ~/.config/hypr/sway-home.lua and adds
-- require("hypr.sway-home") to the end of ~/.config/hypr/hyprland.lua, so
-- it loads after Omarchy's defaults and your own hypr/*.lua overrides.
--
-- The aim is sway muscle memory on top of Omarchy, not a copy of the sway
-- config: Omarchy's bindings stay unless a sway binding wants the same
-- chord. Each displaced Omarchy binding is noted where it is replaced.
-- See every binding with: omarchy menu keybindings --print

local home = os.getenv("HOME")

--------------------------------------------------------------------------
-- Input
--------------------------------------------------------------------------

-- The emacs keymap: Caps is Control, Left Control is Hyper, and the Windows
-- key stays Super (Hyprland's SUPER, the Omarchy modifier). kb_file
-- replaces kb_layout/kb_options, so Omarchy's Shift+Caps compose is gone.
-- See config/xkb/symbols/emacs, variant "hyprland".
local keymap = home .. "/.config/xkb/us-emacs-hyprland.xkb"
if o.cmd_present(keymap) then
  hl.config({ input = { kb_file = keymap } })
end

hl.config({
  input = {
    touchpad = {
      natural_scroll = true,
      scroll_factor = 0.5,
      disable_while_typing = true,
    },
  },
})

--------------------------------------------------------------------------
-- Window management (config/sway/config.d/default)
--------------------------------------------------------------------------

-- Vim-style focus and move. Displaces SUPER+J (toggle split, moved to
-- SUPER+E below), SUPER+K (keybindings menu, still under SUPER+SPACE >
-- Learn) and SUPER+L (cycle layout; SUPER+ALT+L still cycles back).
local directions = { H = "l", J = "d", K = "u", L = "r" }
for key, dir in pairs(directions) do
  o.rebind("SUPER + " .. key, "Focus " .. dir, hl.dsp.focus({ direction = dir }))
  o.rebind("SUPER + SHIFT + " .. key, "Swap window " .. dir, hl.dsp.window.swap({ direction = dir }))
end

-- sway: $mod+e layout toggle split
o.rebind("SUPER + E", "Toggle window split", hl.dsp.layout("togglesplit"))

-- sway: $mod+w tabbed. Hyprland's nearest thing is a group. Displaces
-- Omarchy's second close-window key (SUPER+Q still closes).
o.rebind("SUPER + W", "Toggle window grouping (tabbed)", hl.dsp.group.toggle())

-- sway: $mod+Shift+q kill. Displaces the calculator (XF86Calculator remains).
o.rebind("SUPER + SHIFT + Q", "Close window", hl.dsp.window.close())

-- sway: $mod+Shift+space floating toggle. Displaces "toggle top bar"
-- (still in the toggle menu, SUPER+CTRL+O). SUPER+T also toggles floating.
o.rebind("SUPER + SHIFT + SPACE", "Toggle window floating/tiling", hl.dsp.window.float({ action = "toggle" }))

-- sway: $mod+d launcher
o.rebind("SUPER + D", "Apps", { ipc = "omarchy.dock.apps" })

-- sway: $mod+Shift+Return foot. Displaces the browser (SUPER+SHIFT+B remains).
o.rebind("SUPER + SHIFT + RETURN", "Terminal (foot)", { launch = "foot" })

-- sway: $mod+Shift+e power menu, $mod+F1 lock, $mod+Shift+c/r reload
o.rebind("SUPER + SHIFT + E", "System menu", { menu = "system" })
o.rebind("SUPER + F1", "Lock system", "omarchy-system-lock")
o.rebind("SUPER + SHIFT + C", "Reload Hyprland config", "hyprctl reload")
o.rebind("SUPER + SHIFT + R", "Reload Hyprland config", "hyprctl reload")

--------------------------------------------------------------------------
-- Extras (config/sway/config.d/keys)
--------------------------------------------------------------------------

-- Alt+Print: upload an area screenshot, copy a 30m signed URL
-- (bin/screenshot-share). Displaces Omarchy's screen recording on this
-- chord; it is still on SUPER+SHIFT+CTRL+ALT+C and in the capture menu.
o.rebind("ALT + PRINT", "Screenshot to share link", home .. "/bin/screenshot-share")

-- OBS demo terminal. Displaces the Docker TUI.
o.rebind("SUPER + SHIFT + D", "Demo terminal (OBS)", "foot --title OBS-DEMO-TERM --config " .. home .. "/.config/foot/foot-demo.ini")

if o.cmd_present("obs-do") then
  o.rebind("SUPER + F9", "OBS toggle recording", "obs-do toggle-record")
  o.rebind("SUPER + SHIFT + F9", "OBS toggle pause", "obs-do toggle-pause")
end

if o.cmd_present(home .. "/.local/bin/scribe") and o.cmd_present("ghostty") then
  o.rebind("SUPER + F5", "Scribe", "ghostty --class=com.enigmacurry.scribe --font-size=24 -e " .. home .. "/.local/bin/scribe --once")
end

--------------------------------------------------------------------------
-- Autostart (config/sway/config.d/autostart_applications)
--------------------------------------------------------------------------

if o.cmd_present("emacs") then
  o.launch_on_start("emacs")
end

--------------------------------------------------------------------------
-- Per-machine config (kept outside this repo; see OMARCHY.md)
--------------------------------------------------------------------------

if o.cmd_present(home .. "/.config/hypr/host.lua") then
  require("hypr.host")
end
