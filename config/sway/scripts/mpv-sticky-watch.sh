#!/usr/bin/env bash
# mpv-sticky-watch: keep mpv windows sticky-except-fullscreen.
#
# media.conf makes every mpv window floating + sticky (visible on all
# workspaces) + borderless, and places it top-right. But sway's for_window
# criteria don't re-evaluate when a window's state changes, so "fullscreen
# = stay on one workspace" can't be expressed as a rule. This watches the
# compositor's window events — which see fullscreen changes no matter who
# caused them (the sway fullscreen keybind, or mpv itself) — and syncs the
# sticky flag to match.
#
# Needs swaymsg + jq; exits quietly if either is missing.

command -v swaymsg >/dev/null 2>&1 || exit 0
command -v jq >/dev/null 2>&1 || exit 0

# Single instance: sway re-runs exec lines on every config reload, so a
# duplicate exits immediately if one is already watching.
exec 9>"${XDG_RUNTIME_DIR:-/tmp}/mpv-sticky-watch.lock"
flock -n 9 || exit 0

while :; do
    swaymsg -t subscribe -m '["window"]' 2>/dev/null | while read -r line; do
        app_id=$(jq -r '.container.app_id // empty' <<<"$line")
        [ "$app_id" = "mpv" ] || continue
        change=$(jq -r '.change // empty' <<<"$line")
        case $change in
            new | fullscreen_mode)
                id=$(jq -r '.container.id // empty' <<<"$line")
                mode=$(jq -r '.container.fullscreen_mode // 0' <<<"$line")
                [ -n "$id" ] || continue
                if [ "$mode" = "0" ]; then
                    swaymsg "[con_id=$id] sticky enable" >/dev/null 2>&1 || true
                else
                    swaymsg "[con_id=$id] sticky disable" >/dev/null 2>&1 || true
                fi
                ;;
        esac
    done
    sleep 2 # the subscribe stream ended (compositor restart?); reconnect
done