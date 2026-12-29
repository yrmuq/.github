#!/bin/sh
set -eu

format=${1:?package format required}
session=${2:?display server required}
package=${3:?AppImage path or Flatpak application ID required}
gui_test_dir=$(mktemp -d)
app_pid=
compositor_pid=
cleanup() {
    if [ -n "$app_pid" ]; then kill "$app_pid" 2>/dev/null || true; fi
    if [ -n "$compositor_pid" ]; then kill "$compositor_pid" 2>/dev/null || true; fi
    rm -rf "$gui_test_dir"
}
trap cleanup EXIT
export LIBGL_ALWAYS_SOFTWARE=1 APPIMAGE_EXTRACT_AND_RUN=1

if [ "$session" = wayland ]; then
    unset DISPLAY WAYLAND_SOCKET
    export XDG_SESSION_TYPE=wayland
    export XDG_RUNTIME_DIR="$gui_test_dir/runtime"
    mkdir -m 700 "$XDG_RUNTIME_DIR"
    if command -v labwc >/dev/null 2>&1; then
        mkdir -p "$gui_test_dir/labwc-cfg"
        WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman \
            XDG_CONFIG_HOME="$gui_test_dir/labwc-cfg" \
            labwc -d > "$gui_test_dir/compositor.log" 2>&1 &
        compositor_pid=$!
        i=0
        WAYLAND_DISPLAY=
        while [ -z "$WAYLAND_DISPLAY" ]; do
            for sock in "$XDG_RUNTIME_DIR"/wayland-*; do
                if [ -S "$sock" ]; then
                    WAYLAND_DISPLAY=$(basename "$sock")
                    break
                fi
            done
            if [ -n "$WAYLAND_DISPLAY" ]; then break; fi
            i=$((i + 1))
            if [ "$i" -ge 60 ] || ! kill -0 "$compositor_pid" 2>/dev/null; then
                cat "$gui_test_dir/compositor.log" >&2
                echo "CI-DESKTOP-001: No Wayland socket" >&2
                exit 1
            fi
            sleep 0.25
        done
        export WAYLAND_DISPLAY
    else
        export WAYLAND_DISPLAY=wayland-ci-test
        weston --no-config --backend=headless-backend.so --socket="$WAYLAND_DISPLAY" --idle-time=0 \
            --log="$gui_test_dir/compositor.log" &
        compositor_pid=$!
        i=0
        while [ ! -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ]; do
            i=$((i + 1))
            if [ "$i" -ge 60 ] || ! kill -0 "$compositor_pid" 2>/dev/null; then
                cat "$gui_test_dir/compositor.log" >&2
                echo "CI-DESKTOP-001: No Wayland socket" >&2
                exit 1
            fi
            sleep 0.25
        done
    fi
    export WAYLAND_DEBUG=client
else
    unset WAYLAND_DISPLAY WAYLAND_SOCKET
    export XDG_SESSION_TYPE=x11
fi

if [ "$format" = flatpak ]; then
    if [ "$session" = wayland ]; then
        set -- flatpak run --nosocket=x11 --nosocket=fallback-x11 --env=WAYLAND_DEBUG=client "$package"
    else
        set -- flatpak run --nosocket=wayland "$package"
    fi
else
    set -- "$package"
fi

log="$gui_test_dir/app.log"
fail() {
    echo "$1" >&2
    tail -n 120 "$log" >&2
    if ! kill -0 "$app_pid" 2>/dev/null; then
        status=0
        wait "$app_pid" || status=$?
        app_pid=
        case "$status" in 134|139) exit "$status" ;; esac
    fi
    exit 1
}
check_log() {
    if grep -Ei 'error while loading shared libraries|symbol lookup error|undefined symbol|libGL error|MESA: error|MESA-LOADER: failed|Fontconfig error|failed to load driver|cannot open display|could not connect to (the )?(display|Wayland)|X connection .* broken' "$log" >&2; then
        echo 'CI-DESKTOP-010: Application reported a native runtime error' >&2
        exit 1
    fi
}
rendered() {
    if [ "$session" = wayland ]; then
        grep -Eq 'wl_surface[^.]*\.attach\(wl_buffer' "$log"
    else
        expected=${X11_TITLE:?expected X11 title}
        if [ "${EXACT_TITLE:-}" = true ]; then expected="\"$expected\""; fi
        window=$(xwininfo -root -tree | awk -v title="$expected" '$1 ~ /^0x/ && index($0,title) && !found {print $1; found=1}')
        [ -n "$window" ]
    fi
}

"$@" --window > "$log" 2>&1 &
app_pid=$!
i=0
until rendered; do
    kill -0 "$app_pid" 2>/dev/null || fail "CI-DESKTOP-003: Native launch failed"
    i=$((i + 1))
    [ "$i" -lt 100 ] || fail "CI-DESKTOP-002: $format did not render on $session"
    sleep 0.25
done
sleep 3
if ! kill -0 "$app_pid" 2>/dev/null || ! rendered; then
    fail "CI-DESKTOP-009: $format did not stay open on $session"
fi
check_log
# Opt in only for applications that exit on a normal window close.
if [ -z "${CLEAN_CLOSE:-}" ] && command -v yq >/dev/null 2>&1 && [ -f .github/project.yml ]; then
    CLEAN_CLOSE=$(yq -r '.desktop.settings != null and .desktop.package_layout != "cargo"' .github/project.yml)
fi
if [ "${CLEAN_CLOSE:-false}" = true ]; then
    if [ "$session" = wayland ]; then
        unset WAYLAND_DEBUG
        timeout 5 wlrctl toplevel close || fail 'CI-DESKTOP-011: Wayland close failed'
    else
        python3 "$(dirname "$0")/close-x11.py" "$window" || fail 'CI-DESKTOP-011: X11 close failed'
    fi
    i=0
    while kill -0 "$app_pid" 2>/dev/null; do
        i=$((i + 1))
        [ "$i" -lt 40 ] || fail 'CI-DESKTOP-011: Application did not quit after close'
        sleep 0.25
    done
    status=0
    wait "$app_pid" || status=$?
    app_pid=
    if [ "$status" != 0 ]; then
        tail -n 120 "$log" >&2
        echo "CI-DESKTOP-011: Application exited with status $status" >&2
        case "$status" in 134|139) exit "$status" ;; esac
        exit 1
    fi
    check_log
fi
printf '%s rendered on %s and passed the native launch check\n' "$format" "$session"
