PY := backend/.venv/bin/python
.PHONY: setup sandbox infra migrate backend worker frontend demo test test-postgres lint benchmark up down

setup:            ## create the virtualenv, install backend and frontend dependencies
	python3 -m venv backend/.venv
	backend/.venv/bin/pip install -r backend/requirements.lock
	cd frontend && npm ci

sandbox:          ## build the experiment sandbox image
	docker build -t aegis-sandbox:0.1 experiment-sandbox

infra:            ## start PostgreSQL (pgvector) and Redis
	docker compose up -d postgres redis

migrate:          ## apply database migrations (PostgreSQL)
	cd backend && .venv/bin/alembic upgrade head

backend:          ## run the API on http://localhost:8000
	cd backend && .venv/bin/uvicorn app.main:app --port 8000

worker:           ## run a Celery worker (AEGIS_EXECUTION_MODE=celery)
	cd backend && .venv/bin/celery -A app.orchestration.celery_app:celery_app worker --loglevel=INFO --concurrency=2

frontend:         ## run the UI on http://localhost:5173
	cd frontend && npm run dev

demo:             ## run the demonstration scenario against a running backend
	$(PY) scripts/demo.py

test:             ## backend tests (SQLite; Docker tests skip without the image) and frontend tests
	cd backend && .venv/bin/python -m pytest tests -q
	cd frontend && npm test

test-postgres:    ## backend tests against PostgreSQL + pgvector (needs `make infra`)
	docker compose exec -T postgres psql -U aegis -d aegis -qc "create database aegis_test" || true
	cd backend && AEGIS_TEST_POSTGRES_URL=postgresql+psycopg://aegis:aegis@localhost:5432/aegis_test .venv/bin/python -m pytest tests -q

lint:             ## ruff, eslint and type checks
	cd backend && .venv/bin/ruff check app tests && .venv/bin/ruff format --check app tests
	cd frontend && npm run lint && npm run typecheck

benchmark:        ## run the benchmark suite (3 seeds, all configurations; about 30 minutes)
	cd backend && .venv/bin/python -m app.benchmarks.cli --seeds 0 1 2

up:               ## full stack in Docker: http://localhost:8080
	docker compose up --build -d

down:
	docker compose down
