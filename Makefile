.PHONY: help setup dev build serve test lint format smoke docker clean

help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-10s\033[0m %s\n", $$1, $$2}'

setup: ## Create .venv, install backend + OCR sidecar + frontend dependencies
	./scripts/setup.sh

dev: ## API (reload) + Vite dev server
	./scripts/dev.sh

build: ## Build the frontend bundle into frontend/dist
	./scripts/build.sh

serve: build ## Build the frontend and serve everything from FastAPI on :8000
	cd backend && ../.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

test: ## Run the backend test-suite (real OCR included)
	cd backend && ../.venv/bin/python -m pytest

lint: ## ruff + TypeScript type-check
	cd backend && ../.venv/bin/ruff check app tests
	cd frontend && npm run typecheck

format: ## Auto-fix lint issues and format
	cd backend && ../.venv/bin/ruff check app tests --fix && ../.venv/bin/ruff format app tests
	cd frontend && npm run build

smoke: ## End-to-end smoke test against a running API
	./scripts/smoke_test.sh

docker: ## Build the production image
	docker build -t courdule:latest .

clean: ## Remove caches and generated artefacts
	rm -rf backend/data .pytest_cache backend/.pytest_cache backend/.ruff_cache frontend/dist
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
