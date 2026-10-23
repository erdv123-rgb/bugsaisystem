"""PERT-CPM activities, saved only from an imported PERT-CPM file: the saved schedule, typed
activities refused, the previewed file required, permissions, atomic saves, the untouched
original file, progress on imported dates, and use in the AI recommendation context.

maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending.
"""

import hashlib
import uuid
from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from conftest import login
from rag_backend.database.models import DocumentMetadata, Project, ProjectActivity, ProjectMember
from rag_backend.database.repositories import ProjectActivityRepository, UserRepository
from rag_backend.services.auth_service import hash_password
from rag_backend.services.pert_cpm import ScheduleError, ScheduleInput, compute_cpm, critical_path, planned_dates
from rag_backend.services.progress import PlannedActivity, planned_percent
from rag_backend.services.recommendation_service import LlmRecommendation, check_recommendation

from schedule_files import activities_url, import_url, save_schedule, schedule_csv
from test_pert_cpm_submission import DETAILS, PDF, storage, submit  # noqa: F401
from test_project_members import create_project, people  # noqa: F401
from test_project_recommendations import answer, model, url as recommendations_url, weather  # noqa: F401
from test_schedule_build import bar_chart_workbook

ACTIVITIES = [
    {"code": "A", "description": "Site clearing and excavation", "duration_days": 10, "unit": "cu.m", "quantity": 100,
     "unit_cost": 50, "work_setting": "outdoor"},
    {"code": "B", "description": "Footing and column concrete", "duration_days": 5, "predecessors": ["A"], "amount": 20000, "work_setting": "outdoor"},
    {"code": "C", "description": "Electrical rough-in", "duration_days": 3, "predecessors": ["A"], "work_setting": "indoor"},
    {"code": "D", "description": "Structural works complete (milestone)", "duration_days": 0, "predecessors": ["B", "C"]},
]


async def manager_project(client, people, code="PRJ-ACT-1", **details) -> str:  # noqa: F811
    """A project ana (manager) created with its PERT-CPM file as the baseline (no members yet)."""
    response = await submit(client, people["headers"]["ana"], details={**DETAILS, "project_code": code, **details})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def save(client, headers, project: str, activities=ACTIVITIES):
    """Import the activities as a CSV file and save the previewed schedule."""
    return await save_schedule(client, headers, project, activities)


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
    response = await client.post(f"/api/v1/projects/{project}/members", json={"user_id": people["ids"][username]}, headers=people["headers"]["ana"])
    assert response.status_code == 201, response.text


# --- Saving -----------------------------------------------------------------------------------------


async def test_the_manager_saves_an_imported_schedule_with_cpm_dates(client, people, storage) -> None:  # noqa: F811
    project = await manager_project(client, people)
    response = await save(client, people["headers"]["ana"], project)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "import_cpm"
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
    body = response.json()
    assert [row["code"] for row in body["activities"]] == ["X1"]
    # Start and Finish columns, no dependencies: float and the critical path are not available.
    assert body["source"] == "import_dates"
    assert (body["activities"][0]["total_float"], body["activities"][0]["is_critical"]) == (None, False)
    assert body["summary"]["critical_path"] is None
    assert await saved_rows(session_factory, project) == [("X1", "Roofing")]


async def test_schedule_past_the_end_date_is_saved_with_a_warning(client, people, storage) -> None:  # noqa: F811
    project = await manager_project(client, people)
    response = await save(client, people["headers"]["ana"], project, [{"code": "A", "description": "Whole building", "duration_days": 400}])
    assert response.status_code == 200
    summary = response.json()["summary"]
    # 2026-01-05 + 399 days = 2027-02-08, which is 50 days after the 2026-12-20 end date.
    assert (summary["planned_finish"], summary["exceeds_end_date"], summary["days_beyond_end"]) == ("2027-02-08", True, 50)


async def test_the_bar_chart_baseline_is_saved_with_its_dates(client, people, storage) -> None:  # noqa: F811
    response = await submit(client, people["headers"]["ana"], details={**DETAILS, "project_code": "PRJ-BARS"}, filename="pert-cpm.xlsx", content=bar_chart_workbook())
    project = response.json()["id"]
    preview = (await client.post(import_url(project), headers=people["headers"]["ana"])).json()
    saved = await client.put(activities_url(project), headers=people["headers"]["ana"], data={"import_hash": preview["import_hash"]})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["source"] == "import_bars"
    assert [(a["code"], a["planned_start"], a["planned_finish"]) for a in body["activities"]] == [
        ("1.1", "2025-03-28", "2025-04-30"), ("1.2", "2025-03-28", "2025-05-31"),
        ("2.1", "2025-05-01", "2025-06-30"), ("2.2", "2025-06-01", "2025-07-31"),
    ]
    assert [a["work_group"] for a in body["activities"]][:1] == ["I GENERAL REQUIREMENTS"]
    summary = body["summary"]
    assert (summary["planned_start"], summary["planned_finish"], summary["project_duration_days"], summary["critical_path"]) == (
        "2025-03-28", "2025-07-31", 126, None
    )


async def test_the_bar_chart_period_headers_are_saved_with_the_schedule(client, people, storage, session_factory) -> None:  # noqa: F811
    response = await submit(client, people["headers"]["ana"], details={**DETAILS, "project_code": "PRJ-PERIODS"}, filename="pert-cpm.xlsx", content=bar_chart_workbook())
    project = response.json()["id"]
    preview = (await client.post(import_url(project), headers=people["headers"]["ana"])).json()
    assert (await client.put(activities_url(project), headers=people["headers"]["ana"], data={"import_hash": preview["import_hash"]})).status_code == 200

    async def periods() -> list[tuple]:
        async with session_factory() as session:
            return [(p.label, p.start_date, p.end_date) for p in await ProjectActivityRepository(session).list_periods(uuid.UUID(project))]

    assert await periods() == [
        ("March 28 - April 30, 2025", date(2025, 3, 28), date(2025, 4, 30)),
        ("May 1 - May 31, 2025", date(2025, 5, 1), date(2025, 5, 31)),
        ("June 1 - June 30, 2025", date(2025, 6, 1), date(2025, 6, 30)),
        ("July 1 - July 31, 2025", date(2025, 7, 1), date(2025, 7, 31)),
    ]
    # A schedule without a bar chart replaces them with none (the sheet then uses calendar months).
    assert (await save(client, people["headers"]["ana"], project)).status_code == 200
    assert await periods() == []


# --- Read when the baseline is uploaded ---------------------------------------------------------------


def sheet_url(project: str) -> str:
    return f"/api/v1/projects/{project}/progress/sheet"


async def test_creating_a_project_with_an_excel_or_csv_baseline_saves_its_schedule(client, people, storage, session_factory) -> None:  # noqa: F811
    response = await submit(client, people["headers"]["ana"], details={**DETAILS, "project_code": "PRJ-AUTO-CSV"}, filename="pert-cpm.csv", content=schedule_csv(ACTIVITIES))
    assert response.status_code == 201, response.text
    assert response.json()["schedule_import"] == {"saved": True, "activities": 4, "problem": None}
    project = response.json()["id"]
    saved = (await client.get(activities_url(project), headers=people["headers"]["ana"])).json()
    assert [row["code"] for row in saved["activities"]] == ["A", "B", "C", "D"]
    assert (saved["source"], saved["entered_by"]) == ("import_cpm", "ana")
    # The same schedule as Schedule setup would save from the same file.
    assert saved["summary"]["critical_path"] == ["A", "B", "D"]
    sheet = (await client.get(sheet_url(project), headers=people["headers"]["ana"])).json()
    assert (sheet["available"], sheet["has_baseline"], sheet["schedule_problem"]) == (True, True, None)

    # The bar chart's period headers are saved with it.
    response = await submit(client, people["headers"]["ana"], details={**DETAILS, "project_code": "PRJ-AUTO-BARS"}, filename="pert-cpm.xlsx", content=bar_chart_workbook())
    assert response.json()["schedule_import"] == {"saved": True, "activities": 4, "problem": None}
    async with session_factory() as session:
        periods = await ProjectActivityRepository(session).list_periods(uuid.UUID(response.json()["id"]))
    assert [p.label for p in periods][:1] == ["March 28 - April 30, 2025"]


async def test_uploading_the_baseline_to_a_project_saves_its_schedule(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await create_project(client, people["headers"]["ana"], "PRJ-AUTO-DOC")  # created without a file
    sheet = (await client.get(sheet_url(project), headers=people["headers"]["ana"])).json()
    assert (sheet["available"], sheet["has_baseline"], sheet["schedule_problem"]) == (False, False, None)
    response = await client.post(
        f"/api/v1/projects/{project}/documents", headers=people["headers"]["ana"],
        data={"document_type": "pert_cpm"}, files={"file": ("pert-cpm.csv", schedule_csv(ACTIVITIES))},
    )
    assert response.status_code == 201, response.text
    assert response.json()["schedule_import"] == {"saved": True, "activities": 4, "problem": None}
    assert [code for code, _ in await saved_rows(session_factory, project)] == ["A", "B", "C", "D"]


@pytest.mark.parametrize(
    ("filename", "content", "problem"),
    [
        ("pert-cpm.pdf", PDF, "PDF files cannot be imported. Import the schedule from its Excel (.xlsx) or CSV version."),
        ("pert-cpm.png", b"\x89PNG\r\n\x1a\n", "Only Excel (.xlsx) and CSV files can be imported. Choose the schedule's .xlsx or .csv file."),
        ("pert-cpm.csv", schedule_csv([{"code": "A", "description": "x", "duration_days": 1, "predecessors": ["Z"]}]), "Some predecessors are not other items of the table"),
    ],
    ids=["pdf", "image", "unreadable-table"],
)
async def test_a_baseline_without_a_readable_schedule_is_still_uploaded(client, people, storage, session_factory, filename, content, problem) -> None:  # noqa: F811
    response = await submit(client, people["headers"]["ana"], details={**DETAILS, "project_code": "PRJ-AUTO-NO"}, filename=filename, content=content)
    assert response.status_code == 201, response.text  # the upload is kept
    result = response.json()["schedule_import"]
    assert (result["saved"], result["activities"]) == (False, 0)
    assert result["problem"].startswith(problem)
    project = response.json()["id"]
    assert response.json()["pert_cpm"]["filename"] == filename
    assert await saved_rows(session_factory, project) == []
    # The sheet says why (by the file's type; an Excel or CSV file is re-read on Schedule setup).
    sheet = (await client.get(sheet_url(project), headers=people["headers"]["ana"])).json()
    assert (sheet["available"], sheet["has_baseline"]) == (False, True)
    expected = problem if filename != "pert-cpm.csv" else "No schedule has been read from the baseline file yet."
    assert sheet["schedule_problem"] == expected
    # Schedule setup still imports it from a readable file.
    assert (await save(client, people["headers"]["ana"], project)).status_code == 200


async def test_a_failed_schedule_save_does_not_fail_the_upload(client, people, storage, session_factory, monkeypatch) -> None:  # noqa: F811
    async def failing_replace(self, project_id, activities, periods=None):
        raise RuntimeError("database connection lost")

    monkeypatch.setattr(ProjectActivityRepository, "replace", failing_replace)
    response = await submit(client, people["headers"]["ana"], details={**DETAILS, "project_code": "PRJ-AUTO-FAIL"}, filename="pert-cpm.csv", content=schedule_csv(ACTIVITIES))
    monkeypatch.undo()
    assert response.status_code == 201, response.text
    assert response.json()["schedule_import"] == {"saved": False, "activities": 0, "problem": "The schedule could not be saved. Import it on Schedule setup."}
    assert await saved_rows(session_factory, response.json()["id"]) == []
    assert (await client.get(f"/api/v1/projects/{response.json()['id']}", headers=people["headers"]["ana"])).status_code == 200


@pytest.mark.parametrize(
    "request_kwargs",
    [
        {"json": {"activities": ACTIVITIES}},
        {"json": {"activities": ACTIVITIES, "import_hash": "0" * 64}},
        {"json": {}},
        {"data": {"activities": "A, Excavation, 10"}},
        {"files": {"file": ("schedule.csv", schedule_csv(ACTIVITIES))}},  # a file without its previewed hash
    ],
    ids=["typed-list", "typed-list-with-hash", "empty", "form-fields", "file-without-hash"],
)
async def test_typed_activities_are_refused(client, people, storage, session_factory, request_kwargs) -> None:  # noqa: F811
    project = await manager_project(client, people)
    response = await client.put(activities_url(project), headers=people["headers"]["ana"], **request_kwargs)
    assert response.status_code == 422
    assert response.json()["detail"].startswith("Activities can only be saved from an imported PERT-CPM Excel or CSV file.")
    assert await saved_rows(session_factory, project) == []


async def test_only_the_previewed_file_is_saved(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    previewed = schedule_csv(ACTIVITIES)
    preview = (await client.post(import_url(project), headers=people["headers"]["ana"], files={"file": ("plan.csv", previewed)})).json()
    other = schedule_csv(ACTIVITIES[:2])
    response = await client.put(activities_url(project), headers=people["headers"]["ana"], data={"import_hash": preview["import_hash"]}, files={"file": ("plan.csv", other)})
    assert response.status_code == 409
    assert "not the one that was previewed" in response.json()["detail"]
    # Without the file, the stored baseline (a PDF here) is read: not the previewed one either.
    response = await client.put(activities_url(project), headers=people["headers"]["ana"], data={"import_hash": preview["import_hash"]})
    assert response.status_code == 409
    assert await saved_rows(session_factory, project) == []


async def test_a_refused_file_saves_nothing_and_keeps_the_list(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await manager_project(client, people)
    assert (await save(client, people["headers"]["ana"], project)).status_code == 200
    broken = schedule_csv([{"code": "A", "description": "x", "duration_days": 1, "predecessors": ["Z"]}])
    # Even with the right hash, a file the import refuses is never saved.
    response = await client.put(activities_url(project), headers=people["headers"]["ana"], data={"import_hash": hashlib.sha256(broken).hexdigest()}, files={"file": ("plan.csv", broken)})
    assert response.status_code == 422
    assert "Some predecessors are not other items of the table" in response.json()["detail"]
    assert [code for code, _ in await saved_rows(session_factory, project)] == ["A", "B", "C", "D"]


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
    project = await create_project(client, people["headers"]["ana"], "PRJ-NOFILE")  # admin-created, no file
    response = await save(client, people["headers"]["ana"], project)
    assert response.status_code == 409
    assert response.json()["detail"] == "Upload the original PERT-CPM file for this project before importing its schedule."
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

    # The project's site engineer and its contractor view the activities but cannot edit them.
    for username in ("juan", "pedro"):
        assert (await save(client, people["headers"][username], project, ACTIVITIES[:1])).status_code == 403, username
        viewed = await client.get(activities_url(project), headers=people["headers"][username])
        assert viewed.status_code == 200 and len(viewed.json()["activities"]) == 4, username
    # The admin manages accounts only: no project data.
    assert (await save(client, people["headers"]["maria"], project, ACTIVITIES[:1])).status_code == 403
    assert (await client.get(activities_url(project), headers=people["headers"]["maria"])).status_code == 403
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
    assert "3 PERT-CPM activities were imported from the item table of the contractor's PERT-CPM file (by ana" in summary
    assert "with planned dates computed with CPM from its predecessors and durations" in summary
    assert "critical path: A → B." in summary
    assert "2 activities are planned within the 14 days from 2026-10-10 (2 listed as separate facts)" in summary
    assert "1 activities were planned to finish before 2026-10-10 (A); their actual status is unknown because no progress records exist" in summary
    assert "Planned cost entered for 1 of 3 activities, total 1,250,000.00." in summary
    assert facts["A1"]["text"] == (
        "Activity B (item B): Roof sheeting; duration 30 days; planned 2026-10-02 to 2026-10-31; predecessors: A; "
        "on the critical path (no float); work setting: outdoor. Planned schedule imported from the PERT-CPM, not a record of actual progress."
    )
    assert facts["A1"]["label"] == "Activity B (imported)"
    assert "work setting: not specified" in facts["A2"]["text"]
    assert "The activity data was imported from the item table of the PERT-CPM Excel/CSV file; the stored file is unchanged." in facts["B1"]["text"]
    missing = [item["key"] for item in body["missing_data"]]
    assert missing == ["daily_logbook", "accomplishment", "actual_costs"]  # progress and the logbook stay missing
    system = model.calls[-1][0].content
    assert "never say that an activity is delayed, late, behind, on track or completed unless a fact states it" in system


async def test_schedule_overrun_is_a_fact_for_the_ai(client, people, storage, weather, model) -> None:  # noqa: F811
    project = await manager_project(client, people, latitude="17.6132", longitude="121.7270")
    assert (await save(client, people["headers"]["ana"], project, [{"code": "A", "description": "Whole building", "duration_days": 400}])).status_code == 200
    body = (await client.post(recommendations_url(project), headers=people["headers"]["ana"])).json()
    summary = next(fact["text"] for fact in body["facts"] if fact["id"] == "A0")
    # One activity with Start/Finish dates: no dependencies, so no CPM and no critical path.
    assert "with planned dates from its Start and Finish columns" in summary
    assert "critical path: not available (the schedule has no dependencies)" in summary
    assert "The schedule finishes 50 days after the project end date 2026-12-20." in summary
    activity = next(fact["text"] for fact in body["facts"] if fact["id"] == "A1")
    assert "float not available (the schedule has no dependencies)" in activity
    assert [item["key"] for item in body["missing_data"]] == ["daily_logbook", "accomplishment", "costs"]


async def test_ai_cannot_invent_progress_for_an_activity(client, people, storage, weather, model) -> None:  # noqa: F811
    model.answer = answer(
        dict(title="Cover roof work before the 2026-10-10 rain", recommendation="Activity B (Roof sheeting, planned 2026-10-02 to 2026-10-31) is outdoor work; rain of 25.4 mm is forecast for 2026-10-10, so consider covers.", category="weather", priority="high", basis=["A1", "W1"]),
        dict(title="Roof sheeting is behind", recommendation="Activity B is only 35% complete; review the crew.", category="schedule", priority="high", basis=["A1"]),
    )
    project = await manager_project(client, people, latitude="17.6132", longitude="121.7270")
    assert (await save(client, people["headers"]["ana"], project, AUTUMN)).status_code == 200
    body = (await client.post(recommendations_url(project), headers=people["headers"]["ana"])).json()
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


def test_planned_percent_follows_the_stored_dates() -> None:
    # A CPM activity spans exactly its duration: 01-05..01-14, day 6 of 10 on 01-10.
    cpm = PlannedActivity("A", "Excavation", 10, date(2026, 1, 5), date(2026, 1, 14), True)
    assert planned_percent(cpm, date(2026, 1, 10)) == 60
    # A bar from the file may span more days than its No. of Days: linear over the bar (17 of 34 days).
    bar = PlannedActivity("1.1", "Mobilization", 7, date(2025, 3, 28), date(2025, 4, 30), False)
    assert planned_percent(bar, date(2025, 4, 13)) == 50
    assert planned_percent(bar, date(2025, 3, 27)) == 0 and planned_percent(bar, date(2025, 4, 30)) == 100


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
