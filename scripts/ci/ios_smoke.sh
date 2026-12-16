#!/usr/bin/env bash
# Release JS in an iPhone simulator. No signing team, APNs credentials or product API.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_OS:-} == macOS && ${API_PUBLIC_URL:-} == https://api.example.invalid ]]
: "${RUNNER_TEMP:?}"
xcodebuild -version
xcrun --sdk macosx swiftc scripts/ci/verify_screen.swift -o "$RUNNER_TEMP/verify-screen"
cd apps/mobile
pnpm exec expo prebuild --platform ios --no-install --clean
cd ios
export COCOAPODS_DISABLE_STATS=true
pod install
phone="$(xcrun simctl list devices available -j | python3 -c '
import json, sys
devices = json.load(sys.stdin)["devices"]
print(next(d["udid"] for runtime in sorted(devices, reverse=True) if ".iOS-" in runtime
           for d in devices[runtime] if d["name"].startswith("iPhone")))
')"
derived="$RUNNER_TEMP/derived"
if ! xcodebuild -workspace OnBusinessTenders.xcworkspace -scheme OnBusinessTenders \
    -configuration Release -sdk iphonesimulator -destination "id=$phone" \
    -derivedDataPath "$derived" -jobs 3 ONLY_ACTIVE_ARCH=YES build > "$RUNNER_TEMP/ios-build.log" 2>&1; then
  grep -E 'error:|fatal:|BUILD FAILED|failed with' "$RUNNER_TEMP/ios-build.log" | tail -50 || true
  tail -35 "$RUNNER_TEMP/ios-build.log"
  exit 1
fi
app="$derived/Build/Products/Release-iphonesimulator/OnBusinessTenders.app"
test -s "$app/main.jsbundle"
xcrun simctl boot "$phone"
trap 'xcrun simctl shutdown "$phone" || true' EXIT
xcrun simctl bootstatus "$phone" -b
xcrun simctl install "$phone" "$app"
xcrun simctl launch "$phone" in.onbusiness.gemtendermatch
for _ in {1..15}; do
  sleep 3
  xcrun simctl io "$phone" screenshot "$RUNNER_TEMP/screen.png"
  if "$RUNNER_TEMP/verify-screen" "$RUNNER_TEMP/screen.png"; then
    echo "Verified iPhone product setup and search box"
    exit 0
  fi
done
echo "The iPhone simulator never displayed the search page."
exit 1
