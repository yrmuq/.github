#!/usr/bin/env bash
# Sourced by the read-only installation tests. Older profiles use a file marker.
settings_enabled() {
    yq -e '.desktop.settings != null' .github/project.yml >/dev/null
}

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

settings_seed() {
    # Require the app itself to have created this file at the chosen location.
    [[ -s "$1" && ! -L "$1" ]] || { echo "CI-DESKTOP-012: No saved $2 settings" >&2; return 1; }
    yq -o=json -I=0 ".desktop.settings.$2" .github/project.yml > "$1"
}

settings_check() {
    local expected
    expected=$(yq -o=json -I=0 ".desktop.settings.$2" .github/project.yml)
    # eframe writes a string map in RON with a trailing comma, in arbitrary order.
    if ! sed -zE 's/,[[:space:]]*\}[[:space:]]*$/}/' "$1" |
            jq -es --argjson expected "$expected" 'length == 1 and
            (.[0] as $saved | $expected | to_entries | all(.value == $saved[.key]))' >/dev/null; then
        echo "CI-DESKTOP-012: Missing or changed $2 settings" >&2
        return 1
    fi
}

resize_enabled() {
    yq -e '.desktop.settings.resize == true' .github/project.yml >/dev/null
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
