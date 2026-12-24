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
3. When you start a campaign, add **links and notes**. The Research Agent reads only those, so posts can cite them.
   Without any, posts are based on the brand profile alone.

Two extras are off until you set them in `.env`:

| Setting | What it turns on | Cost |
|---|---|---|
| `TAVILY_API_KEY` | **Find links** suggests pages for a campaign, and you choose which to use. Create a key at [tavily.com](https://www.tavily.com) | Check Tavily's current plans |
| `GEMINI_IMAGE_MODEL=gemini-nano-banana-3` | **Create image** in the post editor, up to `MAX_IMAGES_PER_DAY` (20) for each brand | [About $0.034 per image](https://aistudio.google.com/docs/pricing). Needs billing; there is no free plan |

Only short search words go to Tavily. Your goal as written, notes, brand profile and brand name do not.

Before the first real run, check your key. This lists the models it can use, and tests structured output and
reading a link:

```bash
docker compose run --rm api python -m app.llm.gemini
```

To test one of your own links, add it at the end. If the page cannot be read, the check says why:

```bash
docker compose run --rm api python -m app.llm.gemini "https://example.com/your-article"
```

The check also makes one Tavily search if you set that key. To test image creation too, add `--image`. Google charges for
that one image.

### One model for each agent

| Agent | Setting in `.env` | Default |
|---|---|---|
| Supervisor | `SUPERVISOR_MODEL` | `gemini:gemini-3.8-flash` |
| Researcher | `RESEARCHER_MODEL` | `gemini:gemini-3.8-flash` |
| Strategist | `STRATEGIST_MODEL` | `gemini:gemini-3.8-flash` |
| Content Creator | `CREATOR_MODEL` | `groq:openai/gpt-oss-120b` |
| SEO Specialist | `SEO_MODEL` | `gemini:gemini-3.5-flash-lite` |
| Platform Adapter | `ADAPTER_MODEL` | `groq:openai/gpt-oss-20b` |
| Reviewer | `REVIEWER_MODEL` | `openrouter:openrouter/free` |

Add `GROQ_API_KEY` and `OPENROUTER_API_KEY` to `.env`. Without them, Gemini does that work. The supervisor's model does
small jobs, such as style rules and alt text. The order of the steps is fixed, so no model decides it. Reading links and
images always uses Gemini. This asks each model one tiny question:

```bash
docker compose run --rm api python -m app.llm.roster
```

Free plans allow few requests, and the campaign page shows about how many a campaign needs. If a model is busy or used up,
`GEMINI_MODEL`, `GEMINI_FAST_MODEL` and `GROQ_STANDIN_MODEL` stand in. If all fail, **Try again** continues with the work that
is already done. Image creation never switches models.

OpenRouter's free models may keep what they are sent or learn from it. The Reviewer sends them the brand profile, the draft
posts and the research. To avoid that, set `REVIEWER_MODEL=gemini:gemini-3.8-flash`.

On Gemini's free plan, Google may use what you send to improve its products, and people may read it. Turn on billing for
the Google Cloud project before you add client material.

The app does not use Google Search. [Google's terms](https://aistudio.google.com/docs/terms) do not allow its results to be
rewritten, analysed, shared with a team or kept, so do not add that tool back.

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

## SEO, AEO and GEO scores

The scores in Review come from fixed rules in `backend/app/agents/visibility.py`, not from Gemini. The same text always gets
the same score, and it updates when you edit. Missed rules are given to the agents to work on. A score shows how much of the
checklist a post meets. It does not predict rankings.

## Style rules

When you edit a post and approve it, the app can compare your version with what the agent wrote. On the Brand page, click
**Suggest rules from my edits**. The agents follow a rule only after you accept it. Posts written before this feature
existed can't be compared.

## Website audit

The Website page opens up to 10 public pages of an address you enter and compares them with a fixed checklist
(`backend/app/website/audit.py`). It uses no Gemini requests, follows robots.txt and never opens private addresses, so it
can't check a site that runs on your own computer. It does not run JavaScript, measure speed or show rankings.

## Before you put this online

To run it on a server that only you can reach, follow `docs/oracle-server.md` instead. For more people:

- Set `ENV=production`. This turns off the password-free development sign-in and requires a strong `SECRET_KEY`.
- Serve it over HTTPS and set `PUBLIC_URL`. Use new database and storage passwords; the ones in
  `docker-compose.yml` are for local use only.
- Run exactly one `beat` process.

## Post to LinkedIn for real

LinkedIn posts stay simulated until an owner connects a Page.

1. Get access to LinkedIn's **Community Management API** for a new developer app. `docs/linkedin-plan.md` lists what
   LinkedIn asks for.
2. In that app, add the redirect URL `<PUBLIC_URL>/api/linkedin/callback`.
3. Set up Google sign-in. The server refuses to start with LinkedIn and without it, because development sign-in has
   no password.
4. Create an encryption key and put it in `.env` as `TOKEN_ENCRYPTION_KEY`, with `LINKEDIN_CLIENT_ID` and
   `LINKEDIN_CLIENT_SECRET`. Set `PRIVACY_POLICY_URL` to your published privacy policy; the server needs it to turn
   LinkedIn on. Keep a copy: if the key is lost, every Page must be connected again.

   ```bash
   make token-key
   ```

5. Restart, open **Brand**, choose **Connect LinkedIn** and pick the Page.

Good to know:

- Connecting, changing or disconnecting a Page sends approved and scheduled LinkedIn posts back to review. An approval
  is only valid for the account it was given for, and the database enforces this.
- Text posts and JPEG or PNG images work. Video and GIF do not yet, and cannot be approved for LinkedIn.
- Access ends after about 60 days. It renews itself if LinkedIn enables that for your app; otherwise the app warns
  you 14 days before and an owner reconnects.
- If LinkedIn does not answer clearly, the post is marked **Check platform** and is never sent again by itself.
- An owner agrees to how LinkedIn data is used before connecting, and that is recorded. If you change that wording,
  change `CONSENT_VERSION` in both places it appears.
- Owners can delete LinkedIn data, or a whole client, on the Brand page. Anyone can delete their own account there.
  Database backups, and older file versions if your storage keeps them, are yours to expire.
- Results from LinkedIn are kept for one year and are not sent to Gemini. Insights use plain rules.

## Add another platform

1. Write an adapter that implements `backend/app/platforms/base.py`. Raise `PublishRejected` only when the
   platform certainly did not post.
2. Register it in `backend/app/platforms/registry.py`.
3. Connect accounts through `change_account` in `backend/app/connections.py`, which withdraws old approvals and
   takes encrypted tokens.

The agents learn only from real results. Simulated numbers are shown until a brand has real ones, but they never change
topic scores or suggested times.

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
browser test against a running stack with demo AI. The LinkedIn browser test is skipped unless
`FAKE_LINKEDIN` is set. To run it, start `uv run uvicorn tests.fake_linkedin:app --port 9100` in `backend`, then start
the API and the worker with these, plus a `TOKEN_ENCRYPTION_KEY`:

```bash
export ENV=test LLM_MODE=fake LINKEDIN_CLIENT_ID=app-id LINKEDIN_CLIENT_SECRET=app-secret LINKEDIN_API_URL=http://localhost:9100 LINKEDIN_AUTH_URL=http://localhost:9100/oauth/v2
```

```bash
cd frontend && FAKE_LINKEDIN=http://localhost:9100 npm run e2e
```
