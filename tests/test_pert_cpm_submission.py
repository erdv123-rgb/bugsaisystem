"""A manager creates a project together with its PERT-CPM file (project + baseline, with the
creating manager as its first member)."""

import pytest
from sqlalchemy import func, select, text

from rag_backend.api import routes
from rag_backend.database.models import DocumentMetadata, Project, ProjectMember, StoredFile
from rag_backend.database.repositories import ProjectRepository
from rag_backend.main import app
from rag_backend.services.document_storage import DocumentStorage

from conftest import RecordingProjectIndexer, audit_log

# maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending.
from test_project_members import people  # noqa: F401

PDF = b"%PDF-1.7\n% contractor PERT-CPM\n1 0 obj << >> endobj\n%%EOF\n"
DETAILS = {
    "project_code": "PRJ-PERT-1",
    "name": "Science Building Phase 1",
    "location": "Tuguegarao City, Cagayan",
    "start_date": "2026-01-05",
    "end_date": "2026-12-20",
    "latitude": "17.6132",
    "longitude": "121.7270",
}


@pytest.fixture
def storage(client, session_factory, tmp_path):
    files = DocumentStorage(session_factory, legacy_root=tmp_path / "document-files")
    app.dependency_overrides[routes.get_document_storage] = lambda: files
    return files


@pytest.fixture
def no_ai_pipeline(client, monkeypatch):
    """Fail the test if the submission is parsed (OCR), embedded or indexed into the personal
    document collection. Re-indexing the project's records into project_records afterwards is
    expected (Stage 3), so the project indexer is a fake that records the request."""

    def forbidden(*_args, **_kwargs):
        pytest.fail("The PERT-CPM upload must not be embedded (the project records are indexed separately).")

    indexer = RecordingProjectIndexer()
    app.dependency_overrides[routes.get_project_indexer] = lambda: indexer
    app.dependency_overrides[routes.get_embedding_service] = forbidden
    return indexer


async def submit(client, headers, details=DETAILS, filename="pert-cpm.pdf", content=PDF, include_file=True):
    files = {"file": (filename, content)} if include_file else None
    return await client.post("/api/v1/projects/pert-cpm", headers=headers, data=details, files=files)


async def counts(session_factory) -> tuple[int, int, int]:
    async with session_factory() as session:
        total = lambda model: session.execute(select(func.count()).select_from(model))  # noqa: E731
        return tuple([(await total(model)).scalar_one() for model in (Project, ProjectMember, DocumentMetadata)])


async def stored(storage: DocumentStorage) -> list[bytes]:
    """The contents of the stored files (the stored_files table), oldest first."""
    async with storage.session_factory() as session:
        return list((await session.execute(select(StoredFile.content).order_by(StoredFile.created_at))).scalars())


async def test_a_manager_creates_a_project_with_its_pert_cpm(client, people, storage, no_ai_pipeline, vector_store, session_factory) -> None:  # noqa: F811
    # No project and no assignment exist beforehand, and nobody approves the submission.
    assert await counts(session_factory) == (0, 0, 0)

    response = await submit(client, people["headers"]["ana"])

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["project_code"] == "PRJ-PERT-1"
    assert body["name"] == "Science Building Phase 1"
    assert body["location"] == "Tuguegarao City, Cagayan"
    assert (body["latitude"], body["longitude"]) == (17.6132, 121.727)
    assert body["status"] == "planning"
    assert body["pert_cpm"]["filename"] == "pert-cpm.pdf"
    assert body["pert_cpm"]["uploaded_by"] == "ana"

    async with session_factory() as session:
        [project] = (await session.execute(select(Project))).scalars().all()
        members = (await session.execute(select(ProjectMember))).scalars().all()
        [document] = (await session.execute(select(DocumentMetadata))).scalars().all()
    assert str(project.id) == body["id"]
    # The creating manager is the first member (saved with the project); the others are added afterwards.
    assert [(member.project_id, str(member.user_id)) for member in members] == [(project.id, people["ids"]["ana"])]
    assert document.project_id == project.id and document.document_type == "pert_cpm"
    assert await stored(storage) == [PDF]  # original file, unchanged
    assert no_ai_pipeline.synced == [body["id"]]  # the project's records are re-indexed
    assert await audit_log(session_factory, "project_created", "pert_cpm_uploaded") == [
        ("project_created", "ana", body["id"], {"project_code": "PRJ-PERT-1"}),
        ("pert_cpm_uploaded", "ana", body["id"], {"project_code": "PRJ-PERT-1", "filename": "pert-cpm.pdf", "kind": "baseline"}),
    ]


async def test_the_project_and_its_baseline_are_saved_with_foreign_keys_enforced(client, people, storage, session_factory) -> None:  # noqa: F811
    # Regression: the baseline document references the project, so the project must be inserted
    # first. SQLite only checks that with PRAGMA foreign_keys=ON (as PostgreSQL always does).
    async with session_factory() as session:
        assert (await session.execute(text("PRAGMA foreign_keys"))).scalar_one() == 1

    created = await submit(client, people["headers"]["ana"])
    assert created.status_code == 201, created.text
    assert created.json()["pert_cpm"]["filename"] == "pert-cpm.pdf"
    async with session_factory() as session:
        [document] = (await session.execute(select(DocumentMetadata))).scalars().all()
    assert str(document.project_id) == created.json()["id"]

    again = await submit(client, people["headers"]["ana"], {**DETAILS, "name": "Same code"}, content=PDF + b"% again")
    assert again.status_code == 409
    assert again.json()["detail"] == "A project with this project code already exists."
    assert await counts(session_factory) == (1, 1, 1)  # project, its creator's membership, baseline


async def test_the_assigned_contractor_can_open_the_new_project(client, people, storage) -> None:  # noqa: F811
    project_id = (await submit(client, people["headers"]["ana"])).json()["id"]
    pedro = people["headers"]["pedro"]
    assert (await client.get(f"/api/v1/projects/{project_id}", headers=pedro)).status_code == 404  # not a member yet
    added = await client.post(f"/api/v1/projects/{project_id}/members", json={"user_id": people["ids"]["pedro"]}, headers=people["headers"]["ana"])
    assert added.status_code == 201, added.text

    assert [project["id"] for project in (await client.get("/api/v1/projects/me", headers=pedro)).json()] == [project_id]
    detail = (await client.get(f"/api/v1/projects/{project_id}", headers=pedro)).json()
    assert detail["name"] == "Science Building Phase 1" and detail["pert_cpm"]["content_type"] == "application/pdf"
    file = await client.get(f"/api/v1/projects/{project_id}/pert-cpm/file", headers=pedro)
    assert file.status_code == 200 and file.content == PDF


async def test_each_submission_creates_its_own_project(client, people, storage, session_factory) -> None:  # noqa: F811
    ana = people["headers"]["ana"]
    ids = []
    for index, content in enumerate([PDF, PDF + b"% B", PDF + b"% C"]):
        response = await submit(client, ana, {**DETAILS, "project_code": f"PRJ-{index}", "name": f"Project {index}"}, content=content)
        assert response.status_code == 201, response.text
        ids.append(response.json()["id"])

    assert len(set(ids)) == 3
    assert await counts(session_factory) == (3, 3, 3)
    for project_id, content in zip(ids, [PDF, PDF + b"% B", PDF + b"% C"]):
        assert (await client.get(f"/api/v1/projects/{project_id}/pert-cpm/file", headers=ana)).content == content


async def test_duplicate_project_code_is_rejected_without_changes(client, people, storage, session_factory) -> None:  # noqa: F811
    first = await submit(client, people["headers"]["ana"])

    second = await submit(client, people["headers"]["ana"], {**DETAILS, "name": "Other"}, content=PDF + b"% other")

    assert second.status_code == 409
    assert second.json()["detail"] == "A project with this project code already exists."
    assert await counts(session_factory) == (1, 1, 1)  # project, its creator's membership, baseline
    assert await stored(storage) == [PDF]
    assert (await client.get(f"/api/v1/projects/{first.json()['id']}", headers=people["headers"]["ana"])).json()["name"] == DETAILS["name"]


async def test_code_taken_at_the_last_moment_leaves_nothing_behind(client, people, storage, session_factory, monkeypatch) -> None:  # noqa: F811
    await submit(client, people["headers"]["ana"])

    # Simulate another submission taking the code between the check and the save.
    async def not_found(self, project_code):
        return None

    monkeypatch.setattr(ProjectRepository, "get_project_by_code", not_found)
    response = await submit(client, people["headers"]["ana"], content=PDF + b"% race")

    assert response.status_code == 409
    assert await counts(session_factory) == (1, 1, 1)  # project, its creator's membership, baseline
    assert await stored(storage) == [PDF]  # the second file was removed again


async def test_storage_failure_creates_no_project(client, people, storage, session_factory, monkeypatch) -> None:  # noqa: F811
    async def broken(self, key, content):
        raise OSError("database full")

    monkeypatch.setattr(DocumentStorage, "save", broken)
    response = await submit(client, people["headers"]["ana"])

    assert response.status_code == 500
    assert await counts(session_factory) == (0, 0, 0)


@pytest.mark.parametrize(
    "change",
    [
        {"name": ""}, {"project_code": "   "}, {"location": ""}, {"start_date": ""}, {"end_date": ""},
        {"end_date": "2026-01-04"}, {"latitude": "95"}, {"longitude": "east"}, {"status": "paused"},
    ],
    ids=["name", "code", "location", "start", "end", "end-before-start", "latitude", "longitude", "status"],
)
async def test_invalid_project_details_create_nothing(client, people, storage, session_factory, change) -> None:  # noqa: F811
    response = await submit(client, people["headers"]["ana"], {**DETAILS, **change})

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)
    assert await counts(session_factory) == (0, 0, 0)
    assert await stored(storage) == []


@pytest.mark.parametrize(
    ("filename", "content", "status"),
    [("plan.exe", b"MZ", 400), ("plan.pdf", b"not a pdf", 400), ("plan.pdf", b"", 400)],
    ids=["type-not-allowed", "content-mismatch", "empty"],
)
async def test_invalid_file_creates_nothing(client, people, storage, session_factory, filename, content, status) -> None:  # noqa: F811
    response = await submit(client, people["headers"]["ana"], filename=filename, content=content)
    assert response.status_code == status
    assert await counts(session_factory) == (0, 0, 0)
    assert await stored(storage) == []


async def test_file_is_required(client, people, storage, session_factory) -> None:  # noqa: F811
    response = await submit(client, people["headers"]["ana"], include_file=False)
    assert response.status_code == 422
    assert await counts(session_factory) == (0, 0, 0)


@pytest.mark.parametrize("username", ["maria", "pedro", "juan", "nobody"])
async def test_only_managers_create_projects_with_a_pert_cpm(client, people, storage, session_factory, username) -> None:  # noqa: F811
    response = await submit(client, people["headers"][username])
    assert response.status_code == 403
    assert await counts(session_factory) == (0, 0, 0)


async def test_requires_sign_in(client, storage) -> None:
    assert (await submit(client, {})).status_code == 401


async def test_project_access_after_submission(client, people, storage) -> None:  # noqa: F811
    project_id = (await submit(client, people["headers"]["ana"])).json()["id"]
    path = f"/api/v1/projects/{project_id}"

    # Managers monitor every project; site engineers and contractors need membership; the admin
    # (accounts only) and pending users have no project access.
    assert (await client.get(path, headers=people["headers"]["ana"])).status_code == 200
    for username in ("juan", "pedro"):
        assert (await client.get(path, headers=people["headers"][username])).status_code == 404, username
    for username in ("maria", "nobody"):
        assert (await client.get(path, headers=people["headers"][username])).status_code == 403, username

    # Existing project assignment adds a site engineer, who can then monitor it.
    added = await client.post(f"{path}/members", json={"user_id": people["ids"]["juan"]}, headers=people["headers"]["ana"])
    assert added.status_code == 201
    assert (await client.get(f"{path}/pert-cpm/file", headers=people["headers"]["juan"])).content == PDF


async def test_another_contractor_cannot_open_the_project(client, people, storage, session_factory) -> None:  # noqa: F811
    from conftest import login
    from rag_backend.database.repositories import UserRepository
    from rag_backend.services.auth_service import hash_password

    async with session_factory() as session:
        await UserRepository(session).create_user("carlos", hash_password("contractor-two-pw"), role="contractor")
    carlos = await login(client, "carlos", "contractor-two-pw")
    project_id = (await submit(client, people["headers"]["ana"])).json()["id"]
    await client.post(f"/api/v1/projects/{project_id}/members", json={"user_id": people["ids"]["pedro"]}, headers=people["headers"]["ana"])

    assert (await client.get(f"/api/v1/projects/{project_id}", headers=carlos)).status_code == 404
    assert (await client.get(f"/api/v1/projects/{project_id}/pert-cpm/file", headers=carlos)).status_code == 404
    assert (await client.get("/api/v1/projects/me", headers=carlos)).json() == []
