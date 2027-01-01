# Local developer commands. `make check` = every gate except
# the real-Gemini model tests (`make test-model`).

UV ?= uv
RUN := $(UV) run

.DEFAULT_GOAL := help
.PHONY: help setup sync up down stack stack-logs migrate seed-graphs test test-model validate-graphs scenarios lint fmt typecheck imports domain-words sql-location migrations-check check hooks ui-check

help: ## List targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-18s %s\n", $$1, $$2}'

sync: ## Install the workspace and dev tools (uv.lock)
	$(UV) sync --locked

up: ## Start Postgres only and wait until it is healthy (processes run from source)
	docker compose up -d --wait postgres

setup: ## First run: create .env from .env.example (skips what exists)
	@if [ -f .env ]; then echo ".env: found (left as is)"; \
	else cp .env.example .env && echo ".env: created from .env.example (add GOOGLE_API_KEY for model turns)"; fi
	@echo "next: make stack"

stack: ## Build and start the whole system (UI at http://127.0.0.1:8088/) and wait until healthy
	docker compose up -d --build --wait

stack-logs: ## Follow the logs of the whole system
	docker compose logs -f

down: ## Stop the compose services, whole system or Postgres only (data volume kept)
	docker compose down

migrate: ## Apply Alembic migrations to the dev database
	$(RUN) alembic upgrade head

seed-graphs: ## Import graphs/ into the dev database and activate root graphs
	$(RUN) rengine graph import graphs/ --activate

test: ## Run all tests except model tests (Postgres via testcontainers)
	$(RUN) pytest -m "not model"

test-model: ## Run real-Gemini tests (needs GOOGLE_API_KEY in .env)
	@$(RUN) python scripts/require_google_api_key.py
	@$(RUN) pytest -m model; status=$$?; \
	if [ $$status -eq 5 ]; then echo "test-model: no tests marked 'model' exist yet (nothing ran)."; exit 0; fi; \
	exit $$status

validate-graphs: ## Check every graph in graphs/ against the format rules
	@for g in graphs/*/; do $(RUN) rengine graph validate $$g -x connectors_gpucloud.extension:install || exit 1; done

scenarios: ## Run every graph's tests.yaml in memory (diagnose_gpu_issue needs GOOGLE_API_KEY)
	@status=0; for g in graphs/*/; do $(RUN) rengine sim run $$g --memory || status=1; done; exit $$status

lint: ## Ruff lint + format check
	$(RUN) ruff check .
	$(RUN) ruff format --check .

fmt: ## Format and auto-fix
	$(RUN) ruff format .
	$(RUN) ruff check --fix .

typecheck: ## mypy --strict
	$(RUN) mypy

imports: ## import-linter layer, vendor, and repository contracts
	$(RUN) lint-imports

domain-words: ## Fail on tenant/workflow words in engine/ and connectors/builtin/
	$(RUN) python scripts/check_domain_words.py

sql-location: ## Fail on SQL strings outside engine/persistence/postgres (R1)
	$(RUN) python scripts/check_sql_location.py

migrations-check: ## tables.py and migrations agree (needs `make up && make migrate`)
	$(RUN) alembic check

ui-check: ## Builder UI: lint, typecheck, unit tests (needs `npm ci` in builder-ui once; not part of `check`)
	cd builder-ui && npm run check && npm test

check: lint typecheck imports domain-words sql-location migrations-check test ## All gates except model tests

hooks: ## Install the local pre-commit hooks
	$(RUN) pre-commit install
