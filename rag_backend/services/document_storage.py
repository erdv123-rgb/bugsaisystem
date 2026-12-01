"""Original files of project documents (PERT-CPM files, logbook scans, SWA Excel files).

Files are kept as-is in the stored_files table (migration 0030), named by keys the backend builds
itself ("<document type>/<file id>.<extension>"), never by user-supplied names. Until 0030 they
were written to a directory (DOCUMENT_STORAGE_DIR) instead, which a server without a lasting disk
(Render free) empties on every restart. A file still in that directory and not yet in the table is
read from there and copied into the table the first time it is opened.

Each call opens its own short session, as the files did on disk: a file is saved before its
document's row is committed and deleted again when that commit fails.
"""

import asyncio
import logging
import os
import re
import tempfile
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rag_backend.database.models import StoredFile

logger = logging.getLogger(__name__)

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


def _checked(key: str) -> str:
    if not _KEY_PATTERN.fullmatch(key):
        raise ValueError("Invalid storage key.")
    return key


class DiskDocumentStorage:
    """Files in a directory: where they were kept before migration 0030 (read as a fallback, and by
    migration 0023, which removed some of them)."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        return self.root / _checked(key)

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

    def read(self, key: str) -> bytes | None:
        path = self._path(key)
        return path.read_bytes() if path.is_file() else None

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class DocumentStorage:
    """The stored_files table, with the old directory (if given) as a read fallback."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession], legacy_root: str | Path | None = None) -> None:
        self.session_factory = session_factory
        self.legacy = DiskDocumentStorage(legacy_root) if legacy_root else None

    async def save(self, key: str, content: bytes) -> None:
        _checked(key)
        async with self.session_factory() as session:
            row = await session.get(StoredFile, key)
            if row is None:
                session.add(StoredFile(storage_key=key, content=content, size_bytes=len(content)))
            else:
                row.content, row.size_bytes = content, len(content)
            await session.commit()

    async def load(self, key: str) -> bytes | None:
        """The file's bytes; None when it is neither in the table nor in the old directory."""
        _checked(key)
        async with self.session_factory() as session:
            content = (await session.execute(select(StoredFile.content).where(StoredFile.storage_key == key))).scalar_one_or_none()
        if content is not None:
            return bytes(content)
        if self.legacy is None:
            return None
        try:
            content = await asyncio.to_thread(self.legacy.read, key)
        except OSError as error:
            logger.warning("Stored file %s could not be read from the disk: %s", key, error)
            return None
        if content is None:
            return None
        try:
            await self.save(key, content)
        except Exception as error:  # still served; copied again the next time it is opened
            logger.warning("Stored file %s could not be copied from the disk into the database: %s", key, error)
        else:
            logger.info("Stored file %s copied from the disk into the database", key)
        return content

    async def delete(self, key: str) -> None:
        """Remove the file (a file already missing is fine), from the old directory too."""
        _checked(key)
        async with self.session_factory() as session:
            await session.execute(delete(StoredFile).where(StoredFile.storage_key == key))
            await session.commit()
        if self.legacy is not None:
            try:
                await asyncio.to_thread(self.legacy.delete, key)
            except OSError as error:
                logger.warning("Stored file %s could not be removed from the disk: %s", key, error)
