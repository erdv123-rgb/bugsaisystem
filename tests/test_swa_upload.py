"""The SWA the manager uploads as Excel: both official layouts read (merged headers, %-formatted
cells, the reporting period's last day), every value kept exactly as encoded (a blank "To Date"
stays blank, nothing is computed), an SWA without a printed total refused, the checks against the
PERT-CPM bill (warnings), progress taking the SWA as the only actual, and the API (preview, save,
list, delete, managers only).

The API tests use the project of test_progress_api (start 2026-01-05; A1 "Excavation for footings"
10 days, 50 cu.m.; B2 5 days; no amounts, so weighted by duration: A1 2/3, B2 1/3).
"""

import io
from datetime import date

import openpyxl
import pytest
from sqlalchemy import select

from conftest import audit_log
from rag_backend.database.models import StoredFile
from rag_backend.services.boq import BoqItem
from rag_backend.services.swa_excel import NO_TOTAL, SwaExcelError, activity_shares, build_content, read_swa_excel

from test_daily_logbooks import model, project_id, storage  # noqa: F401
from test_progress_api import progress_url, setup  # noqa: F401
from test_project_members import people  # noqa: F401

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def gents_workbook(items: list[tuple], *, total: float | None = None, period: str | None = "January 1-31, 2026") -> bytes:
    """An SWA in the "Quantity of Work / Revised Quantity / PHYSICAL / FINANCIAL / Weighted
    Percentage" layout. items: (item no., description, quantity, unit, revised quantity, amount,
    weight fraction, previous qty, this period qty, to date qty or None). The Manager's encoded
    weighted % to date (Wt.% x to date / quantity) is written when "to date" is; total: the printed
    total accomplishment to date (None: not encoded)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "SWA"
    ws["A1"] = "STATEMENT OF WORK ACCOMPLISHED"
    ws["A3"], ws["B3"] = "Project Title:", "School Building"
    if period:
        ws["A5"], ws["B5"] = "Reporting Period:", period
    head = ["Item No.", "Description of Work", "Quantity of Work Unit", None, "Revised Quantity as per V.O 2", "Contract Unit Cost",
            "Amount (P)", "Revised Contract Amount", "% Total", "ACCOMPLISHMENT", *[None] * 8, "Remarks"]
    for column, value in enumerate(head, 1):
        ws.cell(7, column, value)
    for column, value in zip((10, 13, 16), ("PHYSICAL", "FINANCIAL", "Weighted Percentage")):
        ws.cell(8, column, value)
    for column, value in enumerate(["Previous", "This Period", "To Date"] * 3, 10):
        ws.cell(9, column, value)
    for cells in ("A7:A9", "B7:B9", "C7:D9", "E7:E9", "F7:F9", "G7:G9", "H7:H9", "I7:I9", "J7:R7", "J8:L8", "M8:O8", "P8:R8", "S7:S9"):
        ws.merge_cells(cells)
    ws.cell(10, 2, "PART I. EARTHWORKS")
    row = 11
    for item_no, description, quantity, unit, revised, amount, weight, previous, this, to_date in items:
        weighted = weight * 100 * to_date / quantity if to_date is not None and quantity else None
        values = [item_no, description, quantity, unit, revised, amount / quantity if quantity else amount, amount, amount, weight,
                  previous, this if this else "-", to_date, None, None, None, None, None, weighted, "On-Going"]
        for column, value in enumerate(values, 1):
            cell = ws.cell(row, column, value)
            if column == 9:
                cell.number_format = "0.00%"
        row += 1
    if total is not None:
        ws.cell(row, 7, sum(item[5] for item in items))
        ws.cell(row, 18, total)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def ladies_workbook() -> bytes:
    """An SWA in the "Unit | Quantity | Total Contract Cost | Wt. # | ACTUAL QTY. / ACTUAL
    ACCOMPLISHMENT (%) / COST" layout, with the TOTAL ACCOMPLISHMENT rows."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A2"], ws["F2"] = "Reporting Period:", "March 1-31, 2026"
    ws.cell(4, 3, "ORIGINAL CONTRACT/ COST PROGRAM")
    ws.cell(4, 7, "ACTUAL QTY. ACCOMPLISHMENT")
    ws.cell(4, 10, "ACTUAL ACCOMPLISHMENT (%)")
    ws.cell(4, 14, "COST")
    for cells in ("C4:F4", "G4:I4", "J4:M4", "N4:Q4"):
        ws.merge_cells(cells)
    for column, value in enumerate(["Item No.", "Description", "Unit", "Quantity", "Total Contract Cost", "Wt. #", "Previous", "This Period",
                                    "To date", "Previous", "This Period", "To date", "Bal. to Date", "Previous", "This Period", "To date",
                                    "Bal. to Date"], 1):
        ws.cell(5, column, value)
    ws.cell(6, 1, "PART I.")
    ws.cell(6, 2, "OTHER GENERAL REQUIREMENTS")
    rows = [("A1", "Excavation", "cu.m.", 50, 7500, 0.75, 10, 5, 15), ("B2", "Plastering", "l.s", 1, 2500, 0.25, 0, 1, None)]
    for index, (item_no, description, unit, quantity, amount, weight, previous, this, to_date) in enumerate(rows, 7):
        for column, value in enumerate([item_no, description, unit, quantity, amount, weight, previous, this, to_date], 1):
            cell = ws.cell(index, column, value)
            if column == 6:
                cell.number_format = "0.00%"
    ws.cell(9, 1, "TOTAL")
    ws.cell(9, 5, 10000)
    ws.cell(10, 14, "TOTAL ACCOMPLISHMENT TO DATE (%)")
    ws.cell(10, 17, 0.475).number_format = "0.000%"
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


BILL = [BoqItem("A1", "Excavation", "cu.m.", 50, 150, 7500, "A1"), BoqItem("B2", "Plastering", "l.s", 1, 2500, 2500, "B2")]


def test_the_v_o_layout_is_read_with_merged_headers_and_percent_cells() -> None:
    read = read_swa_excel(gents_workbook([
        ("A1", "Excavation", 50, "cu.m.", 50, 7500, 0.75, 10, 5, 15),
        ("B2", "Plastering", 1, "l.s", 1, 2500, 0.25, 0, 1, 1),
    ], total=47.5))
    assert read.detected["as_of"] == "2026-01-31" and read.detected["project_title"] == "School Building"
    assert [(item.kind, item.item_no or item.description) for item in read.items] == [("group", "PART I. EARTHWORKS"), ("item", "A1"), ("item", "B2")]
    assert read.items[1].values["weight"] == pytest.approx(75)  # a %-formatted cell is read as shown
    content = build_content(read, date(2026, 1, 31), BILL, None, None)
    a1, b2 = (row for row in content["rows"] if row["kind"] == "item")
    assert a1["qty"] == {"previous": 10, "this_period": 5, "to_date": 15, "balance": None}
    assert (a1["weight"], a1["amount"], a1["unit_cost"], a1["percent"]["to_date"]) == (75, 7500, 150, 22.5)  # as encoded
    assert a1["percent_done"] == pytest.approx(30)  # its weighted 22.5% of its Wt. 75%
    assert (content["computed"]["actual_percent"], content["computed"]["actual_from"]) == (47.5, "printed_total")
    assert content["computed"]["total_contract_amount"] == 10000  # the printed total row
    assert [check["code"] for check in content["checks"]] == []
    assert activity_shares(content, BILL) == {"A1": pytest.approx(30), "B2": pytest.approx(100)}


def test_blank_cells_stay_blank_and_nothing_is_computed() -> None:
    read = read_swa_excel(gents_workbook([
        ("A1", "Excavation", 50, "cu.m.", 50, 7500, 0.75, 10, 5, None),  # To Date and the weighted % left blank
        ("B2", "Plastering", 1, "l.s", 1, 2500, 0.25, 0, 1, 1),
    ], total=47.5))
    content = build_content(read, date(2026, 1, 31), BILL, None, None)
    a1, b2 = (row for row in content["rows"] if row["kind"] == "item")
    assert a1["qty"]["to_date"] is None and a1["percent"]["to_date"] is None and a1["percent_done"] is None  # not previous + this period
    assert content["computed"]["actual_percent"] == 47.5  # the printed total, even though the items add up to 25
    codes = {check["code"]: check["level"] for check in content["checks"]}
    assert codes == {"no_item_percent": "warning", "printed_total": "warning"}
    assert activity_shares(content, BILL) == {"B2": pytest.approx(100)}  # A1 keeps its previous SWA's %


def test_an_swa_without_a_printed_total_is_refused() -> None:
    content = build_content(read_swa_excel(gents_workbook([("A1", "Excavation", 50, "cu.m.", 50, 7500, 1.0, 0, 5, 5)])), date(2026, 1, 31), BILL, None, None)
    assert content["computed"]["actual_percent"] is None  # never computed from the quantities
    [error] = [check for check in content["checks"] if check["level"] == "error"]
    assert error["code"] == "no_total" and error["message"] == NO_TOTAL and "Encode the TOTAL ACCOMPLISHMENT TO DATE" in NO_TOTAL


def test_the_original_layout_is_read_with_its_total_rows() -> None:
    read = read_swa_excel(ladies_workbook())
    assert read.detected["as_of"] == "2026-03-31"
    assert [item.item_no for item in read.items if item.kind == "item"] == ["A1", "B2"]
    assert read.printed["total_to_date"] == pytest.approx(47.5)
    content = build_content(read, date(2026, 3, 31), BILL, None, None)
    assert content["computed"]["actual_percent"] == pytest.approx(47.5)


def test_the_checks() -> None:
    read = read_swa_excel(gents_workbook([("X1", "Other work", 10, "sets", 10, 1000, 1.0, 0, 20, 20)], total=99.0))
    content = build_content(read, date(2026, 1, 31), BILL, None, None)
    codes = {check["code"]: check["level"] for check in content["checks"]}
    assert codes["wrong_project"] == "error"  # none of the PERT-CPM's items
    assert {"over_quantity", "printed_total", "not_in_bill", "missing_from_swa"} <= set(codes)
    assert {code for code, level in codes.items() if level == "warning"} >= {"over_quantity", "printed_total", "not_in_bill", "missing_from_swa"}
    previous = build_content(read_swa_excel(gents_workbook([("A1", "Excavation", 50, "cu.m.", 50, 7500, 1.0, 0, 12, 12)])), date(2025, 12, 31), BILL, None, None)
    later = build_content(read_swa_excel(gents_workbook([("A1", "Excavation", 50, "cu.m.", 50, 7500, 1.0, 10, 5, 15)])), date(2026, 1, 31), BILL, None, previous)
    assert any(check["code"] == "previous_changed" and "12.00" in check["message"] for check in later["checks"])
    with pytest.raises(SwaExcelError, match="Excel"):
        read_swa_excel(b"%PDF-1.4")
    sheet = openpyxl.Workbook()
    sheet.active["A1"] = "Not an SWA"
    buffer = io.BytesIO()
    sheet.save(buffer)
    with pytest.raises(SwaExcelError, match="SWA table was not found"):
        read_swa_excel(buffer.getvalue())


# --- The API -----------------------------------------------------------------------------------------


def swa_url(project: str, *parts: str) -> str:
    return "/".join([f"/api/v1/projects/{project}/swa", *parts])


def upload_file(content: bytes, **data):
    return {"files": {"file": ("SWA January 2026.xlsx", content, XLSX)}, "data": data}


async def test_the_manager_uploads_the_swa_and_progress_takes_it(client, people, setup, storage, session_factory) -> None:  # noqa: F811
    """The SWA is the only actual: A1's encoded 22.5% of its Wt. 75% is 30%, the project 22.5%."""
    project, _ = setup
    ana = people["headers"]["ana"]
    content = gents_workbook([("A1", "Excavation", 50, "cu.m.", 50, 7500, 0.75, 10, 5, 15), ("B2", "Pouring", 1, "l.s", 1, 2500, 0.25, 0, 0, 0)], total=22.5)
    before = (await client.get(progress_url(project, "2026-01-31"), headers=ana)).json()
    assert before["swa"] is None and before["actual_percent"] == 0  # no SWA yet

    preview = await client.post(swa_url(project, "preview"), headers=ana, **upload_file(content))
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert (body["as_of"], body["can_save"], body["computed"]["actual_percent"]) == ("2026-01-31", True, 22.5)
    assert body["planned_percent"] == 100 and [item["item_no"] for item in body["items"]] == ["A1", "B2"]
    assert any(check["code"] == "no_logbook_work" for check in body["checks"])  # A1 progressed with no approved site-log line

    tampered = await client.post(swa_url(project), headers=ana, **upload_file(content, file_hash="0" * 64))
    assert tampered.status_code == 409
    saved = await client.post(swa_url(project), headers=ana, **upload_file(content, file_hash=body["file_hash"]))
    assert saved.status_code == 201, saved.text
    assert (saved.json()["as_of"], saved.json()["actual_percent"]) == ("2026-01-31", 22.5)
    assert [item["as_of"] for item in (await client.get(swa_url(project), headers=ana)).json()] == ["2026-01-31"]

    progress = (await client.get(progress_url(project, "2026-01-31"), headers=ana)).json()
    assert progress["swa"] == {"as_of": "2026-01-31", "actual_percent": 22.5, "filename": "SWA January 2026.xlsx"}
    assert progress["actual_percent"] == 22.5 and progress["slippage"] == pytest.approx(22.5 - progress["planned_percent"])
    a1 = next(row for row in progress["activities"] if row["code"] == "A1")
    assert (a1["actual_percent"], a1["work_days"]) == (30, 0)  # the SWA's 15 of 50 cu.m.; no site-log day
    assert (await client.get(progress_url(project, "2026-01-30"), headers=ana)).json()["swa"] is None  # only from its date

    recorded = await audit_log(session_factory, "swa_uploaded")
    assert [(actor, details["as_of"]) for _, actor, _, details in recorded] == [("ana", "2026-01-31")]
    deleted = await client.delete(swa_url(project, saved.json()["id"]), headers=ana)
    assert deleted.status_code == 200
    assert (await client.get(progress_url(project, "2026-01-31"), headers=ana)).json()["swa"] is None


async def test_only_the_manager_uploads_and_an_swa_of_another_project_is_refused(client, people, setup, storage) -> None:  # noqa: F811
    project, _ = setup
    content = gents_workbook([("X1", "Other", 10, "sets", 10, 1000, 1.0, 0, 5, 5)], total=50.0)
    for username in ("juan", "pedro"):
        assert (await client.post(swa_url(project, "preview"), headers=people["headers"][username], **upload_file(content))).status_code == 403
        assert (await client.get(swa_url(project), headers=people["headers"][username])).status_code == 403
    ana = people["headers"]["ana"]
    preview = (await client.post(swa_url(project, "preview"), headers=ana, **upload_file(content))).json()
    assert preview["can_save"] is False and any(check["code"] == "wrong_project" for check in preview["checks"])
    refused = await client.post(swa_url(project), headers=ana, **upload_file(content, file_hash=preview["file_hash"]))
    assert refused.status_code == 422 and "Check that the SWA is for this project" in refused.json()["detail"]
    no_date = gents_workbook([("A1", "Excavation", 50, "cu.m.", 50, 7500, 1.0, 0, 5, 5)], period=None)
    assert "reporting date" in (await client.post(swa_url(project, "preview"), headers=ana, **upload_file(no_date))).json()["detail"]
    dated = await client.post(swa_url(project, "preview"), headers=ana, **upload_file(no_date, as_of="2026-01-20"))
    assert dated.status_code == 200 and dated.json()["as_of"] == "2026-01-20"
    future = await client.post(swa_url(project, "preview"), headers=ana, **upload_file(no_date, as_of="2999-01-01"))
    assert future.status_code == 422


# --- One workbook updated every month ---------------------------------------------------------------


def monthly_workbook(months: list[tuple[str, str, float, float]]) -> bytes:
    """The office's one SWA workbook with a sheet per month: (sheet, reporting period, A1 previous
    qty, A1 this period qty); the first month's sheet is first."""
    wb = openpyxl.load_workbook(io.BytesIO(gents_workbook([("A1", "Excavation", 50, "cu.m.", 50, 7500, 1.0, 0, 0, 0)])))
    template = wb.active
    for name, period, previous, this in months:
        ws = wb.copy_worksheet(template)
        ws.title = name
        ws["B5"] = period
        ws.cell(11, 10, previous)
        ws.cell(11, 11, this)
        ws.cell(11, 12, previous + this)
        ws.cell(11, 18, (previous + this) / 50 * 100)  # the encoded weighted % to date (Wt. 100%)
        ws.cell(12, 7, 7500)  # the TOTAL row with the printed total accomplishment to date
        ws.cell(12, 18, (previous + this) / 50 * 100)
    wb.remove(template)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


MONTHS_BOOK = [("Jan", "January 1-31, 2026", 0, 10), ("Feb", "February 1-28, 2026", 10, 5), ("Mar", "March 1-31, 2026", 15, 5)]


def test_a_workbook_with_a_sheet_per_month_reads_the_latest_month_or_the_one_asked_for() -> None:
    content = monthly_workbook(MONTHS_BOOK)
    latest = read_swa_excel(content)
    assert (latest.sheet, latest.detected["as_of"]) == ("Mar", "2026-03-31")
    assert latest.sheets == [("Jan", "2026-01-31"), ("Feb", "2026-02-28"), ("Mar", "2026-03-31")]
    assert read_swa_excel(content, as_of="2026-02-28").sheet == "Feb"  # the date the manager entered
    assert read_swa_excel(content, as_of="2026-02-15").sheet == "Feb"  # else the sheet of that date's month
    assert read_swa_excel(content, sheet="Jan").sheet == "Jan"  # the sheet the manager picked
    assert read_swa_excel(content, sheet="Jan", as_of="2026-03-31").sheet == "Jan"  # the pick wins
    with pytest.raises(SwaExcelError, match='"Summary" has no SWA table'):
        read_swa_excel(content, sheet="Summary")
    one = read_swa_excel(gents_workbook([("A1", "Excavation", 50, "cu.m.", 50, 7500, 1.0, 0, 5, 5)]))
    assert (one.sheet, one.sheets) == ("SWA", [("SWA", "2026-01-31")])  # one sheet updated in place: as before


async def test_the_monthly_workbook_is_uploaded_each_month_and_a_month_saved_again_replaces_it(client, people, setup, storage) -> None:  # noqa: F811
    project, _ = setup
    ana = people["headers"]["ana"]
    content = monthly_workbook(MONTHS_BOOK[:1])

    async def save(content: bytes, **data) -> dict:
        preview = await client.post(swa_url(project, "preview"), headers=ana, **upload_file(content, **data))
        assert preview.status_code == 200, preview.text
        saved = await client.post(swa_url(project), headers=ana, **upload_file(content, file_hash=preview.json()["file_hash"], **data))
        assert saved.status_code == 201, saved.text
        return preview.json()

    january = await save(content)
    assert (january["sheet"], january["as_of"], january["replaces"]) == ("Jan", "2026-01-31", [])
    # February: the same workbook, a sheet added; the latest month is read, January's "to date" is its "previous".
    february = await save(monthly_workbook(MONTHS_BOOK[:2]))
    assert (february["sheet"], february["as_of"], february["replaces"]) == ("Feb", "2026-02-28", [])
    assert [sheet["name"] for sheet in february["sheets"]] == ["Jan", "Feb"]
    assert not any(check["code"] == "previous_changed" for check in february["checks"])
    # February corrected and uploaded again: it replaces February's SWA (no second SWA of that date).
    corrected = monthly_workbook([MONTHS_BOOK[0], ("Feb", "February 1-28, 2026", 10, 8)])
    again = await save(corrected)
    assert [item["as_of"] for item in again["replaces"]] == ["2026-02-28"]
    listed = (await client.get(swa_url(project), headers=ana)).json()
    assert [(item["as_of"], item["actual_percent"]) for item in listed] == [("2026-02-28", 36.0), ("2026-01-31", 20.0)]
    # An older month's sheet picked from the same workbook: January is replaced too.
    picked = await save(corrected, sheet="Jan")
    assert (picked["sheet"], picked["as_of"], len(picked["replaces"])) == ("Jan", "2026-01-31", 1)
    assert len((await client.get(swa_url(project), headers=ana)).json()) == 2


async def test_an_swa_without_its_total_cannot_be_saved(client, people, setup, storage) -> None:  # noqa: F811
    project, _ = setup
    ana = people["headers"]["ana"]
    content = gents_workbook([("A1", "Excavation", 50, "cu.m.", 50, 7500, 0.75, 10, 5, 15), ("B2", "Pouring", 1, "l.s", 1, 2500, 0.25, 0, 0, 0)])
    preview = (await client.post(swa_url(project, "preview"), headers=ana, **upload_file(content))).json()
    assert preview["can_save"] is False and preview["computed"]["actual_percent"] is None
    refused = await client.post(swa_url(project), headers=ana, **upload_file(content, file_hash=preview["file_hash"]))
    assert refused.status_code == 422 and refused.json()["detail"] == NO_TOTAL
    assert (await client.get(swa_url(project), headers=ana)).json() == []


async def test_a_saved_swa_opens_with_its_checks_and_items(client, people, setup, storage) -> None:  # noqa: F811
    project, _ = setup
    ana = people["headers"]["ana"]
    content = gents_workbook([("A1", "Excavation", 50, "cu.m.", 50, 7500, 0.75, 10, 5, 15), ("B2", "Pouring", 1, "l.s", 1, 2500, 0.25, 0, 0, 0)], total=22.5)
    preview = (await client.post(swa_url(project, "preview"), headers=ana, **upload_file(content))).json()
    saved = (await client.post(swa_url(project), headers=ana, **upload_file(content, file_hash=preview["file_hash"]))).json()
    opened = await client.get(swa_url(project, saved["id"]), headers=ana)
    assert opened.status_code == 200, opened.text
    body = opened.json()
    assert (body["id"], body["sheet"], body["computed"]["actual_percent"], body["planned_percent"]) == (saved["id"], "SWA", 22.5, 100)
    assert [item["item_no"] for item in body["items"]] == ["A1", "B2"] and body["checks"] == preview["checks"]
    assert (await client.get(swa_url(project, saved["id"]), headers=people["headers"]["juan"])).status_code == 403
    assert (await client.get(swa_url(project, "00000000-0000-0000-0000-000000000000"), headers=ana)).status_code == 404


async def test_the_swa_excel_is_kept_downloaded_and_removed_with_its_swa(client, people, setup, storage) -> None:  # noqa: F811
    project, _ = setup
    ana = people["headers"]["ana"]
    async def swa_files() -> list[str]:
        """The upload ids of the stored SWA files (not the PERT-CPM)."""
        async with storage.session_factory() as session:
            keys = (await session.execute(select(StoredFile.storage_key).where(StoredFile.storage_key.like("swa_upload/%")))).scalars()
            return [key.removeprefix("swa_upload/").removesuffix(".xlsx") for key in keys]

    content = monthly_workbook(MONTHS_BOOK[:1])
    preview = (await client.post(swa_url(project, "preview"), headers=ana, **upload_file(content))).json()
    assert await swa_files() == []  # a preview keeps nothing
    saved = (await client.post(swa_url(project), headers=ana, **upload_file(content, file_hash=preview["file_hash"]))).json()
    assert saved["has_file"] is True and await swa_files() == [saved["id"]]

    download = await client.get(swa_url(project, saved["id"], "file"), headers=ana)
    assert download.status_code == 200 and download.content == content
    assert download.headers["content-disposition"].startswith("attachment") and "SWA%20January%202026.xlsx" in download.headers["content-disposition"]
    assert (await client.get(swa_url(project, saved["id"], "file"), headers=people["headers"]["juan"])).status_code == 403

    # Saved again for the same date: the new file replaces the old one.
    again = (await client.post(swa_url(project), headers=ana, **upload_file(content, file_hash=preview["file_hash"]))).json()
    assert await swa_files() == [again["id"]]
    assert (await client.delete(swa_url(project, again["id"]), headers=ana)).status_code == 200
    assert await swa_files() == []
