"""Role dashboards and document management: every rule is enforced by the backend."""

import pytest
from conftest import login, upload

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
    if role in ("pending", "contractor"):  # contractors have no document workspace
        assert body["documents"] is None
    else:
        assert body["documents"] == []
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
    await upload(client, people["juan"], "juan.txt", b"juan site diary")
    await upload(client, people["ana"], "ana.txt", b"ana work order")
    response = await client.get("/api/v1/dashboards/admin", headers=people["maria"])
    overview = response.json()["admin"]
    assert overview["users_total"] == 5
    assert overview["users_by_role"] == {"admin": 1, "site_engineer": 1, "manager": 1, "contractor": 1, "pending": 1}
    assert overview["pending_users"] == 1
    assert overview["inactive_users"] == 0
    assert overview["documents_total"] == 2
    assert overview["vector_store"] == "ok"


async def test_dashboard_documents_are_only_the_users_own(client, people) -> None:
    await upload(client, people["juan"], "juan.txt", b"juan site diary")
    await upload(client, people["ana"], "ana.txt", b"ana work order")
    juan = (await client.get("/api/v1/dashboards/site-engineer", headers=people["juan"])).json()
    ana = (await client.get("/api/v1/dashboards/manager", headers=people["ana"])).json()
    maria = (await client.get("/api/v1/dashboards/admin", headers=people["maria"])).json()
    assert [d["filename"] for d in juan["documents"]] == ["juan.txt"]
    assert [d["filename"] for d in ana["documents"]] == ["ana.txt"]
    assert maria["documents"] == []  # admins do not see other users' documents here


async def test_role_change_moves_the_user_to_the_new_dashboard(client, people) -> None:
    await client.patch("/api/v1/admin/users/nobody", headers=people["maria"], json={"role": "contractor"})
    assert (await client.get("/api/v1/dashboards/pending", headers=people["nobody"])).status_code == 403
    assert (await client.get("/api/v1/dashboards/contractor", headers=people["nobody"])).status_code == 200


async def test_contractors_have_no_document_workspace(client, people, vector_store) -> None:
    """Contractors only view their projects: no upload, no list, no questions, no delete."""
    file_id = (await upload(client, people["juan"], "juan.txt", b"juan site diary")).json()["file_id"]
    pedro = people["pedro"]
    assert (await upload(client, pedro, "pedro.txt", b"pedro work order")).status_code == 403
    assert (await client.get("/api/v1/documents", headers=pedro)).status_code == 403
    assert (await client.post("/api/v1/query", headers=pedro, json={"query": "site diary"})).status_code == 403
    assert (await client.post("/api/v1/query", headers=pedro, json={"query": "site diary", "file_id": file_id})).status_code == 403
    assert (await client.delete(f"/api/v1/documents/{file_id}", headers=pedro)).status_code == 403
    overview = (await client.get("/api/v1/dashboards/admin", headers=people["maria"])).json()["admin"]
    assert overview["documents_total"] == 1  # nothing was stored for the contractor
    assert await chunks_for(vector_store, file_id) == 1


# --- Deleting documents --------------------------------------------------------------


async def chunks_for(vector_store, file_id: str) -> int:
    points, _ = vector_store.client.scroll(vector_store.collection_name, limit=1000)
    return sum(1 for p in points if p.payload["file_id"] == file_id)


async def test_users_can_delete_their_own_documents(client, people, vector_store) -> None:
    file_id = (await upload(client, people["juan"], "juan.txt", b"juan site diary")).json()["file_id"]
    assert await chunks_for(vector_store, file_id) == 1

    response = await client.delete(f"/api/v1/documents/{file_id}", headers=people["juan"])
    assert response.status_code == 200 and response.json() == {"deleted": file_id}
    assert (await client.get("/api/v1/documents", headers=people["juan"])).json() == []
    assert await chunks_for(vector_store, file_id) == 0


async def test_users_cannot_delete_other_users_documents(client, people, vector_store) -> None:
    file_id = (await upload(client, people["juan"], "juan.txt", b"juan site diary")).json()["file_id"]
    for other in ("ana", "maria"):
        response = await client.delete(f"/api/v1/documents/{file_id}", headers=people[other])
        assert response.status_code == 404, other
    for refused in ("pedro", "nobody"):  # no document workspace
        assert (await client.delete(f"/api/v1/documents/{file_id}", headers=people[refused])).status_code == 403, refused
    assert (await client.delete(f"/api/v1/documents/{file_id}")).status_code == 401
    assert [d["file_id"] for d in (await client.get("/api/v1/documents", headers=people["juan"])).json()] == [file_id]
    assert await chunks_for(vector_store, file_id) == 1


async def test_invalid_document_id_is_rejected(client, people) -> None:
    assert (await client.delete("/api/v1/documents/not-a-uuid", headers=people["juan"])).status_code == 422


async def test_admin_document_management(client, people, vector_store) -> None:
    juan_file = (await upload(client, people["juan"], "juan.txt", b"juan site diary")).json()["file_id"]
    await upload(client, people["ana"], "ana.txt", b"ana work order")

    listing = await client.get("/api/v1/admin/documents", headers=people["maria"])
    assert listing.status_code == 200
    assert {(d["filename"], d["owner"]) for d in listing.json()} == {("juan.txt", "juan"), ("ana.txt", "ana")}
    assert all(set(d) == {"file_id", "filename", "owner", "upload_date"} for d in listing.json())  # metadata only

    response = await client.delete(f"/api/v1/admin/documents/{juan_file}", headers=people["maria"])
    assert response.status_code == 200
    assert await chunks_for(vector_store, juan_file) == 0
    assert (await client.get("/api/v1/documents", headers=people["juan"])).json() == []
    missing = await client.delete(f"/api/v1/admin/documents/{juan_file}", headers=people["maria"])
    assert missing.status_code == 404


@pytest.mark.parametrize("username", ["juan", "ana", "pedro", "nobody"])
async def test_non_admins_cannot_use_admin_document_endpoints(client, people, username) -> None:
    file_id = (await upload(client, people["maria"], "maria.txt", b"maria admin notes")).json()["file_id"]
    assert (await client.get("/api/v1/admin/documents", headers=people[username])).status_code == 403
    response = await client.delete(f"/api/v1/admin/documents/{file_id}", headers=people[username])
    assert response.status_code == 403
    assert len((await client.get("/api/v1/documents", headers=people["maria"])).json()) == 1
