#!/usr/bin/env bash
# Run only on a disposable Actions runner, with the package under test still unrenamed.
set -euo pipefail
[[ "$CHANNEL" == test && "$GITHUB_ACTIONS" == true ]]
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
title=$(yq -er '.desktop.title' .github/project.yml)
stable=$(yq -er '.id' .github/project.yml)
dev=$(yq -er '.desktop.dev_id' .github/project.yml)
config=$(yq -er '.desktop.config' .github/project.yml)
ext=AppImage
if [[ "$FORMAT" == flatpak ]]; then ext=flatpak; fi
file="$APP_NAME-$ARCH.$ext"
candidate="$PWD/dist/$file"
previous="$work/$file"
prior=false
gh api "repos/$GITHUB_REPOSITORY/releases" --paginate --jq '.[] | select(.draft == false and .prerelease == false) | .id' > "$work/releases"
if [[ -s "$work/releases" ]]; then
    gh api "repos/$GITHUB_REPOSITORY/releases/latest" > "$work/latest"
    digest=$(jq -er --arg file "$file" '.assets[] | select(.name==$file) | .digest' "$work/latest")
    [[ "$digest" =~ ^sha256:[a-f0-9]{64}$ ]]
    gh release download "$(jq -er .tag_name "$work/latest")" -R "$GITHUB_REPOSITORY" -p "$file" -O "$previous"
    echo "${digest#sha256:}  $previous" | sha256sum -c -
    prior=true
fi
unset GH_TOKEN
source shared-ci/desktop/settings.sh
persistent=false
if settings_enabled; then persistent=true; fi
sh shared-ci/desktop/install.sh xvfb xauth x11-utils dbus-daemon
launch() {
    X11_TITLE="$1" EXACT_TITLE=true dbus-run-session -- xvfb-run -a sh shared-ci/desktop/gui.sh "$FORMAT" x11 "$2"
}
launcher() {
    grep -Fxq "Name=$2" "$1" || { echo "CI-DESKTOP-008: Incorrect launcher name" >&2; exit 1; }
}
if [[ "$FORMAT" == appimage ]]; then
    export XDG_DATA_HOME="$work/data" XDG_CONFIG_HOME="$work/config" XDG_CACHE_HOME="$work/cache"
    mkdir -p "$XDG_DATA_HOME/applications"
    state="$XDG_DATA_HOME/$config"
    stable_target="$work/$stable/app"
    dev_target="$work/$dev/app"
    install_image() {
        local image=$1 id=$2 label=$3 dir="$work/$2"
        mkdir -p "$dir"
        install -m755 "$image" "$dir/app"
        (cd "$dir" && ./app --appimage-extract '*.desktop' >/dev/null)
        launcher "$dir/squashfs-root/$id.desktop" "$label"
        install -m644 "$dir/squashfs-root/$id.desktop" "$XDG_DATA_HOME/applications/"
    }
    if $prior; then
        install_image "$previous" "$stable" "$title"
        launch "$title" "$work/$stable/app"
        sha256sum "$work/$stable/app" "$XDG_DATA_HOME/applications/$stable.desktop" > "$work/baseline"
    fi
else
    state="$HOME/.var/app/$stable/data/$config"
    stable_target="$stable//stable"
    dev_target="$dev//test"
    if $prior; then
        flatpak install --user --noninteractive --bundle "$previous"
        stable_path=$(flatpak info --user --show-location "$stable//stable")
        launcher "$stable_path/files/share/applications/$stable.desktop" "$title"
        launch "$title" "$stable//stable"
        flatpak info --user --show-commit "$stable//stable" > "$work/baseline"
    fi
fi
if $persistent; then
    state=$(settings_path "$FORMAT" stable "$stable")
    dev_state=$(settings_path "$FORMAT" dev "$dev")
    if $prior; then
        settings_seed "$state" stable
        launch "$title" "$stable_target"
        settings_check "$state" stable
    fi
fi
if $prior; then
    mkdir -p "$(dirname "$state")"
    printf 'stable-%s\n' "$RANDOM" > "$state.coexist"
    sha256sum "$state.coexist" > "$work/state"
    if [[ -f "$state" ]]; then sha256sum "$state" >> "$work/state"; fi
fi
packages=("$candidate")
baseline="$RUNNER_TEMP/desktop-baseline/$FORMAT"
if $persistent; then
    if [[ -s "$baseline" ]] && ! cmp -s "$baseline" "$candidate"; then
        packages=("$baseline" "$candidate")
    else
        echo "::notice::No distinct earlier $FORMAT build available. Testing a fresh installation and restart."
    fi
else
    packages=("$candidate" "$candidate")
fi
for i in "${!packages[@]}"; do
    if [[ "$FORMAT" == appimage ]]; then
        install_image "${packages[$i]}" "$dev" "$title dev"
    else
        flatpak install --user --noninteractive --reinstall --bundle "${packages[$i]}"
        location=$(flatpak info --user --show-location "$dev//test")
        launcher "$location/files/share/applications/$dev.desktop" "$title dev"
    fi
    if $persistent && (( i > 0 )); then settings_check "$dev_state" dev; fi
    launch "$title dev" "$dev_target"
    if $persistent; then
        if (( i == 0 )); then
            settings_seed "$dev_state" dev
            launch "$title dev" "$dev_target"
        fi
        settings_check "$dev_state" dev
    fi
    if $prior; then sha256sum -c "$work/state"; fi
done
if [[ "$FORMAT" == appimage ]]; then
    rm "$work/$dev/app" "$XDG_DATA_HOME/applications/$dev.desktop"
    if $prior; then sha256sum -c "$work/baseline"; fi
else
    flatpak uninstall --user --noninteractive "$dev//test"
    if $prior; then flatpak info --user --show-commit "$stable//stable" | cmp "$work/baseline" -; fi
fi
if $prior; then
    sha256sum -c "$work/state"
    launch "$title" "$stable_target"
    if $persistent; then settings_check "$state" stable; else sha256sum -c "$work/state"; fi
    if [[ $FORMAT == flatpak ]]; then flatpak uninstall --user --noninteractive "$stable//stable"; fi
fi
