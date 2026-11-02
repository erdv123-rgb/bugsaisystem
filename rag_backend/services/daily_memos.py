"""The Daily Memo types other than the Site Report and the Site Instruction Memo: the Manpower,
Equipment and Weather Reports, the Safety / Toolbox Meeting Memo and the Incident / Non-Conformance
Memo (the logbook's Project Concerns, plus optional notes), and the Materials / Delivery Memo and
the Quality / Inspection Memo, which have no data in the system and are written ONLY from the
manager's notes.

Their facts come from the project records of the date, through the ProjectRecordRetriever (the
verified logbook's header record and the type's section record, project_records.section_records),
never from the database. The rows are read from the record's metadata; the totals and the rain
hours are computed here.

The Daily Site Report and the Site Instruction Memo are progress-based (dss_documents.
generate_daily). Every type follows the same steps: facts, one AI call, the silent check, the
letter (dss_documents). Every number in a fact is a retrieved record's (the
logbook as verified by the site engineer) or computed here (totals, hours); the AI may only use the numbers of the facts it cites.
"""

from dataclasses import dataclass, field
from datetime import date

from langchain_core.documents import Document

from rag_backend.services.dss_documents import (
    CHECK_FAILED,
    MEMO_TITLES,
    DssGenerationError,
    DssWriter,
    Fact,
    Generated,
    LlmDailyMemorandum,
    NothingToGenerateError,
    _cite,
    _wrap,
    ai_items,
    checked_items,
    checked_limitations,
    facts_prompt,
    letter_body,
    long_date,
    memo_heading,
    memo_system_prompt,
    notes_section,
    opening,
)
from rag_backend.services.logbook_extraction import WEATHER_LEGENDS
from rag_backend.services.project_records import (
    EQUIPMENT_STATUS_LABELS,
    LOGBOOK,
    LOGBOOK_CONCERNS,
    LOGBOOK_EQUIPMENT,
    LOGBOOK_MANPOWER,
    LOGBOOK_WEATHER,
    clock,
)
from rag_backend.services.roles import (
    EQUIPMENT_REPORT,
    INCIDENT_MEMO,
    MANPOWER_REPORT,
    MATERIALS_MEMO,
    NOTES_OPTIONAL_TYPES,
    NOTES_REQUIRED_TYPES,
    QUALITY_MEMO,
    SAFETY_MEMO,
    SITE_INSTRUCTION,
    SITE_REPORT,
    WEATHER_REPORT,
)
from rag_backend.services.weather_service import DailyForecast

# The types answered by dss_documents.generate_daily (the retriever and the progress).
PROGRESS_TYPES: tuple[str, ...] = (SITE_REPORT, SITE_INSTRUCTION)

NOTES_REQUIRED = "Write the notes for this memo first."
NO_LOGBOOK = "This date has no verified Daily Logbook."
NO_CONCERNS = "No concerns are recorded in this logbook. Add notes to write this memo."
NO_MANPOWER = "This logbook has no manpower recorded."
NO_EQUIPMENT = "This logbook has no equipment recorded."
NO_WEATHER = "This logbook has no weather recorded."
# The forecast covers today and the next days only (decision (a)): never a past memo date.
FORECAST_DAYS = 3

RAIN = ("rainy_shower", "heavy_rain")
_CONCERN_TITLES = {SAFETY_MEMO: "Concerns recorded in the logbook", INCIDENT_MEMO: "Incident / non-conformance recorded"}


# --- The retrieved records' rows -------------------------------------------------------------------


def _record_of(records: list[Document], record_type: str) -> Document | None:
    return next((document for document in records if document.metadata.get("record_type") == record_type), None)


def _rows(records: list[Document], record_type: str, key: str = "rows") -> list[tuple]:
    document = _record_of(records, record_type)
    return [tuple(row) for row in document.metadata.get(key) or []] if document else []


def memo_manpower(records: list[Document]) -> list[tuple[str, int]]:
    return _rows(records, LOGBOOK_MANPOWER)


def memo_equipment(records: list[Document]) -> list[tuple[str, int | None, str]]:
    return _rows(records, LOGBOOK_EQUIPMENT)


def memo_weather(records: list[Document]) -> list[tuple[int, int, str]]:
    return _rows(records, LOGBOOK_WEATHER, "ranges")


def memo_concerns(records: list[Document]) -> list[tuple[str, str]]:
    return _rows(records, LOGBOOK_CONCERNS)


def clean_notes(memo_type: str, notes: str | None) -> str | None:
    """The notes kept for the type (only materials, quality, safety and incident take notes)."""
    if memo_type not in (*NOTES_REQUIRED_TYPES, *NOTES_OPTIONAL_TYPES):
        return None
    text = " ".join((notes or "").split())
    return text or None


def memo_problem(memo_type: str, records: list[Document], notes: str | None) -> str | None:
    """Why this type cannot be written from these records (and notes), or None. Checked before
    any AI call. The records must include the date's verified logbook (the header)."""
    if _record_of(records, LOGBOOK) is None:
        return NO_LOGBOOK
    if memo_type in NOTES_REQUIRED_TYPES and not notes:
        return NOTES_REQUIRED
    if memo_type in NOTES_OPTIONAL_TYPES and not notes and not memo_concerns(records):
        return NO_CONCERNS
    if memo_type == MANPOWER_REPORT and not memo_manpower(records):
        return NO_MANPOWER
    if memo_type == EQUIPMENT_REPORT and not memo_equipment(records):
        return NO_EQUIPMENT
    if memo_type == WEATHER_REPORT and not memo_weather(records):
        return NO_WEATHER
    return None


# --- Facts ----------------------------------------------------------------------------------------


@dataclass
class MemoInput:
    project_code: str
    memo_type: str
    memo_date: date
    records: list[Document]  # from the retriever: the verified logbook's header and the type's section record
    notes: str | None = None
    forecast: list[DailyForecast] = field(default_factory=list)  # only when the memo date is today


def _statuses(rows: list[tuple[str, int | None, str]]) -> str:
    counts = {status: sum(1 for row in rows if row[2] == status) for status in EQUIPMENT_STATUS_LABELS}
    return ", ".join(f"{EQUIPMENT_STATUS_LABELS[status].lower()} {count}" for status, count in counts.items() if count)


def _forecast_text(day: DailyForecast) -> str:
    text = f"Forecast (Open-Meteo) for {day.date}: {day.temperature_min:g} to {day.temperature_max:g} °C"
    if day.precipitation_sum is not None:
        text += f", rain {day.precipitation_sum:g} mm"
    if day.precipitation_probability_max is not None:
        text += f", chance of rain up to {day.precipitation_probability_max:g}%"
    return text + "."


def memo_facts(data: MemoInput) -> list[Fact]:
    """The numbered facts of the memo: the date (D0), the record section of the type (W
    manpower, E equipment, H weather, F forecast, K concerns) and the manager's notes (N1). The
    facts of a record carry its ID; the totals and hours are computed here."""
    day = data.memo_date.isoformat()
    memo_type, records = data.memo_type, data.records
    header = _record_of(records, LOGBOOK)
    section = next((document for document in records if document.metadata.get("record_type") != LOGBOOK), None)
    cl_no = section.metadata.get("cl_no") if section is not None else None
    source = "Verified Daily Logbook of this date" + (f", CL No. {cl_no}" if cl_no else "")
    facts = [Fact(
        "D0", f"Memo date: {day} ({long_date(data.memo_date)}). {source}.", "logbook", "required",
        record_id=header.metadata.get("point_id") if header is not None else None, date=day,
    )]
    record_id = section.metadata.get("point_id") if section is not None else None
    if memo_type == MANPOWER_REPORT:
        rows = memo_manpower(records)
        total = sum(number for _, number in rows)
        facts.append(Fact("W0", f"Manpower on {day} (verified Daily Logbook): {total} workers in total in {len(rows)} roles.", "computed", "computed", date=day))
        facts += [Fact(f"W{n}", f"Manpower on {day}: {role}: {number}.", LOGBOOK_MANPOWER, "required", record_id, day) for n, (role, number) in enumerate(rows, start=1)]
    elif memo_type == EQUIPMENT_REPORT:
        rows = memo_equipment(records)
        units = sum(row[1] or 0 for row in rows)
        facts.append(Fact(
            "E0", f"Equipment on {day} (verified Daily Logbook): {len(rows)} types, {units} units in total; status by type: {_statuses(rows)}.",
            "computed", "computed", date=day,
        ))
        facts += [
            Fact(
                f"E{n}", f"Equipment on {day}: {name}: " + (f"{units} units" if units is not None else "units not recorded")
                + f", {EQUIPMENT_STATUS_LABELS.get(status, 'status not recorded').lower()}.", LOGBOOK_EQUIPMENT, "required", record_id, day,
            )
            for n, (name, units, status) in enumerate(rows, start=1)
        ]
    elif memo_type == WEATHER_REPORT:
        ranges = memo_weather(records)
        hours = sum(end - start for start, end, _ in ranges)
        rain = {kind: sum(end - start for start, end, condition in ranges if condition == kind) for kind in RAIN}
        text = f"Weather on {day} (verified Daily Logbook weather clock): " + "; ".join(
            f"{clock(start)} to {clock(end)} {WEATHER_LEGENDS.get(condition, condition).lower()}" for start, end, condition in ranges
        ) + f". {hours} hours recorded; rain in {sum(rain.values())} of them"
        text += f" (rainy shower {rain['rainy_shower']}, heavy rain {rain['heavy_rain']})." if sum(rain.values()) else "."
        facts.append(Fact("H1", text, LOGBOOK_WEATHER, "required", record_id, day))
        facts += [Fact(f"F{n}", _forecast_text(item), "forecast", "required", date=item.date) for n, item in enumerate(data.forecast[:FORECAST_DAYS], start=1)]
    elif memo_type in (SAFETY_MEMO, INCIDENT_MEMO):
        facts += [Fact(f"K{n}", f"Logbook of {day}, {label} {text}", LOGBOOK_CONCERNS, "required", record_id, day) for n, (label, text) in enumerate(memo_concerns(records), start=1)]
    if data.notes:
        facts.append(Fact("N1", f"The project manager's notes: {data.notes}", "manager_notes", "required", date=day))
    return facts


def memo_missing(data: MemoInput, facts: list[Fact]) -> list[str]:
    missing = []
    if data.memo_type == WEATHER_REPORT and not data.forecast:
        missing.append("No forecast is given: the forecast is only available when the memo date is today.")
    if data.memo_type in (SAFETY_MEMO, INCIDENT_MEMO) and not any(fact.id.startswith("K") for fact in facts):
        missing.append("No Project Concerns are written in this logbook; only the manager's notes are given.")
    if data.memo_type == MANPOWER_REPORT:
        missing.append("The logbook does not say which activity each worker was assigned to.")
    if data.memo_type in (MATERIALS_MEMO, QUALITY_MEMO):
        missing.append("The system stores no materials, deliveries, tests or inspections: only the manager's notes are given.")
    return missing


# --- The AI call and the letter ---------------------------------------------------------------------


async def generate_memo(writer: DssWriter, data: MemoInput, *, label: str) -> Generated:
    problem = memo_problem(data.memo_type, data.records, data.notes)
    if problem:
        raise NothingToGenerateError(problem)
    facts = memo_facts(data)
    by_id = {fact.id: fact for fact in facts}
    missing = memo_missing(data, facts)
    title = MEMO_TITLES[data.memo_type]
    prompt = facts_prompt(facts, missing) + (
        f"\n\nWrite the '{memo_heading(data.memo_type)}' section of the {title} for {data.memo_date.isoformat()}, citing fact IDs."
    )
    answer = await writer.write(LlmDailyMemorandum, memo_system_prompt(data.memo_type), prompt, label=label)
    issues: list[str] = []
    items = checked_items(answer, by_id, issues)
    if data.memo_type in NOTES_REQUIRED_TYPES:  # written ONLY from the notes
        issues += [f"item '{item['text'][:80]}' does not cite N1" for item in items if "N1" not in item["basis"]]
    limitations = checked_limitations([], answer.limitations, issues)
    if issues:
        raise DssGenerationError("; ".join(issues), CHECK_FAILED)
    content = {
        "memo_type": data.memo_type,
        "memo_date": data.memo_date.isoformat(),
        "recommendations": items,
        "limitations": limitations,
        "missing": missing,
    }
    return Generated(facts, content, render_memo(data, facts, items, limitations))


def _table(rows: list[tuple], cites: list[str], right: set[int]) -> str:
    """An aligned plain-text table (the first row is the heading); each row ends with its fact ID."""
    cells = [[str(value) for value in row] for row in rows]
    widths = [max(len(row[column]) for row in cells) for column in range(len(cells[0]))]
    lines = []
    for row, cite in zip(cells, [""] + cites):
        text = "  ".join(value.rjust(widths[n]) if n in right else value.ljust(widths[n]) for n, value in enumerate(row)).rstrip()
        lines.append("   " + text + _cite([cite]))
    return "\n".join(lines)


def render_memo(data: MemoInput, facts: list[Fact], items: list[dict], limitations: list[str]) -> str:
    memo_type, records, day = data.memo_type, data.records, long_date(data.memo_date)
    sections: list[tuple[str, str]] = []
    if memo_type == MANPOWER_REPORT:
        rows = memo_manpower(records)
        table = [("Role", "Number")] + rows + [("Total", sum(number for _, number in rows))]
        sections.append((f"Manpower on site on {day}", _table(table, [f"W{n}" for n in range(1, len(rows) + 1)] + ["W0"], {1})))
    elif memo_type == EQUIPMENT_REPORT:
        rows = memo_equipment(records)
        table = [("Equipment", "Units", "Status")] + [
            (name, units if units is not None else "-", EQUIPMENT_STATUS_LABELS.get(status, "-")) for name, units, status in rows
        ]
        total = _wrap(f"   In total {sum(row[1] or 0 for row in rows)} units; status by type: {_statuses(rows)}.{_cite(['E0'])}", "   ")
        sections.append((f"Equipment on site on {day}", _table(table, [f"E{n}" for n in range(1, len(rows) + 1)], {1}) + "\n" + total))
    elif memo_type == WEATHER_REPORT:
        ranges = memo_weather(records)
        rainy = sum(end - start for start, end, condition in ranges if condition in RAIN)
        lines = [f"   - {clock(start)} to {clock(end)}: {WEATHER_LEGENDS.get(condition, condition)}" for start, end, condition in ranges]
        hours = sum(end - start for start, end, _ in ranges)
        summary = f"   Rain in {rainy} of the {hours} hours recorded." if rainy else f"   No rain in the {hours} hours recorded."
        sections.append((f"Weather on site on {day} (logbook weather clock)", "\n".join(lines) + "\n" + summary + _cite(["H1"])))
        forecast = [fact for fact in facts if fact.id.startswith("F")]
        if forecast:
            sections.append(("Forecast", "\n".join(f"   - {_wrap(fact.text + _cite([fact.id]), '     ')}" for fact in forecast)))
    elif memo_type in (SAFETY_MEMO, INCIDENT_MEMO):
        recorded = [f"   - {_wrap(f'{label} {text}' + _cite([f'K{n}']), '     ')}" for n, (label, text) in enumerate(memo_concerns(records), start=1)]
        lines = recorded or ["   None recorded in the logbook."]
        if data.notes:
            lines.append(f"   {_wrap(f'Manager notes: {data.notes}' + _cite(['N1']), '   ')}")
        sections.append((_CONCERN_TITLES[memo_type], "\n".join(lines)))
    if memo_type in NOTES_REQUIRED_TYPES:
        source = "the project manager's notes"
    elif data.notes:
        source = "the verified Daily Logbook of that date and the project manager's notes"
    else:
        source = "the verified Daily Logbook of that date"
    body = sections + [(memo_heading(memo_type), ai_items(items))] + notes_section(limitations)
    return letter_body(opening(memo_type, data.memo_date, source), body)
