#!/bin/bash
# Deploys the stateful stack, then the application stack, after showing the diff and asking
# for typed confirmation. Security-broadening changes need a second approval from CDK itself.
#
#   ENV_NAME=prod DOMAIN_NAME=... HOSTED_ZONE_ID=... HOSTED_ZONE_NAME=... scripts/deploy/deploy.sh
#
# The first deploy creates the instance before any image exists; the service waits until
# build_and_push_image.sh and update_instance.sh have run.
# shellcheck source=common.sh
source "$(dirname "$0")/common.sh"
require_account
require_stack_settings
cdk diff "$STATEFUL_STACK" "$APP_STACK" || true
confirm "Deploy $STATEFUL_STACK and $APP_STACK to $EXPECTED_ACCOUNT/$AWS_REGION." "deploy $ENV_NAME"
cdk deploy "$STATEFUL_STACK" "$APP_STACK" --require-approval broadening \
  --outputs-file "$REPO_ROOT/infra/cdk/cdk.out/outputs-$ENV_NAME.json"
log "deployed; outputs in infra/cdk/cdk.out/outputs-$ENV_NAME.json"
