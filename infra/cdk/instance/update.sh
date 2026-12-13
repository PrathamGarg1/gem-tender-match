#!/bin/bash
# Owner-triggered through SSM Run Command by scripts/deploy/update_instance.sh:
# pulls the image tag now in SSM, restarts the service and waits for /v1/health/live.
set -euo pipefail
systemctl restart onbusiness-gem.service
for _ in $(seq 1 60); do
  if curl -fsS --max-time 3 http://127.0.0.1:8000/v1/health/live >/dev/null; then
    echo "healthy: $(cat /etc/onbusiness-gem/image)"
    exit 0
  fi
  sleep 5
done
echo "service did not become healthy" >&2
journalctl -u onbusiness-gem.service -n 50 --no-pager >&2 || true
exit 1
