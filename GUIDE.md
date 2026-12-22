# Building "DocChat": a RAG app, step by step

This guide walks through every piece of this repository in the order you would build it, and
explains **why** each piece exists. Work through it top to bottom: each step ends with
something you can run and check.

**Stack:** FastAPI + PostgreSQL with pgvector + FastEmbed + Claude API · Next.js + Tailwind ·
Docker Compose · GitHub Actions CI/CD · free hosting on Netlify + Render + Neon

---

## 0. The big picture

### What RAG is

LLMs only know their training data. **Retrieval-Augmented Generation (RAG)** gives the model
*your* data at question time:

1. **Ingest (once per document):** extract text → split into chunks → turn each chunk into an
   embedding (a vector of numbers that captures its meaning) → store the vectors where they can
   be searched (here: Postgres, with the pgvector extension).
2. **Query (every question):** embed the question → find the chunks with the closest vectors
   → paste those chunks into the prompt → the LLM answers using them and cites them.

You don't retrain or fine-tune anything. The model reads the relevant pages on the spot, like
an open-book exam.

### Architecture

```
                         ┌──────────────── docker compose ─────────────────────────────┐
 Browser ── :3000 ──▶ frontend (Next.js + Tailwind)                                     │
    │                                                                                    │
    └────── :8000 ──▶ backend (FastAPI) ──▶ PostgreSQL + pgvector                        │
                         │   │                users, documents, chats, messages,         │
                         │   │                chunks + their embeddings                   │
                         │   └── background thread: parse → chunk → embed → save chunks  │
                         └── stream ─────▶ Claude API (answers)                          │
                         └───────────────────────────────────────────────────────────────┘
```

Online, the same three pieces run on free hosting: the frontend on **Netlify**, the backend on
**Render**, the database on **Neon**.

| Component | Role | Why this choice |
|---|---|---|
| **FastAPI** | REST + streaming API | Async, typed, auto-generated docs at `/docs` |
| **PostgreSQL** | Everything: users, documents, status, chats, messages, chunks | One database to run, back up and host |
| **pgvector** | Vector search inside Postgres | No separate vector database; filter by user with plain SQL `WHERE`; offered by Neon, Render, Supabase, AWS… |
| **FastEmbed** (`bge-small-en-v1.5`) | Embeddings | Claude doesn't produce embeddings. This model runs locally on CPU: free, no second API key |
| **Background thread** | Processes uploads | Ingestion is slow (seconds to minutes). It must not block HTTP requests |
| **Claude** (`claude-haiku-5-5`) | Writes the grounded answer | Fast and very cheap, and good at answering from provided text |
| **Next.js + Tailwind** | UI | React framework; ships as static files (Netlify) or a small Node server (Docker) |

**Why a background thread and not a separate worker?** Parsing and embedding a 300-page PDF
takes far longer than a browser or proxy will wait on one HTTP request, so the API saves the
file, returns `202 Accepted` right away, and does the slow part in the background. A bigger
app would use a separate worker process with a queue such as Redis in between, so API and
workers scale separately. This app runs on one free 512 MB server with no free worker plan,
so a single background thread inside the API is the right trade-off. Question answering is
streamed straight from the API.

### Repository layout

```
rag-app/
├── backend/
│   ├── app/
│   │   ├── main.py            FastAPI app, CORS, routers
│   │   ├── config.py          settings from env vars
│   │   ├── db.py, models.py   SQLAlchemy engine + tables
│   │   ├── schemas.py         API request/response shapes
│   │   ├── auth.py            passwords, login sessions, current-user dependency
│   │   ├── ratelimit.py       limits on login attempts and sign-ups
│   │   ├── queue.py           background thread that processes uploads
│   │   ├── routers/           auth, admin, documents (upload/list/delete), chat (SSE chat)
│   │   └── services/          chunking, embeddings, vectorstore, llm, ingestion
│   ├── tests/                 pytest suite (fakes for AI pieces)
│   ├── Dockerfile, requirements*.txt, pyproject.toml
├── frontend/
│   ├── src/app/               page.tsx (main screen), login/, register/, admin/
│   ├── src/components/        DocumentPanel, ChatPanel, AuthForm, ServerWakeNotice
│   ├── src/lib/api.ts         typed API client + SSE parser
│   └── Dockerfile
├── docker-compose.yml         whole stack locally
├── docker-compose.prod.yml    production override for your own server (pre-built images)
├── netlify.toml               how Netlify builds the frontend
└── .github/workflows/         ci.yml, cd.yml
```

---

## 1. Prerequisites

Install:

- **Docker Desktop** (or Docker Engine + Compose v2)
- **Python 3.12+** and **Node.js 22+**, needed to run things outside Docker while developing
- **Git** and a **GitHub** account

Get a **Claude API key** at <https://platform.claude.com> → API Keys. Treat it like a password:
it only ever goes in `.env` (git-ignored) locally and in GitHub *Secrets* or your server's
`.env` in production. Never commit it.

---

## 2. Create the repo

```bash
mkdir rag-app
```

```bash
cd rag-app
```

```bash
git init -b main
```

Create `.gitignore` before writing anything else, so `.env`, `node_modules`, and `.venv` never
get committed (see the one in this repo).

---

## 3. Start the database (Postgres + pgvector)

Before writing app code, get the database running. Look at the `postgres` service in
`docker-compose.yml`:

- The image is **`pgvector/pgvector:pg17`**: official Postgres 17 with the pgvector extension
  already installed. The app turns it on with `CREATE EXTENSION IF NOT EXISTS vector`.
- A **named volume** (`pgdata`) keeps the data when the container is recreated.
- A **healthcheck** lets the backend wait until Postgres actually accepts connections
  (`depends_on: condition: service_healthy`), not just until the container starts.

```bash
docker compose up -d postgres
```

```bash
docker compose ps
```

It should show `running (healthy)`.

---

## 4. Backend foundation: settings, database, models

```bash
cd backend
```

```bash
python -m venv .venv && source .venv/bin/activate
```

```bash
pip install -r requirements-dev.txt
```

**`app/config.py` — settings.** `pydantic-settings` reads each field from an environment
variable of the same name (`DATABASE_URL`, `CORS_ORIGINS`, …), with defaults for local
development. It also converts the `postgresql://` URLs that Neon and Render hand out into the
form SQLAlchemy needs for psycopg 3. One `Settings` object, cached with `@lru_cache`, is the single place every
tunable lives: chunk size, top-k, model, effort, and the rest.

**`app/db.py` — engine and sessions.** `get_db()` is a FastAPI *dependency*: FastAPI calls it
per request, hands the session to your endpoint, and closes it afterwards. `init_db()` enables
pgvector and creates tables on startup. That's fine for a project like this. Once the schema starts changing on
real data, switch to **Alembic** migrations (see "Next steps").

**`app/models.py` — tables.** Everything lives in one Postgres database:

- `users` and `sessions` (logins; see section 10a).
- `documents` (owner, filename, path, `status`, `num_chunks`, `error`), `conversations`,
  `messages` (with the `sources` each answer used, as JSON).
- `chunks`: each piece of a document, with its page, its text, and its **embedding** in a
  `vector(384)` column.

`Document.status` is a small state machine the UI relies on:
`queued → processing → ready` (or `→ failed` with an `error` message).

**`app/schemas.py`** defines the JSON shapes the API returns. The frontend's
`src/lib/api.ts` types mirror them one-to-one.

---

## 5. RAG step 1: extract and chunk text (`services/chunking.py`)

1. **Extract.** `pypdf` pulls text from each PDF page. We keep the **page number** with
   the text so answers can cite "page 12". `.txt`/`.md` files are read directly.
2. **Chunk.** The recursive splitter tries the most natural boundary first: paragraphs
   (`\n\n`), then lines, then sentences (`. `), then words, and only hard-cuts as a last
   resort. Small pieces are then packed together up to `chunk_size` (1000 chars).
3. **Overlap.** Each chunk starts with the last `chunk_overlap` (200) characters of the
   previous one. Without that, an answer that straddles a boundary gets cut in half.

**Tuning intuition:** smaller chunks give more precise retrieval but less context per hit;
larger chunks give more context but fuzzier matches. 500–1500 characters with 10–20% overlap
is a sensible range. Experiment with `CHUNK_SIZE` / `TOP_K` on your own documents.

**Limitation:** scanned PDFs are images, so `pypdf` finds no text. Ingestion marks them
`failed` with a clear message. Adding OCR (e.g. Tesseract) is a good extension.

Run the chunking tests:

```bash
pytest tests/test_chunking.py -v
```

---

## 6. RAG step 2: embeddings (`services/embeddings.py`)

An **embedding model** maps text to a fixed-length vector (here 384 numbers) so that texts with
similar *meaning* get nearby vectors, even when they share no words. Example: "How much did
it cost?" lands near "budget of 2.5 million dollars".

- Claude doesn't offer an embeddings endpoint, so we use **FastEmbed** running
  `BAAI/bge-small-en-v1.5` locally via ONNX: small (~130 MB), fast on CPU, good quality.
- BGE models are trained with different prefixes for queries vs passages, which is why the
  code calls `query_embed` vs `passage_embed`.
- `Embedder` is a `Protocol` (an interface). To switch to a hosted model (Anthropic recommends
  **Voyage AI** for production), write one new class with the same two methods and nothing
  else changes. The tests use a fake implementation through the same interface.
- The Docker image downloads the model **while it's built**, so a server never downloads it
  at startup. That matters on free hosting, which wipes the disk on every restart.
- **Memory:** the model plus a batch being embedded is the biggest memory cost in the app.
  `EMBED_BATCH_SIZE=8` keeps the whole backend near 415 MB, inside Render's free 512 MB
  (32 would peak around 590 MB). Raise it on a bigger server for faster uploads.

> **Important:** documents and queries must be embedded with the **same** model. If you change
> `EMBEDDING_MODEL` (and `EMBEDDING_DIM`), start with an empty database and re-upload everything.

---

## 7. RAG step 3: the vector store (`services/vectorstore.py`)

pgvector adds a `vector` column type to Postgres and distance operators for it. Search is
plain SQL:

```sql
SELECT text, document_id, page, filename, embedding <=> :question AS distance
FROM chunks JOIN documents ON documents.id = chunks.document_id
WHERE chunks.document_id IN (:the_users_ready_documents)
ORDER BY embedding <=> :question
LIMIT 5;
```

- `<=>` is **cosine distance**, the standard for text embeddings. We report
  `score = 1 − distance`, where higher means more similar.
- An **HNSW index** (`vector_cosine_ops`) keeps the search fast as chunks pile up, instead of
  comparing the question with every chunk.
- **Filtering** is an ordinary `WHERE`. The chat endpoint passes only the asking user's ready
  documents, so nobody can retrieve someone else's chunks.
- **Citations** come from the `page` column and a join with `documents` for the filename.
- **Deletion:** deleting a document deletes its chunks (`ON DELETE CASCADE`, plus an explicit
  delete). Ingestion also deletes a document's old chunks before adding new ones, so
  re-processing never creates duplicates (it's *idempotent*).
- Why not a dedicated vector database (Chroma, Qdrant, Pinecone)? At this size Postgres does
  the job, and it's one less service to host, secure and back up. A dedicated one pays off
  with many millions of vectors or advanced features.

---

## 8. Background processing (`app/queue.py`)

**Upload flow (`routers/documents.py` → `POST /api/documents`):**

1. Validate the extension (`.pdf`, `.txt`, `.md`) and stream the file to disk in 1 MB pieces,
   rejecting anything over `MAX_UPLOAD_MB` (HTTP 413).
2. Save it as `<uuid>.pdf`. **Never use the client's filename as a path:** a name like
   `../../etc/passwd` is an attack.
3. Insert a `documents` row with `status="queued"` and the uploader as owner.
4. `queue.enqueue(ingest_document, doc_id)` hands the job to a background thread. **Only the
   id** is passed; the job loads everything else from Postgres.
5. Return **202 Accepted**.

**The job (`services/ingestion.py`):** mark `processing` → chunk → embed in batches → save the
chunks → mark `ready` with `num_chunks`. Any exception marks the document `failed` and stores
the message, which the UI then shows.

- Jobs run on **one** thread, one at a time, so memory stays flat on a small server.
- At startup, `resume_unfinished` queues again any document left `queued` or `processing` by a
  restart. If its file is gone (free hosts wipe their disk on restart), it fails with "Upload it
  again" instead of staying stuck forever.
- The API also loads the embedding model in the background as it starts, so it answers health
  checks at once but the first upload or question doesn't wait for the model.

**Scaling up:** with heavy traffic, move jobs to a separate worker process with a queue such
as Redis + RQ in between, so you can run several workers. The `JobQueue` protocol keeps that
change inside `queue.py`.

---

## 9. RAG step 4–5: retrieval + Claude (`services/llm.py`)

### Prompt design

The **system prompt** states the rules: answer from the sources, cite them as `[1]`, say so
plainly when the sources don't contain the answer, and don't fill gaps from general knowledge
unless asked. That last rule is what keeps a RAG app trustworthy: an honest "the documents
don't say" beats a confident guess.

The **user message** wraps each retrieved chunk in a tag with its number, file, and page:

```xml
<sources>
<source index="1" file="report.pdf" page="12">...chunk text...</source>
<source index="2" file="notes.md">...chunk text...</source>
</sources>

Question: What was the Q3 budget?
```

The tags let Claude tell apart *documents* from the *question*, and the index is what its
`[n]` citations refer to. The UI then shows source `[n]` with filename + page.

**Follow-up questions:** the last `HISTORY_TURNS` messages of the conversation are sent too, so
"and why?" makes sense. Retrieval still runs on the new question.

### The Claude call

```python
async with self._client.messages.stream(
    model="claude-haiku-5-5",
    max_tokens=16000,
    system=SYSTEM_PROMPT,
    messages=[*history, {"role": "user", "content": user_message}],
    output_config={"effort": "medium"},
) as stream:
    async for text in stream.text_stream:
        yield text
    final = await stream.get_final_message()
```

- **`AsyncAnthropic()`** reads `ANTHROPIC_API_KEY` from the environment, so the key never
  appears in code.
- **Streaming** sends tokens to the user as they're generated instead of after the whole answer.
- **`effort`** sets how much the model thinks before answering. Haiku 5.5 defaults to
  `medium`; we set it explicitly so you can tune it with `CLAUDE_EFFORT` (`low` is faster and
  cheaper, `high` is better for hard multi-document reasoning).
- We check `final.stop_reason` afterwards: `"refusal"` (a safety classifier declined the
  request) and `"max_tokens"` (ran out of room) are reported to the user instead of silently
  showing a cut-off answer.
- The SDK retries rate limits (429) and server errors automatically (2 retries by default).

**Cost:** you pay per token, and the retrieved chunks are most of the input. With `TOP_K=5`
and 1000-character chunks that's roughly 1,500 input tokens per question. Raising `TOP_K`
directly raises cost. Check current prices on Anthropic's pricing page.

---

## 10. The chat endpoint with Server-Sent Events (`routers/chat.py`)

`POST /api/chat` with `{question, conversation_id?, document_ids?}`:

1. Load or create the conversation and its recent history.
2. Find the documents to search (status `ready`, optionally only the selected ones).
3. **Retrieve:** embed the question and run the pgvector query for the top-k chunks. These calls block,
   so they run in a thread pool (`run_in_threadpool`) to keep the async server responsive.
4. Save the user message, then return a `StreamingResponse` of **SSE** events:

```
event: meta     data: {"conversation_id": "..."}
event: sources  data: [{"index":1,"filename":"report.pdf","page":12,...}]
event: token    data: {"text":"The budget"}      ← many of these
event: done     data: {"message_id": 42}
```

SSE is plain HTTP: one long response where each event is `event:` + `data:` lines ending in a
blank line. Sources go out **first** so the UI can show them while the answer streams. Once
the stream ends, the full answer is saved with its sources. The stream opens its own DB
session, because it outlives the request-scoped one.

### Run and try the backend

```bash
cp .env.example .env
```

Edit `.env` and set `ANTHROPIC_API_KEY`. Then start the API (uploads are processed by its
background thread, so there's nothing else to run):

```bash
uvicorn app.main:app --reload
```

Open <http://localhost:8000/docs> for interactive API docs. Every route except sign-up and
login needs a login token: in the docs page, call `POST /api/auth/register`, copy the
`token`, and click **Authorize**. With curl:

```bash
TOKEN=$(curl -s localhost:8000/api/auth/register -H 'content-type: application/json' -d '{"email":"me@example.com","password":"a-long-password"}' | python -c "import sys,json;print(json.load(sys.stdin)['token'])")
```

```bash
curl -F file=@some.pdf localhost:8000/api/documents -H "Authorization: Bearer $TOKEN"
```

```bash
curl -N localhost:8000/api/chat -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' -d '{"question":"Summarize the document"}'
```

(`-N` turns off curl's buffering so you see tokens arrive live.)

---

## 10a. Accounts, privacy and the admin page

**Sign-up and login (`app/auth.py`, `routers/auth.py`).** Passwords are hashed with **scrypt**
from Python's standard library: deliberately slow, with a random salt per password. Logging
in creates a random session token; the database stores only its SHA-256 hash, and the browser
sends the token as `Authorization: Bearer <token>`. Logging out deletes the session row.

**Privacy.** `get_current_user` is a dependency on every document and chat route, and every
query filters by `user_id`. Someone else's chat or document gets the same 404 as one that
doesn't exist, so ids can't be probed.

**Brute-force protection (`app/ratelimit.py`).** 5 failed logins per account and 20 per network
address per 15 minutes, and 10 sign-ups per address per hour. Counts live in memory, which
is fine for one server; with several, keep them in Redis.

**Admin (`routers/admin.py`, `/admin` page).** The account whose email matches `ADMIN_EMAIL`
is the admin. The API creates it at startup from `ADMIN_EMAIL` / `ADMIN_PASSWORD`, which live
in `.env` or the host's settings, never in code. The admin can list users with their
document and chat counts, and delete an account with everything it owns.

**Why tokens instead of cookies?** On Netlify + Render the frontend and API are on different
domains, where browsers increasingly block cookies. A token sent in a header works anywhere.
The trade-off: a script injected into the page could read it from `localStorage`. The app
renders answers as Markdown without raw HTML, which keeps that risk low.

---

## 11. Frontend: Next.js + Tailwind

Scaffold (already done in this repo):

```bash
npx create-next-app@latest frontend --ts --tailwind --eslint --app --src-dir --import-alias "@/*" --use-npm
```

```bash
cd frontend && npm install react-markdown
```

> This repo uses Next.js 16. Its APIs have moved on from older tutorials. When unsure, read the
> docs that ship in `node_modules/next/dist/docs/` (see `frontend/AGENTS.md`).

**`src/lib/api.ts`** is the only file that knows the backend's URL and shapes. The browser's
`EventSource` only supports GET, so `streamChat` reads the SSE stream from `fetch()` by hand:
decode bytes → split on blank lines → parse `event:`/`data:` → call `onToken`, `onSources`,
etc. Keep any partial event in a buffer until the rest arrives.

**`src/components/DocumentPanel.tsx`**: drag-and-drop upload, the document list with status
badges, and checkboxes to limit the search to specific documents. While anything is `queued`
or `processing` it **polls** every 2 seconds and stops once all are done. That's simpler than
WebSockets, and good enough here.

**`src/components/ChatPanel.tsx`**: adds the user message and an empty assistant message, then
fills the assistant message in as tokens arrive (`patchLast`). Answers render as Markdown, and
a collapsible "Sources" list shows each cited chunk with file, page, and relevance score.

**`src/app/page.tsx`**: the layout (sidebar + chat) and the conversation list. Switching chats
changes a `key` on `ChatPanel`, which remounts it with fresh state. It sends visitors without
a login to `/login`.

**`src/app/login`, `register`, `admin`**: the account pages and the admin user list.
**`ServerWakeNotice`** pings `/api/health` when a page opens and, if the free backend is still
waking up, tells the visitor to wait instead of letting the site look broken.

**Two ways to build (`next.config.ts`):** with `STATIC_EXPORT=true` (set by `netlify.toml`)
Next writes plain HTML/JS/CSS to `out/` for a static host like Netlify. That works because
every page renders in the browser. Otherwise it builds `standalone` output for Docker.

**CORS:** the page (`localhost:3000`, or your Netlify address) calls the API (`localhost:8000`,
or your Render address), a different origin, so the backend must allow it (`CORSMiddleware` in
`main.py`, configured by the comma-separated `CORS_ORIGINS`).

Run it:

```bash
npm run dev
```

Open <http://localhost:3000>.

---

## 12. Dockerize everything

**`backend/Dockerfile`** builds the API image, used both by Docker Compose and by Render:

- `requirements.txt` is copied and installed **before** the code, so Docker reuses the
  dependency layer on every code-only change. Rebuilds take seconds instead of minutes.
- It downloads the embedding model **during the build**, so it's part of the image.
- It runs as a non-root `appuser`.
- It listens on `$PORT` (Render sets it; 8000 otherwise), with `--proxy-headers` so the login
  limits see visitors' real addresses behind Render's proxy.

**`frontend/Dockerfile`**: multi-stage. Install deps → build → copy only Next's
`.next/standalone` output into a slim runtime image (~330 MB vs >1 GB).
`NEXT_PUBLIC_API_URL` is a **build arg** because Next inlines `NEXT_PUBLIC_*` values into the
browser bundle at build time. Change it and you must rebuild.

**`docker-compose.yml`** wires the three services together. Service names (`postgres`) act as
hostnames on Compose's internal network.

```bash
cp .env.example .env
```

Put your `ANTHROPIC_API_KEY` (and optionally `ADMIN_EMAIL` / `ADMIN_PASSWORD`) in `.env`, then:

```bash
docker compose up --build
```

Open <http://localhost:3000>, create an account, upload a PDF, wait for **ready**, and ask a
question. Watch the backend with:

```bash
docker compose logs -f backend
```

---

## 13. Tests (`backend/tests/`)

The suite runs the **real** FastAPI app and a **real** database, but fakes the four external
pieces through FastAPI's `app.dependency_overrides`:

| Real dependency | Fake in tests | Why |
|---|---|---|
| FastEmbed | letter-count vectors | no 130 MB model in CI |
| pgvector store | in-memory list + dot product | runs on SQLite too |
| Claude | yields a fixed answer | free, deterministic, no API key |
| Background queue | records jobs; tests run them directly | predictable, no threads |

This dependency injection is why the services are written against `Protocol` interfaces.

The tests cover chunking, upload validation, the queued → ready/failed lifecycle, the SSE event
order, saved messages and sources, follow-up history, deletion, sign-up/login/logout, privacy
between users, the admin endpoints, the login limits, and resuming after a restart.
`tests/test_vectorstore.py` tests the real pgvector store; it needs Postgres, so SQLite skips it.

```bash
pytest -v
```

The tests use SQLite by default. In CI they run against a real Postgres with pgvector via
`DATABASE_URL`. To do that locally:

```bash
docker run -d --rm --name pg-test -e POSTGRES_USER=rag -e POSTGRES_PASSWORD=rag -e POSTGRES_DB=rag_test -p 55432:5432 pgvector/pgvector:pg17
```

```bash
DATABASE_URL=postgresql://rag:rag@localhost:55432/rag_test pytest -v
```

---

## 14. Push to GitHub

```bash
git add .
```

```bash
git commit -m "DocChat: RAG app with FastAPI, Next.js, Claude"
```

Create an empty repository on GitHub (no README), then:

```bash
git remote add origin git@github.com:<you>/rag-app.git
```

```bash
git push -u origin main
```

Recommended: **Settings → Branches → add a rule for `main`** that requires the CI checks to
pass. After that, work on branches and merge through pull requests.

---

## 15. CI: GitHub Actions (`.github/workflows/ci.yml`)

Runs on every PR and every push to `main`. Three jobs:

1. **backend**: Python 3.12, cached pip install, `ruff check` + `ruff format --check`
   (lint/style), then `pytest` against a **Postgres + pgvector service container** that GitHub
   starts next to the job.
2. **frontend**: Node 22, `npm ci`, ESLint, `tsc --noEmit` (type check), `next build`.
3. **docker**: after both pass, builds both images (without pushing) to catch Dockerfile
   breakage. Layer caching via `type=gha` makes repeat builds fast.

`concurrency` cancels an outdated run when you push again to the same branch.

Note that CI needs **no API key**, because the tests fake Claude. That's deliberate: keep
secrets out of CI unless a job really needs them.

---

## 16. CD: publish images and deploy (`.github/workflows/cd.yml`)

> For the **free** setup (Netlify + Render + Neon) you don't need any of this section: both
> sites rebuild automatically when you push to GitHub. This section is for running the Docker images on your own server.

Triggered when CI succeeds on `main` (or manually via **Actions → CD → Run workflow**).

**`publish` job:** builds both images and pushes them to **GitHub Container Registry**:
`ghcr.io/<owner>/<repo>-backend` and `-frontend`, tagged `latest` and `sha-<commit>`. It
authenticates with the built-in `GITHUB_TOKEN` (`permissions: packages: write`), so you don't
create any secret for this. If your frontend will be served from a real domain, set a repository
**variable** `PUBLIC_API_URL` (e.g. `https://api.example.com`) so the frontend image is built
with it.

**`deploy` job (optional):** SSHes into a server and runs
`docker compose pull && up -d` with `docker-compose.prod.yml`. That override uses the GHCR
images instead of building, adds `restart: unless-stopped`, and stops publishing the
database port. To enable it:

1. Get a Linux VM (any cloud, 2 GB+ RAM), install Docker, `git clone` the repo to `~/rag-app`.
2. On the server, create `~/rag-app/.env` with `ANTHROPIC_API_KEY=...` and
   `IMAGE_PREFIX=ghcr.io/<owner>/<repo>`. If the packages are private, run
   `docker login ghcr.io` once with a personal access token that has `read:packages`.
3. In GitHub **Settings → Secrets and variables → Actions**: secrets `DEPLOY_HOST`,
   `DEPLOY_USER`, `DEPLOY_SSH_KEY` (a private key whose public half is in the server's
   `~/.ssh/authorized_keys`), and variable `DEPLOY_ENABLED=true`.
4. Put a reverse proxy with HTTPS in front (Caddy is the easiest), and set `CORS_ORIGINS` and
   `PUBLIC_API_URL` to your real domains.

From then on, merging to `main` → CI → publish → deploy, with no manual steps.

---

## 17. Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Document stuck on `queued` | Check `docker compose logs backend` (or Render's **Logs**) for an ingestion error |
| Document `failed`: "No text could be extracted" | Scanned/image PDF; needs OCR |
| "The model request failed" in chat | Missing or invalid `ANTHROPIC_API_KEY` in `.env`; check `docker compose logs backend` |
| Browser console shows a CORS error | `CORS_ORIGINS` doesn't include the page's origin |
| Frontend calls the wrong API URL | `NEXT_PUBLIC_API_URL` is baked in at build: rebuild the frontend image |
| Answers say "the documents don't cover this" when they do | Increase `TOP_K`, try smaller `CHUNK_SIZE`, or check the Sources list to see what was retrieved |
| Login page says "Waking up the server" | Normal on Render's free plan after 15 idle minutes; wait up to a minute |
| Render: "Ran out of memory" | Lower `EMBED_BATCH_SIZE` or `MAX_UPLOAD_MB`, or upload smaller files |
| Need to start over | `docker compose down -v` (deletes all volumes: database and uploads) |

---

## 18. Next steps (good for learning *and* your portfolio)

Roughly in order of value:

1. **Evaluation.** Write 20–30 question/expected-answer pairs about a test document and score
   retrieval (did the right chunk come back?) and answers. Without this you're tuning
   `CHUNK_SIZE`/`TOP_K` blind.
2. **Hybrid search.** Combine vector search with keyword search (BM25, or Postgres full-text
   search). Embeddings miss exact terms like error codes and product names; keyword search
   catches them.
3. **Re-ranking.** Retrieve ~20 candidates, re-score them with a cross-encoder or reranker,
   and keep the best 5.
4. **Alembic migrations** instead of `create_all`.
5. **Per-user question limits** (e.g. N questions per day) to cap API spend.
6. **Password reset** by email, and email verification on sign-up.
7. **Better parsing:** OCR for scans, table extraction, `.docx` support.
8. **Show ingestion progress** (store "chunk 120/300" on the document and poll it).
9. **Observability:** structured logs, plus logging the token usage (`final.usage`) of every
   Claude call to track cost per question.

### Talking points for interviews

- *Why chunk with overlap?* Precision of retrieval vs. context; overlap protects answers that
  span boundaries.
- *Why process uploads in the background?* Ingestion is slow and CPU-heavy. The API stays
  responsive and failures are recorded instead of timing out. With more traffic you'd move
  it to separate workers behind a queue such as Redis.
- *Why pgvector instead of a dedicated vector database?* One database for relational data and
  vectors: per-user filtering is a SQL `WHERE`, deletes cascade, and there's one service to
  host and back up. A dedicated vector DB pays off at much larger scale.
- *How do you keep users' data apart?* Every query is filtered by the logged-in user, and
  other users' ids get the same 404 as missing ones.
- *How did you fit it into free hosting?* Measured memory in a 512 MB container, lowered the
  embedding batch size until it fit, and built the model into the image.
- *How do you limit hallucination?* Grounding rules in the system prompt, numbered sources and
  citations, saying "not found" explicitly, and showing the retrieved sources to the user.
- *How is it tested without paying for API calls?* Dependency injection with fakes, plus a
  real Postgres in CI.
