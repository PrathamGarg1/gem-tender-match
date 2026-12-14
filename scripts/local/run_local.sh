#!/bin/bash
# Local fake GeM, API, worker and dashboard. The optional web preview runs the same Expo screens.
# Defaults never call AWS or live GeM. Only opt into AI_PROVIDER=bedrock for billed tests.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
RUN="${LOCAL_RUN_DIR:-$ROOT/.local/run}"
if [[ "${PLAYWRIGHT_FIXTURES:-0}" == 1 ]]; then
  mkdir -p "$ROOT/.local/browser-tests"
  RUN="$(mktemp -d "$ROOT/.local/browser-tests/fixture.XXXXXXXX")"
fi
export API_PORT="${API_PORT:-8000}"
export API_HOST="${API_HOST:-127.0.0.1}"
GEM_PORT="${GEM_PORT:-8090}"
mkdir -p "$RUN"
cd "$ROOT"

if [[ "${USE_BUILT_ASSETS:-0}" != 1 ]]; then
  make ts-build
  pnpm --filter @onbusiness/admin run build
  if [[ "${SELLER_PREVIEW:-0}" == 1 ]]; then
    pnpm --filter @onbusiness/mobile run export:web --max-workers 2
  fi
fi
model_dir="$ROOT/.local/models/bge-small-en-v1.5"
python3 "$ROOT/scripts/local/fetch_embedding_model.py" "$model_dir"

cd "$ROOT/services/backend"
uv run --frozen python ../../scripts/local/run_fake_gem.py --port "$GEM_PORT" --per-family "${DEMO_PER_FAMILY:-9}" &
gem_pid=$!
trap 'kill "$gem_pid" 2>/dev/null || true' EXIT

export APP_ENV=local
export DATABASE_PATH="$RUN/app.db" TEMP_DIR="$RUN/tmp"
export OBJECT_STORE=local LOCAL_OBJECT_STORE_DIR="$RUN/objects"
export EMBEDDING_MODEL_DIR="$model_dir"
export GEM_BIDPLUS_BASE_URL="http://127.0.0.1:$GEM_PORT" GEM_ALLOW_INSECURE_TEST_HOSTS=true
export AI_PROVIDER="${AI_PROVIDER:-disabled}" PUSH_PROVIDER=disabled
export JOB_TOKEN_HMAC_SECRET="${JOB_TOKEN_HMAC_SECRET:-local-only-job-token-secret-0123456789}"
export REQUEST_HMAC_SECRET="${REQUEST_HMAC_SECRET:-local-only-request-secret-0123456789}"
export ADMIN_STATIC_DIR="$ROOT/apps/admin/dist"
export API_PUBLIC_URL="http://127.0.0.1:$API_PORT"
echo "Open $API_PUBLIC_URL/admin/ and refresh the local sample catalog."
if [[ "${SELLER_PREVIEW:-0}" == 1 ]]; then
  echo "Seller preview on $API_PUBLIC_URL/"
  uv run --frozen python ../../scripts/local/serve_preview.py
else
  uv run --frozen uvicorn app.main:create_app --factory --host "$API_HOST" --port "$API_PORT" --workers 1 --no-access-log
fi
