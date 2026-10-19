"""Role-based access control: roles come from the database and are enforced by the backend."""

import typing

import pytest
from conftest import login, upload

from rag_backend.api.schemas import RoleName
from rag_backend.database.repositories import UserRepository
from rag_backend.middleware.auth import require_roles
from rag_backend.services.auth_service import hash_password
from rag_backend.services.roles import ALL_ROLES, ASSIGNED_ROLES

PASSWORD = "role-test-password-1"
ROLE_USERS = {
    "maria": "admin",
    "juan": "site_engineer",
    "pedro": "contractor",
    "ana": "manager",
    "nobody": "pending",
}


@pytest.fixture
async def role_users(client, session_factory):
    async with session_factory() as session:
        repository = UserRepository(session)
        for username, role in ROLE_USERS.items():
            await repository.create_user(username, hash_password(PASSWORD), role=role)
    return {username: await login(client, username, PASSWORD) for username in ROLE_USERS}


def test_schema_roles_match_role_constants() -> None:
    assert set(typing.get_args(RoleName)) == set(ALL_ROLES)
    assert set(ASSIGNED_ROLES) == {"admin", "site_engineer", "contractor", "manager"}


def test_require_roles_rejects_unknown_role_names() -> None:
    with pytest.raises(ValueError):
        require_roles("superuser")


@pytest.mark.parametrize("username,role", list(ROLE_USERS.items()))
async def test_each_role_is_recognized(client, role_users, username, role) -> None:
    response = await client.get("/api/v1/auth/me", headers=role_users[username])
    assert response.status_code == 200
    assert response.json()["role"] == role


@pytest.mark.parametrize("username", ["maria", "juan", "ana"])
async def test_admins_site_engineers_and_managers_keep_the_document_workspace(client, role_users, username) -> None:
    headers = role_users[username]
    assert (await client.get("/api/v1/documents", headers=headers)).status_code == 200
    response = await upload(client, headers, f"{username}.txt", f"{username} site report".encode())
    assert response.status_code == 200
    query = await client.post("/api/v1/query", headers=headers, json={"query": "site report"})
    assert query.status_code == 200
    assert query.json()["contexts"] == [f"{username} site report"]


async def test_contractors_view_projects_but_have_no_document_workspace(client, role_users) -> None:
    headers = role_users["pedro"]
    assert (await client.get("/api/v1/projects/me", headers=headers)).status_code == 200  # the workspace itself
    for method, path, kwargs in (
        ("GET", "/api/v1/documents", {}),
        ("POST", "/api/v1/query", {"json": {"query": "anything"}}),
        ("POST", "/api/v1/documents/ingest", {"files": {"file": ("a.txt", b"hello")}}),
        ("DELETE", "/api/v1/documents/00000000-0000-4000-8000-000000000000", {}),
    ):
        response = await client.request(method, path, headers=headers, **kwargs)
        assert response.status_code == 403, path


async def test_pending_user_is_rejected_from_the_workspace(client, role_users) -> None:
    headers = role_users["nobody"]
    for method, path, kwargs in (
        ("GET", "/api/v1/documents", {}),
        ("POST", "/api/v1/query", {"json": {"query": "anything"}}),
        ("POST", "/api/v1/documents/ingest", {"files": {"file": ("a.txt", b"hello")}}),
    ):
        response = await client.request(method, path, headers=headers, **kwargs)
        assert response.status_code == 403, path
        assert "waiting for an administrator" in response.json()["detail"]


@pytest.mark.parametrize("username", ["juan", "pedro", "ana", "nobody"])
async def test_non_admins_are_rejected_from_admin_endpoints(client, role_users, username) -> None:
    headers = role_users[username]
    assert (await client.get("/api/v1/admin/users", headers=headers)).status_code == 403
    response = await client.patch("/api/v1/admin/users/pedro", headers=headers, json={"role": "admin"})
    assert response.status_code == 403


async def test_admin_endpoints_require_sign_in(client, role_users) -> None:
    assert (await client.get("/api/v1/admin/users")).status_code == 401
    assert (await client.patch("/api/v1/admin/users/pedro", json={"role": "admin"})).status_code == 401


async def test_admin_can_list_users_and_assign_roles(client, role_users) -> None:
    admin = role_users["maria"]
    listing = await client.get("/api/v1/admin/users", headers=admin)
    assert listing.status_code == 200
    assert {u["username"]: u["role"] for u in listing.json()} == ROLE_USERS
    assert all("password_hash" not in u for u in listing.json())

    response = await client.patch("/api/v1/admin/users/nobody", headers=admin, json={"role": "manager"})
    assert response.status_code == 200
    assert response.json()["role"] == "manager"
    # Applies immediately to the user's existing session.
    me = await client.get("/api/v1/auth/me", headers=role_users["nobody"])
    assert me.json()["role"] == "manager"
    assert (await client.get("/api/v1/documents", headers=role_users["nobody"])).status_code == 200


async def test_demotion_applies_immediately(client, role_users) -> None:
    admin = role_users["maria"]
    assert (await client.get("/api/v1/documents", headers=role_users["juan"])).status_code == 200
    await client.patch("/api/v1/admin/users/juan", headers=admin, json={"role": "pending"})
    assert (await client.get("/api/v1/documents", headers=role_users["juan"])).status_code == 403

    await client.patch("/api/v1/admin/users/ana", headers=admin, json={"is_active": False})
    assert (await client.get("/api/v1/auth/me", headers=role_users["ana"])).status_code == 401


async def test_admin_cannot_lock_themselves_out(client, role_users) -> None:
    admin = role_users["maria"]
    for body in ({"role": "contractor"}, {"is_active": False}):
        response = await client.patch("/api/v1/admin/users/maria", headers=admin, json=body)
        assert response.status_code == 400
    me = await client.get("/api/v1/auth/me", headers=admin)
    assert me.json()["role"] == "admin"


async def test_invalid_admin_updates_are_rejected(client, role_users) -> None:
    admin = role_users["maria"]
    for body in ({"role": "superadmin"}, {}, {"role": "admin", "username": "x"}, {"password_hash": "x"}):
        response = await client.patch("/api/v1/admin/users/pedro", headers=admin, json=body)
        assert response.status_code == 422, body
    response = await client.patch("/api/v1/admin/users/ghost", headers=admin, json={"role": "manager"})
    assert response.status_code == 404


async def test_users_cannot_change_their_own_role_through_payloads(client, role_users) -> None:
    juan = role_users["juan"]
    # Extra fields are rejected outright, so a role or user_id can never be smuggled in.
    response = await client.post("/api/v1/query", headers=juan, json={"query": "x", "role": "admin"})
    assert response.status_code == 422
    response = await client.post(
        "/api/v1/auth/login", json={"username": "juan", "password": PASSWORD, "role": "admin"}
    )
    assert response.status_code == 422
    response = await upload(client, juan, "r.txt", b"report", data={"role": "admin", "user_id": "maria"})
    assert response.status_code == 200 and response.json()["user_id"] == "juan"

    me = await client.get("/api/v1/auth/me", headers=juan)
    assert me.json()["role"] == "site_engineer"
    assert (await client.get("/api/v1/admin/users", headers=juan)).status_code == 403


async def test_role_is_not_stored_in_the_session_token(client, role_users) -> None:
    from rag_backend.services.auth_service import read_session_token

    token = role_users["pedro"]["Authorization"].removeprefix("Bearer ")
    claims = read_session_token(token)
    assert claims.username == "pedro"
    assert "contractor" not in token and not hasattr(claims, "role")
