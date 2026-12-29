#!/usr/bin/env bash
settings_path() {
    local area file root
    area=$(yq -er '.desktop.settings.area' .github/project.yml)
    if [[ $2 == stable ]]; then
        file=$(yq -er '.desktop.config' .github/project.yml)
    else
        file=$(yq -er '.desktop.settings.dev_config' .github/project.yml)
    fi
    if [[ $1 == flatpak ]]; then
        root="$HOME/.var/app/$3/$area"
    elif [[ $area == data ]]; then
        root=$XDG_DATA_HOME
    else
        root=$XDG_CONFIG_HOME
    fi
    printf '%s/%s\n' "$root" "$file"
}

# Use a private, explicit state root in both formats, including old Flatpak runtimes.
profile_action() {
    local mode=$1 format=$2 channel=$3 target=$4 width=${5:-640}
    local id title file state language
    if [[ $channel == stable ]]; then
        id=$(yq -er '.id' .github/project.yml)
        title=$(yq -er '.desktop.display_name' .github/project.yml)
    else
        id=$(yq -er '.desktop.dev_id' .github/project.yml)
        title="$(yq -er '.desktop.display_name' .github/project.yml) dev"
    fi
    file=$(settings_path "$format" "$channel" "$id")
    language=$(yq -er ".desktop.settings.$channel.language" .github/project.yml)
    if [[ $format == flatpak ]]; then
        state="$HOME/.var/app/$id/config/test-state"
    else
        state=${XDG_STATE_HOME:?}
    fi
    case "$mode" in
        seed|check)
            python3 "$desktop_scripts/profile.py" "$mode" "$file" "$state" "$language" "$width"
            ;;
        resize|restart)
            local resize= expected=$width
            if [[ $mode == resize ]]; then resize=$width; expected=640; fi
            PROFILE_STATE="$state" LAUNCH_OPTION=--settings CLEAN_CLOSE=false EXACT_TITLE=true \
                X11_TITLE="$title" EXPECT_WIDTH="$expected" RESIZE_WIDTH="$resize" dbus-run-session -- xvfb-run -a \
                sh "$desktop_scripts/gui.sh" "$format" x11 "$target"
            profile_action check "$format" "$channel" "$target" "$width"
            ;;
        *) return 1 ;;
    esac
}

profile_roundtrip() {
    profile_action resize "$@" 713
    profile_action restart "$@" 713
    profile_action restart "$@" 713
}
desktop_scripts=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
