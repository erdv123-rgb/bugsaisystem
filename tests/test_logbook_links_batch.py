"""Approving several lines of a verified logbook together ("Approve all proposed"): every line is
checked first, all are saved in one commit or none, the AI matches record the decisions, and the
progress status (with the contractor's notice) is updated once.

ana manager, juan member site engineer, pedro contractor member (see test_progress_api).
"""

from conftest import audit_log
from sqlalchemy import func, select

from rag_backend.database.models import LogbookLineLink, LogbookLineLinkHistory
from rag_backend.services.logbook_matching import LlmLineMatch, LlmLineMatches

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


async def test_the_proposed_lines_are_approved_together_without_a_status_check(client, people, project_id, model, session_factory) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    model.matching.answer = LlmLineMatches(matches=[
        LlmLineMatch(line_id="L1", activity_code="A1", confidence=0.95, reason="Digging is the excavation."),
        LlmLineMatch(line_id="L2", activity_code="B2", confidence=0.9, reason="Pouring is the footing concrete."),
        LlmLineMatch(line_id="L3", activity_code="", confidence=0.9, reason="Housekeeping is not an activity."),
    ])
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 digging", "B2 pouring", "Housekeeping"]))["id"]
    juan = people["headers"]["juan"]

    response = await client.put(batch_url(project_id, logbook), headers=juan, json={"links": [
        line(0, link_type="activity", activity_code="A1"),
        line(1, link_type="activity", activity_code="B2"),
    ]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert [(item["link"]["link_type"], item["link"]["activity_code"], item["match"]["decision"]) for item in body["lines"][:2]] == [
        ("activity", "A1", "approved"), ("activity", "B2", "approved"),
    ]
    # The housekeeping line (no activity) is not in the batch: it waits to be rejected.
    assert (body["lines"][2]["link"], body["lines"][2]["match"]["decision"]) == (None, "pending")
    assert await saved(session_factory) == (2, 2)  # two links, two "created" history rows
    recorded = await audit_log(session_factory, "line_match_approved", "line_match_changed")
    assert [(action, actor, target, details["line"], details["activity_code"]) for action, actor, target, details in recorded] == [
        ("line_match_approved", "juan", logbook, f"{CIVIL} 1", "A1"),
        ("line_match_approved", "juan", logbook, f"{CIVIL} 2", "B2"),
    ]

    # A work day each (site records), but no progress: only an SWA gives the actual, so the
    # status is not re-checked and the contractor gets no notice.
    body = (await client.get(progress_url(project_id, "2026-01-10"), headers=juan)).json()
    assert body["actual_percent"] == 0 and body["swa"] is None and [row["work_days"] for row in body["activities"]] == [1, 1]
    assert await contractor_notices(client, people) == []


async def test_nothing_is_saved_when_one_line_is_refused(client, people, project_id, model, session_factory) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-08", ["A1 digging", "A1 more digging"]))["id"]
    juan = people["headers"]["juan"]

    # Line 2 does not say that A1 was completed.
    response = await client.put(batch_url(project_id, logbook), headers=juan, json={"links": [
        line(0, link_type="activity", activity_code="A1"),
        line(1, link_type="activity", activity_code="A1", completed=True),
    ]})
    assert response.status_code == 422
    assert response.json()["detail"] == f"{CIVIL}, line 2: The line does not say that the activity was completed, so it cannot be approved as completed."
    assert await saved(session_factory) == (0, 0)
    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert [item["link"] for item in listed["lines"]] == [None, None]
    assert await contractor_notices(client, people) == []


async def test_a_batch_with_not_an_activity_is_refused_and_nothing_is_saved(client, people, project_id, model, session_factory) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-08", ["A1 digging", "Housekeeping"]))["id"]
    juan = people["headers"]["juan"]

    response = await client.put(batch_url(project_id, logbook), headers=juan, json={"links": [
        line(0, link_type="activity", activity_code="A1"),  # valid, but the batch is all or nothing
        line(1, link_type="not_activity"),
    ]})
    assert response.status_code == 422
    assert response.json()["detail"] == f"{CIVIL}, line 2: Lines that are not PERT-CPM activities are rejected instead."
    assert await saved(session_factory) == (0, 0)
    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert [item["link"] for item in listed["lines"]] == [None, None]
    assert await contractor_notices(client, people) == []


async def test_a_changed_line_in_the_batch_replaces_its_saved_link(client, people, project_id, model, session_factory) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-08", ["A1 digging", "B2 pouring"]))["id"]
    juan = people["headers"]["juan"]
    assert (await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="B2")).status_code == 200

    response = await client.put(batch_url(project_id, logbook), headers=juan, json={"links": [
        line(0, link_type="activity", activity_code="A1"),
        line(1, link_type="activity", activity_code="B2"),
    ]})
    assert response.status_code == 200, response.text
    assert [item["link"]["activity_code"] for item in response.json()["lines"]] == ["A1", "B2"]
    async with session_factory() as session:
        history = (await session.execute(select(LogbookLineLinkHistory.action).order_by(LogbookLineLinkHistory.changed_at))).scalars().all()
    assert sorted(history) == ["created", "created", "updated"]


async def test_bad_batches_are_refused(client, people, project_id, model) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 digging"]))["id"]
    juan = people["headers"]["juan"]
    put = lambda links, headers=juan: client.put(batch_url(project_id, logbook), headers=headers, json={"links": links})  # noqa: E731

    a1 = {"link_type": "activity", "activity_code": "A1"}
    missing = await put([line(5, **a1)])
    assert missing.status_code == 404 and missing.json()["detail"] == f"{CIVIL}, line 6: This activity line is not on the verified logbook."
    twice = await put([line(0, **a1), line(0, **a1)])
    assert twice.status_code == 422 and "listed more than once" in twice.json()["detail"]
    unknown = await put([line(0, link_type="activity", activity_code="Z9")])
    assert unknown.status_code == 422 and '"Z9" is not one of its codes' in unknown.json()["detail"]
    negative = await put([line(0, link_type="activity", activity_code="A1", quantity=-1)])
    assert negative.status_code == 422  # the quantity done is 0 or more
    typed_percent = await put([line(0, link_type="activity", activity_code="A1", percent=10)])
    assert typed_percent.status_code == 422  # a percent is not typed in
    assert (await put([])).status_code == 422
    for username in ("ana", "pedro"):  # only the project's site engineer approves matches
        assert (await put([line(0, **a1)], people["headers"][username])).status_code == 403, username


async def test_an_unverified_logbook_cannot_be_linked_in_a_batch(client, people, project_id, model) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 digging"], verify=False))["id"]
    response = await client.put(batch_url(project_id, logbook), headers=people["headers"]["juan"], json={"links": [line(0, link_type="activity", activity_code="A1")]})
    assert response.status_code == 409
