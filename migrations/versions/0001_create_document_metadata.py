"""create document metadata table"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy import inspect

revision: str = "0001_document_metadata"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    connection = op.get_bind()
    inspector = inspect(connection)
    if "document_metadata" not in inspector.get_table_names():
        op.create_table(
            "document_metadata",
            sa.Column("file_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("filename", sa.String(length=500), nullable=False),
            sa.Column("user_id", sa.String(length=255), nullable=False),
            sa.Column("upload_date", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.PrimaryKeyConstraint("file_id"),
        )

    existing_indexes = {
        index["name"] for index in inspect(connection).get_indexes("document_metadata")
    }
    if "ix_document_metadata_user_id" not in existing_indexes:
        op.create_index("ix_document_metadata_user_id", "document_metadata", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_document_metadata_user_id", table_name="document_metadata")
    op.drop_table("document_metadata")
