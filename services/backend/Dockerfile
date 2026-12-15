# syntax=docker/dockerfile:1.7
# One linux/arm64 image: the API, the durable worker and the compiled admin dashboard
# in a single Uvicorn process (the only SQLite writer). Build from the repository root:
#
#   docker buildx build --platform linux/arm64 -f services/backend/Dockerfile -t onbusiness-gem:local .
#
# No secrets are baked in; runtime configuration comes from the instance environment file.

ARG NODE_IMAGE=node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070
ARG PYTHON_IMAGE=python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.9.30@sha256:538e0b39736e7feae937a65983e49d2ab75e1559d35041f9878b7b7e51de91e4

FROM ${UV_IMAGE} AS uv

# Build on the target architecture. Keep compilers, source archives and the download
# client out of the final image. Emit versioned packages so dpkg and image scans
# can identify the upstream components, including the library CPython actually loads.
FROM ${PYTHON_IMAGE} AS native
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential ca-certificates cmake curl libjpeg62-turbo-dev libpng-dev \
    libtiff-dev pkg-config zlib1g-dev
COPY services/backend/build-native.sh /build-native.sh
RUN bash /build-native.sh

# Static admin assets are architecture independent, so build them natively.
FROM --platform=$BUILDPLATFORM ${NODE_IMAGE} AS admin
WORKDIR /src
RUN corepack enable && corepack prepare pnpm@10.33.4 --activate
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY packages ./packages
COPY apps/admin ./apps/admin
COPY apps/mobile ./apps/mobile
COPY infra/cdk/package.json ./infra/cdk/package.json
# shared-types is a mobile dependency, not an admin one, so the admin filter
# alone leaves it without node_modules and `tsc` missing.
RUN pnpm install --frozen-lockfile --ignore-scripts \
      --filter "@onbusiness/admin..." --filter "@onbusiness/mobile..." --filter "./packages/**" \
    && pnpm --filter "./packages/**" run build \
    && pnpm --filter @onbusiness/admin run build

# The web client always uses the current origin at runtime. Never bundle local preview settings.
RUN APP_ENV=production EXPO_NO_TELEMETRY=1 CI=1 API_DOMAIN_NAME=api.mobile.onbusiness.in \
    API_PUBLIC_URL=https://api.mobile.onbusiness.in \
    pnpm --filter @onbusiness/mobile run export:web --max-workers 2

FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
# Remove the optional Python NIS extension and its RPC/Kerberos dependency chain.
# OCR only accepts already downloaded page images and needs no URL or archive reader.
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
    && rm -f /usr/local/lib/python3.12/lib-dynload/nis.*.so \
    && apt-get purge -y libnsl2 libtirpc3 libtirpc-common libgssapi-krb5-2 \
       libkrb5-3 libkrb5support0 libk5crypto3 \
    && apt-get install -y --no-install-recommends \
       ca-certificates libgomp1 libjpeg62-turbo libpng16-16 libstdc++6 libtiff6 zlib1g \
       tesseract-ocr-eng tesseract-ocr-hin tesseract-ocr-osd \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=bind,from=native,source=/packages,target=/packages \
    dpkg -i /packages/*.deb && apt-get check && ldconfig
COPY --from=uv /uv /usr/local/bin/uv

WORKDIR /app
COPY services/backend/pyproject.toml services/backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY services/backend/app ./app
COPY services/backend/migrations ./migrations
RUN uv sync --frozen --no-dev

# Pinned embedding artifact with per-file SHA-256 verification.
COPY scripts/local/fetch_embedding_model.py /tmp/fetch_embedding_model.py
RUN /app/.venv/bin/python /tmp/fetch_embedding_model.py /opt/models/bge-small-en-v1.5 \
    && rm /tmp/fetch_embedding_model.py

COPY --from=admin /src/apps/admin/dist /opt/admin
COPY --from=admin /src/apps/mobile/dist /opt/seller

RUN useradd --system --uid 10001 --user-group --home-dir /var/lib/onbusiness-gem --no-create-home onbusiness \
    && rm /usr/local/bin/uv
USER 10001:10001

ENV PATH=/app/.venv/bin:$PATH \
    APP_ENV=production \
    DATABASE_PATH=/var/lib/onbusiness-gem/app.db \
    TEMP_DIR=/var/lib/onbusiness-gem/tmp \
    EMBEDDING_MODEL_DIR=/opt/models/bge-small-en-v1.5 \
    SELLER_STATIC_DIR=/opt/seller \
    ADMIN_STATIC_DIR=/opt/admin \
    TESSDATA_PREFIX=/usr/share/tesseract-ocr/5/tessdata \
    OCR_LANGUAGES=eng+hin

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/v1/health/live', timeout=4).status == 200 else 1)"]

# Exactly one worker process: it owns SQLite writes and the durable job leases.
# Keep-alive exceeds the load balancer idle timeout (150 s).
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "1", "--timeout-keep-alive", "160", "--no-server-header", "--no-access-log"]
