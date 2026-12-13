# Push notification setup

The app is told "your analysis is ready" through Amazon SNS mobile push: FCM HTTP v1 for Android, APNs token authentication for iOS. Notifications contain only the job ID and the deep link `onbusinessgem://analysis/{job_id}`. No tender, query or business details are sent.

Everything here is owner-run with deployment credentials. Nothing in this document is automated or run by CI, and no credential is ever committed, passed to CDK, or readable by the EC2 runtime role.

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

1. When an analysis starts, the app asks for notification permission (iOS shows its own prompt; Android 13+ shows the runtime prompt), reads the native device token with `getDevicePushTokenAsync`, and calls `PUT /v1/analysis-jobs/{id}/notification` with the job token.
2. The server stores only a keyed digest of the device token and the SNS endpoint ARN, and links the job to it. It follows the AWS endpoint reconciliation sequence: create the endpoint if none is known, get its attributes, recreate it if it was deleted, and set the current token with `Enabled=true` if the token changed or the endpoint was disabled.
3. When a batch becomes ready, the worker publishes one message per linked endpoint (`MessageStructure=json` with `GCM`, `APNS` and `APNS_SANDBOX` keys, `AWS.SNS.MOBILE.APNS.PUSH_TYPE=alert`) and removes the link. Transient errors are retried up to 3 times. An invalid or disabled endpoint is deleted and the phone must register again.
4. If the analysis expands to the next batch, the app registers again so it is told when that batch is ready.
5. Targets expire 24 hours after registration (or with the job, if sooner) and are deleted along with their SNS endpoint. "Stop notifications" and "Delete my data" in Settings delete the registration immediately.

## Testing on devices

Push needs a development build, not Expo Go. Android emulators with Google Play services receive FCM; the iOS simulator cannot register for APNs, so use a physical iPhone. See `docs/mobile.md` for building and installing the development client. The live device smoke tests are listed in `docs/validation-report.md`.
