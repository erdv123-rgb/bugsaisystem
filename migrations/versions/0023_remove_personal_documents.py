"""Remove the personal documents of the former document Q&A (NEW-11)

- document_metadata: deletes the personal documents (no document_type AND no project); every
  row is listed in the log first (file name, owner) and any stored file is deleted. Project
  files (a document_type or a project) are never touched; if a personal row is used by a
  revision, an alert or a logbook, the migration stops before deleting anything.
- Qdrant: drops the "documents" collection (their vectors), if it exists. The project records
  collection is not touched. A Qdrant failure is logged; it does not stop the migration.

The downgrade cannot bring the documents back.
"""

import logging
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0023_remove_personal_documents"
down_revision: str | None = "0022_activity_bar_segments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger("alembic.runtime.migration")

PERSONAL = "document_type IS NULL AND project_id IS NULL"
DOCUMENTS_COLLECTION = "documents"


def upgrade() -> None:
    from rag_backend.config.settings import get_settings
    from rag_backend.services.document_storage import DiskDocumentStorage  # files were on disk until 0030

    connection = op.get_bind()
    rows = connection.execute(
        sa.text(f"SELECT file_id, filename, user_id, storage_key FROM document_metadata WHERE {PERSONAL} ORDER BY upload_date")
    ).all()
    logger.info("Personal documents to delete: %d", len(rows))
    for row in rows:
        logger.info("  %s %s (owner %s)", row.file_id, row.filename, row.user_id)
    # A project file is never deleted: stop if a personal row is used by a revision, an alert
    # (both ON DELETE CASCADE) or a logbook.
    used = connection.execute(
        sa.text(
            f"SELECT file_id FROM document_metadata WHERE {PERSONAL} AND ("
            " file_id IN (SELECT document_id FROM pert_cpm_revisions)"
            " OR file_id IN (SELECT document_id FROM manager_alerts WHERE document_id IS NOT NULL)"
            " OR file_id IN (SELECT document_id FROM daily_logbooks))"
        )
    ).all()
    if used:
        raise RuntimeError(f"Personal documents used by project data, nothing deleted: {[str(r.file_id) for r in used]}")
    storage = DiskDocumentStorage(get_settings().document_storage_dir)
    for row in rows:
        if row.storage_key:
            storage.delete(row.storage_key)
    op.execute(f"DELETE FROM document_metadata WHERE {PERSONAL}")
    _drop_documents_collection(get_settings())


def _drop_documents_collection(settings) -> None:
    try:
        from qdrant_client import QdrantClient

        client = QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key or None, timeout=30)
        if client.collection_exists(DOCUMENTS_COLLECTION):
            client.delete_collection(DOCUMENTS_COLLECTION)
            logger.info('Dropped the Qdrant collection "%s"', DOCUMENTS_COLLECTION)
    except Exception as error:
        logger.warning('The Qdrant collection "%s" could not be dropped: %s', DOCUMENTS_COLLECTION, error)


def downgrade() -> None:
    pass
