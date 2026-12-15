# Operations

Runbook for the deployed service. Commands assume `ENV_NAME` is set (`prod` or `dev`) and
an active AWS session in the deployment account. See [AWS deployment](aws-deployment.md).

## What runs where

One instance (c7g.xlarge in production, t4g.medium in development) runs one container: the API, the durable job worker and the admin
dashboard in a single Uvicorn process, which is the only SQLite writer. Systemd units on the
host:

| Unit                                | Purpose                                                                     |
| ----------------------------------- | --------------------------------------------------------------------------- |
| `onbusiness-gem.service`            | Renders `/etc/onbusiness-gem/app.env`, pulls the SSM image tag, runs the container |
| `onbusiness-apk.service`            | Serves the signed Android downloads from `/var/www/onbusiness-downloads` on the separate download target |
| `litestream.service`                | Continuous SQLite replication to `s3://<bucket>/sqlite-backups/`, 10 s sync  |
| `onbusiness-backup-verify.timer`    | Restore test at 02:30 and 14:30 IST; the only timer on the host            |

The in-process worker checks for the daily production refresh every minute. There is no additional host timer or separate AWS scheduler for the catalog. An operator can trigger a manual refresh or rebuild from the dashboard.

## Android download recovery

The current host has a separate download service and a load balancer route for `/downloads/*`. A fresh CDK deployment does not install these existing resources. Preserve both signed files and the service unit when replacing the host. The SQLite replica covers application data only.

1. Restore the two signed APKs under `/var/www/onbusiness-downloads` as regular files with read-only access for the service account. Verify the signing certificates and full file digests against the release records.
2. Restore [the download server](../scripts/deploy/serve_android.py) and the `onbusiness-apk.service` unit. Run it as an unprivileged user, with `ONBUSINESS_APK_BIND` set to the replacement host's private address. The script defaults to loopback for local tests.
3. Check that the download target group allows traffic from the load balancer on port 8088, uses `/healthz` and points to the replacement host. Keep this target private.
4. Run [the web and Android smoke test](store-submission.md#web-and-android-direct), download both complete packages over HTTPS and verify their digests. A healthy API alone cannot verify the installer.

## Alarms

All alarms notify the alarm topic (and its e-mail subscription, if configured).

| Alarm                    | Fires when                                                     | First steps                                                                 |
| ------------------------ | -------------------------------------------------------------- | --------------------------------------------------------------------------- |
| `instance-status-check`  | EC2 status check fails in two consecutive 5-minute periods     | Console: reboot; if it persists, stop and start (the data volume stays)     |
| `data-disk-space`        | `/var/lib/onbusiness-gem` above 80 % for 10 minutes            | Check temp files and object cache; grow the gp3 volume online if needed     |
| `memory`                 | Memory above 90 % for 15 minutes                               | Look for a stuck OCR job in app logs; restart with `update_instance.sh`     |
| `cpu-credit-balance`     | Credit balance below 30 for 15 minutes (burstable types only)  | Sustained OCR or a catalog rebuild; let it finish or pause it               |
| `cpu-surplus-charges`    | Any surplus credits charged (burstable types only)             | Same as above; consider a larger or non-burstable type if it is routine     |
| `target-5xx`             | More than 10 5xx responses in 5 minutes                        | App logs by correlation ID; `/v1/health/ready`                              |
| `oldest-queued-read`     | Oldest queued read older than 15 minutes, for 10 minutes       | GeM circuit open (bot page) or Bedrock throttling; see app logs             |
| `tender-read-failures`   | More than 20 failed reads in an hour                           | Run `scripts/deploy/gem_probe.sh`; check the GeM contract                   |
| `backup-restore-test`    | No successful restore test in 24 hours (two missed runs)       | `scripts/deploy/verify_backup.sh`; check `litestream.service`               |

Logs: `/onbusiness-gem/<env>/app` (container), `/onbusiness-gem/<env>/system` (host
scripts and backup verification), `/onbusiness-gem/<env>/metrics` (EMF). Logs never contain
search text, preferences, job tokens or request bodies.

## Daily catalog refresh

The production default is 05:00 IST, configurable with `CATALOG_DAILY_REFRESH_HOUR_IST`. A late start catches up for the current day. A manual refresh after the scheduled hour counts toward that day. The daily idempotency key prevents repeated runs after restarts. A failed or cancelled daily run needs operator review and a manual retry or resume.

1. Open `/admin/` and check the last successful refresh and open count. The public view does not display run history.
2. For a manual refresh, sign in through Cognito and select **Refresh GeM and update index**. This stages listing pages and embeds changed inputs. It does not read tender PDFs or call Bedrock.
3. Look for a successful run and verify the index version and a known open bid. On failure, inspect **Run history**. The old catalog stays available while the new version is staged.

## Full rebuild and recovery

Use **Full index rebuild** only when the index is suspect: after an embedding model change,
after `index_check_failed`, or when search results look wrong for tenders that are clearly
open. It re-reads every open tender and re-embeds all of them. It takes much longer than a
refresh, and the old index keeps serving until it finishes. The dashboard asks you to type
`REBUILD` and then confirm again.

- **Cancel**: **Cancel run** stops after the current step. The run can be resumed for 24
  hours.
- **Interrupted** (application restart or instance replacement during a run): the run appears
  under **Resume an interrupted run** and fetches every GeM page the checkpoint does not
  record as finished. Pages finish out of order, so the checkpoint keeps a watermark plus the
  finished pages above it; no page is skipped.
- Only one refresh or rebuild runs at a time. A second start returns "Another catalog run is
  already active."
- Resumable runs older than 24 hours cannot be resumed. Start a new refresh instead.

## Incident and retry playbook

Analysis reads retry by themselves 60 s, 10 min and 1 h after a retryable failure (network
error, timeout, open circuit), then fail. A failed read shows as "could not be read" in the app,
and the other candidates continue. Catalog list pages use the same delays, showing
**Waiting to retry GeM** in the dashboard.

| Symptom                                                       | Likely cause                                                   | What to do                                                                                                                                                      |
| ------------------------------------------------------------- | -------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Refresh failed with `circuit_open`, `login_page` or `html_response` | GeM served a bot or interstitial page; the circuit stays open 30 minutes | Wait 30 minutes, then resume or start again. If it repeats, run `scripts/deploy/gem_probe.sh` from the instance and compare with `docs/gem-endpoints.md`        |
| Refresh failed with `schema_drift` or `list_not_json`         | GeM changed the list response                                  | Do not retry repeatedly. Run `gem_probe.sh`, update `app/gem/listing.py` and its fixture, release a new image                                                   |
| Refresh failed with `network_error` or `timeout` after retries | GeM outage or egress problem                                  | Check `https://bidplus.gem.gov.in` from a browser in India; resume later                                                                                        |
| Refresh failed with `embedding_model_unavailable` or `index_check_failed` | Image built without the model, or a bad index           | Check the image tag, rebuild the image with `make fetch-model` artifacts, then run a full rebuild                                                               |
| `oldest-queued-read` alarm                                    | GeM circuit open, Bedrock throttling, or a long OCR backlog    | App logs (`/onbusiness-gem/<env>/app`) filtered on `error_code`; reads recover on their own once the cause clears                                                |
| Many `MODEL_INCOMPLETE` reads                                 | Bedrock throttling, daily token limit reached, or `max_tokens` | Check `ai_usage_daily` and Bedrock service quotas in us-east-1; labelled rules still show; raise `BEDROCK_DAILY_*_TOKEN_LIMIT` only after checking cost        |
| Many `OCR_INCOMPLETE` reads                                   | Scanned PDFs Tesseract cannot read                             | Expected for poor scans; the app marks them incomplete. Check the `memory` alarm if OCR processes are being killed                                              |
| Search returns nothing; `/v1/health/ready` is 503              | No index has ever been published, or the model failed to load  | The `checks` object in `/v1/health/ready` shows which check fails; run a refresh                                                                                |
| 429 responses reported by users                               | Per-device limits (60 searches a minute, 3 analyses an hour, 1 active analysis), `queue_full` or `daily_ai_budget_reached` | Expected abuse protection; limits are settings, change them only with a new release                                                                             |

Collect figures for a live check with `python -m app.ops.validation` inside the container (see
`docs/validation-templates.md`).

## Deploying and rolling back

See `docs/aws-deployment.md`: `build_and_push_image.sh`, then `update_instance.sh`; roll back
by setting an earlier tag and running `update_instance.sh`.

## Backups and restore

Litestream replicates every committed change to S3 within about 10 seconds, takes a daily
snapshot kept for 7 days, and the bucket keeps noncurrent backup objects for 30 days. Data
loss on total instance or volume failure is therefore about 10 seconds.

Check now: `scripts/deploy/verify_backup.sh` (restores to a scratch file, runs
`PRAGMA integrity_check`, publishes the metric; the live database is untouched).

Restore the live database:

```bash
scripts/deploy/restore_sqlite.sh                          # latest replica
scripts/deploy/restore_sqlite.sh 2027-01-05T10:00:00Z     # point in time (UTC)
```

The instance restores to a staging file and verifies it before stopping anything, then
stops the application and Litestream, moves `app.db` (and its WAL) aside as
`app.db.before-restore-<time>`, swaps in the restored copy, restarts both and waits for
health. Remove the old copy by hand once you are satisfied.

Lost data volume: create a new volume, or redeploy the stateful stack after deleting the old
volume from it, then replace the instance. With no `app.db` present, the first boot restores
the latest replica automatically. It never overwrites an existing database.

## Rotating the HMAC secrets

```bash
scripts/deploy/rotate_hmac_secret.sh job-token
scripts/deploy/rotate_hmac_secret.sh request     # only on suspected exposure
```

- **job-token** signs the per-job tokens held by the mobile app. Rotation writes a new
  value to the same secret; Secrets Manager moves the old value to `AWSPREVIOUS`, which the
  application keeps accepting for verification. Tokens issued before the rotation stay valid
  until the next rotation, so rotate at most about once per job lifetime (7 days).
- **request** keys the one-way digests of idempotency keys, device tokens and client IPs.
  After rotation, retries spanning the restart are not de-duplicated, rate limits restart,
  and stored notification registrations no longer match their device token, so devices
  register again on their next analysis. Nothing personal can be recovered from the old
  digests.

Push credentials (FCM, APNs) rotate as described in `docs/push-setup.md`.

## Verifying CloudTrail

The stacks do not create a trail by default, because most accounts already have one.
Confirm that one is logging management events in ap-south-1:

```bash
aws cloudtrail describe-trails --region ap-south-1 \
  --query 'trailList[].{name:Name,multiRegion:IsMultiRegionTrail,bucket:S3BucketName}'
aws cloudtrail get-trail-status --region ap-south-1 --name <trail-name> --query IsLogging
aws cloudtrail lookup-events --region ap-south-1 --max-results 5 \
  --lookup-attributes AttributeKey=EventSource,AttributeValue=ssm.amazonaws.com
```

If there is none, redeploy with `CREATE_CLOUD_TRAIL=true`. It creates a multi-region trail
with log file validation into its own versioned, SSE-S3 bucket kept for a year.

## Accessing the instance

Use Session Manager (`aws ssm start-session --target <instance-id>`). There is no SSH.
Useful commands on the host: `systemctl status onbusiness-gem litestream`,
`journalctl -u onbusiness-gem -n 100`, `docker logs --tail 100 onbusiness-gem`,
`cat /etc/onbusiness-gem/image`.

## Things that are intentionally manual

Catalog refresh and rebuild (admin dashboard), image builds, deployments, restores, secret
rotation, SNS platform application setup and stack deletion. None of them run on a schedule.
