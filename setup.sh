#!/bin/bash
SRC_DIR="$(realpath $(dirname -- "${BASH_SOURCE[0]}"))"

link_dir() {
    SRC=$1; DEST=$2;
    mkdir -p "${DEST}"
    for file in ${SRC_DIR}/${SRC}/*; do
        file_dest="${DEST}"/$(basename ${file})
        if test -e "${file_dest}" || test -L "${file_dest}"; then
            [[ "$(readlink "${file_dest}")" == "${file}" ]] ||
                echo "## Skipping ${file_dest} (already exists)"
            continue
        fi
        (
            set -x
            ln -sf "${file}" "${file_dest}"
        )
    done
}

link() {
    SRC=$(realpath ${1}); DEST=$(realpath ${2});
    (
        set -x
        ln -sf "${SRC}" "${DEST}"
    )
}

git_config() {
    local local_config="${HOME}/.config/git/config.local"
    echo "## Setting up global git client config ..."
    ## Your name and email live in ~/.config/git/config.local, which the
    ## bash git-setup wizard (config/bash/git-setup.sh) writes on the first
    ## interactive shell. home-manager includes it; do the same here. git
    ## skips an include whose file does not exist yet.
    if ! git config --global --get-all include.path |
            grep -qxE "(~|${HOME})/.config/git/config.local"; then
        git config --global --add include.path "${local_config}"
    fi
    if ! git config --global pull.rebase >/dev/null; then
        git config --global pull.rebase false
    fi
    if ! git config --global init.defaultBranch >/dev/null; then
        git config --global init.defaultBranch master
    fi
    echo
    git config --global --list
    echo 
}

is_omarchy() {
    grep -qx "ID=omarchy" /etc/os-release 2>/dev/null
}

omarchy_packages() {
    ## Packages sway-home expects that Omarchy does not ship:
    local packages=(emacs-wayland keychain direnv just rclone sway-contrib playerctl)
    echo "## Installing packages for Omarchy ..."
    (set -x; sudo pacman -S --needed --noconfirm "${packages[@]}")
}

omarchy_backup_dotfiles() {
    ## Omarchy writes its own ~/.bashrc and ~/.bash_profile; keep them as
    ## *.omarchy before sway-home replaces them with links.
    local file
    for file in .bashrc .bash_profile; do
        if [[ -f "${HOME}/${file}" && ! -L "${HOME}/${file}" ]]; then
            (set -x; mv "${HOME}/${file}" "${HOME}/${file}.omarchy")
        fi
    done
}

omarchy_hyprland() {
    ## Load omarchy/hypr/sway-home.lua after Omarchy's defaults and the
    ## user's own ~/.config/hypr/*.lua overrides.
    local hypr="${HOME}/.config/hypr"
    local line='require("hypr.sway-home")'
    link "${SRC_DIR}/omarchy/hypr/sway-home.lua" "${hypr}/sway-home.lua"
    if ! grep -qxF "${line}" "${hypr}/hyprland.lua"; then
        (set -x; printf '\n-- sway-home: key bindings, keymap and input (see sway-home/OMARCHY.md)\n%s\n' "${line}" >> "${hypr}/hyprland.lua")
    fi
}

if is_omarchy; then
    omarchy_packages
    omarchy_backup_dotfiles
fi
link_dir config ${HOME}/.config
link_dir bin ${HOME}/bin
link bash_profile ${HOME}/.bash_profile
link bashrc ${HOME}/.bashrc
link inputrc ${HOME}/.inputrc
link psqlrc ${HOME}/.psqlrc
is_omarchy && omarchy_hyprland
git_config
