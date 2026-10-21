"""imported PERT-CPM schedules

- project_activities.source may now also be 'import_cpm', 'import_dates' or 'import_bars': the
  schedule was imported from the item table of the PERT-CPM Excel/CSV file, with planned dates
  from its predecessors (CPM), its Start/Finish columns or its bar chart. Existing 'manual' rows
  are not changed.
- project_activities.total_float becomes nullable: without dependencies (dates from columns or
  the bar chart) float is not available.
Downgrading refuses to run while imported activities exist, so none is lost or misreported silently.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0013_imported_schedules"
down_revision: str | None = "0012_plan_change_notifications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_SOURCE_CHECK = "source IN ('manual')"
SOURCE_CHECK = "source IN ('manual', 'import_cpm', 'import_dates', 'import_bars')"


def upgrade() -> None:
    op.drop_constraint("ck_project_activities_source", "project_activities", type_="check")
    op.create_check_constraint("ck_project_activities_source", "project_activities", SOURCE_CHECK)
    op.alter_column("project_activities", "total_float", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    remaining = op.get_bind().execute(
        sa.text("SELECT count(*) FROM project_activities WHERE source <> 'manual' OR total_float IS NULL")
    ).scalar_one()
    if remaining:
        raise RuntimeError(f"{remaining} imported PERT-CPM activities exist. Remove them deliberately before downgrading.")
    op.alter_column("project_activities", "total_float", existing_type=sa.Integer(), nullable=False)
    op.drop_constraint("ck_project_activities_source", "project_activities", type_="check")
    op.create_check_constraint("ck_project_activities_source", "project_activities", OLD_SOURCE_CHECK)
