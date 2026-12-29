#!/bin/bash
set -euo pipefail
field() { yq -r ".$1" .github/project.yml; }
app=$(field id)
arch=$(uname -m)
name=$(field name)
key=$(field desktop.key)
url=$(field desktop.url)
remote=$(field desktop.remote)
setting="$HOME/.var/app/$app/config/$(field desktop.config)"
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
source "$(dirname "$0")/settings.sh"
if [ "$1" = deployed ]; then
    mkdir -p "$RUNNER_TEMP/live"
    for item in summary summary.sig "$key"; do
        curl -fsSL --retry 5 "$url$item" -o "$RUNNER_TEMP/live/$item"
    done
    (cd "$RUNNER_TEMP/live" && sha256sum -c "$GITHUB_WORKSPACE/pages.sha256")
    flatpak install --user --noninteractive "./dist/$name.flatpakref"
    test "$(flatpak info --user --show-origin "$app")" = "$remote"
    test "$(flatpak info --user --show-commit "$app")" = "$(cat "commit-$arch")"
    if resize_enabled && [[ ${FIRST_RELEASE:-true} != true ]]; then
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
    fi
    exit
fi
if [ "$1" != restore ]; then tar xf pages/artifact.tar -C flatpak-repo; fi
check_settings=false
if settings_enabled; then
    setting=$(settings_path flatpak stable "$app")
    # The restoration job signs packages. Never run the application there.
    if [[ $1 == candidate ]]; then
        check_settings=true
        launch() {
            local close=true state_dir=
            if resize_enabled; then close=false; state_dir="$HOME/.var/app/$app/config/test-state"; fi
            PROFILE_STATE="$state_dir" X11_TITLE=$(field desktop.title) \
                EXACT_TITLE=true CLEAN_CLOSE="$close" dbus-run-session -- \
                xvfb-run -a sh "$(dirname "$0")/gui.sh" flatpak x11 "$app//stable"
        }
    fi
fi
(cd flatpak-repo && sha256sum -c "$GITHUB_WORKSPACE/pages.sha256")
if [ "${FIRST_RELEASE:-false}" != true ]; then
    if [ "$1" = restore ]; then
        prior_url=$url
        prior_key="flatpak-repo/$key"
    else
        source "$(dirname "$0")/previous.sh"
    fi
    flatpak remote-add --user --gpg-import="$prior_key" "$remote" "$prior_url"
    flatpak install --user --noninteractive "$remote" "$app//stable"
    if $check_settings && resize_enabled; then
        flatpak info --user --show-commit "$app" > "commit-previous-$arch"
        profile_action seed flatpak stable "$app"
        launch
        profile_action check flatpak stable "$app"
    elif $check_settings; then
        launch
        settings_seed "$setting" stable
        launch
        settings_check "$setting" stable
    else
        mkdir -p "$(dirname "$setting")"
        setting="$setting.upgrade-marker"
        printf '%s\n' "$app" > "$RUNNER_TEMP/settings"
        cp "$RUNNER_TEMP/settings" "$setting"
    fi
    flatpak remote-modify --user --gpg-import="flatpak-repo/$key" --url="file://$PWD/flatpak-repo" "$remote"
    flatpak update --user --noninteractive "$app"
    if $check_settings && resize_enabled; then
        profile_action check flatpak stable "$app"
        profile_roundtrip flatpak stable "$app"
    elif $check_settings; then
        settings_check "$setting" stable
        launch
        settings_check "$setting" stable
    else
        cmp "$RUNNER_TEMP/settings" "$setting"
    fi
else
    flatpak remote-add --user --gpg-import="flatpak-repo/$key" "$remote" "file://$PWD/flatpak-repo"
    flatpak install --user --noninteractive "$remote" "$app//stable"
fi
ostree --repo=flatpak-repo rev-parse "app/$app/$arch/stable" > "commit-$arch"
test "$(flatpak info --user --show-commit "$app")" = "$(cat "commit-$arch")"
test "$(flatpak info --user --show-origin "$app")" = "$remote"
ostree --repo=check init --mode=archive
flatpak build-import-bundle check "dist/$name-$arch.flatpak"
test "$(ostree --repo=check rev-parse "app/$app/$arch/stable")" = "$(cat "commit-$arch")"
grep -Fxq "# Commit-$arch=$(cat "commit-$arch")" "dist/$name.flatpakref" || {
    echo 'CI-DESKTOP-013: Flatpak commit differs from the signed reference' >&2
    exit 1
}
