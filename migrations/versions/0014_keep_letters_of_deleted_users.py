"""keep the letters of deleted user accounts

An administrator can now delete a user account; the project history stays. A manager's
letter is project history, so it no longer disappears with its recipient:
- project_letters.recipient_username (new, NOT NULL): the recipient's username, filled in from
  users for the existing letters.
- project_letters.recipient_id becomes nullable, and its foreign key ON DELETE SET NULL (it was
  CASCADE): a deleted recipient leaves the letter with only the stored username.
Downgrading refuses to run while letters of deleted accounts exist, so none is lost silently.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0014_keep_letters_of_deleted"
down_revision: str | None = "0013_imported_schedules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Created without a name in 0007, so PostgreSQL's default name.
OLD_FOREIGN_KEY = "project_letters_recipient_id_fkey"
FOREIGN_KEY = "fk_project_letters_recipient_id"


def upgrade() -> None:
    op.add_column("project_letters", sa.Column("recipient_username", sa.String(length=255), nullable=True))
    op.execute(
        "UPDATE project_letters SET recipient_username = users.username FROM users WHERE users.id = project_letters.recipient_id"
    )
    op.alter_column("project_letters", "recipient_username", existing_type=sa.String(length=255), nullable=False)
    op.drop_constraint(OLD_FOREIGN_KEY, "project_letters", type_="foreignkey")
    op.create_foreign_key(FOREIGN_KEY, "project_letters", "users", ["recipient_id"], ["id"], ondelete="SET NULL")
    op.alter_column("project_letters", "recipient_id", existing_type=sa.Uuid(), nullable=True)


def downgrade() -> None:
    orphaned = op.get_bind().execute(sa.text("SELECT count(*) FROM project_letters WHERE recipient_id IS NULL")).scalar_one()
    if orphaned:
        raise RuntimeError(f"{orphaned} letter(s) of deleted user accounts exist. Remove them deliberately before downgrading.")
    op.alter_column("project_letters", "recipient_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_constraint(FOREIGN_KEY, "project_letters", type_="foreignkey")
    op.create_foreign_key(OLD_FOREIGN_KEY, "project_letters", "users", ["recipient_id"], ["id"], ondelete="CASCADE")
    op.drop_column("project_letters", "recipient_username")
