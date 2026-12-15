# Push notification setup

Android notifications use Amazon SNS in Mumbai with Firebase Cloud Messaging HTTP v1. A generic alert says that tender checks are ready. Tapping it opens the matching analysis and retrieves the access key from secure storage on that phone. The alert has the analysis ID and a deep link. Search words, answers and job tokens stay out of the payload. Ranking still needs the answers held on the phone.

## Android release

1. Register both `in.onbusiness.gemtendermatch` and `in.onbusiness.gemtendermatch.direct` in the same Firebase project. Verify HTTP v1 on the Cloud Messaging tab.
2. The Android release workflow on `codex/release-qa` reads `ONBUSINESS_ANDROID_CLIENT_CONFIG`, the base64-encoded Firebase Android client JSON. The build selects the matching client and verifies the final APK resources and notification channel. Supplying a service-account key here is an error. Pull requests do not run this release step. For EAS builds use `GOOGLE_SERVICES_JSON` as a file variable.
3. Use a dedicated service account with only `cloudmessaging.messages.create`. The production setup uses an [uploaded public X.509 certificate](https://cloud.google.com/iam/docs/keys-upload). The matching private credential is provisioned directly into the SNS platform application. Keep it off the application server, CI, source control and mobile devices. SNS identifies the Android platform as `GCM` with `AuthenticationMethod=Token`.
4. Store the platform application ARN at `/onbusiness/gem-tender-match/prod/sns/android-platform-application-arn`. Check the instance has reloaded its environment. Confirm one opt-in registration, delivery and tap on an isolated device. A successful SNS publish alone only confirms acceptance.
5. Rotate before the certificate expires. Register the replacement public certificate, validate the new private credential against Google, update the SNS application and verify a test alert before retiring the previous key. Keep the same application ARN. A sender-only rotation does not require distributing another APK.

## Optional provisioning via Secrets Manager

The following owner-run procedure supports deployments that already manage their provider credentials in AWS Secrets Manager. A directly configured SNS application needs no second credential copy. Use `--only ios` when adding APNs separately.

## What you need

| Item | Where it comes from | Where it goes |
|---|---|---|
| Firebase project with an Android app `in.onbusiness.gemtendermatch` | Firebase console | - |
| `google-services.json` for that Android app | Firebase console, Project settings, Your apps | EAS file environment variable `GOOGLE_SERVICES_JSON` (see `docs/mobile.md`); it contains no private key |
| Firebase service-account private key (JSON) with the Firebase Cloud Messaging API enabled | Firebase console, Project settings, Service accounts, Generate new private key | Secrets Manager `/onbusiness/gem-tender-match/prod/push/fcm-service-account` |
| APNs auth key (`.p8`), its key ID, your Apple team ID | Apple Developer, Certificates, Identifiers and Profiles, Keys (enable Apple Push Notifications service) | Secrets Manager `/onbusiness/gem-tender-match/prod/push/apns-token-key` |
| iOS bundle identifier with the Push Notifications capability | Apple Developer, Identifiers | Same secret, `bundle_id` |

One APNs key serves both the sandbox (development builds) and production (TestFlight and App Store) environments.

## 1. Store the credentials in Secrets Manager (ap-south-1)

Run from a machine holding the files. Delete the local copies afterwards.

```bash
aws secretsmanager create-secret --region ap-south-1 \
  --name /onbusiness/gem-tender-match/prod/push/fcm-service-account \
  --description "Firebase service account for SNS FCM HTTP v1" \
  --secret-string file://firebase-service-account.json

python3 - <<'EOF' > /tmp/apns.json
import json, pathlib
print(json.dumps({
    "key_id": "ABC123DEFG",                       # replace
    "team_id": "ABCDE12345",                      # replace
    "bundle_id": "in.onbusiness.gemtendermatch",
    "p8": pathlib.Path("AuthKey_ABC123DEFG.p8").read_text(),
}))
EOF
aws secretsmanager create-secret --region ap-south-1 \
  --name /onbusiness/gem-tender-match/prod/push/apns-token-key \
  --description "APNs token signing key for SNS" \
  --secret-string file:///tmp/apns.json
shred -u /tmp/apns.json
```

To rotate later, use `aws secretsmanager put-secret-value` with the same names, then re-run step 2.

## 2. Create the SNS platform applications

```bash
cd services/backend
uv run python ../../scripts/deploy/configure_sns_platform_apps.py --env prod           # dry run
uv run python ../../scripts/deploy/configure_sns_platform_apps.py --env prod --apply
```

The script validates both secrets, then creates or updates:

| Platform | Name | ARN written to SSM |
|---|---|---|
| GCM (FCM HTTP v1) | `onbusiness-gem-prod-android` | `/onbusiness/gem-tender-match/prod/sns/android-platform-application-arn` |
| APNS_SANDBOX | `onbusiness-gem-prod-ios-sandbox` | `/onbusiness/gem-tender-match/prod/sns/ios-sandbox-platform-application-arn` |
| APNS | `onbusiness-gem-prod-ios` | `/onbusiness/gem-tender-match/prod/sns/ios-platform-application-arn` |

Use `--only android` or `--only ios` if only one platform's credentials are ready. Credentials from `aws login` need `botocore[crt]`, which the backend dev dependencies include.

## 3. Runtime configuration

The API reads the three ARNs from these settings, which the instance start-up script fills from the SSM parameters above:

- `SNS_ANDROID_PLATFORM_APPLICATION_ARN`
- `SNS_IOS_SANDBOX_PLATFORM_APPLICATION_ARN`
- `SNS_IOS_PRODUCTION_PLATFORM_APPLICATION_ARN`
- `PUSH_PROVIDER=sns` (set `disabled` to turn push off; registration then returns 503 `push_unavailable` and the app keeps polling)

Restart the API service after changing them. A platform whose ARN is missing answers registrations for that platform with 503 `push_unavailable`. An Android build made without `GOOGLE_SERVICES_JSON` does not register at all: it skips the permission prompt and Settings says notifications are not available in this version.

## How delivery works

1. Sellers can opt in on the preferences screen or in Settings. The app creates the Android channel before asking for permission, reads the native token after consent and calls `PUT /v1/analysis-jobs/{id}/notification` with the job token. Android auto-registration and Analytics are disabled. Set `IOS_PUSH_CONFIGURED=true` only after APNs is provisioned for the target build.
2. The server stores only a keyed digest of the device token and the SNS endpoint ARN, and links the job to it. It follows the AWS endpoint reconciliation sequence: create the endpoint if none is known, get its attributes, recreate it if it was deleted, and set the current token with `Enabled=true` if the token changed or the endpoint was disabled.
3. When a batch becomes ready, the worker publishes one message per linked endpoint (`MessageStructure=json` with `GCM`, `APNS` and `APNS_SANDBOX` keys, `AWS.SNS.MOBILE.APNS.PUSH_TYPE=alert`) and removes the link. Transient errors are retried up to 3 times. An invalid or disabled endpoint is deleted and the phone must register again.
4. A keyed delivery receipt in the existing idempotency store suppresses repeat registrations for an already submitted batch, even after restart. It expires with the analysis. If the analysis expands, the app registers for the new batch. A device token refresh re-registers active work.
5. Delivery TTL is bounded by the remaining analysis lifetime. Targets expire within 24 hours and the worker removes unused SNS endpoints. Turning alerts off prevents future automatic registrations. Settings retains unsuccessful removals for retry. Once a notification has been dispatched, it may still arrive.

## Testing on devices

Use a signed release or a development client with the matching settings. Expo Go cannot verify this flow. On Android use Google Play services and try the foreground, background, cold start, permission denial, channel blocking, opt-out, expiry and offline recovery. Check both package names. For iOS use an APNs-enabled physical iPhone. See `docs/mobile.md` for installation.
