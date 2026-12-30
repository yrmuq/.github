set -euo pipefail
sudo chown "$(id -u)" /dev/kvm
image='system-images;android-35;google_apis;x86_64'
sdkmanager 'emulator' 'platform-tools' "$image"
export ANDROID_USER_HOME="$RUNNER_TEMP/package-android"
export ANDROID_EMULATOR_HOME="$ANDROID_USER_HOME"
export ANDROID_AVD_HOME="$ANDROID_USER_HOME/avd"
mkdir -p "$ANDROID_AVD_HOME"
echo no | avdmanager create avd --force -n phone --package "$image" --device pixel_6 --path "$ANDROID_AVD_HOME/phone.avd"
"$ANDROID_HOME/emulator/emulator" -list-avds | grep -Fx phone
"$ANDROID_HOME/emulator/emulator" -avd phone -no-window -no-snapshot -no-audio -no-boot-anim -gpu swiftshader_indirect -camera-back none -camera-front none > "$RUNNER_TEMP/emulator.log" 2>&1 &
trap 'tail -50 "$RUNNER_TEMP/emulator.log"' ERR
timeout 240 adb wait-for-device
for _ in {1..120}; do
  if [ "$(adb shell getprop sys.boot_completed | tr -d '\r')" = 1 ]; then break; fi
  sleep 2
done
test "$(adb shell getprop sys.boot_completed | tr -d '\r')" = 1
adb root
adb wait-for-device
adb shell input keyevent 82
adb shell settings put global window_animation_scale 0
adb shell settings put global transition_animation_scale 0
adb shell settings put global animator_duration_scale 0
