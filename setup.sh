#!/bin/bash
SRC_DIR="$(realpath $(dirname -- "${BASH_SOURCE[0]}"))"
cd "${SRC_DIR}" || exit 1  # link() takes paths relative to this repo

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
    ## Compare the link itself, not what it resolves to, so that a second
    ## run is a no-op rather than an "are the same file" error from ln.
    SRC=$(realpath "${1}"); DEST=$2;
    [[ "$(readlink "${DEST}")" == "${SRC}" ]] && return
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

blog_scripts() {
    ## Scripts from blog.rymcg.tech, linked into ~/bin: the same list as
    ## home.file in home-manager/modules/home.nix (keep them in step).
    local repo="${HOME}/git/vendor/enigmacurry/blog.rymcg.tech"
    local scripts=(
        traefik/traefik_local_auth_proxy.sh:traefik_local_auth_proxy.sh
        rclone/rclone_sync.sh:rclone_sync.sh
        rclone/rclone_webdav.sh:rclone_webdav.sh
        ssh/ssh_expose.sh:ssh_expose.sh
        ssh/ssh_remote_xdg_open.sh:ssh_remote_xdg_open.sh
        wireguard/wireguard_p2p.sh:wireguard_p2p.sh
        netwatch/netwatch.sh:netwatch.sh
        proxmox/proxmox_container.sh:proxmox_container.sh
        proxmox/proxmox_firewall.sh:proxmox_firewall.sh
        proxmox/proxmox_kvm.sh:proxmox_kvm.sh
        proxmox/proxmox_nat.sh:proxmox_nat.sh
        systemd/restic_backup.sh:restic_backup.sh
        git/git_extensions.bb:git-vendor
        git/git_extensions.bb:git-deploy
        git/git_extensions.bb:git-deploy-key
        git/git_extensions.bb:git-remote-proto
    )
    local entry src dest
    if [[ ! -d "${repo}" ]]; then
        (set -x; git clone https://github.com/EnigmaCurry/blog.rymcg.tech "${repo}") || return
    fi
    mkdir -p "${HOME}/bin"
    for entry in "${scripts[@]}"; do
        src="${repo}/src/${entry%%:*}"; dest="${HOME}/bin/${entry##*:}"
        if [[ ! -f "${src}" ]]; then
            echo "## Missing ${src}"
        elif [[ "$(readlink "${dest}")" == "${src}" ]]; then
            continue
        elif test -e "${dest}" || test -L "${dest}"; then
            echo "## Skipping ${dest} (already exists)"
        else
            (set -x; ln -s "${src}" "${dest}")
        fi
    done
    ## git_extensions.bb (git vendor, git deploy, ...) runs on babashka:
    command -v bb >/dev/null || echo "## Install babashka (bb) for git vendor/deploy"
}

emacs_config() {
    ## Link github.com/EnigmaCurry/emacs into ~/.emacs.d, file by file, as
    ## home-manager/modules/emacs.nix does: ~/.emacs.d stays a real
    ## directory, so state (straight/, backup/, history, ...) stays out of
    ## the checkout. Run setup.sh again after the repo gains a top-level file.
    local repo="${HOME}/git/vendor/enigmacurry/emacs"
    local dest="${HOME}/.emacs.d" file
    if [[ ! -d "${repo}" ]]; then
        (set -x; git clone https://github.com/EnigmaCurry/emacs "${repo}") || return
    fi
    if [[ -L "${dest}" ]]; then
        echo "## Skipping ${dest} (is a symlink)"; return
    fi
    mkdir -p "${dest}"
    for file in "${repo}"/*; do
        local file_dest="${dest}/$(basename "${file}")"
        if [[ "$(readlink "${file_dest}")" == "${file}" ]]; then
            continue
        elif test -e "${file_dest}" || test -L "${file_dest}"; then
            echo "## Skipping ${file_dest} (already exists)"
        else
            (set -x; ln -s "${file}" "${file_dest}")
        fi
    done
}

is_omarchy() {
    grep -qx "ID=omarchy" /etc/os-release 2>/dev/null
}

omarchy_packages() {
    ## Packages sway-home expects that Omarchy does not ship:
    local packages=(emacs-wayland keychain direnv just rclone sway-contrib playerctl
                    libfido2)  # libfido2: ssh -sk (security key) keys
    echo "## Installing packages for Omarchy ..."
    (set -x; sudo pacman -S --needed --noconfirm "${packages[@]}")
    ## babashka is not in the Arch repos; mise (shipped with Omarchy) has it.
    command -v bb >/dev/null || (set -x; mise use --global babashka@latest)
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

omarchy_look() {
    ## Apply sway-home's look on every Omarchy install: no gaps (the toggle
    ## also drops borders and squares the corners), opaque windows, and a
    ## plain black screensaver. The first two are Omarchy toggles stored in
    ## ~/.local/state/omarchy/toggles/hypr/, loaded after every theme, so
    ## updates and theme switches keep them; the "on" form is idempotent,
    ## re-running setup.sh re-applies the look, it never flips it back.
    (set -x; omarchy-hyprland-toggle window-no-gaps on)
    (set -x; omarchy hyprland window transparency opaque)
    ## Omarchy's screensaver is a ttfx text-animation overlay with no blank
    ## mode; shadow it in ~/bin (first on the session PATH) with a wrapper
    ## that dpms-blanks the outputs instead. Hyprland wakes them on input.
    link "${SRC_DIR}/omarchy/bin/omarchy-launch-screensaver" "${HOME}/bin/omarchy-launch-screensaver"
}

if is_omarchy; then
    omarchy_packages
    omarchy_backup_dotfiles
fi
link_dir config ${HOME}/.config
link_dir bin ${HOME}/bin
blog_scripts
emacs_config
link bash_profile ${HOME}/.bash_profile
link bashrc ${HOME}/.bashrc
link inputrc ${HOME}/.inputrc
link psqlrc ${HOME}/.psqlrc
is_omarchy && omarchy_hyprland
is_omarchy && omarchy_look
git_config
