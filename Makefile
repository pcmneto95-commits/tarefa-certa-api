.PHONY: install run lint format typecheck test cov migrate docker-up docker-down

install:
	uv sync --dev

run:
	uv run uvicorn tarefa_certa_api.main:app --reload --host 0.0.0.0 --port 8000

lint:
	uv run ruff check .

format:
	uv run ruff format .

typecheck:
	uv run pyright

test:
	uv run pytest --no-cov

cov:
	uv run pytest

migrate:
	uv run alembic upgrade head

docker-up:
	docker compose up -d --build

docker-down:
	docker compose down -v
