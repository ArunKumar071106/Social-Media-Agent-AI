# Social Media Manager Agent

A team of AI agents that researches, plans, writes, optimises, schedules and measures social content for
Instagram, LinkedIn, Facebook, X and YouTube. **Nothing is published until a person approves that exact
version.** It starts with CodeDock and supports many clients and brands.

> **What is real today:** the agents, review, approval, scheduling and access control.
> **What is simulated:** posting and performance numbers. No social account is connected yet.

## Start it

You need Docker.

```bash
docker compose up --build
```

Open http://localhost:3000 and sign in as `owner@codedock.example`. Without a Gemini key you get "Demo AI":
fixed sample text that shows the workflow.

Then:

1. Open **Brand** and replace the placeholder CodeDock profile. The agents base everything on it.
2. Copy `.env.example` to `.env`, add `GEMINI_API_KEY`, and restart to get real research and writing.

Before the first real run, check your key. This lists the models it can use, and tests structured output and
search grounding:

```bash
docker compose run --rm api python -m app.llm.gemini
```

If a model is not available, change `GEMINI_MODEL` or `GEMINI_FAST_MODEL` in `.env`. Search grounding may need
a Google project with billing enabled.

## How a post moves

```
Research > Strategy > Creation > SEO/AEO/GEO > Adaptation > Quality check > YOU > Schedule > Publish > Analytics
                        ^                                        |           |                            |
                        +------------- up to 2 retries ----------+           |                            |
                        +------------- changes you ask for ------------------+                            |
          ^------------------------------ what worked shapes the next plan -------------------------------+
```

| Agent | Type | Code |
|---|---|---|
| Research | Goal + model | `backend/app/agents/research.py` |
| Strategy | Goal + utility | `backend/app/agents/strategy.py` |
| Creation | Goal | `backend/app/agents/creation.py` |
| Optimisation | Goal + utility | `backend/app/agents/optimization.py`, `skills/` |
| Adaptation | Goal | `backend/app/agents/adaptation.py` |
| Quality assurance | Rules + goal | `backend/app/agents/quality.py` |
| Scheduling | Goal + rules | `backend/app/agents/scheduling.py` |
| Publishing | Rules, no AI | `backend/app/publishing/service.py` |
| Analytics | Learning | `backend/app/agents/analytics.py` |

The workflows are LangGraph graphs in `backend/app/graphs`. Their state is saved in PostgreSQL, so a post can
wait for approval for days and survive restarts.

## How approval is enforced

- An approval is tied to a fingerprint of the text and media. Any edit withdraws it and cancels the schedule.
- A PostgreSQL trigger refuses to mark a post approved, scheduled or published without a matching approval,
  even if the application code has a bug. See `backend/alembic/versions/0002_approval_guard.py`.
- Only `publishing/service.py` may call a platform, and it checks the approval again first.
- If it is unclear whether a post went out, it is never retried automatically. A person checks.
- A post more than 6 hours late, for example after an outage, goes back to a person instead of out.

| Role | Can |
|---|---|
| Viewer | Look |
| Editor | Create campaigns, edit posts and the brand |
| Approver | Also approve, reject, schedule and publish |
| Owner | Also manage people and brands |

## Google sign-in

Create an OAuth client in Google Cloud with the redirect URI `<PUBLIC_URL>/api/auth/google/callback`, then set
`GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. Set `OWNER_EMAIL` to your address **before the first start** so
you own CodeDock.

## Before you put this online

- Set `ENV=production`. This turns off the password-free development sign-in and requires a strong `SECRET_KEY`.
- Serve it over HTTPS and set `PUBLIC_URL`. Use new database and storage passwords; the ones in
  `docker-compose.yml` are for local use only.
- Run exactly one `beat` process.

## Connect a real platform

1. Write an adapter that implements `backend/app/platforms/base.py`. Raise `PublishRejected` only when the
   platform certainly did not post.
2. Register it in `backend/app/platforms/registry.py` and set `adapter` on the brand's row in
   `platform_connections`.
3. Store access tokens encrypted. This version stores none.

Once real results exist for a brand, simulated numbers are ignored.

## Develop

You need Python 3.12+ with [uv](https://docs.astral.sh/uv/), Node 22, PostgreSQL 16 and Redis. The defaults
expect user, password and database `smm` on localhost, plus a `smm_test` database for tests.

```bash
cd backend && uv sync && uv run python -m app.migrate && uv run python -m app.seed
```

Run each of these in its own terminal:

```bash
cd backend && uv run uvicorn app.main:app --reload
```

```bash
cd backend && uv run celery -A app.workers.celery_app:celery worker --beat -l info
```

```bash
cd frontend && npm install && npm run dev
```

`make test` runs the backend tests and **wipes `smm_test`**. `make lint` checks both sides. `make e2e` runs the
browser test against a running stack with demo AI.
