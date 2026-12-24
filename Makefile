.PHONY: up down test lint e2e check-ai check-gemini token-key

up:            ## Start everything on http://localhost:3000
	docker compose up --build

down:          ## Stop everything, keep the data
	docker compose down

test:          ## Backend tests. Needs PostgreSQL; wipes the smm_test database
	cd backend && uv run pytest -q

lint:
	cd backend && uv run ruff check . && uv run ruff format --check .
	cd frontend && npm run lint && npm run typecheck

e2e:           ## Browser test against a running stack with demo AI
	cd frontend && npm run e2e

check-ai:      ## Ask each agent's model one tiny question
	cd backend && uv run python -m app.llm.roster

check-gemini:  ## Check the Gemini key, model names, link reading and optional extras
	cd backend && uv run python -m app.llm.gemini

token-key:     ## Create a TOKEN_ENCRYPTION_KEY for .env
	@cd backend && uv run python -m app.crypto
