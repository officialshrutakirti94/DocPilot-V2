import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.main import Job, KnowledgeChunk, Repository, User, app, build_documentation, chunk_knowledge, engine, serializer


def test_health() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_documentation_contains_repository_evidence() -> None:
    documentation = build_documentation(
        "example/project",
        "main",
        "abc123",
        ["README.md", "src/main.py", "src/routes.py", "pyproject.toml"],
        {"README.md": "# Example project\n\nA useful project.", "src/routes.py": "app.get('/health')"},
    )
    assert "# example/project" in documentation
    assert "`abc123`" in documentation
    assert "`GET /health`" in documentation
    assert "`pyproject.toml`" in documentation


def test_knowledge_chunks_include_tree_and_source() -> None:
    chunks = chunk_knowledge(["README.md", "src/main.py"], {"README.md": "Project", "src/main.py": "print('ok')"})
    assert chunks[0][1] == "structure"
    assert any(path == "src/main.py" and kind == "source" for path, kind, _ in chunks)


def test_connect_repository_creates_job() -> None:
    github_id = f"test-user-{uuid.uuid4().hex}"
    repository_github_id = f"test-repository-{uuid.uuid4().hex}"
    with Session(engine) as db:
        user = User(github_id=github_id, login="connect-test", access_token="test-token")
        db.add(user)
        db.commit()
        db.refresh(user)
        user_id = user.id

    try:
        token = serializer.dumps({"user_id": user_id})
        response = TestClient(app).post(
            "/api/repositories",
            json={"github_id": repository_github_id, "full_name": "example/connect-test", "default_branch": "main"},
            cookies={"docpilot_session": token},
        )
        assert response.status_code == 200
        assert response.json()["full_name"] == "example/connect-test"
    finally:
        with Session(engine) as db:
            repository_ids = [repo.id for repo in db.query(Repository).filter(Repository.user_id == user_id).all()]
            db.query(Job).filter(Job.repository_id.in_(repository_ids)).delete(synchronize_session=False)
            db.query(Repository).filter(Repository.user_id == user_id).delete(synchronize_session=False)
            db.query(User).filter(User.id == user_id).delete(synchronize_session=False)
            db.commit()
