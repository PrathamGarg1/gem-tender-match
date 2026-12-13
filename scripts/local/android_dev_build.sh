#!/usr/bin/env bash
# Produce an unsigned Android development build (debug APK with expo-dev-client)
# locally, without EAS. Installs the Android command-line tools into
# $ANDROID_HOME when they are missing. Release builds need owner signing keys;
# see docs/store-submission.md.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/android-sdk}"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
CMDLINE_TOOLS_ZIP="${CMDLINE_TOOLS_ZIP:-commandlinetools-linux-17093898_latest.zip}"

if [ ! -x "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" ]; then
  mkdir -p "$ANDROID_HOME/cmdline-tools"
  tmp="$(mktemp -d)"
  curl -fsSL "https://dl.google.com/android/repository/$CMDLINE_TOOLS_ZIP" -o "$tmp/tools.zip"
  unzip -q "$tmp/tools.zip" -d "$tmp"
  rm -rf "$ANDROID_HOME/cmdline-tools/latest"
  mv "$tmp/cmdline-tools" "$ANDROID_HOME/cmdline-tools/latest"
  rm -rf "$tmp"
fi
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$PATH"

yes | sdkmanager --licenses >/dev/null || true
sdkmanager --install "platform-tools" >/dev/null

cd "$ROOT/apps/mobile"
APP_ENV=development npx expo prebuild --platform android --no-install --clean
cd android
./gradlew --no-daemon assembleDebug
ls -la app/build/outputs/apk/debug/
