#!/bin/bash
# Backup verification (every 12 hours): restore the latest SQLite replica to a scratch file, open it
# and run PRAGMA integrity_check. A backup only counts once this passes.
#
#   restore-test.sh [litestream-config] [database-path]
#
# PUBLISH_METRIC=1 (set by the systemd unit) records BackupRestoreTestSucceeded in CloudWatch.
set -euo pipefail
CONFIG="${1:-/etc/litestream.yml}"
DB="${2:-/var/lib/onbusiness-gem/app.db}"
LITESTREAM="${LITESTREAM:-/usr/local/bin/litestream}"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
chmod 0700 "$scratch"

"$LITESTREAM" restore -config "$CONFIG" -o "$scratch/restored.db" "$DB"
result="$(sqlite3 "$scratch/restored.db" 'PRAGMA integrity_check;')"
if [ "$result" != "ok" ]; then
  echo "restore test FAILED: integrity_check returned: $result" >&2
  exit 1
fi
migrations="$(sqlite3 "$scratch/restored.db" 'SELECT COUNT(*) FROM schema_migrations;')"
if [ "${migrations:-0}" -lt 1 ]; then
  echo "restore test FAILED: restored database has no schema" >&2
  exit 1
fi
echo "restore test passed: integrity ok, $migrations migrations"

if [ "${PUBLISH_METRIC:-0}" = "1" ]; then
  # shellcheck source=/dev/null
  source /etc/onbusiness-gem/stack.env
  app_env=production
  [ "$ENV_NAME" = "prod" ] || app_env=development
  aws cloudwatch put-metric-data --region "$AWS_REGION" --namespace "$METRICS_NAMESPACE" \
    --metric-name BackupRestoreTestSucceeded --unit Count --value 1 \
    --dimensions "Environment=$app_env"
fi
