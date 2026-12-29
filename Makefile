BIN := .venv/bin

.DEFAULT_GOAL := help
.PHONY: help venv install lint format test check

help:  ## Show this help
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

venv:  ## Create the virtual environment
	python3 -m venv .venv

install: venv  ## Install dev dependencies and git hooks
	$(BIN)/pip install -r requirements-dev.txt
	$(BIN)/pre-commit install

lint:  ## Check code style and bugs
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .

format:  ## Fix style automatically
	$(BIN)/ruff check --fix .
	$(BIN)/ruff format .

test:  ## Run tests (repo checks, then each service)
	$(BIN)/pytest
	cd tools/sample-target && ../../$(BIN)/pytest
	cd services/health-service && ../../$(BIN)/pytest
	cd services/gateway && ../../$(BIN)/pytest
	cd services/notification-service && ../../$(BIN)/pytest

check: lint test  ## Everything CI runs
