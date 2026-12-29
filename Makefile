.PHONY: up down lint test

up:
	docker compose up -d --wait

down:
	docker compose down -v

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy src

test: up
	uv run --env-file .env.example pytest
