"""Role dashboards: every rule is enforced by the backend."""

import pytest
from conftest import login

from rag_backend.database.repositories import UserRepository
from rag_backend.services.auth_service import hash_password
from rag_backend.services.roles import DASHBOARD_ROLES

PASSWORD = "dashboard-test-pw-1"
USERS = {
    "maria": "admin",
    "juan": "site_engineer",
    "ana": "manager",
    "pedro": "contractor",
    "nobody": "pending",
}
SLUG_FOR_ROLE = {role: slug for slug, role in DASHBOARD_ROLES.items()}


@pytest.fixture
async def people(client, session_factory):
    async with session_factory() as session:
        users = UserRepository(session)
        for username, role in USERS.items():
            await users.create_user(username, hash_password(PASSWORD), role=role)
    return {username: await login(client, username, PASSWORD) for username in USERS}


def test_every_role_has_exactly_one_dashboard() -> None:
    assert DASHBOARD_ROLES == {
        "admin": "admin",
        "site-engineer": "site_engineer",
        "manager": "manager",
        "contractor": "contractor",
        "pending": "pending",
    }


@pytest.mark.parametrize("username,role", list(USERS.items()))
async def test_each_role_opens_its_own_dashboard(client, people, username, role) -> None:
    slug = SLUG_FOR_ROLE[role]
    response = await client.get(f"/api/v1/dashboards/{slug}", headers=people[username])
    assert response.status_code == 200
    body = response.json()
    assert body["dashboard"] == slug and body["role"] == role and body["username"] == username
    assert "documents" not in body  # the personal document workspace is gone (NEW-11)
    assert (body["admin"] is not None) == (role == "admin")


@pytest.mark.parametrize("username,role", list(USERS.items()))
async def test_no_role_can_open_another_roles_dashboard(client, people, username, role) -> None:
    for slug, dashboard_role in DASHBOARD_ROLES.items():
        if dashboard_role == role:
            continue
        response = await client.get(f"/api/v1/dashboards/{slug}", headers=people[username])
        assert response.status_code == 403, (username, slug)


async def test_dashboards_require_sign_in(client) -> None:
    for slug in DASHBOARD_ROLES:
        assert (await client.get(f"/api/v1/dashboards/{slug}")).status_code == 401


async def test_unknown_dashboard_is_404(client, people) -> None:
    assert (await client.get("/api/v1/dashboards/superuser", headers=people["maria"])).status_code == 404


async def test_admin_overview(client, people) -> None:
    response = await client.get("/api/v1/dashboards/admin", headers=people["maria"])
    overview = response.json()["admin"]
    assert overview == {
        "users_total": 5,
        "users_by_role": {"admin": 1, "site_engineer": 1, "manager": 1, "contractor": 1, "pending": 1},
        "pending_users": 1,
        "inactive_users": 0,
        "vector_store": "ok",
    }


async def test_role_change_moves_the_user_to_the_new_dashboard(client, people) -> None:
    await client.patch("/api/v1/admin/users/nobody", headers=people["maria"], json={"role": "contractor"})
    assert (await client.get("/api/v1/dashboards/pending", headers=people["nobody"])).status_code == 403
    assert (await client.get("/api/v1/dashboards/contractor", headers=people["nobody"])).status_code == 200

