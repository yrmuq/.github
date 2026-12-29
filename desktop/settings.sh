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
