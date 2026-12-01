"""Importing the item table of a PERT-CPM Excel/CSV file into the Schedule setup editor: the
parser (headers, numbers, section headings, TOTAL rows, predecessors) and the manager-only
preview endpoint, which saves nothing and leaves the stored file unchanged.

maria admin, ana manager, juan/rosa site engineers, pedro contractor.
"""

import hashlib
import io

import pytest
from openpyxl import Workbook
from sqlalchemy import func, select

from rag_backend.database.models import DocumentMetadata, ProjectActivity
from rag_backend.services.schedule_import import MAX_ACTIVITIES, ScheduleImportError, import_schedule_table

from test_pert_cpm_submission import DETAILS, PDF, storage, stored, submit  # noqa: F401
from test_schedule_build import bar_chart_workbook
from test_project_members import create_project, people  # noqa: F401

HEADER = ["Item No.", "Work Description", "Unit", "Quantity", "(Discounted)\nUnit Cost", "(Discounted)\nContract Amount", "wt%", "No. of Days"]


def pert_cpm_workbook(rows=None, header=HEADER, cover_sheet=True, percent_format=True) -> bytes:
    """A workbook shaped like the contractor's PERT-CPM item table: title rows above the header,
    section headings carrying their section total, a Sub-Total and a TOTAL row, wt% as Excel
    percentages and a signature line below the table."""
    workbook = Workbook()
    if cover_sheet:
        workbook.active.title = "Cover"
        workbook.active.append(["Construction of Science Building Phase 1"])
        sheet = workbook.create_sheet("PERT-CPM")
    else:
        sheet = workbook.active
    sheet.append(["REPUBLIC OF THE PHILIPPINES"])
    sheet.append(["Construction of Science Building Phase 1 - Tuguegarao City"])
    sheet.append([])
    sheet.append(header)
    for row in rows if rows is not None else [
        ["I", "GENERAL REQUIREMENTS", None, None, None, 150000, None, None],
        ["1.1", "Mobilization and demobilization", "lot", 1, 50000, 50000, 0.05, 7],
        [1.2, "Temporary facilities", "lot", 1, "100,000.00", "100,000.00", 0.10, 14],
        [None, "Sub-Total", None, None, None, 150000, 0.15, None],
        ["II", "EARTHWORKS", None, None, None, 850800, None, None],
        ["2.1", "Excavation", "cu.m", "1,200.00", 350, 420000, 0.42, 20],
        ["2.2", "Backfill and compaction", "cu.m", 800, 538.5, 430800, 0.43, None],
        [],
        [None, "TOTAL", None, None, None, 1000800, 1, None],
        [None, "Prepared by:"],
    ]:
        sheet.append(row)
    if percent_format:
        for (cell,) in sheet.iter_rows(min_col=7, max_col=7, min_row=5):
            cell.number_format = "0.00%"
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# --- The parser ---------------------------------------------------------------------------------------


def test_it_reads_a_real_looking_pert_cpm_item_table() -> None:
    table = import_schedule_table("pert-cpm.xlsx", pert_cpm_workbook())
    assert table.sheet == "PERT-CPM"  # the first sheet with an item table (not the cover)
    assert table.header_row == 4
    assert table.columns == ["item_no", "description", "unit", "quantity", "unit_cost", "amount", "weight_percent", "duration_days"]
    assert table.has_predecessors is False
    rows = {row.item_no: row for row in table.rows}
    assert list(rows) == ["1.1", "1.2", "2.1", "2.2"]
    mobilization = rows["1.1"]
    assert (mobilization.description, mobilization.unit, mobilization.quantity, mobilization.unit_cost, mobilization.amount) == (
        "Mobilization and demobilization", "lot", 1, 50000, 50000
    )
    assert mobilization.duration_days == 7
    assert mobilization.predecessors == []
    assert rows["1.2"].unit_cost == 100000  # "100,000.00"
    assert rows["2.1"].quantity == 1200  # "1,200.00"
    assert rows["2.2"].duration_days is None  # missing: left for the manager to fill in
    # wt% cells formatted as percentages are read as percent.
    assert [round(row.weight_percent, 6) for row in table.rows] == [5, 10, 42, 43]
    # Section headings fill the work group of the rows below them.
    assert [row.work_group for row in table.rows] == ["I GENERAL REQUIREMENTS"] * 2 + ["II EARTHWORKS"] * 2
    assert [(row.row_number, row.reason) for row in table.skipped] == [(8, "total or subtotal row"), (13, "total or subtotal row")]
    assert table.warnings == []


def test_it_reads_a_csv_with_flexible_headers_numbers_and_predecessors() -> None:
    content = (
        "Schedule of the contractor\r\n"
        "ITEM  NO.,Work  Description,Qty,UNIT,Unit Price,Amount (PHP),Weight (%),Duration (days),Predecessor\r\n"
        "A,SITE WORKS,,,,,,,\r\n"
        '1.1,Site clearing,"1,000.50",sq.m,25,"25,012.50",12.5%,5,\r\n'
        '1.2,Layout and staking,1,lot,"P 5,000",5000,87.5%,3,"1.1"\r\n'
        "1.3,Concrete works,TBD,cu.m,,,,10,\"1.1; 1.2\"\r\n"
        ",Grand Total,,,,\"30,012.50\",100%,,\r\n"
    ).encode("utf-8-sig")
    table = import_schedule_table("schedule.csv", content)
    assert table.sheet is None
    assert table.header_row == 2
    assert table.has_predecessors is True
    first, second, third = table.rows
    assert (first.quantity, first.unit, first.unit_cost, first.amount, first.weight_percent, first.duration_days) == (1000.5, "sq.m", 25, 25012.5, 12.5, 5)
    assert first.work_group == "A SITE WORKS"
    assert first.predecessors == []
    assert second.unit_cost == 5000  # "P 5,000"
    assert second.predecessors == ["1.1"]
    assert third.predecessors == ["1.1", "1.2"]
    assert third.quantity is None
    assert third.notes == ['The quantity "TBD" is not a number.']
    assert [row.reason for row in table.skipped] == ["total or subtotal row"]


def test_missing_columns_are_left_empty() -> None:
    content = b"Item No.,Description,No. of Days\n1,Excavation,10\n2,Footings,\n"
    table = import_schedule_table("schedule.csv", content)
    assert table.columns == ["item_no", "description", "duration_days"]
    assert [(row.item_no, row.duration_days, row.unit, row.amount, row.weight_percent) for row in table.rows] == [
        ("1", 10, None, None, None), ("2", None, None, None, None)
    ]


def test_section_headings_are_told_apart_from_activities_with_missing_data() -> None:
    content = (
        b"Item No.,Work Description,Unit,No. of Days\n"
        b"1,GENERAL REQUIREMENTS,,\n1.1,Mobilization,lot,7\n"
        b"PART B,Structural works,,\n2.1,Footings,,\n"
    )
    table = import_schedule_table("schedule.csv", content)
    assert [(row.item_no, row.work_group) for row in table.rows] == [("1.1", "1 GENERAL REQUIREMENTS"), ("2.1", "PART B Structural works")]


def test_weights_typed_as_fractions_are_read_as_percent() -> None:
    rows = [["1", "Excavation", "cu.m", 10, 100, 1000, 0.25, 5], ["2", "Footings", "cu.m", 10, 300, 3000, 0.75, 5]]
    table = import_schedule_table("pert-cpm.xlsx", pert_cpm_workbook(rows, percent_format=False, cover_sheet=False))
    assert [row.weight_percent for row in table.rows] == [25, 75]


def test_rows_without_a_description_are_reported_not_imported() -> None:
    table = import_schedule_table("schedule.csv", b"Item No.,Work Description,No. of Days\n1,Excavation,10\n2,,4\n,,\n")
    assert [row.item_no for row in table.rows] == ["1"]
    assert [(row.row_number, row.reason) for row in table.skipped] == [(3, "no work description")]


@pytest.mark.parametrize(
    ("filename", "content", "message"),
    [
        ("pert-cpm.pdf", PDF, "PDF files cannot be imported"),
        ("pert-cpm.xls", b"\xd0\xcf\x11\xe0", "Old Excel files (.xls) cannot be read"),
        ("pert-cpm.docx", b"PK", "Only Excel (.xlsx) and CSV files can be imported"),
        ("pert-cpm.xlsx", b"not a workbook", "The Excel file could not be read"),
        ("schedule.csv", b"", "The file is empty"),
        ("schedule.csv", b"Name,Address\nAna,Tuguegarao\n", "No item table was found"),
        ("schedule.csv", b"Item No.,Work Description,No. of Days\n,,\n,TOTAL,\n", "no activity rows"),
    ],
)
def test_unreadable_files_get_a_clear_error(filename: str, content: bytes, message: str) -> None:
    with pytest.raises(ScheduleImportError, match=message.replace("(", r"\(").replace(")", r"\)").replace(".", r"\.")):
        import_schedule_table(filename, content)


def test_too_many_activities_are_refused() -> None:
    lines = ["Item No.,Work Description,No. of Days"] + [f"{n},Activity {n},1" for n in range(MAX_ACTIVITIES + 1)]
    with pytest.raises(ScheduleImportError, match=f"more than {MAX_ACTIVITIES} activities"):
        import_schedule_table("schedule.csv", "\n".join(lines).encode())


# --- The endpoint ---------------------------------------------------------------------------------------


def import_url(project: str) -> str:
    return f"/api/v1/projects/{project}/activities/import"


async def xlsx_project(client, people, code="PRJ-IMP-1") -> str:  # noqa: F811
    """A project whose baseline is the PERT-CPM workbook with its bar chart (test_schedule_build)."""
    response = await submit(client, people["headers"]["ana"], details={**DETAILS, "project_code": code}, filename="pert-cpm.xlsx", content=bar_chart_workbook())
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def counts(session_factory) -> tuple[int, int]:
    async with session_factory() as session:
        total = lambda model: session.execute(select(func.count()).select_from(model))  # noqa: E731
        return (await total(ProjectActivity)).scalar_one(), (await total(DocumentMetadata)).scalar_one()


async def test_the_manager_previews_the_baseline_and_nothing_is_saved(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await xlsx_project(client, people)
    before_files = [hashlib.sha256(content).hexdigest() for content in await stored(storage)]
    before_counts = await counts(session_factory)

    response = await client.post(import_url(project), headers=people["headers"]["ana"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "baseline"
    assert body["filename"] == "pert-cpm.xlsx"
    assert body["import_hash"] == before_files[0]  # the SHA-256 of the stored file
    assert body["basis"] == "bar_chart"
    assert [a["code"] for a in body["activities"]] == ["1.1", "1.2", "2.1", "2.2"]
    first = body["activities"][0]
    assert (first["work_group"], first["planned_start"], first["planned_finish"], first["total_float"]) == (
        "I GENERAL REQUIREMENTS", "2025-03-28", "2025-04-30", None
    )
    assert body["critical_path"] is None
    assert (body["planned_start"], body["planned_finish"]) == ("2025-03-28", "2025-07-31")
    assert [row["reason"] for row in body["skipped"]] == ["total or subtotal row"]

    # A preview only: the activities read at upload are unchanged, no new files or document
    # records, the stored file unchanged.
    assert await counts(session_factory) == before_counts == (4, 1)
    assert [hashlib.sha256(content).hexdigest() for content in await stored(storage)] == before_files
    activities = await client.get(f"/api/v1/projects/{project}/activities", headers=people["headers"]["ana"])
    assert [a["code"] for a in activities.json()["activities"]] == ["1.1", "1.2", "2.1", "2.2"]


async def test_a_chosen_csv_file_is_previewed_without_being_stored(client, people, storage, session_factory) -> None:  # noqa: F811
    project = await xlsx_project(client, people)
    before = await counts(session_factory)
    files_before = len(await stored(storage))
    content = b"Item No.,Work Description,No. of Days,Depends on\nA,Excavation,10,\nB,Footings,5,A\n"
    response = await client.post(import_url(project), headers=people["headers"]["ana"], files={"file": ("revised.csv", content)})
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["source"], body["filename"], body["basis"]) == ("upload", "revised.csv", "dependencies")
    assert [a["predecessors"] for a in body["activities"]] == [[], ["A"]]
    # CPM from the project start (2026-01-05): A 01-05..01-14, B 01-15..01-19, both critical.
    assert [(a["planned_start"], a["planned_finish"], a["is_critical"]) for a in body["activities"]] == [
        ("2026-01-05", "2026-01-14", True), ("2026-01-15", "2026-01-19", True)
    ]
    assert body["critical_path"] == ["A", "B"]
    assert body["import_hash"] == hashlib.sha256(content).hexdigest()
    assert await counts(session_factory) == before
    assert len(await stored(storage)) == files_before


async def test_only_managers_may_import(client, people, storage) -> None:  # noqa: F811
    project = await xlsx_project(client, people)
    for username in ("maria", "juan", "pedro"):
        response = await client.post(import_url(project), headers=people["headers"][username])
        assert response.status_code == 403, username


async def test_pdf_baselines_and_projects_without_a_baseline_cannot_be_imported(client, people, storage) -> None:  # noqa: F811
    response = await submit(client, people["headers"]["ana"], details={**DETAILS, "project_code": "PRJ-PDF-1"})
    assert response.status_code == 201, response.text
    pdf_project = response.json()["id"]
    response = await client.post(import_url(pdf_project), headers=people["headers"]["ana"])
    assert response.status_code == 422
    assert "PDF files cannot be imported" in response.json()["detail"]

    no_baseline = await create_project(client, people["headers"]["ana"], "PRJ-NONE-1")
    response = await client.post(import_url(no_baseline), headers=people["headers"]["ana"])
    assert response.status_code == 409

    response = await client.post(import_url("00000000-0000-4000-8000-000000000000"), headers=people["headers"]["ana"])
    assert response.status_code == 404


async def test_an_unreadable_chosen_file_gets_a_clear_error(client, people, storage) -> None:  # noqa: F811
    project = await xlsx_project(client, people)
    response = await client.post(import_url(project), headers=people["headers"]["ana"], files={"file": ("notes.txt", b"hello")})
    assert response.status_code == 422
    assert "Only Excel (.xlsx) and CSV files can be imported" in response.json()["detail"]
    response = await client.post(import_url(project), headers=people["headers"]["ana"], files={"file": ("plan.xlsx", b"not a zip")})
    assert response.status_code == 400  # the upload checks refuse content that is not .xlsx
    # A table without dependencies, dates or bars: refused with what the file needs.
    response = await client.post(import_url(project), headers=people["headers"]["ana"], files={"file": ("plan.csv", b"Item No.,Work Description,No. of Days\n1,Excavation,10\n")})
    assert response.status_code == 422
    assert "The planned dates could not be found in the file" in response.json()["detail"]
