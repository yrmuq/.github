#!/bin/sh
set -eu
session=${1:?display server required}
set -- "$PWD"/dist/*-$(uname -m).AppImage
test "$#" = 1 && test -f "$1" || exit 1
package=$1
. /etc/os-release
case "$ID" in
    ubuntu)
        apt-get update -qq
        apt-get install -y --no-install-recommends dbus-daemon weston xvfb xauth x11-utils             libgl1 libegl1 libgl1-mesa-dri libegl-mesa0 libglx-mesa0 libfontconfig1             libwayland-client0 libx11-6 libxcb1 libxcursor1 libxi6 libxrandr2 libfreetype6 zlib1g fonts-dejavu-core
        ;;
    fedora)
        dnf install -y dbus-daemon weston xorg-x11-server-Xvfb xorg-x11-xauth xwininfo             libglvnd-glx libglvnd-egl mesa-dri-drivers mesa-libEGL fontconfig             libwayland-client libX11 libxcb libXcursor libXi libXrandr freetype zlib-ng-compat dejavu-sans-fonts
        ;;
    *) exit 1 ;;
esac
install -m 755 "$package" /tmp/application.AppImage
if [ "$session" = x11 ]; then
    exec dbus-run-session -- xvfb-run -a sh shared-ci/desktop/gui.sh appimage x11 /tmp/application.AppImage
fi
exec dbus-run-session -- sh shared-ci/desktop/gui.sh appimage wayland /tmp/application.AppImage
