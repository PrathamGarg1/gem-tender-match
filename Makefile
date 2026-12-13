SHELL := /bin/bash
BACKEND := services/backend
UV := uv --directory $(BACKEND)
MODEL_DIR ?= .local/models/bge-small-en-v1.5

.PHONY: help install fetch-model backend-format backend-lint backend-typecheck backend-test \
	openapi openapi-check ts-build ts-test ts-lint ts-typecheck cdk-synth cdk-test e2e \
	test lint run-local fake-gem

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

# Offline synth; example values stand in until the owner supplies the real domain and zone.
DOMAIN_NAME ?= api.example.in
HOSTED_ZONE_ID ?= Z0123456789ABCDEFGHIJ
HOSTED_ZONE_NAME ?= example.in
ENV_NAME ?= prod
CDK_CONTEXT = -c envName=$(ENV_NAME) -c domainName=$(DOMAIN_NAME) \
	-c hostedZoneId=$(HOSTED_ZONE_ID) -c hostedZoneName=$(HOSTED_ZONE_NAME)

cdk-synth:
	pnpm --filter @onbusiness/cdk exec cdk synth --quiet $(CDK_CONTEXT)

cdk-test:
	pnpm --filter @onbusiness/cdk run test

e2e: ts-build
	$(UV) run pytest -q ../../tests/e2e

lint: backend-lint ts-lint
test: backend-test ts-test

run-local:
	bash scripts/local/run_local.sh

fake-gem:
	$(UV) run python ../../scripts/local/run_fake_gem.py
