#!/bin/bash
# One-time CDK bootstrap of the account in ap-south-1. Bedrock in us-east-1 needs no bootstrap.
#
#   ENV_NAME=prod scripts/deploy/bootstrap.sh
# shellcheck source=common.sh
source "$(dirname "$0")/common.sh"
require_account
require_stack_settings
confirm "Bootstrap CDK in aws://$EXPECTED_ACCOUNT/$AWS_REGION (creates the CDKToolkit stack)." "bootstrap"
cdk bootstrap "aws://$EXPECTED_ACCOUNT/$AWS_REGION"
