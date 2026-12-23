# HireMind

HireMind ranks job openings against your resume and shows the evidence behind each match. You can compare requirements with your experience, tailor resume bullets for a role, and track applications from one dashboard.

**[Quick start](#quick-start) · [How matching works](#how-matching-works) · [Local development](#local-development) · [Evaluation](#evaluation) · [Troubleshooting](#troubleshooting)**

## What you can do

- **Search in plain English.** Try “Python backend internships in Bengaluru” or “Remote machine learning roles for new graduates.”
- **Inspect a match.** See which skills overlap, what’s missing, and which passages from the job description and your resume support the fit assessment.
- **Edit your resume with AI.** Upload a PDF, select **Edit resume with AI**, and describe your goal. Review the draft beside the original, then download text or use **Print / Save PDF**. The editor reviews the first 11,400 characters and keeps the remaining text. The exported draft uses a new layout and leaves your original PDF unchanged.
- **Tailor your resume.** Review suggested changes alongside your original wording before using them.
- **Track applications.** Save interesting roles and update their status as you move through interviews and offers.

> **Apply** opens the employer’s listing and marks a new or saved role as applied in HireMind. You still need to submit the application on the employer’s site.

## Quick start

Use Docker Desktop or Docker Engine with Compose. Run these commands from the repository root. For a fresh checkout of the version with automatic startup indexing, run the following first.

```bash
git clone https://github.com/LoneStar2050/hiremind.git
cd hiremind
```

### 1. Configure your environment

If you already have a `.env` file, keep it. For a new installation, run the following in a macOS or Linux shell.

```bash
cp -n .env.example .env
```

On Windows, use `Copy-Item .env.example .env` in PowerShell if the file is missing.

Edit `.env` before starting the app.

| Setting | What to enter |
| --- | --- |
| `INVITE_CODE` | A private code for account creation. An empty value disables sign-ups. |
| `OPENAI_API_KEY` or `GOOGLE_API_KEY` | At least one provider key for resume parsing, chat and AI feedback. With both configured, HireMind tries OpenAI first and uses Gemini as a fallback. |
| `S3_BUCKET` | Leave empty to store uploaded PDFs in `./uploads`. Set a bucket and `AWS_REGION` to use S3. |
| `MAX_ACCOUNTS` and `AI_BUDGET_USD` | Account limit and cumulative AI spending allowance per user. |

Keep `.env` private. HireMind stores uploaded resumes and sends relevant text to the configured AI provider for processing. Use a sample resume when testing with unfamiliar data.

### 2. Start the stack

```bash
docker compose up -d --build
docker compose ps
```

The first build downloads Python dependencies. On startup, the API initializes PostgreSQL and loads the search models in the background. Once the API is healthy, the worker checks the index and starts a refresh if no active listing has been seen in the last six hours.

Open [HireMind](http://localhost:8000), select **New here? Create an account**, and enter your invite code. Upload a text-based PDF and try a search. The first indexing run can continue after the sign-in page becomes available.

### 3. Verify the installation

```bash
curl -fsS http://localhost:8000/health
docker compose logs --tail=50 worker
```

A healthy response looks like `{"status":"ok","db":"ok","redis":"ok"}`. This checks database and Redis connectivity. The worker logs show whether indexing finished, skipped a current index, or encountered a feed error.

The [interactive API docs](http://localhost:8000/docs) list the available endpoints. Run `docker compose down` to stop the stack while retaining the named volumes.

## How matching works

```mermaid
flowchart LR
    A[Job boards] --> B[Celery worker]
    B --> C[(PostgreSQL + pgvector)]
    D[Resume and query] --> E[FastAPI]
    E --> F[Keyword and vector search]
    C --> F
    F --> G[Cross-encoder and ranking]
    G --> H[Ranked jobs]
    E --> I[LangGraph assistant]
    I --> J[Fit explanations and resume edits]
```

1. **Index jobs.** The worker reads Ashby, Greenhouse, SmartRecruiters, Lever, Workable, Jobicy, Arbeitnow and Remotive. It embeds new or changed listings and updates the last-seen time for unchanged ones. A PostgreSQL advisory lock prevents overlapping refreshes.
2. **Retrieve candidates.** PostgreSQL full-text search finds keyword matches. pgvector finds descriptions with similar meaning. Reciprocal rank fusion combines both result lists.
3. **Rank the shortlist.** A cross-encoder scores query and job pairs. HireMind uses a weighted scoring formula until a trained LightGBM ranker is available.
4. **Explain the result.** The assistant retrieves passages from the resume and job description for cited answers. Review the cited text before relying on a recommendation.

### School matching

Where a Greenhouse application form publishes a school list, HireMind can compare it with your school and its alternate names. A match can improve a job’s rank. A required list without a match can lower it. A missing school alone does not establish eligibility. See [school matching](app/schools.py) and [form collection](app/workers/forms.py).

## Background jobs

Keep the worker and Celery Beat running for scheduled updates. Times use **Asia/Kolkata (IST)**.

| When | Task |
| --- | --- |
| Worker startup | Populate an empty index or refresh stale listings. |
| 00:00, 06:00, 12:00 and 18:00 | Refresh feeds and expire old listings. |
| 03:30 daily | Attempt ranker training. Training skips runs with fewer than 30 searches with positive feedback. |

To inspect the scheduler or run a task immediately, use the corresponding command.

```bash
docker compose logs --tail=50 beat
docker compose exec worker python -m scripts.refresh_now
docker compose exec worker python -m scripts.train_ranker
```

The worker writes the trained model to `models/ranker.txt`. The API reads it from the shared models directory. To change the employer list, edit [companies.py](app/workers/companies.py). `INTERNSHIPS_ONLY` restricts selected large boards to internships.

## Local development

Use this setup to edit Python code with live reload. Stop the full Compose stack first if it is already running, so the API and scheduler do not run twice.

With Python 3.11 and the same `.env` configuration as above, run the following in Bash or Zsh.

```bash
docker compose up -d db redis
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
export DATABASE_URL=postgresql+asyncpg://hiremind:hiremind@localhost:5433/hiremind
python -m scripts.init_db
python -m scripts.refresh_now
uvicorn app.main:app --reload
```

**Port mapping matters.** Compose publishes PostgreSQL on host port `5433`. The sample environment uses `5432`. Set the host URL above in your local `.env` or export it in each development terminal. Compose supplies its own internal URL using `db:5432`.

For scheduled refreshes during development, start each process in a separate terminal with the virtual environment active and the same database URL.

```bash
celery -A app.workers.celery_app worker -l info --concurrency 2
celery -A app.workers.celery_app beat -l info
```

### Tests

```bash
python -m pytest -q --ignore=tests/test_api.py
ruff check app eval scripts tests --select E,F --ignore E501
```

For the full suite, point `DATABASE_URL` and `REDIS_URL` at isolated test services, run `python -m scripts.init_db`, then run `python -m pytest -q`. API tests create accounts and data. The [CI workflow](.github/workflows/ci.yml) provisions fresh PostgreSQL and Redis services.

## Evaluation

**Search quality.** With a populated development database, inspect candidate jobs for a query.

```bash
python -m eval.run_search_eval label "python backend intern bangalore"
```

Replace the example in [search_queries.jsonl](eval/search_queries.jsonl) with judgments using IDs from your own index. Grade strong matches as 2 and partial matches as 1.

```json
{"query":"python backend intern bangalore","user_id":null,"grades":{"412":2,"97":1}}
```

Run `python -m eval.run_search_eval run` to compare hybrid retrieval with and without reranking using Recall@10, MRR and nDCG@10.

**Answer quality.** Add test user IDs, job IDs and questions to [rag_questions.jsonl](eval/rag_questions.jsonl). Run `python -m eval.run_rag_eval` to assess faithfulness, relevance and citations. This uses the configured AI provider and can incur charges. Install `requirements-eval.txt` for optional RAGAS scoring.

## Operations

The API binds to `127.0.0.1:8000` by default. For a shared deployment, place an HTTPS reverse proxy in front of it and keep PostgreSQL and Redis private. Set `TRUST_PROXY_IP=true` only when a trusted proxy controls the forwarded client address.

The optional EC2 deployment runs after tests pass on a push to `main` when the GitHub Actions variable `DEPLOY_ENABLED` is `true`. Configure `EC2_HOST`, `EC2_USER` and `EC2_SSH_KEY` as repository secrets. The workflow expects Docker Compose and a configured checkout at `~/hiremind` on the server.

To inspect accounts, run `docker compose exec api python -m scripts.accounts list`. The same script supports `set-password EMAIL` and `reset-spending EMAIL`.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| The page is unavailable | Run `docker compose ps` and `docker compose logs --tail=80 api`. Model downloads can delay the first startup. |
| Sign-up is disabled | Set `INVITE_CODE` in `.env`, then run `docker compose up -d` to apply the change. |
| Search returns no jobs | Check `docker compose logs -f worker` for indexing progress or source errors. Try a broader query after the first refresh. |
| Local Python cannot connect to PostgreSQL | Check that the database is healthy and the host URL uses port `5433`. |
| Resume parsing fails | Use a PDF with selectable text and check the configured provider key and remaining AI allowance. |
| Scheduled updates stop | Check both `worker` and `beat` in `docker compose ps`. Local schedules pause while the machine sleeps. |
