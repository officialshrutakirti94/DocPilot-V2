# DocPilot

DocPilot connects a GitHub account to a living documentation library. A repository connection creates a documentation job, and signed GitHub push webhooks queue a refresh for each new commit.

## Stack

- Frontend: React, TypeScript, Vite
- Backend: FastAPI, SQLAlchemy, HTTPX
- Database: PostgreSQL 16 (SQLite fallback for local syntax-only work)
- Integration: GitHub OAuth, repository API, push webhooks, Gemini generation, optional Pinecone indexing

## Local setup

1. Copy `.env.example` to `.env` and add a GitHub OAuth application’s client ID and secret.
2. For a Docker-free local run, set `DATABASE_URL=sqlite:///./docpilot.db` in `.env`. You can skip this step because SQLite is the backend default.
3. Install backend dependencies with `python -m pip install -r backend/requirements.txt`.
4. Start the API with `uvicorn app.main:app --app-dir backend --reload`.
5. Install frontend dependencies with `npm install --prefix frontend`.
6. Start the frontend with `npm run dev --prefix frontend`.

Docker is optional for local development. `docker compose up -d postgres` is only needed when you want to develop against PostgreSQL instead of the SQLite fallback.

The API health check is available at `http://localhost:8000/health` and the UI at `http://localhost:5173`.

## Verification

```powershell
python -m compileall backend
python -m pytest backend/tests
npm run build --prefix frontend
```

## Product status

The current slice supports GitHub login, repository selection, evidence-based repository analysis, inline Markdown documentation, signed webhook verification, and refresh jobs. See `PROJECT_AUDIT.md` and `DEPLOYMENT.md` for production gaps and deployment steps.

## Hosted AI configuration

The analysis pipeline fetches repository evidence, stores parsed knowledge chunks in PostgreSQL, optionally indexes them in Pinecone, and sends grounded context to Gemini. Set `GEMINI_API_KEY` (or the existing `gemini_api_key`) in the backend environment. Pinecone additionally requires `PINECONE_API_KEY`, `PINECONE_INDEX_NAME`, and the host URL shown in the Pinecone index details as `PINECONE_INDEX_HOST`.
