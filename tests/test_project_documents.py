"""Project documents: the manager's PERT-CPM baseline upload (original file stored, never parsed)."""

import uuid

import pytest
from sqlalchemy import func, select

from rag_backend.api import routes
from rag_backend.database.models import DocumentMetadata, ManagerAlert, StoredFile
from rag_backend.main import app
from rag_backend.services.document_storage import DiskDocumentStorage, DocumentStorage

# Reuse the accounts and helpers of the project-assignment tests:
# maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending.
from test_project_members import create_project, people  # noqa: F401

PDF = b"%PDF-1.4\n% PERT-CPM schedule\n%%EOF\n"


@pytest.fixture
def storage(client, session_factory, tmp_path):
    files = DocumentStorage(session_factory, legacy_root=tmp_path / "document-files")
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


async def stored_files(storage: DocumentStorage) -> list[bytes]:
    """The contents of the stored files (the stored_files table), oldest first."""
    async with storage.session_factory() as session:
        return list((await session.execute(select(StoredFile.content).order_by(StoredFile.created_at))).scalars())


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
    assert await storage.load(row.storage_key) == PDF
    # The manager is the uploader, so no "PERT-CPM uploaded" alert is created.
    async with session_factory() as session:
        assert (await session.execute(select(func.count()).select_from(ManagerAlert))).scalar_one() == 0


async def test_a_second_baseline_is_refused(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    assert (await upload_pert(client, people["headers"]["ana"], project_id)).status_code == 201
    response = await upload_pert(client, people["headers"]["ana"], project_id, content=PDF + b"% second")
    assert response.status_code == 409
    assert response.json()["detail"] == "This project already has a PERT-CPM baseline. Upload later changes as a revision."
    assert len(await document_rows(session_factory)) == 1
    assert await stored_files(storage) == [PDF]


async def test_unknown_project_gets_the_same_answer(client, people, project_id, storage) -> None:  # noqa: F811
    response = await upload_pert(client, people["headers"]["ana"], str(uuid.uuid4()))
    assert response.status_code == 404
    assert response.json()["detail"] == "Project not found."
    assert await stored_files(storage) == []


@pytest.mark.parametrize("username", ["maria", "pedro", "juan", "nobody"])
async def test_only_managers_may_upload_pert_cpm(client, people, project_id, storage, session_factory, username) -> None:  # noqa: F811
    if username == "juan":
        await assign(client, people, project_id, "juan")  # a member, but not a manager
    # pedro (contractor) is a member of the project: view only.

    response = await upload_pert(client, people["headers"][username], project_id)

    assert response.status_code == 403
    assert await document_rows(session_factory) == []
    assert await stored_files(storage) == []


async def test_requires_sign_in(client, project_id, storage) -> None:
    response = await upload_pert(client, {}, project_id)
    assert response.status_code == 401


@pytest.mark.parametrize("document_type", [None, "", "daily_logbook", "PERT_CPM"])
async def test_document_type_must_be_pert_cpm(client, people, project_id, storage, document_type) -> None:  # noqa: F811
    response = await upload_pert(client, people["headers"]["ana"], project_id, document_type=document_type)
    assert response.status_code == 422
    assert await stored_files(storage) == []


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
    assert await stored_files(storage) == []


async def test_the_baseline_is_deleted_only_with_its_project(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    file_id = (await upload_pert(client, people["headers"]["ana"], project_id)).json()["file_id"]
    # The former personal document endpoints are gone (NEW-11): no route deletes a project file.
    ana, maria = people["headers"]["ana"], people["headers"]["maria"]
    for method, path, headers in (
        ("GET", "/api/v1/documents", ana), ("DELETE", f"/api/v1/documents/{file_id}", ana), ("POST", "/api/v1/query", ana),
        ("GET", "/api/v1/admin/documents", maria), ("DELETE", f"/api/v1/admin/documents/{file_id}", maria),
    ):
        assert (await client.request(method, path, headers=headers)).status_code in (404, 405), path
    overview = (await client.get("/api/v1/dashboards/admin", headers=maria)).json()["admin"]
    assert "documents_total" not in overview

    assert len(await stored_files(storage)) == 1
    async with session_factory() as session:
        assert (await session.execute(select(func.count()).select_from(DocumentMetadata))).scalar_one() == 1
    assert (await client.get(f"/api/v1/projects/{project_id}/pert-cpm/file", headers=people["headers"]["ana"])).content == PDF


async def test_storage_refuses_keys_it_did_not_build(session_factory, tmp_path) -> None:
    files = DocumentStorage(session_factory, legacy_root=tmp_path)
    for key in ["../secret.txt", "pert_cpm/../../x.pdf", "pert_cpm/name.pdf", "/etc/passwd"]:
        for call in (files.save(key, b"x"), files.load(key), files.delete(key)):
            with pytest.raises(ValueError):
                await call
    for key in ["../secret.txt", "pert_cpm/name.pdf"]:
        with pytest.raises(ValueError):
            DiskDocumentStorage(tmp_path).read(key)


KEY = f"pert_cpm/{uuid.UUID(int=1)}.pdf"


async def test_files_are_kept_in_the_database_not_on_the_disk(session_factory, tmp_path) -> None:
    disk = tmp_path / "document-files"
    files = DocumentStorage(session_factory, legacy_root=disk)
    await files.save(KEY, PDF)
    assert not disk.exists()  # nothing written to the disk (Render empties it on restart)
    # A new storage (a restarted server) still has it.
    assert await DocumentStorage(session_factory).load(KEY) == PDF
    async with session_factory() as session:
        row = await session.get(StoredFile, KEY)
        assert (row.size_bytes, row.created_at is not None) == (len(PDF), True)

    await files.save(KEY, PDF + b"% replaced")
    assert await files.load(KEY) == PDF + b"% replaced"
    await files.delete(KEY)
    assert await files.load(KEY) is None
    await files.delete(KEY)  # already gone: fine


async def test_a_file_still_on_the_disk_is_copied_into_the_database(session_factory, tmp_path, caplog) -> None:
    disk = tmp_path / "document-files"
    DiskDocumentStorage(disk).save(KEY, PDF)  # uploaded before migration 0030
    files = DocumentStorage(session_factory, legacy_root=disk)

    with caplog.at_level("INFO", logger="rag_backend.services.document_storage"):
        assert await files.load(KEY) == PDF
    assert f"Stored file {KEY} copied from the disk into the database" in caplog.text
    assert await DocumentStorage(session_factory).load(KEY) == PDF  # now in the table

    await files.delete(KEY)  # removed from both
    assert not (disk / KEY).exists()
    assert await files.load(KEY) is None


async def test_a_missing_file_is_none(session_factory, tmp_path) -> None:
    assert await DocumentStorage(session_factory, legacy_root=tmp_path / "missing").load(KEY) is None
    assert await DocumentStorage(session_factory).load(KEY) is None


async def test_the_served_file_keeps_the_download_headers(client, people, project_id, storage) -> None:  # noqa: F811
    assert (await upload_pert(client, people["headers"]["ana"], project_id, filename="Gent's schedule.pdf")).status_code == 201
    response = await client.get(f"/api/v1/projects/{project_id}/pert-cpm/file", headers=people["headers"]["ana"])
    assert response.status_code == 200
    assert response.content == PDF
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == "inline; filename*=utf-8''Gent%27s%20schedule.pdf"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "private, no-store"


async def test_a_baseline_whose_file_is_gone_is_a_clear_404(client, people, project_id, storage, session_factory) -> None:  # noqa: F811
    assert (await upload_pert(client, people["headers"]["ana"], project_id)).status_code == 201
    [row] = await document_rows(session_factory)
    await storage.delete(row.storage_key)
    response = await client.get(f"/api/v1/projects/{project_id}/pert-cpm/file", headers=people["headers"]["ana"])
    assert response.status_code == 404
    assert response.json()["detail"] == "The PERT-CPM file could not be found."
