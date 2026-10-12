"""Original files of project documents (for example the contractor's PERT-CPM).

Files are stored as-is under one directory, named by keys the backend builds itself
("<document type>/<file id>.<extension>"), never by user-supplied names.
"""

import os
import re
import tempfile
from pathlib import Path

_KEY_PATTERN = re.compile(r"^[a-z_]+/[0-9a-f-]{36}\.[a-z0-9]+$")

# Media types of the allowed upload extensions, for serving the original files.
MEDIA_TYPES = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "txt": "text/plain; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
# Shown in the browser; every other type is downloaded.
INLINE_MEDIA_TYPES = {"application/pdf", "image/png", "image/jpeg"}


def media_type_for(key: str) -> str:
    return MEDIA_TYPES.get(key.rsplit(".", 1)[-1].lower(), "application/octet-stream")


class DocumentStorage:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        if not _KEY_PATTERN.fullmatch(key):
            raise ValueError("Invalid storage key.")
        return self.root / key

    def save(self, key: str, content: bytes) -> None:
        """Write the file completely (temporary file, then rename) so a partial file is never kept."""
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".upload-")
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(content)
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def path(self, key: str) -> Path:
        """Location of a stored file, for streaming it back unchanged."""
        return self._path(key)
