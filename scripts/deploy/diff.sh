#!/bin/bash
# Read-only comparison of the synthesized stacks with what is deployed.
#
#   ENV_NAME=prod scripts/deploy/diff.sh
# shellcheck source=common.sh
source "$(dirname "$0")/common.sh"
require_account
require_stack_settings
verify_hosted_zone
cdk diff "$STATEFUL_STACK" "$APP_STACK"
