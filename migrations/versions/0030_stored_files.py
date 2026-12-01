"""Keep uploaded original files in the database

stored_files: the bytes of each uploaded original file (PERT-CPM files, logbook scans, SWA Excel
files), by the storage_key its own row already holds. Until now they were only written to the
server's disk, which a host without a lasting disk (Render free) empties on every restart.

Nothing is copied here: files still on a server's disk are copied into the table the first time
they are opened (services/document_storage.py).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0030_stored_files"
down_revision: str | None = "0029_weather_cache"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "stored_files",
        sa.Column("storage_key", sa.String(255), primary_key=True),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("stored_files")
