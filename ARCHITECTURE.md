# Architecture

```text
React/Vite browser
        |
        | credentialed HTTP
        v
FastAPI API ---- GitHub OAuth + Repository API
        |
        +---- PostgreSQL (users, repositories, refresh jobs, generated documents)
        ^
        |
GitHub push webhook (HMAC signed)
```

The browser uses an HTTP-only session cookie. The API owns GitHub access tokens and never exposes them to the browser. A repository connection and each push event create a refresh job. The current implementation executes jobs with FastAPI `BackgroundTasks`; this is suitable for local development and must be replaced with a durable worker queue before production.

## Boundaries

- `backend/app/main.py`: initial API boundary, auth, persistence, webhook validation, and job orchestration.
- `frontend/src/main.tsx`: initial dashboard and API client calls.
- PostgreSQL: durable user, repository, and job records.

The next refactor should split the backend into routers, services, and repositories after the documentation parser contract is defined. That keeps the first slice readable without prematurely inventing abstractions.
