# Store submission

Check [release readiness](release-readiness.md) before store submission. JavaScript bundles and generated native projects have separate checks from signed install and device acceptance.

## Web and Android Direct

The original application uses `in.onbusiness.gemtendermatch`. An update to that package must use the accepted signing identity. A Google Play service account authenticates the Publisher API. It cannot sign an Android package or replace a lost upload key.

The separately installed Direct app uses `in.onbusiness.gemtendermatch.direct` and `onbusinessgemdirect`. Its preferences, saved searches and job tokens live in its own private storage. Preserve the Direct key for updates. Keep both the keystore and password outside this checkout and every CI artifact.

1. Use the release branch's `unsigned-direct` artifact, verify the GitHub archive digest and the enclosed `SHA256SUMS`, then sign locally using the Direct identity. Check the package name, version code, certificate digest and APK signatures before distribution.
2. Place the verified APK at `/var/www/onbusiness-downloads/onbusiness-tenders-direct.apk` using an atomic rename on the same filesystem. Update `onbusiness-tenders.apk` only after its signer matches the original certificate and the in-place upgrade succeeds. [The download service](../scripts/deploy/serve_android.py) binds to `ONBUSINESS_APK_BIND` on port 8088. Use the instance's private address behind the load balancer, a non-root service user and read-only access to the files.
3. Configure Android App Links using the [certificate mapping](environment.md). A Direct fingerprint belongs only to the separate Direct package. The web settings screen checks the original package association and APK headers before offering the compatible update. Direct stays available as a separate install for testers.
4. Run `uv run python ../../scripts/deploy/smoke_test.py https://api.mobile.onbusiness.in --web-and-android` from `services/backend`. This checks the web app, public dashboard, login flow, both Android package associations and byte-range downloads. The full store check without this flag also requires Apple App Links. Verify the SHA-256 of a complete public download and install it on a clean Android device.

## Owner-supplied items

| Item | Used for | Where it goes |
| --- | --- | --- |
| Expo account and `eas init` | EAS builds and submit | `EAS_PROJECT_ID`, `EAS_OWNER` |
| Google Play developer account | Android listing | Play Console |
| Android upload keystore (or let EAS generate one) | Signed `.aab` | EAS credentials, or local builds with `scripts/local/android_release_build.sh` (see `docs/mobile.md`); never the repo |
| Firebase project with the Android app (`in.onbusiness.gemtendermatch`) | FCM tokens | `google-services.json` as EAS file secret `GOOGLE_SERVICES_JSON`; service-account JSON in Secrets Manager for SNS (see `docs/push-setup.md`) |
| Apple Developer Program membership (paid), team ID | iOS builds, APNs, universal links | EAS credentials; `IOS_TEAM_ID` for the backend's apple-app-site-association |
| App Store Connect API key (issuer ID, key ID, .p8) or an Apple ID with App Manager access | `eas build` credentials and `eas submit` to TestFlight | EAS credentials (`eas credentials`), never the repo |
| App Store Connect app record for `in.onbusiness.gemtendermatch` and its Apple ID number | `eas submit` | `ascAppId` in `eas.json` `submit.production.ios`, or answer the `eas submit` prompt |
| APNs auth key (.p8), key ID | SNS APNs platform apps | Secrets Manager only |
| Branding review | Store listing | Confirm the layered document mark in `apps/mobile/assets/` or supply final artwork |
| Privacy policy URL | Both stores | Defaults to `https://api.<domain>/privacy` |
| API domain | App config and app links | `API_PUBLIC_URL`, `API_DOMAIN_NAME` |

The app, browser and dashboard use a layered document mark. Regenerate the PNGs with `scripts/local/generate_mobile_assets.py` in the backend environment.

## Identifiers and versions

- Android `applicationId` and iOS `bundleIdentifier`: `in.onbusiness.gemtendermatch` (override with `ANDROID_APPLICATION_ID` / `IOS_BUNDLE_IDENTIFIER`).
- Version `APP_VERSION` (semantic), Android `ANDROID_VERSION_CODE`, iOS `IOS_BUILD_NUMBER`. EAS uses `appVersionSource: local`, so these values are authoritative. Increase the build numbers for every upload.
- Android 1.1.0 used version code `2026121502`. Promote that bundle from the library when moving it between tracks. For a new upload, check the highest version code used for this package across tracks and add one. For example, if the highest is still `2026121502`, use `2026121503`. Avoid date-based jumps. The Expo configuration checks the [Google Play limit](https://support.google.com/googleplay/android-developer/answer/17367361?hl=en) of 2,100,000,000.

## Closed testing on Google Play

Use a dedicated tester group that people can join themselves. Restrict membership visibility and posting to owners. Configure its address in the closed track. Share the enrollment link once Play makes the release available to testers.

Testers must join the group and opt in through Google Play with the same Google account. Installing an APK directly does not establish enrollment. This account requires at least 12 testers to stay opted in continuously for 14 days before applying for production access. Check the enrolled count on the app dashboard and record actual feedback and changes made in response. See [Google Play testing requirements](https://support.google.com/googleplay/android-developer/answer/14151465) and [tester setup](https://support.google.com/googleplay/android-developer/answer/9845334).

## Exact signing commands

```bash
cd apps/mobile
eas credentials --platform android    # create or upload the upload keystore
eas credentials --platform ios        # distribution certificate + provisioning profile with Push Notifications
APP_VERSION="${NEXT_APP_VERSION:?}" ANDROID_VERSION_CODE="${NEXT_ANDROID_VERSION_CODE:?}" eas build --profile production --platform android
APP_VERSION="${NEXT_APP_VERSION:?}" IOS_BUILD_NUMBER="${NEXT_IOS_BUILD_NUMBER:?}" eas build --profile production --platform ios
eas submit --profile production --platform android    # Play internal track, draft
eas submit --profile production --platform ios        # App Store Connect / TestFlight
```

## iOS build profiles

| Profile | Output | Needs Apple credentials |
| --- | --- | --- |
| `development-simulator` | Dev-client `.app` for the iOS Simulator | No (Expo account only) |
| `preview-simulator` | Release `.app` for the Simulator against the live API | No (Expo account only) |
| `production-simulator` | Production-config `.app` for the Simulator | No (Expo account only) |
| `preview` | Ad hoc `.ipa` for registered devices | Yes |
| `production` | App Store `.ipa` for TestFlight and review | Yes |

```bash
cd apps/mobile
eas build --profile preview-simulator --platform ios   # download the .tar.gz, then: xcrun simctl install booted OnBusinessTenders.app
```

Simulator builds need macOS with Xcode locally (`expo run:ios`) or an EAS cloud build. They are unsigned, so no Apple account is involved.

Release builds (preview and production) differ from development builds on iOS: `aps-environment` is `production`, App Transport Security allows HTTPS only (no local-network exception), and the dev launcher's local-network and Bonjour entries are removed (`plugins/withIosReleaseInfoPlist.js`). The app asks for no camera, photo, document, location or Face ID access, so it declares no usage strings; tender PDFs open in the in-app browser.

With Play App Signing, Google re-signs the app with its own key. Add both the upload certificate SHA-256 and the Play app-signing certificate SHA-256 (Play Console, App integrity) to `ANDROID_CERT_SHA256`, comma-separated, so verified links work for sideloaded and Play-installed copies.

## Data handling for store review

Use [the privacy inventory](privacy.md) to complete the current store forms. Verify the signed build and deployed services before publishing disclosures.

- The app has no seller account, advertising or tracking SDK. HTTPS is required for preview and production API origins.
- Optional notifications use a device address with SNS, an endpoint reference and a digest. Job associations expire within 24 hours.
- Search text and the seller form travel over the network. After confirmation the server can send both the search and seller answers to Bedrock in the United States for ranking. The application database excludes these raw inputs. A personalized ranking response can remain in process memory for five minutes.
- A deletion action clears local data and requests removal of notification links. An offline device can still receive a pending notification. Backup retention is separate.
- The generated iOS manifest declares tracking disabled and records the device ID use. Recheck each final store declaration against the signed app.

## Notifications and entitlements

- Android: `POST_NOTIFICATIONS` permission, default channel `analysis-ready`, monochrome notification icon.
- iOS: `expo-notifications` adds the `aps-environment` entitlement. Development builds register as `ios_sandbox` (APNS_SANDBOX platform app); preview and production builds register as `ios` (APNS). iOS shows its own system permission prompt; there is no custom Info.plist string for notifications.
- Universal links: when `API_DOMAIN_NAME` is set the app declares `applinks:{domain}` and an Android verified intent filter for `https://{domain}/analysis/`. The backend serves `/.well-known/apple-app-site-association` and `/.well-known/assetlinks.json` from deployment configuration (`IOS_TEAM_ID`, `ANDROID_CERT_SHA256`).

## Store listing notes

- Name: OnBusiness Tenders. Do not use GeM or government marks. The app states "Not affiliated with GeM or the Government of India" in Settings.
- Encryption: `ITSAppUsesNonExemptEncryption=false` (HTTPS only).
- Review notes: no login is needed. The reviewer can search "RO plant", tap "Find my best matches", and wait for the analysis.
