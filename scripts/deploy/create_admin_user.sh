#!/bin/bash
# Creates a Cognito admin user (Cognito emails a temporary password) and adds it to the
# admins group. The user sets a password and enrols TOTP MFA at first sign-in.
#
#   ENV_NAME=prod scripts/deploy/create_admin_user.sh prathamgarg108@gmail.com
# shellcheck source=common.sh
source "$(dirname "$0")/common.sh"
email="${1:-}"
if ! [[ "$email" =~ ^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$ ]]; then
  echo "Usage: create_admin_user.sh EMAIL" >&2
  exit 2
fi
require_account
pool="$(stack_output "$STATEFUL_STACK" UserPoolId)"
confirm "Create admin $email in $pool." "create admin"
aws cognito-idp admin-create-user --user-pool-id "$pool" --username "$email" \
  --user-attributes "Name=email,Value=$email" Name=email_verified,Value=true \
  --desired-delivery-mediums EMAIL --query User.UserStatus --output text
aws cognito-idp admin-add-user-to-group --user-pool-id "$pool" --username "$email" --group-name admins
log "created $email in the admins group"
