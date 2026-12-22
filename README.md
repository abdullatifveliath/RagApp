# DocChat: chat with your documents (RAG)

Upload PDFs or notes and ask questions about them. Answers are grounded in your documents
and cite the pages they came from.

**Stack:** FastAPI · PostgreSQL + pgvector · FastEmbed · Claude API · Next.js · Tailwind ·
Docker Compose · GitHub Actions · hosted free on Netlify + Render + Neon

🚀 **Never used Docker? Start with [START_HERE.md](START_HERE.md).** Then read [GUIDE.md](GUIDE.md), a step-by-step build guide that explains every part.

## Quick start

```bash
cp .env.example .env   # then set ANTHROPIC_API_KEY
docker compose up --build
```

- App: <http://localhost:3000>
- API docs: <http://localhost:8000/docs>

## How it works

0. **Accounts** → users sign up and log in; the API returns a session token that the browser
   sends with every request. Each user sees, searches and deletes only their own documents
   and chats.
1. **Upload** → the API stores the file, records it in Postgres as `queued`, and hands it to a
   background thread.
2. **Process** → the background job extracts text (pypdf), splits it into overlapping chunks,
   embeds them (bge-small via FastEmbed), and saves them in Postgres with pgvector. Status
   becomes `ready`.
3. **Ask** → the API embeds the question, finds the nearest chunks among the user's own
   documents with one SQL query, and streams Claude's cited answer back over Server-Sent Events.
4. **Admin** → the account set in `ADMIN_EMAIL` can list and delete users at `/admin`.

## Development

```bash
cd backend && python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest && ruff check .
```

```bash
cd frontend && npm install && npm run dev
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | Claude API key (required) |
| `CLAUDE_MODEL` | `claude-haiku-5-5` | Model used for answers |
| `CLAUDE_EFFORT` | `medium` | `low` / `medium` / `high` … thinking effort |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | `1000` / `200` | Characters per chunk / overlap |
| `TOP_K` | `5` | Chunks retrieved per question |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | Re-ingest everything if you change it |
| `EMBED_BATCH_SIZE` | `8` | Chunks embedded at once; higher is faster but uses more memory |
| `MAX_UPLOAD_MB` | `20` | Upload size limit |
| `DATABASE_URL` | local Postgres | Any Postgres with pgvector, e.g. Neon's connection string |
| `CORS_ORIGINS` | `http://localhost:3000` | Comma-separated sites allowed to call the API |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | — | The admin account, created at startup |
| `SESSION_DAYS` | `30` | How long a login lasts |
