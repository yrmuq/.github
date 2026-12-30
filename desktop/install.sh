#!/bin/sh
set -eu

sources="${RUNNER_TEMP:?}/shared-ubuntu.sources"
sed -E 's@https?://(azure.archive|archive|security).ubuntu.com/ubuntu/?@https://mirror.math.princeton.edu/pub/ubuntu/@g' \
    /etc/apt/sources.list.d/ubuntu.sources > "$sources"
apt() {
    sudo apt-get -o Dir::Etc::sourceparts=- -o "Dir::Etc::sourcelist=$sources" \
        -o Acquire::http::Timeout=15 -o Acquire::https::Timeout=15 -o Acquire::Retries=2 "$@"
}
# Headless Weston has no wl_seat. Supply the same native Wayland session as
# desktop/smoke.sh for clients that require a keyboard or pointer at startup.
case " $* " in
    *" labwc "*) ;;
    *" weston "*) set -- "$@" labwc ;;
esac
apt update
apt install -y --no-install-recommends "$@"
