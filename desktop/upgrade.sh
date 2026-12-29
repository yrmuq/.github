#!/bin/bash
set -euo pipefail
source "$(dirname "$0")/settings.sh"
[[ $GITHUB_ACTIONS == true ]]
case "$1" in
    previous)
        profile_action seed appimage stable "$2"
        PROFILE_STATE="$XDG_STATE_HOME" CLEAN_CLOSE=false EXACT_TITLE=true \
            X11_TITLE=$(yq -er '.desktop.title' .github/project.yml) \
            dbus-run-session -- xvfb-run -a sh "$desktop_scripts/gui.sh" appimage x11 "$2"
        profile_action check appimage stable "$2"
        ;;
    current)
        profile_action check appimage stable "$2"
        profile_roundtrip appimage stable "$2"
        ;;
    *) exit 1 ;;
esac
