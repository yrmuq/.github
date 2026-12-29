#!/bin/bash
set -euo pipefail
arch=${ARCH:?}
channel=${CHANNEL:?}
profile=.github/project.yml
name=$(yq -er '.name' "$profile")
source=$(yq -er '.desktop.manifest' "$profile")
manifest=$(mktemp "$(dirname "$source")/channel-XXXXXXXX.json")
trap 'rm "$manifest"' EXIT
python3 "$(dirname "$0")/cargo-package.py" flatpak "$channel" "$manifest"
app=$(jq -er '."app-id"' "$manifest")
command=$(jq -er '.command' "$manifest")
runtime=$(jq -er '."runtime-version"' "$manifest")
module=$(jq -er '.modules[0].name' "$manifest")
mkdir -p cargo dist
cargo vendor --locked vendor | sed "s@directory = \".*\"@directory = \"/run/build/$module/vendor\"@" > cargo/config.toml
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
sdk=("org.freedesktop.Sdk//$runtime" "org.freedesktop.Platform//$runtime" "org.freedesktop.Sdk.Extension.rust-stable//$runtime")
flatpak install --user --noninteractive --arch="$arch" flathub "${sdk[@]}"
flatpak update --user --noninteractive "${sdk[@]}"
flatpak-builder --user --arch="$arch" --force-clean --disable-rofiles-fuse \
    --default-branch="$channel" --repo=flatpak-repo "flatpak-build/$arch" "$manifest"
flatpak build-bundle flatpak-repo "dist/$name-$arch.flatpak" "$app" "$channel" --arch="$arch"
dbus-run-session -- flatpak-builder --arch="$arch" --run "flatpak-build/$arch" "$manifest" "$command" --help
