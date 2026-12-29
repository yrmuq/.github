#!/bin/sh
set -eu
# Preserve Ubuntu mirror signature verification.
sudo find /etc/apt -type f \( -name '*.list' -o -name '*.sources' \) -exec sed -i -E \
  -e 's@mirror\+file:/etc/apt/apt(-security)?-mirrors.txt@https://mirror.math.princeton.edu/pub/ubuntu@g' \
  -e 's@https?://(azure.archive|archive|security).ubuntu.com/ubuntu/?@https://mirror.math.princeton.edu/pub/ubuntu/@g' {} +
sudo apt-get update
sudo apt-get install -y pkg-config librsvg2-bin libfontconfig1-dev libxkbcommon-dev libxkbcommon-x11-0 libwayland-dev libgl1-mesa-dev libegl1-mesa-dev libx11-dev libxcursor-dev libxrandr-dev libxi-dev file dbus-daemon desktop-file-utils xvfb xauth x11-utils xdotool zsync flatpak flatpak-builder gnupg ostree
