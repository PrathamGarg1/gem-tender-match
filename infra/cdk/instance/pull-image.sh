#!/bin/bash
# Resolves the deployed image tag from SSM and pulls it (ECR credential helper, no stored password).
set -euo pipefail
# shellcheck source=/dev/null
source /etc/onbusiness-gem/stack.env
tag="$(aws ssm get-parameter --region "$AWS_REGION" --name "$IMAGE_TAG_PARAMETER" --query Parameter.Value --output text)"
if [ -z "$tag" ] || [ "$tag" = "none" ]; then
  echo "no image deployed yet: run scripts/deploy/build_and_push_image.sh, then scripts/deploy/update_instance.sh" >&2
  exit 1
fi
image="$REPOSITORY_URI:$tag"
docker pull --quiet "$image"
echo "$image" > /etc/onbusiness-gem/image
