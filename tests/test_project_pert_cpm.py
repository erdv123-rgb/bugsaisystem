"""PERT-CPM as the project's baseline: one per project, viewable by the project's users."""

import io
import uuid
import zipfile

import pytest
from sqlalchemy import select

from rag_backend.api import routes
from rag_backend.database.models import DocumentMetadata
from rag_backend.main import app
from rag_backend.services.document_storage import DocumentStorage

from conftest import RecordingProjectIndexer

# maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending.
from test_project_members import create_project, people  # noqa: F401

PDF = b"%PDF-1.7\n% contractor PERT-CPM baseline\n1 0 obj << >> endobj\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture
def storage(client, tmp_path):
    files = DocumentStorage(tmp_path / "document-files")
    app.dependency_overrides[routes.get_document_storage] = lambda: files
    return files


@pytest.fixture
def no_ai_pipeline(client, monkeypatch):
    """Fail the test if a PERT-CPM upload is parsed, embedded or indexed into the personal
    document collection. Re-indexing the project's records into project_records afterwards is
    expected (Stage 3), so the project indexer is a fake that records the request."""

    def forbidden(*_args, **_kwargs):
        pytest.fail("The PERT-CPM must not be parsed, embedded or indexed into the personal documents.")

    indexer = RecordingProjectIndexer()
    app.dependency_overrides[routes.get_project_indexer] = lambda: indexer
    app.dependency_overrides[routes.get_parser_service] = forbidden
    app.dependency_overrides[routes.get_embedding_service] = forbidden
    monkeypatch.setattr(routes, "DocumentIngestionService", forbidden)
    return indexer


async def assign(client, people, project_id: str, username: str) -> None:  # noqa: F811
    response = await client.post(
        f"/api/v1/projects/{project_id}/members", json={"user_id": people["ids"][username]}, headers=people["headers"]["ana"]
    )
    assert response.status_code == 201, response.text


async def upload(client, headers, project_id: str, filename="pert-cpm.pdf", content=PDF):
    return await client.post(
        f"/api/v1/projects/{project_id}/documents",
        headers=headers,
        data={"document_type": "pert_cpm"},
        files={"file": (filename, content)},
    )


@pytest.fixture
async def project_id(client, people):  # noqa: F811
    project = await create_project(client, people["headers"]["ana"], "PRJ-BASE")
    await assign(client, people, project, "pedro")
    await assign(client, people, project, "juan")
    return project


async def test_upload_is_stored_unchanged_without_parsing_embedding_or_indexing(client, people, project_id, storage, no_ai_pipeline, vector_store, session_factory) -> None:  # noqa: F811
    response = await upload(client, people["headers"]["ana"], project_id)

    assert response.status_code == 201, response.text
    async with session_factory() as session:
        [document] = (await session.execute(select(DocumentMetadata))).scalars().all()
    assert document.document_type == "pert_cpm"
    assert str(document.project_id) == project_id
    assert (storage.root / document.storage_key).read_bytes() == PDF
    assert not vector_store.collection_exists()  # not indexed into the personal documents
    assert no_ai_pipeline.synced == [project_id]  # the project's records are re-indexed


async def test_a_project_keeps_its_first_baseline(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    assert (await upload(client, people["headers"]["ana"], project_id)).status_code == 201

    second = await upload(client, people["headers"]["ana"], project_id, filename="revised.pdf", content=PDF + b"% revised")

    assert second.status_code == 409
    assert "already has a PERT-CPM baseline" in second.json()["detail"]
    async with session_factory() as session:
        documents = (await session.execute(select(DocumentMetadata))).scalars().all()
    assert [document.filename for document in documents] == ["pert-cpm.pdf"]
    assert [path.read_bytes() for path in storage.root.rglob("*") if path.is_file()] == [PDF]


async def test_the_projects_contractor_cannot_upload(client, people, project_id, storage) -> None:  # noqa: F811
    # pedro is a member of the project, but contractors only view it.
    response = await upload(client, people["headers"]["pedro"], project_id)

    assert response.status_code == 403
    assert not storage.root.exists() or not any(path.is_file() for path in storage.root.rglob("*"))


async def test_the_manager_uploads_to_the_chosen_project(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    second = await create_project(client, people["headers"]["ana"], "PRJ-SECOND")

    response = await upload(client, people["headers"]["ana"], second)

    assert response.status_code == 201
    assert response.json()["project_id"] == second
    detail = (await client.get(f"/api/v1/projects/{project_id}", headers=people["headers"]["pedro"])).json()
    assert detail["pert_cpm"] is None  # the other project is untouched


async def test_the_admin_sees_no_project_details_or_files(client, people, project_id, storage) -> None:  # noqa: F811
    assert (await upload(client, people["headers"]["ana"], project_id)).status_code == 201
    maria = people["headers"]["maria"]
    assert (await client.get(f"/api/v1/projects/{project_id}", headers=maria)).status_code == 403
    assert (await client.get(f"/api/v1/projects/{project_id}/pert-cpm/file", headers=maria)).status_code == 403


@pytest.mark.parametrize("username", ["ana", "juan", "pedro"])
async def test_project_users_see_project_details_and_baseline(client, people, project_id, storage, username) -> None:  # noqa: F811
    before = await client.get(f"/api/v1/projects/{project_id}", headers=people["headers"][username])
    assert before.status_code == 200
    assert before.json()["pert_cpm"] is None
    assert before.json()["project_code"] == "PRJ-BASE"

    assert (await upload(client, people["headers"]["ana"], project_id)).status_code == 201

    detail = (await client.get(f"/api/v1/projects/{project_id}", headers=people["headers"][username])).json()
    assert detail["pert_cpm"]["filename"] == "pert-cpm.pdf"
    assert detail["pert_cpm"]["content_type"] == "application/pdf"
    assert detail["pert_cpm"]["uploaded_by"] == "ana"
    assert detail["pert_cpm"]["size_bytes"] == len(PDF)

    file = await client.get(f"/api/v1/projects/{project_id}/pert-cpm/file", headers=people["headers"][username])
    assert file.status_code == 200
    assert file.content == PDF
    assert file.headers["content-type"] == "application/pdf"
    assert file.headers["content-disposition"].startswith("inline")
    assert file.headers["x-content-type-options"] == "nosniff"


async def test_non_members_cannot_see_the_project_or_its_baseline(client, people, project_id, storage) -> None:  # noqa: F811
    await upload(client, people["headers"]["ana"], project_id)
    rosa = people["headers"]["rosa"]  # a site engineer who is not a member

    assert (await client.get(f"/api/v1/projects/{project_id}", headers=rosa)).status_code == 404
    assert (await client.get(f"/api/v1/projects/{project_id}/pert-cpm/file", headers=rosa)).status_code == 404


async def test_pending_and_signed_out_users_cannot_see_projects(client, people, project_id, storage) -> None:  # noqa: F811
    await upload(client, people["headers"]["ana"], project_id)
    for path in (f"/api/v1/projects/{project_id}", f"/api/v1/projects/{project_id}/pert-cpm/file"):
        assert (await client.get(path, headers=people["headers"]["nobody"])).status_code == 403
        assert (await client.get(path)).status_code == 401


async def test_missing_baseline_and_unknown_project(client, people, project_id, storage) -> None:  # noqa: F811
    ana = people["headers"]["ana"]
    missing = await client.get(f"/api/v1/projects/{project_id}/pert-cpm/file", headers=ana)
    assert missing.status_code == 404
    assert missing.json()["detail"] == "This project has no PERT-CPM baseline yet."
    assert (await client.get(f"/api/v1/projects/{uuid.uuid4()}", headers=ana)).status_code == 404


async def test_image_opens_in_the_browser_and_office_files_download(client, people, project_id, storage) -> None:  # noqa: F811
    await upload(client, people["headers"]["ana"], project_id, filename="pert-cpm.png", content=PNG)
    image = await client.get(f"/api/v1/projects/{project_id}/pert-cpm/file", headers=people["headers"]["juan"])
    assert image.headers["content-type"] == "image/png"
    assert image.headers["content-disposition"].startswith("inline")
    assert image.content == PNG

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")
    second = await create_project(client, people["headers"]["ana"], "PRJ-XLSX")
    await assign(client, people, second, "pedro")
    assert (await upload(client, people["headers"]["ana"], second, filename="pert-cpm.xlsx", content=buffer.getvalue())).status_code == 201
    sheet = await client.get(f"/api/v1/projects/{second}/pert-cpm/file", headers=people["headers"]["pedro"])
    assert sheet.headers["content-disposition"].startswith("attachment")
    assert sheet.content == buffer.getvalue()


async def test_another_user_cannot_delete_the_managers_pert_cpm(client, people, project_id, storage) -> None:  # noqa: F811
    file_id = (await upload(client, people["headers"]["ana"], project_id)).json()["file_id"]
    response = await client.delete(f"/api/v1/documents/{file_id}", headers=people["headers"]["juan"])
    assert response.status_code == 404
    assert (await client.get(f"/api/v1/projects/{project_id}/pert-cpm/file", headers=people["headers"]["pedro"])).content == PDF
