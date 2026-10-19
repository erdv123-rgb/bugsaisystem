"""PERT-CPM activities typed in by a manager: validation, CPM dates, permissions, atomic saves,
the untouched original file, and use in the AI recommendation context.

maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending.
"""

import hashlib
from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from conftest import login
from rag_backend.database.models import DocumentMetadata, Project, ProjectActivity, ProjectMember
from rag_backend.database.repositories import UserRepository
from rag_backend.services.auth_service import hash_password
from rag_backend.services.pert_cpm import ScheduleError, ScheduleInput, compute_cpm, critical_path, planned_dates
from rag_backend.services.recommendation_service import LlmRecommendation, check_recommendation

from test_pert_cpm_submission import DETAILS, PDF, storage, submit  # noqa: F401
from test_project_members import create_project, people  # noqa: F401
from test_project_recommendations import answer, model, url as recommendations_url, weather  # noqa: F401

ACTIVITIES = [
    {"code": "A", "item_no": "1.1", "work_group": "Part A - Earthworks", "description": "Site clearing and excavation",
     "duration_days": 10, "unit": "cu.m", "quantity": 100, "unit_cost": 50, "work_setting": "outdoor"},
    {"code": "B", "description": "Footing and column concrete", "duration_days": 5, "predecessors": ["A"], "amount": 20000, "work_setting": "outdoor"},
    {"code": "C", "description": "Electrical rough-in", "duration_days": 3, "predecessors": ["A"], "work_setting": "indoor"},
    {"code": "D", "description": "Structural works complete (milestone)", "duration_days": 0, "predecessors": ["B", "C"]},
]


def activities_url(project: str) -> str:
    return f"/api/v1/projects/{project}/activities"


async def manager_project(client, people, code="PRJ-ACT-1", **details) -> str:  # noqa: F811
    """A project ana (manager) created with its PERT-CPM file as the baseline (no members yet)."""
    response = await submit(client, people["headers"]["ana"], details={**DETAILS, "project_code": code, **details})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def save(client, headers, project: str, activities=ACTIVITIES):
    return await client.put(activities_url(project), json={"activities": activities}, headers=headers)


async def saved_rows(session_factory, project: str) -> list[tuple]:
    async with session_factory() as session:
        result = await session.execute(
            select(ProjectActivity.code, ProjectActivity.description).order_by(ProjectActivity.sort_order)
        )
        return [tuple(row) for row in result.all()]


async def other_records(session_factory) -> tuple[int, int, int]:
    async with session_factory() as session:
        count = lambda model: session.execute(select(func.count()).select_from(model))  # noqa: E731
        return tuple([(await count(model)).scalar_one() for model in (Project, ProjectMember, DocumentMetadata)])


async def assign(client, people, project: str, username: str) -> None:  # noqa: F811
    response = await client.post(f"/api/v1/projects/{project}/members", json={"user_id": people["ids"][username]}, headers=people["headers"]["maria"])
    assert response.status_code == 201, response.text


# --- Saving -----------------------------------------------------------------------------------------


async def test_the_manager_saves_activities_and_the_backend_computes_the_schedule(client, people, storage) -> None:  # noqa: F811
    project = await manager_project(client, people)
    response = await save(client, people["headers"]["ana"], project)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "manual"
    assert body["entered_by"] == "ana"
    assert body["has_pert_cpm_file"] is True
    assert body["saved_at"]
    rows = {row["code"]: row for row in body["activities"]}
    assert [row["code"] for row in body["activities"]] == ["A", "B", "C", "D"]  # as entered
    # Project start 2026-01-05: A days 0-9, B and C after A, D when both have finished.
    assert (rows["A"]["planned_start"], rows["A"]["planned_finish"]) == ("2026-01-05", "2026-01-14")
    assert (rows["B"]["planned_start"], rows["B"]["planned_finish"]) == ("2026-01-15", "2026-01-19")
    assert (rows["C"]["planned_start"], rows["C"]["planned_finish"], rows["C"]["total_float"]) == ("2026-01-15", "2026-01-17", 2)
    assert (rows["D"]["planned_start"], rows["D"]["planned_finish"]) == ("2026-01-19", "2026-01-19")
    assert [code for code, row in rows.items() if row["is_critical"]] == ["A", "B", "D"]
    assert rows["A"]["amount"] == 5000  # 100 cu.m x 50
    assert rows["B"]["amount"] == 20000  # lump sum
    assert rows["C"]["amount"] is None
    assert rows["C"]["work_setting"] == "indoor" and rows["D"]["work_setting"] is None
    assert body["summary"] == {
        "activity_count": 4, "project_duration_days": 15, "planned_start": "2026-01-05", "planned_finish": "2026-01-19",
        "project_end_date": "2026-12-20", "exceeds_end_date": False, "days_beyond_end": 0,
        "critical_path": ["A", "B", "D"], "total_amount": 25000, "activities_with_cost": 2,
    }


async def test_saving_again_replaces_the_whole_list(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    assert (await save(client, people["headers"]["ana"], project)).status_code == 200
    replacement = [{"code": "X1", "description": "Roofing", "duration_days": 7}]
    response = await save(client, people["headers"]["ana"], project, replacement)
    assert response.status_code == 200
    assert [row["code"] for row in response.json()["activities"]] == ["X1"]
    assert await saved_rows(session_factory, project) == [("X1", "Roofing")]


async def test_schedule_past_the_end_date_is_saved_with_a_warning(client, people, storage) -> None:  # noqa: F811
    project = await manager_project(client, people)
    response = await save(client, people["headers"]["ana"], project, [{"code": "A", "description": "Whole building", "duration_days": 400}])
    assert response.status_code == 200
    summary = response.json()["summary"]
    # 2026-01-05 + 399 days = 2027-02-08, which is 50 days after the 2026-12-20 end date.
    assert (summary["planned_finish"], summary["exceeds_end_date"], summary["days_beyond_end"]) == ("2027-02-08", True, 50)


@pytest.mark.parametrize(
    ("activities", "message"),
    [
        ([{"code": "A", "description": "x", "duration_days": 1}, {"code": "A", "description": "y", "duration_days": 1}], "Activity code A is used more than once"),
        ([{"code": "A", "description": "x", "duration_days": 1, "predecessors": ["Z"]}], 'depends on an unknown activity "Z"'),
        ([{"code": "A", "description": "x", "duration_days": 1, "predecessors": ["B"]}, {"code": "B", "description": "y", "duration_days": 1, "predecessors": ["A"]}], "The dependencies form a loop (A, B)"),
        ([{"code": "A", "description": "x", "duration_days": 1, "predecessors": ["A"]}], "cannot depend on itself"),
    ],
    ids=["duplicate-code", "unknown-predecessor", "loop", "self-dependency"],
)
async def test_unschedulable_lists_are_rejected_and_nothing_changes(client, people, storage, session_factory, activities, message) -> None:  # noqa: F811
    project = await manager_project(client, people)
    assert (await save(client, people["headers"]["ana"], project)).status_code == 200
    response = await save(client, people["headers"]["ana"], project, activities)
    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert [code for code, _ in await saved_rows(session_factory, project)] == ["A", "B", "C", "D"]


@pytest.mark.parametrize(
    "activities",
    [
        [],
        [{"code": "A", "description": "x", "duration_days": -1}],
        [{"code": "A", "description": "x", "duration_days": 1.5}],
        [{"code": "A", "description": "", "duration_days": 1}],
        [{"code": "A B", "description": "x", "duration_days": 1}],
        [{"code": "A", "description": "x", "duration_days": 1, "amount": -5}],
        [{"code": "A", "description": "x", "duration_days": 1, "quantity": 10, "unit_cost": 5, "amount": 60}],
        [{"code": "A", "description": "x", "duration_days": 1, "work_setting": "underground"}],
        [{"code": "A", "description": "x", "duration_days": 1, "progress": 50}],
        [{"code": "A", "description": "x", "duration_days": 1, "planned_start": "2026-01-01"}],
    ],
    ids=["empty", "negative-duration", "fractional-duration", "no-description", "bad-code", "negative-cost",
         "amount-mismatch", "unknown-setting", "progress-field", "typed-planned-date"],
)
async def test_invalid_activities_are_rejected(client, people, storage, session_factory, activities) -> None:  # noqa: F811
    project = await manager_project(client, people)
    response = await save(client, people["headers"]["ana"], project, activities)
    assert response.status_code == 422
    assert await saved_rows(session_factory, project) == []


async def test_a_failed_save_keeps_the_previous_list(client, people, storage, session_factory, monkeypatch) -> None:  # noqa: F811
    project = await manager_project(client, people)
    assert (await save(client, people["headers"]["ana"], project)).status_code == 200

    async def failing_commit(self):
        raise RuntimeError("database connection lost")

    monkeypatch.setattr(AsyncSession, "commit", failing_commit)
    response = await save(client, people["headers"]["ana"], project, [{"code": "X1", "description": "Roofing", "duration_days": 7}])
    monkeypatch.undo()
    assert response.status_code == 500  # the app's error handler; no internal details are returned
    # The old rows were deleted inside the transaction, which was rolled back as a whole.
    assert [code for code, _ in await saved_rows(session_factory, project)] == ["A", "B", "C", "D"]


async def test_an_uploaded_pert_cpm_file_is_required_first(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await create_project(client, people["headers"]["maria"], "PRJ-NOFILE")  # admin-created, no file
    response = await save(client, people["headers"]["ana"], project)
    assert response.status_code == 409
    assert response.json()["detail"] == "Upload the original PERT-CPM file for this project before entering its activities."
    assert await saved_rows(session_factory, project) == []
    assert (await client.get(activities_url(project), headers=people["headers"]["ana"])).json()["has_pert_cpm_file"] is False


async def test_the_original_file_and_other_records_are_untouched(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    files_before = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in storage.root.rglob("*") if path.is_file()}
    records_before = await other_records(session_factory)
    detail_before = (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["ana"])).json()

    assert (await save(client, people["headers"]["ana"], project)).status_code == 200
    assert (await save(client, people["headers"]["ana"], project, ACTIVITIES[:2])).status_code == 200

    files_after = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in storage.root.rglob("*") if path.is_file()}
    assert files_after == files_before
    assert await other_records(session_factory) == records_before
    assert (await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["ana"])).json() == detail_before
    original = await client.get(f"/api/v1/projects/{project}/pert-cpm/file", headers=people["headers"]["ana"])
    assert original.content == PDF  # byte for byte


# --- Who may see and edit ----------------------------------------------------------------------------


async def test_only_managers_edit_and_project_users_view(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    assert (await save(client, people["headers"]["ana"], project)).status_code == 200
    await assign(client, people, project, "juan")
    await assign(client, people, project, "pedro")

    # Admins, the project's site engineer and its contractor view the activities but cannot edit them.
    for username in ("maria", "juan", "pedro"):
        assert (await save(client, people["headers"][username], project, ACTIVITIES[:1])).status_code == 403, username
        viewed = await client.get(activities_url(project), headers=people["headers"][username])
        assert viewed.status_code == 200 and len(viewed.json()["activities"]) == 4, username
    # Not a member: the same answer as a project that does not exist.
    assert (await client.get(activities_url(project), headers=people["headers"]["rosa"])).status_code == 404
    async with session_factory() as session:
        await UserRepository(session).create_user("lea", hash_password("lea-password-123"), role="contractor")
    lea = await login(client, "lea", "lea-password-123")
    assert (await save(client, lea, project, ACTIVITIES[:1])).status_code == 403  # the role check comes first
    assert (await client.get(activities_url(project), headers=lea)).status_code == 404
    assert (await save(client, people["headers"]["nobody"], project)).status_code == 403
    assert (await client.get(activities_url(project), headers=people["headers"]["nobody"])).status_code == 403
    assert (await client.get(activities_url(project))).status_code == 401
    assert [code for code, _ in await saved_rows(session_factory, project)] == ["A", "B", "C", "D"]


# --- Use in the AI recommendations ------------------------------------------------------------------------

AUTUMN = [  # project start 2026-01-05; "today" in the mocked forecast is 2026-10-10
    {"code": "A", "description": "Structural frame", "duration_days": 270, "work_setting": "outdoor", "amount": 1250000},
    {"code": "B", "description": "Roof sheeting", "duration_days": 30, "predecessors": ["A"], "work_setting": "outdoor"},
    {"code": "C", "description": "Interior plastering", "duration_days": 20, "predecessors": ["A"]},
]


async def test_saved_activities_enter_the_recommendation_context(client, people, storage, weather, model) -> None:  # noqa: F811
    project = await manager_project(client, people, latitude="17.6132", longitude="121.7270")
    await assign(client, people, project, "juan")
    before = (await client.post(recommendations_url(project), headers=people["headers"]["juan"])).json()
    assert "pert_cpm_activities" in [item["key"] for item in before["missing_data"]]

    assert (await save(client, people["headers"]["ana"], project, AUTUMN)).status_code == 200
    body = (await client.post(recommendations_url(project), headers=people["headers"]["juan"])).json()
    facts = {fact["id"]: fact for fact in body["facts"]}
    assert ["A0", "A1", "A2"] == [fact_id for fact_id in facts if fact_id.startswith("A")]
    summary = facts["A0"]["text"]
    assert "3 PERT-CPM activities were typed in from the contractor's PERT-CPM (by ana" in summary
    assert "they were not extracted from the uploaded file" in summary
    assert "2 activities are planned within the 14 days from 2026-10-10 (2 listed as separate facts)" in summary
    assert "1 activities were planned to finish before 2026-10-10 (A); their actual status is unknown because no progress records exist" in summary
    assert "Planned cost entered for 1 of 3 activities, total 1,250,000.00." in summary
    assert facts["A1"]["text"] == (
        "Activity B: Roof sheeting; duration 30 days; planned 2026-10-02 to 2026-10-31; predecessors: A; "
        "on the critical path (no float); work setting: outdoor. Planned schedule typed in from the PERT-CPM, not a record of actual progress."
    )
    assert "work setting: not specified" in facts["A2"]["text"]
    assert "The file itself is not read; the activity data comes only from the entries typed in from it." in facts["B1"]["text"]
    missing = [item["key"] for item in body["missing_data"]]
    assert missing == ["daily_logbook", "accomplishment", "actual_costs"]  # progress and the logbook stay missing
    system = model.calls[-1][0].content
    assert "never say that an activity is delayed, late, behind, on track or completed unless a fact states it" in system


async def test_schedule_overrun_is_a_fact_for_the_ai(client, people, storage, weather, model) -> None:  # noqa: F811
    project = await manager_project(client, people, latitude="17.6132", longitude="121.7270")
    assert (await save(client, people["headers"]["ana"], project, [{"code": "A", "description": "Whole building", "duration_days": 400}])).status_code == 200
    body = (await client.post(recommendations_url(project), headers=people["headers"]["maria"])).json()
    summary = next(fact["text"] for fact in body["facts"] if fact["id"] == "A0")
    assert "The CPM schedule finishes 50 days after the project end date 2026-12-20." in summary
    assert [item["key"] for item in body["missing_data"]] == ["daily_logbook", "accomplishment", "costs"]


async def test_ai_cannot_invent_progress_for_an_activity(client, people, storage, weather, model) -> None:  # noqa: F811
    model.answer = answer(
        dict(title="Cover roof work before the 2026-10-10 rain", recommendation="Activity B (Roof sheeting, planned 2026-10-02 to 2026-10-31) is outdoor work; rain of 25.4 mm is forecast for 2026-10-10, so consider covers.", category="weather", priority="high", basis=["A1", "W1"]),
        dict(title="Roof sheeting is behind", recommendation="Activity B is only 35% complete; review the crew.", category="schedule", priority="high", basis=["A1"]),
    )
    project = await manager_project(client, people, latitude="17.6132", longitude="121.7270")
    assert (await save(client, people["headers"]["ana"], project, AUTUMN)).status_code == 200
    body = (await client.post(recommendations_url(project), headers=people["headers"]["maria"])).json()
    assert [item["title"] for item in body["recommendations"]] == ["Cover roof work before the 2026-10-10 rain"]
    assert body["withheld"] == 1  # "35% complete" is not in any fact


# --- CPM ------------------------------------------------------------------------------------------------------


def test_cpm_matches_the_official_form_calculation() -> None:
    # The same network is checked against computeCpm in tests/frontend/project-activities.test.mjs.
    result = compute_cpm([
        ScheduleInput("A", 10, ()), ScheduleInput("B", 5, ("A",)), ScheduleInput("C", 3, ("A",)), ScheduleInput("D", 0, ("B", "C")),
    ])
    assert result.project_duration == 15
    assert {code: (t.es, t.ef, t.ls, t.lf, t.total_float) for code, t in result.timings.items()} == {
        "A": (0, 10, 0, 10, 0), "B": (10, 15, 10, 15, 0), "C": (10, 13, 12, 15, 2), "D": (15, 15, 15, 15, 0),
    }
    assert critical_path(result) == ["A", "B", "D"]


def test_milestone_dates() -> None:
    start = date(2026, 1, 5)
    result = compute_cpm([ScheduleInput("M0", 0, ()), ScheduleInput("A", 3, ("M0",)), ScheduleInput("M1", 0, ("A",))])
    assert planned_dates(start, result.timings["M0"]) == (date(2026, 1, 5), date(2026, 1, 5))
    assert planned_dates(start, result.timings["A"]) == (date(2026, 1, 5), date(2026, 1, 7))
    assert planned_dates(start, result.timings["M1"]) == (date(2026, 1, 7), date(2026, 1, 7))


@pytest.mark.parametrize(
    "activities",
    [
        [ScheduleInput("A", 1, ()), ScheduleInput("A", 2, ())],
        [ScheduleInput("A", 1, ("B",))],
        [ScheduleInput("A", 1, ("C",)), ScheduleInput("B", 1, ("A",)), ScheduleInput("C", 1, ("B",))],
        [ScheduleInput("A", -1, ())],
    ],
)
def test_cpm_rejects_unschedulable_networks(activities) -> None:
    with pytest.raises(ScheduleError):
        compute_cpm(activities)


def test_grounding_check_accepts_activity_values() -> None:
    from test_project_recommendations import grounded_context

    context = grounded_context()
    from rag_backend.services.project_context import Fact

    context.facts.append(Fact("A1", "activities", "Activity B (typed in)", "Activity B: Roof sheeting; duration 30 days; planned 2026-10-02 to 2026-10-31."))
    ok = LlmRecommendation(title="Roof sheeting runs to 2026-10-31", recommendation="Activity B lasts 30 days.", category="schedule", priority="low", basis=["A1"])
    assert check_recommendation(ok, context) is None
    invented = LlmRecommendation(title="Roof sheeting is 60% done", recommendation="Review it.", category="schedule", priority="low", basis=["A1"])
    assert "uses the value 60" in check_recommendation(invented, context)
