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

"$@" --window > "$gui_test_dir/app.log" 2>&1 &
app_pid=$!
i=0
while kill -0 "$app_pid" 2>/dev/null && [ "$i" -lt 100 ]; do
    if [ "$session" = wayland ]; then
        if grep -Eq 'wl_surface[^.]*\.attach\(wl_buffer' "$gui_test_dir/app.log"; then
            printf '%s rendered a native Wayland surface\n' "$format"
            exit 0
        fi
    else
        expected=${X11_TITLE:?expected X11 title}
        if [ "${EXACT_TITLE:-}" = true ]; then expected="\"$expected\""; fi
        if xwininfo -root -tree | grep -Fq "$expected"; then
            printf '%s opened a native X11 window\n' "$format"
            exit 0
        fi
    fi
    i=$((i + 1))
    sleep 0.25
done
echo "CI-DESKTOP-003: Native launch failed" >&2
cat "$gui_test_dir/app.log" >&2
if ! kill -0 "$app_pid" 2>/dev/null; then
    status=0
    wait "$app_pid" || status=$?
    app_pid=
    case "$status" in 134|139) exit "$status" ;; esac
fi
echo "CI-DESKTOP-002: $format did not render on $session" >&2
exit 1
