"""The progress in the official PERT-CPM layout (services/progress_sheet.py), and its endpoint.

Pure part: a project from 2026-03-20 to 2026-05-31 with
- A "Mobilization" (10 days, 03-20..03-29, 60,000) and B "Excavation" (20 days, 04-25..05-14,
  40,000), weighted by amount 0.6 / 0.4, and the milestone M (05-31, weight 0);
- verified logbooks on 03-20, 03-21, 03-22 (5 hours of heavy rain) and 04-30 (the latest): site
  records (work days, manpower, equipment) that earn no progress;
- the SWA as of 04-30: A 25%, B 5%, total 17% (the only actual).
"""

from datetime import date

import pytest
from conftest import add_swa

from rag_backend.services.logbook_extraction import EQUIPMENT_TYPES, MANPOWER_ROLES
from rag_backend.services.progress import WORK_HOUR_SLOTS, ApprovedMatch, SwaAnchor, project_progress
from rag_backend.services.progress_sheet import (
    PeriodInput,
    SheetActivity,
    blank_periods,
    build_sheet,
    calendar_periods,
    logbook_counts,
    period_label,
)

from test_daily_logbooks import model, project_id, storage  # noqa: F401
from test_progress_api import link, logbook_with_lines, save_activities
from test_project_members import people  # noqa: F401

START, END = date(2026, 3, 20), date(2026, 5, 31)
ACTIVITIES = [
    SheetActivity("A", "1.1", "I GENERAL REQUIREMENTS", "Mobilization", "l.s", 1, 60_000, 60_000, 10, date(2026, 3, 20), date(2026, 3, 29), True),
    SheetActivity("B", "2.1", "II EARTHWORKS", "Excavation", "cu.m", 400, 100, 40_000, 20, date(2026, 4, 25), date(2026, 5, 14), False),
    SheetActivity("M", "3", "II EARTHWORKS", "Turnover", None, None, None, None, 0, date(2026, 5, 31), date(2026, 5, 31), False),
]
RAIN = {slot: "heavy_rain" for slot in WORK_HOUR_SLOTS[:5]}


def v(value: str) -> dict:
    return {"value": value, "confidence": 1.0}


LOGBOOKS = {
    date(2026, 3, 20): {
        "manpower": {"Laborer": v("10"), "Mason": v("2")},
        "equipment": {"Backhoe": {"status": v("operational"), "units": v("1")}, "Dump Truck": {"status": v("not_applicable"), "units": v("2")}},
    },
    date(2026, 3, 21): {"manpower": {"Laborer": v("14")}, "equipment": {"Backhoe": {"status": v("breakdown"), "units": v("1")}}},
    date(2026, 3, 22): {"weather": RAIN},
    date(2026, 4, 30): {"manpower": {"Laborer": v("9")}, "manpowerOthers": [{"name": v("Steel Man"), "count": v("3")}]},
}
MATCHES = [
    ApprovedMatch("A", date(2026, 3, 20), "Mobilization of equipment"),
    ApprovedMatch("A", date(2026, 3, 21), "Mobilization cont'd"),
    ApprovedMatch("A", date(2026, 3, 22), "Mobilization"),
    ApprovedMatch("B", date(2026, 4, 30), "Excavation at grid A"),
]
SWAS = [SwaAnchor(date(2026, 4, 30), 17.0, {"A": 25.0, "B": 5.0}, "swa-april.xlsx")]


def sheet(*, saved_periods=(), show_lines=True, matches=MATCHES, logbooks=LOGBOOKS, swas=SWAS):
    latest = max(logbooks, default=None)
    progress = project_progress(
        [a.planned() for a in ACTIVITIES], matches, END,
        logbooks={day: data.get("weather") for day, data in logbooks.items()}, project_start=START, swas=swas,
    )
    return build_sheet(
        project_name="Gents Dormitory", location="Butuan City", project_start=START, project_end=END, activities=ACTIVITIES,
        saved_periods=list(saved_periods), progress=progress, counts=[logbook_counts(day, data) for day, data in logbooks.items()],
        latest=latest, show_lines=show_lines, manpower_order=MANPOWER_ROLES, equipment_order=EQUIPMENT_TYPES,
    )


def test_calendar_months_join_a_short_first_month_like_the_official_sample() -> None:
    assert [(p.label, p.start, p.end) for p in calendar_periods(START, END)] == [
        ("March 20 - April 30, 2026", date(2026, 3, 20), date(2026, 4, 30)),  # 12 days of March: joined to April
        ("May 1 - 31, 2026", date(2026, 5, 1), date(2026, 5, 31)),
    ]
    assert [p.label for p in calendar_periods(date(2026, 3, 1), date(2026, 4, 10))] == ["March 1 - 31, 2026", "April 1 - 10, 2026"]
    assert period_label(date(2025, 12, 15), date(2026, 1, 14)) == "December 15, 2025 - January 14, 2026"


def test_the_blank_form_has_the_projects_calendar_months_and_no_actual_values() -> None:
    periods = blank_periods(START, END)
    assert [(p.label, p.start_day, p.end_day, p.has_actual) for p in periods] == [
        ("March 20 - April 30, 2026", 0, 42, False),
        ("May 1 - 31, 2026", 42, 73, False),
    ]


def test_the_header_item_columns_and_planned_rows_come_from_the_baseline() -> None:
    result = sheet()
    assert (result.project_name, result.location, result.duration_days, result.first_day, result.total_days) == (
        "Gents Dormitory", "Butuan City", 73, START, 73,
    )
    assert [(p.label, p.start_day, p.end_day, p.has_actual) for p in result.periods] == [
        ("March 20 - April 30, 2026", 0, 42, True), ("May 1 - 31, 2026", 42, 73, False),
    ]
    a, b, m = result.rows
    assert (a.item_no, a.description, a.unit, a.quantity, a.unit_cost, a.amount, a.weight_percent, a.duration_days) == (
        "1.1", "Mobilization", "l.s", 1, 60_000, 60_000, 60, 10,
    )
    assert (a.start_day, a.end_day, b.start_day, b.end_day, m.weight_percent) == (0, 10, 36, 56, 0)
    # Planned: A all in the first period (60); B 6 of 20 days in April (30% x 0.4 = 12), the rest in May (28).
    assert (a.planned_periods, b.planned_periods, m.planned_periods) == ([60, 0], [12, 28], [0, 0])
    assert (result.planned_percent, result.planned_cumulative) == ([72, 28], [72, 100])
    assert result.total_cost == 100_000  # the milestone carries no work
    assert (result.planned_amount, result.planned_amount_cumulative) == ([72_000, 28_000], [72_000, 100_000])


def test_the_actual_rows_come_from_the_swa_and_future_periods_stay_blank() -> None:
    result = sheet()
    a, b, m = result.rows
    # The SWA of 04-30: A 25% x 0.6 = 15, B 5% x 0.4 = 2.
    assert (a.actual_periods, b.actual_periods, m.actual_periods) == ([15, None], [2, None], [0, None])
    assert (result.actual_percent, result.actual_cumulative) == ([17, None], [17, None])  # May is after the latest SWA
    assert (result.actual_amount, result.actual_amount_cumulative) == ([17_000, None], [17_000, None])
    assert (a.actual_percent, b.actual_percent, result.latest_verified_date, result.latest_swa_date) == (25, 5, date(2026, 4, 30), date(2026, 4, 30))
    # The approved logbook lines are work days drawn on the sheet (site records, no credit).
    assert [(d.log_date, d.day, d.heavy_rain_hours, d.lines) for d in a.work_days] == [
        (date(2026, 3, 20), 0, 0, ["Mobilization of equipment"]),
        (date(2026, 3, 21), 1, 0, ["Mobilization cont'd"]),
        (date(2026, 3, 22), 2, 5, ["Mobilization"]),
    ]
    assert a.late_critical is True  # critical and only 25% done after its planned finish
    # Without logbook access (contractors) the lines are left out; the numbers stay.
    hidden = sheet(show_lines=False).rows[0]
    assert [d.lines for d in hidden.work_days] == [[], [], []] and hidden.actual_periods == [15, None]


def test_without_an_swa_every_actual_value_is_blank_whatever_the_logbooks_say() -> None:
    result = sheet(swas=[])
    assert result.actual_percent == [None, None] and result.actual_cumulative == [None, None]
    assert all(row.actual_periods == [None, None] for row in result.rows)
    assert result.latest_swa_date is None and len(result.rows[0].work_days) == 3  # the work days are still shown
    empty = sheet(matches=[], logbooks={}, swas=[])
    assert empty.manpower == [] and empty.logbook_days == [0, 0]


def test_manpower_and_equipment_are_the_average_per_verified_logbook_day() -> None:
    result = sheet()
    # Four verified logbooks in the first period, none in May (blank). Laborer (10 + 14 + 0 + 9) / 4
    # = 8.25 -> 8; Mason 2 / 4 = 0.5 -> 1; Steel Man (written under Others) 3 / 4 -> 1.
    assert [(row.name, row.periods) for row in result.manpower] == [("Laborer", [8, None]), ("Mason", [1, None]), ("Steel Man", [1, None])]
    # The backhoe was on site two of the four days (once broken down); a not applicable dump truck is not counted.
    assert [(row.name, row.periods) for row in result.equipment] == [("Backhoe", [1, None])]
    assert result.logbook_days == [4, 0]


def test_the_bar_charts_own_period_headers_are_used_when_saved() -> None:
    saved = [PeriodInput("March 20 - April 30, 2026", START, date(2026, 4, 30)), PeriodInput("May 1- 31, 2026", date(2026, 5, 1), END)]
    result = sheet(saved_periods=saved)
    assert [p.label for p in result.periods] == ["March 20 - April 30, 2026", "May 1- 31, 2026"]  # as written in the file


def test_a_duration_weighted_schedule_has_no_amounts() -> None:
    unpriced = [SheetActivity(a.code, a.item_no, a.work_group, a.description, a.unit, a.quantity, None, None, a.duration_days, a.planned_start, a.planned_finish, a.is_critical) for a in ACTIVITIES]
    progress = project_progress([a.planned() for a in unpriced], MATCHES, END, swas=SWAS)
    result = build_sheet(
        project_name="P", location="L", project_start=START, project_end=END, activities=unpriced, saved_periods=[], progress=progress,
        counts=[], latest=date(2026, 4, 30), show_lines=True,
    )
    assert result.weighting == "duration" and result.total_cost is None
    assert result.planned_amount is None and result.actual_amount is None
    assert result.planned_cumulative[-1] == 100


# --- Endpoint -----------------------------------------------------------------------------------------


def sheet_url(project: str) -> str:
    return f"/api/v1/projects/{project}/progress/sheet"


async def test_the_sheet_endpoint_shows_planned_and_the_swa_actual(client, people, project_id, model, session_factory) -> None:  # noqa: F811
    # No schedule yet: the blank form, with the project's calendar months and nothing else.
    blank = (await client.get(sheet_url(project_id), headers=people["headers"]["juan"])).json()
    assert (blank["available"], blank["first_day"], blank["total_days"], blank["duration_days"]) == (False, "2026-01-05", 350, 350)
    assert [p["label"] for p in blank["periods"]][:2] == ["January 5 - 31, 2026", "February 1 - 28, 2026"]
    assert blank["periods"][-1]["label"] == "December 1 - 20, 2026" and blank["periods"][-1]["end_day"] == 350
    assert not any(p["has_actual"] for p in blank["periods"])
    assert blank["rows"] == [] and blank["planned_percent"] == [] and blank["actual_percent"] == [] and blank["manpower"] == []
    await save_activities(client, people, project_id)
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 excavation of footings"]))["id"]
    juan = people["headers"]["juan"]
    assert (await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="A1")).status_code == 200
    # The approved line alone is a site record: no actual yet.
    before = (await client.get(sheet_url(project_id), headers=juan)).json()
    assert before["latest_swa_date"] is None and before["actual_percent"][:2] == [None, None]
    assert before["rows"][0]["work_days"][0]["lines"] == ["A1 excavation of footings"]
    await add_swa(session_factory, project_id, "2026-01-31", {"A1": 10.0}, 6.67)

    body = (await client.get(sheet_url(project_id), headers=juan)).json()
    assert body["available"] is True and body["periods_from_file"] is False and body["shows_logbook_lines"] is True
    assert body["schedule_source"] == "import_cpm"
    assert (body["project_start"], body["duration_days"], body["latest_verified_date"]) == ("2026-01-05", 350, "2026-01-10")
    first, second = body["periods"][:2]
    assert (first["label"], first["has_actual"], second["label"], second["has_actual"]) == ("January 5 - 31, 2026", True, "February 1 - 28, 2026", False)
    # A1 at 10% on the SWA of 01-31 (x 2/3) in January; February has no actual value yet.
    assert body["actual_percent"][:2] == [6.67, None] and body["latest_swa_date"] == "2026-01-31"
    a1 = body["rows"][0]
    assert (a1["code"], a1["actual_percent"], a1["work_days"][0]["lines"]) == ("A1", 10, ["A1 excavation of footings"])
    assert [(row["name"], row["periods"][0]) for row in body["manpower"]] == [("Laborer", 18), ("Mason", 4), ("Steel Man", 5)]

    # The contractor sees the sheet without the logbook lines; the admin and non-members see nothing.
    contractor = (await client.get(sheet_url(project_id), headers=people["headers"]["pedro"])).json()
    assert contractor["shows_logbook_lines"] is False and contractor["rows"][0]["work_days"][0]["lines"] == []
    assert contractor["actual_percent"][:2] == [6.67, None]
    assert (await client.get(sheet_url(project_id), headers=people["headers"]["maria"])).status_code == 403
    assert (await client.get(sheet_url(project_id), headers=people["headers"]["rosa"])).status_code == 404


@pytest.mark.parametrize("value", ["", "x", "1.5"])
def test_unreadable_counts_count_as_zero(value) -> None:
    assert logbook_counts(date(2026, 1, 1), {"manpower": {"Laborer": v(value)}}).manpower == {"Laborer": 0}
