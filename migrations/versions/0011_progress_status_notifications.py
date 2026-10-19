"""progress status notifications for contractors

- contractor_notifications may now also be a progress status notice: new columns kind
  ('letter' or 'progress_status'; existing rows are letters), project_id, progress_status and
  message; letter_id becomes nullable (a progress notice has no letter). Check constraints keep
  each kind complete. No existing row is changed except that it is marked kind = 'letter'.
- project_progress_status: the last progress status evaluated for each project, so the
  project's contractors are notified only when the status CHANGES (also across restarts).
Downgrading refuses to run while progress notices exist, so none is lost silently.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0011_progress_notifications"
down_revision: str | None = "0010_logbook_line_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = "('far_ahead', 'ahead', 'on_track', 'behind', 'critical')"
FIELDS_CHECK = (
    "(kind = 'letter' AND letter_id IS NOT NULL)"
    " OR (kind = 'progress_status' AND letter_id IS NULL AND project_id IS NOT NULL"
    " AND message IS NOT NULL AND progress_status IS NOT NULL)"
)


def upgrade() -> None:
    op.add_column("contractor_notifications", sa.Column("kind", sa.String(length=24), server_default="letter", nullable=False))
    op.add_column("contractor_notifications", sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("contractor_notifications", sa.Column("progress_status", sa.String(length=16), nullable=True))
    op.add_column("contractor_notifications", sa.Column("message", sa.String(length=500), nullable=True))
    op.alter_column("contractor_notifications", "letter_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True)
    op.create_foreign_key(
        "fk_contractor_notifications_project_id", "contractor_notifications", "projects", ["project_id"], ["id"], ondelete="RESTRICT"
    )
    op.create_index("ix_contractor_notifications_project_id", "contractor_notifications", ["project_id"])
    op.create_check_constraint("ck_contractor_notifications_kind", "contractor_notifications", "kind IN ('letter', 'progress_status')")
    op.create_check_constraint("ck_contractor_notifications_fields", "contractor_notifications", FIELDS_CHECK)
    op.create_check_constraint(
        "ck_contractor_notifications_progress_status", "contractor_notifications", f"progress_status IS NULL OR progress_status IN {STATUSES}"
    )

    op.create_table(
        "project_progress_status",
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("planned_percent", sa.Numeric(6, 2), nullable=False),
        sa.Column("actual_percent", sa.Numeric(6, 2), nullable=False),
        sa.Column("slippage", sa.Numeric(7, 2), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("project_id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.CheckConstraint(f"status IN {STATUSES}", name="ck_project_progress_status_status"),
    )


def downgrade() -> None:
    remaining = op.get_bind().execute(
        sa.text("SELECT count(*) FROM contractor_notifications WHERE kind <> 'letter'")
    ).scalar_one()
    if remaining:
        raise RuntimeError(f"{remaining} progress status notification(s) exist. Remove them deliberately before downgrading.")
    op.drop_table("project_progress_status")
    op.drop_constraint("ck_contractor_notifications_progress_status", "contractor_notifications", type_="check")
    op.drop_constraint("ck_contractor_notifications_fields", "contractor_notifications", type_="check")
    op.drop_constraint("ck_contractor_notifications_kind", "contractor_notifications", type_="check")
    op.drop_index("ix_contractor_notifications_project_id", table_name="contractor_notifications")
    op.drop_constraint("fk_contractor_notifications_project_id", "contractor_notifications", type_="foreignkey")
    op.alter_column("contractor_notifications", "letter_id", existing_type=postgresql.UUID(as_uuid=True), nullable=False)
    op.drop_column("contractor_notifications", "message")
    op.drop_column("contractor_notifications", "progress_status")
    op.drop_column("contractor_notifications", "project_id")
    op.drop_column("contractor_notifications", "kind")
