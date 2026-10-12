"""add Google sign-in fields and roles to users

Existing accounts get role 'pending' and keep their passwords. An administrator assigns
roles with `python -m rag_backend.manage_users set-role <username> <role>`.
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0003_google_auth_roles"
down_revision: str | None = "0002_users"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLE_CHECK = "role IN ('pending', 'admin', 'site_engineer', 'contractor', 'manager')"


def upgrade() -> None:
    op.add_column("users", sa.Column("email", sa.String(length=320), nullable=True))
    op.add_column("users", sa.Column("google_subject_id", sa.String(length=255), nullable=True))
    op.add_column("users", sa.Column("name", sa.String(length=255), nullable=True))
    op.add_column(
        "users",
        sa.Column("role", sa.String(length=32), server_default="pending", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    # Google-only accounts have no password.
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=True)
    op.create_unique_constraint("uq_users_email", "users", ["email"])
    op.create_unique_constraint("uq_users_google_subject_id", "users", ["google_subject_id"])
    op.create_check_constraint("ck_users_role", "users", ROLE_CHECK)


def downgrade() -> None:
    # Fails if Google-only accounts (without a password) exist; remove them first.
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.drop_constraint("uq_users_google_subject_id", "users", type_="unique")
    op.drop_constraint("uq_users_email", "users", type_="unique")
    op.alter_column("users", "password_hash", existing_type=sa.String(length=255), nullable=False)
    op.drop_column("users", "updated_at")
    op.drop_column("users", "role")
    op.drop_column("users", "name")
    op.drop_column("users", "google_subject_id")
    op.drop_column("users", "email")
