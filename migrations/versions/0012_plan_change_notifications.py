"""plan change notifications for contractors

- contractor_notifications may now also be a plan change notice (kind 'plan_change'): a
  manager or a site engineer confirmed a PERT-CPM revision as a significant plan change. New
  nullable column revision_id (the confirmed revision; removed with it). The check constraints
  are widened to the new kind; no existing row is changed.
Downgrading refuses to run while plan change notices exist, so none is lost silently.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0012_plan_change_notifications"
down_revision: str | None = "0011_progress_notifications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_KINDS = "kind IN ('letter', 'progress_status')"
KINDS = "kind IN ('letter', 'progress_status', 'plan_change')"
OLD_FIELDS_CHECK = (
    "(kind = 'letter' AND letter_id IS NOT NULL)"
    " OR (kind = 'progress_status' AND letter_id IS NULL AND project_id IS NOT NULL"
    " AND message IS NOT NULL AND progress_status IS NOT NULL)"
)
FIELDS_CHECK = (
    "(kind = 'letter' AND letter_id IS NOT NULL)"
    " OR (kind = 'progress_status' AND letter_id IS NULL AND project_id IS NOT NULL"
    " AND message IS NOT NULL AND progress_status IS NOT NULL)"
    " OR (kind = 'plan_change' AND letter_id IS NULL AND project_id IS NOT NULL"
    " AND message IS NOT NULL AND revision_id IS NOT NULL)"
)


def upgrade() -> None:
    op.add_column("contractor_notifications", sa.Column("revision_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_contractor_notifications_revision_id", "contractor_notifications", "pert_cpm_revisions", ["revision_id"], ["id"], ondelete="CASCADE"
    )
    op.create_unique_constraint("uq_contractor_notifications_revision_recipient", "contractor_notifications", ["revision_id", "recipient_id"])
    op.drop_constraint("ck_contractor_notifications_kind", "contractor_notifications", type_="check")
    op.create_check_constraint("ck_contractor_notifications_kind", "contractor_notifications", KINDS)
    op.drop_constraint("ck_contractor_notifications_fields", "contractor_notifications", type_="check")
    op.create_check_constraint("ck_contractor_notifications_fields", "contractor_notifications", FIELDS_CHECK)


def downgrade() -> None:
    remaining = op.get_bind().execute(
        sa.text("SELECT count(*) FROM contractor_notifications WHERE kind = 'plan_change'")
    ).scalar_one()
    if remaining:
        raise RuntimeError(f"{remaining} plan change notification(s) exist. Remove them deliberately before downgrading.")
    op.drop_constraint("ck_contractor_notifications_fields", "contractor_notifications", type_="check")
    op.create_check_constraint("ck_contractor_notifications_fields", "contractor_notifications", OLD_FIELDS_CHECK)
    op.drop_constraint("ck_contractor_notifications_kind", "contractor_notifications", type_="check")
    op.create_check_constraint("ck_contractor_notifications_kind", "contractor_notifications", OLD_KINDS)
    op.drop_constraint("uq_contractor_notifications_revision_recipient", "contractor_notifications", type_="unique")
    op.drop_constraint("fk_contractor_notifications_revision_id", "contractor_notifications", type_="foreignkey")
    op.drop_column("contractor_notifications", "revision_id")
