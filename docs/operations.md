# Operations

Runbook for the deployed service. Commands assume `ENV_NAME` is set (`prod` or `dev`) and
AWS credentials for account 439446323592; see `docs/aws-deployment.md`.

## What runs where

One t4g.medium instance runs one container: the API, the durable job worker and the admin
dashboard in a single Uvicorn process, which is the only SQLite writer. Systemd units on the
host:

| Unit                                | Purpose                                                                     |
| ----------------------------------- | --------------------------------------------------------------------------- |
| `onbusiness-gem.service`            | Renders `/etc/onbusiness-gem/app.env`, pulls the SSM image tag, runs the container |
| `litestream.service`                | Continuous SQLite replication to `s3://<bucket>/sqlite-backups/`, 10 s sync  |
| `onbusiness-backup-verify.timer`    | Restore test at 02:30 and 14:30 IST; the only timer on the host            |

There is no scheduled catalog refresh, cron job or EventBridge rule. Catalog refreshes and
rebuilds start only from the admin dashboard.

## Alarms

All alarms notify the alarm topic (and its e-mail subscription, if configured).

| Alarm                    | Fires when                                                     | First steps                                                                 |
| ------------------------ | -------------------------------------------------------------- | --------------------------------------------------------------------------- |
| `instance-status-check`  | EC2 status check fails in two consecutive 5-minute periods     | Console: reboot; if it persists, stop and start (the data volume stays)     |
| `data-disk-space`        | `/var/lib/onbusiness-gem` above 80 % for 10 minutes            | Check temp files and object cache; grow the gp3 volume online if needed     |
| `memory`                 | Memory above 90 % for 15 minutes                               | Look for a stuck OCR job in app logs; restart with `update_instance.sh`     |
| `cpu-credit-balance`     | Credit balance below 30 for 15 minutes                         | Sustained OCR or a catalog rebuild; let it finish or pause it               |
| `cpu-surplus-charges`    | Any surplus credits charged                                    | Same as above; consider t4g.large if it is routine                          |
| `target-5xx`             | More than 10 5xx responses in 5 minutes                        | App logs by correlation ID; `/v1/health/ready`                              |
| `oldest-queued-read`     | Oldest queued read older than 15 minutes, for 10 minutes       | GeM circuit open (bot page) or Bedrock throttling; see app logs             |
| `tender-read-failures`   | More than 20 failed reads in an hour                           | Run `scripts/deploy/gem_probe.sh`; check the GeM contract                   |
| `backup-restore-test`    | No successful restore test in 24 hours (two missed runs)       | `scripts/deploy/verify_backup.sh`; check `litestream.service`               |

Logs: `/onbusiness-gem/<env>/app` (container), `/onbusiness-gem/<env>/system` (host
scripts and backup verification), `/onbusiness-gem/<env>/metrics` (EMF). Logs never contain
search text, preferences, job tokens or request bodies.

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
