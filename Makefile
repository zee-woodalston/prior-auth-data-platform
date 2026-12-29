.DEFAULT_GOAL := help
PYTHON ?= python3
VENV ?= .venv
BIN := $(VENV)/bin
IMAGE ?= prior-auth-data-platform

.PHONY: help
help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

$(BIN)/activate:
	$(PYTHON) -m venv $(VENV)
	$(BIN)/pip install --upgrade pip

.PHONY: install
install: $(BIN)/activate ## Create a virtualenv and install the package with dev tools
	$(BIN)/pip install -e ".[dev,llm]"
	$(BIN)/pre-commit install

.PHONY: lint
lint: ## Lint and check formatting
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

.PHONY: format
format: ## Auto-format and fix lint issues
	$(BIN)/ruff format .
	$(BIN)/ruff check --fix .

.PHONY: typecheck
typecheck: ## Static type checking
	$(BIN)/mypy

.PHONY: test
test: ## Run the test suite with coverage
	$(BIN)/pytest --cov --cov-report=term-missing

.PHONY: check
check: lint typecheck test ## Everything CI runs

.PHONY: run
run: ## Run the full pipeline (generate -> ingest -> transform -> publish -> evaluate)
	$(BIN)/priorauth run

.PHONY: demo
demo: ## Call a few MCP tools, including two that must be refused
	@call() { printf "\n> [%s] %s %s\n" "$$1" "$$2" "$$3"; \
		PA_LOG_LEVEL=WARNING $(BIN)/priorauth call --principal "$$1" "$$2" "$$3" || true; }; \
	call quality-analyst get_metric '{"metric": "standard_denied", "plan_id": "MA-1001", "year": 2026}'; \
	call quality-analyst get_breakdown '{"plan_id": "QHP-3001", "year": 2026, "priority": "standard", "by": "service_category"}'; \
	call ma-reviewer list_open_requests '{"plan_id": "MA-1001", "due_within_hours": 72, "limit": 2}'; \
	call quality-analyst list_open_requests '{"plan_id": "MA-1001"}'; \
	call ma-reviewer get_metric '{"metric": "standard_denied", "plan_id": "MCD-2001", "year": 2026}'

.PHONY: serve
serve: ## Start the MCP server over HTTP on 127.0.0.1:8000/mcp (set a PA_TOKEN_... first)
	$(BIN)/priorauth serve --http

.PHONY: evaluate-agent
evaluate-agent: ## Score Claude on the MCP tools (needs ANTHROPIC_API_KEY, costs money)
	$(BIN)/priorauth evaluate-agent

.PHONY: dbt-docs
dbt-docs: ## Build the dbt documentation site from the last run
	PA_WAREHOUSE_PATH="$(CURDIR)/data/warehouse.duckdb" $(BIN)/dbt docs generate \
		--project-dir dbt --profiles-dir dbt --target-path "$(CURDIR)/artifacts/dbt"

.PHONY: docker-build
docker-build: ## Build the container image
	docker build -t $(IMAGE):latest .

.PHONY: docker-run
docker-run: ## Run the pipeline in Docker, persisting outputs to ./data and ./artifacts
	docker run --rm -v "$(CURDIR)/data:/app/data" -v "$(CURDIR)/artifacts:/app/artifacts" \
		$(IMAGE):latest run

.PHONY: docker-serve
docker-serve: ## Serve MCP over HTTP from Docker, using the outputs of docker-run
	docker run --rm -p 127.0.0.1:8000:8000 -e PA_HOST=0.0.0.0 \
		-e PA_TOKEN_QUALITY_ANALYST -e PA_TOKEN_MA_REVIEWER -e PA_TOKEN_MEDICAID_REVIEWER \
		-v "$(CURDIR)/data:/app/data" $(IMAGE):latest serve --http

.PHONY: clean
clean: ## Remove generated data, artifacts and caches
	rm -rf data/fhir data/truth data/audit data/*.duckdb artifacts/*
	rm -rf dbt/target dbt/logs .pytest_cache .mypy_cache .ruff_cache .coverage
