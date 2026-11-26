"""SWA uploaded as Excel by the manager

swa_uploads: one row per Statement of Work Accomplished (SWA) a manager uploaded for a project,
as of its reporting date (services/swa_excel.py): the items as read, the totals and the checks
(content), the total accomplishment to date (actual_percent) and the file's SHA-256 (the file itself
is not kept). Progress takes the latest upload on or before a date as the official actual.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0026_swa_uploads"
down_revision: str | None = "0025_security_monitoring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "swa_uploads",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("file_hash", sa.String(64), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("actual_percent", sa.Numeric(9, 4), nullable=False),
        sa.Column("uploaded_by", sa.String(255), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_swa_uploads_project_id", "swa_uploads", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_swa_uploads_project_id", table_name="swa_uploads")
    op.drop_table("swa_uploads")
