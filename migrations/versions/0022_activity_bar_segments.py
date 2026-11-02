"""PERT-CPM bar segments

- project_activities.bar_segments: the parts of the activity's bar in the PERT-CPM bar chart
  ([[first day, last day], ...]) when the schedule was imported from the bars. The planned % counts
  only those days. NULL for other schedules and for imports made before (imported again, they get
  their segments).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0022_activity_bar_segments"
down_revision: str | None = "0021_monthly_reports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("project_activities", sa.Column("bar_segments", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("project_activities", "bar_segments")
