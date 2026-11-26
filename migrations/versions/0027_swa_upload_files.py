"""Keep the uploaded SWA Excel file

swa_uploads.storage_key: where the SWA's original Excel file is stored (DocumentStorage,
"swa_upload/<upload id>.xlsx"), so the manager can download it again. Null for the SWAs uploaded
before the file was kept.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0027_swa_upload_files"
down_revision: str | None = "0026_swa_uploads"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("swa_uploads", sa.Column("storage_key", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("swa_uploads", "storage_key")
