import io
import zipfile

"""Every project upload is checked by _read_valid_upload (file name, type, size, content). These
tests send it through the PERT-CPM baseline upload (POST /projects/{id}/documents)."""

import pytest

from rag_backend.services.file_validation import (
    UploadValidationError,
    sanitize_filename,
    validate_file_content,
)

from test_project_members import create_project, people  # noqa: F401
from test_project_pert_cpm import storage  # noqa: F401


def office_file(folder: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr(f"{folder}document.xml", "<doc/>")
    return buffer.getvalue()


@pytest.fixture
def ana(people, storage):  # noqa: F811
    return people["headers"]["ana"]  # a manager


async def upload(client, headers, filename: str, content: bytes):
    """Upload as the PERT-CPM baseline of a new project (a project has one baseline)."""
    upload.projects += 1
    project = await create_project(client, headers, f"PRJ-UP{upload.projects}")
    return await client.post(
        f"/api/v1/projects/{project}/documents", headers=headers, data={"document_type": "pert_cpm"}, files={"file": (filename, content)},
    )


upload.projects = 0


async def test_file_without_extension_is_rejected(client, ana) -> None:
    response = await upload(client, ana, "README", b"hello")
    assert response.status_code == 400
    assert "extension" in response.json()["detail"]


async def test_disallowed_extension_is_rejected(client, ana) -> None:
    response = await upload(client, ana, "script.exe", b"MZ\x90\x00")
    assert response.status_code == 400
    assert ".exe not allowed" in response.json()["detail"]


async def test_executable_types_stay_blocked_even_if_configured(monkeypatch) -> None:
    from rag_backend.config.settings import Settings

    settings = Settings(ALLOWED_FILE_TYPES="pdf, EXE, .sh, txt, pdf")
    assert settings.allowed_file_type_list == ["pdf", "txt"]


async def test_oversized_file_is_rejected(client, ana) -> None:
    response = await upload(client, ana, "NOTES.TXT", b"x" * (1024 * 1024 + 1))
    assert response.status_code == 413
    assert "1MB" in response.json()["detail"]


async def test_empty_file_is_rejected(client, ana) -> None:
    response = await upload(client, ana, "notes.txt", b"")
    assert response.status_code == 400
    assert "empty" in response.json()["detail"]


# (A double quote is left out here because the HTTP client percent-encodes it in
# multipart file names; sanitize_filename strips it, see test_sanitize_filename_unit.)
@pytest.mark.parametrize("filename", ["<>:|?*.txt", "....txt", "   ", "a" * 252 + ".txt"])
async def test_invalid_filenames_are_rejected(client, ana, filename) -> None:
    response = await upload(client, ana, filename, b"hello")
    assert response.status_code == 400, response.text


async def test_path_traversal_is_stripped_from_filename(client, ana) -> None:
    response = await upload(client, ana, "../../etc/site-report.txt", b"site report")
    assert response.status_code == 201
    assert response.json()["filename"] == "site-report.txt"

    response = await upload(client, ana, "..\\..\\windows\\notes.txt", b"site notes")
    assert response.status_code == 201
    assert response.json()["filename"] == "notes.txt"


async def test_content_must_match_extension(client, ana) -> None:
    # An executable renamed to .pdf
    response = await upload(client, ana, "invoice.pdf", b"MZ\x90\x00\x03\x00\x00\x00")
    assert response.status_code == 400
    assert "does not match the .pdf file type" in response.json()["detail"]

    # Binary content renamed to .txt
    response = await upload(client, ana, "notes.txt", b"\x7fELF\x02\x01\x01\x00\x00")
    assert response.status_code == 400


async def test_valid_documents_are_accepted(client, ana) -> None:
    for filename, content in (
        ("spec.pdf", b"%PDF-1.7\nfoundation spec"),
        ("plan.docx", office_file("word/")),
    ):
        response = await upload(client, ana, filename, content)
        assert response.status_code == 201, (filename, response.text)


def test_sanitize_filename_unit() -> None:
    assert sanitize_filename("C:\\Users\\me\\Plan v2.pdf") == "Plan v2.pdf"
    assert sanitize_filename("report\x00.pdf") == "report.pdf"
    assert sanitize_filename('"site"<plan>|v2?.pdf') == "siteplanv2.pdf"
    assert sanitize_filename(" spaced.txt. ") == "spaced.txt"
    with pytest.raises(UploadValidationError):
        sanitize_filename(None)


def test_validate_file_content_unit() -> None:
    validate_file_content("png", b"\x89PNG\r\n\x1a\n....")
    validate_file_content("jpg", b"\xff\xd8\xff\xe0....")
    validate_file_content("doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1....")
    validate_file_content("xlsx", office_file("xl/"))
    validate_file_content("txt", "\ufeffUTF-16 text".encode("utf-16"))
    with pytest.raises(UploadValidationError):
        validate_file_content("docx", office_file("xl/"))  # a spreadsheet renamed .docx
    with pytest.raises(UploadValidationError):
        validate_file_content("png", b"GIF89a")
