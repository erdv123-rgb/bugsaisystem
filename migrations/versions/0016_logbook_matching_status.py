"""logbook matching status: the AI line matching runs in the background

Matching a verified logbook's lines to the PERT-CPM takes longer than a request may wait, so it
now runs in the background and its state is kept on the logbook:
- matching_status (NOT NULL, default 'idle'): idle, running, done or failed. Logbooks whose
  lines were already matched get 'done'.
- matching_error: the plain-language reason of the last failure.
- matching_started_at, matching_finished_at.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0016_logbook_matching_status"
down_revision: str | None = "0015_progress_from_work_days"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUS_CHECK = "matching_status IN ('idle', 'running', 'done', 'failed')"


def upgrade() -> None:
    op.add_column("daily_logbooks", sa.Column("matching_status", sa.String(length=16), server_default="idle", nullable=False))
    op.add_column("daily_logbooks", sa.Column("matching_error", sa.String(length=300), nullable=True))
    op.add_column("daily_logbooks", sa.Column("matching_started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("daily_logbooks", sa.Column("matching_finished_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint("ck_daily_logbooks_matching_status", "daily_logbooks", STATUS_CHECK)
    op.execute(
        "UPDATE daily_logbooks SET matching_status = 'done' "
        "WHERE EXISTS (SELECT 1 FROM logbook_line_matches WHERE logbook_line_matches.logbook_id = daily_logbooks.id)"
    )


def downgrade() -> None:
    op.drop_constraint("ck_daily_logbooks_matching_status", "daily_logbooks", type_="check")
    op.drop_column("daily_logbooks", "matching_finished_at")
    op.drop_column("daily_logbooks", "matching_started_at")
    op.drop_column("daily_logbooks", "matching_error")
    op.drop_column("daily_logbooks", "matching_status")
