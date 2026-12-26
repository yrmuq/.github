#!/bin/sh
set -eu
appdir=$(realpath "${1:?AppDir required}")
arch=$(uname -m)
name="${APP_NAME:?}-$arch.AppImage"
tool="$RUNNER_TEMP/appimagetool"
case "$arch" in
    x86_64) sha=e8c1169c4af66c3184d7ee110713d4be04befe671fa358e2c1591ee840553b03 ;;
    aarch64) sha=d6a061996de690434996c2a523eafedd0a23780aaf02d69ce364537e71607e94 ;;
    *) echo "CI-DESKTOP-005: Unsupported architecture" >&2; exit 1 ;;
esac
curl -fsSL --retry 3 "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-$arch.AppImage" -o "$tool"
echo "$sha  $tool" | sha256sum -c -
chmod +x "$tool"
mkdir -p dist
cd dist
expected=
set --
if [ "$CHANNEL" = stable ]; then
    expected="gh-releases-zsync|${GITHUB_REPOSITORY%/*}|${GITHUB_REPOSITORY#*/}|latest|$name.zsync"
    set -- -u "$expected"
fi
ARCH="$arch" APPIMAGE_EXTRACT_AND_RUN=1 "$tool" --no-appstream "$@" "$appdir" "$PWD/$name"
chmod +x "$name"
test "$(./"$name" --appimage-updateinformation)" = "$expected"
if [ "$CHANNEL" = stable ]; then
    for field in "Filename: $name" "URL: $name" "Length: $(stat -c %s "$name")" "SHA-1: $(sha1sum "$name" | cut -d' ' -f1)"; do
        grep -aFx "$field" "$name.zsync"
    done
else
    test ! -e "$name.zsync"
fi
