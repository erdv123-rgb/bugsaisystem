"""Project documents: the manager's PERT-CPM baseline upload (original file stored, never parsed)."""

import uuid

import pytest
from sqlalchemy import func, select

from rag_backend.api import routes
from rag_backend.database.models import DocumentMetadata, ManagerAlert
from rag_backend.main import app
from rag_backend.services.document_storage import DocumentStorage

# Reuse the accounts and helpers of the project-assignment tests:
# maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending.
from test_project_members import create_project, people  # noqa: F401

PDF = b"%PDF-1.4\n% PERT-CPM schedule\n%%EOF\n"


@pytest.fixture
def storage(client, tmp_path):
    files = DocumentStorage(tmp_path / "document-files")
    app.dependency_overrides[routes.get_document_storage] = lambda: files
    return files


async def assign(client, people, project_id: str, username: str) -> None:  # noqa: F811
    response = await client.post(
        f"/api/v1/projects/{project_id}/members",
        json={"user_id": people["ids"][username]},
        headers=people["headers"]["ana"],
    )
    assert response.status_code == 201, response.text


async def upload_pert(client, headers, project_id: str, *, filename="pert-cpm.pdf", content=PDF, document_type="pert_cpm"):
    data = {} if document_type is None else {"document_type": document_type}
    return await client.post(
        f"/api/v1/projects/{project_id}/documents",
        headers=headers,
        data=data,
        files={"file": (filename, content)},
    )


async def document_rows(session_factory) -> list[DocumentMetadata]:
    async with session_factory() as session:
        return list((await session.execute(select(DocumentMetadata))).scalars().all())


def stored_files(storage: DocumentStorage) -> list:
    return [path for path in storage.root.rglob("*") if path.is_file()] if storage.root.exists() else []


@pytest.fixture
async def project_id(client, people):  # noqa: F811
    project = await create_project(client, people["headers"]["ana"], "PRJ-PERT")
    await assign(client, people, project, "pedro")
    return project


async def test_a_manager_uploads_the_baseline_of_a_project_created_without_one(client, people, project_id, storage, session_factory, vector_store) -> None:  # noqa: F811
    response = await upload_pert(client, people["headers"]["ana"], project_id)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["filename"] == "pert-cpm.pdf"
    assert body["project_id"] == project_id
    assert body["project_code"] == "PRJ-PERT"
    assert body["project_name"] == "Project PRJ-PERT"
    assert body["document_type"] == "pert_cpm"
    assert body["size_bytes"] == len(PDF)
    assert body["uploaded_by"] == "ana"  # managers open every project: no membership needed

    # Associated with the manager, the selected project and the PERT-CPM type.
    [row] = await document_rows(session_factory)
    assert str(row.file_id) == body["file_id"]
    assert row.user_id == "ana"
    assert str(row.project_id) == project_id
    assert row.document_type == "pert_cpm"
    assert row.size_bytes == len(PDF)
    assert row.storage_key == f"pert_cpm/{body['file_id']}.pdf"

    # The original file is kept byte for byte, and nothing was parsed or indexed.
    assert (storage.root / row.storage_key).read_bytes() == PDF
    assert not vector_store.collection_exists()
    # The manager is the uploader, so no "PERT-CPM uploaded" alert is created.
    async with session_factory() as session:
        assert (await session.execute(select(func.count()).select_from(ManagerAlert))).scalar_one() == 0


async def test_a_second_baseline_is_refused(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    assert (await upload_pert(client, people["headers"]["ana"], project_id)).status_code == 201
    response = await upload_pert(client, people["headers"]["ana"], project_id, content=PDF + b"% second")
    assert response.status_code == 409
    assert response.json()["detail"] == "This project already has a PERT-CPM baseline. Upload later changes as a revision."
    assert len(await document_rows(session_factory)) == 1
    assert [path.read_bytes() for path in stored_files(storage)] == [PDF]


async def test_unknown_project_gets_the_same_answer(client, people, project_id, storage) -> None:  # noqa: F811
    response = await upload_pert(client, people["headers"]["ana"], str(uuid.uuid4()))
    assert response.status_code == 404
    assert response.json()["detail"] == "Project not found."
    assert stored_files(storage) == []


@pytest.mark.parametrize("username", ["maria", "pedro", "juan", "nobody"])
async def test_only_managers_may_upload_pert_cpm(client, people, project_id, storage, session_factory, username) -> None:  # noqa: F811
    if username == "juan":
        await assign(client, people, project_id, "juan")  # a member, but not a manager
    # pedro (contractor) is a member of the project: view only.

    response = await upload_pert(client, people["headers"][username], project_id)

    assert response.status_code == 403
    assert await document_rows(session_factory) == []
    assert stored_files(storage) == []


async def test_requires_sign_in(client, project_id, storage) -> None:
    response = await upload_pert(client, {}, project_id)
    assert response.status_code == 401


@pytest.mark.parametrize("document_type", [None, "", "daily_logbook", "PERT_CPM"])
async def test_document_type_must_be_pert_cpm(client, people, project_id, storage, document_type) -> None:  # noqa: F811
    response = await upload_pert(client, people["headers"]["ana"], project_id, document_type=document_type)
    assert response.status_code == 422
    assert stored_files(storage) == []


async def test_file_is_required(client, people, project_id, storage) -> None:  # noqa: F811
    response = await client.post(
        f"/api/v1/projects/{project_id}/documents",
        headers=people["headers"]["ana"],
        data={"document_type": "pert_cpm"},
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("filename", "content", "status"),
    [
        ("schedule.exe", b"MZ binary", 400),  # type not allowed
        ("schedule.pdf", b"not a pdf at all", 400),  # content does not match the extension
        ("schedule.pdf", b"", 400),  # empty
        ("schedule.pdf", b"%PDF" + b"0" * (1024 * 1024 + 1), 413),  # over MAX_UPLOAD_SIZE_MB (1 MB in tests)
    ],
    ids=["type-not-allowed", "content-mismatch", "empty", "too-large"],
)
async def test_existing_file_validation_applies(client, people, project_id, storage, session_factory, filename, content, status) -> None:  # noqa: F811
    response = await upload_pert(client, people["headers"]["ana"], project_id, filename=filename, content=content)
    assert response.status_code == status
    assert await document_rows(session_factory) == []
    assert stored_files(storage) == []


async def test_the_baseline_cannot_be_deleted_from_the_document_workspace(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    file_id = (await upload_pert(client, people["headers"]["ana"], project_id)).json()["file_id"]
    # Not listed in the uploader's workspace, and the uploader cannot delete it there.
    assert (await client.get("/api/v1/documents", headers=people["headers"]["ana"])).json() == []
    response = await client.delete(f"/api/v1/documents/{file_id}", headers=people["headers"]["ana"])
    assert response.status_code == 409
    assert response.json()["detail"] == "This file belongs to a project and can only be managed from the project page."
    # Another user gets the same 404 as for a missing document.
    assert (await client.delete(f"/api/v1/documents/{file_id}", headers=people["headers"]["juan"])).status_code == 404
    # Project files are project data: the admin documents page neither lists nor deletes them.
    maria = people["headers"]["maria"]
    assert (await client.get("/api/v1/admin/documents", headers=maria)).json() == []
    assert (await client.delete(f"/api/v1/admin/documents/{file_id}", headers=maria)).status_code == 404
    overview = (await client.get("/api/v1/dashboards/admin", headers=maria)).json()["admin"]
    assert overview["documents_total"] == 0  # project files are not counted either

    assert len(stored_files(storage)) == 1
    async with session_factory() as session:
        assert (await session.execute(select(func.count()).select_from(DocumentMetadata))).scalar_one() == 1
    assert (await client.get(f"/api/v1/projects/{project_id}/pert-cpm/file", headers=people["headers"]["ana"])).content == PDF


def test_storage_refuses_keys_it_did_not_build(tmp_path) -> None:
    files = DocumentStorage(tmp_path)
    for key in ["../secret.txt", "pert_cpm/../../x.pdf", "pert_cpm/name.pdf", "/etc/passwd"]:
        with pytest.raises(ValueError):
            files.save(key, b"x")
