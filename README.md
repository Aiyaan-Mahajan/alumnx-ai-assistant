# Alumnx AI Labs Assistant

A WhatsApp-style web assistant for Alumnx AI Labs. It answers questions from the Knowledge Base, reads a resume and
recommends jobs from the Alumnx Jobs portal, and shows usage, cost and sentiment on a dashboard.

![Architecture](docs/architecture.png)

## Run it

Needs Python 3.13.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env    # then fill it in
uvicorn app.main:app --reload
```

Chat: http://localhost:8000. Dashboard: http://localhost:8000/dashboard (uses `ADMIN_PASSWORD`).

| Command | What it does |
|---|---|
| `pytest` | Tests with fake AI and fake jobs. No keys needed |
| `python -m tests.dev_server` | The interface with fake AI. Dashboard password: `dev` |
| `python -m scripts.check_jobs` | Checks your jobs link and shows what the portal returns |
| `python -m evals.run` | Asks the real agent 30 questions and scores it |
| `python scripts/build_kb.py` | Refreshes the Knowledge Base from the Google Doc |

## Deploy

`render.yaml` and the `Dockerfile` run it on Render. Create a Postgres database (Neon's free plan works), then set
`DATABASE_URL`, `GEMINI_API_KEY`, `ALUMNX_MCP_URL` and `ADMIN_PASSWORD` in the Render settings.

## How a message is answered

1. **Understand** (small model): question type, search queries, tools to use, lasting facts to remember.
2. **Use tools**: Knowledge Base search, resume analysis, or job search over MCP.
3. **Reply** (larger model): only from the sections found. If the answer is not there, it says so, and the question
   appears on the dashboard as a gap in the Knowledge Base.
4. **Log** every model call with its stage, tokens and cost.

## Decisions and why

| Decision | Why | Trade-off |
|---|---|---|
| Plan first, then run tools in code, instead of a free-running agent loop | Predictable cost and behaviour, and each step can be tested | Less flexible for unusual multi-step requests |
| Search the Knowledge Base instead of sending all of it | Fewer tokens per question, and the source can be shown | Search can miss, so keyword and meaning search are combined |
| Split by the document's own headings, with tables kept as rows | A fee stays attached to its plan | Tied to this document's layout |
| No vector database | 45 sections fit in memory | Needs changing at thousands of sections |
| Model scores each job, code applies weights and cut-offs | Weak matches are dropped, and ranking rules are visible in `app/jobs.py` | One extra model call per search |
| Two model sizes | The small one routes and extracts, the larger one writes and judges | Two prices to track |
| Cookie identity, no sign-up | Anyone can try it at once and return to their chats | Chats do not follow you to another device |
| Plain HTML and JavaScript | One small app to deploy, no build step | Would move to a framework if the interface grew |

Job score: skills 45%, experience 25%, role 20%, location 10%. Jobs under 50, or clearly at the wrong level, are dropped.

## Safety

- Keys and the MCP link stay in environment variables on the server and are kept out of logs.
- `post_job` cannot be called: only the two search tools are on the allow-list, and a test checks it.
- Resume files are read in memory and never stored. Emails, phone numbers, links and recognised address lines are removed
  before the text goes to Gemini or the portal. **The person's name is not removed.** The extracted profile is stored until
  the user presses "Delete my data".
- Job links come straight from the portal, and links in answers must exist in the Knowledge Base.
- Limits: messages per minute, file size, and a daily spending cap (`DAILY_COST_LIMIT_USD`, default $2).

## Known limits

- Costs are estimates from the prices in `app/config.py`. Embedding tokens are estimated from text length.
- Scanned resumes and old `.doc` files are not supported.
- Run a single server process: the rate limiter is in memory.
