"""Contractors only VIEW their projects: project information, the PERT-CPM schedule (read-only),
revisions, progress, weather and their notifications. Every write endpoint refuses them (403),
and they see no daily logbooks and have no document workspace.

Accounts (test_project_members): maria admin, ana manager, juan/rosa site engineers, pedro
contractor, nobody pending. The project from test_daily_logbooks has juan and pedro as members.
"""

import uuid

import pytest

from test_daily_logbooks import model, project_id, storage, url as logbook_url  # noqa: F401
from test_dashboard_feeds import REVISED_PDF, review, upload_revision
from test_pert_cpm_submission import DETAILS, PDF
from test_progress_api import ACTIVITIES, link, logbook_with_lines, progress_url, save_activities
from test_project_map_weather import weather  # noqa: F401
from test_project_members import people  # noqa: F401

from conftest import add_swa

LOCATION = {"latitude": 17.6132, "longitude": 121.727}


@pytest.fixture
async def viewed(client, people, project_id, model, weather, session_factory):  # noqa: F811
    """A project with its baseline, activities, a located site, a confirmed revision and a
    verified logbook with recorded progress."""
    await save_activities(client, people, project_id)
    ana = people["headers"]["ana"]
    assert (await client.patch(f"/api/v1/projects/{project_id}/location", json=LOCATION, headers=ana)).status_code == 200
    revision = (await upload_revision(client, ana, project_id)).json()
    assert (await review(client, ana, project_id, revision["id"])).status_code == 200
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 digging"]))["id"]
    assert (await link(client, people["headers"]["juan"], project_id, logbook, 0, link_type="activity", activity_code="A1")).status_code == 200
    await add_swa(session_factory, project_id, "2026-01-10", {"A1": 50.0}, 20.0)  # the manager's SWA: the actual
    return project_id, revision["id"], logbook


async def test_a_contractor_member_views_project_schedule_progress_weather_and_notifications(client, people, viewed) -> None:  # noqa: F811
    project, revision, _ = viewed
    pedro = people["headers"]["pedro"]

    assert [item["id"] for item in (await client.get("/api/v1/projects/me", headers=pedro)).json()] == [project]
    detail = await client.get(f"/api/v1/projects/{project}", headers=pedro)
    assert detail.status_code == 200 and detail.json()["pert_cpm"]["filename"] == "pert-cpm.pdf"
    assert (await client.get(f"/api/v1/projects/{project}/pert-cpm/file", headers=pedro)).status_code == 200
    activities = await client.get(f"/api/v1/projects/{project}/activities", headers=pedro)
    assert activities.status_code == 200 and [a["code"] for a in activities.json()["activities"]] == [a["code"] for a in ACTIVITIES]
    revisions = await client.get(f"/api/v1/projects/{project}/pert-cpm/revisions", headers=pedro)
    assert [item["id"] for item in revisions.json()] == [revision]
    assert (await client.get(f"/api/v1/projects/{project}/pert-cpm/revisions/{revision}/file", headers=pedro)).content == REVISED_PDF
    progress = await client.get(progress_url(project, "2026-01-10"), headers=pedro)
    assert progress.status_code == 200 and progress.json()["available"] is True
    forecast = await client.get(f"/api/v1/projects/{project}/weather", headers=pedro)
    assert forecast.status_code == 200 and forecast.json()["status"] == "ok"
    assert (await client.get(f"/api/v1/projects/{project}/members", headers=pedro)).status_code == 200
    inbox = await client.get("/api/v1/notifications", headers=pedro)
    assert inbox.status_code == 200 and "plan_change" in [item["kind"] for item in inbox.json()["notifications"]]
    assert (await client.get("/api/v1/dashboards/contractor", headers=pedro)).status_code == 200


async def test_every_write_endpoint_refuses_a_contractor_member(client, people, viewed, storage) -> None:  # noqa: F811
    project, revision, logbook = viewed
    pedro = people["headers"]["pedro"]
    base = f"/api/v1/projects/{project}"
    pdf = {"file": ("plan.pdf", PDF)}
    refused = [
        ("POST", "/api/v1/projects", {"json": {key: value for key, value in DETAILS.items() if key not in ("latitude", "longitude")}}),
        ("POST", "/api/v1/projects/pert-cpm", {"data": DETAILS, "files": pdf}),
        ("POST", f"{base}/documents", {"data": {"document_type": "pert_cpm"}, "files": pdf}),
        ("POST", f"{base}/pert-cpm/revisions", {"files": {"file": ("rev.pdf", REVISED_PDF)}}),
        ("POST", f"{base}/pert-cpm/revisions/{revision}/review", {"json": {"decision": "not_significant", "note": "x"}}),
        ("PUT", f"{base}/activities", {"json": {"activities": ACTIVITIES}}),
        ("POST", f"{base}/activities/import", {}),
        ("PATCH", f"{base}/location", {"json": LOCATION}),
        ("GET", f"{base}/geocode", {}),
        ("GET", f"{base}/assignable-users", {}),
        ("POST", f"{base}/members", {"json": {"user_id": people["ids"]["rosa"]}}),
        ("DELETE", f"{base}/members/{people['ids']['juan']}", {}),
        ("GET", f"{base}/letters", {}),
        ("GET", f"{base}/deletion-summary", {}),
        ("DELETE", base, {}),
        ("GET", f"{base}/memoranda", {}),
        ("POST", f"{base}/memoranda", {"json": {"kind": "catch_up_plan"}}),
        ("GET", f"{base}/memoranda/{uuid.uuid4()}", {}),
        ("POST", f"{base}/memoranda/{uuid.uuid4()}/send", {"json": {}}),
        ("POST", f"{base}/logbooks", {"data": {"log_date": "2026-01-11"}, "files": {"file": ("logbook.png", b"x")}}),
        ("PUT", f"{base}/logbooks/{logbook}", {"json": {"data": {}}}),
        ("POST", f"{base}/logbooks/{logbook}/verify", {"json": {"data": {}}}),
        ("DELETE", f"{base}/logbooks/{logbook}", {}),
        ("PUT", f"{base}/logbooks/{logbook}/links", {"json": {"category": "Civil/ Structural Works", "line_index": 0, "link_type": "activity", "activity_code": "A1"}}),
    ]
    for method, path, kwargs in refused:
        response = await client.request(method, path, headers=pedro, **kwargs)
        assert response.status_code == 403, (method, path, response.text)

    # Nothing changed: the project, its activities, location and revisions are as before.
    detail = (await client.get(base, headers=people["headers"]["ana"])).json()
    assert (detail["latitude"], detail["longitude"]) == (LOCATION["latitude"], LOCATION["longitude"])
    assert len((await client.get(f"{base}/activities", headers=pedro)).json()["activities"]) == len(ACTIVITIES)
    assert len((await client.get(f"{base}/pert-cpm/revisions", headers=pedro)).json()) == 1
    assert (await client.get(f"{base}/members", headers=pedro)).status_code == 200


async def test_a_contractor_sees_no_daily_logbooks(client, people, viewed) -> None:  # noqa: F811
    project, _, logbook = viewed
    pedro = people["headers"]["pedro"]
    for path in (logbook_url(project), logbook_url(project, logbook), logbook_url(project, logbook, "file"), logbook_url(project, logbook, "links")):
        assert (await client.get(path, headers=pedro)).status_code == 403, path
    # The progress (from the manager's SWA) is still visible.
    assert (await client.get(progress_url(project, "2026-01-10"), headers=pedro)).json()["actual_percent"] > 0


async def test_a_contractor_who_is_not_a_member_still_gets_404(client, people, viewed, session_factory) -> None:  # noqa: F811
    from conftest import login
    from rag_backend.database.repositories import UserRepository
    from rag_backend.services.auth_service import hash_password

    project, _, _ = viewed
    async with session_factory() as session:
        await UserRepository(session).create_user("lea", hash_password("lea-password-123"), role="contractor")
    lea = await login(client, "lea", "lea-password-123")
    for path in ("", "/activities", "/progress", "/weather", "/pert-cpm/revisions", "/pert-cpm/file"):
        assert (await client.get(f"/api/v1/projects/{project}{path}", headers=lea)).status_code == 404, path
