#!/bin/bash
# Writes /etc/onbusiness-gem/app.env (root-only) from stack values and SSM parameters.
# Runs before every service start so parameter changes apply on restart.
set -euo pipefail
# shellcheck source=/dev/null
source /etc/onbusiness-gem/stack.env

param() {
  aws ssm get-parameter --region "$AWS_REGION" --name "$1" --query Parameter.Value --output text 2>/dev/null || true
}

app_env=production
[ "$ENV_NAME" = "prod" ] || app_env=development

tmp="$(mktemp /etc/onbusiness-gem/app.env.XXXXXX)"
chmod 0600 "$tmp"
cat > "$tmp" <<ENV
APP_ENV=$app_env
ADMIN_PUBLIC_OVERVIEW=true
LOG_LEVEL=INFO
AWS_DEFAULT_REGION=$AWS_REGION
AWS_PRIMARY_REGION=$AWS_REGION
OBJECT_STORE=s3
S3_BUCKET=$BUCKET
KMS_KEY_ARN=$KMS_KEY_ARN
BEDROCK_REGION=$BEDROCK_REGION
BEDROCK_MODEL_ID=$BEDROCK_MODEL_ID
COGNITO_REGION=$AWS_REGION
COGNITO_USER_POOL_ID=$USER_POOL_ID
COGNITO_APP_CLIENT_ID=$COGNITO_CLIENT_ID
COGNITO_DOMAIN=$COGNITO_DOMAIN
JOB_TOKEN_HMAC_SECRET_ARN=$JOB_TOKEN_SECRET_ARN
REQUEST_HMAC_SECRET_ARN=$REQUEST_SECRET_ARN
API_PUBLIC_URL=https://$API_DOMAIN
API_DOMAIN_NAME=$API_DOMAIN
TRUSTED_PROXY_HOPS=1
PUSH_PROVIDER=sns
SNS_ANDROID_PLATFORM_APPLICATION_ARN=$(param "$SSM_PREFIX/sns/android-platform-application-arn")
SNS_IOS_SANDBOX_PLATFORM_APPLICATION_ARN=$(param "$SSM_PREFIX/sns/ios-sandbox-platform-application-arn")
SNS_IOS_PRODUCTION_PLATFORM_APPLICATION_ARN=$(param "$SSM_PREFIX/sns/ios-platform-application-arn")
IOS_TEAM_ID=$(param "$SSM_PREFIX/app/ios-team-id")
ANDROID_CERT_SHA256=$(param "$SSM_PREFIX/app/android-cert-sha256")
METRICS_NAMESPACE=$METRICS_NAMESPACE
METRICS_EMF_ENDPOINT=udp://127.0.0.1:25888
METRICS_LOG_GROUP=$LOG_GROUP_METRICS
ENV
mv "$tmp" /etc/onbusiness-gem/app.env
