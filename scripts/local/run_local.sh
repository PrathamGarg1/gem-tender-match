#!/bin/bash
# Runs the API, worker and admin dashboard locally against the fake GeM server. No AWS, no
# live GeM. Data lives in .local/run (delete it to start over).
#
#   make run-local                 # or: bash scripts/local/run_local.sh
#   AI_PROVIDER=bedrock make run-local   # real Bedrock with your AWS credentials
#
# Then, in another terminal:
#   TOKEN=$(cd services/backend && uv run python ../../scripts/local/dev_admin_token.py)
#   curl -X POST -H "Authorization: Bearer $TOKEN" -H "Idempotency-Key: $(uuidgen)" \
#     http://127.0.0.1:8000/v1/admin/catalog/refresh
#
# Without Bedrock (the default), tender reads finish with labelled rules and BoQ only and
# ranking answers 503 ranking_unavailable, exactly as in production when the model is down.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
RUN="$ROOT/.local/run"
API_PORT="${API_PORT:-8000}"
API_HOST="${API_HOST:-127.0.0.1}"
GEM_PORT="${GEM_PORT:-8090}"
JWKS_PORT="${JWKS_PORT:-8091}"
mkdir -p "$RUN"
cd "$ROOT/services/backend"

uv run python ../../scripts/local/dev_admin_token.py >/dev/null
if [ ! -d "$ROOT/apps/admin/dist" ]; then
  (cd "$ROOT" && pnpm --filter "./packages/**" run build && pnpm --filter @onbusiness/admin run build) >/dev/null
fi
model_dir="$ROOT/.local/models/bge-small-en-v1.5"
if [ ! -d "$model_dir" ]; then
  python3 "$ROOT/scripts/local/fetch_embedding_model.py" "$model_dir"
fi

uv run python ../../scripts/local/run_fake_gem.py --port "$GEM_PORT" &
gem_pid=$!
# Only the public JWKS directory is served; the private key stays one level up.
python3 -m http.server "$JWKS_PORT" --bind 127.0.0.1 --directory "$ROOT/.local/dev-admin/public" >/dev/null 2>&1 &
jwks_pid=$!
trap 'kill "$gem_pid" "$jwks_pid" 2>/dev/null || true' EXIT

export APP_ENV=local
export DATABASE_PATH="$RUN/app.db" TEMP_DIR="$RUN/tmp"
export OBJECT_STORE=local LOCAL_OBJECT_STORE_DIR="$RUN/objects"
export EMBEDDING_MODEL_DIR="$model_dir"
export GEM_BIDPLUS_BASE_URL="http://127.0.0.1:$GEM_PORT" GEM_ALLOW_INSECURE_TEST_HOSTS=true
export AI_PROVIDER="${AI_PROVIDER:-disabled}" PUSH_PROVIDER=disabled
export JOB_TOKEN_HMAC_SECRET="${JOB_TOKEN_HMAC_SECRET:-local-only-job-token-secret-0123456789}"
export REQUEST_HMAC_SECRET="${REQUEST_HMAC_SECRET:-local-only-request-secret-0123456789}"
export COGNITO_USER_POOL_ID=ap-south-1_LocalDev COGNITO_APP_CLIENT_ID=local-admin
export COGNITO_JWKS_URL="http://127.0.0.1:$JWKS_PORT/jwks.json"
export COGNITO_DOMAIN="${COGNITO_DOMAIN:-localhost.invalid}"
export ADMIN_STATIC_DIR="$ROOT/apps/admin/dist"
export API_PUBLIC_URL="http://127.0.0.1:$API_PORT"

echo "API on http://127.0.0.1:$API_PORT (docs at /docs), fake GeM on http://127.0.0.1:$GEM_PORT"
uv run uvicorn app.main:create_app --factory --host "$API_HOST" --port "$API_PORT" --workers 1
