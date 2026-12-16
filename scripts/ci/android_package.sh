#!/usr/bin/env bash
# Produce unsigned release files only. Signing keys must stay off the public runner.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_OS:-}" == Linux ]]
[[ "$APP_ENV" == production && "$API_PUBLIC_URL" == "https://api.mobile.onbusiness.in" ]]
case "$1" in
  standard) tasks=(assembleRelease bundleRelease) ;;
  direct)
    export ANDROID_APPLICATION_ID=in.onbusiness.gemtendermatch.direct
    export MOBILE_DEEP_LINK_SCHEME=onbusinessgemdirect
    tasks=(assembleRelease) ;;
  *) exit 2 ;;
esac
umask 077
export GOOGLE_SERVICES_JSON="$RUNNER_TEMP/google-services.json"
trap 'rm -f "$GOOGLE_SERVICES_JSON"' EXIT
node scripts/ci/android_client.cjs
unset FIREBASE_ANDROID_CLIENT_B64
export GRADLE_OPTS="-Dorg.gradle.workers.max=2 -Dorg.gradle.jvmargs=-Xmx5g"
cd apps/mobile
pnpm exec expo prebuild --platform android --no-install --clean
cd android
for attempt in 1 2 3; do
  if ./gradlew --no-daemon "${tasks[@]}" 2>&1 | tee "$RUNNER_TEMP/package.log"; then
    break
  fi
  if [[ "$attempt" == 3 ]] || ! grep -Eq 'could not resolve plugin artifact|Could not (GET|HEAD) .https://|Could not download .*\.jar|Could not find (org\.jetbrains\.kotlin|io\.github\.java-diff-utils):' "$RUNNER_TEMP/package.log"; then
    exit 1
  fi
  init_dir="${GRADLE_USER_HOME:-$HOME/.gradle}/init.d"
  mkdir -p "$init_dir"
  cp "$GITHUB_WORKSPACE/scripts/ci/central-mirror.gradle" "$init_dir/onbusiness-central.gradle"
  sleep $((attempt * 10))
done
out="$RUNNER_TEMP/unsigned-$1"
mkdir -p "$out"
cp app/build/outputs/apk/release/app-release-unsigned.apk "$out/"
if [[ "$1" == standard ]]; then
  cp app/build/outputs/bundle/release/app-release.aab "$out/"
fi
tools="$(find "$ANDROID_HOME/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)"
"$tools/zipalign" -c -P 16 4 "$out/app-release-unsigned.apk"
"$tools/aapt2" dump badging "$out/app-release-unsigned.apk" > "$RUNNER_TEMP/badging"
grep -F "package: name='${ANDROID_APPLICATION_ID:-in.onbusiness.gemtendermatch}'" "$RUNNER_TEMP/badging"
grep -q 'android.permission.POST_NOTIFICATIONS' "$RUNNER_TEMP/badging"
if grep -q 'com.google.android.gms.permission.AD_ID' "$RUNNER_TEMP/badging"; then
  echo "Unexpected Advertising ID permission" >&2
  exit 1
fi
"$tools/aapt2" dump resources "$out/app-release-unsigned.apk" > "$RUNNER_TEMP/ob-resources.txt"
"$tools/aapt2" dump xmltree "$out/app-release-unsigned.apk" --file AndroidManifest.xml > "$RUNNER_TEMP/ob-manifest.txt"
node "$GITHUB_WORKSPACE/scripts/ci/android_client.cjs" verify
(cd "$out" && sha256sum app-* | tee SHA256SUMS)
