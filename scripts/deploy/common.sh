#!/bin/bash
# Shared settings for the owner-run deployment scripts. Source it; do not run it.
#
# Required: ENV_NAME=dev|prod. Deploy-time stack settings (DOMAIN_NAME, HOSTED_ZONE_ID,
# HOSTED_ZONE_NAME and the optional CERTIFICATE_ARN, ALARM_EMAIL, CREATE_CLOUD_TRAIL,
# DUAL_STACK) are read by infra/cdk/bin/app.ts from the environment.
#
# Credentials from `aws login` need botocore[crt] for the Python scripts; the AWS CLI v2
# handles them natively.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export AWS_REGION="ap-south-1"
export AWS_DEFAULT_REGION="ap-south-1"
EXPECTED_ACCOUNT="${EXPECTED_ACCOUNT:-439446323592}"

case "${ENV_NAME:-}" in
  dev) TITLE="Dev" ;;
  prod) TITLE="Prod" ;;
  *)
    echo "Set ENV_NAME=dev or ENV_NAME=prod" >&2
    exit 2
    ;;
esac
export ENV_NAME
STATEFUL_STACK="OnBusinessGem-${TITLE}-Stateful"
APP_STACK="OnBusinessGem-${TITLE}-App"
SSM_PREFIX="/onbusiness/gem-tender-match/${ENV_NAME}"
IMAGE_TAG_PARAMETER="${SSM_PREFIX}/image-tag"
export STATEFUL_STACK APP_STACK SSM_PREFIX IMAGE_TAG_PARAMETER REPO_ROOT

log() { printf '%s %s\n' "$(date -u +%H:%M:%SZ)" "$*" >&2; }

require_account() {
  local account
  account="$(aws sts get-caller-identity --query Account --output text)"
  if [ "$account" != "$EXPECTED_ACCOUNT" ]; then
    echo "Credentials are for account $account, expected $EXPECTED_ACCOUNT. Stopping." >&2
    exit 1
  fi
}

require_stack_settings() {
  local missing=()
  for name in DOMAIN_NAME HOSTED_ZONE_ID HOSTED_ZONE_NAME; do
    [ -n "${!name:-}" ] || missing+=("$name")
  done
  if [ "${#missing[@]}" -gt 0 ]; then
    echo "Set ${missing[*]} (see docs/aws-deployment.md)." >&2
    exit 2
  fi
  export DOMAIN_NAME HOSTED_ZONE_ID HOSTED_ZONE_NAME
}

# Typed confirmation; there is deliberately no flag to skip it.
confirm() {
  local prompt="$1" expected="$2" answer
  if [ ! -t 0 ]; then
    echo "Refusing to continue without an interactive terminal for confirmation." >&2
    exit 1
  fi
  read -r -p "$prompt Type '$expected' to continue: " answer
  if [ "$answer" != "$expected" ]; then
    echo "Not confirmed. Nothing was changed." >&2
    exit 1
  fi
}

stack_output() {
  aws cloudformation describe-stacks --stack-name "$1" \
    --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text
}

# Runs one command as root on the instance through SSM Run Command and prints its output.
run_on_instance() {
  local instance="$1" command="$2" id status
  id="$(aws ssm send-command --instance-ids "$instance" --document-name AWS-RunShellScript \
    --comment "onbusiness-gem $ENV_NAME owner command" --timeout-seconds 900 \
    --parameters "commands=[\"$command\"],executionTimeout=[\"900\"]" \
    --query Command.CommandId --output text)"
  log "SSM command $id on $instance: $command"
  while :; do
    status="$(aws ssm get-command-invocation --command-id "$id" --instance-id "$instance" \
      --query Status --output text 2>/dev/null || echo Pending)"
    case "$status" in
      Pending | InProgress | Delayed) sleep 5 ;;
      *) break ;;
    esac
  done
  aws ssm get-command-invocation --command-id "$id" --instance-id "$instance" \
    --query '[StandardOutputContent, StandardErrorContent]' --output text
  if [ "$status" != "Success" ]; then
    echo "SSM command finished with status $status" >&2
    return 1
  fi
}

cdk() {
  (cd "$REPO_ROOT/infra/cdk" && pnpm exec cdk "$@" -c envName="$ENV_NAME")
}
