"""The Weekly Accomplishment Report (Stage 6): the week and WAR No., the values built by code from
the records the retriever selects with exact filters (no embedding or rerank call), the stale
records check, the saved history, the temporary BOQ and the roles.

The API tests use the project of test_project_records (PRJ-LOG, starting Monday 2026-01-05): the
01-10 logbook is verified with its line 0 approved as A1; the 01-12 logbook is verified with no
approved line; the 01-13 logbook is not verified. Every sample logbook has the concern
"Afternoon rain." under Issues/ Risk.
"""

import uuid
from datetime import date

import pytest
from conftest import audit_log
from langchain_core.documents import Document
from sqlalchemy import select, update

from rag_backend.database.models import User, WeeklyReport
from rag_backend.services.boq import BoqItem, project_cost
from rag_backend.services.project_retriever import RecordScope
from rag_backend.services.roles import WEEKLY_REPORT_EDITOR_ROLES, WEEKLY_REPORT_VIEWER_ROLES
from rag_backend.services.weekly_reports import (
    BEFORE_START,
    NO_VERIFIED_LOGBOOK,
    NOT_A_MONDAY,
    RECORDS_NOT_READY,
    ReportProject,
    build_weekly_report,
    records_problem,
    report_weeks,
    war_no,
    week_start,
)

from test_daily_logbooks import model, project_id, storage  # noqa: F401
from test_project_members import people  # noqa: F401
from test_project_records import embedder, records_setup, retriever_for, scope_of, store  # noqa: F401
from test_progress_api import ACTIVITIES, save_activities

WEEK_1 = "2026-01-05"
WEEK_2 = "2026-01-12"


def reports_url(project: str, *parts: str) -> str:
    return "/".join([f"/api/v1/projects/{project}/weekly-reports", *parts])


# --- The week and the WAR No. ---------------------------------------------------------------------


def test_the_week_is_monday_to_sunday_and_week_1_contains_the_start_date() -> None:
    start = date(2026, 3, 28)  # 25PlU02 starts on a Saturday
    assert week_start(date(2026, 3, 29)) == date(2026, 3, 23) and week_start(date(2026, 3, 30)) == date(2026, 3, 30)
    assert war_no(start, date(2026, 3, 23)) == 1
    assert war_no(start, date(2026, 3, 30)) == 2
    assert war_no(start, date(2026, 3, 16)) == 0  # before the project's first week
    # Weeks with verified logbooks, latest first, with their logbook days; none before week 1.
    dates = [date(2026, 3, 20), date(2026, 3, 28), date(2026, 3, 30), date(2026, 3, 31), date(2026, 4, 1)]
    assert report_weeks(start, dates) == [(date(2026, 3, 30), 3), (date(2026, 3, 23), 1)]


# --- The values (built by code from the records) ------------------------------------------------


def record(record_type: str, day: str, source: str, **metadata) -> Document:
    return Document(page_content="", metadata={"record_type": record_type, "date": day, "day": date.fromisoformat(day).toordinal(), "source_id": source, **metadata})


def activity(code: str, start: str, finish: str, description: str, sort: int) -> Document:
    return record("activity", start, f"a-{code}", activity_code=code, description=description, finish_day=date.fromisoformat(finish).toordinal(), sort=sort)


PROJECT = ReportProject(
    code="PRJ-1", title="Dormitory", location="Butuan City", start_date=date(2026, 3, 28), completion_date=date(2027, 1, 21),
    status="ongoing", project_cost=1234.5, cost_source="PERT-CPM item table (temporary BOQ)", contractor="Daniel Olofernes",
)
SCHEDULE = {"1027": ("Cement plaster finish", 2), "900": ("Formworks", 1), "800": ("Clearing and grubbing", 0)}


def week_documents() -> list[Document]:
    return [
        record("logbook", "2026-03-30", "L1"), record("logbook", "2026-03-31", "L2"), record("logbook", "2026-04-01", "L3"),
        # 1027 on 3 days (twice on 03-30), 900 on 1 day, a code no longer in the schedule on 1 day.
        record("line_match", "2026-03-30", "M1", activity_code="1027"), record("line_match", "2026-03-30", "M2", activity_code="1027"),
        record("line_match", "2026-03-31", "M3", activity_code="1027"), record("line_match", "2026-04-01", "M4", activity_code="1027"),
        record("line_match", "2026-03-31", "M5", activity_code="900"), record("line_match", "2026-04-01", "M6", activity_code="OLD-1"),
        record("logbook_concerns", "2026-03-30", "L1", rows=[["Issues/ Risk:", "Afternoon rain."], ["Comments:", "Not on the weekly form."]]),
        record("logbook_concerns", "2026-03-31", "L2", rows=[["Issues/ Risk:", "Late CHB delivery."], ["Issues/ Risk:", " afternoon  RAIN. "]]),
        record("logbook_concerns", "2026-04-01", "L3", rows=[["Issues/ Risk:", "afternoon rain."], ["Mitigation/ Contingency:", "Work overtime."]]),
        # Next week is 04-06..04-12: 800 overlaps it (from before), 900 starts in it, 1027 ends before it.
        activity("800", "2026-03-28", "2026-04-08", "Clearing and grubbing", 0),
        activity("900", "2026-04-12", "2026-04-30", "Formworks", 1),
        activity("1027", "2026-03-28", "2026-04-05", "Cement plaster finish", 2),
    ]


def test_the_report_values_are_counted_from_the_records() -> None:
    content = build_weekly_report(PROJECT, date(2026, 3, 30), week_documents(), activities=SCHEDULE)
    assert (content["war_no"], content["period_from"], content["period_to"], content["logbook_days"]) == (2, "2026-03-30", "2026-04-05", 3)
    assert content["project"] == {
        "project_id": "PRJ-1", "title": "Dormitory", "location": "Butuan City", "project_cost": 1234.5,
        "project_cost_source": "PERT-CPM item table (temporary BOQ)", "contractor": "Daniel Olofernes", "contract_id": "",
        "start_date": "2026-03-28", "completion_date": "2027-01-21", "status": "ongoing",
    }
    # Grouped by activity, "description (code)", ordered by logbook DAYS (two lines on one day are
    # one day), most frequent first, then the schedule's order.
    assert [item["text"] for item in content["accomplishments"]] == ["Cement plaster finish (1027)", "Formworks (900)", "Activity OLD-1"]
    assert [item["days"] for item in content["accomplishments"]] == [3, 1, 1]
    # Exact repeats merged (spaces and letter case ignored), most frequent first; "Comments" is not on the form.
    assert content["concerns"] == {
        "Issues/ Risk:": [{"text": "Afternoon rain. (on 3 days)", "days": 3}, {"text": "Late CHB delivery.", "days": 1}],
        "Personnel/ Equipment Constraints:": [],
        "Mitigation/ Contingency:": [{"text": "Work overtime.", "days": 1}],
    }
    assert [item["text"] for item in content["look_ahead"]] == [
        "Clearing and grubbing (800): planned Mar 28, 2026 to Apr 8, 2026",
        "Formworks (900): planned Apr 12, 2026 to Apr 30, 2026",
    ]
    assert content["sources"] == ["L1", "L2", "L3", "M1", "M2", "M3", "M4", "M5", "M6"]


def test_a_week_without_concerns_leaves_the_section_empty() -> None:
    documents = [d for d in week_documents() if d.metadata["record_type"] != "logbook_concerns"]
    content = build_weekly_report(PROJECT, date(2026, 3, 30), documents, activities=SCHEDULE)
    assert content["concerns"] == {"Issues/ Risk:": [], "Personnel/ Equipment Constraints:": [], "Mitigation/ Contingency:": []}


def test_records_that_differ_from_the_database_are_not_used() -> None:
    documents = week_documents()
    ids = {"logbook_ids": {"L1", "L2", "L3"}, "concern_logbook_ids": {"L1", "L2", "L3"}, "link_ids": {f"M{n}" for n in range(1, 7)}}
    assert records_problem(documents, **ids) is None
    assert records_problem(documents, **{**ids, "logbook_ids": {"L1", "L2", "L3", "L4"}}) == RECORDS_NOT_READY  # a logbook not indexed yet
    assert records_problem(documents, **{**ids, "link_ids": {"M1"}}) == RECORDS_NOT_READY  # a removed line still indexed


def test_the_project_cost_is_the_sum_of_the_boq_amounts() -> None:
    items = [BoqItem("1", "A", "lot", 1, 100.25, 100.25, "A1"), BoqItem("2", "B", None, None, None, None, "B2"), BoqItem("3", "C", "m", 2, 50, 100.5, "C3")]
    assert project_cost(items) == 200.75
    assert project_cost([]) == 0


# --- The retriever (exact filters) -------------------------------------------------------------------


async def test_the_retriever_selects_the_weeks_records_by_exact_filters(client, people, project_id, model, embedder, store, session_factory) -> None:  # noqa: F811
    await records_setup(client, people, project_id, model)
    manager = retriever_for(store, embedder, await scope_of(session_factory, "ana"))
    queries = len(embedder.queries)
    documents = await manager.for_weekly_report(project_id, date(2026, 1, 5))
    week = sorted((d.metadata["record_type"], d.metadata["date"]) for d in documents if d.metadata["record_type"] != "activity")
    assert week == [("line_match", "2026-01-10"), ("logbook", "2026-01-10"), ("logbook_concerns", "2026-01-10")]
    # A1 (01-05..01-14) and B2 (from 01-15) overlap the next week (01-12..01-18).
    assert [d.metadata["activity_code"] for d in documents if d.metadata["record_type"] == "activity"] == ["A1", "B2"]
    assert len(embedder.queries) == queries and not manager.rerank_service.calls  # no embedding, no rerank
    # The second week: the 01-12 logbook only (its lines are not approved; 01-13 is not verified).
    second = await manager.for_weekly_report(project_id, date(2026, 1, 12))
    assert sorted(d.metadata["record_type"] for d in second if d.metadata["date"] >= "2026-01-12" and d.metadata["record_type"] != "activity") == [
        "logbook", "logbook_concerns",
    ]
    # Outside the scope: nothing.
    assert await retriever_for(store, embedder, RecordScope.nothing()).for_weekly_report(project_id, date(2026, 1, 5)) == []


# --- The API ---------------------------------------------------------------------------------------


@pytest.fixture
async def reported(client, people, project_id, model, embedder, store, session_factory):  # noqa: F811
    """records_setup, with amounts in the schedule and a full name for pedro (the contractor)."""
    await records_setup(client, people, project_id, model)
    await save_activities(client, people, project_id, [{**ACTIVITIES[0], "unit_cost": 250}, {**ACTIVITIES[1], "amount": 4000.5}])
    async with session_factory() as session:
        await session.execute(update(User).where(User.username == "pedro").values(name="Pedro Penduko"))
        await session.commit()
    return project_id


async def test_the_manager_generates_and_each_generation_is_saved(client, people, reported, embedder, session_factory) -> None:
    ana = people["headers"]["ana"]
    weeks = await client.get(reports_url(reported, "weeks"), headers=ana)
    assert weeks.status_code == 200
    assert weeks.json() == [
        {"week_start": WEEK_2, "week_end": "2026-01-18", "war_no": 2, "logbook_days": 1},
        {"week_start": WEEK_1, "week_end": "2026-01-11", "war_no": 1, "logbook_days": 1},
    ]
    queries = len(embedder.queries)
    first = await client.post(reports_url(reported), headers=ana, json={"week_start": WEEK_1})
    assert first.status_code == 201, first.text
    report = first.json()
    assert (report["war_no"], report["week_start"], report["week_end"], report["created_by"]) == (1, WEEK_1, "2026-01-11", "ana")
    content = report["content"]
    assert content["project"]["project_id"] == "PRJ-LOG" and content["project"]["contractor"] == "Pedro Penduko"
    assert content["project"]["project_cost"] == 12500 + 4000.5  # 50 cu.m. x 250, plus the lump sum
    assert content["project"]["contract_id"] == ""
    assert [item["text"] for item in content["accomplishments"]] == ["Excavation for footings (A1)"]
    assert content["concerns"]["Issues/ Risk:"] == [{"text": "Afternoon rain.", "days": 1}]
    assert [item["activity_code"] for item in content["look_ahead"]] == ["A1", "B2"]
    assert len(embedder.queries) == queries  # no AI and no embedding search
    # Generating the week again adds a report (history); the list is latest week first, latest generation first.
    again = (await client.post(reports_url(reported), headers=ana, json={"week_start": WEEK_1})).json()
    second_week = (await client.post(reports_url(reported), headers=ana, json={"week_start": WEEK_2})).json()
    assert second_week["content"]["accomplishments"] == [] and second_week["war_no"] == 2
    listed = (await client.get(reports_url(reported), headers=ana)).json()
    assert [item["id"] for item in listed] == [second_week["id"], again["id"], report["id"]]
    assert "content" not in listed[0]
    shown = await client.get(reports_url(reported, report["id"]), headers=ana)
    assert shown.status_code == 200 and shown.json()["content"] == content
    async with session_factory() as session:
        assert len((await session.execute(select(WeeklyReport))).scalars().all()) == 3


async def test_site_engineer_and_contractor_members_only_view_and_the_admin_has_no_access(client, people, reported) -> None:
    headers = people["headers"]
    assert set(WEEKLY_REPORT_EDITOR_ROLES) == {"manager"} and set(WEEKLY_REPORT_VIEWER_ROLES) == {"manager", "site_engineer", "contractor"}
    report = (await client.post(reports_url(reported), headers=headers["ana"], json={"week_start": WEEK_1})).json()
    for member in ("juan", "pedro"):
        assert (await client.get(reports_url(reported), headers=headers[member])).status_code == 200
        shown = await client.get(reports_url(reported, report["id"]), headers=headers[member])
        assert shown.status_code == 200 and shown.json()["content"] == report["content"]
        assert (await client.post(reports_url(reported), headers=headers[member], json={"week_start": WEEK_1})).status_code == 403
        assert (await client.get(reports_url(reported, "weeks"), headers=headers[member])).status_code == 403
    assert (await client.get(reports_url(reported), headers=headers["rosa"])).status_code == 404  # not a member
    assert (await client.get(reports_url(reported, report["id"]), headers=headers["rosa"])).status_code == 404
    for refused in ("maria", "nobody"):  # admin, pending
        assert (await client.get(reports_url(reported), headers=headers[refused])).status_code == 403
        assert (await client.get(reports_url(reported, report["id"]), headers=headers[refused])).status_code == 403
    missing = "00000000-0000-4000-8000-000000000000"
    assert (await client.get(reports_url(reported, missing), headers=headers["ana"])).status_code == 404


async def test_only_the_manager_deletes_a_saved_report(client, people, reported, session_factory) -> None:
    headers = people["headers"]
    ana = headers["ana"]
    first = (await client.post(reports_url(reported), headers=ana, json={"week_start": WEEK_1})).json()
    again = (await client.post(reports_url(reported), headers=ana, json={"week_start": WEEK_1})).json()
    for refused in ("juan", "pedro", "maria", "nobody"):  # site engineer, contractor, admin, pending
        assert (await client.delete(reports_url(reported, first["id"]), headers=headers[refused])).status_code == 403, refused
    deleted = await client.delete(reports_url(reported, first["id"]), headers=ana)  # any generation, not only the latest
    assert (deleted.status_code, deleted.json()) == (200, {"deleted": first["id"]})
    assert (await client.get(reports_url(reported, first["id"]), headers=ana)).status_code == 404
    assert [item["id"] for item in (await client.get(reports_url(reported), headers=ana)).json()] == [again["id"]]
    assert (await client.delete(reports_url(reported, first["id"]), headers=ana)).status_code == 404
    async with session_factory() as session:
        assert [r.id for r in (await session.execute(select(WeeklyReport))).scalars().all()] == [uuid.UUID(again["id"])]
    recorded = await audit_log(session_factory, "weekly_report_generated", "weekly_report_deleted")
    assert [(action, actor, target) for action, actor, target, _ in recorded] == [
        ("weekly_report_generated", "ana", first["id"]), ("weekly_report_generated", "ana", again["id"]), ("weekly_report_deleted", "ana", first["id"]),
    ]
    assert recorded[2][3] == {"project_code": recorded[0][3]["project_code"], "war_no": first["war_no"]}


async def test_weeks_that_cannot_be_reported_are_refused(client, people, reported, store) -> None:
    ana = people["headers"]["ana"]

    async def generate(week: str):
        return await client.post(reports_url(reported), headers=ana, json={"week_start": week})

    assert (response := await generate("2026-01-06")).status_code == 422 and response.json()["detail"] == NOT_A_MONDAY
    assert (response := await generate("2025-12-29")).status_code == 422 and response.json()["detail"] == BEFORE_START
    assert (response := await generate("2026-01-19")).status_code == 422 and response.json()["detail"] == NO_VERIFIED_LOGBOOK
    # The week's approved line is missing from the project records (a sync not finished): nothing is saved.
    (match,) = [point for point in store.scroll(None) if point.payload["record_type"] == "line_match"]
    store.delete([str(match.id)])
    assert (response := await generate(WEEK_1)).status_code == 409 and response.json()["detail"] == RECORDS_NOT_READY
    assert (await client.get(reports_url(reported), headers=ana)).json() == []
