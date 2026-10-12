"""Server-side error responses: always JSON, never internal details or submitted secrets."""

from conftest import login

import rag_backend.main as main
from rag_backend.api import routes


class ExplodingLLM:
    def answer_question(self, query, contexts):
        raise RuntimeError("password=hunter2 at postgresql://admin@db:5432 /srv/app/secret.py")


async def test_unexpected_error_returns_generic_json(client, users) -> None:
    headers = await login(client, "alice")
    await client.post(
        "/api/v1/documents/ingest", headers=headers, files={"file": ("a.txt", b"site diary")}
    )
    main.app.dependency_overrides[routes.get_llm_service] = ExplodingLLM

    response = await client.post("/api/v1/query", headers=headers, json={"query": "site diary"})
    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {"detail": main.INTERNAL_ERROR_MESSAGE}
    for secret in ("hunter2", "postgresql", "secret.py", "Traceback"):
        assert secret not in response.text


async def test_validation_errors_do_not_echo_submitted_values(client, users) -> None:
    response = await client.post(
        "/api/v1/auth/login", json={"username": "bad name", "password": "my-secret-password"}
    )
    assert response.status_code == 422
    assert "my-secret-password" not in response.text
    detail = response.json()["detail"]
    assert isinstance(detail, list)
    assert set(detail[0]) == {"loc", "msg", "type"}

    response = await client.post("/api/v1/auth/login", json={"password": "my-secret-password"})
    assert response.status_code == 422
    assert "my-secret-password" not in response.text


class FakeSession:
    def __init__(self, fail: bool) -> None:
        self.fail = fail

    async def __aenter__(self):
        if self.fail:
            raise ConnectionError("could not connect to postgresql://user:pass@db")
        return self

    async def __aexit__(self, *args):
        return False

    async def execute(self, statement):
        return None


class FakeVectorStore:
    def __init__(self, fail: bool) -> None:
        self.fail = fail

    def ping(self) -> None:
        if self.fail:
            raise ConnectionError("qdrant down")


async def check_health(client, monkeypatch, db_fails: bool, qdrant_fails: bool):
    monkeypatch.setattr(main, "SessionLocal", lambda: FakeSession(db_fails))
    monkeypatch.setattr(main, "get_vector_store_service", lambda: FakeVectorStore(qdrant_fails))
    return await client.get("/health")


async def test_health_all_ok(client, monkeypatch) -> None:
    response = await check_health(client, monkeypatch, db_fails=False, qdrant_fails=False)
    assert response.status_code == 200
    assert response.json() == {"status": "healthy", "database": "ok", "vector_store": "ok"}


async def test_health_postgres_unavailable(client, monkeypatch) -> None:
    response = await check_health(client, monkeypatch, db_fails=True, qdrant_fails=False)
    assert response.status_code == 503
    assert response.json() == {"status": "unhealthy", "database": "unavailable", "vector_store": "ok"}
    assert "pass@db" not in response.text


async def test_health_qdrant_unavailable(client, monkeypatch) -> None:
    response = await check_health(client, monkeypatch, db_fails=False, qdrant_fails=True)
    assert response.status_code == 503
    assert response.json() == {"status": "unhealthy", "database": "ok", "vector_store": "unavailable"}
