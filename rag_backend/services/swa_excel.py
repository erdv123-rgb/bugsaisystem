"""Reading the SWA (Statement of Work Accomplished) the manager uploads as an Excel file, and
checking it against the PERT-CPM and the verified site logs.

Columns come from the header rows (merged cells fill the columns they span): both official
layouts are read,
- "Item No. | Description | Unit | Quantity | Total Contract Cost | Wt. # | ACTUAL QTY.
  ACCOMPLISHMENT / ACTUAL ACCOMPLISHMENT (%) / COST, each Previous | This Period | To date (| Bal.)";
- "Item No. | Description of Work | Quantity of Work, Unit | Revised Quantity as per V.O. |
  Contract Unit Cost | Amount (P) | Revised Contract Amount | % Total | PHYSICAL / FINANCIAL /
  Weighted Percentage, each Previous | This Period | To Date | Remarks".
A cell formatted as a percentage is read as shown (0.1660 formatted as % is 16.60). A row with an
Item No. and numbers is an item; one with text only a group heading; the total row and the
"ACCOMPLISHMENT (%)" rows give the printed totals. The reporting period's last day is read from
"Reporting Period" when it can be (the manager confirms the date).

One workbook, updated every month: the office keeps a single SWA Excel and updates it by hand
each month, either on the same sheet or on a new sheet per month. Every sheet with the SWA table
is read; the sheet the manager picks is used, else the one whose reporting period ends on the
date the manager entered (else one in that date's month), else the one with the latest reporting
period (the first sheet when none says its period).

Each item: quantity and amount are the revised ones (variation order) when the SWA has them, else
the original ones; quantity to date left blank is previous + this period; % done = quantity to
date / quantity; Wt.% = amount / total. The SWA's total accomplishment to date is the printed total
(the signed figure) when the sheet has one, else the total computed from the quantities.

Checks: an "error" (the SWA is not for this project: most of the PERT-CPM bill's items are
missing) stops the upload; "warnings" are shown to the manager (items not in the bill, original
quantities that differ, arithmetic, the printed total vs. the quantities, quantities changed since
the previous upload, and progress this period without approved site-log work, or the reverse).
"""

import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from rag_backend.services.boq import BoqItem
from rag_backend.services.progress import ProjectProgress

NOT_EXCEL = "Upload the SWA as an Excel file (.xlsx)."
NO_HEADER = (
    "The SWA table was not found: the sheet needs the official SWA header (Item No., Description, Quantity, Unit, "
    "the contract amount, Wt. or % Total, and Previous / This Period / To Date for the accomplishment)."
)
NO_ITEMS = "No SWA items were found in the sheet."
GROUP_WORDS = ("CONTRACT", "ACCOMPLISHMENT", "QTY", "COST", "PHYSICAL", "FINANCIAL", "WEIGHTED")
MONTHS = {name: number for number, name in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"], start=1
)}
QTY_TOLERANCE = 0.005  # 0.5 %
PERCENT_TOLERANCE = 0.05  # percentage points (the printed % are rounded per item)
LISTED = 8
PERIODS = ("previous", "this_period", "to_date")


class SwaExcelError(ValueError):
    """The file cannot be read as an SWA (the message says why)."""


def item_key(item_no: str | None) -> str:
    return re.sub(r"\s+", "", item_no or "").upper()


def field_for(label: str) -> str | None:
    """What a column holds, from its combined header label."""
    text = " ".join(label.lower().split())
    if not text:
        return None
    if text.startswith("item") or text.endswith("item no."):
        return "item_no"
    if "description" in text:
        return "description"
    if "remarks" in text:
        return "remarks"
    if "unit cost" in text:
        return "unit_cost"
    if "revised quantity" in text:
        return "revised_quantity"
    if "revised contract amount" in text:
        return "revised_amount"
    if re.search(r"\bwt\b|wt\.", text) or "% total" in text:
        return "weight"
    period = (
        "balance" if "bal" in text else "previous" if text.endswith("previous") else
        "this_period" if text.endswith(("this period", "this")) else
        "to_date" if text.endswith(("to date", " to", "this date")) else None
    )
    if period:
        group = "qty" if ("qty" in text or "physical" in text) else "cost" if ("cost" in text or "financial" in text) else "pct"
        return f"{group}_{period}"
    if "quantity" in text:
        return "quantity"
    if text == "unit" or text.endswith(" unit"):
        return "unit"
    if "amount" in text or "contract cost" in text:
        return "amount"
    return None


@dataclass
class SwaItem:
    kind: str  # "item" | "group"
    item_no: str = ""
    description: str = ""
    unit: str = ""
    remarks: str = ""
    values: dict[str, float | None] = field(default_factory=dict)


@dataclass
class ReadSwa:
    items: list[SwaItem]
    printed: dict[str, float | None]
    detected: dict[str, str]
    sheet: str
    # Every sheet of the workbook with the SWA table: (sheet name, its reporting period's last day or "").
    sheets: list[tuple[str, str]] = field(default_factory=list)


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, datetime):
        return value.date().isoformat()
    return " ".join(str(value).split())


def _number(cell) -> float | None:
    """A cell's number as shown: a %-formatted cell times 100; "-" is 0; text that is a number counts."""
    value = cell.value
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) * (100 if "%" in (cell.number_format or "") else 1)
    text = str(value).strip().replace(",", "").replace(" ", "")
    if text in ("-", "–", "—"):
        return 0.0
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()")
    try:
        number = float(text.rstrip("%"))
    except ValueError:
        return None
    return -number if negative else number


def _end_of_period(text: str) -> str | None:
    """The last day of "August 1-31, 2026" / "March 1 - 31, 2026" (ISO), or None."""
    match = re.search(r"([A-Za-z]+)\s+\d{1,2}\s*[-–]\s*(?:([A-Za-z]+)\s+)?(\d{1,2}),?\s*(\d{4})", text)
    if not match:
        return None
    month = MONTHS.get((match.group(2) or match.group(1)).lower())
    try:
        return date(int(match.group(4)), month, int(match.group(3))).isoformat() if month else None
    except ValueError:
        return None


def read_swa_excel(content: bytes, sheet: str | None = None, as_of: str | None = None) -> ReadSwa:
    """The SWA's items and printed totals from one sheet of the workbook (see the module's note):
    sheet, when given; else the one whose reporting period ends on as_of; else the latest one."""
    import openpyxl  # the schedule import's reader

    if not content.startswith(b"PK"):
        raise SwaExcelError(NOT_EXCEL)
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
    except Exception as error:
        raise SwaExcelError(f"The Excel file could not be read: {error}") from None
    found: list[ReadSwa] = []
    problem: SwaExcelError | None = None
    for worksheet in workbook.worksheets:
        try:
            read = _read_sheet(worksheet)
        except SwaExcelError as error:
            problem = problem or error
            continue
        if read is not None:
            found.append(read)
    if not found:
        raise problem or SwaExcelError(NO_HEADER)
    sheets = [(read.sheet, read.detected.get("as_of", "")) for read in found]
    if sheet and sheet.strip():
        chosen = next((read for read in found if read.sheet == sheet.strip()), None)
        if chosen is None:
            raise SwaExcelError(f'The sheet "{sheet.strip()}" has no SWA table. Sheets with one: {", ".join(name for name, _ in sheets)}.')
    else:
        dated = [read for read in found if read.detected.get("as_of")]
        wanted = (as_of or "").strip()
        exact = [read for read in dated if wanted and read.detected["as_of"] == wanted]
        # Else that month's sheet (its period may end before the month does, e.g. "As of May 28").
        month = [read for read in dated if wanted and read.detected["as_of"][:7] == wanted[:7]]
        # The latest period; of two sheets with the same period, the later one in the workbook.
        latest = max(reversed(dated), key=lambda read: read.detected["as_of"]) if dated else None
        in_month = max(reversed(month), key=lambda read: read.detected["as_of"]) if month else None
        chosen = (exact[-1] if exact else None) or in_month or latest or found[0]
    chosen.sheets = sheets
    return chosen


def _read_sheet(sheet) -> ReadSwa | None:
    rows = list(sheet.iter_rows(min_row=1, max_row=min(sheet.max_row, 3000)))
    texts = [[_text(cell.value) for cell in row] for row in rows]
    item_row = next((index for index, row in enumerate(texts[:80]) if row and any(t.lower().startswith("item") for t in row[:3])
                     and any("description" in t.lower() for t in row)), None)
    if item_row is None:
        return None
    previous_row = next((index for index in range(item_row, min(item_row + 5, len(texts)))
                         if any(t.lower().startswith("previous") for t in texts[index])), None)
    if previous_row is None:
        return None
    start = item_row
    while start > 0 and any(word in " ".join(texts[start - 1]).upper() for word in GROUP_WORDS) and not any(
        "project" in t.lower() for t in texts[start - 1]
    ):
        start -= 1
    end = previous_row + 1
    continuation = {"period", "date", "cost", "to", "this", "bal.", "bal. to", "to date", "this period"}
    words = [t.lower() for t in texts[end] if t] if end < len(texts) else []
    if words and all(word in continuation for word in words):
        end += 1  # "This / Period", "To / date" written on two rows

    # Merged header cells fill every column they span.
    filled: dict[tuple[int, int], str] = {}
    for merged in sheet.merged_cells.ranges:
        value = _text(sheet.cell(merged.min_row, merged.min_col).value)
        for row in range(merged.min_row, merged.max_row + 1):
            for column in range(merged.min_col, merged.max_col + 1):
                filled[(row, column)] = value
    width = max(len(row) for row in texts[start:end])
    fields: list[str | None] = []
    for column in range(width):
        parts: list[str] = []
        for index in range(start, end):
            value = filled.get((index + 1, column + 1)) or (texts[index][column] if column < len(texts[index]) else "")
            if value and (not parts or parts[-1] != value):
                parts.append(value)
        fields.append(field_for(" ".join(parts)))
    if not {"item_no", "description"} <= set(fields) or not ({"quantity", "revised_quantity"} & set(fields)) or "qty_previous" not in fields:
        raise SwaExcelError(NO_HEADER)

    detected: dict[str, str] = {}
    for row in texts[:start]:
        line = " ".join(t for t in row if t)
        if match := re.search(r"Project Title:?\s*(.+?)(?:\s+Start of Construction|$)", line):
            detected["project_title"] = match.group(1).strip()
        if "reporting period" in line.lower():
            after = line[line.lower().index("reporting period") + len("reporting period"):].lstrip(" :")
            detected["reporting_period"] = after
            ending = _end_of_period(after)
            if ending is None and (iso := re.search(r"\d{4}-\d{2}-\d{2}", after)):
                ending = iso.group(0)
            if ending:
                detected["as_of"] = ending

    items: list[SwaItem] = []
    printed: dict[str, float | None] = {}
    for row in rows[end:]:
        words: dict[str, str] = {}
        values: dict[str, float | None] = {}
        for column, cell in enumerate(row[:width]):
            name = fields[column]
            if name is None:
                continue
            if name in ("item_no", "description", "remarks"):
                if text := _text(cell.value):
                    words[name] = f"{words.get(name, '')} {text}".strip()
                continue
            number = _number(cell)
            if number is not None:
                values[name] = number
            elif name in ("unit", "quantity") and (text := _text(cell.value)):
                words["unit"] = text
        joined = " ".join(_text(cell.value) for cell in row if cell.value is not None).upper()
        if not joined:
            continue
        if "ACCOMPLISHMENT" in joined and "(%)" in joined:
            numbers = [n for n in (_number(cell) for cell in row) if n is not None]
            key = "total_to_date" if "TOTAL ACCOMPLISHMENT" in joined else "previous" if "PREVIOUS" in joined else "this_period"
            printed[key] = numbers[-1] if numbers else None
            continue
        item_no, description = words.get("item_no", ""), words.get("description", "")
        if item_no.upper().startswith("TOTAL") or description.upper() == "TOTAL" or (
            not item_no and not description and (values.get("amount") or values.get("revised_amount"))
        ):
            printed.update({f"total_{name}": value for name, value in values.items()})
            continue
        if item_no.upper().startswith(("PREPARED", "CHECKED", "NOTED", "APPROVED")):
            break
        has_numbers = any(values.get(name) is not None for name in ("quantity", "amount", "revised_quantity", "revised_amount"))
        if item_no and has_numbers:
            items.append(SwaItem("item", item_no, description, words.get("unit", ""), words.get("remarks", ""), values))
        elif (item_no or description) and not any(values.values()):
            items.append(SwaItem("group", description=" ".join(part for part in (item_no, description) if part)))
    if not any(item.kind == "item" for item in items):
        raise SwaExcelError(NO_ITEMS)
    return ReadSwa(items, printed, detected, sheet.title)


# --- Computing and checking -----------------------------------------------------------------------


def _share(done: float, quantity: float) -> float:
    return done / quantity if quantity > 0 else 0.0


def build_content(
    read: ReadSwa, as_of: date, bill: list[BoqItem], progress: ProjectProgress | None, previous: dict | None,
) -> dict:
    """What is saved for the upload: the items with their % done, the totals, the actual % and the
    checks. previous: the content of the latest upload before this date (its "to date" is this
    one's "previous"), or None."""
    lines = [item for item in read.items if item.kind == "item"]
    effective = lambda v, revised, original: v[revised] if v.get(revised) is not None else (v.get(original) or 0.0)  # noqa: E731
    total = sum(effective(item.values, "revised_amount", "amount") for item in lines)
    checks: list[dict] = []
    issues: dict[str, list[str]] = {}
    rows: list[dict] = []
    sums = {period: 0.0 for period in PERIODS}
    for item in read.items:
        if item.kind == "group":
            rows.append({"kind": "group", "label": item.description})
            continue
        v = item.values
        quantity, amount = effective(v, "revised_quantity", "quantity"), effective(v, "revised_amount", "amount")
        before, this = v.get("qty_previous") or 0.0, v.get("qty_this_period") or 0.0
        to_date = v.get("qty_to_date")
        if to_date is None or (to_date == 0.0 and before + this > 0):
            to_date = before + this
        elif (before or this) and abs(to_date - (before + this)) > max(0.01, QTY_TOLERANCE * to_date):
            issues.setdefault("to_date_sum", []).append(f"{item.item_no} ({before:,.2f} + {this:,.2f} ≠ {to_date:,.2f})")
        weight = amount / total * 100 if total > 0 else 0.0
        shares = {"previous": _share(before, quantity), "this_period": _share(this, quantity), "to_date": _share(to_date, quantity)}
        for period in PERIODS:
            sums[period] += shares[period] * weight
        if quantity > 0 and to_date > quantity * (1 + QTY_TOLERANCE):
            issues.setdefault("over_quantity", []).append(f"{item.item_no} ({to_date:,.2f} of {quantity:,.2f} {item.unit})")
        rows.append({
            "kind": "item", "item_no": item.item_no, "description": item.description, "unit": item.unit, "quantity": quantity,
            "original_quantity": v.get("quantity"), "amount": amount, "weight": weight,
            "qty": {"previous": before, "this_period": this, "to_date": to_date},
            "percent_done": shares["to_date"] * 100, "remarks": item.remarks,
            "printed_weighted": {period: v.get(f"pct_{period}") for period in PERIODS},
        })

    computed = {period: round(value, 3) for period, value in sums.items()}
    printed_total = read.printed.get("total_to_date", read.printed.get("total_pct_to_date"))
    actual = round(printed_total, 3) if printed_total is not None else computed["to_date"]
    if printed_total is not None and abs(printed_total - computed["to_date"]) > PERCENT_TOLERANCE:
        checks.append(_check(
            "warning", "printed_total",
            f"The SWA's total accomplishment to date is {printed_total:.2f}%, but its quantities give {computed['to_date']:.2f}% "
            f"(quantity to date ÷ quantity × the item's share of the contract). The SWA's total is used.",
        ))
    _bill_checks(rows, bill, checks, issues)
    if previous is not None:
        before_by_item = {item_key(row["item_no"]): row["qty"]["to_date"] for row in previous["rows"] if row["kind"] == "item"}
        for row in rows:
            if row["kind"] == "item" and (earlier := before_by_item.get(item_key(row["item_no"]))) is not None:
                if abs(earlier - row["qty"]["previous"]) > max(0.01, QTY_TOLERANCE * earlier):
                    issues.setdefault("previous_changed", []).append(
                        f"{row['item_no']} (previous upload {earlier:,.2f}, this SWA's previous {row['qty']['previous']:,.2f})"
                    )
    _logbook_checks(rows, bill, progress, as_of.replace(day=1), as_of, issues)
    titles = {
        "to_date_sum": "Quantity to date is not previous + this period",
        "over_quantity": "Quantity to date is more than the contract quantity",
        "not_in_bill": "Not in the PERT-CPM bill (new items, not in progress until added to the PERT-CPM)",
        "missing_from_swa": "PERT-CPM items missing from the SWA",
        "quantity_differs": "Original quantity differs from the PERT-CPM",
        "previous_changed": "Previous quantity differs from the previous upload's quantity to date",
        "no_logbook_work": "Progress this period, but no approved site-log work on the item this month",
        "no_swa_progress": "Approved site-log work this month, but no SWA quantity this period",
    }
    for code, found in issues.items():
        listed = ", ".join(found[:LISTED]) + (f" and {len(found) - LISTED} more" if len(found) > LISTED else "")
        checks.append(_check("warning", code, f"{titles[code]}: {listed}.", count=len(found)))
    return {
        "as_of": as_of.isoformat(), "detected": read.detected, "sheet": read.sheet, "rows": rows, "printed": read.printed,
        "computed": {
            "actual_percent": actual, "actual_from": "printed_total" if printed_total is not None else "quantities",
            "quantities_percent": computed["to_date"], "this_period_percent": computed["this_period"],
            "previous_percent": computed["previous"], "total_contract_amount": round(total, 2), "items": len(lines),
        },
        "checks": checks,
    }


def _check(level: str, code: str, message: str, count: int = 1) -> dict:
    return {"level": level, "code": code, "message": message, "count": count}


def _bill_checks(rows: list[dict], bill: list[BoqItem], checks: list[dict], issues: dict[str, list[str]]) -> None:
    if not bill:
        checks.append(_check("error", "no_bill", "Import the PERT-CPM first: the SWA's items are matched to its items."))
        return
    by_key = {item_key(item.item_no): item for item in bill}
    items = [row for row in rows if row["kind"] == "item"]
    found = {item_key(row["item_no"]) for row in items} & set(by_key)
    if len(found) < 0.5 * len(by_key):
        checks.append(_check(
            "error", "wrong_project",
            f"Only {len(found)} of the {len(by_key)} items of this project's PERT-CPM are on the SWA. Check that the SWA is for this project.",
        ))
    for row in items:
        item = by_key.get(item_key(row["item_no"]))
        original = row["original_quantity"] if row["original_quantity"] is not None else row["quantity"]
        if item is None:
            if row["amount"] > 0:
                issues.setdefault("not_in_bill", []).append(row["item_no"])
        elif item.quantity and original and abs(item.quantity - original) > QTY_TOLERANCE * item.quantity:
            issues.setdefault("quantity_differs", []).append(f"{row['item_no']} (SWA {original:,.2f}, PERT-CPM {item.quantity:,.2f})")
    in_swa = {item_key(row["item_no"]) for row in items}
    for item in bill:
        if item_key(item.item_no) not in in_swa and (item.amount or 0) > 0:
            issues.setdefault("missing_from_swa", []).append(item.item_no)


def _logbook_checks(rows: list[dict], bill: list[BoqItem], progress: ProjectProgress | None, first: date, last: date, issues: dict) -> None:
    if progress is None or not bill:
        return
    by_key = {item_key(item.item_no): item for item in bill}
    days = {a.code: sum(1 for d in a.work_days if first <= d.log_date <= last and not d.from_swa) for a in progress.activities}
    for row in rows:
        if row["kind"] != "item" or (item := by_key.get(item_key(row["item_no"]))) is None:
            continue
        worked = days.get(item.activity_code, 0)
        if row["qty"]["this_period"] > 0 and worked == 0:
            issues.setdefault("no_logbook_work", []).append(row["item_no"])
        elif worked > 0 and row["qty"]["this_period"] == 0:
            issues.setdefault("no_swa_progress", []).append(f"{row['item_no']} ({worked} {'day' if worked == 1 else 'days'})")


def has_errors(content: dict) -> bool:
    return any(check["level"] == "error" for check in content["checks"])


def activity_shares(content: dict, bill: list[BoqItem]) -> dict[str, float]:
    """Each PERT-CPM activity's % done on the SWA (by activity code), capped at 100."""
    by_key = {item_key(item.item_no): item for item in bill}
    shares: dict[str, float] = {}
    for row in content["rows"]:
        if row["kind"] == "item" and (item := by_key.get(item_key(row["item_no"]))) is not None:
            shares[item.activity_code] = min(max(row["percent_done"], 0.0), 100.0)
    return shares
