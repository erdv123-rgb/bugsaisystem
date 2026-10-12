"""add project documents to document_metadata

A document can now belong to a project and have a type (for example the contractor's
PERT-CPM). Project documents keep their original file: storage_key is its location in the
document storage directory and size_bytes its size. Every new column is nullable, so the
existing document Q&A documents are unchanged.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0005_project_documents"
down_revision: str | None = "0004_projects_members"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DOCUMENT_TYPE_CHECK = "document_type IS NULL OR document_type IN ('pert_cpm')"


def upgrade() -> None:
    op.add_column("document_metadata", sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("document_metadata", sa.Column("document_type", sa.String(length=32), nullable=True))
    op.add_column("document_metadata", sa.Column("storage_key", sa.String(length=255), nullable=True))
    op.add_column("document_metadata", sa.Column("size_bytes", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "fk_document_metadata_project_id",
        "document_metadata",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_document_metadata_project_id", "document_metadata", ["project_id"])
    op.create_check_constraint("ck_document_metadata_document_type", "document_metadata", DOCUMENT_TYPE_CHECK)


def downgrade() -> None:
    op.drop_constraint("ck_document_metadata_document_type", "document_metadata", type_="check")
    op.drop_index("ix_document_metadata_project_id", table_name="document_metadata")
    op.drop_constraint("fk_document_metadata_project_id", "document_metadata", type_="foreignkey")
    op.drop_column("document_metadata", "size_bytes")
    op.drop_column("document_metadata", "storage_key")
    op.drop_column("document_metadata", "document_type")
    op.drop_column("document_metadata", "project_id")
