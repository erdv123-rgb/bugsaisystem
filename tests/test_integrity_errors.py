"""An IntegrityError names its cause only when it really is that constraint; anything else is
logged and reported as a general failure (never as "this project code already exists")."""

import logging

from sqlalchemy.exc import IntegrityError

from rag_backend.database.errors import violates_unique
from rag_backend.database.repositories import ProjectRepository

from test_projects import VALID_PROJECT, people, project_count  # noqa: F401


def integrity_error(message: str) -> IntegrityError:
    return IntegrityError("INSERT ...", {}, Exception(message))


def test_unique_constraint_is_recognised_on_postgresql_and_sqlite() -> None:
    postgres = integrity_error('duplicate key value violates unique constraint "uq_projects_project_code"')
    sqlite = integrity_error("UNIQUE constraint failed: projects.project_code")
    for error in (postgres, sqlite):
        assert violates_unique(error, "uq_projects_project_code", "projects.project_code")
    # Another unique key, a foreign key or a check is not the duplicate project code.
    for message in (
        'insert or update on table "document_metadata" violates foreign key constraint "document_metadata_project_id_fkey"',
        "FOREIGN KEY constraint failed",
        "UNIQUE constraint failed: project_members.project_id, project_members.user_id",
        'new row for relation "projects" violates check constraint "ck_projects_status"',
    ):
        assert not violates_unique(integrity_error(message), "uq_projects_project_code", "projects.project_code"), message
    # Several columns must match all of them, in order.
    members = integrity_error("UNIQUE constraint failed: project_members.project_id, project_members.user_id")
    assert violates_unique(members, "uq_project_members_project_user", "project_members.project_id", "project_members.user_id")
    assert not violates_unique(members, "uq_project_members_project_user", "project_members.project_id")


async def test_another_constraint_is_logged_and_not_called_a_duplicate(client, people, session_factory, monkeypatch, caplog) -> None:  # noqa: F811
    async def failing_create(self, **_values):
        raise integrity_error('insert or update on table "projects" violates foreign key constraint "x_fkey"')

    monkeypatch.setattr(ProjectRepository, "create_project", failing_create)
    with caplog.at_level(logging.ERROR, logger="rag_backend.api.routes"):
        response = await client.post("/api/v1/projects", json=VALID_PROJECT, headers=people["ana"])
    assert response.status_code == 500
    assert response.json()["detail"] == "The project could not be created."
    assert any("Project could not be created" in record.getMessage() and "x_fkey" in record.getMessage() for record in caplog.records)
    assert await project_count(session_factory) == 0
