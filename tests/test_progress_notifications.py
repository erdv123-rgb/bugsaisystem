"""Contractor notifications when a project's progress status CHANGES (ahead, far ahead, behind,
critical). Returning to on track sends nothing; the same status again sends nothing; only active
contractor members of the project receive them. The last status is stored per project. The
status is re-checked after an SWA is saved or deleted (the actual), never after a logbook line
link (a site record), and is not evaluated before the first SWA.

API accounts (test_project_members): maria admin, ana manager, juan/rosa site engineers, pedro
contractor, nobody pending. juan and pedro are members of the project from test_daily_logbooks.
"""

from datetime import date, datetime, timezone

import pytest
from conftest import add_swa
from sqlalchemy import select

from rag_backend.database.models import ContractorNotification, Project, ProjectMember, ProjectProgressStatus, User
from rag_backend.database.repositories import ProgressStatusRepository
from rag_backend.services import local_time

from test_daily_logbooks import model, project_id, storage  # noqa: F401
from test_dashboard_feeds import existing_letter
from test_progress_api import ACTIVITIES, link, logbook_with_lines, save_activities
from test_project_members import people  # noqa: F401
from test_swa_upload import gents_workbook, swa_url, upload_file

# --- Status changes (repository) ---------------------------------------------------------------------


@pytest.fixture
async def site(session_factory):
    """A project with two contractor members, one inactive contractor member, a site engineer and
    a manager member, plus a contractor of another project."""
    async with session_factory() as session:
        project = Project(project_code="PRJ-NOTE", name="Gents Dormitory", location="Butuan", start_date=date(2026, 1, 5), end_date=date(2026, 12, 20))
        other = Project(project_code="PRJ-OTHER", name="Other", location="Butuan", start_date=date(2026, 1, 5), end_date=date(2026, 12, 20))
        users = {
            name: User(username=name, role=role, is_active=name != "c_inactive")
            for name, role in [("c1", "contractor"), ("c2", "contractor"), ("c_inactive", "contractor"), ("c_other", "contractor"),
                               ("se", "site_engineer"), ("mgr", "manager")]
        }
        session.add_all([project, other, *users.values()])
        await session.flush()
        session.add_all([ProjectMember(project_id=project.id, user_id=users[name].id) for name in ("c1", "c2", "c_inactive", "se", "mgr")])
        session.add(ProjectMember(project_id=other.id, user_id=users["c_other"].id))
        await session.commit()
        return project.id, {name: user.id for name, user in users.items()}


async def record(session_factory, project, status: str, slippage: float = 0) -> int:
    async with session_factory() as session:
        return await ProgressStatusRepository(session).record(
            project, status=status, as_of=date(2026, 10, 20), planned=50, actual=50 + slippage, slippage=slippage, message=f"Now {status}.",
        )


async def notices(session_factory) -> list[tuple]:
    async with session_factory() as session:
        rows = (await session.execute(select(ContractorNotification).order_by(ContractorNotification.created_at))).scalars().all()
    return [(row.recipient_id, row.progress_status, row.message, row.kind, row.letter_id) for row in rows]


async def test_a_change_notifies_each_active_contractor_member_once(session_factory, site) -> None:
    project, ids = site
    assert await record(session_factory, project, "on_track") == 0  # no stored status counts as on track
    assert await record(session_factory, project, "behind", -6) == 2
    rows = await notices(session_factory)
    assert {row[0] for row in rows} == {ids["c1"], ids["c2"]}  # not the inactive one, the other project's, the engineer or the manager
    assert {row[1:] for row in rows} == {("behind", "Now behind.", "progress_status", None)}
    async with session_factory() as session:
        stored = await session.get(ProjectProgressStatus, project)
    assert (stored.status, stored.as_of, stored.slippage) == ("behind", date(2026, 10, 20), -6)


async def test_the_same_status_again_sends_nothing(session_factory, site) -> None:
    project, _ = site
    assert await record(session_factory, project, "behind", -6) == 2
    assert await record(session_factory, project, "behind", -9) == 0
    assert await record(session_factory, project, "behind", -5) == 0
    assert len(await notices(session_factory)) == 2


@pytest.mark.parametrize(
    "steps",
    [
        [("behind", 2), ("critical", 2)],
        [("critical", 2), ("behind", 2)],
        [("behind", 2), ("ahead", 2)],
        [("ahead", 2), ("far_ahead", 2)],
        [("far_ahead", 2), ("ahead", 2)],
        [("behind", 2), ("on_track", 0), ("behind", 2)],  # back on track sends nothing, but resets
        [("critical", 2), ("on_track", 0), ("on_track", 0), ("far_ahead", 2)],
    ],
    ids=["behind-critical", "critical-behind", "behind-ahead", "ahead-far_ahead", "far_ahead-ahead", "via-on-track", "on-track-twice"],
)
async def test_every_change_to_a_notified_status_notifies(session_factory, site, steps) -> None:
    project, _ = site
    for status, created in steps:
        assert await record(session_factory, project, status) == created, status
    assert len(await notices(session_factory)) == sum(created for _, created in steps)


async def test_the_last_status_survives_a_new_session(session_factory, site) -> None:
    project, _ = site
    await record(session_factory, project, "critical", -20)
    # A new session (as after a restart) reads the stored status: no second notice.
    assert await record(session_factory, project, "critical", -25) == 0


# --- Triggers (API) -------------------------------------------------------------------------------------
# The real "today" (UTC) is used, after every planned date of these activities (January 2026).


async def contractor_notices(client, people) -> list[dict]:  # noqa: F811
    body = (await client.get("/api/v1/notifications", headers=people["headers"]["pedro"])).json()
    return [item for item in body["notifications"] if item["kind"] == "progress_status"]


async def read_today(client, people, project_id) -> None:  # noqa: F811
    """Today's progress read: re-checks the status (as the project page does)."""
    assert (await client.get(f"/api/v1/projects/{project_id}/progress", headers=people["headers"]["ana"])).status_code == 200


async def test_a_link_notifies_nobody_and_saving_the_swa_notifies_the_contractor_once(client, people, project_id, model, session_factory, storage) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    assert await contractor_notices(client, people) == []  # a plan without an SWA: no status yet
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 digging", "B2 pouring"]))["id"]
    juan, ana = people["headers"]["juan"], people["headers"]["ana"]

    # Approving a line is a site record: no status check, no notice (even though planned is 100%).
    assert (await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="A1")).status_code == 200
    assert await contractor_notices(client, people) == []

    # The manager saves the SWA: its encoded total (7.5%) is the actual; planned 100% (all past).
    content = gents_workbook([("A1", "Excavation", 50, "cu.m.", 50, 7500, 0.75, 0, 5, 5), ("B2", "Pouring", 1, "l.s", 1, 2500, 0.25, 0, 0, 0)], total=7.5)
    preview = (await client.post(swa_url(project_id, "preview"), headers=ana, **upload_file(content))).json()
    saved = await client.post(swa_url(project_id), headers=ana, **upload_file(content, file_hash=preview["file_hash"]))
    assert saved.status_code == 201, saved.text
    today = local_time.today().isoformat()
    (notice,) = await contractor_notices(client, people)
    assert notice["letter"] is None and notice["read"] is False
    assert notice["progress"]["status"] == "critical" and notice["progress"]["project_id"] == project_id
    assert notice["progress"]["message"] == (
        f"As of {today} the project is critically behind schedule: planned 100%, actual 7.5% (SWA as of 2026-01-31), slippage -92.5%."
    )

    # Saving the line again changes nothing: still one notice.
    assert (await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="A1")).status_code == 200
    assert len(await contractor_notices(client, people)) == 1
    # Deleting the SWA re-checks too: without an SWA nothing is evaluated, so no new notice.
    assert (await client.delete(swa_url(project_id, saved.json()["id"]), headers=ana)).status_code == 200
    assert len(await contractor_notices(client, people)) == 1

    # Only the project's contractor is notified.
    async with session_factory() as session:
        recipients = (await session.execute(select(User.username).join(ContractorNotification, ContractorNotification.recipient_id == User.id))).scalars().all()
    assert recipients == ["pedro"]
    # The notice can be marked read like a letter.
    read = await client.post(f"/api/v1/notifications/{notice['id']}/read", headers=people["headers"]["pedro"])
    assert read.status_code == 200 and read.json()["read"] is True and read.json()["progress"]["status"] == "critical"


async def test_back_on_track_sends_nothing_and_a_pert_cpm_change_notifies(client, people, project_id, model, monkeypatch, session_factory) -> None:  # noqa: F811
    at_utc(monkeypatch, 2026, 1, 6, 3, 0)  # 2026-01-06 in Manila: A1 planned 20% (day 2 of 10) x 2/3 = 13.33%
    await save_activities(client, people, project_id)
    await add_swa(session_factory, project_id, "2026-01-05", {"A1": 10.0}, 6.67)  # 6.67%: behind, 1 notice
    await read_today(client, people, project_id)
    await add_swa(session_factory, project_id, "2026-01-06", {"A1": 20.0}, 13.33)  # 13.33%: on track
    await read_today(client, people, project_id)
    assert [item["progress"]["status"] for item in await contractor_notices(client, people)] == ["behind"]

    # The plan gains Z0 (2 days from the start, already due): by duration (A1 10, B2 5, Z0 2) planned
    # (20% x 10 + 100% x 2) / 17 = 23.53%; actual the SWA's 13.33% -> behind again.
    await save_activities(client, people, project_id, [*ACTIVITIES, {"code": "Z0", "description": "Mobilization", "duration_days": 2}])
    statuses = [item["progress"]["status"] for item in await contractor_notices(client, people)]
    assert statuses == ["behind", "behind"]  # newest first; the second one comes from the PERT-CPM change


# --- The Manila date, never the UTC date ---------------------------------------------------------------


def at_utc(monkeypatch, *args) -> None:
    """Freeze the backend's clock at this UTC time."""
    monkeypatch.setattr(local_time, "now_utc", lambda: datetime(*args, tzinfo=timezone.utc))


def test_today_is_the_manila_date(monkeypatch) -> None:
    at_utc(monkeypatch, 2026, 1, 6, 15, 59)  # 23:59 in Manila
    assert local_time.today() == date(2026, 1, 6)
    at_utc(monkeypatch, 2026, 1, 6, 16, 0)  # midnight in Manila
    assert local_time.today() == date(2026, 1, 7)
    at_utc(monkeypatch, 2026, 1, 6, 23, 30)  # 07:30 the next day in Manila
    assert local_time.today() == date(2026, 1, 7)


async def test_the_notice_shows_the_manila_date_at_23_30_utc(client, people, project_id, model, monkeypatch, session_factory) -> None:  # noqa: F811
    at_utc(monkeypatch, 2026, 1, 6, 23, 30)  # 2026-01-07 07:30 in Manila
    await save_activities(client, people, project_id)
    await add_swa(session_factory, project_id, "2026-01-06", {"A1": 10.0}, 6.67)
    await read_today(client, people, project_id)
    (notice,) = await contractor_notices(client, people)
    # On 2026-01-07 A1 is planned 30% (day 3 of 10): 30% x 2/3 = 20%. Actual: the SWA's 6.67%.
    assert notice["progress"]["message"] == (
        "As of 2026-01-07 the project is behind schedule: planned 20%, actual 6.67% (SWA as of 2026-01-06), slippage -13.33%."
    )
    # The progress endpoint's default date is the same Manila date.
    body = (await client.get(f"/api/v1/projects/{project_id}/progress", headers=people["headers"]["juan"])).json()
    assert body["as_of"] == "2026-01-07"


# --- Slipping only because days pass: re-checked when progress is read or projects are listed -----------


async def test_time_alone_moves_the_status_on_the_next_read_and_notifies_once(client, people, project_id, model, monkeypatch, session_factory) -> None:  # noqa: F811
    juan = people["headers"]["juan"]
    progress_url = f"/api/v1/projects/{project_id}/progress"
    await save_activities(client, people, project_id)
    # An SWA each day keeps pace with the plan (on track).
    at_utc(monkeypatch, 2026, 1, 6, 3, 0)
    await add_swa(session_factory, project_id, "2026-01-05", {"A1": 10.0}, 6.67)
    await add_swa(session_factory, project_id, "2026-01-06", {"A1": 20.0}, 13.33)
    # On 01-06 A1 is planned 20% (day 2 of 10) x 2/3 = 13.33%; the SWA's actual 13.33%.
    assert (await client.get(progress_url, headers=juan)).json()["status"] == "on_track"
    assert await contractor_notices(client, people) == []

    # No new SWA; a day later the plan is ahead of the work: planned 20% vs. actual 13.33% -> behind.
    at_utc(monkeypatch, 2026, 1, 7, 3, 0)
    assert (await client.get(progress_url, headers=juan)).json()["status"] == "behind"
    (notice,) = await contractor_notices(client, people)
    assert notice["progress"]["message"] == (
        "As of 2026-01-07 the project is behind schedule: planned 20%, actual 13.33% (SWA as of 2026-01-06), slippage -6.67%."
    )
    # Reading again (the project page, the progress card) creates nothing new.
    await client.get(progress_url, headers=juan)
    await client.get(progress_url, headers=people["headers"]["ana"])
    assert len(await contractor_notices(client, people)) == 1

    # Reading another date is only a view: it never records a status.
    await client.get(f"{progress_url}?as_of=2026-01-14", headers=juan)
    assert len(await contractor_notices(client, people)) == 1

    # Two more days: a dashboard listing the project re-checks it (planned 33.33% vs. 13.33% -> critical).
    at_utc(monkeypatch, 2026, 1, 9, 3, 0)
    assert (await client.get("/api/v1/projects/me", headers=juan)).status_code == 200
    assert [item["progress"]["status"] for item in await contractor_notices(client, people)] == ["critical", "behind"]
    # Every dashboard that lists it (manager, contractor, site engineer) only re-checks: no repeat.
    assert (await client.get("/api/v1/projects", headers=people["headers"]["ana"])).status_code == 200
    assert (await client.get("/api/v1/projects/me", headers=people["headers"]["pedro"])).status_code == 200
    assert (await client.get("/api/v1/projects/me", headers=juan)).status_code == 200
    assert len(await contractor_notices(client, people)) == 2


async def test_letters_still_appear_beside_progress_notices(client, people, project_id, model, session_factory) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    await add_swa(session_factory, project_id, "2026-01-10", {"A1": 10.0}, 6.67)
    await read_today(client, people, project_id)
    await existing_letter(session_factory, project_id, people["ids"]["pedro"], category="project_concern", subject="Slippage", body="Please submit a catch-up plan.")
    body = (await client.get("/api/v1/notifications", headers=people["headers"]["pedro"])).json()
    assert [item["kind"] for item in body["notifications"]] == ["letter", "progress_status"]  # newest first
    assert body["unread_count"] == 2
    assert body["notifications"][0]["letter"]["subject"] == "Slippage" and body["notifications"][0]["progress"] is None
    # Other roles have no notifications at all.
    assert (await client.get("/api/v1/notifications", headers=people["headers"]["juan"])).status_code == 403
