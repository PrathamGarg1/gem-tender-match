# Mobile app (Expo)

`apps/mobile` is one Expo SDK 58 / React Native 0.88 TypeScript codebase for Android and iOS, using Expo Router. It calls only the FastAPI backend through `@onbusiness/api-client`. It contains no AWS credentials and never calls GeM, S3, SNS or Bedrock.

## Screens

| Route | Screen |
| --- | --- |
| `/` | Home: "What do you sell?" search, local-only recent searches, open-tender feed (closing soon), catalog refresh time, resume banner for an unfinished analysis |
| `/results?q=` | Top 50 title/category matches, virtualized, with read status per row. "Find my best 3 matches" opens preferences |
| `/preferences?q=` | Bottom sheet (form sheet) with states, capabilities, maximum EMD, DPIIT Startup, MSE, optional turnover and experience. Saving starts the analysis |
| `/analysis/{job_id}` | Progress (overall bar plus one line per active tender), best three, expansion notice, all analysed tenders. Deep link target |
| `/tender/{bid_number}` | Tender detail: header, items, places, labelled requirements, special points, exact evidence per fact, documents, original links |
| `/settings` | Notification state, data statement, delete on-device data, revoke push registration, version and privacy policy |

## What stays on the device

All local state is in Expo SecureStore (`AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY`, excluded from backups):

- `prefs.v1`: seller preferences. Sent only in the body of `POST /v1/analysis-jobs/{id}/rank`.
- `recent.v1`: up to 8 recent searches. Never sent anywhere.
- `job.{id}` and `jobs.v1`: up to 5 job IDs with their job tokens. The token is sent only in the `X-Job-Token` header.
- `push.v1`: which jobs this phone registered for a ready notification (job IDs and platform only; the device token is not stored).

Best-three results are cached in memory for the app session only. "Delete my data" in Settings removes all of the above and clears the memory cache.

## Progress updates

The app polls `GET /v1/analysis-jobs/{id}` every 2 seconds while it is in the foreground, pauses in the background, and polls immediately on return. Network errors back off up to 30 seconds and show an offline notice; the server-side job keeps running. When a batch is ready the app sends the locally stored preferences to the rank endpoint once per batch. `expanding` keeps polling for the next batch; `complete` shows the best three and stops polling. HTTP 410 shows "expired" and deletes the token; HTTP 404 or a missing local token shows the token-loss message.

The backend also offers Server-Sent Events at `/events`. The app uses polling because React Native's networking stack does not stream response bodies consistently across Android and iOS; polling is the mandatory fallback and is sufficient at a 2-second interval.

## Configuration

`app.config.ts` reads these build-time variables (EAS profile `env` or shell):

| Variable | Default | Notes |
| --- | --- | --- |
| `APP_ENV` | `development` | `development`, `preview` or `production` |
| `API_PUBLIC_URL` | `http://localhost:8000` in development | Required for preview and production; the config fails without it |
| `APP_VERSION` | `1.0.0` | Semantic version shown in stores |
| `ANDROID_VERSION_CODE` | `1` | Positive integer, increase for every Play upload |
| `IOS_BUILD_NUMBER` | `1` | Increase for every App Store Connect upload |
| `ANDROID_APPLICATION_ID` | `in.onbusiness.gemtendermatch` | Confirm with the owner before the first store upload |
| `IOS_BUNDLE_IDENTIFIER` | `in.onbusiness.gemtendermatch` | Must match the APNs key's app and SNS APNs platform apps |
| `MOBILE_DEEP_LINK_SCHEME` | `onbusinessgem` | `onbusinessgem://analysis/{job_id}` |
| `API_DOMAIN_NAME` | empty | When set, adds iOS associated domains and Android verified app links for `https://{domain}/analysis/*` |
| `GOOGLE_SERVICES_JSON` | empty | Path to the Firebase `google-services.json` (EAS file secret). Needed for FCM tokens on Android |
| `EAS_PROJECT_ID`, `EAS_OWNER` | empty | Set after `eas init` under the owner's Expo account |
| `PRIVACY_POLICY_URL` | `{API_PUBLIC_URL}/privacy` | Served by the backend |

## Local development

```bash
pnpm install
make ts-build
cd apps/mobile
pnpm start               # Metro; open in a development build, not Expo Go
pnpm test                # jest-expo + React Native Testing Library
pnpm run typecheck
pnpm run doctor          # expo-doctor, 20 checks
pnpm run export:check    # Hermes bundles for Android and iOS
```

Point a physical device at a local backend with `API_PUBLIC_URL=http://<lan-ip>:8000 pnpm start`. The Android emulator reaches the host at `http://10.0.2.2:8000`.

## Development builds

Push notifications need a development build (`expo-dev-client`); Expo Go cannot receive native FCM/APNs tokens for SNS.

- Android, local, no account needed: `bash scripts/local/android_dev_build.sh`. It installs the Android command-line tools into `~/android-sdk` if missing, runs `expo prebuild`, and builds `apps/mobile/android/app/build/outputs/apk/debug/app-debug.apk`. Install with `adb install`.
- Android or iOS with EAS (owner's Expo account): `eas build --profile development --platform android|ios`. iOS device builds need the owner's Apple Developer account; use `--profile development-simulator` for a simulator build.

## Preview and production builds

```bash
cd apps/mobile
eas init                                   # once, under the owner's Expo account; then set EAS_PROJECT_ID
eas env:create --name API_PUBLIC_URL --value https://api.<domain> --environment preview --environment production
eas env:create --name API_DOMAIN_NAME --value api.<domain> --environment production
eas env:create --name GOOGLE_SERVICES_JSON --type file --value ./google-services.json --environment production --environment preview --environment development
eas build --profile preview --platform all          # internal distribution
eas build --profile production --platform android   # signed .aab
eas build --profile production --platform ios       # signed .ipa archive
eas submit --profile production --platform android|ios
```

### Local signed release (no EAS)

`scripts/local/android_release_build.sh` builds a signed release `.apk` (sideloading) and `.aab` (Play upload) without an Expo account. Pass the upload keystore through environment variables. The keystore must live outside the repository; the script refuses a path inside it:

```bash
export ANDROID_UPLOAD_KEYSTORE=/secure/onbusiness-upload.jks ANDROID_UPLOAD_KEY_ALIAS=onbusiness-upload
export ANDROID_UPLOAD_KEYSTORE_PASSWORD=... ANDROID_UPLOAD_KEY_PASSWORD=...
APP_VERSION=1.0.0 ANDROID_VERSION_CODE=1 bash scripts/local/android_release_build.sh
```

It defaults to `APP_ENV=production` and `API_PUBLIC_URL=https://api.mobile.onbusiness.in`. It checks that both files are signed with the upload key and writes them to `apps/mobile/android/app/build/outputs/{apk,bundle}/release/`. The `./plugins/withReleaseSigning` config plugin reads the keystore from Gradle properties. When they are absent it leaves the template's signing as is, so EAS-managed signing is unaffected.

Without `GOOGLE_SERVICES_JSON` the app still builds and runs, but Android push is off. The app does not ask for notification permission, and Settings says notifications are not available in this version. Results still appear while the analysis screen is open, or when it is reopened from the home screen. Rebuild with `GOOGLE_SERVICES_JSON` set to turn push on.

Release signing uses the owner's credentials: an Android upload keystore (EAS-managed or supplied) and an Apple distribution certificate and provisioning profile with the Push Notifications capability. These are not in the repository. See `docs/store-submission.md`.
