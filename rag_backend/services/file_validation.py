"""Validation for uploaded files: file names, extensions and content signatures.

Uploads are never written to a user-controlled path: the parser stores the bytes in a
randomly named temporary file and only reuses the (validated) extension. The original
file name is kept as display metadata after sanitizing.
"""

import io
import re
import unicodedata
import zipfile
from pathlib import PurePosixPath

MAX_FILENAME_LENGTH = 255

# Control characters and characters that are invalid in Windows file names.
_UNSAFE_FILENAME_CHARS = re.compile(r'[\x00-\x1f\x7f<>:"|?*]')

_PDF_MAGIC = b"%PDF-"
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # legacy .doc
_RTF_MAGIC = b"{\\rtf"  # Word can save RTF content with a .doc extension
_JPEG_MAGIC = b"\xff\xd8\xff"
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_UTF16_BOMS = (b"\xff\xfe", b"\xfe\xff")

# Office Open XML formats are ZIP archives with a known top-level folder.
_OOXML_FOLDERS = {"docx": "word/", "pptx": "ppt/", "xlsx": "xl/"}


class UploadValidationError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def sanitize_filename(raw: str | None) -> str:
    """Return a safe display name: no directories, control characters or unsafe symbols."""
    name = (raw or "").replace("\\", "/")
    name = PurePosixPath(name).name  # drops any directory part, including "../"
    name = unicodedata.normalize("NFC", name)
    name = _UNSAFE_FILENAME_CHARS.sub("", name).strip(" .")
    if not name:
        raise UploadValidationError("The file name is missing or invalid.")
    if len(name) > MAX_FILENAME_LENGTH:
        raise UploadValidationError(
            f"The file name is too long (maximum {MAX_FILENAME_LENGTH} characters)."
        )
    return name


def file_extension(filename: str) -> str:
    return PurePosixPath(filename).suffix.lstrip(".").lower()


def _is_ooxml(content: bytes, folder: str) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
    except (zipfile.BadZipFile, ValueError):
        return False
    return "[Content_Types].xml" in names and any(n.startswith(folder) for n in names)


def _looks_like_text(content: bytes) -> bool:
    sample = content[:8192]
    if sample.startswith(_UTF16_BOMS):
        return True
    # Binary files (executables, archives, images) almost always contain NUL bytes.
    return b"\x00" not in sample


def validate_file_content(extension: str, content: bytes) -> None:
    """Check that the file's content matches its extension.

    Extensions without a known signature (types an administrator added to
    ALLOWED_FILE_TYPES) are accepted on the extension check alone.
    """
    if extension == "pdf":
        valid = _PDF_MAGIC in content[:1024]
    elif extension in _OOXML_FOLDERS:
        valid = _is_ooxml(content, _OOXML_FOLDERS[extension])
    elif extension == "doc":
        valid = content.startswith((_OLE2_MAGIC, _RTF_MAGIC))
    elif extension in ("jpg", "jpeg"):
        valid = content.startswith(_JPEG_MAGIC)
    elif extension == "png":
        valid = content.startswith(_PNG_MAGIC)
    elif extension in ("txt", "csv"):
        valid = _looks_like_text(content)
    else:
        return

    if not valid:
        raise UploadValidationError(
            f"The file content does not match the .{extension} file type. "
            "Please upload a valid document."
        )
