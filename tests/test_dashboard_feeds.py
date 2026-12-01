"""Main dashboard: the Alerts' PERT-CPM alerts, contractor-only notifications (letters and
confirmed plan changes), PERT-CPM revisions and their review, and general weather without
projects. Slippage and severe-weather alerts: test_dashboard_alerts.py.

maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending.
Open-Meteo and Nominatim are mocked; no test calls the internet.
"""

import uuid

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from conftest import login
from rag_backend.database.models import ContractorNotification, DocumentMetadata, ManagerAlert, Project, ProjectLetter, User
from rag_backend.database.repositories import LetterRepository, UserRepository
from rag_backend.services.auth_service import hash_password

from test_pert_cpm_submission import DETAILS, PDF, storage, submit  # noqa: F401
from test_project_map_weather import geocoder, weather  # noqa: F401
from test_project_members import create_project, people  # noqa: F401

REVISED_PDF = b"%PDF-1.7\n% revised PERT-CPM\n1 0 obj << >> endobj\n%%EOF\n"


async def manager_project(client, people, code="PRJ-FEED-1") -> str:  # noqa: F811
    """A project ana (manager) created with its PERT-CPM; pedro (contractor) is its member."""
    response = await submit(client, people["headers"]["ana"], details={**DETAILS, "project_code": code})
    assert response.status_code == 201, response.text
    project = response.json()["id"]
    await assign(client, people, project, "pedro")
    return project


async def assign(client, people, project: str, username: str) -> None:  # noqa: F811
    response = await client.post(f"/api/v1/projects/{project}/members", json={"user_id": people["ids"][username]}, headers=people["headers"]["ana"])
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


async def alerts(client, people, username: str = "ana"):  # noqa: F811
    """The stored PERT-CPM alerts in the user's Alerts (the projects here have no schedule, so
    no slippage alert, and the forecast is offline, so no weather alert)."""
    response = await client.get("/api/v1/alerts", headers=people["headers"][username])
    assert response.status_code == 200, response.text
    return [alert for alert in response.json()["alerts"] if alert["kind"] in ("pert_cpm_uploaded", "plan_change_confirmed")]


async def notifications(client, headers) -> list[dict]:
    response = await client.get("/api/v1/notifications", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["notifications"]


# --- Uploads by the manager ------------------------------------------------------------------------


async def test_the_managers_own_uploads_create_no_alert(client, people, storage) -> None:  # noqa: F811
    project = await manager_project(client, people)  # project created together with its baseline
    later = await create_project(client, people["headers"]["ana"], "PRJ-FEED-2")
    response = await client.post(f"/api/v1/projects/{later}/documents", headers=people["headers"]["ana"], data={"document_type": "pert_cpm"}, files={"file": ("plan.pdf", PDF)})
    assert response.status_code == 201, response.text
    assert (await upload_revision(client, people["headers"]["ana"], project)).status_code == 201
    assert await alerts(client, people) == []
    assert await notifications(client, people["headers"]["pedro"]) == []  # an upload alone notifies nobody


async def test_alerts_of_earlier_contractor_uploads_are_still_shown(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    async with session_factory() as session:
        document = (await session.execute(select(DocumentMetadata))).scalar_one()
        document.user_id = "pedro"  # as uploaded before the role change
        session.add(ManagerAlert(project_id=uuid.UUID(project), kind="pert_cpm_uploaded", document_id=document.file_id, dedupe_key=f"pert_cpm_uploaded:{document.file_id}"))
        await session.commit()
    (alert,) = await alerts(client, people)
    assert alert["kind"] == "pert_cpm_uploaded"
    assert alert["title"] == "PERT-CPM uploaded (original baseline)"
    assert (alert["project_id"], alert["project_name"], alert["project_code"]) == (project, DETAILS["name"], "PRJ-FEED-1")
    assert alert["source"]["filename"] == "pert-cpm.pdf" and alert["source"]["revision_number"] is None
    assert alert["actor"] == "pedro" and alert["event_date"]


async def test_a_revision_upload_awaits_review(client, people, storage) -> None:  # noqa: F811
    project = await manager_project(client, people)
    response = await upload_revision(client, people["headers"]["ana"], project)
    assert response.status_code == 201, response.text
    revision = response.json()
    assert (revision["revision_number"], revision["review_status"], revision["change_summary"]) == (1, "pending_review", "Roofing moved two weeks later.")
    assert revision["submitted_by"] == "ana"
    listed = (await client.get(f"/api/v1/projects/{project}/pert-cpm/revisions", headers=people["headers"]["pedro"])).json()
    assert [(item["revision_number"], item["review_status"]) for item in listed] == [(1, "pending_review")]  # the contractor views it


async def test_the_original_baseline_stays_unchanged(client, people, storage) -> None:  # noqa: F811
    project = await manager_project(client, people)
    revision = (await upload_revision(client, people["headers"]["ana"], project)).json()
    original = await client.get(f"/api/v1/projects/{project}/pert-cpm/file", headers=people["headers"]["pedro"])
    assert original.content == PDF
    detail = (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["pedro"])).json()
    assert detail["pert_cpm"]["filename"] == "pert-cpm.pdf"
    revised = await client.get(f"/api/v1/projects/{project}/pert-cpm/revisions/{revision['id']}/file", headers=people["headers"]["pedro"])
    assert revised.content == REVISED_PDF


async def test_only_managers_upload_revisions(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    await assign(client, people, project, "juan")
    for username in ("maria", "juan", "pedro", "nobody"):  # pedro and juan are members
        assert (await upload_revision(client, people["headers"][username], project)).status_code == 403, username
    lea, _ = await second_contractor(client, session_factory)
    assert (await upload_revision(client, lea, project)).status_code == 403
    no_file = await create_project(client, people["headers"]["ana"], "PRJ-NOFILE")
    assert (await upload_revision(client, people["headers"]["ana"], no_file)).status_code == 409
    assert (await client.get(f"/api/v1/projects/{project}/pert-cpm/revisions", headers=people["headers"]["ana"])).json() == []


# --- Review: confirmed plan changes ------------------------------------------------------------------


async def test_a_confirmed_review_alerts_the_managers_and_notifies_the_contractors_once(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    lea, _ = await second_contractor(client, session_factory)  # a contractor who is not a member
    await assign(client, people, project, "juan")
    revision = (await upload_revision(client, people["headers"]["ana"], project)).json()

    response = await review(client, people["headers"]["juan"], project, revision["id"])
    assert response.status_code == 200, response.text
    assert (response.json()["review_status"], response.json()["reviewed_by"]) == ("confirmed_significant", "juan")

    (change,) = await alerts(client, people)
    assert change["kind"] == "plan_change_confirmed"
    assert change["title"] == "Significant plan change confirmed (PERT-CPM revision 1)"
    assert change["status"] == "Confirmed by juan"
    assert change["detail"] == "Checked against the baseline: the critical path moved."
    assert change["source"]["revision_number"] == 1

    (notice,) = await notifications(client, people["headers"]["pedro"])
    assert (notice["kind"], notice["read"], notice["letter"], notice["progress"]) == ("plan_change", False, None, None)
    assert notice["plan_change"] == {
        "project_id": project, "project_name": DETAILS["name"], "project_code": "PRJ-FEED-1", "revision_id": revision["id"],
        "revision_number": 1, "reviewed_by": "juan", "message": "PERT-CPM revision 1 was confirmed as a significant plan change.",
    }
    assert await notifications(client, lea) == []
    read = await client.post(f"/api/v1/notifications/{notice['id']}/read", headers=people["headers"]["pedro"])
    assert read.status_code == 200 and read.json()["read"] is True

    # A revision is reviewed once; repeating it changes nothing and adds no alert or notice.
    assert (await review(client, people["headers"]["ana"], project, revision["id"])).status_code == 409
    assert (await review(client, people["headers"]["ana"], project, revision["id"], decision="not_significant")).status_code == 409
    assert len(await alerts(client, people)) == 1
    assert len(await notifications(client, people["headers"]["pedro"])) == 1


async def test_the_manager_may_confirm_their_own_upload(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    async with session_factory() as session:  # an inactive contractor member is not notified
        users = UserRepository(session)
        inactive = await users.create_user("old", hash_password("old-password-123"), role="contractor")
        await users.update_user(inactive, is_active=False)
    await client.post(f"/api/v1/projects/{project}/members", json={"user_id": str(inactive.id)}, headers=people["headers"]["ana"])
    revision = (await upload_revision(client, people["headers"]["ana"], project)).json()
    response = await review(client, people["headers"]["ana"], project, revision["id"], note="Verified with the contractor before uploading.")
    assert response.status_code == 200, response.text
    assert response.json()["reviewed_by"] == "ana"
    assert [item["kind"] for item in await notifications(client, people["headers"]["pedro"])] == ["plan_change"]
    async with session_factory() as session:
        recipients = (await session.execute(select(ContractorNotification.recipient_id))).scalars().all()
    assert [str(recipient) for recipient in recipients] == [people["ids"]["pedro"]]


async def test_not_significant_means_no_plan_change_alert_or_notice(client, people, storage) -> None:  # noqa: F811
    project = await manager_project(client, people)
    revision = (await upload_revision(client, people["headers"]["ana"], project)).json()
    response = await review(client, people["headers"]["ana"], project, revision["id"], decision="not_significant", note="Only the title block changed.")
    assert response.status_code == 200
    assert response.json()["review_status"] == "not_significant"
    assert await alerts(client, people) == []
    assert await notifications(client, people["headers"]["pedro"]) == []


async def test_who_may_review_a_revision(client, people, storage) -> None:  # noqa: F811
    project = await manager_project(client, people)
    revision = (await upload_revision(client, people["headers"]["ana"], project)).json()
    for username in ("pedro", "maria", "nobody"):
        assert (await review(client, people["headers"][username], project, revision["id"])).status_code == 403, username
    assert (await review(client, people["headers"]["rosa"], project, revision["id"])).status_code == 404  # not a member
    assert (await review(client, people["headers"]["ana"], project, revision["id"], note="  ")).status_code == 422  # a note is required
    assert (await review(client, people["headers"]["ana"], project, "00000000-0000-4000-8000-000000000000")).status_code == 404
    assert await alerts(client, people) == []
    assert await notifications(client, people["headers"]["pedro"]) == []


async def test_the_database_refuses_a_duplicate_alert(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    revision = (await upload_revision(client, people["headers"]["ana"], project)).json()
    assert (await review(client, people["headers"]["ana"], project, revision["id"])).status_code == 200
    async with session_factory() as session:
        key = (await session.execute(select(ManagerAlert.dedupe_key))).scalar_one()
        session.add(ManagerAlert(project_id=uuid.UUID(project), kind="plan_change_confirmed", dedupe_key=key))
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_who_receives_the_pert_cpm_alerts(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)  # pedro is a member
    revision = (await upload_revision(client, people["headers"]["ana"], project)).json()
    assert (await review(client, people["headers"]["ana"], project, revision["id"])).status_code == 200
    async with session_factory() as session:  # an upload alert as from before the role change
        document = (await session.execute(select(DocumentMetadata).where(DocumentMetadata.filename == "pert-cpm.pdf"))).scalar_one()
        session.add(ManagerAlert(project_id=uuid.UUID(project), kind="pert_cpm_uploaded", document_id=document.file_id, dedupe_key=f"pert_cpm_uploaded:{document.file_id}"))
        await session.commit()
    # The manager sees both; the project's contractor and member site engineer only the confirmed change.
    assert sorted(alert["kind"] for alert in await alerts(client, people)) == ["pert_cpm_uploaded", "plan_change_confirmed"]
    assert [alert["kind"] for alert in await alerts(client, people, "pedro")] == ["plan_change_confirmed"]
    assert await alerts(client, people, "juan") == []  # not a member yet
    await assign(client, people, project, "juan")
    assert [alert["kind"] for alert in await alerts(client, people, "juan")] == ["plan_change_confirmed"]
    lea, _ = await second_contractor(client, session_factory)  # a contractor of no project
    assert (await client.get("/api/v1/alerts", headers=lea)).json() == {"alerts": [], "weather_unavailable": []}
    # The admin (accounts only) and pending users get no Alerts.
    for username in ("maria", "nobody"):
        assert (await client.get("/api/v1/alerts", headers=people["headers"][username])).status_code == 403, username
    assert (await client.get("/api/v1/alerts")).status_code == 401


# --- Letters and contractor notifications --------------------------------------------------------------


async def existing_letter(
    session_factory, project: str, recipient_id: str, *, category: str = "plan_change", subject: str = "Revised schedule for roofing",
    body: str = "Please confirm the new roofing dates.", revision_id: str | None = None,
) -> ProjectLetter:
    """A manual letter ana sent before Stage 4. The form and POST .../letters are gone (letters are
    now sent only as memoranda), but these letters stay in the database and still load."""
    async with session_factory() as session:
        recipient = await session.get(User, uuid.UUID(recipient_id))
        assert recipient is not None
        letter, _ = await LetterRepository(session).send(
            ProjectLetter(
                id=uuid.uuid4(), project_id=uuid.UUID(project), sender_username="ana", recipient_id=recipient.id,
                recipient_username=recipient.username, category=category, subject=subject, body=body,
                revision_id=uuid.UUID(revision_id) if revision_id else None,
            )
        )
        return letter


async def test_a_letter_sent_before_stage_4_still_reaches_only_its_contractor(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    lea, lea_id = await second_contractor(client, session_factory)
    await assign(client, people, project, "juan")
    revision = (await upload_revision(client, people["headers"]["ana"], project)).json()
    await existing_letter(session_factory, project, people["ids"]["pedro"], revision_id=revision["id"])

    (letter,) = (await client.get(f"/api/v1/projects/{project}/letters", headers=people["headers"]["ana"])).json()
    assert (letter["sender"], letter["recipient_username"], letter["category"], letter["revision_number"], letter["read_at"]) == ("ana", "pedro", "plan_change", 1, None)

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


async def test_only_contractors_receive_notifications(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    await existing_letter(session_factory, project, people["ids"]["pedro"])
    (item,) = (await client.get("/api/v1/notifications", headers=people["headers"]["pedro"])).json()["notifications"]
    for username in ("maria", "ana", "juan", "nobody"):
        assert (await client.get("/api/v1/notifications", headers=people["headers"][username])).status_code == 403, username
        assert (await client.post(f"/api/v1/notifications/{item['id']}/read", headers=people["headers"][username])).status_code == 403, username
    assert (await client.get("/api/v1/notifications")).status_code == 401


async def test_letters_can_no_longer_be_written_by_hand(client, people, storage, session_factory) -> None:  # noqa: F811
    """The manual letter form is gone: POST .../letters does not exist for anyone (letters are sent
    only as memoranda), and only managers list the project's letters."""
    project = await manager_project(client, people)
    await assign(client, people, project, "juan")
    manual = {"recipient_id": people["ids"]["pedro"], "category": "plan_change", "subject": "Roofing", "body": "Please confirm."}
    for username in ("ana", "maria", "juan", "pedro", "nobody"):
        response = await client.post(f"/api/v1/projects/{project}/letters", json=manual, headers=people["headers"][username])
        assert response.status_code == 405, (username, response.text)
    for username in ("maria", "juan", "pedro", "nobody"):
        assert (await client.get(f"/api/v1/projects/{project}/letters", headers=people["headers"][username])).status_code == 403, username
    assert (await client.get(f"/api/v1/projects/{project}/letters", headers=people["headers"]["ana"])).json() == []
    assert (await client.get("/api/v1/notifications", headers=people["headers"]["pedro"])).json()["notifications"] == []


async def test_the_old_manual_categories_still_load(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    for category in ("plan_change", "project_concern", "other"):
        await existing_letter(session_factory, project, people["ids"]["pedro"], category=category, subject=f"About {category}")
    letters = (await client.get(f"/api/v1/projects/{project}/letters", headers=people["headers"]["ana"])).json()
    assert sorted(letter["category"] for letter in letters) == ["other", "plan_change", "project_concern"]
    inbox = (await client.get("/api/v1/notifications", headers=people["headers"]["pedro"])).json()["notifications"]
    assert sorted(item["letter"]["category"] for item in inbox) == ["other", "plan_change", "project_concern"]


async def test_notifications_follow_project_membership(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    await existing_letter(session_factory, project, people["ids"]["pedro"])
    assert len((await client.get("/api/v1/notifications", headers=people["headers"]["pedro"])).json()["notifications"]) == 1
    removed = await client.delete(f"/api/v1/projects/{project}/members/{people['ids']['pedro']}", headers=people["headers"]["ana"])
    assert removed.status_code == 200, removed.text
    assert (await client.get("/api/v1/notifications", headers=people["headers"]["pedro"])).json()["notifications"] == []


# --- General weather and location -------------------------------------------------------------------------


async def test_general_weather_works_with_no_projects(client, people, weather, session_factory) -> None:  # noqa: F811
    async with session_factory() as session:
        assert (await session.execute(select(func.count()).select_from(Project))).scalar_one() == 0
    for username in ("ana", "juan", "pedro"):
        response = await client.get("/api/v1/weather", params={"latitude": 14.5995, "longitude": 120.9842}, headers=people["headers"][username])
        assert response.status_code == 200, (username, response.text)
        body = response.json()
        assert (body["status"], len(body["daily"]), body["latitude"], body["longitude"]) == ("ok", 7, 14.5995, 120.9842)
        assert body["advisories"] is None and body["missing_project_data"] == []
    params = weather.requests[0].url.params
    assert (params["latitude"], params["longitude"]) == ("14.60", "120.98")  # the place: 2 decimals
    assert body["provider"] == "open-meteo" and "Open-Meteo" in body["source"]
    async with session_factory() as session:
        assert (await session.execute(select(func.count()).select_from(Project))).scalar_one() == 0  # nothing saved


async def test_general_weather_errors_and_access(client, people, weather) -> None:  # noqa: F811
    good = {"latitude": 14.6, "longitude": 121.0}
    assert (await client.get("/api/v1/weather", params=good, headers=people["headers"]["nobody"])).status_code == 403
    assert (await client.get("/api/v1/weather", params=good, headers=people["headers"]["maria"])).status_code == 403  # the admin: accounts only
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
    project = await manager_project(client, people)  # DETAILS has the project's own coordinates
    await client.get("/api/v1/weather", params={"latitude": 14.5995, "longitude": 120.9842}, headers=people["headers"]["pedro"])
    detail = (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["pedro"])).json()
    assert (detail["latitude"], detail["longitude"]) == (17.6132, 121.727)
    project_weather = await client.get(f"/api/v1/projects/{project}/weather", headers=people["headers"]["pedro"])
    assert (project_weather.json()["latitude"], project_weather.json()["longitude"]) == (17.6132, 121.727)


async def test_revision_files_are_deleted_only_with_their_project(client, people, storage) -> None:  # noqa: F811
    """A revision is a project file: no route deletes it (the former personal document routes
    are gone, NEW-11); it is removed only with its project."""
    project = await manager_project(client, people)
    revision = (await upload_revision(client, people["headers"]["ana"], project)).json()
    assert (await client.delete(f"/api/v1/documents/{revision['file_id']}", headers=people["headers"]["ana"])).status_code == 404
    assert (await client.delete(f"/api/v1/admin/documents/{revision['file_id']}", headers=people["headers"]["maria"])).status_code == 404
    listed = await client.get(f"/api/v1/projects/{project}/pert-cpm/revisions", headers=people["headers"]["ana"])
    assert [item["id"] for item in listed.json()] == [revision["id"]]
    assert (await client.get(f"/api/v1/projects/{project}/pert-cpm/revisions/{revision['id']}/file", headers=people["headers"]["ana"])).content == REVISED_PDF
