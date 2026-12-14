#!/usr/bin/env bash
# Disposable hosted Linux runner only. Never use an upload key or a real API.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_OS:-} == Linux && ${API_PUBLIC_URL:-} == https://api.example.invalid ]]
: "${ANDROID_HOME:?}" "${RUNNER_TEMP:?}"
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
export ANDROID_UPLOAD_KEYSTORE="$RUNNER_TEMP/emulator-only.jks"
export ANDROID_UPLOAD_KEY_ALIAS="emulator-only"
ANDROID_UPLOAD_KEYSTORE_PASSWORD="$(openssl rand -hex 25)"
export ANDROID_UPLOAD_KEYSTORE_PASSWORD
keytool -genkeypair -alias "$ANDROID_UPLOAD_KEY_ALIAS" -keystore "$ANDROID_UPLOAD_KEYSTORE" \
  -storepass:env ANDROID_UPLOAD_KEYSTORE_PASSWORD -keypass:env ANDROID_UPLOAD_KEYSTORE_PASSWORD \
  -dname "CN=Ephemeral CI" -keyalg RSA -keysize 2048 -validity 2
export GRADLE_OPTS="-Dorg.gradle.workers.max=2 -Dorg.gradle.jvmargs=-Xmx5g -Dorg.gradle.project.reactNativeArchitectures=x86_64,arm64-v8a"
bash scripts/local/android_release_build.sh
apk="apps/mobile/android/app/build/outputs/apk/release/app-release.apk"
unzip -Z1 "$apk" > "$RUNNER_TEMP/apk-files"
grep -q '^lib/arm64-v8a/' "$RUNNER_TEMP/apk-files"
grep -q '^lib/x86_64/' "$RUNNER_TEMP/apk-files"

# Grant the current runner access to its virtual CPU, without changing permissions on a developer machine.
test -c /dev/kvm
if [[ ! -w /dev/kvm ]]; then
  sudo chgrp "$(id -gn)" /dev/kvm
  sudo chmod g+rw /dev/kvm
fi
image="system-images;android-35;default;x86_64"
sdkmanager --install emulator "$image"
echo no | avdmanager create avd --name tender_ci --package "$image" --device pixel_6
adb start-server
emulator -avd tender_ci -no-window -no-audio -no-snapshot -no-boot-anim -gpu swiftshader_indirect \
  -cores 2 -memory 3072 > "$RUNNER_TEMP/emulator.log" 2>&1 &
trap 'adb emu kill >/dev/null 2>&1 || true' EXIT
trap 'tail -50 "$RUNNER_TEMP/emulator.log"; adb logcat -b crash -d -t 60 || true' ERR
timeout 180 adb wait-for-device
for _ in {1..90}; do
  if [[ "$(adb shell getprop sys.boot_completed | tr -d '\r')" == 1 ]]; then break; fi
  sleep 2
done
test "$(adb shell getprop sys.boot_completed | tr -d '\r')" = 1
adb shell input keyevent 82
adb install "$apk"
package=in.onbusiness.gemtendermatch
wait_for_text() {
  for _ in {1..12}; do
    if adb shell uiautomator dump /sdcard/layout.xml >/dev/null 2>&1 &&
      adb exec-out cat /sdcard/layout.xml > "$RUNNER_TEMP/layout.xml" &&
      grep -Fqi "$1" "$RUNNER_TEMP/layout.xml"; then
      echo "Verified Android screen with $1"
      return
    fi
    sleep 2
  done
  echo "Missing Android screen with $1"
  return 1
}
adb shell am start -W -n "$package/.MainActivity"
wait_for_text "Find GeM tenders"
adb shell am force-stop "$package"
adb shell am start -W -a android.intent.action.VIEW -d 'onbusinessgem:///settings' -p "$package"
wait_for_text "Notifications"
wait_for_text "Your data"
