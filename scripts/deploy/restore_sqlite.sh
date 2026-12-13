#!/bin/bash
# Restores the SQLite database from its S3 replica on the instance, optionally to a point in
# time. The application is stopped briefly; the previous database file is kept on disk.
#
#   ENV_NAME=prod scripts/deploy/restore_sqlite.sh                       # latest
#   ENV_NAME=prod scripts/deploy/restore_sqlite.sh 2027-01-05T10:00:00Z  # point in time
# shellcheck source=common.sh
source "$(dirname "$0")/common.sh"
require_account
timestamp="${1:-}"
if [ -n "$timestamp" ] && ! [[ "$timestamp" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}(\.[0-9]+)?Z$ ]]; then
  echo "Timestamp must be RFC 3339 UTC, for example 2027-01-05T10:00:00Z" >&2
  exit 2
fi
instance="$(stack_output "$APP_STACK" InstanceId)"
confirm "Replace the $ENV_NAME database on $instance with the replica${timestamp:+ at $timestamp}." "restore $ENV_NAME"
run_on_instance "$instance" "/opt/onbusiness-gem/instance/restore-db.sh $timestamp"
