#!/bin/sh
set -eu

format=${1:?package format required}
session=${2:?display server required}
package=${3:?AppImage path or Flatpak application ID required}
gui_test_dir=$(mktemp -d)
app_pid=
peer_pid=
cleanup() {
    for pid in "$app_pid" "$peer_pid"; do
        if [ -n "$pid" ]; then
            kill "$pid" 2>/dev/null || true
            attempts=0
            while kill -0 "$pid" 2>/dev/null && [ "$attempts" -lt 20 ]; do
                attempts=$((attempts + 1))
                sleep 0.1
            done
            if kill -0 "$pid" 2>/dev/null; then kill -KILL "$pid" 2>/dev/null || true; fi
            wait "$pid" 2>/dev/null || true
        fi
    done
    rm -rf "$gui_test_dir"
}
trap cleanup EXIT
export LIBGL_ALWAYS_SOFTWARE=1 APPIMAGE_EXTRACT_AND_RUN=1

test "$session" = x11
unset WAYLAND_DISPLAY WAYLAND_SOCKET
export XDG_SESSION_TYPE=x11
if [ "$format" = flatpak ]; then
    set -- flatpak run --nosocket=wayland --env=XDG_STATE_HOME="$PROFILE_STATE" "$package"
else
    set -- "$package"
fi

log="$gui_test_dir/app.log"
fail() {
    echo "$1" >&2
    tail -n 120 "$log" >&2
    exit 1
}
check_log() {
    if grep -Ei 'error while loading shared libraries|symbol lookup error|undefined symbol|libGL error|MESA: error|MESA-LOADER: failed|Fontconfig error|failed to load driver|cannot open display|could not connect to (the )?(display|Wayland)|X connection .* broken' "$log" >&2; then
        echo 'CI-DESKTOP-010: Application reported a native runtime error' >&2
        exit 1
    fi
}
rendered() {
    expected=${X11_TITLE:?expected X11 title}
    if [ "${EXACT_TITLE:-}" = true ]; then expected="\"$expected\""; fi
    window=$(xwininfo -root -tree | awk -v title="$expected" -v width="${EXPECT_WIDTH:-}" '$1 ~ /^0x/ && index($0,title) && (!width || index($0," "width"x")) && !found {print $1; found=1}')
    [ -n "$window" ]
}

"$@" "${LAUNCH_OPTION:---window}" > "$log" 2>&1 &
app_pid=$!
i=0
until rendered; do
    kill -0 "$app_pid" 2>/dev/null || fail "CI-DESKTOP-003: Native launch failed"
    i=$((i + 1))
    [ "$i" -lt 100 ] || fail "CI-DESKTOP-002: $format did not render on $session"
    sleep 0.25
done
if [ -n "${RESIZE_WIDTH:-}" ]; then
    timeout 10 xdotool windowsize --sync "$window" "$RESIZE_WIDTH" 667
    EXPECT_WIDTH=$RESIZE_WIDTH
fi
sleep 3
if ! kill -0 "$app_pid" 2>/dev/null || ! rendered; then
    fail "CI-DESKTOP-009: $format did not stay open on $session"
fi
check_log
if [ -n "${PEER_TARGET:-}" ]; then
    if [ "$format" = flatpak ]; then
        set -- flatpak run --nosocket=wayland --env=XDG_STATE_HOME="$PEER_STATE" "$PEER_TARGET"
    else
        set -- "$PEER_TARGET"
    fi
    "$@" --window > "$gui_test_dir/peer.log" 2>&1 &
    peer_pid=$!
    i=0
    until xwininfo -root -tree | grep -Fq "\"$PEER_TITLE\""; do
        kill -0 "$peer_pid" || fail "CI-DESKTOP-009: Stable application exited"
        i=$((i + 1))
        [ "$i" -lt 100 ] || fail "CI-DESKTOP-002: Stable window missing"
        sleep 0.25
    done
    kill -0 "$app_pid" && rendered || fail "CI-DESKTOP-009: Development window disappeared"
fi
printf '%s rendered on %s and passed the native launch check\n' "$format" "$session"
