## Run Emacs in the terminal when there is no display (over SSH, on a
## console). The same wrapper as home-manager/modules/emacs.nix, for
## installs without home-manager.
emacs() {
    if [[ -z "$DISPLAY" && -z "$WAYLAND_DISPLAY" ]]; then
        command emacs -nw "$@"
    else
        command emacs "$@"
    fi
}
