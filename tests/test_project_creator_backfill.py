"""Migration 0028: existing projects get their creating manager (from the audit log) as a member."""

import importlib.util
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from rag_backend.database.models import AuditLogEntry, ProjectMember, User
from rag_backend.database.repositories import ProjectRepository, UserRepository

# maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending.
from test_project_members import people  # noqa: F401

VERSIONS = Path(__file__).resolve().parent.parent / "migrations" / "versions"
CREATED_AT = datetime(2026, 3, 1, 8, 0, tzinfo=timezone.utc)


def load_migration():
    path = VERSIONS / "0028_project_creator_members.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


migration = load_migration()


async def run_backfill(session_factory) -> int:
    async with session_factory() as session:
        added = await session.run_sync(lambda sync_session: migration.backfill(sync_session.connection()))
        await session.commit()
    return added


async def old_project(session_factory, code: str):
    """A project as created before the change: no membership."""
    async with session_factory() as session:
        project = await ProjectRepository(session).create_project(code, f"Project {code}", "Tuguegarao City", date(2026, 1, 5), date(2026, 12, 20))
    return project.id


async def created_by(session_factory, project_id, actor: str | None, when: datetime = CREATED_AT) -> None:
    async with session_factory() as session:
        session.add(AuditLogEntry(created_at=when, actor=actor, action="project_created", target_type="project", target_id=str(project_id)))
        await session.commit()


async def memberships(session_factory) -> set[tuple[uuid.UUID, str]]:
    async with session_factory() as session:
        rows = await session.execute(select(ProjectMember.project_id, User.username).join(User, ProjectMember.user_id == User.id))
        return set(rows.tuples())


def test_0028_follows_0027() -> None:
    assert migration.down_revision == "0027_swa_upload_files"
    assert len(migration.revision) <= 32  # alembic_version.version_num is VARCHAR(32)


async def test_an_empty_database_is_left_unchanged(session_factory) -> None:
    assert await run_backfill(session_factory) == 0
    assert await memberships(session_factory) == set()


async def test_the_creating_manager_becomes_a_member(client, people, session_factory) -> None:  # noqa: F811
    project = await old_project(session_factory, "OLD-1")
    await created_by(session_factory, project, "ana")

    assert await run_backfill(session_factory) == 1
    assert await memberships(session_factory) == {(project, "ana")}
    async with session_factory() as session:
        member = (await session.execute(select(ProjectMember))).scalar_one()
    assert member.assigned_at.replace(tzinfo=timezone.utc) == CREATED_AT  # when the project was created
    # Running it again adds nothing.
    assert await run_backfill(session_factory) == 0


async def test_only_safe_memberships_are_added(client, people, session_factory) -> None:  # noqa: F811
    already = await old_project(session_factory, "OLD-MEMBER")
    await created_by(session_factory, already, "ana")
    async with session_factory() as session:
        await ProjectRepository(session).add_member(already, uuid.UUID(people["ids"]["ana"]))

    by_admin = await old_project(session_factory, "OLD-ADMIN")
    await created_by(session_factory, by_admin, "maria")  # an admin can never be a member
    by_engineer = await old_project(session_factory, "OLD-NOW-ENGINEER")
    await created_by(session_factory, by_engineer, "juan")  # not a manager (role changed since)
    by_unknown = await old_project(session_factory, "OLD-UNKNOWN")
    await created_by(session_factory, by_unknown, "deleted-user")
    by_cli = await old_project(session_factory, "OLD-NO-ACTOR")
    await created_by(session_factory, by_cli, None)
    no_entry = await old_project(session_factory, "OLD-NO-ENTRY")  # e.g. past the audit retention
    await created_by(session_factory, uuid.uuid4(), "ana")  # a project deleted since

    assert await run_backfill(session_factory) == 0
    assert await memberships(session_factory) == {(already, "ana")}  # unchanged, no duplicate
    assert no_entry is not None


async def test_a_deactivated_manager_is_not_added(client, people, session_factory) -> None:  # noqa: F811
    project = await old_project(session_factory, "OLD-INACTIVE")
    await created_by(session_factory, project, "ana")
    async with session_factory() as session:
        users = UserRepository(session)
        await users.update_user(await users.get_by_username("ana"), is_active=False)

    assert await run_backfill(session_factory) == 0
    assert await memberships(session_factory) == set()


async def test_the_earliest_creation_entry_counts(client, people, session_factory) -> None:  # noqa: F811
    project = await old_project(session_factory, "OLD-TWICE")
    await created_by(session_factory, project, "maria", CREATED_AT)  # earliest: an admin, so nothing
    await created_by(session_factory, project, "ana", CREATED_AT + timedelta(minutes=5))

    assert await run_backfill(session_factory) == 0
    assert await memberships(session_factory) == set()
