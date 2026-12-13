#!/bin/bash
# Restarts the application on the instance through SSM Run Command so it pulls the image tag
# now in SSM, then waits for /v1/health/live. No SSH.
#
#   ENV_NAME=prod scripts/deploy/update_instance.sh
# shellcheck source=common.sh
source "$(dirname "$0")/common.sh"
require_account
instance="$(stack_output "$APP_STACK" InstanceId)"
tag="$(aws ssm get-parameter --name "$IMAGE_TAG_PARAMETER" --query Parameter.Value --output text)"
confirm "Restart the $ENV_NAME application on $instance with image tag $tag." "update $ENV_NAME"
run_on_instance "$instance" /opt/onbusiness-gem/instance/update.sh
