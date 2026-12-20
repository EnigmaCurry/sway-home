# -*- shell-script -*-
# ~/.bashrc

# ~/bin first on PATH even for non-interactive login shells: services that
# run `bash -lc` (Omarchy's idle service, among others) return at the guard
# below and never reach the modules, and sway-home shadows
# omarchy-launch-screensaver in ~/bin (omarchy/bin/, linked by setup.sh on
# Omarchy) for them.
[[ ":$PATH:" != *":$HOME/bin:"* ]] && PATH="$HOME/bin:$PATH"

# If not running interactively, don't do anything
[[ $- != *i* ]] && return

# Bash config is split into modules, loaded in the order listed below:
modules=(
    funcs
    git-setup
    vars
    omarchy
    bugs
    path
    terminal
    keychain
    completion
    prompt-basic
    prompt
    theme
    just-completion
    alias
    editor
    emacs

    rust
    video
    music
    matrix
    tts
    bash_command_timer
    local
    unset_funcs
)
for mod in "${modules[@]}"; do
    source ~/.config/bash/"${mod}.sh"
done
