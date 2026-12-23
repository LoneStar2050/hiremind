# HireMind — AI Job Matching Assistant

A LangGraph agent that searches live jobs, parses resumes, finds skill gaps, explains fit with cited sources,
and tracks applications. FastAPI + PostgreSQL/pgvector + Redis + Celery + LightGBM, deployed on AWS.

This README is the complete **step-by-step guide to running and building it in VS Code**, from an empty laptop
to a live URL.

---

## 0. Before you start (read this)

- **Understand every file.** This repo is a working starting point, not a shortcut. Section 9 maps every
  feature to the code behind it.


---

## 1. Install the tools (one time)

| Tool | Why | Get it |
|---|---|---|
| **Python 3.11** | the backend language | python.org → tick *"Add python.exe to PATH"* on Windows |
| **Git** | version control | git-scm.com |
| **Docker Desktop** | runs Postgres + Redis (and later the whole app) | docker.com/products/docker-desktop |
| **VS Code** | editor | code.visualstudio.com |

**Windows users:** Docker Desktop needs WSL 2. If the installer asks, let it enable WSL. If you hit odd
issues with Celery later, you can also run this whole project inside WSL (Ubuntu) and open it with VS Code's
*WSL* extension. Everything below works in both.

Check in a terminal:
```bash
python --version      # 3.11.x  (on Mac/Linux it may be python3)
git --version
docker --version
```

---

## 2. Open the project in VS Code

1. Unzip `hiremind.zip` somewhere simple, e.g. `C:\projects\hiremind` or `~/projects/hiremind`.
2. VS Code → **File → Open Folder…** → choose the `hiremind` folder.
3. A pop-up offers the **recommended extensions** (Python, Pylance, Ruff, Docker, REST Client, GitHub Actions) — click **Install All**.
   (If you miss it: Extensions panel → type `@recommended`.)
4. Open the built-in terminal: **View → Terminal** (or <kbd>Ctrl</kbd>+<kbd>`</kbd>).

### Create a virtual environment
```bash
python -m venv .venv
```
Activate it:
- Windows (PowerShell): `.venv\Scripts\Activate.ps1`
  (if blocked: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, then retry)
- Mac/Linux: `source .venv/bin/activate`

You should see `(.venv)` at the start of the prompt. Then press <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>P</kbd> →
**Python: Select Interpreter** → pick the one inside `.venv`.

### Install the Python packages
```bash
pip install --upgrade pip
pip install torch --index-url https://download.pytorch.org/whl/cpu   # CPU-only, much smaller
pip install -r requirements-dev.txt
```
This takes 5–10 minutes the first time.

---

## 3. Add your API keys

```bash
# Windows
copy .env.example .env
# Mac/Linux
cp .env.example .env
```
Open `.env` in VS Code and fill in **at least one** key:
- `OPENAI_API_KEY` from platform.openai.com → API keys (needs a few dollars of credit), and/or
- `GOOGLE_API_KEY` from aistudio.google.com → *Get API key* (has a free tier).

With both, OpenAI is used first and Gemini automatically takes over if OpenAI fails — that's the
"fallback LLM provider". `.env` is in `.gitignore`; **never commit it**.

---

## 4. Start Postgres (with pgvector) and Redis

Make sure Docker Desktop is running, then:
```bash
docker compose up -d db redis
docker compose ps          # both should be "running" / "healthy"
```

Create the tables:
```bash
python -m scripts.init_db          # prints "Database ready."
```

---

### Run the full stack automatically

After configuring `.env`, run `docker compose up -d --build` instead of starting the processes in steps 5–7.
Open http://localhost:8000 once the API is healthy. The worker checks the index on startup and queues
a refresh if no active job has been seen in six hours. Initial indexing can take 10–20 minutes.
Follow progress with `docker compose logs -f worker`. Keep Docker running for six-hour refreshes
and nightly training at 03:30 IST. To stop the stack, run `docker compose down`.

## 5. Load real jobs into the index

```bash
python -m scripts.refresh_now
```
This reads public job feeds: the job boards of about 50 companies (listed in `app/workers/companies.py`, New Zealand
first, then Australia, India and Europe), plus Jobicy, Arbeitnow and Remotive. It then cleans the descriptions,
extracts skills, embeds each job with Sentence-Transformers, and stores them. The first run downloads the embedding
model (~130 MB) and can take 10-20 minutes; later runs only process new and changed jobs.
You'll see something like `{'new': 380, 'unchanged': 0, ...}`. Run it again and most jobs become
`unchanged`: that's the incremental indexing working.

> Want more companies? Add their board to `app/workers/companies.py`; no other code is needed.
> For a different kind of source, add a new function to `app/workers/scrapers.py` that returns `Posting` objects
> and add it to `SCRAPERS`. Use official APIs/feeds where possible, read each site's terms and robots.txt, and keep request
> rates low. Don't scrape sites that forbid it (LinkedIn, Naukri, etc. do).

---

## 6. Run the API and try it

**Option A — debugger (recommended):** open the **Run and Debug** panel (<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>D</kbd>)
→ pick **HireMind API (FastAPI)** → press ▶. You can now click left of any line number to set breakpoints.

**Option B — terminal:**
```bash
uvicorn app.main:app --reload
```

Then open:
- **http://localhost:8000** — the web app: create an account (set `INVITE_CODE` in `.env` first), upload your resume PDF, search, click
  *Why am I a fit?*, chat with the assistant.
- **http://localhost:8000/docs** — interactive API docs (Swagger) to test every endpoint.
- `requests.http` — with the REST Client extension, click *Send Request* above each request.

Try asking the assistant:
- "Find me remote LLM engineering internships"
- "Software engineer jobs in London with visa sponsorship" (works in the search box too; read from the wording of
  each post by `app/visa.py`, and most posts don't say, so confirm with the employer)
- "Fresher jobs in New Zealand" (titles that say junior, graduate or entry level come first)
- "What skills am I missing for job #12?"
- "Why am I a good fit for #12?"
- "I applied to #12, track it" → then start a new chat and ask "what have I applied to?" (long-term memory)

---

## 7. Run the background workers (scheduled re-indexing + ranker training)

Open two more terminals (the **+** in the terminal panel), activate `.venv` in each, then:

```bash
# terminal 2 - the worker that executes tasks
celery -A app.workers.celery_app worker -l info --pool=solo     # --pool=solo is needed on Windows

# terminal 3 - the scheduler (refresh every 6 h, retrain ranker nightly at 03:30)
celery -A app.workers.celery_app beat -l info
```
Or use the **Celery worker** / **Celery beat** entries in the Run and Debug panel.

---

## 8. Run the tests

```bash
pytest -q
```
Or use the **Testing** panel (beaker icon) in VS Code. API tests need `db` and `redis` running.

---

## 9. How each feature maps to the code

| Feature | Where it lives | Key concepts |
|---|---|---|
| LangGraph agent with tools (search, parse, skill gaps, applications) | `app/agent/graph.py`, `app/agent/tools.py` | The agent ⇄ tools loop, `tools_condition`, why `user_id` comes from config and never from the LLM |
| Keeps current chat in memory | `AsyncPostgresSaver` in `app/main.py` + `thread_id` | Checkpointers, threads, `trim_messages` |
| Saves skills, preferences, past applications in Postgres | `UserProfile`, `Application` in `app/models.py`; `profile_memory_text` in `app/services.py` | Short-term vs long-term memory |
| Few-shot prompts + Pydantic/JSON Schema outputs with retries | `app/extraction.py`, `app/schemas.py` | `with_structured_output`, what happens on invalid JSON |
| Hybrid search (pgvector + Postgres full-text search) | `app/search/hybrid.py` | HNSW index, cosine distance, full-text search, Reciprocal Rank Fusion |
| Cross-encoder + LightGBM re-ranking trained on clicks/applies | `app/search/rerank.py`, `app/search/ltr.py` | Bi-encoder vs cross-encoder; LambdaRank; impressions → labels; position bias |
| Celery scrapers, incremental updates, no full re-index | `app/workers/` | Content hashing, stale/expired jobs, why NullPool in workers |
| RAG "Why am I a good fit?" with sources | `app/rag.py` | Chunking, retrieval from two documents, citation tags |
| Recall@K, MRR, nDCG, RAGAS, LLM-as-judge | `eval/` | What each metric measures and what you changed because of it |
| Async FastAPI, Docker Compose, EC2, S3, GitHub Actions | `app/main.py`, `Dockerfile`, `docker-compose.yml`, `.github/workflows/ci.yml` | Steps 12–14 below |
| Redis caching, rate limits, fallback LLM, logs, health checks, uptime monitoring | `app/cache.py`, `slowapi` in `main.py`, `app/llm.py`, `/health`, step 15 | — |

### A note on BM25
Postgres' built-in `ts_rank_cd` is a keyword ranker *similar to* BM25 but not BM25. To use real BM25, switch
the `db` image to ParadeDB (`paradedb/paradedb`), which includes `pg_search` and pgvector, create a BM25 index
on `jobs`, and replace the keyword query in `hybrid.py` with `pg_search`'s BM25 operator/score (see ParadeDB's
docs for the current syntax).

---

## 10. Build the evaluation set and measure

### Search
1. Write 30–50 **real** queries students would type (ask friends what they search for).
2. For each one, see the candidates:
   ```bash
   python -m eval.run_search_eval label "python backend intern bangalore"
   ```
3. Judge relevance yourself (2 = great match, 1 = okay) and add a line to `eval/search_queries.jsonl`
   (delete the EXAMPLE line):
   ```json
   {"query": "python backend intern bangalore", "user_id": null, "grades": {"412": 2, "97": 1, "230": 1}}
   ```
4. Run:
   ```bash
   python -m eval.run_search_eval run
   ```
   You get Recall@10, MRR and nDCG@10 for **hybrid only** vs **hybrid + re-ranking**.

### Answers (RAG)
1. Create 2–3 test users with real resumes (yours + friends' with permission), note their `user_id`.
2. Fill `eval/rag_questions.jsonl` with ~20 `(user_id, job_id, question)` rows.
3. `pip install -r requirements-eval.txt` then `python -m eval.run_rag_eval`.

### Then iterate
Change one thing at a time and re-run: `RAG_CHUNK_SIZE` (400 / 600 / 1000), the prompt in `app/rag.py`,
the cross-encoder model, the weights in `heuristic_score`. Keep a small table of results in a
`RESULTS.md`.

---

## 11. Train the LightGBM ranker

Every search logs which jobs were shown (with their features); clicks and "applied" are logged too.
Once there are at least 30 searches with a click:
```bash
python -m scripts.train_ranker
```
It saves `models/ranker.txt`, and the API picks it up automatically. Until then a hand-tuned formula is used.
Celery beat also retrains nightly. Compare `run_search_eval` before and after training.

---

## 12. Put it on GitHub

```bash
git init
git add .
git commit -m "HireMind: initial version"
```
On github.com create an **empty** repo named `hiremind` (no README), then:
```bash
git branch -M main
git remote add origin https://github.com/LoneStar2050/hiremind.git
git push -u origin main
```
Double-check on GitHub that `.env` is **not** there.

---

## 13. Deploy to AWS

### 13.1 S3 bucket for resumes
AWS Console → S3 → **Create bucket** (e.g. `hiremind-resumes-<yourname>`, region `ap-south-1` Mumbai),
keep **Block all public access ON**.

### 13.2 IAM role so the server can write to S3 without keys
IAM → Roles → Create role → *AWS service: EC2* → create an inline policy:
```json
{ "Version": "2012-10-17",
  "Statement": [{ "Effect": "Allow", "Action": ["s3:PutObject", "s3:GetObject"],
                  "Resource": "arn:aws:s3:::hiremind-resumes-<yourname>/*" }] }
```
Name it `hiremind-ec2-role`.

### 13.3 Launch the EC2 instance
EC2 → Launch instance:
- AMI: **Ubuntu 24.04**; type: **t3.medium**; storage: **30 GB**
- Key pair: create one, download the `.pem`
- Security group: allow **SSH 22 from My IP**, **HTTP 80** and **HTTPS 443 from anywhere**
  (and temporarily **8000** to test, with `API_BIND=0.0.0.0` in `.env`)
- Advanced → IAM instance profile: `hiremind-ec2-role`

### 13.4 Set up the server
```bash
ssh -i hiremind.pem ubuntu@<EC2-PUBLIC-IP>
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker ubuntu && exit        # log out and back in
ssh -i hiremind.pem ubuntu@<EC2-PUBLIC-IP>
git clone https://github.com/LoneStar2050/hiremind.git && cd hiremind
cp .env.example .env && nano .env             # add keys, S3_BUCKET=hiremind-resumes-<yourname>
docker compose up -d --build                  # first build ~10 min
curl localhost:8000/health
```
Open `http://<EC2-PUBLIC-IP>:8000` in your browser.

### 13.5 Domain + HTTPS (recommended before sharing)
Point a domain (or a free subdomain) at the EC2 IP, then install **Caddy** on the server; a two-line
`Caddyfile` (`yourdomain.com` / `reverse_proxy localhost:8000`) gives you automatic HTTPS. Then close port 8000
in the security group and remove `API_BIND` from `.env`.

### 13.6 Accounts and limits before you share it
People sign up with an email, a password and the invite code, and can only open their own account. Set these in `.env`,
then run `docker compose up -d`:

| Setting | What it does |
|---|---|
| `INVITE_CODE` | Needed to sign up. Empty means nobody can. Change it to stop new sign-ups; existing accounts still work |
| `MAX_ACCOUNTS` | Most accounts that can exist (20) |
| `AI_BUDGET_USD` | Most each person can spend on AI, in total (0.50). Checked before every call in `app/budget.py` |
| `RATE_LIMIT`, `AI_RATE_LIMIT` | Requests per person |
| `TRUST_PROXY_IP` | `true` only behind a tunnel (Cloudflare or Tailscale), so sign-in limits see each visitor's real address |
| `API_BIND` | Port 8000 is only reachable from the same machine. `0.0.0.0` opens it to the network |

The most AI can cost you is `MAX_ACCOUNTS` × `AI_BUDGET_USD`. The app can't check that two accounts belong to two
different people, so set a spending limit with your AI provider too. If you change `PRIMARY_MODEL`, add its price to
`PRICES` in `app/budget.py`.

There are no password-reset emails. Look after accounts from the server instead:
```bash
docker compose exec api python -m scripts.accounts list                     # who has an account, and their AI spending
docker compose exec api python -m scripts.accounts set-password EMAIL       # also for accounts made before passwords
docker compose exec api python -m scripts.accounts reset-spending EMAIL
```

---

## 14. CI/CD with GitHub Actions

`.github/workflows/ci.yml` already: spins up Postgres + Redis, lints, runs pytest on every push/PR, and on
`main` SSHes into EC2 to `git pull && docker compose up -d --build`.

GitHub repo → **Settings → Secrets and variables → Actions** → add:
- `EC2_HOST` = your EC2 public IP (or domain)
- `EC2_USER` = `ubuntu`
- `EC2_SSH_KEY` = the full contents of your `.pem` file

Push a commit and watch the **Actions** tab. The SSH rule in step 13.3 allows only your IP; for Actions to
connect you can open port 22 to all with key-only auth (the default on Ubuntu), or use AWS Systems Manager.

---

## 15. Monitoring

- **Logs:** `docker compose logs -f api worker` (every request is logged with a request id and latency).
- **Uptime:** create a free monitor on UptimeRobot or Better Stack pointing at `https://yourdomain.com/health`
  (it returns 503 if Postgres or Redis is down) and get email alerts.
- **Backups:** `docker compose exec db pg_dump -U hiremind hiremind > backup.sql`, weekly, copied to S3.

---

## 16. Getting real users

Share it with classmates who are job hunting (placement WhatsApp groups, your department). Collect feedback
with a simple form, fix what confuses people, and track how many students used it.

---

## Suggested build order (≈4–5 weeks, learning as you go)

| Week | Goal | Done when |
|---|---|---|
| 1 | Steps 1–6: run locally, read `models.py`, `hybrid.py`, `extraction.py` | You can search jobs with your own resume |
| 2 | Agent + RAG: read `graph.py`, `tools.py`, `rag.py`; tweak prompts | Chat answers fit questions with citations |
| 3 | Eval set (step 10), iterate on chunking / re-ranker, write `RESULTS.md` | You have before/after numbers |
| 4 | Deploy (13–15), auth (13.6) | Public HTTPS URL, CI green |
| 5 | Real users (16), train ranker (11) | Students using it; ranker trained on their clicks |

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `ModuleNotFoundError: app` | Run commands from the project root folder, with `.venv` activated |
| `connection refused` on 5432 / 6379 | `docker compose up -d db redis`; is Docker Desktop running? |
| `type "vector" does not exist` | You're on a plain Postgres; use the `pgvector/pgvector` image and re-run `init_db` |
| Celery does nothing on Windows | Add `--pool=solo` to the worker command |
| `Set OPENAI_API_KEY or GOOGLE_API_KEY` | Fill `.env`, then restart uvicorn |
| EC2 container keeps restarting | `docker compose logs api` — usually out of memory: use t3.medium or larger |
| Scanned resume PDF rejected | It has no text layer; export the resume from Word/LaTeX as a normal PDF |
