#!/usr/bin/env bash
# The downloadable bundle stays fixed, while a .flatpakref follows the live channel.
set -euo pipefail
name=${APP_NAME:?}
id=${APP_ID:?}
arch=$(uname -m)
bundle="$name-$arch.flatpak"
ref="$name.flatpakref"
commit_error() { echo 'CI-DESKTOP-013: Flatpak commit differs from the tagged package' >&2; exit 1; }
if [[ "$1" == download ]]; then
    [[ "$RELEASE_TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]
    [[ "$name" == "$(yq -er .name .github/project.yml)" && "$id" == "$(yq -er .id .github/project.yml)" ]]
    cd "$(mktemp -d "$RUNNER_TEMP/package-XXXXXXXX")"
    gh release download "$RELEASE_TAG" --repo "$GITHUB_REPOSITORY" -p SHA256SUMS -p "$ref" -p "$bundle"
    unset GH_TOKEN
    for file in "$ref" "$bundle"; do grep -Fx "$(sha256sum "$file")" SHA256SUMS; done
fi
if [[ "$1" == channel ]]; then
    sed -n 's/^GPGKey=//p' "$ref" | base64 -d > channel-key.gpg
    flatpak remote-add --user --gpg-import=channel-key.gpg channel "$(sed -n 's/^Url=//p' "$ref")"
    live=$(flatpak remote-info --user --show-commit channel "$id//stable")
    [[ "$live" == "$(cat signed-commit)" ]] || commit_error
    exit 0
fi
grep -Fx "Name=$id" "$ref"
grep -Fx 'Branch=stable' "$ref"
ostree --repo=check init --mode=archive
flatpak build-import-bundle check "$bundle"
expected=$(ostree --repo=check rev-parse "app/$id/$arch/stable")
if grep -q '^# Commit-' "$ref"; then
    [[ "$(sed -n "s/^# Commit-$arch=//p" "$ref")" == "$expected" ]] || commit_error
else
    echo '::notice::Older release without a recorded commit. Checking the tagged bundle directly.'
fi
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user --noninteractive --bundle "./$bundle"
[[ "$(flatpak info --user --show-commit "$id//stable")" == "$expected" ]] || commit_error
echo "$expected" > signed-commit
