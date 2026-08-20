# Deployment

## Recommended shape

Use Vercel for the React frontend, Render or Railway for the FastAPI API and worker, and managed PostgreSQL. Vercel is a poor fit for the long-running webhook/job process, so the backend should remain a service deployment.

## Required configuration

Set every variable in `.env.example` on the backend. Set `VITE_API_URL` on the frontend after changing the frontend API calls to use a configured base URL. Never commit `.env` or GitHub secrets.

For AI generation, configure `GEMINI_API_KEY`. The backend accepts the existing lowercase `gemini_api_key` name as well. For vector indexing, create a Pinecone index compatible with Gemini `text-embedding-004`, then configure `PINECONE_API_KEY`, `PINECONE_INDEX_NAME`, and `PINECONE_INDEX_HOST`. If Pinecone is not configured, PostgreSQL still stores the complete parsed knowledge base and Gemini generation continues.

## GitHub OAuth and webhook setup

Create an OAuth app with callback URL `<BACKEND_URL>/auth/github/callback`. Configure a repository webhook to `<BACKEND_URL>/webhooks/github`, choose `application/json`, subscribe to `push`, and use the same random value as `GITHUB_WEBHOOK_SECRET`.

## Database

Provision PostgreSQL 16, set `DATABASE_URL`, and run the future Alembic migration set before starting the API. The current `create_all` bootstrap is for the first local slice only and is not an approved production migration process.

Docker is not required to develop locally. Use `sqlite:///./docpilot.db` for a lightweight local database. SQLite is not recommended for production or concurrent worker workloads; use managed PostgreSQL for deployment.

## Health and rollback

Configure uptime monitoring against `GET /health`. Deploy the API and worker from the same revision. Roll back the service image/release and restore the previous database migration when a release fails; take managed database backups before migration changes.

## Manual steps

Create the GitHub OAuth app, provision managed PostgreSQL, generate `SESSION_SECRET` and `GITHUB_WEBHOOK_SECRET`, configure CORS domains, and attach a custom domain with HTTPS. These cannot be completed from this local workspace.
