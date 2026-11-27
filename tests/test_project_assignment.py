"""Project assignment page support: the users who may be added to a project."""

import uuid

import pytest

# Accounts of the project-assignment tests: maria admin, ana manager, juan/rosa site
# engineers, pedro contractor, nobody pending, lito deactivated site engineer.
from test_project_members import create_project, people  # noqa: F401

FIELDS = {"user_id", "username", "name", "email", "role"}


@pytest.fixture
async def project_id(client, people):  # noqa: F811
    return await create_project(client, people["headers"]["ana"], "PRJ-ASSIGN")


async def assignable(client, headers, project_id: str):
    return await client.get(f"/api/v1/projects/{project_id}/assignable-users", headers=headers)


async def add(client, headers, project_id: str, user_id: str):
    return await client.post(f"/api/v1/projects/{project_id}/members", json={"user_id": user_id}, headers=headers)


async def test_the_manager_gets_assignable_users(client, people, project_id) -> None:  # noqa: F811
    response = await assignable(client, people["headers"]["ana"], project_id)

    assert response.status_code == 200
    users = response.json()
    assert all(set(user) == FIELDS for user in users)
    # Every active user with a project role who is not a member yet; never the admin, the pending
    # or the deactivated account, and not ana, who created the project and so is already a member.
    assert [user["username"] for user in users] == ["juan", "pedro", "rosa"]
    assert {user["username"]: user["role"] for user in users}["pedro"] == "contractor"
    assert {user["username"]: user["user_id"] for user in users}["juan"] == people["ids"]["juan"]


async def test_the_creating_manager_is_a_member_from_the_start(client, people, project_id) -> None:  # noqa: F811
    members = (await client.get(f"/api/v1/projects/{project_id}/members", headers=people["headers"]["ana"])).json()

    assert [(member["username"], member["role"]) for member in members] == [("ana", "manager")]
    # So adding themselves again is refused, like any member.
    response = await add(client, people["headers"]["ana"], project_id, people["ids"]["ana"])
    assert response.status_code == 409


async def test_an_admin_is_never_a_project_member(client, people, project_id) -> None:  # noqa: F811
    response = await add(client, people["headers"]["ana"], project_id, people["ids"]["maria"])
    assert response.status_code == 400
    assert response.json()["detail"] == "Administrators manage accounts only and cannot be project members."
    assert (await assignable(client, people["headers"]["maria"], project_id)).status_code == 403


async def test_members_are_not_assignable_again(client, people, project_id) -> None:  # noqa: F811
    assert (await add(client, people["headers"]["ana"], project_id, people["ids"]["juan"])).status_code == 201

    usernames = [user["username"] for user in (await assignable(client, people["headers"]["ana"], project_id)).json()]

    assert "juan" not in usernames
    assert "nobody" not in usernames and "lito" not in usernames


async def test_site_engineers_never_get_assignable_users(client, people, project_id) -> None:  # noqa: F811
    assert (await assignable(client, people["headers"]["juan"], project_id)).status_code == 403
    await add(client, people["headers"]["ana"], project_id, people["ids"]["juan"])
    # Not even on their own project: only managers manage members.
    assert (await assignable(client, people["headers"]["juan"], project_id)).status_code == 403


@pytest.mark.parametrize("username", ["pedro", "nobody"])
async def test_contractor_and_pending_cannot_list_assignable_users(client, people, project_id, username) -> None:  # noqa: F811
    if username == "pedro":
        await add(client, people["headers"]["ana"], project_id, people["ids"]["pedro"])  # even as a member
    assert (await assignable(client, people["headers"][username], project_id)).status_code == 403


async def test_assignable_users_requires_sign_in_and_an_existing_project(client, people) -> None:  # noqa: F811
    assert (await client.get(f"/api/v1/projects/{uuid.uuid4()}/assignable-users")).status_code == 401
    assert (await assignable(client, people["headers"]["ana"], str(uuid.uuid4()))).status_code == 404


async def test_assignment_flow_add_then_remove(client, people, project_id) -> None:  # noqa: F811
    manager = people["headers"]["ana"]
    rosa = next(user for user in (await assignable(client, manager, project_id)).json() if user["username"] == "rosa")

    # Add with the user_id returned by assignable-users (the existing member endpoint).
    assert (await add(client, manager, project_id, rosa["user_id"])).status_code == 201
    members = (await client.get(f"/api/v1/projects/{project_id}/members", headers=manager)).json()
    assert [member["username"] for member in members] == ["ana", "rosa"]
    assert "rosa" not in [user["username"] for user in (await assignable(client, manager, project_id)).json()]
    # The new member now sees the project on their homepage.
    assert [project["id"] for project in (await client.get("/api/v1/projects/me", headers=people["headers"]["rosa"])).json()] == [project_id]

    # Remove with the existing member endpoint.
    response = await client.delete(f"/api/v1/projects/{project_id}/members/{rosa['user_id']}", headers=manager)
    assert response.status_code == 200
    assert [member["username"] for member in (await client.get(f"/api/v1/projects/{project_id}/members", headers=manager)).json()] == ["ana"]
    assert "rosa" in [user["username"] for user in (await assignable(client, manager, project_id)).json()]
    assert (await client.get("/api/v1/projects/me", headers=people["headers"]["rosa"])).json() == []


async def test_pending_user_still_cannot_be_added_directly(client, people, project_id) -> None:  # noqa: F811
    response = await add(client, people["headers"]["ana"], project_id, people["ids"]["nobody"])
    assert response.status_code == 400
