# Project Audit

## Scope

This is a greenfield repository created on 2026-08-20. There was no existing source, git history, test suite, or deployment configuration to preserve.

## Architecture and stack

DocPilot is a React/Vite frontend backed by a FastAPI service and PostgreSQL. GitHub provides OAuth identity, repository metadata, and signed push events. SQLAlchemy stores users, connected repositories, generated documents, and refresh jobs.

## Implemented product slice

- GitHub OAuth login and HTTP-only session cookie.
- Repository listing through the GitHub API.
- Repository connection and initial refresh job creation.
- Signed `push` webhook verification.
- Document library endpoint and dashboard.
- Local PostgreSQL compose service.
- Health endpoint, backend smoke test, and frontend production build script.

## Findings

### Critical before production

- Documentation generation now analyzes the Git tree, manifests, README, source files, entry points, and common API route declarations. Richer LLM prose remains optional future work.
- FastAPI `BackgroundTasks` is not durable across process restarts; use a queue and worker.
- `Base.metadata.create_all` is not a migration strategy; add Alembic migrations.
- GitHub webhook registration and repository ownership checks need to be completed.
- Access tokens are stored as plaintext database values; encrypt them with a managed key before production.

### Important

- Add CSRF protection for state-changing browser requests and OAuth `state` validation.
- Add request IDs, structured logs, retry/backoff, job deduplication, and rate limits.
- Add authorization tests, webhook tests, repository API failure tests, and frontend tests.
- Move the API base URL to a Vite environment variable.
- Add pagination and repository search rather than requesting 100 repositories unconditionally.

## Readiness score

These scores describe the current foundation, not a production approval.

| Area | Score |
| --- | ---: |
| Frontend | 4/10 |
| Backend | 4/10 |
| Database | 3/10 |
| Security | 3/10 |
| Performance | 3/10 |
| Testing | 2/10 |
| DevOps | 3/10 |
| Overall | 3/10 |

## Priorities

- **P0:** implement real parser/generator, durable jobs, migrations, OAuth state/CSRF, token encryption, and webhook registration.
- **P1:** add integration tests, structured observability, repository pagination, retries, and production containers.
- **P2:** markdown history, diff-aware updates, export formats, team sharing, and analytics.
