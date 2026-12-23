.PHONY: setup dev-api dev-web test test-api test-web e2e lint verify

setup:            ## install everything and prepare the database
	cd backend && uv sync && uv run alembic upgrade head && uv run launchpad seed
	cd frontend && npm install

dev-api:
	cd backend && uv run launchpad serve

dev-web:
	cd frontend && npm run dev

test: test-api test-web

test-api:         ## needs Postgres with a launchpad_test database
	cd backend && uv run pytest

test-web:
	cd frontend && npm test

e2e:              ## needs the API and a production build running; see README
	cd frontend && npm run e2e

lint:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy
	cd frontend && npm run lint && npm run typecheck

verify:           ## fetch every cited page again and rewrite docs/verification-report.md
	cd backend && uv run launchpad verify-library
