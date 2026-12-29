#!/bin/bash
set -euo pipefail
field() { yq -r ".$1" .github/project.yml; }
app=$(field id)
name=$(field name)
key=$(field desktop.key)
url=$(field desktop.url)
remote=$(field desktop.remote)
setting="$HOME/.var/app/$app/config/$(field desktop.config)"
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
cargo=false
if [[ $1 != restore && $(field desktop.package_layout) == cargo ]]; then
    cargo=true
    source "$(dirname "$0")/cargo/upgrade-flatpak.sh"
fi
if [ "$1" = deployed ]; then
    mkdir -p "$RUNNER_TEMP/live"
    for item in summary summary.sig "$key"; do
        curl -fsSL --retry 5 "$url$item" -o "$RUNNER_TEMP/live/$item"
    done
    (cd "$RUNNER_TEMP/live" && sha256sum -c "$GITHUB_WORKSPACE/pages.sha256")
    flatpak install --user --noninteractive "./dist/$name.flatpakref"
    test "$(flatpak info --user --show-origin "$app")" = "$remote"
    test "$(flatpak info --user --show-commit "$app")" = "$(cat commit-$(uname -m))"
    if $cargo && [[ ${FIRST_RELEASE:-true} != true ]]; then deployed_update; fi
    exit
fi
if [ "$1" != restore ]; then tar xf pages/artifact.tar -C flatpak-repo; fi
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
    if $cargo; then
        before_update
    else
        mkdir -p "$(dirname "$setting")"
        printf '{"language":"ru"}\n' > "$RUNNER_TEMP/settings"
        cp "$RUNNER_TEMP/settings" "$setting"
    fi
    flatpak remote-modify --user --gpg-import="flatpak-repo/$key" --url="file://$PWD/flatpak-repo" "$remote"
    flatpak update --user --noninteractive "$app"
    if $cargo; then after_update; else cmp "$RUNNER_TEMP/settings" "$setting"; fi
else
    flatpak remote-add --user --gpg-import="flatpak-repo/$key" "$remote" "file://$PWD/flatpak-repo"
    flatpak install --user --noninteractive "$remote" "$app//stable"
fi
ostree --repo=flatpak-repo rev-parse "app/$app/$(uname -m)/stable" > "commit-$(uname -m)"
test "$(flatpak info --user --show-commit "$app")" = "$(cat commit-$(uname -m))"
test "$(flatpak info --user --show-origin "$app")" = "$remote"
ostree --repo=check init --mode=archive
flatpak build-import-bundle check "dist/$name-$(uname -m).flatpak"
test "$(ostree --repo=check rev-parse "app/$app/$(uname -m)/stable")" = "$(cat commit-$(uname -m))"
