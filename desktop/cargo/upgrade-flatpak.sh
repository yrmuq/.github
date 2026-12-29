#!/usr/bin/env bash
# Sourced only in read-only verification jobs.
source "$(dirname "$0")/cargo/settings.sh"
arch=$(uname -m)
before_update() {
    flatpak info --user --show-commit "$app" > "commit-previous-$arch"
    profile_action seed flatpak stable "$app"
    PROFILE_STATE="$HOME/.var/app/$app/config/test-state" X11_TITLE=$(field desktop.title) \
        dbus-run-session -- xvfb-run -a sh "$desktop_scripts/gui.sh" flatpak x11 "$app"
    profile_action check flatpak stable "$app"
}
after_update() {
    profile_action check flatpak stable "$app"
    profile_roundtrip flatpak stable "$app"
}
deployed_update() {
    previous=$(cat "commit-previous-$arch")
    [[ $previous =~ ^[a-f0-9]{64}$ ]]
    flatpak update --user --noninteractive --commit="$previous" "$app"
    test "$(flatpak info --user --show-commit "$app")" = "$previous"
    profile_action seed flatpak stable "$app"
    PROFILE_STATE="$HOME/.var/app/$app/config/test-state" X11_TITLE=$(field desktop.title) \
        dbus-run-session -- xvfb-run -a sh "$desktop_scripts/gui.sh" flatpak x11 "$app"
    profile_action check flatpak stable "$app"
    flatpak update --user --noninteractive "$app"
    test "$(flatpak info --user --show-commit "$app")" = "$(cat "commit-$arch")"
    test "$(flatpak info --user --show-origin "$app")" = "$remote"
    profile_roundtrip flatpak stable "$app"
}
