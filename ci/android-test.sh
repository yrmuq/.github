set -euo pipefail
app=$(yq -r '.id' .github/project.yml)
activity="$app$(yq -r '.android.activity' .github/project.yml)"
if [ "$MODE" != stable ]; then app="$app.dev"; fi
apk=(dist/*.apk)
test "${#apk[@]}" = 1
echo "${SIGNED#sha256:}  $apk" | sha256sum -c -
start() {
  adb shell am start -W -S -n "$app/$activity"
  sleep 3
  adb shell pidof "$app" || { echo "CI-ANDROID-010: Application stopped" >&2; adb logcat -d -b crash; exit 1; }
}
if [ ! -f previous.apk ]; then
  cp "$apk" previous.apk
fi
adb install previous.apk
start
adb shell am force-stop "$app"
adb shell "mkdir -p /data/data/$app/files && touch /data/data/$app/files/upgrade-marker"
if yq -e '.commands.seed' .github/project.yml >/dev/null; then
  export APP_ID="$app"
  python3 shared-ci/ci/project.py run seed
fi
adb install -r "$apk"
start
adb shell "test -f /data/data/$app/files/upgrade-marker"
export APP_ID="$app"
python3 shared-ci/ci/project.py run test
echo "hash=$SIGNED" >> "$GITHUB_OUTPUT"
