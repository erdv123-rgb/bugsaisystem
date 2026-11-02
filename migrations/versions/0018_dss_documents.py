"""DSS documents: Daily Memorandum and Catch-up Plan Memorandum

- dss_documents: a document the DSS generated from the project's records, with its generation
  status (generating, failed, draft, sent), the facts it was based on, the text the manager
  edits and sends, and the letter it was sent as.
- project_letters: two more categories (daily_memorandum, catch_up_plan), and a longer body
  (20,000 characters) for the memoranda's tables.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0018_dss_documents"
down_revision: str | None = "0017_logbook_matching_batches"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_CATEGORIES = "category IN ('plan_change', 'project_concern', 'other')"
NEW_CATEGORIES = "category IN ('plan_change', 'project_concern', 'other', 'daily_memorandum', 'catch_up_plan')"
KIND_CHECK = "kind IN ('daily_memorandum', 'catch_up_plan')"
STATUS_CHECK = "status IN ('generating', 'failed', 'draft', 'sent')"


def upgrade() -> None:
    op.drop_constraint("ck_project_letters_category", "project_letters", type_="check")
    op.create_check_constraint("ck_project_letters_category", "project_letters", NEW_CATEGORIES)
    op.alter_column("project_letters", "body", type_=sa.String(20000), existing_type=sa.String(5000), existing_nullable=False)

    op.create_table(
        "dss_documents",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="generating"),
        sa.Column("memo_date", sa.Date(), nullable=True),
        sa.Column("as_of", sa.Date(), nullable=True),
        sa.Column("recipient_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL", name="fk_dss_documents_recipient_id"), nullable=True),
        sa.Column("recipient_username", sa.String(255), nullable=True),
        sa.Column("subject", sa.String(200), nullable=True),
        sa.Column("body", sa.String(20000), nullable=True),
        sa.Column("facts", sa.JSON(), nullable=True),
        sa.Column("content", sa.JSON(), nullable=True),
        sa.Column("model", sa.String(100), nullable=True),
        sa.Column("error", sa.String(500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_by", sa.String(255), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("sent_by", sa.String(255), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("letter_id", sa.Uuid(), sa.ForeignKey("project_letters.id", ondelete="SET NULL"), nullable=True),
        sa.CheckConstraint(KIND_CHECK, name="ck_dss_documents_kind"),
        sa.CheckConstraint(STATUS_CHECK, name="ck_dss_documents_status"),
    )
    op.create_index("ix_dss_documents_project_id", "dss_documents", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_dss_documents_project_id", table_name="dss_documents")
    op.drop_table("dss_documents")
    op.execute("DELETE FROM contractor_notifications WHERE letter_id IN (SELECT id FROM project_letters WHERE category IN ('daily_memorandum', 'catch_up_plan'))")
    op.execute("DELETE FROM project_letters WHERE category IN ('daily_memorandum', 'catch_up_plan')")
    op.alter_column("project_letters", "body", type_=sa.String(5000), existing_type=sa.String(20000), existing_nullable=False)
    op.drop_constraint("ck_project_letters_category", "project_letters", type_="check")
    op.create_check_constraint("ck_project_letters_category", "project_letters", OLD_CATEGORIES)
