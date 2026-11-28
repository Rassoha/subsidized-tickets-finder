# Development workflow for aviasubsidy-tracker (Windows: use `make` via Git Bash
# or run the underlying commands directly).

COMPOSE = docker compose
PY = python

.PHONY: help up down build logs ps migrate test test-unit test-live parse-now swagger lint

help:  ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "%-14s %s\n", $$1, $$2}'

up: build  ## Start the whole stack (postgres, redis, api, worker, beat, bot)
	$(COMPOSE) up -d

down:  ## Stop the stack
	$(COMPOSE) down

build:  ## Rebuild images
	$(COMPOSE) build

logs:  ## Follow logs of all services
	$(COMPOSE) logs -f --tail=50

ps:  ## Show container status
	$(COMPOSE) ps

migrate:  ## Apply Alembic migrations inside a one-shot container
	$(COMPOSE) run --rm migrate

test: test-unit  ## Run unit tests (default)

test-unit:  ## Fast unit tests, no network
	$(PY) -m pytest tests/unit -q

test-live:  ## Live parser tests (needs internet; hits real airline sites)
	$(PY) -m pytest tests/integration -q -m network

parse-now:  ## Trigger an immediate parse cycle via the beat task
	$(COMPOSE) exec worker celery -A app.workers.celery_app.celery_app call app.workers.tasks.parse_routes.parse_all_airlines

swagger:  ## Print the URL of the interactive API docs
	@echo "Swagger UI: http://localhost:8000/docs"

lint:  ## Ruff over the codebase
	$(PY) -m ruff check app tests
