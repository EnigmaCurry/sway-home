# Sway-Home on Omarchy

[Omarchy](https://omarchy.org/) is an Arch-based desktop built on
Hyprland. On Omarchy, sway-home keeps Omarchy's desktop (Hyprland, its
shell, menus and themes) and adds:

 * your bash config, `~/bin` scripts, and app configs (mpv, tmux,
   rofi, ...), from `setup.sh`;
 * the emacs keyboard layout and your sway key bindings, as Hyprland
   overrides in [omarchy/hypr/sway-home.lua](omarchy/hypr/sway-home.lua).

## Setup

Run this from a terminal on the Omarchy machine. It asks for your sudo
password to install packages:

```
git clone https://github.com/enigmacurry/sway-home \
   ~/git/vendor/enigmacurry/sway-home
cd ~/git/vendor/enigmacurry/sway-home
./setup.sh
```

On every distro, `setup.sh` also clones
[blog.rymcg.tech](https://github.com/EnigmaCurry/blog.rymcg.tech) to
`~/git/vendor/enigmacurry/blog.rymcg.tech` and links the same scripts
from it into `~/bin` as home-manager does: `git vendor`, `git deploy`,
`git deploy-key`, `git remote-proto`, and the rclone, ssh, proxmox and
wireguard scripts. `git pull` in that checkout updates them.

When `setup.sh` detects Omarchy (`ID=omarchy` in `/etc/os-release`), it
also:

 * installs `emacs-wayland keychain direnv just rclone sway-contrib
   playerctl libfido2` with pacman (libfido2 for `-sk` security-key SSH
   keys), and babashka (for the git extensions) with
   `mise use --global babashka`;
 * moves Omarchy's `~/.bashrc` and `~/.bash_profile` to `*.omarchy`
   before it links sway-home's versions;
 * links `~/.config/hypr/sway-home.lua` and adds
   `require("hypr.sway-home")` to the end of `~/.config/hypr/hyprland.lua`.
   Hyprland reloads it automatically.
 * applies the look: no gaps, opaque windows, and a plain black
   screensaver (`omarchy_look`, see Hyprland config below);

Like everywhere else, `setup.sh` never replaces an existing entry in
`~/.config`, and it lists each one it skips. On a fresh Omarchy install
those are `foot`, `ghostty`, `kitty`, `tmux` and `gtk-3.0`: Omarchy's
versions follow its theme switcher. To use sway-home's version of one,
move Omarchy's aside and run `./setup.sh` again:

```
mv ~/.config/tmux ~/.config/tmux.omarchy && ./setup.sh
```

## Hyprland config

Omarchy configures Hyprland in Lua. The files split by owner, and the
split matters because `omarchy update` migrations rewrite the user files
in place: one copies packaged versions over `bindings.lua` and
`input.lua`, another appends a binding to `bindings.lua`, another runs
`sed --follow-symlinks` on it. Symlinking those files into this repo
would make the migration edits land here instead. So only sway-home's
own file is linked:

| `~/.config/hypr/` file | Owner |
|------------------------|-------|
| `hyprland.lua` | Omarchy's entry point; `setup.sh` appends `require("hypr.sway-home")` to it (original kept as `hyprland.lua.pre-sway-home`) |
| `bindings.lua`, `input.lua`, `looknfeel.lua`, `monitors.lua`, `autostart.lua` | Omarchy's user files; keep them stock so migrations apply cleanly |
| `sway-home.lua` | sway-home's: symlink to `omarchy/hypr/sway-home.lua`, loaded last |
| `host.lua` | Optional, this machine only: loaded at the end of `sway-home.lua` if it exists |

Put all new personal Hyprland config — bindings, look and feel,
monitors, autostart — in `omarchy/hypr/sway-home.lua`, or a new
`omarchy/hypr/sway-home-<topic>.lua` linked and required the same way.
It loads after Omarchy's defaults and the user files, so it overrides
them: `o.rebind` for bindings, `hl.config` / `hl.monitor` for the rest.
Validate after editing with `hyprctl reload` and `hyprctl configerrors`.

One exception: the top-level flags in `hyprland.lua`
(`omarchy_default_bindings`, `omarchy_preinstalled_bindings`,
`omarchy_default_gestures`) must sit above
`require("default.hypr.omarchy")`, so they can't come from a
required module; using one would need a `setup.sh` change like the
existing require-line insertion.

`setup.sh` also fixes the window look on every Omarchy install
(`omarchy_look`): no gaps — via the `window-no-gaps` toggle, which also
drops borders and squares the corners — and opaque windows, via
`omarchy hyprland window transparency opaque`, so the theme's glass
follows the choice. Both toggles live in
`~/.local/state/omarchy/toggles/hypr/` and load after every theme, so
updates and theme switches keep them. They are per-machine state rather
than part of this repo, and the `on` form keeps re-runs idempotent.

The screensaver is shadowed the same way. Omarchy's is a ttfx
text-animation overlay with no blank mode, so `omarchy_look` links
`omarchy/bin/omarchy-launch-screensaver` over the packaged binary in
`~/bin`. The idle service's `bash -lc` is a non-interactive login
shell that returns at `bashrc`'s interactive guard before the `path`
module runs, so `bashrc` puts `~/bin` on PATH above that guard for it;
the call then resolves to the wrapper, which dpms-blanks the outputs,
and Hyprland wakes them on input. It honors `omarchy toggle screensaver`;
`rm ~/bin/omarchy-launch-screensaver` gets the animation back until the
next `setup.sh` run.

## Per-machine config

This repo is shared, so anything specific to one machine goes in a
separate repo at `~/omarchy`, the counterpart of `~/nixos` on NixOS. A
small idempotent `apply.sh` there does the job of `nixos-rebuild switch`:

 * extra packages, flatpaks and services, as plain lists;
 * files to link into `~`: `~/.bashrc.local`, and
   `~/.config/hypr/host.lua` for Hyprland config;
 * files to copy into `/etc`, such as hardware workarounds;
 * copies of files Omarchy rewrites itself, such as
   `~/.config/omarchy/shell.json` (bar, dock, idle). Copy these rather
   than linking them.

If that repo has a `Justfile`, the `admin` alias runs it, as on NixOS:

| Command | NixOS | Omarchy |
|---------|-------|---------|
| `admin switch` | `nixos-rebuild switch` | `setup.sh`, then `~/omarchy/apply.sh` |
| `admin update` | `nix flake update` | `git pull --ff-only` in sway-home, blog.rymcg.tech and emacs |
| `admin upgrade` | update, then switch | update, switch, then `omarchy update` |
| `admin git ...` | git in `~/nixos` | git in `~/omarchy` |

`omarchy update` runs last because it can end in a reboot. It takes a
snapshot first where snapper is set up; `omarchy snapshot restore` is the
rollback.

## Shell

sway-home's `bashrc` replaces Omarchy's, which sourced
`/usr/share/omarchy/default/bash/rc`. The
[omarchy](config/bash/omarchy.sh) module keeps the parts the desktop
needs: `OMARCHY_PATH`, Omarchy's PATH setup (agent-account wrappers,
mise shims), `BROWSER`, and `mise activate`. Omarchy's starship prompt,
zoxide, and its aliases (`ls` as eza, ...) are left out. Add the ones you
want to `~/.bashrc.local`.

## Keyboard

[us-emacs-hyprland.xkb](config/xkb/us-emacs-hyprland.xkb) is loaded as
Hyprland's `kb_file`:

| Key          | sway (`us-emacs.xkb`) | Hyprland (`us-emacs-hyprland.xkb`) |
|--------------|-----------------------|------------------------------------|
| Caps Lock    | Control               | Control                            |
| Left Control | Hyper (Mod4)          | Hyper (Mod3)                       |
| Windows      | Super (Mod3), WM key  | Super (Mod4), WM key               |

Hyprland's `SUPER` is Mod4, and every Omarchy binding uses it, so the
Windows key stays on Mod4 and Hyper moves to Mod3. Either way, the
Windows key drives the window manager and Left Control is Hyper in
Emacs. Omarchy's `SUPER + CTRL + ...` bindings take Caps Lock as their
Control.

`kb_file` replaces Omarchy's layout and options, so Shift+Caps compose
is gone and the layout is always `us`.

## Key bindings

Omarchy's bindings stay, except where a sway binding wants the same
chord. See all of them with `omarchy menu keybindings --print`, or
`SUPER + SPACE` > Learn.

| Keys                     | Action                          | Replaces (Omarchy)          |
|--------------------------|---------------------------------|-----------------------------|
| `SUPER + H/J/K/L`        | Focus left/down/up/right        | J split, K keybindings, L layout |
| `SUPER + SHIFT + H/J/K/L`| Swap window                     |                             |
| `SUPER + E`              | Toggle split                    |                             |
| `SUPER + W`              | Group windows (tabbed)          | Close (`SUPER + Q` remains) |
| `SUPER + SHIFT + Q`      | Close window                    | Calculator                  |
| `SUPER + SHIFT + SPACE`  | Toggle floating                 | Toggle top bar              |
| `SUPER + D`              | App launcher                    |                             |
| `SUPER + SHIFT + RETURN` | foot                            | Browser (`SUPER + SHIFT + B` remains) |
| `SUPER + SHIFT + E`      | System menu                     |                             |
| `SUPER + F1`             | Lock                            |                             |
| `SUPER + SHIFT + C/R`    | Reload Hyprland                 |                             |
| `ALT + PRINT`            | [screenshot-share](bin/screenshot-share) | Screen recording   |
| `SUPER + SHIFT + D`      | OBS demo terminal               | Docker TUI                  |
| `SUPER + F9`, `+ SHIFT`  | obs-do record / pause (if installed) |                        |

`emacs` starts with the session when it is installed.

## Undo

```
rm ~/.config/hypr/sway-home.lua
sed -i '/sway-home/d' ~/.config/hypr/hyprland.lua
mv ~/.bashrc.omarchy ~/.bashrc
mv ~/.bash_profile.omarchy ~/.bash_profile
```
