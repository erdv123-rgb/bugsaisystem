"""add logbook line links (actual progress from verified Daily Logbooks)

- logbook_line_links: one activity line of a verified logbook (category + line index), linked
  by the site engineer to a PERT-CPM activity CODE with that day's accomplishment (a quantity
  in the activity's unit or a percent), or marked as not a PERT-CPM activity. One link per line.
- logbook_line_link_history: who created, changed or removed a link and when, with the
  values before and after. Kept when a link is removed.
No existing table or row is changed (daily_logbooks rows stay as verified).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0010_logbook_line_links"
down_revision: str | None = "0009_logbook_read_from_scan"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FIELDS_CHECK = (
    "(link_type = 'activity' AND activity_code IS NOT NULL AND (quantity IS NULL) <> (percent IS NULL))"
    " OR (link_type = 'not_activity' AND activity_code IS NULL AND quantity IS NULL AND percent IS NULL)"
)


def upgrade() -> None:
    op.create_table(
        "logbook_line_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("logbook_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("line_index", sa.Integer(), nullable=False),
        sa.Column("line_text", sa.String(length=500), nullable=False),
        sa.Column("link_type", sa.String(length=16), nullable=False),
        sa.Column("activity_code", sa.String(length=20), nullable=True),
        sa.Column("log_date", sa.Date(), nullable=False),
        sa.Column("quantity", sa.Numeric(16, 3), nullable=True),
        sa.Column("unit", sa.String(length=30), nullable=True),
        sa.Column("percent", sa.Numeric(6, 3), nullable=True),
        sa.Column("entered_by", sa.String(length=255), nullable=False),
        sa.Column("entered_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_by", sa.String(length=255), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["logbook_id"], ["daily_logbooks.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("logbook_id", "category", "line_index", name="uq_logbook_line_links_line"),
        sa.CheckConstraint("link_type IN ('activity', 'not_activity')", name="ck_logbook_line_links_type"),
        sa.CheckConstraint("line_index >= 0", name="ck_logbook_line_links_line_index"),
        sa.CheckConstraint("quantity IS NULL OR quantity >= 0", name="ck_logbook_line_links_quantity"),
        sa.CheckConstraint("percent IS NULL OR (percent >= 0 AND percent <= 100)", name="ck_logbook_line_links_percent"),
        sa.CheckConstraint(FIELDS_CHECK, name="ck_logbook_line_links_fields"),
    )
    op.create_index("ix_logbook_line_links_project_id", "logbook_line_links", ["project_id"])
    op.create_index("ix_logbook_line_links_logbook_id", "logbook_line_links", ["logbook_id"])

    op.create_table(
        "logbook_line_link_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("logbook_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("link_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("line_index", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("before", sa.JSON(), nullable=True),
        sa.Column("after", sa.JSON(), nullable=True),
        sa.Column("changed_by", sa.String(length=255), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["logbook_id"], ["daily_logbooks.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("action IN ('created', 'updated', 'removed')", name="ck_logbook_line_link_history_action"),
    )
    op.create_index("ix_logbook_line_link_history_project_id", "logbook_line_link_history", ["project_id"])
    op.create_index("ix_logbook_line_link_history_logbook_id", "logbook_line_link_history", ["logbook_id"])


def downgrade() -> None:
    remaining = op.get_bind().execute(sa.text("SELECT count(*) FROM logbook_line_links")).scalar_one()
    if remaining:
        raise RuntimeError(
            f"{remaining} logbook line link(s) with recorded progress exist. Remove them deliberately before downgrading."
        )
    op.drop_index("ix_logbook_line_link_history_logbook_id", table_name="logbook_line_link_history")
    op.drop_index("ix_logbook_line_link_history_project_id", table_name="logbook_line_link_history")
    op.drop_table("logbook_line_link_history")
    op.drop_index("ix_logbook_line_links_logbook_id", table_name="logbook_line_links")
    op.drop_index("ix_logbook_line_links_project_id", table_name="logbook_line_links")
    op.drop_table("logbook_line_links")
