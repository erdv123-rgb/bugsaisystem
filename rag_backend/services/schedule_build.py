"""Turns the item table read from a PERT-CPM Excel/CSV file (schedule_import) into the project's
schedule, exactly as it will be saved: there is no editing step, so everything comes from the file.

Codes: from the Item No. (A, B, C... when there is none). A code that repeats is made unique: the
first keeps it, the 2nd, 3rd... get -1, -2... A predecessor that names a repeated item links to
its first occurrence; both are reported.

Planned dates, in this order:
1. "dependencies": a Predecessor column with at least one entry -> CPM from the No. of Days and
   the project start date (as before); float and the critical path are known.
2. "dates": Start and Finish columns.
3. "bar_chart" (Excel): each row's bar in the time columns under the period headers.
Otherwise the import is refused, saying what the file needs. Without dependencies, float and the
critical path are not available. A row without a whole No. of Days is refused (by row number), so
the file is corrected and imported again.
"""

import re
from dataclasses import dataclass, field
from datetime import date

from rag_backend.services.pert_cpm import ScheduleError, ScheduleInput, compute_cpm, planned_dates
from rag_backend.services.schedule_import import ImportedTable, ScheduleImportError

BASIS_DEPENDENCIES = "dependencies"
BASIS_DATES = "dates"
BASIS_BAR_CHART = "bar_chart"
# The stored ProjectActivity.source of each basis.
SOURCE_BY_BASIS = {BASIS_DEPENDENCIES: "import_cpm", BASIS_DATES: "import_dates", BASIS_BAR_CHART: "import_bars"}

MAX_CODE_LENGTH = 20
MAX_DURATION_DAYS = 3650
_LISTED_ROWS = 10
WEIGHT_TOLERANCE = 0.5


@dataclass
class ScheduledActivity:
    row_number: int
    code: str
    item_no: str | None
    work_group: str | None
    description: str
    unit: str | None
    quantity: float | None
    unit_cost: float | None
    amount: float | None
    weight_percent: float | None
    duration_days: int
    predecessors: list[str]
    work_setting: str | None
    planned_start: date
    planned_finish: date
    total_float: int | None  # None: no dependencies, so float is not available
    is_critical: bool
    warnings: list[str] = field(default_factory=list)
    # The bar's parts when the dates come from the bar chart (first and last day of each), else None.
    bar_segments: list[tuple[date, date]] | None = None


@dataclass
class ImportedSchedule:
    basis: str
    activities: list[ScheduledActivity]
    renamed_codes: list[str]
    ambiguous_predecessors: list[str]
    warnings: list[str]
    critical_path: list[str] | None  # None: not available (no dependencies)


def code_from_item_no(item_no: str | None) -> str:
    """"1.1" stays, "(a)" -> "a", "Item 3" -> "Item3"; "" when nothing usable is left."""
    code = re.sub(r"[^A-Za-z0-9._-]", "", item_no or "")
    return re.sub(r"^[^A-Za-z0-9]+", "", code)[:MAX_CODE_LENGTH]


def letter_code(index: int) -> str:
    """A, B, ... Z, AA, AB, ..."""
    code, n = "", index + 1
    while n > 0:
        n, rest = divmod(n - 1, 26)
        code = chr(65 + rest) + code
    return code


def _rows(numbers: list[int]) -> str:
    listed = ", ".join(str(n) for n in numbers[:_LISTED_ROWS])
    more = f" and {len(numbers) - _LISTED_ROWS} more" if len(numbers) > _LISTED_ROWS else ""
    return f"{'row' if len(numbers) == 1 else 'rows'} {listed}{more}"


def _unique_codes(table: ImportedTable) -> tuple[list[str], list[str]]:
    """Each row's code and the renamed ones ("1.1 (row 9) became 1.1-1")."""
    bases = [code_from_item_no(row.item_no) for row in table.rows]
    taken = {code for code in bases if code}
    letter = 0
    for index, code in enumerate(bases):
        if not code:
            while letter_code(letter) in taken:
                letter += 1
            bases[index] = letter_code(letter)
            taken.add(bases[index])
    codes: list[str] = []
    renamed: list[str] = []
    seen: dict[str, int] = {}
    for row, base in zip(table.rows, bases):
        if base not in seen:
            seen[base] = 0
            codes.append(base)
            continue
        while True:
            seen[base] += 1
            suffix = f"-{seen[base]}"
            code = base[: MAX_CODE_LENGTH - len(suffix)] + suffix
            if code not in taken:
                break
        taken.add(code)
        codes.append(code)
        renamed.append(f"{base} (row {row.row_number}) became {code}")
    return codes, renamed


def _predecessor_codes(table: ImportedTable, codes: list[str]) -> tuple[list[list[str]], list[str], list[str]]:
    """Each row's predecessors as codes, the ambiguous references, and the unknown ones."""
    by_reference: dict[str, list[int]] = {}
    for index, row in enumerate(table.rows):
        for reference in {row.item_no, code_from_item_no(row.item_no)} - {None, ""}:
            by_reference.setdefault(reference, []).append(index)
    first_code = {codes[index]: index for index in range(len(codes))}
    result, ambiguous, unknown = [], [], []
    for index, row in enumerate(table.rows):
        linked: list[str] = []
        for reference in row.predecessors:
            matches = by_reference.get(reference) or by_reference.get(code_from_item_no(reference))
            if matches:
                target = codes[matches[0]]
                if len(set(matches)) > 1:
                    ambiguous.append(
                        f'Row {row.row_number}: predecessor "{reference}" matches {len(set(matches))} rows; '
                        f"linked to the first (row {table.rows[matches[0]].row_number}, code {target})."
                    )
            elif reference in first_code:
                target = reference
            else:
                unknown.append(f'row {row.row_number} ("{reference}")')
                continue
            if target == codes[index]:
                unknown.append(f'row {row.row_number} ("{reference}" is the row itself)')
            elif target not in linked:
                linked.append(target)
        result.append(linked)
    return result, ambiguous, unknown


def _durations(table: ImportedTable) -> list[int]:
    missing = [row.row_number for row in table.rows if row.duration_days is None]
    if missing:
        raise ScheduleImportError(
            f"No. of Days is missing on {_rows(missing)}. Enter the number of days in the file and import it again."
        )
    bad = [
        row.row_number for row in table.rows
        if not float(row.duration_days).is_integer() or not 0 <= row.duration_days <= MAX_DURATION_DAYS  # type: ignore[arg-type]
    ]
    if bad:
        raise ScheduleImportError(
            f"No. of Days must be a whole number from 0 to {MAX_DURATION_DAYS} ({_rows(bad)}). Correct the file and import it again."
        )
    return [int(row.duration_days) for row in table.rows]  # type: ignore[arg-type]


def _needs_dates_message(table: ImportedTable) -> str:
    excel = table.sheet is not None
    options = "a Predecessor (Depends on) column next to the No. of Days, or Start and Finish date columns"
    if excel:
        options += (
            ', or the schedule bars: filled cells to the right of the item table under period headers such as '
            '"March 28 - April 30, 2025", "April 2025" or real dates'
        )
    note = "" if excel else " A CSV file has no colours, so it cannot carry the bar chart."
    return f"The planned dates could not be found in the file. It needs {options}.{note}"


def build_schedule(table: ImportedTable, project_start: date) -> ImportedSchedule:
    """The schedule to preview and save, or ScheduleImportError saying what to fix in the file."""
    durations = _durations(table)
    codes, renamed = _unique_codes(table)
    predecessors, ambiguous, unknown = _predecessor_codes(table, codes)

    timings = None
    if any(row.predecessors for row in table.rows):
        basis = BASIS_DEPENDENCIES
        if unknown:
            raise ScheduleImportError(
                f"Some predecessors are not other items of the table: {', '.join(unknown[:_LISTED_ROWS])}. "
                "Correct the Predecessor column and import the file again."
            )
        try:
            result = compute_cpm([ScheduleInput(code, days, tuple(links)) for code, days, links in zip(codes, durations, predecessors)])
        except ScheduleError as error:
            raise ScheduleImportError(f"{error} Correct the Predecessor column and import the file again.") from None
        timings = result.timings
        dates = [planned_dates(project_start, timings[code]) for code in codes]
        critical = [code for code in result.order if timings[code].critical]
        critical_path: list[str] | None = sorted(critical, key=lambda code: (timings[code].es, result.order.index(code)))
    elif "start" in table.columns and "finish" in table.columns:
        basis = BASIS_DATES
        missing = [row.row_number for row in table.rows if row.start is None or row.finish is None]
        if missing:
            raise ScheduleImportError(f"Start or Finish is missing or unreadable on {_rows(missing)}. Correct the file and import it again.")
        backwards = [row.row_number for row in table.rows if row.finish < row.start]  # type: ignore[operator]
        if backwards:
            raise ScheduleImportError(f"Finish is before Start on {_rows(backwards)}. Correct the file and import it again.")
        dates = [(row.start, row.finish) for row in table.rows]  # type: ignore[misc]
        critical_path = None
    elif table.period_columns and any(row.bar for row in table.rows):
        basis = BASIS_BAR_CHART
        missing = [row.row_number for row in table.rows if row.bar is None]
        if missing:
            raise ScheduleImportError(
                f"No schedule bar was found on {_rows(missing)}: fill the cells of its period in the bar chart and import the file again."
            )
        dates = [row.bar for row in table.rows]  # type: ignore[misc]
        critical_path = None
    else:
        raise ScheduleImportError(_needs_dates_message(table))

    activities: list[ScheduledActivity] = []
    warnings = list(table.warnings)
    for index, row in enumerate(table.rows):
        row_warnings = list(row.notes)
        amount = row.amount
        if row.quantity is not None and row.unit_cost is not None:
            computed = round(row.quantity * row.unit_cost, 2)
            if amount is None:
                amount = computed
            elif abs(amount - computed) > 0.01:
                row_warnings.append(f"Amount {amount:,.2f} is not quantity × unit cost ({computed:,.2f}); the file's amount is kept.")
        start, finish = dates[index]
        if basis == BASIS_DATES and abs((finish - start).days + 1 - durations[index]) > 1:
            row_warnings.append(f"No. of Days is {durations[index]}, but Start to Finish is {(finish - start).days + 1} days.")
        if any(value is not None and value < 0 for value in (row.quantity, row.unit_cost, amount)):
            raise ScheduleImportError(f"Quantity, unit cost and amount must be 0 or more (row {row.row_number}). Correct the file and import it again.")
        timing = timings[codes[index]] if timings else None
        activities.append(
            ScheduledActivity(
                row_number=row.row_number, code=codes[index], item_no=row.item_no, work_group=row.work_group,
                description=row.description, unit=row.unit, quantity=row.quantity, unit_cost=row.unit_cost, amount=amount,
                weight_percent=row.weight_percent, duration_days=durations[index], predecessors=predecessors[index],
                work_setting=row.work_setting, planned_start=start, planned_finish=finish,
                total_float=timing.total_float if timing else None, is_critical=timing.critical if timing else False,
                warnings=row_warnings, bar_segments=list(row.segments) if basis == BASIS_BAR_CHART and row.segments else None,
            )
        )

    weights = [row.weight_percent for row in table.rows if row.weight_percent is not None]
    if weights:
        total = round(sum(weights), 2)
        if abs(total - 100) > WEIGHT_TOLERANCE:
            warnings.append(f"The wt% column adds up to {total:g}%, not 100%.")
        if len(weights) < len(table.rows):
            missing = len(table.rows) - len(weights)
            warnings.append(f"{missing} {'row has' if missing == 1 else 'rows have'} no wt%.")
    return ImportedSchedule(basis, activities, renamed, ambiguous, warnings, critical_path)
