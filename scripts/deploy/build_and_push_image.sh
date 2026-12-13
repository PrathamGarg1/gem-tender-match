#!/bin/bash
# Builds the linux/arm64 image from a clean checkout, pushes it to the stack's ECR repository
# under an immutable tag and records that tag in SSM. It does not restart anything; run
# update_instance.sh next.
#
#   ENV_NAME=prod scripts/deploy/build_and_push_image.sh
# shellcheck source=common.sh
source "$(dirname "$0")/common.sh"
require_account

cd "$REPO_ROOT" || exit 1
if [ -n "$(git status --porcelain)" ]; then
  echo "Working tree has uncommitted changes; build from a clean commit." >&2
  exit 1
fi
tag="$(date -u +%Y%m%d%H%M%S)-$(git rev-parse --short=12 HEAD)"
repository="$(stack_output "$STATEFUL_STACK" RepositoryUri)"
if [ -z "$repository" ] || [ "$repository" = "None" ]; then
  echo "No RepositoryUri output on $STATEFUL_STACK; deploy the stacks first." >&2
  exit 1
fi
registry="${repository%%/*}"

log "building $repository:$tag for linux/arm64"
aws ecr get-login-password | docker login --username AWS --password-stdin "$registry"
docker buildx build --platform linux/arm64 -f services/backend/Dockerfile \
  --provenance=false -t "$repository:$tag" --push .
docker logout "$registry" >/dev/null

aws ssm put-parameter --name "$IMAGE_TAG_PARAMETER" --type String --overwrite --value "$tag" >/dev/null
log "pushed $repository:$tag and set $IMAGE_TAG_PARAMETER"
echo "$tag"
