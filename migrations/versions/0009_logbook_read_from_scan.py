"""daily logbooks are read from the scan by the model (no separate OCR text)

- daily_logbooks.ocr_text becomes nullable: the scan is sent to Gemini directly, so new
  logbooks have no LlamaParse transcription. Existing rows keep their text unchanged.
Downgrading makes the column NOT NULL again; logbooks without a transcription get an empty
text (no logbook is removed or changed otherwise).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0009_logbook_read_from_scan"
down_revision: str | None = "0008_daily_logbooks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("daily_logbooks", "ocr_text", existing_type=sa.Text(), nullable=True)


def downgrade() -> None:
    op.execute(sa.text("UPDATE daily_logbooks SET ocr_text = '' WHERE ocr_text IS NULL"))
    op.alter_column("daily_logbooks", "ocr_text", existing_type=sa.Text(), nullable=False)
