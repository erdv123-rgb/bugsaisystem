"""Main dashboard: manager-only alerts, contractor-only notifications (letters), PERT-CPM
revisions and their review, and general weather without projects.

maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending.
Open-Meteo and Nominatim are mocked; no test calls the internet.
"""

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from conftest import login
from rag_backend.database.models import ManagerAlert, Project
from rag_backend.database.repositories import UserRepository
from rag_backend.services.auth_service import hash_password

from test_pert_cpm_submission import DETAILS, PDF, storage, submit  # noqa: F401
from test_project_map_weather import geocoder, weather  # noqa: F401
from test_project_members import create_project, people  # noqa: F401

REVISED_PDF = b"%PDF-1.7\n% revised PERT-CPM\n1 0 obj << >> endobj\n%%EOF\n"


async def contractor_project(client, people, code="PRJ-FEED-1") -> str:  # noqa: F811
    response = await submit(client, people["headers"]["pedro"], details={**DETAILS, "project_code": code})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def assign(client, people, project: str, username: str) -> None:  # noqa: F811
    response = await client.post(f"/api/v1/projects/{project}/members", json={"user_id": people["ids"][username]}, headers=people["headers"]["maria"])
    assert response.status_code == 201, response.text


async def second_contractor(client, session_factory) -> tuple[dict, str]:
    async with session_factory() as session:
        user = await UserRepository(session).create_user("lea", hash_password("lea-password-123"), role="contractor")
    return await login(client, "lea", "lea-password-123"), str(user.id)


async def upload_revision(client, headers, project: str, content=REVISED_PDF, summary="Roofing moved two weeks later."):
    return await client.post(
        f"/api/v1/projects/{project}/pert-cpm/revisions", headers=headers,
        data={"change_summary": summary} if summary is not None else None, files={"file": ("pert-cpm-rev.pdf", content)},
    )


async def review(client, headers, project: str, revision: str, decision="confirmed_significant", note="Checked against the baseline: the critical path moved."):
    return await client.post(f"/api/v1/projects/{project}/pert-cpm/revisions/{revision}/review", json={"decision": decision, "note": note}, headers=headers)


async def alerts(client, people):  # noqa: F811
    response = await client.get("/api/v1/alerts", headers=people["headers"]["ana"])
    assert response.status_code == 200, response.text
    return response.json()


# --- Alerts: new uploads ---------------------------------------------------------------------------


async def test_a_contractor_upload_alerts_the_manager_as_a_new_file_only(client, people, storage) -> None:  # noqa: F811
    project = await contractor_project(client, people)
    (alert,) = await alerts(client, people)
    assert alert["kind"] == "pert_cpm_uploaded"
    assert alert["title"] == "PERT-CPM uploaded (original baseline)"
    assert (alert["project_id"], alert["project_name"], alert["project_code"]) == (project, DETAILS["name"], "PRJ-FEED-1")
    assert alert["source"]["filename"] == "pert-cpm.pdf" and alert["source"]["revision_number"] is None
    assert alert["status"] == "New file uploaded; this is the project's original baseline"
    assert alert["actor"] == "pedro" and alert["event_date"]


async def test_baseline_uploaded_to_an_existing_project_alerts_too(client, people, storage) -> None:  # noqa: F811
    project = await create_project(client, people["headers"]["maria"], "PRJ-FEED-2")
    await assign(client, people, project, "pedro")
    assert await alerts(client, people) == []  # creating a project is not an upload
    response = await client.post(f"/api/v1/projects/{project}/documents", headers=people["headers"]["pedro"], data={"document_type": "pert_cpm"}, files={"file": ("plan.pdf", PDF)})
    assert response.status_code == 201, response.text
    assert [(a["kind"], a["source"]["filename"]) for a in await alerts(client, people)] == [("pert_cpm_uploaded", "plan.pdf")]


async def test_a_revision_upload_is_a_new_file_not_a_plan_change(client, people, storage) -> None:  # noqa: F811
    project = await contractor_project(client, people)
    response = await upload_revision(client, people["headers"]["pedro"], project)
    assert response.status_code == 201, response.text
    revision = response.json()
    assert (revision["revision_number"], revision["review_status"], revision["change_summary"]) == (1, "pending_review", "Roofing moved two weeks later.")
    kinds = [a["kind"] for a in await alerts(client, people)]
    assert kinds == ["pert_cpm_uploaded", "pert_cpm_uploaded"]  # no plan-change alert without a review
    newest = (await alerts(client, people))[0]
    assert newest["title"] == "Revised PERT-CPM uploaded (revision 1)"
    assert newest["status"] == "Awaiting review"
    assert newest["detail"] == "Roofing moved two weeks later."


async def test_the_original_baseline_stays_unchanged(client, people, storage) -> None:  # noqa: F811
    project = await contractor_project(client, people)
    revision = (await upload_revision(client, people["headers"]["pedro"], project)).json()
    original = await client.get(f"/api/v1/projects/{project}/pert-cpm/file", headers=people["headers"]["pedro"])
    assert original.content == PDF
    detail = (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["pedro"])).json()
    assert detail["pert_cpm"]["filename"] == "pert-cpm.pdf"
    revised = await client.get(f"/api/v1/projects/{project}/pert-cpm/revisions/{revision['id']}/file", headers=people["headers"]["ana"])
    assert revised.content == REVISED_PDF


async def test_only_the_member_contractor_uploads_revisions(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await contractor_project(client, people)
    await assign(client, people, project, "juan")
    for username in ("maria", "ana", "juan", "nobody"):
        assert (await upload_revision(client, people["headers"][username], project)).status_code == 403, username
    lea, _ = await second_contractor(client, session_factory)
    assert (await upload_revision(client, lea, project)).status_code == 404
    no_file = await create_project(client, people["headers"]["maria"], "PRJ-NOFILE")
    await assign(client, people, no_file, "pedro")
    assert (await upload_revision(client, people["headers"]["pedro"], no_file)).status_code == 409
    assert len(await alerts(client, people)) == 1  # only the first project's baseline


# --- Alerts: confirmed plan changes ------------------------------------------------------------------


async def test_a_confirmed_review_creates_a_separate_plan_change_alert_once(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await contractor_project(client, people)
    await assign(client, people, project, "juan")
    revision = (await upload_revision(client, people["headers"]["pedro"], project)).json()

    response = await review(client, people["headers"]["juan"], project, revision["id"])
    assert response.status_code == 200, response.text
    assert (response.json()["review_status"], response.json()["reviewed_by"]) == ("confirmed_significant", "juan")

    items = await alerts(client, people)
    change = [a for a in items if a["kind"] == "plan_change_confirmed"]
    assert len(change) == 1
    assert change[0]["title"] == "Significant plan change confirmed (PERT-CPM revision 1)"
    assert change[0]["status"] == "Confirmed by juan"
    assert change[0]["detail"] == "Checked against the baseline: the critical path moved."
    assert change[0]["source"]["revision_number"] == 1
    upload = next(a for a in items if a["source"]["revision_number"] == 1 and a["kind"] == "pert_cpm_uploaded")
    assert upload["status"] == "Reviewed: significant plan change confirmed"

    # A revision is reviewed once; repeating it changes nothing and adds no alert.
    assert (await review(client, people["headers"]["ana"], project, revision["id"])).status_code == 409
    assert (await review(client, people["headers"]["ana"], project, revision["id"], decision="not_significant")).status_code == 409
    assert len([a for a in await alerts(client, people) if a["kind"] == "plan_change_confirmed"]) == 1


async def test_not_significant_means_no_plan_change_alert(client, people, storage) -> None:  # noqa: F811
    project = await contractor_project(client, people)
    revision = (await upload_revision(client, people["headers"]["pedro"], project)).json()
    response = await review(client, people["headers"]["ana"], project, revision["id"], decision="not_significant", note="Only the title block changed.")
    assert response.status_code == 200
    items = await alerts(client, people)
    assert [a["kind"] for a in items] == ["pert_cpm_uploaded", "pert_cpm_uploaded"]
    assert items[0]["status"] == "Reviewed: not a significant change"


async def test_who_may_review_a_revision(client, people, storage) -> None:  # noqa: F811
    project = await contractor_project(client, people)
    revision = (await upload_revision(client, people["headers"]["pedro"], project)).json()
    for username in ("pedro", "maria", "nobody"):
        assert (await review(client, people["headers"][username], project, revision["id"])).status_code == 403, username
    assert (await review(client, people["headers"]["rosa"], project, revision["id"])).status_code == 404  # not a member
    assert (await review(client, people["headers"]["ana"], project, revision["id"], note="  ")).status_code == 422  # a note is required
    assert (await review(client, people["headers"]["ana"], project, "00000000-0000-4000-8000-000000000000")).status_code == 404
    assert [a["kind"] for a in await alerts(client, people)] == ["pert_cpm_uploaded", "pert_cpm_uploaded"]


async def test_the_database_refuses_a_duplicate_alert(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await contractor_project(client, people)
    async with session_factory() as session:
        key = (await session.execute(select(ManagerAlert.dedupe_key))).scalar_one()
        session.add(ManagerAlert(project_id=__import__("uuid").UUID(project), kind="pert_cpm_uploaded", dedupe_key=key))
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_only_managers_receive_alerts(client, people, storage) -> None:  # noqa: F811
    await contractor_project(client, people)
    for username in ("maria", "juan", "pedro", "nobody"):
        assert (await client.get("/api/v1/alerts", headers=people["headers"][username])).status_code == 403, username
    assert (await client.get("/api/v1/alerts")).status_code == 401
    assert len(await alerts(client, people)) == 1


# --- Letters and contractor notifications --------------------------------------------------------------


async def send_letter(client, headers, project: str, recipient: str, **extra):
    body = {"recipient_id": recipient, "category": "plan_change", "subject": "Revised schedule for roofing", "body": "Please confirm the new roofing dates.", **extra}
    return await client.post(f"/api/v1/projects/{project}/letters", json=body, headers=headers)


async def test_a_manager_letter_notifies_only_its_contractor(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await contractor_project(client, people)
    lea, lea_id = await second_contractor(client, session_factory)
    await assign(client, people, project, "juan")
    revision = (await upload_revision(client, people["headers"]["pedro"], project)).json()

    response = await send_letter(client, people["headers"]["ana"], project, people["ids"]["pedro"], revision_id=revision["id"])
    assert response.status_code == 201, response.text
    letter = response.json()
    assert (letter["sender"], letter["recipient_username"], letter["revision_number"], letter["read_at"]) == ("ana", "pedro", 1, None)

    inbox = (await client.get("/api/v1/notifications", headers=people["headers"]["pedro"])).json()
    assert inbox["unread_count"] == 1
    (item,) = inbox["notifications"]
    assert item["read"] is False
    assert (item["letter"]["subject"], item["letter"]["project_name"], item["letter"]["sender"], item["letter"]["category"]) == ("Revised schedule for roofing", DETAILS["name"], "ana", "plan_change")
    assert (await client.get("/api/v1/notifications", headers=lea)).json() == {"unread_count": 0, "notifications": []}

    # Another contractor cannot open or mark it; the recipient can.
    assert (await client.post(f"/api/v1/notifications/{item['id']}/read", headers=lea)).status_code == 404
    read = await client.post(f"/api/v1/notifications/{item['id']}/read", headers=people["headers"]["pedro"])
    assert read.status_code == 200 and read.json()["read"] is True
    assert (await client.get("/api/v1/notifications", headers=people["headers"]["pedro"])).json()["unread_count"] == 0
    sent = (await client.get(f"/api/v1/projects/{project}/letters", headers=people["headers"]["ana"])).json()
    assert sent[0]["read_at"] is not None


async def test_only_contractors_receive_notifications(client, people, storage) -> None:  # noqa: F811
    project = await contractor_project(client, people)
    item = (await send_letter(client, people["headers"]["ana"], project, people["ids"]["pedro"])).json()
    for username in ("maria", "ana", "juan", "nobody"):
        assert (await client.get("/api/v1/notifications", headers=people["headers"][username])).status_code == 403, username
        assert (await client.post(f"/api/v1/notifications/{item['id']}/read", headers=people["headers"][username])).status_code == 403, username
    assert (await client.get("/api/v1/notifications")).status_code == 401


async def test_letters_go_only_to_contractor_members(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await contractor_project(client, people)
    other = await contractor_project(client, people, "PRJ-FEED-OTHER")
    other_revision = (await upload_revision(client, people["headers"]["pedro"], other)).json()
    await assign(client, people, project, "juan")
    _, lea_id = await second_contractor(client, session_factory)
    assert (await send_letter(client, people["headers"]["ana"], project, people["ids"]["juan"])).status_code == 422  # not a contractor
    assert (await send_letter(client, people["headers"]["ana"], project, lea_id)).status_code == 422  # not a member
    assert (await send_letter(client, people["headers"]["ana"], project, people["ids"]["pedro"], revision_id=other_revision["id"])).status_code == 422
    for username in ("maria", "juan", "pedro", "nobody"):
        assert (await send_letter(client, people["headers"][username], project, people["ids"]["pedro"])).status_code == 403, username
        assert (await client.get(f"/api/v1/projects/{project}/letters", headers=people["headers"][username])).status_code == 403, username
    assert (await client.get("/api/v1/notifications", headers=people["headers"]["pedro"])).json()["notifications"] == []


async def test_notifications_follow_project_membership(client, people, storage) -> None:  # noqa: F811
    project = await contractor_project(client, people)
    await send_letter(client, people["headers"]["ana"], project, people["ids"]["pedro"])
    assert len((await client.get("/api/v1/notifications", headers=people["headers"]["pedro"])).json()["notifications"]) == 1
    removed = await client.delete(f"/api/v1/projects/{project}/members/{people['ids']['pedro']}", headers=people["headers"]["maria"])
    assert removed.status_code == 200, removed.text
    assert (await client.get("/api/v1/notifications", headers=people["headers"]["pedro"])).json()["notifications"] == []


# --- General weather and location -------------------------------------------------------------------------


async def test_general_weather_works_with_no_projects(client, people, weather, session_factory) -> None:  # noqa: F811
    async with session_factory() as session:
        assert (await session.execute(select(func.count()).select_from(Project))).scalar_one() == 0
    for username in ("maria", "ana", "juan", "pedro"):
        response = await client.get("/api/v1/weather", params={"latitude": 14.5995, "longitude": 120.9842}, headers=people["headers"][username])
        assert response.status_code == 200, (username, response.text)
        body = response.json()
        assert (body["status"], len(body["daily"]), body["latitude"], body["longitude"]) == ("ok", 7, 14.5995, 120.9842)
        assert body["advisories"] is None and body["missing_project_data"] == []
    params = weather.requests[0].url.params
    assert (params["latitude"], params["longitude"]) == ("14.5995", "120.9842")
    async with session_factory() as session:
        assert (await session.execute(select(func.count()).select_from(Project))).scalar_one() == 0  # nothing saved


async def test_general_weather_errors_and_access(client, people, weather) -> None:  # noqa: F811
    good = {"latitude": 14.6, "longitude": 121.0}
    assert (await client.get("/api/v1/weather", params=good, headers=people["headers"]["nobody"])).status_code == 403
    assert (await client.get("/api/v1/weather", params=good)).status_code == 401
    assert (await client.get("/api/v1/weather", params={"latitude": 95, "longitude": 121}, headers=people["headers"]["juan"])).status_code == 422
    assert (await client.get("/api/v1/weather", params={"latitude": 14.6}, headers=people["headers"]["juan"])).status_code == 422
    weather.handler = lambda request: httpx.Response(502)
    response = await client.get("/api/v1/weather", params=good, headers=people["headers"]["juan"])
    assert response.status_code == 503 and "could not be loaded" in response.json()["detail"]


async def test_general_location_search(client, people, geocoder) -> None:  # noqa: F811
    response = await client.get("/api/v1/geocode", params={"q": "  Tuguegarao  City "}, headers=people["headers"]["pedro"])
    assert response.status_code == 200, response.text
    assert response.json()["query"] == "Tuguegarao City"
    assert len(response.json()["results"]) == 2
    assert (await client.get("/api/v1/geocode", params={"q": "ab"}, headers=people["headers"]["pedro"])).status_code == 422
    assert (await client.get("/api/v1/geocode", params={"q": "Manila"}, headers=people["headers"]["nobody"])).status_code == 403
    geocoder.handler = lambda request: (_ for _ in ()).throw(httpx.ConnectError("offline"))
    assert (await client.get("/api/v1/geocode", params={"q": "Baguio City"}, headers=people["headers"]["juan"])).status_code == 503


async def test_general_location_never_becomes_a_project_location(client, people, storage, weather) -> None:  # noqa: F811
    project = await contractor_project(client, people)  # DETAILS has the project's own coordinates
    await client.get("/api/v1/weather", params={"latitude": 14.5995, "longitude": 120.9842}, headers=people["headers"]["pedro"])
    detail = (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["pedro"])).json()
    assert (detail["latitude"], detail["longitude"]) == (17.6132, 121.727)
    project_weather = await client.get(f"/api/v1/projects/{project}/weather", headers=people["headers"]["pedro"])
    assert (project_weather.json()["latitude"], project_weather.json()["longitude"]) == (17.6132, 121.727)
