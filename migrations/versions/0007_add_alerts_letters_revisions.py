"""add PERT-CPM revisions, manager alerts, project letters and contractor notifications

New tables only: no existing table or row is changed.
- pert_cpm_revisions: revised PERT-CPM files uploaded by the contractor (the original
  baseline is never replaced) and their explicit review decision.
- manager_alerts: one row per event (a PERT-CPM file uploaded, a reviewed plan change
  confirmed); dedupe_key makes every event alert once.
- project_letters and contractor_notifications: letters a manager sends to a project's
  contractor, and their delivery with read/unread status.
Downgrading removes these four tables and nothing else.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0007_alerts_letters_revisions"
down_revision: str | None = "0006_project_activities"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REVISION_STATUS_CHECK = "review_status IN ('pending_review', 'confirmed_significant', 'not_significant')"
ALERT_KIND_CHECK = "kind IN ('pert_cpm_uploaded', 'plan_change_confirmed')"
LETTER_CATEGORY_CHECK = "category IN ('plan_change', 'project_concern', 'other')"


def _now() -> sa.Column:
    return sa.func.now()


def upgrade() -> None:
    op.create_table(
        "pert_cpm_revisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("change_summary", sa.String(length=2000), nullable=True),
        sa.Column("submitted_by", sa.String(length=255), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), server_default=_now(), nullable=False),
        sa.Column("review_status", sa.String(length=32), server_default="pending_review", nullable=False),
        sa.Column("reviewed_by", sa.String(length=255), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_note", sa.String(length=2000), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["document_id"], ["document_metadata.file_id"], ondelete="CASCADE"),
        sa.UniqueConstraint("document_id", name="uq_pert_cpm_revisions_document"),
        sa.UniqueConstraint("project_id", "revision_number", name="uq_pert_cpm_revisions_project_number"),
        sa.CheckConstraint(REVISION_STATUS_CHECK, name="ck_pert_cpm_revisions_status"),
    )
    op.create_index("ix_pert_cpm_revisions_project_id", "pert_cpm_revisions", ["project_id"])

    op.create_table(
        "manager_alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("revision_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("dedupe_key", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["document_id"], ["document_metadata.file_id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["revision_id"], ["pert_cpm_revisions.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("dedupe_key", name="uq_manager_alerts_dedupe_key"),
        sa.CheckConstraint(ALERT_KIND_CHECK, name="ck_manager_alerts_kind"),
    )
    op.create_index("ix_manager_alerts_project_id", "manager_alerts", ["project_id"])

    op.create_table(
        "project_letters",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sender_username", sa.String(length=255), nullable=False),
        sa.Column("recipient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("subject", sa.String(length=200), nullable=False),
        sa.Column("body", sa.String(length=5000), nullable=False),
        sa.Column("revision_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), server_default=_now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["recipient_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["revision_id"], ["pert_cpm_revisions.id"], ondelete="SET NULL"),
        sa.CheckConstraint(LETTER_CATEGORY_CHECK, name="ck_project_letters_category"),
    )
    op.create_index("ix_project_letters_project_id", "project_letters", ["project_id"])
    op.create_index("ix_project_letters_recipient_id", "project_letters", ["recipient_id"])

    op.create_table(
        "contractor_notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("recipient_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("letter_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_now(), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["recipient_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["letter_id"], ["project_letters.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("letter_id", name="uq_contractor_notifications_letter"),
    )
    op.create_index("ix_contractor_notifications_recipient_id", "contractor_notifications", ["recipient_id"])


def downgrade() -> None:
    op.drop_index("ix_contractor_notifications_recipient_id", table_name="contractor_notifications")
    op.drop_table("contractor_notifications")
    op.drop_index("ix_project_letters_recipient_id", table_name="project_letters")
    op.drop_index("ix_project_letters_project_id", table_name="project_letters")
    op.drop_table("project_letters")
    op.drop_index("ix_manager_alerts_project_id", table_name="manager_alerts")
    op.drop_table("manager_alerts")
    op.drop_index("ix_pert_cpm_revisions_project_id", table_name="pert_cpm_revisions")
    op.drop_table("pert_cpm_revisions")
