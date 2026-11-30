"""The Monthly Progress Report (Stage 6): page 1 (project details, Statement of Time Elapsed and
Work Accomplished, project concerns), page 2 (Statement of Work Accomplished, SWA) and the photo
page. Built by code, no AI:

- Month: a calendar month. MPR No. 1 is the month that contains the project's start date. The
  report is "as of" the month's last day, or today while the month is not over.
- Project details: as on the weekly report (services/weekly_reports.project_values).
- Statement: Original Contract Amount = project_cost() (services/boq.py); the revised amount,
  suspension and time extensions come from the latest contract change (none: the original
  amount, 0 days). The manager edits those three on a saved report's statement: each save is a
  new contract change (history) and that report's contract rows are computed again
  (revise_contract); later reports start from the latest values. Revised Contract Time = original duration + extensions + suspension; Revised
  Expiry Date = original expiry + extensions + suspension; Calendar Days Elapsed = as of - start
  + 1; Contract Time Elapsed = calendar days elapsed - suspension; Percent Time Elapsed =
  contract time elapsed / revised contract time. Planned % ("Planned Accomplishment") as of the
  "as of" date from the PERT-CPM (the progress code, services/progress.py); ACTUAL % ("Actual
  Accomplishment") = the encoded total accomplishment to date of the month's uploaded SWA, as on
  the official report; Slippage = SWA actual - planned; Remarks = the slippage status
  (progress.status_for).
- Project concerns: the month's logbook concerns, merged as on the weekly report.
- SWA: the SWA the Manager uploaded for the report's month (the latest one dated in that month),
  exactly as encoded (services/swa_excel.py): its items, its printed totals and its figures.
  Nothing is generated from the site logs. A month without an uploaded SWA cannot be reported
  (NO_SWA_FOR_MONTH).
"""

import calendar
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from langchain_core.documents import Document

from rag_backend.services.progress import ProjectProgress, status_for
from rag_backend.services.project_records import LINE_MATCH, LOGBOOK
from rag_backend.services.weekly_reports import ReportProject, concerns, project_values

NOT_FIRST_OF_MONTH = "The reporting month starts on its first day."
FUTURE_MONTH = "This month has not started yet."
BEFORE_START_MONTH = "This month is before the month of the project's start date."
NO_VERIFIED_LOGBOOK_MONTH = "This month has no verified Daily Logbook, so there is nothing to report."
NO_SCHEDULE = "The PERT-CPM schedule has not been imported, so there is no progress to report."
NO_SWA_FOR_MONTH = "Upload the SWA for this month first."

REMARKS = {
    "far_ahead": "Far ahead of schedule",
    "ahead": "Ahead of schedule",
    "on_track": "On schedule",
    "behind": "Behind schedule",
    "critical": "Critically behind schedule",
}


@dataclass(frozen=True)
class MonthSwa:
    """The SWA uploaded for the report's month: its reporting date, file and saved content (as encoded)."""

    as_of: date
    filename: str
    actual_percent: float
    content: dict


def month_start(day: date) -> date:
    return day.replace(day=1)


def month_end(first: date) -> date:
    return first.replace(day=calendar.monthrange(first.year, first.month)[1])


def mpr_no(project_start: date, first: date) -> int:
    """The project month number: 1 for the month that contains the start date (0 or less before it)."""
    return (first.year - project_start.year) * 12 + first.month - project_start.month + 1


def as_of_date(first: date, today: date) -> date:
    """The "Reporting period as of" date: the month's last day, or today while the month is not over."""
    return min(month_end(first), today)


def report_months(project_start: date, verified_dates: Iterable[date]) -> list[tuple[date, int]]:
    """The months that can be reported: (first day, verified logbook days), latest first, from the
    month of the project's start date."""
    days: dict[date, set[date]] = {}
    for day in verified_dates:
        days.setdefault(month_start(day), set()).add(day)
    return [(first, len(days[first])) for first in sorted(days, reverse=True) if mpr_no(project_start, first) >= 1]


@dataclass(frozen=True)
class ContractValues:
    """The latest contract change (or none): revised amount None = no change order."""

    revised_contract_amount: float | None = None
    suspension_days: int = 0
    extension_days: int = 0


def contract_time(project_cost: float, start: date, completion: date, contract: ContractValues, as_of: date) -> dict:
    """The statement's contract rows: the amounts, the suspension and extensions and the time
    computed from them (the rest of the statement does not depend on the contract changes)."""
    original_days = (completion - start).days + 1
    added = contract.extension_days + contract.suspension_days
    revised_days = original_days + added
    calendar_days = max(0, (as_of - start).days + 1)
    elapsed = max(0, calendar_days - contract.suspension_days)
    return {
        "original_contract_amount": project_cost,
        "revised_contract_amount": contract.revised_contract_amount if contract.revised_contract_amount is not None else project_cost,
        "change_order": contract.revised_contract_amount is not None,
        "effectivity_date": start.isoformat(),
        "suspension_days": contract.suspension_days,
        "extension_days": contract.extension_days,
        "original_contract_days": original_days,
        "revised_contract_days": revised_days,
        "original_expiry_date": completion.isoformat(),
        "revised_expiry_date": (completion + timedelta(days=added)).isoformat(),
        "contract_time_elapsed": elapsed,
        "calendar_days_elapsed": calendar_days,
        "percent_time_elapsed": round(elapsed / revised_days * 100, 2) if revised_days > 0 else 0.0,
    }


def statement(project: ReportProject, contract: ContractValues, as_of: date, progress: ProjectProgress, swa_percent: float) -> dict:
    """The Statement of Time Elapsed and Work Accomplished (numbers; the form writes "None" for 0
    days). Planned % from the PERT-CPM; actual % = the month's SWA total "% To Date" as encoded
    (swa_percent); the slippage and the remarks follow from the two."""
    actual = round(swa_percent + 0.0, 2)
    slippage = round(actual - progress.planned_percent + 0.0, 2)
    status = status_for(slippage)
    return contract_time(project.project_cost, project.start_date, project.completion_date, contract, as_of) | {
        "planned_percent": progress.planned_percent,
        "actual_percent": actual,
        "actual_source": "swa",
        "slippage": slippage,
        "status": status,
        "remarks": REMARKS[status],
    }


def swa_page(swa: MonthSwa) -> dict:
    """The SWA page: the uploaded SWA's items (group rows where the sheet has them), printed totals
    and figures, exactly as encoded."""
    content = swa.content
    return {
        "as_of": swa.as_of.isoformat(), "filename": swa.filename, "sheet": content.get("sheet", ""),
        "rows": content["rows"], "printed": content.get("printed", {}), "computed": content.get("computed", {}),
    }


def build_monthly_report(
    project: ReportProject, first: date, as_of: date, documents: list[Document], progress: ProjectProgress, swa: MonthSwa,
    contract: ContractValues, contract_change: dict | None = None,
) -> dict:
    """The values of the three pages for the month (first day to the "as of" date)."""
    return {
        "mpr_no": mpr_no(project.start_date, first),
        "month": first.strftime("%Y-%m"),
        "period_start": first.isoformat(),
        "as_of": as_of.isoformat(),
        "project": project_values(project),
        "contract_change": contract_change,
        # The actual: the month's uploaded SWA's total, as encoded.
        "statement": statement(project, contract, as_of, progress, swa.actual_percent),
        "swa_upload": {"as_of": swa.as_of.isoformat(), "actual_percent": swa.actual_percent, "filename": swa.filename},
        "logbook_days": len({d.metadata["date"] for d in documents if d.metadata.get("record_type") == LOGBOOK}),
        "concerns": concerns(documents),
        "swa": swa_page(swa),
        "sources": sorted({d.metadata["source_id"] for d in documents if d.metadata.get("record_type") in (LOGBOOK, LINE_MATCH)}),
    }


def revise_contract(content: dict, contract: ContractValues, contract_change: dict) -> dict:
    """A saved report with the contract values the manager entered on its statement: the contract
    rows computed again (same amount, dates and "as of" as when generated); the rest unchanged."""
    project = content["project"]
    revised = contract_time(
        content["statement"]["original_contract_amount"], date.fromisoformat(project["start_date"]),
        date.fromisoformat(project["completion_date"]), contract, date.fromisoformat(content["as_of"]),
    )
    return content | {"contract_change": contract_change, "statement": content["statement"] | revised}
