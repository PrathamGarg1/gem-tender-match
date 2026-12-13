#!/bin/bash
# Runs the daily backup restore test now: restores the latest S3 replica to a scratch file on
# the instance, runs integrity_check and publishes BackupRestoreTestSucceeded. The live
# database is not touched.
#
#   ENV_NAME=prod scripts/deploy/verify_backup.sh
# shellcheck source=common.sh
source "$(dirname "$0")/common.sh"
require_account
instance="$(stack_output "$APP_STACK" InstanceId)"
run_on_instance "$instance" \
  "systemctl start onbusiness-backup-verify.service && tail -n 3 /var/log/onbusiness-gem/backup-verify.log"
