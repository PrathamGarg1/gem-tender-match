SHELL := /bin/bash
BACKEND := services/backend
UV := uv --directory $(BACKEND)
MODEL_DIR ?= .local/models/bge-small-en-v1.5

.PHONY: help install fetch-model backend-format backend-lint backend-typecheck backend-test \
	openapi openapi-check ts-build ts-test ts-lint ts-typecheck cdk-synth cdk-test e2e \
	test lint run-local preview fake-gem

help:
	@grep -E '^[a-z-]+:' Makefile | cut -d: -f1

install:
	pnpm install --frozen-lockfile
	$(UV) sync --frozen

fetch-model:
	python3 scripts/local/fetch_embedding_model.py $(MODEL_DIR)

backend-format:
	$(UV) run ruff format app tests ../../tests ../../scripts

backend-lint:
	$(UV) run ruff format --check app tests ../../tests ../../scripts
	$(UV) run ruff check app tests ../../tests ../../scripts

backend-typecheck:
	$(UV) run mypy

backend-test:
	$(UV) run pytest -q

openapi:
	$(UV) run python ../../scripts/local/export_openapi.py
	pnpm --filter @onbusiness/api-client run generate

openapi-check:
	$(UV) run python ../../scripts/local/export_openapi.py --check
	pnpm --filter @onbusiness/api-client run check:generated

ts-build:
	pnpm -r --filter "./packages/**" run build

ts-typecheck: ts-build
	pnpm -r run typecheck

ts-lint:
	pnpm format:check
	pnpm -r run lint

ts-test: ts-build
	pnpm -r run test

# Offline synth. Domain and hosted zone default to mobile.onbusiness.in in infra/cdk/lib/config.ts.
ENV_NAME ?= prod
CDK_CONTEXT = -c envName=$(ENV_NAME) $(if $(HOSTED_ZONE_ID),-c hostedZoneId=$(HOSTED_ZONE_ID)) \
	$(if $(DOMAIN_NAME),-c domainName=$(DOMAIN_NAME)) $(if $(HOSTED_ZONE_NAME),-c hostedZoneName=$(HOSTED_ZONE_NAME))

cdk-synth:
	pnpm --filter @onbusiness/cdk exec cdk synth --quiet $(CDK_CONTEXT)

cdk-test:
	pnpm --filter @onbusiness/cdk run test

e2e: ts-build
	$(UV) run pytest -c pyproject.toml -q ../../tests/e2e

lint: backend-lint ts-lint
test: backend-test ts-test

run-local:
	bash scripts/local/run_local.sh

preview:
	SELLER_PREVIEW=1 bash scripts/local/run_local.sh

fake-gem:
	$(UV) run python ../../scripts/local/run_fake_gem.py
