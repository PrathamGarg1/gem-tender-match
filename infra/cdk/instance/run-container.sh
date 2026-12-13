#!/bin/bash
# Runs the single application container in the foreground for systemd.
set -euo pipefail
# shellcheck source=/dev/null
source /etc/onbusiness-gem/stack.env
exec /usr/bin/docker run --name onbusiness-gem --rm \
  --network host \
  --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 512 \
  --env-file /etc/onbusiness-gem/app.env \
  -v /var/lib/onbusiness-gem:/var/lib/onbusiness-gem \
  --log-driver awslogs \
  --log-opt "awslogs-region=$AWS_REGION" \
  --log-opt "awslogs-group=$LOG_GROUP_APP" \
  --log-opt awslogs-stream=app \
  "$(cat /etc/onbusiness-gem/image)"
