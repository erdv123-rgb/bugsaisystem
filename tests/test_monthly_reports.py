"""The Monthly Progress Report and the contract changes (Stage 6): the month, MPR No. and "as of"
date, the Statement of Time Elapsed with and without contract changes (entered on a saved
report's statement), the SWA page and the actual % taken from the month's uploaded SWA as encoded,
the saved history and the roles.

The API tests use the project of test_weekly_reports (PRJ-LOG, 2026-01-05 to 2026-12-20, A1
"Excavation for footings" 50 cu.m. x 250 = 12,500, B2 a lump sum of 4,000.50): the 01-10 logbook
is verified with its line approved as A1 (a site record: no progress); the 01-12 logbook is
verified with no approved line. January 2026 is MPR No. 1; its SWA (with_swa) is dated 01-15:
A1 at 10%, total 2.5%.
"""

from datetime import date, datetime, timezone

import pytest
from conftest import add_swa, audit_log
from sqlalchemy import select

from rag_backend.database.models import ContractChange, MonthlyReport
from rag_backend.services import local_time
from rag_backend.services.monthly_reports import (
    BEFORE_START_MONTH,
    FUTURE_MONTH,
    NO_SWA_FOR_MONTH,
    NO_VERIFIED_LOGBOOK_MONTH,
    NOT_FIRST_OF_MONTH,
    ContractValues,
    MonthSwa,
    as_of_date,
    month_end,
    mpr_no,
    report_months,
    revise_contract,
    statement,
    swa_page,
)
from rag_backend.services.progress import PlannedActivity, SwaAnchor, project_progress
from rag_backend.services.roles import CONTRACT_CHANGE_ROLES, MONTHLY_REPORT_EDITOR_ROLES, MONTHLY_REPORT_VIEWER_ROLES
from rag_backend.services.weekly_reports import ReportProject

from test_daily_logbooks import model, project_id, storage  # noqa: F401
from test_project_members import people  # noqa: F401
from test_project_records import embedder, store  # noqa: F401
from test_weekly_reports import reported  # noqa: F401

JANUARY = "2026-01-01"


@pytest.fixture
async def with_swa(reported, session_factory):  # noqa: F811
    """The reported project with January's SWA uploaded (dated 2026-01-15: A1 10%, total 2.5%)."""
    await add_swa(session_factory, reported, "2026-01-15", {"A1": 10.0}, 2.5, filename="SWA January.xlsx")
    return reported


def reports_url(project: str, *parts: str) -> str:
    return "/".join([f"/api/v1/projects/{project}/monthly-reports", *parts])


def contract_url(project: str, report: str) -> str:
    return reports_url(project, report, "contract")


def today_is(monkeypatch, day: date) -> None:
    monkeypatch.setattr(local_time, "now_utc", lambda: datetime(day.year, day.month, day.day, 4, tzinfo=timezone.utc))


# --- The month, MPR No. and "as of" -------------------------------------------------------------


def test_the_month_number_and_the_as_of_date() -> None:
    start = date(2026, 3, 28)  # 25PlU02
    assert mpr_no(start, date(2026, 3, 1)) == 1 and mpr_no(start, date(2026, 4, 1)) == 2 and mpr_no(start, date(2027, 1, 1)) == 11
    assert mpr_no(start, date(2026, 2, 1)) == 0
    assert month_end(date(2026, 2, 1)) == date(2026, 2, 28) and month_end(date(2028, 2, 1)) == date(2028, 2, 29)
    assert as_of_date(date(2026, 3, 1), date(2026, 11, 3)) == date(2026, 3, 31)  # the month is over
    assert as_of_date(date(2026, 11, 1), date(2026, 11, 3)) == date(2026, 11, 3)  # not over: today
    dates = [date(2026, 2, 27), date(2026, 3, 28), date(2026, 3, 30), date(2026, 4, 1)]
    assert report_months(start, dates) == [(date(2026, 4, 1), 1), (date(2026, 3, 1), 2)]


# --- The Statement of Time Elapsed --------------------------------------------------------------


PROJECT = ReportProject(
    code="25PlU02", title="Dormitory", location="Butuan City", start_date=date(2026, 3, 28), completion_date=date(2027, 1, 21),
    status="ongoing", project_cost=98064906.95, cost_source="PERT-CPM item table (temporary BOQ)", contractor="Daniel Olofernes",
)
ACTIVITIES = [
    PlannedActivity("A1", "Excavation", 10, date(2026, 3, 28), date(2026, 4, 6), True, quantity=50, unit="cu.m.", amount=7500),
    PlannedActivity("B2", "Plastering", 4, date(2026, 3, 28), date(2026, 3, 31), False, quantity=1, unit="l.s.", amount=2500),
]


def progress_on(as_of: date, swas: list[SwaAnchor] = ()):
    return project_progress(ACTIVITIES, [], as_of, project_start=date(2026, 3, 28), swas=swas)


def test_the_statement_without_and_with_contract_changes() -> None:
    progress = progress_on(date(2026, 4, 30), [SwaAnchor(date(2026, 4, 30), 7.5, {"A1": 10})])
    plain = statement(PROJECT, ContractValues(), date(2026, 4, 30), progress, 7.5)  # the SWA's total "% To Date"
    assert (plain["original_contract_amount"], plain["revised_contract_amount"], plain["change_order"]) == (98064906.95, 98064906.95, False)
    assert (plain["suspension_days"], plain["extension_days"]) == (0, 0)
    assert (plain["original_contract_days"], plain["revised_contract_days"]) == (300, 300)
    assert (plain["original_expiry_date"], plain["revised_expiry_date"]) == ("2027-01-21", "2027-01-21")
    assert (plain["calendar_days_elapsed"], plain["contract_time_elapsed"], plain["percent_time_elapsed"]) == (34, 34, 11.33)
    # Planned from the PERT-CPM, actual from the SWA, slippage = actual - planned.
    assert (plain["planned_percent"], plain["actual_percent"], plain["actual_source"]) == (progress.planned_percent, 7.5, "swa")
    assert plain["slippage"] == round(7.5 - progress.planned_percent, 2)
    assert plain["remarks"] == "Critically behind schedule" and plain["status"] == "critical"

    changed = statement(PROJECT, ContractValues(revised_contract_amount=99000000, suspension_days=5, extension_days=10), date(2026, 4, 30), progress, 7.5)
    assert (changed["revised_contract_amount"], changed["change_order"]) == (99000000, True)
    assert changed["revised_contract_days"] == 315  # 300 + 10 + 5
    assert changed["revised_expiry_date"] == "2027-02-05"  # 2027-01-21 + 15 days
    assert (changed["calendar_days_elapsed"], changed["contract_time_elapsed"]) == (34, 29)  # minus the suspension
    assert changed["percent_time_elapsed"] == round(29 / 315 * 100, 2)


def test_a_saved_report_is_revised_with_the_contract_values_entered_on_it() -> None:
    progress = progress_on(date(2026, 4, 30), [SwaAnchor(date(2026, 4, 30), 7.5, {"A1": 10})])
    content = {
        "as_of": "2026-04-30", "project": {"start_date": "2026-03-28", "completion_date": "2027-01-21"},
        "statement": statement(PROJECT, ContractValues(), date(2026, 4, 30), progress, 7.5), "contract_change": None, "swa": {"rows": []},
    }
    ref = {"id": "x", "created_by": "ana", "created_at": "t"}
    changed = ContractValues(revised_contract_amount=99000000, suspension_days=5, extension_days=10)
    revised = revise_contract(content, changed, ref)
    assert revised["statement"] == statement(PROJECT, changed, date(2026, 4, 30), progress, 7.5)
    assert revised["contract_change"] == ref and revised["swa"] == content["swa"]
    assert (revised["statement"]["revised_contract_days"], revised["statement"]["revised_expiry_date"]) == (315, "2027-02-05")
    back = revise_contract(revised, ContractValues(), ref)  # blank amount = the original amount; 0 days
    assert back["statement"] == content["statement"]


# --- The SWA page: the uploaded SWA as encoded ---------------------------------------------------------


def test_the_swa_page_is_the_uploaded_swa_as_encoded() -> None:
    rows = [
        {"kind": "group", "label": "PART II. CIVIL"},
        {"kind": "item", "item_no": "801", "quantity": 50, "weight": 75, "qty": {"previous": 5, "this_period": None, "to_date": None, "balance": None},
         "percent": {"previous": 7.5, "this_period": None, "to_date": 7.5, "balance": None}, "percent_done": 10},
    ]
    content = {"sheet": "April", "rows": rows, "printed": {"total_to_date": 7.5}, "computed": {"actual_percent": 7.5, "this_period_percent": None}}
    page = swa_page(MonthSwa(date(2026, 4, 30), "SWA April.xlsx", 7.5, content))
    assert page["rows"] == rows  # blank cells stay blank: nothing is filled in or recomputed
    assert (page["as_of"], page["filename"], page["sheet"], page["printed"], page["computed"]) == (
        "2026-04-30", "SWA April.xlsx", "April", {"total_to_date": 7.5}, content["computed"],
    )


# --- The API -----------------------------------------------------------------------------------------


async def test_the_manager_enters_the_contract_values_on_a_report(client, people, with_swa, session_factory) -> None:  # noqa: F811
    reported = with_swa
    ana = people["headers"]["ana"]
    report = (await client.post(reports_url(reported), headers=ana, json={"month_start": JANUARY})).json()
    values = {"revised_contract_amount": 17000, "suspension_days": 2, "extension_days": 5}
    first = await client.put(contract_url(reported, report["id"]), headers=ana, json=values)
    assert first.status_code == 200, first.text
    saved = first.json()
    assert saved["id"] == report["id"]  # the same report, updated
    st = saved["content"]["statement"]
    assert (st["revised_contract_amount"], st["change_order"], st["suspension_days"], st["extension_days"]) == (17000, True, 2, 5)
    assert (st["revised_contract_days"], st["calendar_days_elapsed"], st["contract_time_elapsed"]) == (357, 27, 25)  # 350 + 7; 27 - 2
    assert st["percent_time_elapsed"] == round(25 / 357 * 100, 2) and st["revised_expiry_date"] == "2026-12-27"
    kept = ("planned_percent", "actual_percent", "remarks")
    assert {key: st[key] for key in kept} == {key: report["content"]["statement"][key] for key in kept}
    assert saved["content"]["swa"] == report["content"]["swa"] and saved["content"]["contract_change"]["created_by"] == "ana"
    assert (await client.get(reports_url(reported, report["id"]), headers=ana)).json()["content"] == saved["content"]
    # Blank amount = the original amount, 0 days = none; each save is kept as history.
    none = {"revised_contract_amount": None, "suspension_days": 0, "extension_days": 0}
    second = (await client.put(contract_url(reported, report["id"]), headers=ana, json=none)).json()
    assert second["content"]["statement"] == report["content"]["statement"]
    async with session_factory() as session:
        changes = (await session.execute(select(ContractChange).order_by(ContractChange.created_at))).scalars().all()
        assert [(c.revised_contract_amount, c.suspension_days, c.extension_days) for c in changes] == [(17000, 2, 5), (None, 0, 0)]
    recorded = await audit_log(session_factory, "monthly_report_generated", "contract_values_changed")
    assert [(action, actor) for action, actor, _, _ in recorded] == [
        ("monthly_report_generated", "ana"), ("contract_values_changed", "ana"), ("contract_values_changed", "ana"),
    ]
    assert {k: recorded[1][3][k] for k in ("suspension_days", "extension_days", "mpr_no")} == {"suspension_days": 2, "extension_days": 5, "mpr_no": 1}
    assert float(recorded[1][3]["revised_contract_amount"]) == 17000 and recorded[2][3]["revised_contract_amount"] is None
    for bad in ({"suspension_days": -1}, {"extension_days": 1.5}, {"revised_contract_amount": -5}, {"note": "x"}):
        assert (await client.put(contract_url(reported, report["id"]), headers=ana, json=bad)).status_code == 422
    missing = "00000000-0000-4000-8000-000000000000"
    assert (await client.put(contract_url(reported, missing), headers=ana, json={})).status_code == 404


async def test_the_manager_generates_the_month_and_each_generation_is_saved(client, people, with_swa, embedder, session_factory) -> None:  # noqa: F811
    reported = with_swa
    ana = people["headers"]["ana"]
    months = (await client.get(reports_url(reported, "months"), headers=ana)).json()
    assert months == [{"month_start": JANUARY, "as_of": "2026-01-31", "mpr_no": 1, "logbook_days": 2}]
    queries = len(embedder.queries)
    created = await client.post(reports_url(reported), headers=ana, json={"month_start": JANUARY})
    assert created.status_code == 201, created.text
    report = created.json()
    assert (report["mpr_no"], report["month_start"], report["as_of"], report["created_by"]) == (1, JANUARY, "2026-01-31", "ana")
    content = report["content"]
    assert content["project"]["project_cost"] == 16500.5 and content["project"]["contractor"] == "Pedro Penduko"
    assert content["contract_change"] is None
    st = content["statement"]
    assert (st["revised_contract_amount"], st["suspension_days"], st["extension_days"]) == (16500.5, 0, 0)
    assert (st["calendar_days_elapsed"], st["original_contract_days"]) == (27, 350)
    progress = (await client.get(f"/api/v1/projects/{reported}/progress?as_of=2026-01-31", headers=ana)).json()
    # The actual: the month's uploaded SWA's total as encoded (the approved 01-10 line adds nothing).
    assert (st["planned_percent"], st["actual_percent"], progress["actual_percent"]) == (progress["planned_percent"], 2.5, 2.5)
    assert st["slippage"] == round(2.5 - progress["planned_percent"], 2)
    assert content["concerns"]["Issues/ Risk:"] == [{"text": "Afternoon rain. (on 2 days)", "days": 2}]
    assert content["swa_upload"] == {"as_of": "2026-01-15", "actual_percent": 2.5, "filename": "SWA January.xlsx"}
    assert content["swa"]["rows"] == [{"kind": "item", "item_no": "A1", "percent_done": 10.0}]  # the SWA's rows, as saved
    assert (content["swa"]["as_of"], content["swa"]["printed"]) == ("2026-01-15", {"total_to_date": 2.5})
    assert len(embedder.queries) == queries  # no AI and no embedding search
    # With contract values entered on another report, then generated again: a new row (history),
    # latest first, that starts from the latest values (they carry forward).
    other = (await client.post(reports_url(reported), headers=ana, json={"month_start": JANUARY})).json()
    values = {"revised_contract_amount": 17000, "suspension_days": 2, "extension_days": 5}
    await client.put(contract_url(reported, other["id"]), headers=ana, json=values)
    again = (await client.post(reports_url(reported), headers=ana, json={"month_start": JANUARY})).json()
    assert again["content"]["statement"]["revised_contract_amount"] == 17000 and again["content"]["statement"]["revised_contract_days"] == 357
    assert again["content"]["contract_change"]["created_by"] == "ana"
    listed = (await client.get(reports_url(reported), headers=ana)).json()
    assert [item["id"] for item in listed] == [again["id"], other["id"], report["id"]] and "content" not in listed[0]
    assert (await client.get(reports_url(reported, report["id"]), headers=ana)).json()["content"] == content  # unchanged
    async with session_factory() as session:
        assert len((await session.execute(select(MonthlyReport))).scalars().all()) == 3
        assert len((await session.execute(select(ContractChange))).scalars().all()) == 1


async def test_a_month_not_over_is_reported_as_of_today(client, people, with_swa, monkeypatch) -> None:  # noqa: F811
    reported = with_swa
    today_is(monkeypatch, date(2026, 1, 20))
    ana = people["headers"]["ana"]
    assert (await client.get(reports_url(reported, "months"), headers=ana)).json()[0]["as_of"] == "2026-01-20"
    report = (await client.post(reports_url(reported), headers=ana, json={"month_start": JANUARY})).json()
    assert report["as_of"] == "2026-01-20" and report["content"]["statement"]["calendar_days_elapsed"] == 16
    response = await client.post(reports_url(reported), headers=ana, json={"month_start": "2026-02-01"})
    assert response.status_code == 422 and response.json()["detail"] == FUTURE_MONTH


async def test_months_that_cannot_be_reported_are_refused(client, people, reported) -> None:  # noqa: F811
    ana = people["headers"]["ana"]

    async def generate(month: str):
        return await client.post(reports_url(reported), headers=ana, json={"month_start": month})

    assert (response := await generate("2026-01-02")).status_code == 422 and response.json()["detail"] == NOT_FIRST_OF_MONTH
    assert (response := await generate("2025-12-01")).status_code == 422 and response.json()["detail"] == BEFORE_START_MONTH
    assert (response := await generate("2026-03-01")).status_code == 422 and response.json()["detail"] == NO_VERIFIED_LOGBOOK_MONTH
    # January has verified logbooks but no SWA uploaded (the setup's SWA is deleted first): nothing
    # is generated from the site logs.
    for upload in (await client.get(f"/api/v1/projects/{reported}/swa", headers=ana)).json():
        assert (await client.delete(f"/api/v1/projects/{reported}/swa/{upload['id']}", headers=ana)).status_code == 200
    assert (response := await generate(JANUARY)).status_code == 422 and response.json()["detail"] == NO_SWA_FOR_MONTH == "Upload the SWA for this month first."
    assert (await client.get(reports_url(reported), headers=ana)).json() == []


async def test_members_only_view_and_the_admin_has_no_access(client, people, with_swa) -> None:  # noqa: F811
    reported = with_swa
    headers = people["headers"]
    assert set(MONTHLY_REPORT_EDITOR_ROLES) == set(CONTRACT_CHANGE_ROLES) == {"manager"}
    assert set(MONTHLY_REPORT_VIEWER_ROLES) == {"manager", "site_engineer", "contractor"}
    report = (await client.post(reports_url(reported), headers=headers["ana"], json={"month_start": JANUARY})).json()
    for member in ("juan", "pedro"):
        assert (await client.get(reports_url(reported), headers=headers[member])).status_code == 200
        shown = await client.get(reports_url(reported, report["id"]), headers=headers[member])
        assert shown.status_code == 200 and shown.json()["content"] == report["content"]
        assert (await client.post(reports_url(reported), headers=headers[member], json={"month_start": JANUARY})).status_code == 403
        assert (await client.get(reports_url(reported, "months"), headers=headers[member])).status_code == 403
        assert (await client.put(contract_url(reported, report["id"]), headers=headers[member], json={})).status_code == 403
    assert (await client.get(reports_url(reported, report["id"]), headers=headers["rosa"])).status_code == 404  # not a member
    assert (await client.get(reports_url(reported, report["id"]), headers=headers["ana"])).json()["content"] == report["content"]  # unchanged
    for refused in ("maria", "nobody"):  # admin, pending
        assert (await client.get(reports_url(reported), headers=headers[refused])).status_code == 403
        assert (await client.put(contract_url(reported, report["id"]), headers=headers[refused], json={})).status_code == 403


async def test_only_the_manager_deletes_a_report_and_the_contract_changes_stay(client, people, with_swa, session_factory) -> None:  # noqa: F811
    reported = with_swa
    headers = people["headers"]
    ana = headers["ana"]
    first = (await client.post(reports_url(reported), headers=ana, json={"month_start": JANUARY})).json()
    await client.put(contract_url(reported, first["id"]), headers=ana, json={"revised_contract_amount": 17000, "suspension_days": 2, "extension_days": 5})
    latest = (await client.post(reports_url(reported), headers=ana, json={"month_start": JANUARY})).json()
    for refused in ("juan", "pedro", "maria", "nobody"):  # site engineer, contractor, admin, pending
        assert (await client.delete(reports_url(reported, first["id"]), headers=headers[refused])).status_code == 403, refused
    deleted = await client.delete(reports_url(reported, first["id"]), headers=ana)
    assert (deleted.status_code, deleted.json()) == (200, {"deleted": first["id"]})
    assert (await client.get(reports_url(reported, first["id"]), headers=ana)).status_code == 404
    assert [item["id"] for item in (await client.get(reports_url(reported), headers=ana)).json()] == [latest["id"]]
    assert (await client.delete(reports_url(reported, first["id"]), headers=ana)).status_code == 404
    async with session_factory() as session:
        changes = (await session.execute(select(ContractChange))).scalars().all()
        assert [(c.revised_contract_amount, c.suspension_days, c.extension_days) for c in changes] == [(17000, 2, 5)]  # the history stays
    [(_, actor, target, details)] = await audit_log(session_factory, "monthly_report_deleted")
    assert (actor, target, details["mpr_no"]) == ("ana", first["id"], 1)
    again = (await client.post(reports_url(reported), headers=ana, json={"month_start": JANUARY})).json()
    assert again["content"]["statement"]["revised_contract_amount"] == 17000  # later reports still start from it
