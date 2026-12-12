SHELL := /bin/bash
RUFF := $(shell if [ -x .venv/bin/ruff ]; then echo .venv/bin/ruff; else echo ruff; fi)
PYTEST := $(shell if [ -x .venv/bin/pytest ]; then echo .venv/bin/pytest; else echo pytest; fi)

.PHONY: check lint test up down

check:
	@./scripts/check_prereqs.sh

lint:
	@$(RUFF) check .

test:
	@PYTHONPATH=services $(PYTEST) services

up:
	@docker compose up -d

down:
	@docker compose down -v
