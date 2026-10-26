"""logbook matching batches: failed lines and a heartbeat

The line matching now sends the lines in small batches (one Gemini call each) and saves each
batch as soon as it is answered:
- matching_failed_lines (JSON, nullable): [category, line index] of the lines whose batch
  failed; "Match again" redoes only those.
- matching_heartbeat_at: the run's start or its last finished batch. A run is stale (cut off)
  when this is too old, so a long logbook with several batches is not taken for a stopped run.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0017_logbook_matching_batches"
down_revision: str | None = "0016_logbook_matching_status"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("daily_logbooks", sa.Column("matching_failed_lines", sa.JSON(), nullable=True))
    op.add_column("daily_logbooks", sa.Column("matching_heartbeat_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE daily_logbooks SET matching_heartbeat_at = matching_started_at")


def downgrade() -> None:
    op.drop_column("daily_logbooks", "matching_heartbeat_at")
    op.drop_column("daily_logbooks", "matching_failed_lines")
