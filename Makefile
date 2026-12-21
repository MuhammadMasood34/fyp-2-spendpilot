# Works with the make 3.81 that ships with macOS.
SHELL := /bin/bash
API := cd apps/api && uv run --frozen
WEB := cd apps/web && pnpm

# Every real call to OpenAI from this computer is counted in this file. Reading stops before the
# total could pass the limit. Ask the owner before raising it.
SPENDING := LLM_LEDGER_FILE=$(CURDIR)/.openai-spending.jsonl LLM_LEDGER_LIMIT_USD=2

.PHONY: help install dev dev-web dev-api dev-worker dev-mail test test-api test-web check e2e build client \
	client-check migrate doctor seed eval spending bucket demo demo-stop demo-lock share share-stop

help: ## Show these commands
	@grep -E '^[a-z0-9-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-9s %s\n", $$1, $$2}'

install: ## Install what the API and the web app need
	cd apps/api && uv sync --frozen
	$(WEB) install --frozen-lockfile

demo: ## Everything on this Mac with a local Supabase, at http://localhost:8080. Fast
	@python3 scripts/demo.py start

demo-stop: ## Stop make demo. Its data stays for next time
	@python3 scripts/demo.py stop

demo-lock: ## Once per restart: keep the demo's database and Supabase to this Mac. Asks for a password
	@python3 scripts/demo.py lock

share: ## Public link to make demo by Tailscale Funnel, port 8080 only. EMAILS="a@x.com,b@y.com" may sign up
	@EMAILS="$(EMAILS)" python3 scripts/share.py start

share-stop: ## Take the public link down
	@python3 scripts/share.py stop

dev: ## Web, API and worker together. Stop them with Ctrl+C
	@$(MAKE) -j3 dev-web dev-api dev-worker

dev-web:
	@python3 scripts/web_env.py apps/web pnpm dev

dev-api:
	@$(API) uvicorn app.main:create_app --factory --reload --reload-dir app --port 8000

dev-worker:
	@cd apps/api && $(SPENDING) uv run --frozen python -m app.worker

dev-mail: ## Receive receipts by email. Needs MAIL_ADDRESS and MAIL_APP_PASSWORD in .env
	@$(API) python -m app.mail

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

# A Mac that sleeps halfway suspends the browser's network and fails the run. Keep it awake.
KEEP_AWAKE := $(shell command -v caffeinate >/dev/null 2>&1 && echo caffeinate -i)

e2e: ## Browser tests of the demo path and every screen's states. Needs make dev running
	cd apps/web && $(KEEP_AWAKE) npx playwright test $(ARGS)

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

seed: ## Not needed: open the sample company from the company menu in the app
	@echo "Open a sample company from the company menu in the app. It is made from sample-data." && exit 1

rates: ## List charges valued at a wrong exchange rate. ARGS=--apply corrects unconfirmed ones
	@$(API) python -m app.fix_rates $(ARGS)

eval: ## Read the samples with the real models and score them. Costs about two cents
	@cd apps/api && $(SPENDING) uv run --frozen python -m app.evaluate $(ARGS)

spending: ## How much OpenAI use this computer has counted
	@cd apps/api && $(SPENDING) uv run --frozen python -m app.reading.ledger

bucket: ## Create the private bucket for receipts, or put its limits back
	@$(API) python -m app.make_bucket
