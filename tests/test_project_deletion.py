"""Deleting a project (managers only): ALL its data in one transaction, its stored files after
the commit, other projects untouched, and a failure in the middle rolls everything back.

Accounts (test_project_members): maria admin, ana manager, juan/rosa site engineers, pedro
contractor, nobody pending. The project from test_daily_logbooks has juan and pedro as members.
"""

import logging
import uuid
from datetime import date

import pytest
from sqlalchemy import func, literal_column, select

from rag_backend.database.models import (
    ContractorNotification,
    DailyLogbook,
    DocumentMetadata,
    LogbookLineLink,
    LogbookLineLinkHistory,
    LogbookLineMatch,
    ManagerAlert,
    PertCpmRevision,
    Project,
    ProjectActivity,
    ProjectLetter,
    ProjectMember,
    ProjectProgressStatus,
    ProjectSchedulePeriod,
)
from rag_backend.database.repositories import ProjectDeletionRepository
from rag_backend.services.logbook_matching import LlmLineMatch, LlmLineMatches
from rag_backend.services.roles import MANAGER, PROJECT_DELETER_ROLES

from test_daily_logbooks import model, project_id, stored_files, storage  # noqa: F401
from test_dashboard_feeds import existing_letter, review, upload_revision
from test_project_documents import assign
from test_project_members import create_project, people  # noqa: F401
from test_progress_api import CIVIL, link, links_url, logbook_with_lines, save_activities

from conftest import add_swa

# Every table that holds project data, with how to find a project's rows in it.
PROJECT_TABLES = {
    "members": (ProjectMember, lambda pid: ProjectMember.project_id == pid),
    "activities": (ProjectActivity, lambda pid: ProjectActivity.project_id == pid),
    "revisions": (PertCpmRevision, lambda pid: PertCpmRevision.project_id == pid),
    "documents": (DocumentMetadata, lambda pid: DocumentMetadata.project_id == pid),
    "logbooks": (DailyLogbook, lambda pid: DailyLogbook.project_id == pid),
    "links": (LogbookLineLink, lambda pid: LogbookLineLink.project_id == pid),
    "link history": (LogbookLineLinkHistory, lambda pid: LogbookLineLinkHistory.project_id == pid),
    "line matches": (LogbookLineMatch, lambda pid: LogbookLineMatch.project_id == pid),
    "schedule periods": (ProjectSchedulePeriod, lambda pid: ProjectSchedulePeriod.project_id == pid),
    "alerts": (ManagerAlert, lambda pid: ManagerAlert.project_id == pid),
    "letters": (ProjectLetter, lambda pid: ProjectLetter.project_id == pid),
    "progress status": (ProjectProgressStatus, lambda pid: ProjectProgressStatus.project_id == pid),
    "project": (Project, lambda pid: Project.id == pid),
}


async def rows(session_factory, project: str) -> dict[str, int]:
    pid = uuid.UUID(project)
    async with session_factory() as session:
        counts = {
            name: int((await session.execute(select(func.count()).select_from(table).where(where(pid)))).scalar_one())
            for name, (table, where) in PROJECT_TABLES.items()
        }
        letters = select(ProjectLetter.id).where(ProjectLetter.project_id == pid)
        counts["notifications"] = int((await session.execute(
            select(func.count()).select_from(ContractorNotification)
            .where((ContractorNotification.project_id == pid) | ContractorNotification.letter_id.in_(letters))
        )).scalar_one())
    return counts


async def full_project(client, people, project, model, session_factory) -> None:  # noqa: F811
    """Members, PERT-CPM baseline, activities and bar chart periods, a revision, a verified logbook
    with the AI's matches and links (and their history), the manager's SWA (a progress status and
    notice), and a manager's letter (with its notification)."""
    await save_activities(client, people, project)  # uploads the baseline file, then the activities
    await add_swa(session_factory, project, "2026-01-10", {"A1": 50.0}, 20.0)  # the actual progress
    async with session_factory() as session:  # as saved with a bar chart's period headers
        session.add(ProjectSchedulePeriod(project_id=uuid.UUID(project), sort_order=0, label="January 2026", start_date=date(2026, 1, 1), end_date=date(2026, 1, 31)))
        await session.commit()
    model.matching.answer = LlmLineMatches(matches=[LlmLineMatch(line_id="L1", activity_code="A1", confidence=0.9, reason="Digging is A1.")])
    revision = await upload_revision(client, people["headers"]["ana"], project)
    assert revision.status_code == 201, revision.text
    # Confirmed as a plan change: the managers' alert and the contractor's plan change notice.
    confirmed = await review(client, people["headers"]["ana"], project, revision.json()["id"])
    assert confirmed.status_code == 200, confirmed.text
    logbook = (await logbook_with_lines(client, people, project, model, "2026-01-10", ["A1 digging", "Housekeeping"]))["id"]
    juan = people["headers"]["juan"]
    await link(client, juan, project, logbook, 0, link_type="activity", activity_code="A1")
    await link(client, juan, project, logbook, 0, link_type="activity", activity_code="A1")
    rejected = await client.post(links_url(project, logbook).replace("/links", "/matches/reject"), headers=juan, json={"category": CIVIL, "line_index": 1})
    assert rejected.status_code == 200, rejected.text
    # Today's progress read records the status (from the SWA) and the contractor's notice.
    assert (await client.get(f"/api/v1/projects/{project}/progress", headers=people["headers"]["ana"])).status_code == 200
    await existing_letter(session_factory, project, people["ids"]["pedro"], category="project_concern", subject="Slippage", body="Catch-up plan, please.")


@pytest.fixture
async def two_projects(client, people, project_id, model, session_factory):  # noqa: F811
    """The project to delete (every kind of data) and another project with its own data."""
    await full_project(client, people, project_id, model, session_factory)
    other = await create_project(client, people["headers"]["ana"], "PRJ-KEEP")
    await assign(client, people, other, "pedro")
    await save_activities(client, people, other)
    before = await rows(session_factory, project_id)
    assert all(count > 0 for count in before.values()), before  # really every kind of data
    return project_id, other


def test_only_managers_delete_projects() -> None:
    assert PROJECT_DELETER_ROLES == (MANAGER,)


def test_children_are_deleted_before_the_rows_they_refer_to() -> None:
    """The tests run on SQLite without foreign key checks, so the order PostgreSQL's ON DELETE
    RESTRICT needs is checked against the models' foreign keys instead."""
    scopes = ProjectDeletionRepository(None)._scopes(uuid.uuid4(), [])
    order = [table.__table__.name for _, table, _ in scopes]
    assert len(order) == len(set(order))
    for position, name in enumerate(order):
        table = scopes[position][1].__table__
        for foreign_key in table.foreign_keys:
            parent = foreign_key.column.table.name
            if parent in order and parent != name:
                assert order.index(parent) > position, f"{name} refers to {parent}, which must be deleted after it"
    # Every table with a project_id (or reaching a project through one) is covered.
    with_project = {table.name for table in Project.metadata.sorted_tables if "project_id" in table.c} | {"projects"}
    assert with_project <= set(order), with_project - set(order)


async def test_a_manager_deletes_the_project_and_all_its_data(client, people, two_projects, storage, session_factory, caplog) -> None:  # noqa: F811
    project, other = two_projects
    other_before = await rows(session_factory, other)
    async with session_factory() as session:
        own_files = {d.storage_key for d in (await session.execute(select(DocumentMetadata).where(DocumentMetadata.project_id == uuid.UUID(project)))).scalars()}
    assert len(own_files) == 3  # baseline, revision, logbook scan
    assert own_files <= {str(path.relative_to(storage.root)).replace("\\", "/") for path in stored_files(storage)}

    summary = await client.get(f"/api/v1/projects/{project}/deletion-summary", headers=people["headers"]["ana"])
    assert summary.status_code == 200, summary.text
    assert summary.json()["project_code"] == "PRJ-LOG"
    expected = summary.json()["counts"]
    # 3 members: the two assigned users and ana, the manager who created it (migration 0028).
    assert expected["members"] == 3 and expected["documents"] == 3 and expected["daily logbooks"] == 1 and expected["logbook links"] == 1

    with caplog.at_level(logging.INFO, logger="rag_backend.api.routes"):
        response = await client.delete(f"/api/v1/projects/{project}", headers=people["headers"]["ana"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted"] == project and body["project_code"] == "PRJ-LOG"
    assert {name: count for name, count in body["counts"].items() if name != "project"} == expected
    # Who deleted which project, with the counts.
    assert any("Project PRJ-LOG" in record.getMessage() and "deleted by ana" in record.getMessage() for record in caplog.records)

    # Nothing of the project remains in any table, and its stored files are removed.
    assert set((await rows(session_factory, project)).values()) == {0}
    remaining_files = {str(path.relative_to(storage.root)).replace("\\", "/") for path in stored_files(storage)}
    assert not own_files & remaining_files
    # The other project is untouched (data and files).
    assert await rows(session_factory, other) == other_before
    assert remaining_files
    # The deleted project is gone everywhere.
    assert (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["ana"])).status_code == 404
    assert project not in [item["id"] for item in (await client.get("/api/v1/projects", headers=people["headers"]["ana"])).json()]
    notices = (await client.get("/api/v1/notifications", headers=people["headers"]["pedro"])).json()["notifications"]
    assert all((item["letter"] or item["progress"] or item["plan_change"])["project_id"] != project for item in notices)


@pytest.mark.parametrize("username", ["juan", "pedro", "maria", "nobody"])
async def test_other_roles_cannot_delete_a_project(client, people, two_projects, session_factory, username) -> None:  # noqa: F811
    project, _ = two_projects
    before = await rows(session_factory, project)
    headers = people["headers"][username]
    assert (await client.delete(f"/api/v1/projects/{project}", headers=headers)).status_code == 403
    assert (await client.get(f"/api/v1/projects/{project}/deletion-summary", headers=headers)).status_code == 403
    assert await rows(session_factory, project) == before


async def test_an_unknown_project_is_404(client, people) -> None:  # noqa: F811
    unknown = uuid.uuid4()
    assert (await client.delete(f"/api/v1/projects/{unknown}", headers=people["headers"]["ana"])).status_code == 404
    assert (await client.get(f"/api/v1/projects/{unknown}/deletion-summary", headers=people["headers"]["ana"])).status_code == 404
    assert (await client.delete("/api/v1/projects/not-a-uuid", headers=people["headers"]["ana"])).status_code == 422
    assert (await client.delete(f"/api/v1/projects/{unknown}", headers={})).status_code == 401


async def test_a_failure_in_the_middle_rolls_everything_back(client, people, two_projects, storage, session_factory, monkeypatch) -> None:  # noqa: F811
    project, other = two_projects
    before, other_before = await rows(session_factory, project), await rows(session_factory, other)
    files_before = stored_files(storage)
    original = ProjectDeletionRepository._scopes

    def failing_after_letters(self, project_id, document_ids):
        scopes = original(self, project_id, document_ids)
        index = [name for name, _, _ in scopes].index("letters") + 1  # links, logbooks, notices, alerts and letters already deleted
        return [*scopes[:index], ("broken step", ProjectMember, literal_column("no_such_column") == 1), *scopes[index:]]

    monkeypatch.setattr(ProjectDeletionRepository, "_scopes", failing_after_letters)
    response = await client.delete(f"/api/v1/projects/{project}", headers=people["headers"]["ana"])
    assert response.status_code == 500
    assert response.json()["detail"] == "The project could not be deleted. Nothing was removed; please try again."
    assert await rows(session_factory, project) == before
    assert await rows(session_factory, other) == other_before
    assert stored_files(storage) == files_before  # files are only removed after a commit


async def test_a_file_that_cannot_be_removed_does_not_fail_the_request(client, people, two_projects, storage, session_factory, monkeypatch, caplog) -> None:  # noqa: F811
    project, _ = two_projects

    def broken_delete(key):
        raise OSError("disk busy")

    monkeypatch.setattr(storage, "delete", broken_delete)
    with caplog.at_level(logging.WARNING, logger="rag_backend.api.routes"):
        response = await client.delete(f"/api/v1/projects/{project}", headers=people["headers"]["ana"])
    assert response.status_code == 200, response.text
    assert set((await rows(session_factory, project)).values()) == {0}
    assert any("could not be removed: disk busy" in record.getMessage() for record in caplog.records)
