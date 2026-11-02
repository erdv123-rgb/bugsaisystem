"""Reads the item table of a PERT-CPM Excel (.xlsx) or CSV file for the schedule import.

The table is found by its header row (Item No., Work Description, Unit, Quantity, Unit Cost,
Contract Amount, wt%, No. of Days, Predecessor, Start, Finish, Work Setting...), matched without
regard to case, spacing, punctuation or a "(Discounted)" prefix. The first sheet with such a
header is read. Blank rows and TOTAL / subtotal rows are skipped; a section heading (a
description without quantity, unit or days, numbered I, II, A... or in capitals) becomes the
work group of the rows below it.

In an Excel file the schedule may also be drawn as bars: filled cells (or cells with a value) in
the time columns to the right of the item table, under period headers such as
"March 28 - April 30, 2025", "April 2025", real dates or "Month 1". Each time column is given
the dates of its period (a period over several columns is split evenly between them), and each
row's bar runs from its first to its last filled column, in one or more parts (segments: runs of
adjacent filled columns; the planned % counts only their days). CSV files have no fills, so their
schedule needs a Predecessor column or Start and Finish columns (see schedule_build).

The file is never changed and nothing is saved here.
"""

import calendar
import csv
import io
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_ROWS_SCANNED = 5000
MAX_ACTIVITIES = 500
HEADER_SEARCH_ROWS = 30
IMPORTABLE_TYPES = ("xlsx", "csv")
# Period headers are looked for in this many rows above the header row and below it.
PERIOD_ROWS_ABOVE = 3
PERIOD_ROWS_BELOW = 2

# Normalized header text -> field. See _normalize_header.
_HEADER_ALIASES: dict[str, set[str]] = {
    "item_no": {"item no", "item nos", "item number", "item", "no", "item code"},
    "description": {
        "work description", "description", "description of work", "description of works", "scope of work",
        "scope of works", "particulars", "work item", "work items", "items of work", "item of work", "activity",
        "activities", "activity description", "item description", "work activity",
    },
    "unit": {"unit", "units", "uom", "unit of measure", "unit of measurement"},
    "quantity": {"quantity", "quantities", "qty"},
    "unit_cost": {"unit cost", "unit price", "unit rate", "rate"},
    "amount": {"contract amount", "amount", "total amount", "total cost", "cost", "total contract amount", "total price"},
    "weight_percent": {
        "wt", "wt percent", "percent wt", "weight", "weight percent", "percent weight", "weight percentage",
        "percentage weight", "wt percentage", "percent", "percentage",
    },
    "duration_days": {
        "no of days", "number of days", "days", "duration", "duration days", "duration in days", "calendar days",
        "no of calendar days", "number of calendar days",
    },
    "predecessors": {
        "predecessor", "predecessors", "depends on", "dependency", "dependencies", "preceding activity",
        "preceding activities", "preceded by", "predecessor activity", "predecessor activities",
    },
    "start": {"start", "start date", "planned start", "planned start date", "date start", "date started", "starting date"},
    "finish": {
        "finish", "finish date", "planned finish", "planned finish date", "end", "end date", "date finish",
        "completion", "completion date", "target completion", "target completion date",
    },
    "work_setting": {"work setting", "setting", "indoor outdoor", "outdoor indoor"},
}
_FIELD_BY_HEADER = {alias: name for name, aliases in _HEADER_ALIASES.items() for alias in aliases}
_IGNORED_HEADER_WORDS = {"discounted", "php", "peso", "pesos"}
_NUMBER_FIELDS = ("quantity", "unit_cost", "amount", "weight_percent", "duration_days")
_FIELD_LABELS = {
    "quantity": "quantity", "unit_cost": "unit cost", "amount": "amount", "weight_percent": "wt%", "duration_days": "number of days",
}
_TOTAL_ROW = re.compile(r"^\s*(grand\s*)?(sub[\s-]*)?totals?\b", re.IGNORECASE)
_PREDECESSOR_SPLIT = re.compile(r"[,;/\s]+")


class ScheduleImportError(Exception):
    """The file cannot be imported; the message is shown to the manager."""


@dataclass
class ImportedRow:
    row_number: int
    item_no: str | None
    work_group: str | None
    description: str
    unit: str | None
    quantity: float | None
    unit_cost: float | None
    amount: float | None
    weight_percent: float | None
    duration_days: float | None
    predecessors: list[str]
    start: date | None = None
    finish: date | None = None
    work_setting: str | None = None
    # First and last day of the row's bar in the time columns (Excel only), or None.
    bar: tuple[date, date] | None = None
    # The bar's parts (adjacent filled columns), first and last day of each; one part when unbroken.
    segments: list[tuple[date, date]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class SkippedRow:
    row_number: int
    reason: str
    text: str


@dataclass(frozen=True)
class ImportedPeriod:
    """A period header of the bar chart as written, with the dates it was read as."""

    label: str
    start: date
    end: date


@dataclass
class ImportedTable:
    sheet: str | None
    header_row: int
    columns: list[str]
    has_predecessors: bool
    rows: list[ImportedRow]
    skipped: list[SkippedRow]
    warnings: list[str]
    # Time columns mapped to dates from their period headers (Excel bar charts), 0 when none.
    period_columns: int = 0
    periods: list[ImportedPeriod] = field(default_factory=list)


@dataclass(frozen=True)
class _Cell:
    value: object
    is_percent: bool = False
    filled: bool = False


def _normalize_header(value: object) -> str:
    text = str(value).lower().replace("%", " percent ")
    words = re.sub(r"[^a-z0-9]+", " ", text).split()
    return " ".join(word for word in words if word not in _IGNORED_HEADER_WORDS)


def _header_fields(cells: list[_Cell]) -> dict[str, int]:
    """Field -> column index for a header row (the first column wins when a header repeats)."""
    found: dict[str, int] = {}
    for index, cell in enumerate(cells):
        if cell.value is None or isinstance(cell.value, (datetime, date)):
            continue
        name = _FIELD_BY_HEADER.get(_normalize_header(cell.value))
        if name and name not in found:
            found[name] = index
    return found


def _is_header(found: dict[str, int]) -> bool:
    return "description" in found and len(found) >= 3 and ("item_no" in found or "duration_days" in found)


def _is_heading(item_no: str | None, description: str) -> bool:
    """A row without quantity, unit or days is a section heading when it is numbered like one
    (no number, or I, II, A, PART A) or written in capitals; "2.1 Footings" stays an activity."""
    return item_no is None or not any(ch.isdigit() for ch in item_no) or description.isupper()


def _text(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = " ".join(str(value).split())
    return text or None


def _number(cell: _Cell) -> float | None | str:
    """The cell as a number, None when empty, or the text when it is not a number."""
    value = cell.value
    if value is None or isinstance(value, (bool, datetime, date)):
        return None
    if isinstance(value, (int, float)):
        return float(value) * (100 if cell.is_percent else 1)
    text = str(value).strip()
    if text in ("", "-", "–", "—"):
        return None
    cleaned = re.sub(r"(?i)^(php|₱|p)\s*", "", text.replace(",", "").replace(" ", ""))
    negative = cleaned.startswith("(") and cleaned.endswith(")")
    cleaned = cleaned.strip("()").rstrip("%")
    try:
        number = float(cleaned)
    except ValueError:
        return text
    return -number if negative else number


# --- Dates and period headers ------------------------------------------------------------------

_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_MONTHS = {name: number for number, name in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}


def _month(name: str) -> int:
    return _MONTHS[name.lower()[:3]]


def _year(text: str | None, default: int | None) -> int | None:
    if not text:
        return default
    year = int(text)
    return 2000 + year if year < 100 else year


def _safe_date(year: int | None, month: int, day: int) -> date | None:
    if year is None:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_date(value: object, default_year: int | None = None) -> date | None:
    """A date cell or a written date: 2025-03-28, 3/28/2025 (month first, unless the first number
    is above 12), March 28, 2025, 28 March 2025, 28-Mar-25. A missing year takes default_year."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _text(value)
    if not text:
        return None
    text = text.lower()
    if match := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ t].*)?", text):
        return _safe_date(int(match[1]), int(match[2]), int(match[3]))
    if match := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", text):
        first, second = int(match[1]), int(match[2])
        month, day = (second, first) if first > 12 else (first, second)
        return _safe_date(_year(match[3], None), month, day)
    if match := re.fullmatch(_MONTH + r"\s*(\d{1,2})(?:st|nd|rd|th)?,?\s*(\d{4})?", text):
        return _safe_date(_year(match[3], default_year), _month(match[1]), int(match[2]))
    if match := re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?[\s-]+" + _MONTH + r"[\s,-]*(\d{2}|\d{4})?", text):
        return _safe_date(_year(match[3], default_year), _month(match[2]), int(match[1]))
    return None


@dataclass(frozen=True)
class _Period:
    start: date | None  # None: a month whose year comes from its neighbours
    end: date | None  # None: up to the next period
    month: int | None = None  # a month header without a year


def _month_period(year: int, month: int) -> _Period:
    return _Period(date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]))


def _parse_period(value: object, project_start: date | None) -> _Period | None:
    """A period header: a date range, a month (with or without a year), a single date, or a
    period counted from the project start (Month 1, Week 2, Day 10)."""
    if isinstance(value, (datetime, date)):
        return _Period(parse_date(value), None)
    text = _text(value)
    if not text or len(text) > 60:
        return None
    lowered = text.lower()
    if match := re.fullmatch(r"(month|mo|week|wk|day)\.?\s*(\d{1,3})", lowered):
        if project_start is None:
            return None
        n = int(match[2])
        if match[1] in ("month", "mo"):
            total = project_start.month - 1 + n - 1
            year, month = project_start.year + total // 12, total % 12 + 1
            start = _safe_date(year, month, min(project_start.day, calendar.monthrange(year, month)[1]))
            nxt_total = total + 1
            nxt_year, nxt_month = project_start.year + nxt_total // 12, nxt_total % 12 + 1
            nxt = _safe_date(nxt_year, nxt_month, min(project_start.day, calendar.monthrange(nxt_year, nxt_month)[1]))
            return _Period(start, nxt - timedelta(days=1) if start and nxt else None)
        days = 7 if match[1] in ("week", "wk") else 1
        start = project_start + timedelta(days=(n - 1) * days)
        return _Period(start, start + timedelta(days=days - 1))
    # A dash with a space on at least one side ("July 1- July 31", "September 1 -30"); a dash
    # without spaces belongs to a date (28-Mar-25, 2025-03-28).
    parts = re.split(r"\s+to\s+|\s*[–—]\s*|\s+-\s*|\s*-\s+", lowered)
    if len(parts) == 2:
        left, right = parts
        if match := re.fullmatch(r"(\d{1,2}),?\s*(\d{4})?", right):  # "March 28 - 30, 2025"
            left_month = re.match(_MONTH, left)
            right = f"{left_month[1]} {match[1]}{', ' + match[2] if match[2] else ''}" if left_month else right
        end = parse_date(right, project_start.year if project_start else None)
        start = parse_date(left, end.year if end else None)
        if start and end and start > end:
            start = _safe_date(start.year - 1, start.month, start.day)
        if start and end:
            return _Period(start, end)
        return None
    if match := re.fullmatch(_MONTH + r"[\s,.'-]*(\d{2}|\d{4})?", lowered):
        if match[2] and (year := _year(match[2], None)) is not None:
            return _month_period(year, _month(match[1]))
        return _Period(None, None, month=_month(match[1]))
    single = parse_date(text, project_start.year if project_start else None)
    return _Period(single, None) if single else None


def _resolve_months(periods: list[tuple[int, _Period]], project_start: date | None) -> list[tuple[int, _Period]]:
    """Month headers without a year count on from the project start's year (a new year after December)."""
    if not any(period.month for _, period in periods):
        return periods
    if project_start is None:
        return []
    year, last_month, resolved = project_start.year, None, []
    for column, period in periods:
        if period.month is None:
            resolved.append((column, period))
            if period.start:
                year, last_month = period.start.year, period.start.month
            continue
        if last_month is not None and period.month < last_month:
            year += 1
        last_month = period.month
        resolved.append((column, _month_period(year, period.month)))
    return resolved


def _next_year(day: date) -> date | None:
    return _safe_date(day.year + 1, day.month, day.day)


def _period_label(value: object) -> str:
    """The header as written (a date cell as a written date)."""
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return f"{value:%B} {value.day}, {value.year}"
    return (_text(value) or "")[:100]


def _column_dates(
    band: list[list[_Cell]], time_columns: list[int], project_start: date | None, warnings: list[str]
) -> tuple[dict[int, tuple[date, date]], list[ImportedPeriod]]:
    """Each time column's first and last day, from the band row with the most period headers,
    and the periods those headers were read as. A header covers the empty header cells to its
    right (merged cells); its days are split evenly between those columns. A header after
    December that kept the old year ("January 1 - 21, 2025" after "December 1 - 31, 2025") is
    read in the next year, with a warning. Nothing when the headers are not in date order."""
    best: list[tuple[int, _Period]] = []
    best_cells: list[_Cell] = []
    for cells in band:
        found = [(c, p) for c in time_columns if c < len(cells) and (p := _parse_period(cells[c].value, project_start))]
        if len(found) >= len(best):  # the lower (finer) row wins a tie
            best, best_cells = found, cells
    # (column, first day, last day or None: up to the next period)
    periods: list[tuple[int, date, date | None]] = [
        (c, p.start, p.end) for c, p in _resolve_months(best, project_start) if p.start is not None
    ]
    if not periods or (len(periods) == 1 and periods[0][2] is None):
        return {}, []
    for index in range(1, len(periods)):
        column, start, end = periods[index]
        _, previous_start, previous_end = periods[index - 1]
        if start > previous_start:
            continue
        shifted = _next_year(start)
        previous_last = previous_end or previous_start
        if shifted and previous_start < shifted <= previous_last + timedelta(days=31):
            periods[index] = (column, shifted, _next_year(end) if end else None)
            warnings.append(
                f"The period header “{_text(best_cells[column].value)}” comes after "
                f"{previous_last:%B %Y}, so it was read as {shifted:%B %Y}. Check the year in the file."
            )
    starts = [start for _, start, _ in periods]
    if any(later <= earlier for earlier, later in zip(starts, starts[1:])):
        return {}, []

    # Where the chart ends: the last cell with a value or a fill in the other header rows (a row
    # of day numbers or weeks under the period headers ends where the chart ends).
    band_end = max(
        (
            c
            for cells in band
            if cells is not best_cells
            for c in time_columns
            if c < len(cells) and (cells[c].filled or _text(cells[c].value))
        ),
        default=-1,
    )
    mapping: dict[int, tuple[date, date]] = {}
    read: list[ImportedPeriod] = []
    for index, (column, start, end) in enumerate(periods):
        if index + 1 < len(periods):
            span = periods[index + 1][0] - column
            last_day = end or periods[index + 1][1] - timedelta(days=1)
        else:
            # The last header covers as many columns as the one before it (or, alone, the rest),
            # but not past the end of the chart.
            remaining = max(time_columns) - column + 1
            if band_end >= column:
                remaining = min(remaining, band_end - column + 1)
            span = max(1, min(column - periods[index - 1][0], remaining)) if index > 0 else remaining
            last_day = end or start + (start - periods[index - 1][1]) - timedelta(days=1)
        if last_day < start:
            return {}, []
        read.append(ImportedPeriod(_period_label(best_cells[column].value), start, last_day))
        days = (last_day - start).days + 1
        for part in range(span):
            first = start + timedelta(days=part * days // span)
            last = start + timedelta(days=(part + 1) * days // span - 1)
            mapping[column + part] = (first, max(first, last))
    return mapping, read


def _is_filled(cell) -> bool:
    """A cell drawn as part of a bar: any fill other than none or white."""
    fill = getattr(cell, "fill", None)
    if fill is None or not fill.fill_type or fill.fill_type == "none":
        return False
    color = fill.fgColor
    if color is None:
        return True
    if color.type == "rgb":
        rgb = color.rgb.upper() if isinstance(color.rgb, str) else ""
        return rgb not in ("FFFFFFFF", "00FFFFFF", "00000000", "")
    if color.type == "theme":
        return not (color.theme == 0 and not color.tint)  # theme 0 with no tint is the white background
    if color.type == "indexed":
        return color.indexed not in (9, 64, 65)  # white and the system background colours
    return True


# --- Reading the rows ---------------------------------------------------------------------------


def _xlsx_rows(content: bytes) -> Iterator[tuple[str | None, Iterator[tuple[int, list[_Cell]]]]]:
    """Each worksheet's name and rows (1-based row numbers, cached values, never formulas)."""
    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - every kind of broken workbook gets the same answer
        raise ScheduleImportError(
            "The Excel file could not be read. Open it in Excel, save it again as .xlsx (or export it as .csv) and try again."
        ) from None

    def rows(sheet) -> Iterator[tuple[int, list[_Cell]]]:
        for number, row in enumerate(sheet.iter_rows(), start=1):
            yield number, [
                _Cell(cell.value, "%" in (getattr(cell, "number_format", None) or ""), _is_filled(cell)) for cell in row
            ]

    try:
        for sheet in workbook.worksheets:
            yield sheet.title, rows(sheet)
    finally:
        workbook.close()


def _decode(content: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ScheduleImportError("The CSV file could not be read. Save it again as CSV (UTF-8) and try again.")


def _csv_rows(content: bytes) -> Iterator[tuple[str | None, Iterator[tuple[int, list[_Cell]]]]]:
    text = _decode(content)
    try:
        delimiter = csv.Sniffer().sniff(text[:8192], delimiters=",;\t").delimiter
    except csv.Error:
        delimiter = ","

    def rows() -> Iterator[tuple[int, list[_Cell]]]:
        try:
            for number, row in enumerate(csv.reader(io.StringIO(text), delimiter=delimiter), start=1):
                yield number, [_Cell(value.strip() or None) for value in row]
        except csv.Error:
            raise ScheduleImportError("The CSV file could not be read. Save it again as CSV and try again.") from None

    yield None, rows()


def _work_setting(text: str | None) -> str | None:
    lowered = (text or "").lower()
    if lowered.startswith("out"):
        return "outdoor"
    if lowered.startswith("in"):
        return "indoor"
    if lowered.startswith(("mix", "both")):
        return "mixed"
    return None


def _read_table(
    sheet: str | None, header_row: int, found: dict[str, int], above: list[list[_Cell]], header: list[_Cell],
    rows: Iterator[tuple[int, list[_Cell]]], *, bars: bool, project_start: date | None,
) -> ImportedTable:
    imported: list[ImportedRow] = []
    bar_cells: dict[int, list[_Cell]] = {}
    skipped: list[SkippedRow] = []
    warnings: list[str] = []
    band = [*above, header]
    group: str | None = None
    scanned = 0
    for number, cells in rows:
        scanned += 1
        if scanned > MAX_ROWS_SCANNED:
            warnings.append(f"Only the first {MAX_ROWS_SCANNED:,} rows below the header were read.")
            break
        cell = lambda name: cells[found[name]] if name in found and found[name] < len(cells) else _Cell(None)  # noqa: E731
        texts = [_text(c.value) for c in cells]
        if not any(texts):
            continue
        item_no = _text(cell("item_no").value)
        description = _text(cell("description").value)
        if not imported and not description and not item_no and number - header_row <= PERIOD_ROWS_BELOW:
            band.append(cells)  # a sub-header under the header row (for example the weeks of each month)
            continue
        if any(t and _TOTAL_ROW.match(t) for t in texts):
            skipped.append(SkippedRow(number, "total or subtotal row", " ".join(t for t in texts if t)[:200]))
            continue

        unit = _text(cell("unit").value)
        numbers = {name: _number(cell(name)) for name in _NUMBER_FIELDS}
        notes = [
            f'The {_FIELD_LABELS[name]} "{value}" is not a number.' for name, value in numbers.items() if isinstance(value, str)
        ]
        values = {name: value if isinstance(value, float) else None for name, value in numbers.items()}
        # A row with a predecessor or dates is an activity even without days (it is then refused for them).
        scheduled = any(_text(cell(name).value) for name in ("predecessors", "start", "finish"))
        has_work_data = any(values[name] is not None for name in ("quantity", "duration_days")) or unit is not None or scheduled

        if description and not has_work_data and values["unit_cost"] is None and _is_heading(item_no, description):
            # A section heading (it may carry the section's total amount): the group of the rows below.
            group = " ".join(part for part in (item_no, description) if part)[:255]
            continue
        if not description:
            if item_no or any(value is not None for value in values.values()):
                skipped.append(SkippedRow(number, "no work description", " ".join(t for t in texts if t)[:200]))
            continue

        default_year = project_start.year if project_start else None
        start, finish = (parse_date(cell(name).value, default_year) for name in ("start", "finish"))
        for name, value in (("start", start), ("finish", finish)):
            if value is None and _text(cell(name).value):
                notes.append(f'The {name} date "{_text(cell(name).value)}" could not be read.')
        setting_text = _text(cell("work_setting").value)
        setting = _work_setting(setting_text)
        if setting_text and setting is None:
            notes.append(f'The work setting "{setting_text}" is not outdoor, indoor or mixed.')
        predecessor_text = _text(cell("predecessors").value)
        imported.append(
            ImportedRow(
                row_number=number,
                item_no=item_no[:50] if item_no else None,
                work_group=group,
                description=description[:500],
                unit=unit[:30] if unit else None,
                predecessors=[p for p in _PREDECESSOR_SPLIT.split(predecessor_text) if p] if predecessor_text else [],
                start=start,
                finish=finish,
                work_setting=setting,
                notes=notes,
                quantity=values["quantity"],
                unit_cost=values["unit_cost"],
                amount=values["amount"],
                weight_percent=values["weight_percent"],
                duration_days=values["duration_days"],
            )
        )
        bar_cells[number] = cells
        if len(imported) > MAX_ACTIVITIES:
            raise ScheduleImportError(f"The table has more than {MAX_ACTIVITIES} activities, the most a schedule can hold.")

    if not imported:
        raise ScheduleImportError("The item table has a header row but no activity rows below it.")
    # A wt% column typed as fractions (0.25 for 25%) without a percent format.
    weights = [row.weight_percent for row in imported if row.weight_percent is not None]
    if weights and all(0 <= w <= 1 for w in weights) and 0.99 <= sum(weights) <= 1.01:
        for row in imported:
            if row.weight_percent is not None:
                row.weight_percent *= 100

    # The bar chart: the time columns right of the item table.
    period_columns = 0
    periods: list[ImportedPeriod] = []
    if bars:
        width = max((len(cells) for cells in [*band, *bar_cells.values()]), default=0)
        time_columns = list(range(max(found.values()) + 1, width))
        dates, periods = _column_dates(band, time_columns, project_start, warnings) if time_columns else ({}, [])
        period_columns = len(dates)
        for row in imported:
            cells = bar_cells[row.row_number]
            on = [c for c in sorted(dates) if c < len(cells) and (cells[c].filled or _text(cells[c].value))]
            if on:
                row.bar = (dates[on[0]][0], dates[on[-1]][1])
                runs = [[on[0], on[0]]]
                for column in on[1:]:
                    if column == runs[-1][1] + 1:
                        runs[-1][1] = column
                    else:
                        runs.append([column, column])
                row.segments = [(dates[first][0], dates[last][1]) for first, last in runs]
                if len(runs) > 1:
                    days = sum((end - start).days + 1 for start, end in row.segments)
                    row.notes.append(
                        f"The bar is drawn in {len(runs)} separate parts ({days} bar days"
                        + (f", No. of Days {row.duration_days:g}" if row.duration_days is not None else "")
                        + "); the planned % counts only the days of its parts."
                    )

    columns = [name for name in _HEADER_ALIASES if name in found]
    return ImportedTable(sheet, header_row, columns, "predecessors" in found, imported, skipped, warnings, period_columns, periods)


def file_type_problem(filename: str) -> str | None:
    """Why a file of this type cannot be imported (by its name alone), or None for .xlsx/.csv."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension == "pdf":
        return "PDF files cannot be imported. Import the schedule from its Excel (.xlsx) or CSV version."
    if extension == "xls":
        return "Old Excel files (.xls) cannot be read. Save the file as .xlsx or .csv and import it again."
    if extension not in IMPORTABLE_TYPES:
        return "Only Excel (.xlsx) and CSV files can be imported. Choose the schedule's .xlsx or .csv file."
    return None


def import_schedule_table(filename: str, content: bytes, project_start: date | None = None) -> ImportedTable:
    """The item table of a PERT-CPM .xlsx or .csv file, or ScheduleImportError. The project start
    date places relative period headers (Month 1, Week 2) and dates written without a year."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    problem = file_type_problem(filename)
    if problem is not None:
        raise ScheduleImportError(problem)
    if len(content) > MAX_IMPORT_BYTES:
        raise ScheduleImportError(f"The file is too large to import ({MAX_IMPORT_BYTES // (1024 * 1024)} MB at most).")
    if not content:
        raise ScheduleImportError("The file is empty.")

    for sheet, rows in (_xlsx_rows(content) if extension == "xlsx" else _csv_rows(content)):
        above: list[list[_Cell]] = []
        for number, cells in rows:
            if number > HEADER_SEARCH_ROWS:
                break
            found = _header_fields(cells)
            if _is_header(found):
                return _read_table(
                    sheet, number, found, above, cells, rows, bars=extension == "xlsx", project_start=project_start
                )
            above = [*above, cells][-PERIOD_ROWS_ABOVE:]
    raise ScheduleImportError(
        "No item table was found. The table needs a header row with Work Description and Item No. or No. of Days "
        f"(within the first {HEADER_SEARCH_ROWS} rows of a sheet)."
    )
