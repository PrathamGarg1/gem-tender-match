#!/usr/bin/env bash
# Build a signed Android release APK and AAB locally, without EAS.
#
# Required environment:
#   ANDROID_UPLOAD_KEYSTORE           path to the upload keystore (must be outside the repository)
#   ANDROID_UPLOAD_KEYSTORE_PASSWORD  keystore password
#   ANDROID_UPLOAD_KEY_ALIAS          key alias
#   ANDROID_UPLOAD_KEY_PASSWORD       key password (defaults to the keystore password)
# Optional: API_PUBLIC_URL (default https://api.mobile.onbusiness.in), APP_ENV
# (default production), ANDROID_VERSION_CODE, APP_VERSION, GOOGLE_SERVICES_JSON.
# Without GOOGLE_SERVICES_JSON the app builds and runs, but push notifications are
# turned off and the app says so.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/android-sdk}"
export ANDROID_SDK_ROOT="$ANDROID_HOME"
export PATH="$ANDROID_HOME/platform-tools:$PATH"

: "${ANDROID_UPLOAD_KEYSTORE:?set ANDROID_UPLOAD_KEYSTORE}"
: "${ANDROID_UPLOAD_KEYSTORE_PASSWORD:?set ANDROID_UPLOAD_KEYSTORE_PASSWORD}"
: "${ANDROID_UPLOAD_KEY_ALIAS:?set ANDROID_UPLOAD_KEY_ALIAS}"
ANDROID_UPLOAD_KEY_PASSWORD="${ANDROID_UPLOAD_KEY_PASSWORD:-$ANDROID_UPLOAD_KEYSTORE_PASSWORD}"

keystore="$(realpath "$ANDROID_UPLOAD_KEYSTORE")"
[ -f "$keystore" ] || { echo "Keystore not found: $keystore" >&2; exit 1; }
case "$keystore" in
  "$ROOT"/*) echo "Refusing to use a keystore inside the repository: $keystore" >&2; exit 1 ;;
esac

export APP_ENV="${APP_ENV:-production}"
export API_PUBLIC_URL="${API_PUBLIC_URL:-https://api.mobile.onbusiness.in}"
export API_DOMAIN_NAME="${API_DOMAIN_NAME:-${API_PUBLIC_URL#https://}}"
if [ -z "${GOOGLE_SERVICES_JSON:-}" ]; then
  echo "GOOGLE_SERVICES_JSON is not set: building without push notifications." >&2
fi

build_tools="$(find "$ANDROID_HOME/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)"
key_sha256="$(keytool -list -v -keystore "$keystore" -alias "$ANDROID_UPLOAD_KEY_ALIAS" \
  -storepass:env ANDROID_UPLOAD_KEYSTORE_PASSWORD | awk '/SHA256:/ {print $2; exit}' | tr -d ':' | tr 'A-F' 'a-f')"
[ -n "$key_sha256" ] || { echo "Could not read the key certificate from the keystore." >&2; exit 1; }

cd "$ROOT/apps/mobile"
npx expo prebuild --platform android --no-install --clean

export ORG_GRADLE_PROJECT_ONBUSINESS_UPLOAD_STORE_FILE="$keystore"
export ORG_GRADLE_PROJECT_ONBUSINESS_UPLOAD_STORE_PASSWORD="$ANDROID_UPLOAD_KEYSTORE_PASSWORD"
export ORG_GRADLE_PROJECT_ONBUSINESS_UPLOAD_KEY_ALIAS="$ANDROID_UPLOAD_KEY_ALIAS"
export ORG_GRADLE_PROJECT_ONBUSINESS_UPLOAD_KEY_PASSWORD="$ANDROID_UPLOAD_KEY_PASSWORD"
(cd android && ./gradlew --no-daemon assembleRelease bundleRelease)

apk="android/app/build/outputs/apk/release/app-release.apk"
aab="android/app/build/outputs/bundle/release/app-release.aab"

apk_sha256="$("$build_tools/apksigner" verify --print-certs "$apk" \
  | awk -F'digest: ' '/certificate SHA-256 digest/ {print $2; exit}')"
[ "$apk_sha256" = "$key_sha256" ] || {
  echo "APK is not signed with the upload key (got '$apk_sha256')." >&2
  exit 1
}
# Upload keys are self-signed, so jarsigner -strict always fails on the certificate chain.
jarsigner -verify "$aab" | grep -q '^jar verified' || { echo "AAB signature does not verify." >&2; exit 1; }
aab_sha256="$(keytool -printcert -jarfile "$aab" | awk '/SHA256:/ {print $2; exit}' | tr -d ':' | tr 'A-F' 'a-f')"
[ "$aab_sha256" = "$key_sha256" ] || {
  echo "AAB is not signed with the upload key (got '$aab_sha256')." >&2
  exit 1
}

echo "Signed with upload certificate SHA-256 $key_sha256"
ls -la "$apk" "$aab"
