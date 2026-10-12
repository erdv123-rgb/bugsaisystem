"""add project_activities (contractor-entered PERT-CPM activities)

A new table only: no existing table or row is changed. Each row is one PERT-CPM activity
typed in by the project's contractor (source 'manual'; nothing is extracted from the
uploaded PERT-CPM file, which stays unchanged). The planned dates, float and critical flag
are computed by the backend (CPM) when the contractor saves the list. Downgrading removes
this table and nothing else.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0006_project_activities"
down_revision: str | None = "0005_project_documents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORK_SETTING_CHECK = "work_setting IS NULL OR work_setting IN ('outdoor', 'indoor', 'mixed')"
SOURCE_CHECK = "source IN ('manual')"
COSTS_CHECK = (
    "(quantity IS NULL OR quantity >= 0) AND (unit_cost IS NULL OR unit_cost >= 0) AND (amount IS NULL OR amount >= 0)"
)


def upgrade() -> None:
    op.create_table(
        "project_activities",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("item_no", sa.String(length=50), nullable=True),
        sa.Column("work_group", sa.String(length=255), nullable=True),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("duration_days", sa.Integer(), nullable=False),
        sa.Column("predecessors", sa.JSON(), nullable=False),
        sa.Column("unit", sa.String(length=30), nullable=True),
        sa.Column("quantity", sa.Numeric(16, 3), nullable=True),
        sa.Column("unit_cost", sa.Numeric(16, 2), nullable=True),
        sa.Column("amount", sa.Numeric(18, 2), nullable=True),
        sa.Column("work_setting", sa.String(length=16), nullable=True),
        sa.Column("planned_start", sa.Date(), nullable=False),
        sa.Column("planned_finish", sa.Date(), nullable=False),
        sa.Column("total_float", sa.Integer(), nullable=False),
        sa.Column("is_critical", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=16), server_default="manual", nullable=False),
        sa.Column("entered_by", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("project_id", "code", name="uq_project_activities_project_code"),
        sa.CheckConstraint("duration_days >= 0", name="ck_project_activities_duration"),
        sa.CheckConstraint(COSTS_CHECK, name="ck_project_activities_costs"),
        sa.CheckConstraint(WORK_SETTING_CHECK, name="ck_project_activities_work_setting"),
        sa.CheckConstraint(SOURCE_CHECK, name="ck_project_activities_source"),
    )
    op.create_index("ix_project_activities_project_id", "project_activities", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_project_activities_project_id", table_name="project_activities")
    op.drop_table("project_activities")
