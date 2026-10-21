"""An administrator deletes a user account: typed-username confirmation, never one's own account
or the last active administrator, the account's memberships, notifications, sessions and personal
documents removed, and ALL project history kept (a letter keeps its recipient's username).

maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from conftest import upload
from rag_backend.database.models import ContractorNotification, DocumentMetadata, Project, ProjectLetter, ProjectMember, User
from rag_backend.database.repositories import UserDeletionRepository

from test_pert_cpm_submission import DETAILS, PDF, storage, stored, submit  # noqa: F401
from test_project_members import people  # noqa: F401


def user_url(username: str) -> str:
    return f"/api/v1/admin/users/{username}"


async def delete_user(client, headers, username: str, confirm: str | None = None):
    return await client.request("DELETE", user_url(username), headers=headers, json={"confirm_username": confirm or username})


async def project_with_history(client, people) -> str:  # noqa: F811
    """ana's project with its PERT-CPM baseline, juan and pedro as members, and a letter to pedro."""
    ana = people["headers"]["ana"]
    project = (await submit(client, ana)).json()["id"]
    for username in ("juan", "pedro"):
        added = await client.post(f"/api/v1/projects/{project}/members", json={"user_id": people["ids"][username]}, headers=ana)
        assert added.status_code == 201, added.text
    letter = await client.post(
        f"/api/v1/projects/{project}/letters", headers=ana,
        json={"recipient_id": people["ids"]["pedro"], "category": "other", "subject": "Site meeting", "body": "Monday 8 AM."},
    )
    assert letter.status_code == 201, letter.text
    return project


async def count(session_factory, model, *conditions) -> int:
    async with session_factory() as session:
        return int((await session.execute(select(func.count()).select_from(model).where(*conditions))).scalar_one())


async def test_deleting_a_contractor_keeps_the_letter_and_the_project(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await project_with_history(client, people)
    pedro = people["headers"]["pedro"]
    assert len((await client.get("/api/v1/notifications", headers=pedro)).json()["notifications"]) == 1

    response = await delete_user(client, people["headers"]["maria"], "pedro")
    assert response.status_code == 200, response.text
    assert response.json() == {"username": "pedro", "counts": {"memberships": 1, "notifications": 1, "letters_kept": 1, "documents": 0}}

    # The account and everything that was only the account's are gone...
    assert await count(session_factory, User, User.username == "pedro") == 0
    assert await count(session_factory, ProjectMember, ProjectMember.user_id == uuid.UUID(people["ids"]["pedro"])) == 0
    assert await count(session_factory, ContractorNotification) == 0
    # ...its sessions end at once...
    assert (await client.get("/api/v1/auth/me", headers=pedro)).status_code == 401
    # ...and the project history stays: the letter keeps the recipient's username.
    letters = (await client.get(f"/api/v1/projects/{project}/letters", headers=people["headers"]["ana"])).json()
    assert [(l["subject"], l["recipient_username"], l["recipient_id"], l["recipient_deleted"]) for l in letters] == [
        ("Site meeting", "pedro", None, True)
    ]
    members = (await client.get(f"/api/v1/projects/{project}/members", headers=people["headers"]["ana"])).json()
    assert [m["username"] for m in members] == ["juan"]
    assert await count(session_factory, ProjectLetter) == 1


async def test_deleting_the_manager_keeps_the_projects_they_created(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await project_with_history(client, people)
    files_before = stored(storage)

    response = await delete_user(client, people["headers"]["maria"], "ana")
    assert response.status_code == 200, response.text

    # The project, its baseline file and the letter ana sent all stay, with ana's username.
    assert await count(session_factory, Project) == 1
    async with session_factory() as session:
        baseline = (await session.execute(select(DocumentMetadata).where(DocumentMetadata.document_type == "pert_cpm"))).scalar_one()
        letter = (await session.execute(select(ProjectLetter))).scalar_one()
    assert str(baseline.project_id) == project and baseline.user_id == "ana"
    assert letter.sender_username == "ana" and letter.recipient_username == "pedro"
    assert stored(storage) == files_before == [PDF]
    # The project's members still open it.
    assert (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["juan"])).status_code == 200


async def test_personal_documents_are_removed_with_their_vectors(client, people, vector_store, session_factory, monkeypatch) -> None:  # noqa: F811
    juan = people["headers"]["juan"]
    file_id = (await upload(client, juan, "notes.txt", b"juan's site notes")).json()["file_id"]
    other = (await upload(client, people["headers"]["rosa"], "rosa.txt", b"rosa's notes")).json()["file_id"]
    removed: list[str] = []
    original = vector_store.delete_file
    monkeypatch.setattr(vector_store, "delete_file", lambda file: (removed.append(file), original(file))[1])

    response = await delete_user(client, people["headers"]["maria"], "juan")
    assert response.status_code == 200, response.text
    assert response.json()["counts"]["documents"] == 1
    assert removed == [file_id]  # after the commit, only the deleted account's document
    listed = (await client.get("/api/v1/admin/documents", headers=people["headers"]["maria"])).json()
    assert [item["file_id"] for item in listed] == [other]


async def test_the_deletion_must_be_confirmed_and_allowed(client, people, storage, session_factory, monkeypatch) -> None:  # noqa: F811
    maria = people["headers"]["maria"]
    # The username must be typed exactly.
    wrong = await delete_user(client, maria, "pedro", confirm="Pedro")
    assert wrong.status_code == 422 and wrong.json()["detail"] == 'Type the username "pedro" to confirm the deletion.'
    missing_body = await client.request("DELETE", user_url("pedro"), headers=maria)
    assert missing_body.status_code == 422
    # Never one's own account, never an unknown one.
    own = await delete_user(client, maria, "maria")
    assert own.status_code == 409 and own.json()["detail"] == "You cannot delete your own account."
    assert (await delete_user(client, maria, "ghost")).status_code == 404
    # Admins only.
    for username in ("ana", "juan", "pedro", "nobody"):
        assert (await delete_user(client, people["headers"][username], "rosa")).status_code == 403, username
    assert (await client.request("DELETE", user_url("rosa"), json={"confirm_username": "rosa"})).status_code == 401
    assert await count(session_factory, User) == 7  # the six accounts and the deactivated one


async def test_the_last_active_admin_is_never_deleted(client, people, session_factory, monkeypatch) -> None:  # noqa: F811
    # Another active admin may be deleted while one remains.
    async with session_factory() as session:
        lea = (await session.execute(select(User).where(User.username == "rosa"))).scalar_one()
        lea.role = "admin"
        await session.commit()
    assert (await delete_user(client, people["headers"]["maria"], "rosa")).status_code == 200
    # If the target were the last active admin (for example after a concurrent change), it is refused.
    async with session_factory() as session:
        juan = (await session.execute(select(User).where(User.username == "juan"))).scalar_one()
        juan.role = "admin"
        await session.commit()

    async def only_one(self):
        return 1

    monkeypatch.setattr(UserDeletionRepository, "count_active_admins", only_one)
    response = await delete_user(client, people["headers"]["maria"], "juan")
    assert response.status_code == 409
    assert response.json()["detail"] == "This is the last active administrator and cannot be deleted."
    assert await count(session_factory, User, User.username == "juan") == 1


async def test_a_failed_deletion_removes_nothing(client, people, storage, session_factory, monkeypatch) -> None:  # noqa: F811
    await project_with_history(client, people)

    async def failing_commit(self):
        raise RuntimeError("database connection lost")

    monkeypatch.setattr(AsyncSession, "commit", failing_commit)
    response = await delete_user(client, people["headers"]["maria"], "pedro")
    monkeypatch.undo()
    assert response.status_code == 500
    assert await count(session_factory, User, User.username == "pedro") == 1
    assert await count(session_factory, ProjectMember, ProjectMember.user_id == uuid.UUID(people["ids"]["pedro"])) == 1
    assert await count(session_factory, ContractorNotification) == 1
    async with session_factory() as session:
        letter = (await session.execute(select(ProjectLetter))).scalar_one()
    assert str(letter.recipient_id) == people["ids"]["pedro"]


async def test_deactivating_still_suspends_without_deleting(client, people, session_factory) -> None:  # noqa: F811
    response = await client.patch(user_url("pedro"), headers=people["headers"]["maria"], json={"is_active": False})
    assert response.status_code == 200 and response.json()["is_active"] is False
    assert await count(session_factory, User, User.username == "pedro") == 1
