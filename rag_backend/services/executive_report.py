"""The Executive Report (Memoranda): a one-look summary of the project for the manager, as of a
date. Built by code, no AI, from the same pieces as the Monthly Progress Report:

- Project details and the contract time: as on the monthly statement (monthly_reports.contract_time,
  with the latest contract change).
- Planned %: the progress code (services/progress.py) as of the date.
- ACTUAL %: the Statement of Work Accomplished (monthly_reports.swa) as of the date, i.e. the
  SWA's total "% To Date" (each BOQ item's share done x its Wt.%), NOT the progress code's own
  weighting. Slippage = SWA actual - planned; the status uses the progress thresholds
  (progress.status_for). The SWA's "this period" is the calendar month of the date (first day to
  the date), as on the monthly SWA.
- Financial: the SWA's cost columns (previous, this period, to date, balance).
- Work groups: the SWA items summed by work group.
- Activities needing attention: the progress code's activities that are late on the critical
  path, delayed, or behind by SLIPPAGE_BEHIND or more.
"""

from datetime import date

from rag_backend.services.boq import BoqItem
from rag_backend.services.monthly_reports import NO_ACTUAL, REMARKS, ContractValues, contract_time, month_start, swa
from rag_backend.services.progress import SLIPPAGE_BEHIND, ProjectProgress, status_for
from rag_backend.services.weekly_reports import ReportProject, project_values

FUTURE_DATE = "The report date cannot be after today."
BEFORE_START = "The report date is before the project's start date."
ATTENTION_LIMIT = 10
UNGROUPED = "Items"

RECOMMENDATIONS = {
    "far_ahead": [
        "Confirm that the accomplishment reported on the SWA matches the quantities installed on site.",
        "Keep the present manpower and equipment levels; check that quality is not traded for speed.",
    ],
    "ahead": [
        "Maintain the present pace and resources.",
        "Use the time gained to advance the activities on the critical path.",
    ],
    "on_track": [
        "Maintain the present pace and monitor the critical-path activities closely.",
        "Keep the Daily Logbooks complete so that the SWA reflects the work done.",
    ],
    "behind": [
        "Require the contractor to submit a Catch-up Plan for the activities behind schedule.",
        "Add manpower or equipment, or extend the working hours, on the delayed critical-path activities.",
        "Review the slippage again on the next SWA.",
    ],
    "critical": [
        "Issue the Catch-up Plan Memorandum and require the contractor's catch-up schedule at once.",
        "Hold a meeting with the contractor on the critically delayed activities and the resources needed.",
        "Evaluate the contractor's performance under the contract's provisions on slippage.",
    ],
}
NO_ACTUAL_RECOMMENDATIONS = [
    "Have the site engineer verify the Daily Logbooks and approve their lines as PERT-CPM work, so the SWA shows the accomplishment.",
]


def _r(value: float) -> float:
    return round(value + 0.0, 2)


def work_groups(rows: list[dict]) -> list[dict]:
    """The SWA items summed by work group (in the SWA's order)."""
    groups: dict[str, dict] = {}
    label = UNGROUPED
    for row in rows:
        if row["kind"] == "group":
            label = row["label"]
            continue
        group = groups.setdefault(label, {"label": label, "amount": 0.0, "weight": 0.0, "percent_to_date": 0.0, "cost_to_date": 0.0, "cost_balance": 0.0})
        group["amount"] += row["amount"]
        group["weight"] += row["weight"]
        group["percent_to_date"] += row["percent"]["to_date"]
        group["cost_to_date"] += row["cost"]["to_date"]
        group["cost_balance"] += row["cost"]["balance"]
    return [
        {
            **{key: _r(value) if isinstance(value, float) else value for key, value in group.items()},
            # How much of the group itself is done (its % to date of its Wt.%).
            "accomplished": _r(group["percent_to_date"] / group["weight"] * 100) if group["weight"] > 0 else 0.0,
        }
        for group in groups.values()
    ]


def attention(progress: ProjectProgress) -> list[dict]:
    """The activities late on the critical path, delayed or behind, the worst first."""
    rows = [
        activity for activity in progress.activities
        if activity.late_critical or activity.delay_days > 0 or activity.slippage <= SLIPPAGE_BEHIND
    ]
    rows.sort(key=lambda activity: (not activity.late_critical, activity.slippage, -activity.delay_days))
    return [
        {
            "code": activity.code, "description": activity.description, "is_critical": activity.is_critical,
            "planned_percent": _r(activity.planned_percent), "actual_percent": _r(activity.actual_percent),
            "slippage": _r(activity.slippage), "delay_days": activity.delay_days,
            "planned_finish": activity.planned_finish.isoformat(),
            "forecast_finish": activity.forecast_finish.isoformat() if activity.forecast_finish else None,
        }
        for activity in rows[:ATTENTION_LIMIT]
    ]


def build_executive_report(
    project: ReportProject, as_of: date, items: list[BoqItem], progress: ProjectProgress, contract: ContractValues,
) -> dict:
    """The report's values as of the date (actual % from the SWA)."""
    first = max(month_start(as_of), project.start_date)  # the SWA's "this period" (shown from the start date in month 1)
    statement = swa(items, progress, month_start(as_of), as_of)
    totals = statement["totals"]
    has_actual = progress.work_days_counted > 0
    actual = _r(totals["percent"]["to_date"])
    planned = _r(progress.planned_percent)
    slippage = _r(actual - planned)
    status = status_for(slippage) if has_actual else None
    time = contract_time(project.project_cost, project.start_date, project.completion_date, contract, as_of)
    total_cost = totals["total_contract_cost"]
    return {
        "as_of": as_of.isoformat(),
        "period_start": first.isoformat(),
        "project": project_values(project),
        "contract": time,
        "progress": {
            "planned_percent": planned,
            "actual_percent": actual,
            "actual_source": "swa",
            "slippage": slippage,
            "status": status,
            "remarks": REMARKS[status] if status else NO_ACTUAL,
            "this_period_percent": _r(totals["percent"]["this_period"]),
            "previous_percent": _r(totals["percent"]["previous"]),
        },
        "financial": {
            "total_contract_cost": _r(total_cost),
            "cost_previous": _r(totals["cost"]["previous"]),
            "cost_this_period": _r(totals["cost"]["this_period"]),
            "cost_to_date": _r(totals["cost"]["to_date"]),
            "cost_balance": _r(totals["cost"]["balance"]),
            "cost_percent": _r(totals["cost"]["to_date"] / total_cost * 100) if total_cost > 0 else 0.0,
        },
        "work_groups": work_groups(statement["rows"]),
        "attention": attention(progress),
        "recommendations": RECOMMENDATIONS[status] if status else NO_ACTUAL_RECOMMENDATIONS,
    }
