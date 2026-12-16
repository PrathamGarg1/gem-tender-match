# Mobile app

The app is built with Expo and React Native. It shares the typed API client and semantic colours with the admin dashboard.

## Seller journey

| Screen | What happens |
| --- | --- |
| Welcome | Choose illustrated products, search GeM names, type custom items or skip straight to search. Delivery areas, MSE status and startup status are optional |
| Search | Search a product, browse categories, sort tenders or resume the latest analysis |
| Saved | Bookmark a tender and reopen it to check current details. Bookmarks stay on the device. On the web they last for the current page session |
| Activity | Revisit recent searches and unexpired checks, or change notification settings |
| Results | Browse up to 50 keyword and semantic matches. **Get important points** opens preferences. Confirm to start PDF checks |
| Business preferences | Provide optional capabilities, regions, limits and status. Confirmation attaches an answer snapshot to this job. Editing the saved profile does not change existing jobs |
| Analysis | See progress, the five best supported matches at most, their reasons and all checked bids. If model ranking fails the app explains that search order and eligibility checks were used |
| Tender | Inspect current terms, items, quantities, delivery places, source pages and original files. A prior revision is shown only if explicitly expanded |
| Settings | Manage preferences and notifications, view the privacy policy or clear device data |

The phone polls every two seconds in the foreground during processing. It backs off on network errors, honours server retry delays and checks again after backgrounding. The worker can continue reading after the app closes. A completed list in memory is checked for closed or revised bids without requesting a fresh ranking. If the app process is restarted the saved job can be opened with its original answers until it expires. See [data retention](privacy.md).

## Catalog updates

The first feed page supplies counts for 32 illustrated product groups. Counts use exact GeM titles from the active catalog. The server refreshes them on a catalog change or after 45 seconds. A product search can also match related titles, so the list size can differ from the count shown on a tile.

Home and Results check the catalog version when the screen regains focus, on reconnect and once per minute while visible. An unchanged version normally needs only one feed row. A new publication refreshes the current search or restarts the feed at page one. Pages from different versions never get combined.

Both apps hide listings when their deadlines pass. If this happens offline, the phone refills the list after reconnecting, even when the version stayed the same. Automatic refreshes never start document analysis. A new shortlist uses the current publication. Resuming a saved job keeps its original selection.

## Configuration

`app.config.ts` reads these build-time variables (EAS profile `env` or shell):

| Variable | Default | Notes |
| --- | --- | --- |
| `APP_ENV` | `development` | `development`, `preview` or `production` |
| `API_PUBLIC_URL` | `http://localhost:8000` in development | Required for preview and production; the config fails without it |
| `APP_VERSION` | `1.2.0` | Semantic version shown in stores |
| `ANDROID_VERSION_CODE` | `2026121504` | For a new upload use the highest code already used for this package plus one. Play allows up to 2,100,000,000. |
| `IOS_BUILD_NUMBER` | `1` | Increase for every App Store Connect upload |
| `ANDROID_APPLICATION_ID` | `in.onbusiness.gemtendermatch` | Confirm with the owner before the first store upload |
| `IOS_BUNDLE_IDENTIFIER` | `in.onbusiness.gemtendermatch` | Must match the APNs key's app and SNS APNs platform apps |
| `MOBILE_DEEP_LINK_SCHEME` | `onbusinessgem` | `onbusinessgem://analysis/{job_id}` |
| `API_DOMAIN_NAME` | empty | When set, adds iOS associated domains and Android verified app links for `https://{domain}/analysis/*` |
| `GOOGLE_SERVICES_JSON` | empty | Path to the Firebase `google-services.json` (EAS file secret). Needed for FCM tokens on Android |
| `IOS_PUSH_CONFIGURED` | false | Set to true after the appropriate SNS APNs application is connected. |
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
APP_VERSION="${NEXT_APP_VERSION:?}" ANDROID_VERSION_CODE="${NEXT_ANDROID_VERSION_CODE:?}" bash scripts/local/android_release_build.sh
```

It defaults to `APP_ENV=production` and `API_PUBLIC_URL=https://api.mobile.onbusiness.in`. It checks that both files are signed with the upload key and writes them to `apps/mobile/android/app/build/outputs/{apk,bundle}/release/`. The `./plugins/withReleaseSigning` config plugin reads the keystore from Gradle properties. When they are absent it leaves the template's signing as is, so EAS-managed signing is unaffected.

Local builds without `GOOGLE_SERVICES_JSON` skip notification registration and explain that alerts are unavailable. The production Android packaging job requires the matching Firebase configuration and checks the APK before publishing artifacts. See [push setup](push-setup.md).

Release signing uses the owner's credentials: an Android upload keystore (EAS-managed or supplied) and an Apple distribution certificate and provisioning profile with the Push Notifications capability. These are not in the repository. See `docs/store-submission.md`.
