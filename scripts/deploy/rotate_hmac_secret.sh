#!/bin/bash
# Rotates an application HMAC secret in place and restarts the application.
#
#   ENV_NAME=prod scripts/deploy/rotate_hmac_secret.sh job-token
#   ENV_NAME=prod scripts/deploy/rotate_hmac_secret.sh request
#
# job-token: the old value becomes AWSPREVIOUS and keeps verifying job tokens issued before
# the rotation until the next rotation. request: idempotency and device-token digests change,
# so retries across the restart are not de-duplicated and devices re-register on their next
# analysis; rotate it only on suspected exposure. The new value never leaves this machine's
# memory except in the API call.
# shellcheck source=common.sh
source "$(dirname "$0")/common.sh"
case "${1:-}" in
  job-token) output=JobTokenSecretArn ;;
  request) output=RequestSecretArn ;;
  *)
    echo "Usage: rotate_hmac_secret.sh job-token|request" >&2
    exit 2
    ;;
esac
require_account
arn="$(stack_output "$STATEFUL_STACK" "$output")"
instance="$(stack_output "$APP_STACK" InstanceId)"
confirm "Rotate the $1 HMAC secret for $ENV_NAME and restart $instance." "rotate $1"

value="$(openssl rand -hex 32)"
aws secretsmanager put-secret-value --secret-id "$arn" \
  --secret-string "file:///dev/stdin" --query VersionId --output text <<<"$value" >/dev/null
unset value
log "new $1 secret version is AWSCURRENT"
run_on_instance "$instance" /opt/onbusiness-gem/instance/update.sh
