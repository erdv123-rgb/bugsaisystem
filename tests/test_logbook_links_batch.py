"""Saving several lines of a verified logbook together ("Save all matched lines"): every line is
checked first, all are saved in one commit or none, the totals count the batch's own lines, and
the progress status (with the contractor's notice) is updated once.

ana manager, juan member site engineer, pedro contractor member (see test_progress_api).
"""

from sqlalchemy import func, select

from rag_backend.database.models import LogbookLineLink, LogbookLineLinkHistory

from test_daily_logbooks import model, project_id, storage  # noqa: F401
from test_progress_api import CIVIL, link, links_url, logbook_with_lines, progress_url, save_activities
from test_progress_notifications import contractor_notices
from test_project_members import people  # noqa: F401


def batch_url(project: str, logbook: str) -> str:
    return links_url(project, logbook, "batch")


def line(index: int, **body) -> dict:
    return {"category": CIVIL, "line_index": index, **body}


async def saved(session_factory) -> tuple[int, int]:
    async with session_factory() as session:
        count = lambda model: session.execute(select(func.count()).select_from(model))  # noqa: E731
        return (await count(LogbookLineLink)).scalar_one(), (await count(LogbookLineLinkHistory)).scalar_one()


async def test_several_lines_are_saved_together_and_notify_once(client, people, project_id, model, session_factory) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 digging", "B2 pouring", "Housekeeping"]))["id"]
    juan = people["headers"]["juan"]

    response = await client.put(batch_url(project_id, logbook), headers=juan, json={"links": [
        line(0, link_type="activity", activity_code="A1", quantity=20),
        line(1, link_type="activity", activity_code="B2", percent=50),
        line(2, link_type="not_activity"),
    ]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert [(item["link"]["link_type"], item["link"]["activity_code"]) for item in body["lines"]] == [
        ("activity", "A1"), ("activity", "B2"), ("not_activity", None)
    ]
    recorded = {item["code"]: item["recorded_percent"] for item in body["activities"]}
    assert recorded == {"A1": 40, "B2": 50}
    assert await saved(session_factory) == (3, 3)  # three links, three "created" history rows

    # The progress follows right away: A1 40% x 2/3 + B2 50% x 1/3.
    assert (await client.get(progress_url(project_id, "2026-01-10"), headers=juan)).json()["actual_percent"] == 43.33
    # One status update for the whole batch: the contractor gets one notice.
    assert len(await contractor_notices(client, people)) == 1


async def test_nothing_is_saved_when_one_line_is_refused(client, people, project_id, model, session_factory) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-08", ["A1 digging", "A1 more digging"]))["id"]
    juan = people["headers"]["juan"]

    # 40 + 20 cu.m. of A1's 50: the second line (checked with the first) would take it to 120%.
    response = await client.put(batch_url(project_id, logbook), headers=juan, json={"links": [
        line(0, link_type="activity", activity_code="A1", quantity=40),
        line(1, link_type="activity", activity_code="A1", quantity=20),
    ]})
    assert response.status_code == 422
    assert response.json()["detail"].startswith(f"{CIVIL}, line 2: Activity A1 would reach 120%")
    assert await saved(session_factory) == (0, 0)
    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert [item["link"] for item in listed["lines"]] == [None, None]
    assert await contractor_notices(client, people) == []


async def test_a_correction_in_the_batch_replaces_the_saved_value(client, people, project_id, model, session_factory) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-08", ["A1 digging", "A1 more digging"]))["id"]
    juan = people["headers"]["juan"]
    assert (await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="A1", quantity=40)).status_code == 200

    # Line 1 is corrected from 40 to 45, so 5 more fit (50 of 50): the old 40 is not counted twice.
    response = await client.put(batch_url(project_id, logbook), headers=juan, json={"links": [
        line(0, link_type="activity", activity_code="A1", quantity=45),
        line(1, link_type="activity", activity_code="A1", quantity=5),
    ]})
    assert response.status_code == 200, response.text
    assert next(item for item in response.json()["activities"] if item["code"] == "A1")["recorded_percent"] == 100
    async with session_factory() as session:
        history = (await session.execute(select(LogbookLineLinkHistory.action).order_by(LogbookLineLinkHistory.changed_at))).scalars().all()
    assert sorted(history) == ["created", "created", "updated"]


async def test_bad_batches_are_refused(client, people, project_id, model) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 digging"]))["id"]
    juan = people["headers"]["juan"]
    put = lambda links, headers=juan: client.put(batch_url(project_id, logbook), headers=headers, json={"links": links})  # noqa: E731

    missing = await put([line(5, link_type="not_activity")])
    assert missing.status_code == 404 and missing.json()["detail"] == f"{CIVIL}, line 6: This activity line is not on the verified logbook."
    twice = await put([line(0, link_type="not_activity"), line(0, link_type="not_activity")])
    assert twice.status_code == 422 and "listed more than once" in twice.json()["detail"]
    unknown = await put([line(0, link_type="activity", activity_code="Z9", percent=10)])
    assert unknown.status_code == 422 and '"Z9" is not one of its codes' in unknown.json()["detail"]
    assert (await put([])).status_code == 422
    for username in ("ana", "pedro"):  # only the project's site engineer records progress
        assert (await put([line(0, link_type="not_activity")], people["headers"][username])).status_code == 403, username


async def test_an_unverified_logbook_cannot_be_linked_in_a_batch(client, people, project_id, model) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 digging"], verify=False))["id"]
    response = await client.put(batch_url(project_id, logbook), headers=people["headers"]["juan"], json={"links": [line(0, link_type="not_activity")]})
    assert response.status_code == 409
