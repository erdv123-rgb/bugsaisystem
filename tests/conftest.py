import hashlib
import math
import os
import re

# Settings are read at import time (rag_backend.database.postgres builds the engine on
# import). Set every value explicitly so tests never use the developer's real .env
# (environment variables take precedence over .env) and never need real services.
os.environ.update(
    {
        "APP_ENV": "development",
        "API_KEY": "",
        "AUTH_SECRET_KEY": "test-auth-secret-key-for-unit-tests",
        "SESSION_TTL_HOURS": "1",
        "CORS_ORIGINS": "",
        "MAX_UPLOAD_SIZE_MB": "1",
        "ALLOWED_FILE_TYPES": "pdf,docx,doc,txt,pptx,xlsx,csv,jpg,jpeg,png",
        "DATABASE_URL": "postgresql+asyncpg://test:test@localhost:5432/test",
        "QDRANT_URL": "http://localhost:6333",
        "QDRANT_API_KEY": "",
        "GOOGLE_API_KEY": "test",
        "COHERE_API_KEY": "test",
        # Fake Google OAuth client: the Google token endpoint is replaced in tests.
        "GOOGLE_CLIENT_ID": "test-client-id.apps.googleusercontent.com",
        "GOOGLE_CLIENT_SECRET": "test-google-client-secret",
        "GOOGLE_REDIRECT_URI": "http://localhost:3000/api/auth/google/callback",
        # The sender of the memorandum letters.
        "ECO_OFFICE_NAME": "Engineering and Construction Office",
        "ECO_OFFICIAL_EMAIL": "eco@example.edu.ph",
        # Stage 7: the real lockout values; rate limits high enough for any other test
        # (test_security.py lowers them where they are tested).
        "LOCKOUT_MAX_ATTEMPTS": "5",
        "LOCKOUT_SECONDS": "30",
        "LOGIN_RATE_LIMIT_PER_MINUTE": "10000",
        "API_RATE_LIMIT_PER_MINUTE": "100000",
        "AUDIT_RETENTION_DAYS": "365",
    }
)

import httpx  # noqa: E402
import pytest  # noqa: E402
from qdrant_client import QdrantClient  # noqa: E402
from sqlalchemy import event  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from rag_backend.api import routes  # noqa: E402
from rag_backend.database.postgres import Base, get_db_session, get_session_factory  # noqa: E402
from rag_backend.database.repositories import UserRepository  # noqa: E402
from rag_backend.main import app  # noqa: E402
from rag_backend.services import security  # noqa: E402
from rag_backend.services.auth_service import hash_password  # noqa: E402
from rag_backend.services.vector_store_service import QdrantVectorStoreService  # noqa: E402
from rag_backend.services.weather_service import OpenMeteoClient  # noqa: E402


def _offline(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("Tests never call Open-Meteo; use the weather fixture.")


async def _no_retry_wait(_seconds: float) -> None:
    return None  # the weather client's retry pause, skipped in tests

PASSWORDS = {"alice": "alice-password-123", "bob": "bob-password-456"}
ROLES = {"alice": "site_engineer", "bob": "manager"}


class FakeEmbeddingService:
    """Stands in for Gemini embeddings: deterministic bag-of-words vectors."""

    dimensions = 64

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        for word in re.findall(r"\w+", text.lower()):
            vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % self.dimensions] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]

    def embed_texts(self, chunks: list[str]) -> list[list[float]]:
        return [self._vector(chunk) for chunk in chunks]

    def embed_query(self, query: str) -> list[float]:
        return self._vector(query)


class FakeReranker:
    """Stands in for Cohere: keeps the retrieval order."""

    def rerank(self, query: str, documents: list[str], top_n: int = 5) -> list[dict]:
        return [{"index": i, "score": 1.0} for i in range(min(top_n, len(documents)))]


def real_model_replying(response, model: str = "gemini-3.5-flash") -> tuple:
    """The real LangChain model (no network) for a gemini-3.x name, whose Gemini client records
    each request and answers with the given response."""
    from rag_backend.services.llm_service import single_attempt_chat_model

    class Client:
        def __init__(self) -> None:
            self.requests = []

        def generate_content(self, request=None, **options):
            self.requests.append(request)
            return response

    llm = single_attempt_chat_model(model=model, api_key="fake-key", timeout_seconds=115)
    llm.client._client = Client()
    return llm, llm.client._client


def gemini_reply(*, text: str = "", call: dict | None = None, finish: str = "STOP"):
    """A Gemini response with one part: a function call, or plain text."""
    import google.ai.generativelanguage_v1beta as glm

    part = glm.Part(function_call=glm.FunctionCall(name=call["name"], args=call["args"])) if call else glm.Part(text=text)
    return glm.GenerateContentResponse(candidates=[glm.Candidate(
        content=glm.Content(parts=[part], role="model"), finish_reason=getattr(glm.Candidate.FinishReason, finish), index=0,
    )])


class RecordingProjectIndexer:
    """Stands in for the project_records indexer (Stage 3): records which projects were re-indexed."""

    def __init__(self) -> None:
        self.synced: list[str] = []

    async def sync_quietly(self, project_id) -> None:
        self.synced.append(str(project_id))


@pytest.fixture(autouse=True)
def reset_rate_limits():
    # The limiters are in memory and shared by the app: every test starts with empty counts.
    security.sign_in_limiter.reset()
    security.api_limiter.reset()
    yield


@pytest.fixture
async def session_factory(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")

    # SQLite ignores foreign keys unless asked, PostgreSQL never does: enforce them on every
    # connection so insert and delete order problems fail here, not only in production.
    @event.listens_for(engine.sync_engine, "connect")
    def enforce_foreign_keys(dbapi_connection, _record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def users(session_factory):
    """Create the accounts used in tests: alice (site_engineer) and bob (manager)."""
    async with session_factory() as session:
        repository = UserRepository(session)
        for username, password in PASSWORDS.items():
            await repository.create_user(username, hash_password(password), role=ROLES[username])
    return PASSWORDS


@pytest.fixture
def vector_store():
    return QdrantVectorStoreService(client=QdrantClient(":memory:"))


@pytest.fixture
async def client(session_factory, vector_store):
    async def test_db_session():
        async with session_factory() as session:
            yield session

    offline_weather = OpenMeteoClient(transport=httpx.MockTransport(_offline), sleep=_no_retry_wait)
    app.dependency_overrides = {
        get_db_session: test_db_session,
        get_session_factory: lambda: session_factory,
        routes.get_embedding_service: FakeEmbeddingService,
        routes.get_vector_store_service: lambda: vector_store,
        routes.get_rerank_service: FakeReranker,
        # The dashboard Alerts check every project's forecast: offline unless a test mocks it.
        routes.get_weather_client: lambda: offline_weather,
    }
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client
    app.dependency_overrides = {}


async def audit_log(session_factory, *actions: str) -> list[tuple]:
    """(action, actor, target_id, details) of the audit entries with these actions, oldest first."""
    from sqlalchemy import select

    from rag_backend.database.models import AuditLogEntry

    async with session_factory() as session:
        result = await session.execute(
            select(AuditLogEntry).where(AuditLogEntry.action.in_(actions)).order_by(AuditLogEntry.created_at, AuditLogEntry.id)
        )
        return [(e.action, e.actor, e.target_id, e.details) for e in result.scalars().all()]


async def login(client: httpx.AsyncClient, username: str, password: str | None = None) -> dict:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password or PASSWORDS[username]},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}



async def add_swa(session_factory, project_id, as_of, shares: dict[str, float], total: float, *, filename: str = "swa.xlsx", by: str = "ana") -> None:
    """Save an uploaded SWA directly (the actual progress comes only from SWAs, as encoded): each
    PERT-CPM activity's % on it (by activity code) and its printed total % to date. The rows use
    the activities' item No. (else the code), as boq_items() does, so activity_shares() finds them."""
    import uuid
    from datetime import date as _date

    from sqlalchemy import select

    from rag_backend.database.models import ProjectActivity, SwaUpload

    project = uuid.UUID(str(project_id))
    day = as_of if isinstance(as_of, _date) else _date.fromisoformat(str(as_of))
    async with session_factory() as session:
        activities = (await session.execute(select(ProjectActivity).where(ProjectActivity.project_id == project))).scalars().all()
        item_no = {activity.code: activity.item_no or activity.code for activity in activities}
        rows = [{"kind": "item", "item_no": item_no.get(code, code), "percent_done": percent} for code, percent in shares.items()]
        session.add(SwaUpload(
            project_id=project, as_of=day, filename=filename, file_hash=hashlib.sha256(f"{project}{day}{filename}".encode()).hexdigest(),
            content={"rows": rows, "printed": {"total_to_date": total}, "computed": {"actual_percent": total}}, actual_percent=total, uploaded_by=by,
        ))
        await session.commit()
