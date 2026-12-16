#!/usr/bin/env bash
# Disposable hosted Linux runner only. Never use an upload key or a real API.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_OS:-} == Linux && ${API_PUBLIC_URL:-} == https://api.example.invalid ]]
: "${ANDROID_HOME:?}" "${RUNNER_TEMP:?}"
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
# Keep the SDK manager and emulator on the same AVD directory even if the
# runner sets XDG_CONFIG_HOME. Verify discovery before starting Gradle.
export ANDROID_USER_HOME="$RUNNER_TEMP/android-user"
export ANDROID_EMULATOR_HOME="$ANDROID_USER_HOME"
export ANDROID_AVD_HOME="$ANDROID_USER_HOME/avd"
mkdir -p "$ANDROID_AVD_HOME"
image="system-images;android-35;default;x86_64"
sdkmanager --install emulator "$image"
echo no | avdmanager create avd --name tender_ci --package "$image" --device pixel_6 \
  --path "$ANDROID_AVD_HOME/tender_ci.avd"
test -s "$ANDROID_AVD_HOME/tender_ci.ini"
emulator -list-avds | grep -Fx tender_ci

export ANDROID_UPLOAD_KEYSTORE="$RUNNER_TEMP/emulator-only.jks"
export ANDROID_UPLOAD_KEY_ALIAS="emulator-only"
ANDROID_UPLOAD_KEYSTORE_PASSWORD="$(openssl rand -hex 25)"
export ANDROID_UPLOAD_KEYSTORE_PASSWORD
keytool -genkeypair -alias "$ANDROID_UPLOAD_KEY_ALIAS" -keystore "$ANDROID_UPLOAD_KEYSTORE" \
  -storepass:env ANDROID_UPLOAD_KEYSTORE_PASSWORD -keypass:env ANDROID_UPLOAD_KEYSTORE_PASSWORD \
  -dname "CN=Ephemeral CI" -keyalg RSA -keysize 2048 -validity 2
export GRADLE_OPTS="-Dorg.gradle.workers.max=2 -Dorg.gradle.jvmargs=-Xmx5g -Dorg.gradle.project.reactNativeArchitectures=x86_64,arm64-v8a"
# Only retry dependency resolution on the disposable runner. Compilation,
# signing, installation and screen assertion failures must fail the job.
for attempt in 1 2 3; do
  if bash scripts/local/android_release_build.sh 2>&1 | tee "$RUNNER_TEMP/android-build.log"; then
    break
  fi
  if [[ $attempt == 3 ]] || ! grep -Eq 'could not resolve plugin artifact|Could not (GET|HEAD) .https://|Could not download .*\.jar|Could not find (org\.jetbrains\.kotlin|io\.github\.java-diff-utils):' "$RUNNER_TEMP/android-build.log"; then
    exit 1
  fi
  if [[ $attempt == 1 ]]; then
    marker="org/jetbrains/kotlin/jvm/org.jetbrains.kotlin.jvm.gradle.plugin/2.2.0/org.jetbrains.kotlin.jvm.gradle.plugin-2.2.0.pom"
    for host in repo.maven.apache.org maven-central.storage-download.googleapis.com; do
      curl -sSLI --max-time 12 -o /dev/null -w "$host %{http_code}\n" "https://$host/maven2/$marker" || true
    done
    resolver=org.gradle.toolchains.foojay-resolver-convention.gradle.plugin
    curl -sSLI --max-time 12 -o /dev/null -w 'plugins.gradle.org %{http_code}\n' \
      "https://plugins.gradle.org/m2/org/gradle/toolchains/foojay-resolver-convention/$resolver/1.0.0/$resolver-1.0.0.pom" || true
    echo "Retrying via Google's Maven Central mirror."
    init_dir="${GRADLE_USER_HOME:-$HOME/.gradle}/init.d"
    mkdir -p "$init_dir"
    cp scripts/ci/central-mirror.gradle "$init_dir/onbusiness-central.gradle"
  fi
  echo "Gradle dependency lookup failed. Retrying with the pinned runtime dependencies."
  sleep "$((attempt * 15))"
done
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
adb start-server
emulator -avd tender_ci -no-window -no-audio -no-snapshot -no-boot-anim -gpu swiftshader \
  -cores 2 -memory 3072 > "$RUNNER_TEMP/emulator.log" 2>&1 &
emulator_pid=$!
trap 'timeout 10 adb emu kill >/dev/null 2>&1 || true' EXIT
report_emulator() {
  # A boot or focus failure should be distinguishable from an app crash.
  # Keep the full view hierarchy and emulator configuration out of public logs.
  timeout 5 adb shell am get-started-user-state 0 || true
  timeout 8 adb shell dumpsys window | grep -E 'mCurrentFocus=|mFocusedApp=' || true
  timeout 10 adb logcat -b crash -d -t 60 || true
}
trap report_emulator ERR
android_ready() {
  [[ "$(timeout 5 adb shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == 1 ]] &&
    [[ "$(timeout 5 adb shell am get-started-user-state 0 2>/dev/null | tr -d '\r')" == RUNNING_UNLOCKED ]]
}
deadline=$((SECONDS + 240))
while (( SECONDS < deadline )); do
  kill -0 "$emulator_pid"
  if android_ready; then break; fi
  sleep 2
done
android_ready
timeout 15 adb shell input keyevent KEYCODE_WAKEUP
timeout 15 adb shell input keyevent 82
wait_for_screen() {
  local app="$1" expected="$2" until_time=$((SECONDS + 90))
  local xml="$RUNNER_TEMP/layout.xml" focus restarted=0
  while (( SECONDS < until_time )); do
    kill -0 "$emulator_pid"
    focus="$(timeout 8 adb shell dumpsys window | grep -F 'mCurrentFocus=' || true)"
    # On a fresh API 35 runner, Launcher3 can hang before the APK is installed.
    # Only recover that exact system dialog once. Never retry a crash in our app.
    if [[ "$app" == com.android.launcher3 && -z "$expected" && "$restarted" == 0 &&
      "$focus" == *"Application Not Responding: com.android.launcher3}"* ]]; then
      echo "Launcher3 did not respond during boot. Restarting it once before installation."
      restarted=1
      timeout 15 adb shell am force-stop com.android.launcher3
      timeout 30 adb shell am start -W -a android.intent.action.MAIN -c android.intent.category.HOME
      continue
    fi
    if [[ "$focus" == *"Application Not Responding:"* || "$focus" == *"Application Error:"* ]]; then
      echo "Android reported a failure while waiting for $app"
      return 1
    fi
    # Stream each dump directly. A failed dump must never reuse a previous screen.
    if [[ "$focus" == *" $app/"* ]] &&
      timeout 15 adb exec-out uiautomator dump /dev/tty > "$xml" &&
      grep -Fq '</hierarchy>' "$xml" &&
      grep -Fq "package=\"$app\"" "$xml" &&
      { [[ -z "$expected" ]] || grep -Fqi "$expected" "$xml"; }; then
      echo "Verified Android screen for $app ${expected:+with $expected}"
      return
    fi
    sleep 2
  done
  echo "Missing Android screen for $app ${expected:+with $expected}"
  return 1
}
# A fresh AVD can report boot complete while its launcher is still coming up.
launcher="$(timeout 10 adb shell cmd package resolve-activity --brief \
  -a android.intent.action.MAIN -c android.intent.category.HOME | tr -d '\r' | tail -1)"
[[ "$launcher" == */* ]]
timeout 30 adb shell am start -W -a android.intent.action.MAIN -c android.intent.category.HOME
wait_for_screen "${launcher%%/*}" ""
timeout 120 adb install "$apk"
package=in.onbusiness.gemtendermatch
timeout 60 adb shell am start -W -n "$package/.MainActivity"
wait_for_screen "$package" "Choose my products"
wait_for_screen "$package" "Skip to search"
timeout 15 adb shell am force-stop "$package"
timeout 60 adb shell am start -W -a android.intent.action.VIEW -d 'onbusinessgem:///settings' -p "$package"
wait_for_screen "$package" "Notifications"
wait_for_screen "$package" "Your data"
