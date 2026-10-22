"""progress from work days: AI line matches, approved completion, schedule periods

Actual progress is now computed from the verified logbooks (work days), not typed in:
- logbook_line_links: an activity link no longer needs a quantity or percent. The links saved
  before keep theirs (history, no longer counted). New column completed (NOT NULL, default
  false): the site engineer approved that the line says the activity was completed.
- logbook_line_matches (new): the AI's match of each verified logbook line to a PERT-CPM
  activity (code or none, confidence, reason, status hint) and the site engineer's decision.
- project_schedule_periods (new): the period headers of the imported PERT-CPM bar chart, saved
  with the activities. Schedules saved before have none until they are imported again.
Downgrading refuses to run while links without a quantity or percent, approved completions or
AI matches exist, so none is lost or misreported silently.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0015_progress_from_work_days"
down_revision: str | None = "0014_keep_letters_of_deleted"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_FIELDS_CHECK = (
    "(link_type = 'activity' AND activity_code IS NOT NULL AND (quantity IS NULL) <> (percent IS NULL))"
    " OR (link_type = 'not_activity' AND activity_code IS NULL AND quantity IS NULL AND percent IS NULL)"
)
FIELDS_CHECK = (
    "(link_type = 'activity' AND activity_code IS NOT NULL AND (quantity IS NULL OR percent IS NULL))"
    " OR (link_type = 'not_activity' AND activity_code IS NULL AND quantity IS NULL AND percent IS NULL)"
)
COMPLETED_CHECK = "completed = false OR link_type = 'activity'"
HINT_CHECK = "status_hint IS NULL OR status_hint IN ('started', 'ongoing', 'completed')"
DECISION_CHECK = "decision IN ('pending', 'approved', 'changed', 'rejected', 'not_activity')"


def upgrade() -> None:
    op.add_column("logbook_line_links", sa.Column("completed", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.drop_constraint("ck_logbook_line_links_fields", "logbook_line_links", type_="check")
    op.create_check_constraint("ck_logbook_line_links_fields", "logbook_line_links", FIELDS_CHECK)
    op.create_check_constraint("ck_logbook_line_links_completed", "logbook_line_links", COMPLETED_CHECK)

    op.create_table(
        "logbook_line_matches",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("logbook_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("category", sa.String(length=100), nullable=False),
        sa.Column("line_index", sa.Integer(), nullable=False),
        sa.Column("line_text", sa.String(length=500), nullable=False),
        sa.Column("activity_code", sa.String(length=20), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.Column("status_hint", sa.String(length=16), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("decision", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("decided_by", sa.String(length=255), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["logbook_id"], ["daily_logbooks.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("logbook_id", "category", "line_index", name="uq_logbook_line_matches_line"),
        sa.CheckConstraint("line_index >= 0", name="ck_logbook_line_matches_line_index"),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_logbook_line_matches_confidence"),
        sa.CheckConstraint(HINT_CHECK, name="ck_logbook_line_matches_hint"),
        sa.CheckConstraint(DECISION_CHECK, name="ck_logbook_line_matches_decision"),
    )
    op.create_index("ix_logbook_line_matches_project_id", "logbook_line_matches", ["project_id"])
    op.create_index("ix_logbook_line_matches_logbook_id", "logbook_line_matches", ["logbook_id"])

    op.create_table(
        "project_schedule_periods",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("project_id", "sort_order", name="uq_project_schedule_periods_order"),
        sa.CheckConstraint("end_date >= start_date", name="ck_project_schedule_periods_dates"),
    )
    op.create_index("ix_project_schedule_periods_project_id", "project_schedule_periods", ["project_id"])


def downgrade() -> None:
    bind = op.get_bind()
    blocking = {
        "link(s) without a quantity or percent": "SELECT count(*) FROM logbook_line_links WHERE link_type = 'activity' AND quantity IS NULL AND percent IS NULL",
        "approved completion(s)": "SELECT count(*) FROM logbook_line_links WHERE completed",
        "AI line match(es)": "SELECT count(*) FROM logbook_line_matches",
    }
    for what, query in blocking.items():
        remaining = bind.execute(sa.text(query)).scalar_one()
        if remaining:
            raise RuntimeError(f"{remaining} {what} exist. Remove them deliberately before downgrading.")
    op.drop_index("ix_project_schedule_periods_project_id", table_name="project_schedule_periods")
    op.drop_table("project_schedule_periods")
    op.drop_index("ix_logbook_line_matches_logbook_id", table_name="logbook_line_matches")
    op.drop_index("ix_logbook_line_matches_project_id", table_name="logbook_line_matches")
    op.drop_table("logbook_line_matches")
    op.drop_constraint("ck_logbook_line_links_completed", "logbook_line_links", type_="check")
    op.drop_constraint("ck_logbook_line_links_fields", "logbook_line_links", type_="check")
    op.create_check_constraint("ck_logbook_line_links_fields", "logbook_line_links", OLD_FIELDS_CHECK)
    op.drop_column("logbook_line_links", "completed")
