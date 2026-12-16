.PHONY: help setup dev test build lint migrate seed clean

BACKEND_DIR := backend
WIDGET_DIR := widget
PYTHON := $(BACKEND_DIR)/.venv/Scripts/python.exe
PIP := $(BACKEND_DIR)/.venv/Scripts/pip.exe

# Detect OS for activation script
ifeq ($(OS),Windows_NT)
    VENV_ACTIVATE := $(BACKEND_DIR)\.venv\Scripts\activate
    PYTHON_BIN := $(BACKEND_DIR)/.venv/Scripts/python.exe
else
    VENV_ACTIVATE := source $(BACKEND_DIR)/.venv/bin/activate
    PYTHON_BIN := $(BACKEND_DIR)/.venv/bin/python
endif

## help: Show this help message
help:
	@echo "PMML AI Chatbot — Available Commands"
	@echo ""
	@grep -E '^## ' $(MAKEFILE_LIST) | sed 's/## /  /'

## setup: Install all dependencies (backend + widget)
setup: setup-backend setup-widget

setup-backend:
	@echo "==> Setting up Python backend..."
	cd $(BACKEND_DIR) && py -m venv .venv
	$(PYTHON_BIN) -m pip install --upgrade pip
	$(PYTHON_BIN) -m pip install -e ".[dev]"
	@echo "Backend dependencies installed."

setup-widget:
	@echo "==> Setting up Node widget..."
	cd $(WIDGET_DIR) && npm ci
	@echo "Widget dependencies installed."

## env: Copy .env.example to .env (safe — won't overwrite)
env:
	@if not exist .env (copy .env.example .env && echo ".env created from .env.example") else (echo ".env already exists — skipping")

## migrate: Run Alembic database migrations
migrate:
	@echo "==> Running database migrations..."
	$(PYTHON_BIN) -m alembic -c $(BACKEND_DIR)/alembic.ini upgrade head

## seed: Seed local database with demo data
seed:
	@echo "==> Seeding demo data..."
	$(PYTHON_BIN) scripts/seed_mock_data.py

## dev-backend: Run FastAPI backend in development mode
dev-backend:
	@echo "==> Starting backend on http://localhost:8000..."
	$(PYTHON_BIN) -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 --app-dir $(BACKEND_DIR)

## dev-widget: Run Vite widget dev server
dev-widget:
	@echo "==> Starting widget dev server on http://localhost:5173..."
	cd $(WIDGET_DIR) && npm run dev

## dev: Run both backend and widget (requires two terminals or use Docker)
dev:
	@echo "Use 'make dev-backend' and 'make dev-widget' in separate terminals."
	@echo "Or use 'make docker-up' for Docker Compose."

## docker-up: Start all services with Docker Compose
docker-up:
	docker compose up --build

## docker-down: Stop all Docker services
docker-down:
	docker compose down

## test: Run all tests (backend + widget)
test: test-backend test-widget

## test-backend: Run Python backend tests
test-backend:
	@echo "==> Running backend tests..."
	$(PYTHON_BIN) -m pytest $(BACKEND_DIR)/tests/ -v --tb=short

## test-widget: Run JavaScript widget tests
test-widget:
	@echo "==> Running widget tests..."
	cd $(WIDGET_DIR) && npm test

## lint: Run linters (ruff for Python, no JS linter configured)
lint:
	@echo "==> Linting Python..."
	$(PYTHON_BIN) -m ruff check $(BACKEND_DIR)/app $(BACKEND_DIR)/tests
	$(PYTHON_BIN) -m ruff format --check $(BACKEND_DIR)/app $(BACKEND_DIR)/tests

## format: Auto-format Python code with ruff
format:
	$(PYTHON_BIN) -m ruff format $(BACKEND_DIR)/app $(BACKEND_DIR)/tests
	$(PYTHON_BIN) -m ruff check --fix $(BACKEND_DIR)/app $(BACKEND_DIR)/tests

## build: Build widget for production
build:
	@echo "==> Building widget..."
	cd $(WIDGET_DIR) && npm run build
	@echo "Widget built to widget/dist/"

## clean: Remove build artifacts and caches
clean:
	rm -rf $(WIDGET_DIR)/dist
	rm -rf $(WIDGET_DIR)/node_modules
	find $(BACKEND_DIR) -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find $(BACKEND_DIR) -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true
	find $(BACKEND_DIR) -type d -name .ruff_cache -exec rm -rf {} + 2>/dev/null || true
