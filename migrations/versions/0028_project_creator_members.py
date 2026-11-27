"""Make each existing project's creating manager a member of it (data only)

New projects get their creating manager as the first member when they are created. This brings
the projects created before that up to date: for each project, the actor of its earliest
"project_created" audit log entry is added as a member, only when all of these hold:

- the account still exists, is active and is still a manager (an admin or pending user can
  never be a member, and a role changed since then must not gain access through this);
- that user is not already a member of the project.

Projects without such an entry (for example older than AUDIT_RETENTION_DAYS) are left as they
are. Nothing is changed on an empty database. The membership's assigned_at is the time the
project was created (from the audit entry). No table or column changes.

Downgrade does nothing: a backfilled membership cannot be told apart from one a manager added,
so none is removed.
"""

import uuid
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0028_project_creator_members"
down_revision: str | None = "0027_swa_upload_files"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MANAGER = "manager"
PROJECT_CREATED = "project_created"

# Only the columns used here, with their types, so ids convert the same way on every database.
projects = sa.table("projects", sa.column("id", sa.Uuid()))
users = sa.table(
    "users", sa.column("id", sa.Uuid()), sa.column("username", sa.String()),
    sa.column("role", sa.String()), sa.column("is_active", sa.Boolean()),
)
members = sa.table(
    "project_members", sa.column("id", sa.Uuid()), sa.column("project_id", sa.Uuid()),
    sa.column("user_id", sa.Uuid()), sa.column("assigned_at", sa.DateTime(timezone=True)),
)
audit_log = sa.table(
    "audit_log", sa.column("created_at", sa.DateTime(timezone=True)), sa.column("actor", sa.String()),
    sa.column("action", sa.String()), sa.column("target_type", sa.String()), sa.column("target_id", sa.String()),
)


def _as_uuid(value: str | None) -> uuid.UUID | None:
    try:
        return uuid.UUID(value) if value else None
    except ValueError:
        return None


def backfill(connection: sa.engine.Connection) -> int:
    """Add the missing creator memberships; returns how many were added (0 on an empty database)."""
    project_ids = set(connection.execute(sa.select(projects.c.id)).scalars())
    if not project_ids:
        return 0

    # The earliest project_created entry of each existing project (its creator and when).
    creators: dict[uuid.UUID, tuple[str, object]] = {}
    created = connection.execute(
        sa.select(audit_log.c.target_id, audit_log.c.actor, audit_log.c.created_at)
        .where(audit_log.c.action == PROJECT_CREATED, audit_log.c.target_type == "project", audit_log.c.actor.is_not(None))
        .order_by(audit_log.c.created_at)
    )
    for target_id, actor, created_at in created:
        project_id = _as_uuid(target_id)
        if project_id in project_ids and project_id not in creators:
            creators[project_id] = (actor, created_at)
    if not creators:
        return 0

    managers = {
        username: user_id
        for user_id, username in connection.execute(
            sa.select(users.c.id, users.c.username).where(users.c.role == MANAGER, users.c.is_active.is_(True))
        )
    }
    existing = set(connection.execute(sa.select(members.c.project_id, members.c.user_id)).tuples())

    rows = []
    for project_id, (actor, created_at) in creators.items():
        user_id = managers.get(actor)
        if user_id is not None and (project_id, user_id) not in existing:
            rows.append({"id": uuid.uuid4(), "project_id": project_id, "user_id": user_id, "assigned_at": created_at})
    if rows:
        connection.execute(sa.insert(members), rows)
    return len(rows)


def upgrade() -> None:
    backfill(op.get_bind())


def downgrade() -> None:
    pass
