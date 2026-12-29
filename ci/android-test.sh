set -euo pipefail
base=$(yq -r '.id' .github/project.yml)
name=$(yq -r '.name' .github/project.yml)
activity="$base$(yq -r '.android.activity' .github/project.yml)"
suffixes=("")
if [[ "$INCLUDE_FOSS" == true ]] && yq -e '.android.flavors' .github/project.yml >/dev/null; then
  suffixes+=("-foss")
fi
IFS=',' read -ra hashes <<< "$SIGNED"
apks=(dist/*.apk)
test "${#apks[@]}" = "${#suffixes[@]}"
test "${#hashes[@]}" = "${#suffixes[@]}"
start() {
  adb shell am start -W -S -n "$1/$activity"
  sleep 3
  adb shell pidof "$1" || { echo "CI-ANDROID-010: Application stopped" >&2; adb logcat -d -b crash; exit 1; }
}
for i in "${!suffixes[@]}"; do
  suffix=${suffixes[i]}
  app="$base${suffix/-/.}"
  stable=$app
  if [ "$MODE" != stable ]; then app="$app.dev"; fi
  apk="dist/$name$suffix-${VERSION_NAME#v}.apk"
  echo "${hashes[i]#sha256:}  $apk" | sha256sum -c -
  if [[ "$MODE" == dev && -f "coexist$suffix.apk" ]]; then
    adb install "coexist$suffix.apk"
    start "$stable"
    adb shell "mkdir -p /data/data/$stable/files && touch /data/data/$stable/files/stable-marker"
  fi
  previous="previous$suffix.apk"
  if [ ! -f "$previous" ]; then cp "$apk" "$previous"; fi
  adb install "$previous"
  start "$app"
  adb shell am force-stop "$app"
  adb shell "mkdir -p /data/data/$app/files && touch /data/data/$app/files/upgrade-marker"
  export APP_ID="$app"
  if yq -e '.commands.seed' .github/project.yml >/dev/null; then
    python3 shared-ci/ci/project.py run seed
  fi
  adb install -r "$apk"
  start "$app"
  adb shell "test -f /data/data/$app/files/upgrade-marker"
  python3 shared-ci/ci/project.py run test
  if [[ "$MODE" == dev && -f "coexist$suffix.apk" ]]; then
    adb uninstall "$app"
    start "$stable"
    adb shell "test -f /data/data/$stable/files/stable-marker"
  fi
  echo "${hashes[i]#sha256:}  $apk" | sha256sum -c -
done
echo "hash=$SIGNED" >> "$GITHUB_OUTPUT"
