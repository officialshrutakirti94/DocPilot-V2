import hashlib
import hmac
import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlencode

import httpx
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from itsdangerous import BadSignature, URLSafeSerializer
from pydantic import BaseModel
from sqlalchemy import DateTime, ForeignKey, String, Text, create_engine, inspect, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./docpilot.db")
GITHUB_API = "https://api.github.com"
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
serializer = URLSafeSerializer(os.getenv("SESSION_SECRET", "development-only-secret"))


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    github_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    login: Mapped[str] = mapped_column(String(100))
    access_token: Mapped[str] = mapped_column(Text())


class Repository(Base):
    __tablename__ = "repositories"
    id: Mapped[int] = mapped_column(primary_key=True)
    github_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    default_branch: Mapped[str] = mapped_column(String(255), default="main")
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    documentation: Mapped[str] = mapped_column(Text(), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="queued")
    progress: Mapped[str] = mapped_column(String(255), default="Queued for analysis")
    commit_sha: Mapped[str] = mapped_column(String(64), nullable=True)
    error: Mapped[str] = mapped_column(Text(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    id: Mapped[int] = mapped_column(primary_key=True)
    repository_id: Mapped[int] = mapped_column(ForeignKey("repositories.id"), index=True)
    path: Mapped[str] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(40), default="source")
    content: Mapped[str] = mapped_column(Text())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


Base.metadata.create_all(engine)
if "progress" not in {column["name"] for column in inspect(engine).get_columns("jobs")}:
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE jobs ADD COLUMN progress VARCHAR(255) DEFAULT 'Queued for analysis'"))

app = FastAPI(title="DocPilot API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[os.getenv("FRONTEND_URL", "http://localhost:5173")],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-Hub-Signature-256"],
)


class ConnectRepository(BaseModel):
    github_id: str
    full_name: str
    default_branch: str = "main"


def current_user(request: Request, db: Session) -> User:
    token = request.cookies.get("docpilot_session")
    if not token:
        raise HTTPException(status_code=401, detail="GitHub login required")
    try:
        user_id = serializer.loads(token)["user_id"]
    except (BadSignature, KeyError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid session")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/auth/github")
def github_login() -> RedirectResponse:
    client_id = os.getenv("GITHUB_CLIENT_ID")
    if not client_id or client_id == "replace-me":
        raise HTTPException(status_code=503, detail="GitHub OAuth is not configured")
    callback_url = f"{os.getenv('BACKEND_URL')}/auth/github/callback"
    url = "https://github.com/login/oauth/authorize?" + urlencode({"client_id": client_id, "redirect_uri": callback_url, "scope": "repo,read:user"})
    return RedirectResponse(url)


@app.get("/auth/github/callback")
async def github_callback(code: str) -> RedirectResponse:
    callback_url = f"{os.getenv('BACKEND_URL')}/auth/github/callback"
    async with httpx.AsyncClient(timeout=15) as client:
        token_response = await client.post("https://github.com/login/oauth/access_token", data={"client_id": os.getenv("GITHUB_CLIENT_ID"), "client_secret": os.getenv("GITHUB_CLIENT_SECRET"), "code": code, "redirect_uri": callback_url}, headers={"Accept": "application/json"})
        token_response.raise_for_status()
        access_token = token_response.json().get("access_token")
        profile = await client.get(f"{GITHUB_API}/user", headers={"Authorization": f"Bearer {access_token}", "Accept": "application/vnd.github+json"})
        profile.raise_for_status()
    with Session(engine) as db:
        user = db.scalar(select(User).where(User.github_id == str(profile.json()["id"])))
        if not user:
            user = User(github_id=str(profile.json()["id"]), login=profile.json()["login"], access_token=access_token)
            db.add(user)
        else:
            user.login = profile.json()["login"]
            user.access_token = access_token
        db.commit()
        session = serializer.dumps({"user_id": user.id})
    is_production = os.getenv("ENVIRONMENT") == "production"
    redirect = RedirectResponse(os.getenv("FRONTEND_URL", "http://localhost:5173"))
    redirect.set_cookie(
        "docpilot_session",
        session,
        httponly=True,
        samesite="none" if is_production else "lax",
        secure=is_production,
        max_age=86400 * 30,
    )
    return redirect


@app.get("/api/me")
def me(request: Request) -> dict[str, str]:
    with Session(engine) as db:
        user = current_user(request, db)
        return {"login": user.login}


@app.get("/api/repositories")
async def repositories(request: Request) -> list[dict[str, object]]:
    with Session(engine) as db:
        user = current_user(request, db)
        async with httpx.AsyncClient(timeout=15) as client:
            result = await client.get(f"{GITHUB_API}/user/repos?sort=updated&per_page=100", headers={"Authorization": f"Bearer {user.access_token}", "Accept": "application/vnd.github+json"})
            result.raise_for_status()
        connected = {repo.github_id for repo in db.scalars(select(Repository).where(Repository.user_id == user.id))}
        local_repositories = {repo.github_id: repo.id for repo in db.scalars(select(Repository).where(Repository.user_id == user.id))}
        return [{"id": local_repositories.get(str(repo["id"])), "github_id": str(repo["id"]), "full_name": repo["full_name"], "default_branch": repo["default_branch"], "connected": str(repo["id"]) in connected} for repo in result.json()]


ANALYSIS_FILE_NAMES = {
    "README.md", "README.rst", "package.json", "pyproject.toml", "requirements.txt", "requirements-dev.txt",
    "pom.xml", "build.gradle", "build.gradle.kts", "Cargo.toml", "go.mod", "Dockerfile", "docker-compose.yml",
    "docker-compose.yaml", "tsconfig.json", "vite.config.ts", "next.config.js", "manage.py", "main.py", "app.py",
}
ANALYSIS_EXTENSIONS = {".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".kt", ".go", ".rs", ".cs", ".rb", ".php"}
MANIFEST_NAMES = ANALYSIS_FILE_NAMES - {"main.py", "app.py", "manage.py"}


def gemini_key() -> str:
    return os.getenv("GEMINI_API_KEY") or os.getenv("gemini_api_key", "")


def pinecone_key() -> str:
    return os.getenv("PINECONE_API_KEY") or os.getenv("PINE_CONE", "")


def index_knowledge_in_pinecone(repository_id: int, chunks: list[tuple[str, str, str]]) -> bool:
    api_key = pinecone_key()
    index_host = os.getenv("PINECONE_INDEX_HOST", "")
    if not api_key or not index_host or not gemini_key():
        return False
    vectors = []
    for index, (path, kind, content) in enumerate(chunks[:80]):
        embedding_response = httpx.post(
            "https://generativelanguage.googleapis.com/v1beta/models/text-embedding-004:embedContent",
            params={"key": gemini_key()},
            json={"model": "models/text-embedding-004", "content": {"parts": [{"text": content[:6000]}]}, "taskType": "RETRIEVAL_DOCUMENT"},
            timeout=30,
        )
        embedding_response.raise_for_status()
        vector = embedding_response.json().get("embedding", {}).get("values", [])
        if vector:
            vectors.append({"id": f"repo-{repository_id}-{index}", "values": vector, "metadata": {"repository_id": repository_id, "path": path, "kind": kind, "text": content[:1000]}})
    if not vectors:
        return False
    upsert_response = httpx.post(f"{index_host.rstrip('/')}/vectors/upsert", headers={"Api-Key": api_key, "Content-Type": "application/json"}, json={"vectors": vectors}, timeout=60)
    upsert_response.raise_for_status()
    return True


def generate_with_gemini(repository_name: str, knowledge: str) -> str:
    api_key = gemini_key()
    if not api_key:
        return ""
    prompt = f"""You are a senior software architect documenting a real GitHub repository.
Use only the supplied repository evidence. Do not invent features, endpoints, dependencies, or data flows.
Create useful Markdown documentation for developers. Include: executive overview, architecture, repository structure, detected technologies, runtime flow, API surface, important modules, configuration, local development, testing, deployment notes, and risks/unknowns.
Name: {repository_name}

Repository knowledge base:
{knowledge[:90000]}
"""
    model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    response = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        params={"key": api_key},
        json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.2, "maxOutputTokens": 8000}},
        timeout=90,
    )
    response.raise_for_status()
    candidates = response.json().get("candidates", [])
    return candidates[0]["content"]["parts"][0]["text"] if candidates else ""


def chunk_knowledge(tree_paths: list[str], files: dict[str, str]) -> list[tuple[str, str, str]]:
    chunks: list[tuple[str, str, str]] = []
    for path, content in files.items():
        kind = "manifest" if os.path.basename(path) in MANIFEST_NAMES else "source"
        for index in range(0, len(content), 6000):
            chunks.append((path, kind, content[index:index + 6000]))
    tree = "\n".join(tree_paths[:3000])
    chunks.insert(0, ("__repository_tree__", "structure", tree))
    return chunks


def build_documentation(full_name: str, branch: str, commit_sha: str | None, tree_paths: list[str], files: dict[str, str]) -> str:
    extension_counts: dict[str, int] = {}
    for path in tree_paths:
        extension = os.path.splitext(path)[1].lower() or "[no extension]"
        extension_counts[extension] = extension_counts.get(extension, 0) + 1
    languages = [f"`{extension}` ({count} files)" for extension, count in sorted(extension_counts.items(), key=lambda item: item[1], reverse=True)[:8]]
    directories = sorted({path.split("/")[0] for path in tree_paths if "/" in path})[:20]
    source_files = [path for path in tree_paths if os.path.splitext(path)[1].lower() in ANALYSIS_EXTENSIONS]
    entry_points = [path for path in source_files if os.path.basename(path).lower() in {"main.py", "app.py", "index.js", "index.ts", "main.ts", "main.tsx", "application.java", "program.cs"} or "server" in path.lower()][:12]
    route_hints: list[str] = []
    for path, content in files.items():
        for match in re.finditer(r"(?:app|router)\.(get|post|put|patch|delete)\([\"']([^\"']+)", content, re.IGNORECASE):
            route_hints.append(f"`{match.group(1).upper()} {match.group(2)}` in `{path}`")
    scripts: list[str] = []
    package_json = files.get("package.json", "")
    for match in re.finditer(r'"([\w:-]+)"\s*:\s*"([^"]+)"', package_json):
        if match.group(1) in {"dev", "start", "build", "test", "lint"}:
            scripts.append(f"`{match.group(1)}`: `{match.group(2)}`")
    readme = files.get("README.md", "").strip()
    readme_summary = readme.split("\n\n")[0][:800] if readme else "No README.md was found; this document was inferred from the repository files."
    manifest_names = [path for path in tree_paths if os.path.basename(path) in ANALYSIS_FILE_NAMES][:20]
    language_text = ", ".join(languages) if languages else "No recognized source files were found."
    directory_text = ", ".join(f"`{directory}/`" for directory in directories) if directories else "The repository is mostly flat."
    entry_text = ", ".join(f"`{path}`" for path in entry_points) if entry_points else "No conventional application entry point was detected."
    route_text = "\n".join(f"- {route}" for route in route_hints[:20]) or "No common FastAPI/Express-style route declarations were detected in the sampled files."
    script_text = "\n".join(f"- {script}" for script in scripts) or "No package scripts were detected."
    manifest_text = ", ".join(f"`{path}`" for path in manifest_names) or "No common build manifest was detected."
    return f"""# {full_name}

> Repository documentation generated by DocPilot from commit `{commit_sha or "initial-sync"}` on branch `{branch}`.

## Overview

{readme_summary}

## Repository profile

- **Files analyzed:** {len(tree_paths)}
- **Source files:** {len(source_files)}
- **Detected file types:** {language_text}
- **Top-level directories:** {directory_text}
- **Configuration and manifests:** {manifest_text}

## Application structure

The likely application entry points are: {entry_text}

The source tree should be read alongside the detected manifests above. These files are the best starting points for understanding runtime configuration, dependencies, and build commands.

## API surface hints

{route_text}

## Development commands

{script_text}

## Recommended next steps

- Add or update a README with local setup, environment variables, and deployment instructions.
- Document the primary user flow and the modules responsible for it.
- Add tests around the detected entry points and API routes.
- Review secrets and environment files before publishing the repository.

## Refresh behavior

This document is regenerated when DocPilot receives a GitHub push event. The current analysis is evidence-based and does not invent business behavior that was not visible in the repository.
"""


def generate_documentation(repository_id: int, job_id: int) -> None:
    with Session(engine) as db:
        stored_job = db.get(Job, job_id)
        stored_repo = db.get(Repository, repository_id)
        user = db.get(User, stored_repo.user_id) if stored_repo else None
        if not stored_job or not stored_repo or not user:
            return
        stored_job.status = "running"
        stored_job.progress = "Connecting to GitHub"
        db.commit()
        try:
            headers = {"Authorization": f"Bearer {user.access_token}", "Accept": "application/vnd.github+json"}
            with httpx.Client(timeout=30) as client:
                stored_job.progress = "Fetching repository tree"
                db.commit()
                tree_response = client.get(f"{GITHUB_API}/repos/{stored_repo.full_name}/git/trees/{stored_repo.default_branch}?recursive=1", headers=headers)
                tree_response.raise_for_status()
                tree_items = tree_response.json().get("tree", [])
                tree_paths = [item["path"] for item in tree_items if item.get("type") == "blob"]
                selected_paths = [path for path in tree_paths if os.path.basename(path) in ANALYSIS_FILE_NAMES or os.path.splitext(path)[1].lower() in ANALYSIS_EXTENSIONS][:40]
                files: dict[str, str] = {}
                stored_job.progress = f"Reading {len(selected_paths)} project files"
                db.commit()
                for path in selected_paths:
                    if sum(len(value) for value in files.values()) >= 120_000:
                        break
                    file_response = client.get(f"{GITHUB_API}/repos/{stored_repo.full_name}/contents/{path}", headers=headers, params={"ref": stored_repo.default_branch})
                    if file_response.is_success and file_response.json().get("encoding") == "base64":
                        import base64
                        files[path] = base64.b64decode(file_response.json()["content"]).decode("utf-8", errors="replace")[:20_000]
            stored_job.progress = "Parsing files into a repository knowledge base"
            db.commit()
            db.query(KnowledgeChunk).filter(KnowledgeChunk.repository_id == stored_repo.id).delete(synchronize_session=False)
            chunks = chunk_knowledge(tree_paths, files)
            db.add_all([KnowledgeChunk(repository_id=stored_repo.id, path=path, kind=kind, content=content) for path, kind, content in chunks])
            db.commit()
            knowledge = "\n\n".join(f"FILE: {path}\nTYPE: {kind}\n{content}" for path, kind, content in chunks)
            stored_job.progress = "Indexing knowledge base for retrieval"
            db.commit()
            index_knowledge_in_pinecone(stored_repo.id, chunks)
            stored_job.progress = "Sending knowledge base to Gemini"
            db.commit()
            generated = generate_with_gemini(stored_repo.full_name, knowledge)
            stored_job.progress = "Finalizing documentation"
            db.commit()
            stored_repo.documentation = generated or build_documentation(stored_repo.full_name, stored_repo.default_branch, stored_job.commit_sha, tree_paths, files)
            stored_repo.updated_at = datetime.now(timezone.utc)
            stored_job.status = "completed"
            stored_job.progress = "Documentation ready"
            db.commit()
        except Exception as error:
            stored_job.status = "failed"
            stored_job.progress = "Analysis failed"
            stored_job.error = str(error)[:2000]
            db.commit()


@app.post("/api/repositories")
def connect_repository(payload: ConnectRepository, request: Request, background_tasks: BackgroundTasks) -> dict[str, object]:
    with Session(engine) as db:
        user = current_user(request, db)
        repo = db.scalar(select(Repository).where(Repository.github_id == payload.github_id))
        if not repo:
            repo = Repository(**payload.model_dump(), user_id=user.id)
            db.add(repo)
            db.flush()
        elif repo.user_id != user.id:
            raise HTTPException(status_code=403, detail="Repository belongs to another account")
        job = Job(repository_id=repo.id, commit_sha=None)
        db.add(job)
        db.commit()
        db.refresh(repo)
        db.refresh(job)
        background_tasks.add_task(generate_documentation, repo.id, job.id)
        return {"id": repo.id, "full_name": repo.full_name, "job_id": job.id}


@app.get("/api/documents")
def documents(request: Request) -> list[dict[str, object]]:
    with Session(engine) as db:
        user = current_user(request, db)
        repos = db.scalars(select(Repository).where(Repository.user_id == user.id)).all()
        result = []
        for repo in repos:
            latest_job = db.scalar(select(Job).where(Job.repository_id == repo.id).order_by(Job.created_at.desc()))
            result.append({"id": repo.id, "full_name": repo.full_name, "documentation": repo.documentation, "updated_at": repo.updated_at.isoformat(), "job_status": latest_job.status if latest_job else "idle", "progress": latest_job.progress if latest_job else "Not analyzed yet", "job_error": latest_job.error if latest_job else None})
        return result


@app.post("/api/repositories/{repository_id}/refresh")
def refresh_repository(repository_id: int, request: Request, background_tasks: BackgroundTasks) -> dict[str, object]:
    with Session(engine) as db:
        user = current_user(request, db)
        repo = db.scalar(select(Repository).where(Repository.id == repository_id, Repository.user_id == user.id))
        if not repo:
            raise HTTPException(status_code=404, detail="Repository not found")
        job = Job(repository_id=repo.id, commit_sha=None)
        db.add(job)
        db.commit()
        db.refresh(job)
        background_tasks.add_task(generate_documentation, repo.id, job.id)
        return {"status": "queued", "job_id": job.id}


@app.post("/webhooks/github")
async def github_webhook(request: Request, background_tasks: BackgroundTasks, x_hub_signature_256: str | None = Header(default=None)) -> dict[str, str]:
    body = await request.body()
    secret = os.getenv("GITHUB_WEBHOOK_SECRET", "")
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not secret or not x_hub_signature_256 or not hmac.compare_digest(expected, x_hub_signature_256):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")
    if request.headers.get("X-GitHub-Event") != "push":
        return {"status": "ignored"}
    payload = await request.json()
    repo_data = payload.get("repository", {})
    with Session(engine) as db:
        repo = db.scalar(select(Repository).where(Repository.github_id == str(repo_data.get("id"))))
        if not repo:
            return {"status": "untracked"}
        job = Job(repository_id=repo.id, commit_sha=payload.get("after"))
        db.add(job)
        db.commit()
        db.refresh(job)
        background_tasks.add_task(generate_documentation, repo.id, job.id)
    return {"status": "queued"}
