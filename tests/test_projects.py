"""Create Project API: validation, duplicates and role checks are enforced by the backend."""

import uuid

import pytest
from conftest import login
from sqlalchemy import func, select

from rag_backend.database.models import Project
from rag_backend.database.repositories import UserRepository
from rag_backend.services.auth_service import hash_password

PASSWORD = "project-test-pw-1"
USERS = {
    "maria": "admin",
    "juan": "site_engineer",
    "ana": "manager",
    "pedro": "contractor",
    "nobody": "pending",
}
PROJECT_CREATORS = ["maria", "ana"]  # admin and manager
NOT_PROJECT_CREATORS = ["juan", "pedro"]  # site engineer and contractor

VALID_PROJECT = {
    "project_code": "PRJ-001",
    "name": "Barangay Road Concreting",
    "location": "Quezon City",
    "latitude": 14.676,
    "longitude": 121.0437,
    "start_date": "2026-01-05",
    "end_date": "2026-12-20",
    "status": "ongoing",
}
RESPONSE_FIELDS = {
    "id", "project_code", "name", "location", "latitude", "longitude",
    "start_date", "end_date", "status", "created_at", "updated_at",
}


@pytest.fixture
async def people(client, session_factory):
    async with session_factory() as session:
        users = UserRepository(session)
        for username, role in USERS.items():
            await users.create_user(username, hash_password(PASSWORD), role=role)
    return {username: await login(client, username, PASSWORD) for username in USERS}


async def project_count(session_factory) -> int:
    async with session_factory() as session:
        return int((await session.execute(select(func.count()).select_from(Project))).scalar_one())


async def test_create_project_returns_201_and_the_project(client, people, session_factory) -> None:
    response = await client.post("/api/v1/projects", json=VALID_PROJECT, headers=people["ana"])
    assert response.status_code == 201, response.text
    body = response.json()
    assert set(body) == RESPONSE_FIELDS
    assert str(uuid.UUID(body["id"])) == body["id"]
    for field, value in VALID_PROJECT.items():
        assert body[field] == value, field
    assert body["created_at"] and body["updated_at"]

    async with session_factory() as session:
        stored = await session.get(Project, uuid.UUID(body["id"]))
    assert stored is not None and stored.project_code == "PRJ-001" and stored.status == "ongoing"


async def test_create_project_strips_whitespace_and_defaults(client, people) -> None:
    payload = {
        "project_code": "  PRJ-002 ",
        "name": " School Building ",
        "location": " Cebu City ",
        "start_date": "2026-03-01",
        "end_date": "2026-03-01",
    }
    response = await client.post("/api/v1/projects", json=payload, headers=people["ana"])
    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["project_code"], body["name"], body["location"]) == ("PRJ-002", "School Building", "Cebu City")
    assert body["status"] == "planning"
    assert body["latitude"] is None and body["longitude"] is None


@pytest.mark.parametrize("username", PROJECT_CREATORS)
async def test_admin_and_manager_can_create_a_project(client, people, username) -> None:
    payload = {**VALID_PROJECT, "project_code": f"PRJ-{username}"}
    if username == "maria":  # only managers set the location (also the coordinates of a new project)
        refused = await client.post("/api/v1/projects", json=payload, headers=people[username])
        assert refused.status_code == 403
        payload = {key: value for key, value in payload.items() if key not in ("latitude", "longitude")}
    response = await client.post("/api/v1/projects", json=payload, headers=people[username])
    assert response.status_code == 201, response.text


@pytest.mark.parametrize("username", NOT_PROJECT_CREATORS)
async def test_site_engineer_and_contractor_cannot_create_a_project(client, people, session_factory, username) -> None:
    response = await client.post("/api/v1/projects", json=VALID_PROJECT, headers=people[username])
    assert response.status_code == 403
    assert response.json()["detail"] == "You do not have permission to do that."
    assert await project_count(session_factory) == 0


async def test_admin_and_manager_list_all_projects(client, people) -> None:
    for code in ("PRJ-A", "PRJ-B"):
        response = await client.post("/api/v1/projects", json={**VALID_PROJECT, "project_code": code}, headers=people["ana"])
        assert response.status_code == 201
    for username in PROJECT_CREATORS:
        response = await client.get("/api/v1/projects", headers=people[username])
        assert response.status_code == 200
        assert sorted(project["project_code"] for project in response.json()) == ["PRJ-A", "PRJ-B"]
        assert all(set(project) == RESPONSE_FIELDS for project in response.json())


@pytest.mark.parametrize("username", ["juan", "pedro", "nobody"])
async def test_other_roles_cannot_list_all_projects(client, people, username) -> None:
    await client.post("/api/v1/projects", json=VALID_PROJECT, headers=people["ana"])
    response = await client.get("/api/v1/projects", headers=people[username])
    assert response.status_code == 403


async def test_listing_all_projects_requires_sign_in(client) -> None:
    assert (await client.get("/api/v1/projects")).status_code == 401


@pytest.mark.parametrize("field", ["project_code", "name", "location", "start_date", "end_date"])
async def test_missing_required_field_is_422(client, people, session_factory, field) -> None:
    payload = {key: value for key, value in VALID_PROJECT.items() if key != field}
    response = await client.post("/api/v1/projects", json=payload, headers=people["ana"])
    assert response.status_code == 422
    assert await project_count(session_factory) == 0


@pytest.mark.parametrize(
    "change",
    [
        {"project_code": "   "},
        {"name": ""},
        {"location": " \t "},
        {"project_code": "X" * 51},
        {"end_date": "2026-01-04"},
        {"latitude": 90.5},
        {"latitude": -91},
        {"longitude": 180.5},
        {"longitude": -181},
        {"status": "finished"},
        {"user_id": "juan"},
        {"id": str(uuid.uuid4())},
    ],
    ids=[
        "blank-project-code", "blank-name", "blank-location", "project-code-too-long",
        "end-before-start", "latitude-too-high", "latitude-too-low", "longitude-too-high",
        "longitude-too-low", "invalid-status", "extra-user-id", "extra-id",
    ],
)
async def test_invalid_project_is_422(client, people, session_factory, change) -> None:
    response = await client.post("/api/v1/projects", json={**VALID_PROJECT, **change}, headers=people["ana"])
    assert response.status_code == 422, response.text
    assert await project_count(session_factory) == 0


async def test_end_date_before_start_date_message(client, people) -> None:
    response = await client.post(
        "/api/v1/projects", json={**VALID_PROJECT, "end_date": "2026-01-04"}, headers=people["ana"]
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["msg"] == "The end date cannot be before the start date."


async def test_duplicate_project_code_is_409(client, people, session_factory) -> None:
    first = await client.post("/api/v1/projects", json=VALID_PROJECT, headers=people["ana"])
    assert first.status_code == 201
    # Same code (after whitespace stripping), different user and details.
    duplicate = {**VALID_PROJECT, "project_code": " PRJ-001 ", "name": "Another project"}
    response = await client.post("/api/v1/projects", json=duplicate, headers=people["ana"])
    assert response.status_code == 409
    assert response.json() == {"detail": "A project with this project code already exists."}
    assert await project_count(session_factory) == 1

    # The failed insert is rolled back, so a new code still works afterwards.
    response = await client.post(
        "/api/v1/projects", json={**VALID_PROJECT, "project_code": "PRJ-003"}, headers=people["ana"]
    )
    assert response.status_code == 201


async def test_create_project_requires_sign_in(client, people, session_factory) -> None:
    response = await client.post("/api/v1/projects", json=VALID_PROJECT)
    assert response.status_code == 401
    bad_token = {"Authorization": "Bearer not-a-real-token"}
    assert (await client.post("/api/v1/projects", json=VALID_PROJECT, headers=bad_token)).status_code == 401
    assert await project_count(session_factory) == 0


async def test_pending_user_cannot_create_a_project(client, people, session_factory) -> None:
    response = await client.post("/api/v1/projects", json=VALID_PROJECT, headers=people["nobody"])
    assert response.status_code == 403
    assert await project_count(session_factory) == 0
