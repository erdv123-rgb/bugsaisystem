"""Reads the item table of a PERT-CPM Excel (.xlsx) or CSV file for the schedule import.

The table is found by its header row (Item No., Work Description, Unit, Quantity, Unit Cost,
Contract Amount, wt%, No. of Days, Predecessor...), matched without regard to case, spacing,
punctuation or a "(Discounted)" prefix. The first sheet with such a header is read. Blank rows
and TOTAL / subtotal rows are skipped; a section heading (a description without quantity, unit
or days, numbered I, II, A... or in capitals) becomes the work group of the rows below it.

Nothing is saved and the file is never changed: the result is only a preview that the manager
reviews and edits before saving the activities.
"""

import csv
import io
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_ROWS_SCANNED = 5000
MAX_ACTIVITIES = 500
HEADER_SEARCH_ROWS = 30
IMPORTABLE_TYPES = ("xlsx", "csv")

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
    notes: list[str] = field(default_factory=list)


@dataclass
class SkippedRow:
    row_number: int
    reason: str
    text: str


@dataclass
class ImportedTable:
    sheet: str | None
    header_row: int
    columns: list[str]
    has_predecessors: bool
    rows: list[ImportedRow]
    skipped: list[SkippedRow]
    warnings: list[str]


@dataclass(frozen=True)
class _Cell:
    value: object
    is_percent: bool = False


def _normalize_header(value: object) -> str:
    text = str(value).lower().replace("%", " percent ")
    words = re.sub(r"[^a-z0-9]+", " ", text).split()
    return " ".join(word for word in words if word not in _IGNORED_HEADER_WORDS)


def _header_fields(cells: list[_Cell]) -> dict[str, int]:
    """Field -> column index for a header row (the first column wins when a header repeats)."""
    found: dict[str, int] = {}
    for index, cell in enumerate(cells):
        if cell.value is None:
            continue
        name = _FIELD_BY_HEADER.get(_normalize_header(cell.value))
        if name and name not in found:
            found[name] = index
    return found


def _is_header(found: dict[str, int]) -> bool:
    return "description" in found and len(found) >= 3 and ("item_no" in found or "duration_days" in found)


def _is_heading(item_no: str | None, description: str) -> bool:
    """A row without quantity, unit or days is a section heading when it is numbered like one
    (no number, or I, II, A, PART A) or written in capitals; "2.1 Footings" stays an activity
    whose missing data the manager fills in."""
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
    if value is None or isinstance(value, bool):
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
            yield number, [_Cell(cell.value, "%" in (getattr(cell, "number_format", None) or "")) for cell in row]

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


def _read_table(sheet: str | None, header_row: int, found: dict[str, int], rows: Iterator[tuple[int, list[_Cell]]]) -> ImportedTable:
    imported: list[ImportedRow] = []
    skipped: list[SkippedRow] = []
    warnings: list[str] = []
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
        label = next((t for t in (_text(cell("item_no").value), _text(cell("description").value)) if t), None)
        if any(t and _TOTAL_ROW.match(t) for t in texts):
            skipped.append(SkippedRow(number, "total or subtotal row", " ".join(t for t in texts if t)[:200]))
            continue

        item_no = _text(cell("item_no").value)
        description = _text(cell("description").value)
        unit = _text(cell("unit").value)
        numbers = {name: _number(cell(name)) for name in _NUMBER_FIELDS}
        notes = [
            f'The {_FIELD_LABELS[name]} "{value}" is not a number.' for name, value in numbers.items() if isinstance(value, str)
        ]
        values = {name: value if isinstance(value, float) else None for name, value in numbers.items()}
        has_work_data = any(values[name] is not None for name in ("quantity", "duration_days")) or unit is not None

        if description and not has_work_data and values["unit_cost"] is None and _is_heading(item_no, description):
            # A section heading (it may carry the section's total amount): the group of the rows below.
            group = " ".join(part for part in (item_no, description) if part)[:255]
            continue
        if not description:
            if label or any(value is not None for value in values.values()):
                skipped.append(SkippedRow(number, "no work description", " ".join(t for t in texts if t)[:200]))
            continue

        predecessor_text = _text(cell("predecessors").value)
        imported.append(
            ImportedRow(
                row_number=number,
                item_no=item_no[:50] if item_no else None,
                work_group=group,
                description=description[:500],
                unit=unit[:30] if unit else None,
                predecessors=[p for p in _PREDECESSOR_SPLIT.split(predecessor_text) if p] if predecessor_text else [],
                notes=notes,
                **values,
            )
        )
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
    columns = [name for name in _HEADER_ALIASES if name in found]
    return ImportedTable(sheet, header_row, columns, "predecessors" in found, imported, skipped, warnings)


def import_schedule_table(filename: str, content: bytes) -> ImportedTable:
    """The item table of a PERT-CPM .xlsx or .csv file, or ScheduleImportError."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension == "pdf":
        raise ScheduleImportError("PDF files cannot be imported. Enter the activities by hand, or import the schedule's Excel (.xlsx) or CSV file.")
    if extension == "xls":
        raise ScheduleImportError("Old Excel files (.xls) cannot be read. Save the file as .xlsx or .csv and import it again.")
    if extension not in IMPORTABLE_TYPES:
        raise ScheduleImportError("Only Excel (.xlsx) and CSV files can be imported. Enter the activities by hand, or choose the schedule's .xlsx or .csv file.")
    if len(content) > MAX_IMPORT_BYTES:
        raise ScheduleImportError(f"The file is too large to import ({MAX_IMPORT_BYTES // (1024 * 1024)} MB at most).")
    if not content:
        raise ScheduleImportError("The file is empty.")

    for sheet, rows in (_xlsx_rows(content) if extension == "xlsx" else _csv_rows(content)):
        for number, cells in rows:
            if number > HEADER_SEARCH_ROWS:
                break
            found = _header_fields(cells)
            if _is_header(found):
                return _read_table(sheet, number, found, rows)
    raise ScheduleImportError(
        "No item table was found. The table needs a header row with Work Description and Item No. or No. of Days "
        f"(within the first {HEADER_SEARCH_ROWS} rows of a sheet)."
    )
