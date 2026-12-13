#!/bin/bash
# Read-only comparison of the synthesized stacks with what is deployed.
#
#   ENV_NAME=prod DOMAIN_NAME=... HOSTED_ZONE_ID=... HOSTED_ZONE_NAME=... scripts/deploy/diff.sh
# shellcheck source=common.sh
source "$(dirname "$0")/common.sh"
require_account
require_stack_settings
cdk diff "$STATEFUL_STACK" "$APP_STACK"
