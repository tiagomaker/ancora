.PHONY: help infra up down logs dev-api dev-worker dev-web migrate test lint format sample

help:  ## List targets
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

infra:  ## Start Postgres and Redis only (for local development)
	docker compose up -d postgres redis

up:  ## Run the whole stack in Docker (web on :8080, API on :8000)
	docker compose --profile app up -d --build

down:  ## Stop everything
	docker compose --profile app down

logs:  ## Follow API and worker logs
	docker compose --profile app logs -f api worker

migrate:  ## Apply database migrations
	cd backend && uv run alembic upgrade head

dev-api:  ## API with auto-reload on :8000
	cd backend && uv run uvicorn ancora.api.app:app --reload --port 8000

dev-worker:  ## Background worker
	cd backend && uv run arq ancora.worker.main.WorkerSettings

dev-web:  ## Web app with hot reload on :5173
	cd web && npm run dev

test:  ## Backend tests (needs `make infra`)
	cd backend && uv run pytest -q

lint:  ## Lint backend and web
	cd backend && uv run ruff check src tests && uv run ruff format --check src tests
	cd web && npm run lint

format:  ## Format backend code
	cd backend && uv run ruff check --fix src tests && uv run ruff format src tests

sample:  ## Regenerate the sample product catalog PDF
	cd backend && uv run python ../examples/make_sample_catalog.py
