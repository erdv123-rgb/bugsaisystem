"""Keep the last weather forecast per place

weather_cache: the last forecast fetched for a place (latitude/longitude rounded to 2 decimals),
from Open-Meteo or MET Norway, normalized (services/weather_service.py). It is reused for up to
the cache time without an external call, survives restarts and redeploys, and is shown (marked
stale) for up to 24 hours when both weather services fail. Not project data; nothing is copied.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0029_weather_cache"
down_revision: str | None = "0028_project_creator_members"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "weather_cache",
        sa.Column("location_key", sa.String(32), primary_key=True),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("weather_cache")
