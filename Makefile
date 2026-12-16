# Works with the make 3.81 that ships with macOS.
SHELL := /bin/bash
API := cd apps/api && uv run --frozen
WEB := cd apps/web && pnpm

.PHONY: help install dev dev-web dev-api dev-worker test test-api test-web check build client \
	client-check migrate doctor seed eval

help: ## Show these commands
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-9s %s\n", $$1, $$2}'

install: ## Install what the API and the web app need
	cd apps/api && uv sync --frozen
	$(WEB) install --frozen-lockfile

dev: ## Web, API and worker together. Stop them with Ctrl+C
	@$(MAKE) -j3 dev-web dev-api dev-worker

dev-web:
	@python3 scripts/web_env.py apps/web pnpm dev

dev-api:
	@$(API) uvicorn app.main:create_app --factory --reload --reload-dir app --port 8000

dev-worker:
	@$(API) python -m app.worker

test: test-api test-web ## All tests. Docker must be running

test-api:
	$(API) pytest

test-web:
	$(WEB) test

check: ## Lint, types and tests, the same as CI
	$(API) ruff format --check .
	$(API) ruff check .
	$(API) mypy
	@$(MAKE) client-check
	$(WEB) lint
	$(WEB) typecheck
	@$(MAKE) test

build: ## Build the web app for production
	@python3 scripts/web_env.py apps/web pnpm build

client: ## Regenerate the TypeScript client after an API change
	@$(API) python -m app.export_openapi > ../web/lib/api/openapi.json
	$(WEB) generate-client

client-check:
	@$(API) python -m app.export_openapi | diff -q - ../web/lib/api/openapi.json >/dev/null \
		|| (echo "The TypeScript client is out of date. Run make client." && exit 1)

migrate: ## Apply database migrations as the owner role
	@$(API) alembic upgrade head

doctor: ## Try the values in .env and say which one is wrong, without showing it
	@$(API) python -m app.check_setup

seed: ## Demo organization from sample-data (not built yet)
	@echo "make seed is not built yet. It needs receipts and charges, which arrive in Phases 1 to 3." && exit 1

eval: ## Extraction and matching scores (not built yet)
	@echo "make eval is not built yet. It arrives in Phase 1, with receipt reading." && exit 1
