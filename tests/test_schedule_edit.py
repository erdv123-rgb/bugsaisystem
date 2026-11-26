"""Editing the saved PERT-CPM schedule in the system (PUT .../activities/edit, managers only): the
planned dates rebuilt with CPM after edits, typed dates for a schedule without dependencies,
added and removed activities, the checks, the permissions and the audit log.

Same people and project as test_project_activities (start 2026-01-05): ana manager, juan site
engineer, pedro contractor.
"""

from datetime import date

import pytest

from conftest import audit_log
from rag_backend.services.schedule_edit import EditedActivity, ScheduleEditError, rebuild

from test_pert_cpm_submission import storage  # noqa: F401
from test_project_activities import ACTIVITIES, assign, manager_project, save
from test_project_members import people  # noqa: F401


def edit_url(project: str) -> str:
    return f"/api/v1/projects/{project}/activities/edit"


def as_edit(activities: list[dict]) -> list[dict]:
    """The saved activities as the editor sends them back."""
    keys = ("code", "item_no", "work_group", "description", "unit", "quantity", "unit_cost", "amount", "duration_days", "predecessors", "work_setting", "planned_start", "planned_finish")
    return [{key: activity.get(key) if key != "predecessors" else activity.get(key, []) for key in keys} for activity in activities]


async def test_the_manager_edits_the_schedule_and_cpm_runs_again(client, people, storage, session_factory) -> None:  # noqa: F811
    ana = people["headers"]["ana"]
    project = await manager_project(client, people)
    saved = (await save(client, ana, project)).json()["activities"]
    edited = as_edit(saved)
    edited[0]["duration_days"] = 12  # A: 10 -> 12 days, so everything after it moves 2 days
    edited[2]["description"] = "Electrical rough-in (revised)"
    edited[1]["quantity"], edited[1]["unit_cost"], edited[1]["amount"] = 10, 2500, None  # amount = 10 x 2,500
    edited.append({"code": "E", "description": "Painting", "duration_days": 4, "predecessors": ["D"], "amount": 8000})
    response = await client.put(edit_url(project), headers=ana, json={"activities": edited})
    assert response.status_code == 200, response.text
    body = response.json()
    rows = {row["code"]: row for row in body["activities"]}
    assert list(rows) == ["A", "B", "C", "D", "E"] and body["source"] == "import_cpm"
    assert (rows["A"]["planned_start"], rows["A"]["planned_finish"]) == ("2026-01-05", "2026-01-16")
    assert (rows["B"]["planned_start"], rows["B"]["planned_finish"]) == ("2026-01-17", "2026-01-21")
    assert (rows["E"]["planned_start"], rows["E"]["planned_finish"]) == ("2026-01-22", "2026-01-25")
    assert rows["B"]["amount"] == 25000 and rows["C"]["description"] == "Electrical rough-in (revised)"
    assert body["summary"]["critical_path"] == ["A", "B", "D", "E"]
    assert body["entered_by"] == "ana"
    recorded = await audit_log(session_factory, "pert_cpm_edited")
    assert [(actor, target, details["activities"]) for _, actor, target, details in recorded] == [("ana", project, 5)]

    # Removing an activity: the others that depended on it must be changed in the same save.
    without_c = [row for row in as_edit(body["activities"]) if row["code"] != "C"]
    refused = await client.put(edit_url(project), headers=ana, json={"activities": without_c})
    assert refused.status_code == 422 and 'unknown activity "C"' in refused.json()["detail"]
    for row in without_c:
        row["predecessors"] = [code for code in row["predecessors"] if code != "C"]
    assert [row["code"] for row in (await client.put(edit_url(project), headers=ana, json={"activities": without_c})).json()["activities"]] == ["A", "B", "D", "E"]


async def test_only_the_manager_edits_and_only_a_saved_schedule(client, people, storage) -> None:  # noqa: F811
    ana = people["headers"]["ana"]
    project = await manager_project(client, people)
    one = [{"code": "A", "description": "Excavation", "duration_days": 5}]
    assert (await client.put(edit_url(project), headers=ana, json={"activities": one})).status_code == 409  # nothing imported yet
    await save(client, ana, project)
    for username in ("juan", "pedro"):
        await assign(client, people, project, username)
        assert (await client.put(edit_url(project), headers=people["headers"][username], json={"activities": one})).status_code == 403
    assert (await client.put(edit_url(project), json={"activities": one})).status_code == 401


async def test_the_edit_is_checked_before_saving(client, people, storage) -> None:  # noqa: F811
    ana = people["headers"]["ana"]
    project = await manager_project(client, people)
    await save(client, ana, project)
    cases = [
        ([{"code": "A", "description": "x", "duration_days": 1}, {"code": "A", "description": "y", "duration_days": 1}], "more than once"),
        ([{"code": "A", "description": "x", "duration_days": 1, "predecessors": ["B"]}, {"code": "B", "description": "y", "duration_days": 1, "predecessors": ["A"]}], "loop"),
    ]
    for activities, message in cases:
        response = await client.put(edit_url(project), headers=ana, json={"activities": activities})
        assert response.status_code == 422 and message in response.json()["detail"], response.text
    for bad in ({"code": "A", "description": "x", "duration_days": -1}, {"code": "A", "description": "x", "duration_days": 1, "amount": -5}):
        assert (await client.put(edit_url(project), headers=ana, json={"activities": [bad]})).status_code == 422
    assert (await client.put(edit_url(project), headers=ana, json={"activities": []})).status_code == 422
    assert len((await client.get(f"/api/v1/projects/{project}/activities", headers=ana)).json()["activities"]) == len(ACTIVITIES)  # unchanged


def activity(code: str, start: date | None = None, finish: date | None = None, **values) -> EditedActivity:
    base = dict(item_no=None, work_group=None, description=code, unit=None, quantity=None, unit_cost=None, amount=None, duration_days=3,
                predecessors=(), work_setting=None)
    return EditedActivity(code=code, planned_start=start, planned_finish=finish, **(base | values))


def test_a_schedule_without_dependencies_keeps_the_typed_dates() -> None:
    start, finish = date(2026, 2, 1), date(2026, 2, 10)
    previous = {"A": (start, finish, [["2026-02-01", "2026-02-03"], ["2026-02-08", "2026-02-10"]])}
    [kept] = rebuild([activity("A", start, finish)], "import_bars", date(2026, 1, 5), previous)
    assert (kept.planned_start, kept.planned_finish, kept.total_float, kept.is_critical) == (start, finish, None, False)
    assert kept.bar_segments == previous["A"][2]  # dates unchanged: the split bar stays
    [moved] = rebuild([activity("A", start, date(2026, 2, 12))], "import_bars", date(2026, 1, 5), previous)
    assert moved.planned_finish == date(2026, 2, 12) and moved.bar_segments is None  # one bar from start to finish
    with pytest.raises(ScheduleEditError, match="before its start"):
        rebuild([activity("A", finish, start)], "import_dates", date(2026, 1, 5), {})
    with pytest.raises(ScheduleEditError, match="planned start and finish"):
        rebuild([activity("A")], "import_dates", date(2026, 1, 5), {})
