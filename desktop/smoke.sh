#!/bin/sh
set -eu
session=${1:?display server required}
set -- "$PWD"/dist/*-"$(uname -m)".AppImage
test "$#" = 1 && test -f "$1" || { echo "CI-DESKTOP-006: Expected one AppImage" >&2; exit 1; }
package=$1
. /etc/os-release
case "$ID" in
    ubuntu)
        apt-get update -qq
        apt-get install -y --no-install-recommends dbus-daemon labwc weston wlrctl python3 xvfb xauth x11-utils \
            libgl1 libegl1 libopengl0 libgl1-mesa-dri libegl-mesa0 libglx-mesa0 libvulkan1 libfontconfig1 \
            libwayland-client0 libx11-6 libxcb1 libxcursor1 libxi6 libxrandr2 libfreetype6 zlib1g fonts-dejavu-core \
            pipewire libjack-jackd2-0 libasound2t64 libusb-1.0-0
        ;;
    fedora)
        dnf install -y dbus-daemon labwc weston wlrctl python3 xorg-x11-server-Xvfb xorg-x11-xauth xwininfo \
            libglvnd-opengl libglvnd-glx libglvnd-egl mesa-dri-drivers mesa-libEGL vulkan-loader fontconfig \
            libwayland-client libX11 libxcb libXcursor libXi libXrandr freetype zlib-ng-compat dejavu-sans-fonts \
            pipewire-libs pipewire-jack-audio-connection-kit-libs alsa-lib libusb1
        ;;
    *) echo "CI-DESKTOP-007: Unsupported test host" >&2; exit 1 ;;
esac
install -m 755 "$package" /tmp/application.AppImage
if [ "$session" = x11 ]; then
    exec dbus-run-session -- xvfb-run -a sh shared-ci/desktop/gui.sh appimage x11 /tmp/application.AppImage
fi
exec dbus-run-session -- sh shared-ci/desktop/gui.sh appimage wayland /tmp/application.AppImage
