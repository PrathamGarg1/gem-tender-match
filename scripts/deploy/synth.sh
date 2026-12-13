#!/bin/bash
# Offline synth with the cdk-nag AwsSolutions checks. Needs no AWS credentials.
#
#   ENV_NAME=prod DOMAIN_NAME=... HOSTED_ZONE_ID=... HOSTED_ZONE_NAME=... scripts/deploy/synth.sh
# shellcheck source=common.sh
source "$(dirname "$0")/common.sh"
require_stack_settings
cdk synth --quiet
log "synthesized $STATEFUL_STACK and $APP_STACK to infra/cdk/cdk.out"
