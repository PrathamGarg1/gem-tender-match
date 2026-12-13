#!/bin/bash
# Read-only GeM contract probe from the instance's Elastic IP: one list request and one main
# tender PDF, through the application's own client, limiter and parsers. Changes nothing.
#
#   ENV_NAME=prod scripts/deploy/gem_probe.sh
# shellcheck source=common.sh
source "$(dirname "$0")/common.sh"
require_account
instance="$(stack_output "$APP_STACK" InstanceId)"
run_on_instance "$instance" "docker exec onbusiness-gem python -m app.gem.probe --pdf"
