"""Building the saved schedule from the imported item table: unique codes, predecessors, planned
dates from dependencies, Start/Finish columns or the Excel bar chart, and the refusals that tell
the manager what to fix in the file."""

import io
from datetime import date

import pytest
from openpyxl import Workbook
from openpyxl.styles import Color, PatternFill

from rag_backend.services.schedule_build import (
    BASIS_BAR_CHART,
    BASIS_DATES,
    BASIS_DEPENDENCIES,
    build_schedule,
    code_from_item_no,
    letter_code,
)
from rag_backend.services.schedule_import import ScheduleImportError, import_schedule_table

START = date(2025, 3, 28)
HEADER = ["Item No.", "Work Description", "Unit", "Quantity", "(Discounted)\nUnit Cost", "(Discounted)\nContract Amount", "wt%", "No. of Days"]
BAR = PatternFill("solid", fgColor="FF7F7F7F")


def schedule(content: bytes, filename="schedule.csv", start=START):
    return build_schedule(import_schedule_table(filename, content, start), start)


def bar_chart_workbook(periods_row_above=None, periods=None, bars=None, rows=None, weekly=False) -> bytes:
    """Shaped like the contractor's PERT-CPM: the item table, then one time column per period to
    its right (or 4 weekly columns per month under a merged month header), the schedule drawn as
    filled cells, a TOTAL row carrying the monthly accomplishment in the time columns."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "PERT-CPM"
    sheet.append(["REPUBLIC OF THE PHILIPPINES"])
    sheet.append(["Construction of Science Building Phase 1 - Tuguegarao City"])
    periods = periods or ["March 28 - April 30, 2025", "May 1 - May 31, 2025", "June 1 - June 30, 2025", "July 1 - July 31, 2025"]
    width = len(periods) * (4 if weekly else 1)
    if weekly:
        months = []
        for period in periods:
            months += [period, None, None, None]  # merged over its 4 weeks: the value is in the first cell
        sheet.append([None] * len(HEADER) + months)
        sheet.append(HEADER + [None] * width)
        sheet.append([None] * len(HEADER) + ["W1", "W2", "W3", "W4"] * len(periods))  # a sub-header row
    else:
        sheet.append(periods_row_above or [])
        sheet.append(HEADER + periods)
    rows = rows or [
        ["I", "GENERAL REQUIREMENTS", None, None, None, 150000, None, None],
        ["1.1", "Mobilization and demobilization", "lot", 1, 50000, 50000, 0.05, 7],
        ["1.2", "Temporary facilities", "lot", 1, 100000, 100000, 0.10, 45],
        ["II", "EARTHWORKS", None, None, None, 850800, None, None],
        ["2.1", "Excavation", "cu.m", 1200, 350, 420000, 0.42, 60],
        ["2.2", "Backfill and compaction", "cu.m", 800, 538.5, 430800, 0.43, 50],
    ]
    bars = bars or {"1.1": [0], "1.2": [0, 1], "2.1": [1, 2], "2.2": [2, 3]}
    first_time_column = len(HEADER) + 1
    for row in rows:
        sheet.append(row)
        for column in bars.get(row[0], []):
            for week in range(4 if weekly else 1):
                sheet.cell(row=sheet.max_row, column=first_time_column + column * (4 if weekly else 1) + week).fill = BAR
    sheet.append([None, "TOTAL", None, None, None, 1000800, 1, None, 0.08, 0.30, 0.37, 0.25])
    for (cell,) in sheet.iter_rows(min_col=7, max_col=7, min_row=5):
        cell.number_format = "0.00%"
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


# --- Codes ---------------------------------------------------------------------------------------------


def test_codes_come_from_item_numbers_or_letters() -> None:
    assert [code_from_item_no(v) for v in ("1.1", "(a)", "Item 3", "—", None)] == ["1.1", "a", "Item3", "", ""]
    assert [letter_code(n) for n in (0, 25, 26, 701)] == ["A", "Z", "AA", "ZZ"]


def test_duplicate_codes_get_suffixes_and_predecessors_link_to_the_first() -> None:
    content = (
        b"Item No.,Work Description,No. of Days,Predecessor\n"
        b"1.1,Clearing,3,\n"
        b"1.1,Layout,2,\n"       # 2nd 1.1 -> 1.1-1
        b"1.1,Staking,1,\n"      # 3rd 1.1 -> 1.1-2
        b"1.1-1,Fencing,2,\n"    # an item numbered 1.1-1 keeps its code: the suffixes skip it
        b"2,Excavation,5,1.1\n"  # 1.1 is ambiguous: linked to the first occurrence
        b",Hauling,1,2\n"        # no item number: a letter code
    )
    built = schedule(content)
    assert [a.code for a in built.activities] == ["1.1", "1.1-2", "1.1-3", "1.1-1", "2", "A"]
    assert built.renamed_codes == ["1.1 (row 3) became 1.1-2", "1.1 (row 4) became 1.1-3"]
    assert built.activities[4].predecessors == ["1.1"]
    assert built.ambiguous_predecessors == ['Row 6: predecessor "1.1" matches 3 rows; linked to the first (row 2, code 1.1).']
    assert built.activities[5].predecessors == ["2"]


# --- Dates from dependencies ---------------------------------------------------------------------------


def test_a_predecessor_column_gives_cpm_dates_float_and_the_critical_path() -> None:
    content = (
        b"Item No.,Work Description,No. of Days,Depends on,Work Setting\n"
        b"A,Excavation,10,,Outdoor\n"
        b"B,Footings,5,A,outdoor\n"
        b"C,Electrical rough-in,3,A,Indoor\n"
        b"D,Structure complete,0,\"B, C\",\n"
    )
    built = schedule(content, start=date(2026, 1, 5))
    assert built.basis == BASIS_DEPENDENCIES
    by_code = {a.code: a for a in built.activities}
    assert (by_code["A"].planned_start, by_code["A"].planned_finish) == (date(2026, 1, 5), date(2026, 1, 14))
    assert (by_code["C"].planned_start, by_code["C"].total_float, by_code["C"].is_critical) == (date(2026, 1, 15), 2, False)
    assert (by_code["D"].planned_start, by_code["D"].predecessors) == (date(2026, 1, 19), ["B", "C"])
    assert built.critical_path == ["A", "B", "D"]
    assert [a.work_setting for a in built.activities] == ["outdoor", "outdoor", "indoor", None]


def test_unknown_predecessors_and_loops_are_refused() -> None:
    with pytest.raises(ScheduleImportError, match=r'Some predecessors are not other items of the table: row 3 \("9\.9"\)'):
        schedule(b"Item No.,Work Description,No. of Days,Predecessor\n1,Clearing,1,\n2,Excavation,1,9.9\n")
    with pytest.raises(ScheduleImportError, match=r'row 3 \("2" is the row itself\)'):
        schedule(b"Item No.,Work Description,No. of Days,Predecessor\n1,Clearing,1,\n2,Excavation,1,2\n")
    with pytest.raises(ScheduleImportError, match="loop"):
        schedule(b"Item No.,Work Description,No. of Days,Predecessor\n1,A,1,2\n2,B,1,1\n")


# --- Dates from Start/Finish columns -------------------------------------------------------------------


def test_start_and_finish_columns_give_the_dates_without_a_critical_path() -> None:
    content = (
        b"Item No.,Work Description,No. of Days,Start,Finish\n"
        b"1,Clearing,3,2025-03-28,2025-03-30\n"
        b"2,Excavation,10,04/01/2025,\"April 20, 2025\"\n"
    )
    built = schedule(content)
    assert built.basis == BASIS_DATES
    assert [(a.planned_start, a.planned_finish) for a in built.activities] == [
        (date(2025, 3, 28), date(2025, 3, 30)), (date(2025, 4, 1), date(2025, 4, 20))
    ]
    assert built.critical_path is None
    assert [a.total_float for a in built.activities] == [None, None]
    assert built.activities[1].warnings == ["No. of Days is 10, but Start to Finish is 20 days."]


# --- Dates from the Excel bar chart --------------------------------------------------------------------


def test_the_bar_chart_gives_the_dates_from_the_filled_month_columns() -> None:
    built = schedule(bar_chart_workbook(), "pert-cpm.xlsx")
    assert built.basis == BASIS_BAR_CHART
    dates = {a.code: (a.planned_start, a.planned_finish) for a in built.activities}
    assert dates == {
        "1.1": (date(2025, 3, 28), date(2025, 4, 30)),
        "1.2": (date(2025, 3, 28), date(2025, 5, 31)),
        "2.1": (date(2025, 5, 1), date(2025, 6, 30)),
        "2.2": (date(2025, 6, 1), date(2025, 7, 31)),
    }
    assert built.critical_path is None  # no dependencies: not available
    assert all(a.total_float is None and a.is_critical is False for a in built.activities)
    assert [a.work_group for a in built.activities] == ["I GENERAL REQUIREMENTS"] * 2 + ["II EARTHWORKS"] * 2
    assert built.warnings == []


def test_month_headers_merged_over_weekly_columns_are_split_into_weeks() -> None:
    content = bar_chart_workbook(periods=["April 2025", "May 2025", "June 2025", "July 2025"], weekly=True,
                                 bars={"1.1": [0], "1.2": [0, 1], "2.1": [1, 2], "2.2": [2, 3]})
    built = schedule(content, "pert-cpm.xlsx")
    assert built.basis == BASIS_BAR_CHART
    dates = {a.code: (a.planned_start, a.planned_finish) for a in built.activities}
    assert dates["1.1"] == (date(2025, 4, 1), date(2025, 4, 30))
    assert dates["2.2"] == (date(2025, 6, 1), date(2025, 7, 31))


def test_a_bar_covering_part_of_a_merged_month_uses_that_part() -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append([None, None, None, "April 2025", None, None, None])
    sheet.append(["Item No.", "Work Description", "No. of Days", None, None, None, None])
    sheet.append(["1", "Excavation", "8"])
    for column in (5, 6):  # weeks 2 and 3 of April (30 days in 4 columns: 1-7, 8-15, 16-22, 23-30)
        sheet.cell(row=3, column=column).fill = BAR
    buffer = io.BytesIO()
    workbook.save(buffer)
    (activity,) = schedule(buffer.getvalue(), "pert-cpm.xlsx").activities
    assert (activity.planned_start, activity.planned_finish) == (date(2025, 4, 8), date(2025, 4, 22))


def test_theme_coloured_bars_count_and_white_fills_do_not() -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Item No.", "Work Description", "No. of Days", "April 2025", "May 2025", "June 2025"])
    sheet.append(["1", "Excavation", "30"])
    sheet.append(["2", "Footings", "30"])
    sheet.cell(row=2, column=4).fill = PatternFill("solid", fgColor=Color(theme=4, tint=0.4))  # Excel's "Accent 1"
    sheet.cell(row=2, column=5).fill = PatternFill("solid", fgColor=Color(theme=0))  # white background: not a bar
    sheet.cell(row=3, column=5).fill = PatternFill("solid", fgColor=Color(indexed=10))  # a legacy palette colour
    sheet.cell(row=3, column=6).fill = PatternFill("solid", fgColor="FFFFFFFF")  # white: not a bar
    buffer = io.BytesIO()
    workbook.save(buffer)
    first, second = schedule(buffer.getvalue(), "pert-cpm.xlsx").activities
    assert (first.planned_start, first.planned_finish) == (date(2025, 4, 1), date(2025, 4, 30))
    assert (second.planned_start, second.planned_finish) == (date(2025, 5, 1), date(2025, 5, 31))


def test_month_names_without_a_year_count_on_from_the_project_start() -> None:
    content = bar_chart_workbook(periods=["November", "December", "January", "February"])
    dates = {a.code: (a.planned_start, a.planned_finish) for a in schedule(content, "pert-cpm.xlsx", start=date(2025, 11, 3)).activities}
    assert dates["1.1"] == (date(2025, 11, 1), date(2025, 11, 30))
    assert dates["2.2"] == (date(2026, 1, 1), date(2026, 2, 28))


def test_period_headers_written_like_the_contractors_file_are_all_read() -> None:
    """Shaped like the Gents Dormitory PERT-CPM: the period headers in the row under the header,
    dashes with a space on one side only, the month repeated, the year not advanced after
    December, a row of day counts that ends where the chart ends, a cell further right."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(HEADER + ["84 CALENDAR DAYS"])
    # Two columns per period, one for the 21 days of January.
    sheet.append([None] * len(HEADER) + ["October 30, 2025 -November 30, 2025", None, "December 1- December 31, 2025", None, "January 1 -21, 2025"])
    sheet.append([None] * len(HEADER) + ["16", "32", "47", "63", "84"])
    sheet.append(["1", "Mobilization/ Demobilization", "l.s", 1, 50000, 50000, 20, 8])
    sheet.append(["2", "Excavation", "cu.m", 100, 3000, 300000, 30, 31])
    sheet.append(["3", "Painting Works", "sq.m", 100, 5000, 500000, 50, 37])
    for row, columns in ((4, (0, 4)), (5, (1, 2)), (6, (3, 4))):
        for column in columns:
            sheet.cell(row=row, column=len(HEADER) + 1 + column).fill = BAR
    sheet.cell(row=7, column=len(HEADER) + 7, value="Prepared by:")  # beyond the chart
    buffer = io.BytesIO()
    workbook.save(buffer)

    built = schedule(buffer.getvalue(), "pert-cpm.xlsx", start=date(2025, 10, 30))
    assert built.basis == BASIS_BAR_CHART
    first, second, third = built.activities
    assert (first.planned_start, first.planned_finish) == (date(2025, 10, 30), date(2026, 1, 21))
    assert first.warnings == ["The bar is drawn in 2 separate parts (37 bar days, No. of Days 8); the planned % counts only the days of its parts."]
    # The parts are kept (NEW-16): the planned % counts only their days.
    assert first.bar_segments == [(date(2025, 10, 30), date(2025, 11, 14)), (date(2026, 1, 1), date(2026, 1, 21))]
    assert (second.planned_start, second.planned_finish) == (date(2025, 11, 15), date(2025, 12, 15))
    assert second.bar_segments == [(date(2025, 11, 15), date(2025, 12, 15))]  # adjacent columns: one part
    # January is one column wide (the day counts end there), not two like December.
    assert (third.planned_start, third.planned_finish) == (date(2025, 12, 16), date(2026, 1, 21))
    assert second.warnings == third.warnings == []
    assert built.warnings == [
        "The period header “January 1 -21, 2025” comes after December 2025, so it was read as January 2026. Check the year in the file."
    ]
    # The headers as written, with the dates they were read as (saved with the schedule).
    table = import_schedule_table("pert-cpm.xlsx", buffer.getvalue(), date(2025, 10, 30))
    assert [(p.label, p.start, p.end) for p in table.periods] == [
        ("October 30, 2025 -November 30, 2025", date(2025, 10, 30), date(2025, 11, 30)),
        ("December 1- December 31, 2025", date(2025, 12, 1), date(2025, 12, 31)),
        ("January 1 -21, 2025", date(2026, 1, 1), date(2026, 1, 21)),
    ]


def test_a_row_without_a_bar_is_refused_by_row_number() -> None:
    content = bar_chart_workbook(bars={"1.1": [0], "1.2": [0, 1], "2.1": [1, 2]})
    with pytest.raises(ScheduleImportError, match=r"No schedule bar was found on row 10"):
        schedule(content, "pert-cpm.xlsx")


# --- Refusals and warnings -----------------------------------------------------------------------------


def test_a_file_without_dependencies_dates_or_bars_is_refused_with_what_it_needs() -> None:
    with pytest.raises(ScheduleImportError, match=r"needs a Predecessor \(Depends on\) column .* or Start and Finish date columns\. A CSV file has no colours"):
        schedule(b"Item No.,Work Description,No. of Days\n1,Excavation,10\n")
    empty_chart = bar_chart_workbook(bars={"none": [0]})
    with pytest.raises(ScheduleImportError, match="or the schedule bars: filled cells to the right of the item table"):
        schedule(empty_chart, "pert-cpm.xlsx")


def test_missing_or_partial_durations_are_refused_with_the_row_numbers() -> None:
    # Row 4 is in capitals but has a predecessor: an activity missing its days, not a section heading.
    with pytest.raises(ScheduleImportError, match=r"No\. of Days is missing on rows 3, 4\. Enter the number of days in the file"):
        schedule(b"Item No.,Work Description,No. of Days,Predecessor\n1,Clearing,1,\n2,Excavation,,1\n3,FOOTINGS,,1\n")
    with pytest.raises(ScheduleImportError, match=r"whole number from 0 to 3650 \(row 2\)"):
        schedule(b"Item No.,Work Description,No. of Days,Predecessor\n1,Clearing,1.5,\n2,Excavation,1,1\n")


def test_amount_and_weight_problems_are_warnings_and_the_file_amount_is_kept() -> None:
    content = (
        b"Item No.,Work Description,Quantity,Unit Cost,Amount,wt%,No. of Days,Predecessor\n"
        b"1,Excavation,800,538.5,430750,60%,5,\n"
        b"2,Footings,10,100,,30%,5,1\n"
    )
    built = schedule(content)
    assert built.activities[0].amount == 430750
    assert built.activities[0].warnings == ["Amount 430,750.00 is not quantity × unit cost (430,800.00); the file's amount is kept."]
    assert built.activities[1].amount == 1000  # computed when the file has none
    assert built.warnings == ["The wt% column adds up to 90%, not 100%."]
