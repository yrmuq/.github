#!/bin/sh
set -eu
export APPIMAGE_EXTRACT_AND_RUN=1
root=$(pwd)
inspection=$(mktemp -d)
trap 'find "$inspection" -depth -delete' EXIT
package="$root/${1:?AppImage path}"
(cd "$inspection" && env -u APPIMAGE_EXTRACT_AND_RUN "$package" --appimage-extract >/dev/null)
find "$inspection/squashfs-root" \( -type f -o -type l \) -name '*.so*' -printf '%f\n' |
while IFS= read -r library; do
    if sh "$(dirname "$0")/excluded-library.sh" "$library"; then
        printf 'CI-DESKTOP-004: AppImage contains an excluded library: %s\n' "$library" >&2
        exit 1
    fi
done
