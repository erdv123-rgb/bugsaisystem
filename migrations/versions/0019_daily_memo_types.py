"""Daily Memo types and hidden citations

- dss_documents.memo_type: the Daily Memo's type (nine types); NULL for a Catch-up Plan. The
  Daily Memoranda generated before are Daily Site Reports.
- dss_documents.notes: the manager's notes for the memo (up to 2,000 characters).
- dss_documents.cited_body: the generated text WITH the fact IDs, kept for audit; body becomes
  the clean letter text the manager previews and edits (the documents generated before keep
  their text in both).
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0019_daily_memo_types"
down_revision: str | None = "0018_dss_documents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MEMO_TYPE_CHECK = (
    "memo_type IN ('site_report', 'manpower', 'equipment', 'materials', 'safety', 'weather', 'site_instruction', "
    "'quality', 'incident')"
)


def upgrade() -> None:
    op.add_column("dss_documents", sa.Column("memo_type", sa.String(32), nullable=True))
    op.add_column("dss_documents", sa.Column("notes", sa.String(2000), nullable=True))
    op.add_column("dss_documents", sa.Column("cited_body", sa.String(20000), nullable=True))
    op.execute("UPDATE dss_documents SET memo_type = 'site_report' WHERE kind = 'daily_memorandum'")
    op.execute("UPDATE dss_documents SET cited_body = body WHERE body IS NOT NULL")
    op.create_check_constraint("ck_dss_documents_memo_type", "dss_documents", MEMO_TYPE_CHECK)


def downgrade() -> None:
    op.drop_constraint("ck_dss_documents_memo_type", "dss_documents", type_="check")
    op.drop_column("dss_documents", "cited_body")
    op.drop_column("dss_documents", "notes")
    op.drop_column("dss_documents", "memo_type")
