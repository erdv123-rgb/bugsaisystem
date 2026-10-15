"""add daily logbooks (Daily Construction Logbook Sheet OCR)

- daily_logbooks: one logbook per project and date, with the OCR text, the extracted values
  (each with a confidence), the site engineer's reviewed values and the review status.
- document_metadata.document_type may now also be 'daily_logbook' (the stored original scan).
  Only the check constraint is widened; no existing row is changed.
Downgrading removes the daily_logbooks table and restores the previous check constraint. It
refuses to run while daily_logbook documents exist, so no stored scan is orphaned silently.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0008_daily_logbooks"
down_revision: str | None = "0007_alerts_letters_revisions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_DOCUMENT_TYPE_CHECK = "document_type IS NULL OR document_type IN ('pert_cpm')"
NEW_DOCUMENT_TYPE_CHECK = "document_type IS NULL OR document_type IN ('pert_cpm', 'daily_logbook')"
STATUS_CHECK = "status IN ('needs_review', 'verified')"


def upgrade() -> None:
    op.drop_constraint("ck_document_metadata_document_type", "document_metadata", type_="check")
    op.create_check_constraint("ck_document_metadata_document_type", "document_metadata", NEW_DOCUMENT_TYPE_CHECK)

    op.create_table(
        "daily_logbooks",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("log_date", sa.Date(), nullable=False),
        sa.Column("cl_no", sa.String(length=50), nullable=True),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ocr_text", sa.Text(), nullable=False),
        sa.Column("extracted_data", sa.JSON(), nullable=False),
        sa.Column("reviewed_data", sa.JSON(), nullable=True),
        sa.Column("extraction_issues", sa.JSON(), nullable=False),
        sa.Column("extraction_model", sa.String(length=100), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="needs_review", nullable=False),
        sa.Column("uploaded_by", sa.String(length=255), nullable=False),
        sa.Column("reviewed_by", sa.String(length=255), nullable=True),
        sa.Column("verified_by", sa.String(length=255), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["document_id"], ["document_metadata.file_id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("project_id", "log_date", name="uq_daily_logbooks_project_date"),
        sa.UniqueConstraint("document_id", name="uq_daily_logbooks_document"),
        sa.CheckConstraint(STATUS_CHECK, name="ck_daily_logbooks_status"),
    )
    op.create_index("ix_daily_logbooks_project_id", "daily_logbooks", ["project_id"])


def downgrade() -> None:
    remaining = op.get_bind().execute(
        sa.text("SELECT count(*) FROM document_metadata WHERE document_type = 'daily_logbook'")
    ).scalar_one()
    if remaining:
        raise RuntimeError(
            f"{remaining} stored Daily Logbook scan(s) exist. Remove them deliberately before downgrading."
        )
    op.drop_index("ix_daily_logbooks_project_id", table_name="daily_logbooks")
    op.drop_table("daily_logbooks")
    op.drop_constraint("ck_document_metadata_document_type", "document_metadata", type_="check")
    op.create_check_constraint("ck_document_metadata_document_type", "document_metadata", OLD_DOCUMENT_TYPE_CHECK)
