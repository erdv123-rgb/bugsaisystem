"""The Weekly Accomplishment Report (SD-ECO-ECO-009, Stage 6), built by code from the project's
verified data. No AI: every value is a database value or counted here from the records the
retriever selects with exact filters (ProjectRecordRetriever.for_weekly_report).

- Week: Monday to Sunday. WAR No. 1 is the week that contains the project's start date.
- Major accomplishments: the week's approved line matches grouped by activity, "description
  (code)", most frequent first (the days with an approved line on it).
- Project concerns: the week's logbook concerns under the form's three labels (the logbook's
  "Comments" has no row on the weekly form), exact repeats merged (spaces and letter case
  ignored), most frequent first; empty when the week has none.
- Look ahead: the PERT-CPM activities whose planned dates overlap the next Monday-Sunday week.
- Project details: from the project; Project Cost from boq_items() (services/boq.py).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from langchain_core.documents import Document

from rag_backend.services.project_records import ACTIVITY, LINE_MATCH, LOGBOOK, LOGBOOK_CONCERNS

# The weekly form's concern rows read from the logbooks (the fourth row is the look-ahead).
CONCERN_LABELS: tuple[str, ...] = ("Issues/ Risk:", "Personnel/ Equipment Constraints:", "Mitigation/ Contingency:")
LOOK_AHEAD = "Look ahead:"

NOT_A_MONDAY = "The reporting period starts on a Monday."
NO_VERIFIED_LOGBOOK = "This week has no verified Daily Logbook, so there is nothing to report."
BEFORE_START = "This week is before the week of the project's start date."
RECORDS_NOT_READY = (
    "The project records do not include all the verified logbooks or approved lines of this week yet (they are updated "
    "after every change). Try again in a few minutes."
)


def week_start(day: date) -> date:
    """The Monday of the week that contains the day."""
    return day - timedelta(days=day.weekday())


def war_no(project_start: date, monday: date) -> int:
    """The project week number: 1 for the week that contains the start date (0 or less before it)."""
    return (monday - week_start(project_start)).days // 7 + 1


def report_weeks(project_start: date, verified_dates: Iterable[date]) -> list[tuple[date, int]]:
    """The weeks that can be reported: (Monday, verified logbook days), latest first, from the
    week of the project's start date."""
    days: dict[date, set[date]] = {}
    for day in verified_dates:
        days.setdefault(week_start(day), set()).add(day)
    return [(monday, len(days[monday])) for monday in sorted(days, reverse=True) if war_no(project_start, monday) >= 1]


@dataclass(frozen=True)
class ReportProject:
    """The project details on the form, as they are when the report is generated."""

    code: str
    title: str
    location: str
    start_date: date
    completion_date: date
    status: str
    project_cost: float
    cost_source: str
    contractor: str


def project_values(project: ReportProject) -> dict:
    """PROJECT DETAILS of the weekly and monthly forms (Contract ID is blank for now)."""
    return {
        "project_id": project.code, "title": project.title, "location": project.location,
        "project_cost": project.project_cost, "project_cost_source": project.cost_source,
        "contractor": project.contractor, "contract_id": "",
        "start_date": project.start_date.isoformat(), "completion_date": project.completion_date.isoformat(), "status": project.status,
    }


def _same(text: str) -> str:
    return " ".join(text.split()).casefold()


def _clean(text: str) -> str:
    return " ".join(text.split())


def _short_date(day: date) -> str:
    return f"{day:%b} {day.day}, {day.year}"


def _of(documents: list[Document], record_type: str) -> list[Document]:
    return [document for document in documents if document.metadata.get("record_type") == record_type]


def _activity_text(code: str, descriptions: dict[str, str]) -> str:
    description = descriptions.get(code)
    return f"{description} ({code})" if description else f"Activity {code}"


def accomplishments(documents: list[Document], descriptions: dict[str, str], order: dict[str, int]) -> list[dict]:
    """The approved line matches grouped by activity, "description (code)", most logbook days
    first (then the schedule's order); days is kept with each item."""
    days: dict[str, set[str]] = {}
    for document in _of(documents, LINE_MATCH):
        if code := document.metadata.get("activity_code"):
            days.setdefault(code, set()).add(document.metadata["date"])
    ranked = sorted(days, key=lambda code: (-len(days[code]), order.get(code, len(order)), code))
    return [
        {
            "activity_code": code, "description": descriptions.get(code), "days": len(days[code]),
            "text": _activity_text(code, descriptions),
        }
        for code in ranked
    ]


def concerns(documents: list[Document]) -> dict[str, list[dict]]:
    """Each label's concerns, exact repeats merged, most logbook days first (then the earliest)."""
    found: dict[str, dict[str, dict]] = {label: {} for label in CONCERN_LABELS}
    for document in sorted(_of(documents, LOGBOOK_CONCERNS), key=lambda d: d.metadata.get("day") or 0):
        for label, text in document.metadata.get("rows") or []:
            if label not in found or not _clean(text or ""):
                continue
            entry = found[label].setdefault(_same(text), {"text": _clean(text), "dates": set(), "first": document.metadata["date"]})
            entry["dates"].add(document.metadata["date"])
    result = {}
    for label, entries in found.items():
        ranked = sorted(entries.values(), key=lambda entry: (-len(entry["dates"]), entry["first"]))
        result[label] = [
            {"text": entry["text"] + (f" (on {len(entry['dates'])} days)" if len(entry["dates"]) > 1 else ""), "days": len(entry["dates"])}
            for entry in ranked
        ]
    return result


def look_ahead(documents: list[Document], next_monday: date) -> list[dict]:
    """The activities whose planned dates overlap the next Monday-Sunday week, by planned start."""
    first, last = next_monday.toordinal(), (next_monday + timedelta(days=6)).toordinal()
    planned = [
        document for document in _of(documents, ACTIVITY)
        if (document.metadata.get("day") or 0) <= last and (document.metadata.get("finish_day") or 0) >= first
    ]
    planned.sort(key=lambda d: (d.metadata.get("day") or 0, d.metadata.get("sort") or 0, d.metadata.get("activity_code") or ""))
    items = []
    for document in planned:
        start, finish = date.fromordinal(document.metadata["day"]), date.fromordinal(document.metadata["finish_day"])
        code, description = document.metadata["activity_code"], document.metadata.get("description")
        items.append({
            "activity_code": code, "description": description, "planned_start": start.isoformat(), "planned_finish": finish.isoformat(),
            "text": f"{_activity_text(code, {code: description} if description else {})}: planned {_short_date(start)} to {_short_date(finish)}",
        })
    return items


def build_weekly_report(project: ReportProject, monday: date, documents: list[Document], *, activities: dict[str, tuple[str, int]]) -> dict:
    """The values of the form for the week. activities: every PERT-CPM activity's code ->
    (description, schedule order), so an activity matched this week has its description even
    when it is not planned next week."""
    descriptions = {code: description for code, (description, _) in activities.items()}
    order = {code: sort for code, (_, sort) in activities.items()}
    logbook_days = len({d.metadata["date"] for d in _of(documents, LOGBOOK)})
    return {
        "war_no": war_no(project.start_date, monday),
        "period_from": monday.isoformat(),
        "period_to": (monday + timedelta(days=6)).isoformat(),
        "project": project_values(project),
        "logbook_days": logbook_days,
        "accomplishments": accomplishments(documents, descriptions, order),
        "concerns": concerns(documents),
        "look_ahead": look_ahead(documents, monday + timedelta(days=7)),
        # The records the values came from (logbooks, approved line links), for audit.
        "sources": sorted({d.metadata["source_id"] for d in documents if d.metadata.get("record_type") in (LOGBOOK, LINE_MATCH)}),
    }


def records_problem(documents: list[Document], *, logbook_ids: set[str], concern_logbook_ids: set[str], link_ids: set[str]) -> str | None:
    """RECORDS_NOT_READY when the indexed records of the week differ from the database (a sync
    not finished or failed): the verified logbooks, those with concerns, the approved lines."""
    indexed = {
        record_type: {d.metadata["source_id"] for d in _of(documents, record_type)} for record_type in (LOGBOOK, LOGBOOK_CONCERNS, LINE_MATCH)
    }
    if (indexed[LOGBOOK], indexed[LOGBOOK_CONCERNS], indexed[LINE_MATCH]) != (logbook_ids, concern_logbook_ids, link_ids):
        return RECORDS_NOT_READY
    return None
