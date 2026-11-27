"""Project assignment: members, current user's projects and who may manage them (managers only;
site engineers and contractors see their projects' members; the admin has no project access)."""

import uuid

import pytest
from conftest import login
from sqlalchemy import func, select

from rag_backend.database.models import ProjectMember, User
from rag_backend.database.repositories import UserRepository
from rag_backend.services.auth_service import hash_password

PASSWORD = "member-test-pw-1"
USERS = {
    "maria": "admin",
    "ana": "manager",
    "juan": "site_engineer",
    "rosa": "site_engineer",
    "pedro": "contractor",
    "nobody": "pending",
}
INACTIVE_USER = "lito"  # a deactivated site engineer
MEMBER_FIELDS = {"user_id", "username", "name", "email", "role", "assigned_at"}


@pytest.fixture
async def people(client, session_factory):
    """Signed-in headers per user, plus every account's user ID (including the inactive one)."""
    async with session_factory() as session:
        users = UserRepository(session)
        ids = {}
        for username, role in USERS.items():
            user = await users.create_user(
                username, hash_password(PASSWORD), role=role, email=f"{username}@example.com"
            )
            ids[username] = str(user.id)
        inactive = await users.create_user(INACTIVE_USER, hash_password(PASSWORD), role="site_engineer")
        await users.update_user(inactive, is_active=False)
        ids[INACTIVE_USER] = str(inactive.id)
    headers = {username: await login(client, username, PASSWORD) for username in USERS}
    return {"headers": headers, "ids": ids}


async def create_project(client, headers, code: str) -> str:
    response = await client.post(
        "/api/v1/projects",
        json={
            "project_code": code,
            "name": f"Project {code}",
            "location": "Tuguegarao City",
            "start_date": "2026-01-05",
            "end_date": "2026-12-20",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


@pytest.fixture
async def project_id(client, people) -> str:
    return await create_project(client, people["headers"]["ana"], "PRJ-001")


def members_url(project_id: str) -> str:
    return f"/api/v1/projects/{project_id}/members"


async def add(client, headers, project_id: str, user_id: str):
    return await client.post(members_url(project_id), json={"user_id": user_id}, headers=headers)


async def membership_count(session_factory) -> int:
    """Memberships added by assignment: not the creating manager's own (ana, saved with each project)."""
    async with session_factory() as session:
        stmt = select(func.count()).select_from(ProjectMember).join(User, ProjectMember.user_id == User.id).where(User.username != "ana")
        return int((await session.execute(stmt)).scalar_one())


# --- Assigning ------------------------------------------------------------------------


async def test_manager_assigns_a_user(client, people, project_id) -> None:
    response = await add(client, people["headers"]["ana"], project_id, people["ids"]["juan"])
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == MEMBER_FIELDS
    assert body["user_id"] == people["ids"]["juan"]
    assert (body["username"], body["role"], body["email"]) == ("juan", "site_engineer", "juan@example.com")
    assert body["assigned_at"]


async def test_site_engineer_sees_the_members_but_never_changes_them(client, people, project_id, session_factory) -> None:
    ana, juan = people["headers"]["ana"], people["headers"]["juan"]
    await add(client, ana, project_id, people["ids"]["juan"])
    await add(client, ana, project_id, people["ids"]["pedro"])
    # A member site engineer lists the members of the project...
    listed = await client.get(members_url(project_id), headers=juan)
    assert listed.status_code == 200 and [m["username"] for m in listed.json()] == ["ana", "juan", "pedro"]
    # ...but adding and removing are for managers only, even on the engineer's own project.
    assert (await add(client, juan, project_id, people["ids"]["rosa"])).status_code == 403
    assert (await client.delete(f"{members_url(project_id)}/{people['ids']['pedro']}", headers=juan)).status_code == 403
    assert (await client.get(f"/api/v1/projects/{project_id}/assignable-users", headers=juan)).status_code == 403
    assert await membership_count(session_factory) == 2


async def test_the_admin_has_no_project_access(client, people, project_id, session_factory) -> None:
    maria = people["headers"]["maria"]
    assert (await add(client, maria, project_id, people["ids"]["juan"])).status_code == 403
    assert (await client.get(members_url(project_id), headers=maria)).status_code == 403
    assert (await client.delete(f"{members_url(project_id)}/{people['ids']['juan']}", headers=maria)).status_code == 403
    assert (await client.get("/api/v1/projects/me", headers=maria)).status_code == 403
    assert (await client.get("/api/v1/projects", headers=maria)).status_code == 403
    assert (await client.get(f"/api/v1/projects/{project_id}", headers=maria)).status_code == 403
    assert await membership_count(session_factory) == 0


async def test_contractor_cannot_manage_members(client, people, project_id, session_factory) -> None:
    await add(client, people["headers"]["ana"], project_id, people["ids"]["pedro"])
    pedro = people["headers"]["pedro"]
    assert (await add(client, pedro, project_id, people["ids"]["rosa"])).status_code == 403
    removal = await client.delete(f"{members_url(project_id)}/{people['ids']['pedro']}", headers=pedro)
    assert removal.status_code == 403
    assert await membership_count(session_factory) == 1


async def test_duplicate_assignment_is_409(client, people, project_id, session_factory) -> None:
    ana = people["headers"]["ana"]
    assert (await add(client, ana, project_id, people["ids"]["juan"])).status_code == 201
    response = await add(client, ana, project_id, people["ids"]["juan"])
    assert response.status_code == 409
    assert response.json() == {"detail": "This user is already a member of this project."}
    assert await membership_count(session_factory) == 1


async def test_nonexistent_project_is_404(client, people, session_factory) -> None:
    missing = str(uuid.uuid4())
    ana = people["headers"]["ana"]
    assert (await add(client, ana, missing, people["ids"]["juan"])).status_code == 404
    assert (await client.get(members_url(missing), headers=ana)).status_code == 404
    removal = await client.delete(f"{members_url(missing)}/{people['ids']['juan']}", headers=ana)
    assert removal.status_code == 404
    assert await membership_count(session_factory) == 0


async def test_nonexistent_user_is_404(client, people, project_id, session_factory) -> None:
    response = await add(client, people["headers"]["ana"], project_id, str(uuid.uuid4()))
    assert response.status_code == 404
    assert response.json() == {"detail": "User not found."}
    assert await membership_count(session_factory) == 0


async def test_inactive_user_cannot_be_assigned(client, people, project_id, session_factory) -> None:
    response = await add(client, people["headers"]["ana"], project_id, people["ids"][INACTIVE_USER])
    assert response.status_code == 400
    assert response.json() == {"detail": "This user's account is deactivated."}
    assert await membership_count(session_factory) == 0


async def test_pending_user_cannot_be_assigned(client, people, project_id, session_factory) -> None:
    response = await add(client, people["headers"]["ana"], project_id, people["ids"]["nobody"])
    assert response.status_code == 400
    assert await membership_count(session_factory) == 0


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"user_id": "not-a-uuid"},
        {"user_id": None},
        {"user_id": "USER", "role": "admin"},
        {"role": "admin"},
        {"project_id": str(uuid.uuid4())},
    ],
    ids=["missing-user-id", "invalid-uuid", "null-user-id", "invalid-and-role", "role-only", "project-id-only"],
)
async def test_invalid_assignment_body_is_422(client, people, project_id, session_factory, body) -> None:
    response = await client.post(members_url(project_id), json=body, headers=people["headers"]["ana"])
    assert response.status_code == 422
    assert await membership_count(session_factory) == 0


@pytest.mark.parametrize("extra", [{"role": "admin"}, {"project_id": str(uuid.uuid4())}])
async def test_unknown_fields_with_valid_user_id_are_422(client, people, project_id, session_factory, extra) -> None:
    body = {"user_id": people["ids"]["juan"], **extra}
    response = await client.post(members_url(project_id), json=body, headers=people["headers"]["ana"])
    assert response.status_code == 422
    assert await membership_count(session_factory) == 0


async def test_invalid_uuids_in_the_url_are_422(client, people, project_id) -> None:
    ana = people["headers"]["ana"]
    assert (await add(client, ana, "not-a-uuid", people["ids"]["juan"])).status_code == 422
    assert (await client.get(members_url("not-a-uuid"), headers=ana)).status_code == 422
    assert (await client.delete(f"{members_url(project_id)}/not-a-uuid", headers=ana)).status_code == 422


# --- Listing ----------------------------------------------------------------------------


async def test_multiple_members_are_listed(client, people, project_id) -> None:
    ana = people["headers"]["ana"]
    for username in ("pedro", "juan"):  # ana created the project, so she is already a member
        assert (await add(client, ana, project_id, people["ids"][username])).status_code == 201
    response = await client.get(members_url(project_id), headers=ana)
    assert response.status_code == 200
    members = response.json()
    assert [m["username"] for m in members] == ["ana", "juan", "pedro"]
    assert {m["role"] for m in members} == {"manager", "site_engineer", "contractor"}
    for member in members:
        assert set(member) == MEMBER_FIELDS
        assert member["user_id"] == people["ids"][member["username"]]
    text = response.text
    assert "password" not in text and "google" not in text and "token" not in text


async def test_members_can_list_their_own_project_only(client, people, project_id) -> None:
    other_project = await create_project(client, people["headers"]["ana"], "PRJ-002")
    await add(client, people["headers"]["ana"], project_id, people["ids"]["pedro"])
    pedro = people["headers"]["pedro"]
    assert (await client.get(members_url(project_id), headers=pedro)).status_code == 200
    # Same answer as a project that does not exist.
    response = await client.get(members_url(other_project), headers=pedro)
    assert response.status_code == 404
    assert response.json() == {"detail": "Project not found."}


async def test_manager_lists_members_of_any_project(client, people, project_id) -> None:
    response = await client.get(members_url(project_id), headers=people["headers"]["ana"])
    assert response.status_code == 200
    assert [m["username"] for m in response.json()] == ["ana"]  # only the manager who created it


# --- Removing ---------------------------------------------------------------------------


async def test_removed_member_disappears_but_account_remains(client, people, project_id, session_factory) -> None:
    ana = people["headers"]["ana"]
    await add(client, ana, project_id, people["ids"]["juan"])
    await add(client, ana, project_id, people["ids"]["pedro"])

    response = await client.delete(f"{members_url(project_id)}/{people['ids']['juan']}", headers=ana)
    assert response.status_code == 200
    assert response.json() == {"project_id": project_id, "user_id": people["ids"]["juan"]}

    members = (await client.get(members_url(project_id), headers=ana)).json()
    assert [m["username"] for m in members] == ["ana", "pedro"]

    async with session_factory() as session:
        account = await UserRepository(session).get_by_username("juan")
    assert account is not None and account.is_active and account.role == "site_engineer"
    # The account still works and no longer lists the project.
    juan = await login(client, "juan", PASSWORD)
    assert (await client.get("/api/v1/projects/me", headers=juan)).json() == []


async def test_removing_a_non_member_is_404(client, people, project_id) -> None:
    ana = people["headers"]["ana"]
    response = await client.delete(f"{members_url(project_id)}/{people['ids']['juan']}", headers=ana)
    assert response.status_code == 404
    assert response.json() == {"detail": "This user is not a member of this project."}
    await add(client, ana, project_id, people["ids"]["juan"])
    await client.delete(f"{members_url(project_id)}/{people['ids']['juan']}", headers=ana)
    second = await client.delete(f"{members_url(project_id)}/{people['ids']['juan']}", headers=ana)
    assert second.status_code == 404


async def test_site_engineer_cannot_remove_on_unrelated_project(client, people, project_id, session_factory) -> None:
    await add(client, people["headers"]["ana"], project_id, people["ids"]["pedro"])
    response = await client.delete(
        f"{members_url(project_id)}/{people['ids']['pedro']}", headers=people["headers"]["juan"]
    )
    assert response.status_code == 403  # the role check comes first: site engineers never remove members
    assert await membership_count(session_factory) == 1


# --- Current user's projects -------------------------------------------------------------


async def test_current_user_sees_only_assigned_projects(client, people, project_id) -> None:
    ana = people["headers"]["ana"]
    second = await create_project(client, ana, "PRJ-002")
    await create_project(client, ana, "PRJ-003")  # nobody assigned
    await add(client, ana, project_id, people["ids"]["juan"])
    await add(client, ana, second, people["ids"]["juan"])
    await add(client, ana, second, people["ids"]["pedro"])

    juan = (await client.get("/api/v1/projects/me", headers=people["headers"]["juan"])).json()
    assert sorted(p["project_code"] for p in juan) == ["PRJ-001", "PRJ-002"]
    pedro = (await client.get("/api/v1/projects/me", headers=people["headers"]["pedro"])).json()
    assert [p["project_code"] for p in pedro] == ["PRJ-002"]
    assert set(pedro[0]) == {
        "id", "project_code", "name", "location", "latitude", "longitude",
        "start_date", "end_date", "status", "created_at", "updated_at",
    }
    # The manager who creates a project is its member from the start.
    mine = (await client.get("/api/v1/projects/me", headers=ana)).json()
    assert sorted(p["project_code"] for p in mine) == ["PRJ-001", "PRJ-002", "PRJ-003"]


async def test_my_projects_ignores_a_client_supplied_user_id(client, people, project_id) -> None:
    await add(client, people["headers"]["ana"], project_id, people["ids"]["juan"])
    response = await client.get(
        "/api/v1/projects/me", params={"user_id": people["ids"]["juan"]}, headers=people["headers"]["rosa"]
    )
    assert response.status_code == 200
    assert response.json() == []


# --- Sign-in and pending users -------------------------------------------------------------


async def test_every_endpoint_requires_sign_in(client, people, project_id, session_factory) -> None:
    juan_id = people["ids"]["juan"]
    assert (await client.get("/api/v1/projects/me")).status_code == 401
    assert (await client.get(members_url(project_id))).status_code == 401
    assert (await client.post(members_url(project_id), json={"user_id": juan_id})).status_code == 401
    assert (await client.delete(f"{members_url(project_id)}/{juan_id}")).status_code == 401
    assert await membership_count(session_factory) == 0


async def test_pending_user_is_refused_everywhere(client, people, project_id, session_factory) -> None:
    nobody = people["headers"]["nobody"]
    juan_id = people["ids"]["juan"]
    assert (await client.get("/api/v1/projects/me", headers=nobody)).status_code == 403
    assert (await client.get(members_url(project_id), headers=nobody)).status_code == 403
    assert (await add(client, nobody, project_id, juan_id)).status_code == 403
    assert (await client.delete(f"{members_url(project_id)}/{juan_id}", headers=nobody)).status_code == 403
    assert await membership_count(session_factory) == 0
