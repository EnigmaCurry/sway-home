## Omarchy: keep the parts of its shell setup that the desktop relies on.
## sway-home replaces Omarchy's ~/.bashrc, which sourced
## $OMARCHY_PATH/default/bash/rc. Its prompt (starship), aliases and
## completion are left out in favor of sway-home's own; this keeps
## OMARCHY_PATH, PATH (agent-account wrappers, mise shims), locale for SSH
## shells, and mise activation.
[[ -r /usr/share/omarchy/default/bash/env-bootstrap ]] || return 0

source /usr/share/omarchy/default/bash/env-bootstrap
export BROWSER="${BROWSER:-omarchy-launch-browser}"
if [ -z "${LANG:-}" ] && [ -r /etc/locale.conf ]; then
    set -a; . /etc/locale.conf; set +a
fi

if command -v mise &>/dev/null; then
    eval "$(mise activate bash)"
fi
