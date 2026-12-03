.PHONY: db-up migrate test-backend build-frontend dev-backend dev-frontend

db-up:
	docker compose -f deploy/docker-compose.dev.yml up -d

migrate:
	cd backend && .venv/bin/alembic upgrade head

test-backend:
	cd backend && .venv/bin/pytest -v

build-frontend:
	cd frontend && npm run build

dev-backend:
	cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000

dev-frontend:
	cd frontend && npm run dev
