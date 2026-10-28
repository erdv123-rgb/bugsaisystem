"""The project knowledge records (Stage 3): short texts built from the project database, indexed in
their own Qdrant collection (services/project_index.py) and retrieved for the Daily Memorandum and
the Catch-up Plan (services/project_retriever.py).

Six record types:
- project: name, code, location, dates, status, size and planned cost of the PERT-CPM
- activity: one per PERT-CPM activity (code, description, work group, planned dates, No. of Days,
  amount, predecessors, critical path)
- logbook: one per VERIFIED Daily Logbook (activity lines, weather, manpower, equipment)
- line_match: one per approved (or changed) link of a verified logbook line to an activity
- project_progress, activity_progress: planned %, actual %, slippage and status as of a date

Unverified logbooks and unapproved matches (pending, rejected, "not a PERT-CPM activity") are
never records. Every number in a record's text comes from the database or is computed by the
backend (progress, remaining days and amounts), so a recommendation citing the record can be
checked against it.

Each record has a fixed point ID (the same record keeps its ID, so re-indexing replaces it) and a
hash of its text and metadata (only changed records are embedded again).
"""

import hashlib
import json
import math
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from rag_backend.database.models import DailyLogbook, LogbookLineLink, Project, ProjectActivity
from rag_backend.services.logbook_extraction import ACTIVITY_CATEGORIES, WEATHER_LEGENDS, WEATHER_SLOTS
from rag_backend.services.progress import (
    SLIPPAGE_BEHIND,
    STATUS_PHRASES,
    ActivityProgress,
    ProjectProgress,
    actual_percent_on,
    status_for,
)

PROJECT = "project"
ACTIVITY = "activity"
LOGBOOK = "logbook"
LINE_MATCH = "line_match"
PROJECT_PROGRESS = "project_progress"
ACTIVITY_PROGRESS = "activity_progress"
RECORD_TYPES: tuple[str, ...] = (PROJECT, ACTIVITY, LOGBOOK, LINE_MATCH, PROJECT_PROGRESS, ACTIVITY_PROGRESS)
# Records about the site's daily work, which contractors never see (they see no logbooks).
LOGBOOK_RECORD_TYPES: tuple[str, ...] = (LOGBOOK, LINE_MATCH)

_NAMESPACE = uuid.UUID("6f1c2b6e-3d0a-4c51-9a63-0c7d6e0e5a10")


@dataclass(frozen=True)
class ProjectRecord:
    point_id: str
    record_type: str
    text: str
    metadata: dict = field(default_factory=dict)

    @property
    def text_hash(self) -> str:
        return hashlib.sha256(json.dumps([self.text, self.metadata], sort_keys=True, default=str).encode()).hexdigest()

    def payload(self) -> dict:
        return {**self.metadata, "text": self.text, "text_hash": self.text_hash}


def point_id(project_id: uuid.UUID | str, record_type: str, key: str) -> str:
    """The record's fixed ID: the same project, type and key always give the same point."""
    return str(uuid.uuid5(_NAMESPACE, f"{project_id}|{record_type}|{key}"))


def _record(
    project: Project, record_type: str, key: str, text: str, *, source_id: str, day: date | None = None,
    activity_code: str | None = None, **extra,
) -> ProjectRecord:
    metadata = {
        "project_id": str(project.id),
        "project_code": project.project_code,
        "record_type": record_type,
        "date": day.isoformat() if day else None,
        "day": day.toordinal() if day else None,
        "activity_code": activity_code,
        "source_id": source_id,
        **extra,
    }
    return ProjectRecord(point_id(project.id, record_type, key), record_type, text, metadata)


def _amount(value: float) -> str:
    return f"{value:,.2f}"


def _percent(value: float) -> str:
    return f"{value:g}%"


def project_record(project: Project, activities: list[ProjectActivity]) -> ProjectRecord:
    days = (project.end_date - project.start_date).days
    where = (
        f" (site coordinates {project.latitude:g}, {project.longitude:g})"
        if project.latitude is not None and project.longitude is not None else " (no site coordinates set)"
    )
    text = (
        f"Project {project.project_code}: {project.name}, at {project.location}{where}. Planned from "
        f"{project.start_date.isoformat()} to {project.end_date.isoformat()} ({days} calendar days); "
        f"status: {project.status.replace('_', ' ')}."
    )
    if activities:
        amounts = [activity.amount for activity in activities if activity.amount is not None]
        text += f" PERT-CPM schedule: {len(activities)} activities"
        if amounts:
            text += f"; total planned cost {_amount(sum(amounts))} (sum of the activity amounts in the PERT-CPM)"
        text += "."
    else:
        text += " No PERT-CPM schedule has been imported yet."
    text += " No contract amount is stored for the project."
    return _record(project, PROJECT, "project", text, source_id=str(project.id), day=project.start_date)


def activity_record(project: Project, activity: ProjectActivity) -> ProjectRecord:
    group = f" ({activity.work_group})" if activity.work_group else ""
    predecessors = ", ".join(activity.predecessors) if activity.predecessors else "none"
    text = (
        f"Activity {activity.code}{group}: {activity.description}. Planned {activity.planned_start.isoformat()} to "
        f"{activity.planned_finish.isoformat()}, No. of Days {activity.duration_days}. Predecessors: {predecessors}."
    )
    if activity.amount is not None:
        text += f" Amount {_amount(activity.amount)}"
        if activity.quantity is not None:
            text += f" ({activity.quantity:g} {activity.unit or 'units'})"
        text += "."
    if activity.total_float is not None:
        text += " On the critical path." if activity.is_critical else f" Float {activity.total_float} days."
    return _record(
        project, ACTIVITY, activity.code, text, source_id=str(activity.id), day=activity.planned_start,
        activity_code=activity.code, description=activity.description, work_group=activity.work_group,
        finish_day=activity.planned_finish.toordinal(), predecessors=list(activity.predecessors or []),
        is_critical=bool(activity.is_critical), sort=activity.sort_order,
    )


def _value(field_value) -> str:
    return str((field_value or {}).get("value", "")).strip() if isinstance(field_value, dict) else ""


def _hour(slot: str) -> str:
    period, hour = slot.split("-")
    return f"{int(hour) or 12}:00 {'A.M.' if period == 'am' else 'P.M.'}"


def logbook_record(project: Project, logbook: DailyLogbook) -> ProjectRecord | None:
    """The verified logbook's values; None for a logbook that is not verified (never indexed)."""
    if logbook.status != "verified":
        return None
    data = logbook.reviewed_data if logbook.reviewed_data is not None else logbook.extracted_data
    data = data or {}
    parts = [f"Verified Daily Logbook of {logbook.log_date.isoformat()}" + (f" (CL No. {logbook.cl_no})" if logbook.cl_no else "") + "."]
    activities = data.get("activities") or {}
    lines = [
        f"{category}: " + "; ".join(text for text in (_value(line) for line in activities.get(category) or []) if text)
        for category in ACTIVITY_CATEGORIES
        if any(_value(line) for line in activities.get(category) or [])
    ]
    parts.append("Activity lines: " + (" | ".join(lines) if lines else "none") + ".")
    weather = data.get("weather") or {}
    hours = [f"{_hour(slot)} {WEATHER_LEGENDS.get(weather[slot], weather[slot])}" for slot in WEATHER_SLOTS if slot in weather]
    parts.append("Weather: " + (", ".join(hours) if hours else "not recorded") + ".")
    crew = [f"{role} {_value(count)}" for role, count in (data.get("manpower") or {}).items() if _value(count)]
    crew += [f"{_value(row.get('name')) or 'other'} {_value(row.get('count'))}" for row in data.get("manpowerOthers") or [] if _value(row.get("count"))]
    parts.append("Manpower: " + (", ".join(crew) if crew else "none recorded") + ".")
    equipment = [
        f"{name} {_value(row.get('units')) or '-'} units ({_value(row.get('status')).replace('_', ' ') or 'status not recorded'})"
        for name, row in (data.get("equipment") or {}).items()
    ]
    equipment += [
        f"{_value(row.get('name')) or 'other'} {_value(row.get('units')) or '-'} units ({_value(row.get('status')).replace('_', ' ') or 'status not recorded'})"
        for row in data.get("equipmentOthers") or []
    ]
    parts.append("Equipment: " + (", ".join(equipment) if equipment else "none recorded") + ".")
    return _record(project, LOGBOOK, str(logbook.id), " ".join(parts), source_id=str(logbook.id), day=logbook.log_date)


def line_match_record(project: Project, link: LogbookLineLink, descriptions: dict[str, str]) -> ProjectRecord | None:
    """An approved (or changed) link of a verified logbook line to an activity; None otherwise."""
    if link.link_type != "activity" or not link.activity_code:
        return None
    description = descriptions.get(link.activity_code)
    activity = f"activity {link.activity_code}" + (f" ({description})" if description else " (no longer in the PERT-CPM)")
    text = (
        f"On {link.log_date.isoformat()} (verified Daily Logbook, {link.category}), the line \"{link.line_text}\" was approved "
        f"as work on {activity} by {link.updated_by}."
    )
    if link.completed:
        text += " The line says the activity was completed (approved: 100% from this date)."
    return _record(
        project, LINE_MATCH, str(link.id), text, source_id=str(link.id), day=link.log_date,
        activity_code=link.activity_code, logbook_id=str(link.logbook_id), completed=bool(link.completed),
    )


def is_behind(row: ActivityProgress) -> bool:
    """Behind schedule (the same rule as the recommendation facts): late critical-path, days late,
    or slippage at or below the "behind" threshold."""
    return row.late_critical or row.delay_days > 0 or row.slippage <= SLIPPAGE_BEHIND


def remaining(duration_days: int, amount: float | None, actual_percent: float, *, unrounded: bool = True) -> tuple[int, float | None]:
    """Work days and amount not yet accomplished, estimated from the actual %. Pass the unrounded
    actual %; a 2-decimal one (unrounded=False) has its days rounded to 1 decimal before rounding
    up, so 3.12% of 32 days leaves 31 days, not 32."""
    left = max(0.0, 100.0 - actual_percent) / 100.0
    days_left = duration_days * left
    return math.ceil(round(days_left, 6 if unrounded else 1)), (round(amount * left, 2) if amount is not None else None)


def progress_records(
    project: Project, progress: ProjectProgress, activities: list[ProjectActivity], *, verified_logbooks: int, last_verified: date | None
) -> list[ProjectRecord]:
    """The project's and each activity's progress as of progress.as_of. Before the first approved
    logbook match there is no actual progress: only the planned % is given, and nothing is
    marked behind (as the progress page shows "—")."""
    has_actual = progress.work_days_counted > 0
    as_of = progress.as_of
    if has_actual:
        text = (
            f"As of {as_of.isoformat()}, project {project.project_code}: planned {_percent(progress.planned_percent)}, actual "
            f"{_percent(progress.actual_percent)}, slippage {progress.slippage:g} percentage points ({STATUS_PHRASES[progress.status]}). "
            f"Weighted by {'planned amount' if progress.weighting == 'amount' else 'duration'}; {progress.work_days_counted} work days counted "
            f"on {verified_logbooks} verified Daily Logbooks"
            + (f", the latest of {last_verified.isoformat()}." if last_verified else ".")
        )
        late = [row.code for row in progress.late_critical]
        behind = [row.code for row in progress.activities if is_behind(row)]
        if late:
            text += f" Late critical-path activities: {', '.join(late)}."
        if behind:
            text += f" {len(behind)} activities behind schedule: {', '.join(behind)}."
    else:
        text = (
            f"As of {as_of.isoformat()}, project {project.project_code}: planned {_percent(progress.planned_percent)}. No logbook line "
            f"has been approved as PERT-CPM work yet, so there is no actual progress ({verified_logbooks} verified Daily Logbooks)."
        )
    records = [
        _record(
            project, PROJECT_PROGRESS, "project", text, source_id=str(project.id), day=as_of, as_of=as_of.isoformat(),
            status=progress.status if has_actual else None, slippage=progress.slippage if has_actual else None,
        )
    ]
    by_code = {activity.code: activity for activity in activities}
    for row in progress.activities:
        activity = by_code.get(row.code)
        if activity is None:
            continue
        behind = has_actual and is_behind(row)
        text = f"As of {as_of.isoformat()}, activity {row.code} ({row.description})" + (" on the critical path" if row.is_critical else "") + ": "
        if has_actual:
            # From the unrounded actual % (row.actual_percent has 2 decimals): the counted work days' credits.
            days_left, amount_left = remaining(activity.duration_days, activity.amount, actual_percent_on(row.work_days, as_of))
            text += (
                f"planned {_percent(row.planned_percent)}, actual {_percent(row.actual_percent)}, slippage {row.slippage:g} percentage points "
                f"({STATUS_PHRASES[status_for(row.slippage)]}); {len(row.work_days)} work days counted."
            )
            if row.actual_finish is not None:
                text += f" Finished {row.actual_finish.isoformat()}."
            elif row.actual_start is not None:
                text += f" Started {row.actual_start.isoformat()}" + (f"; forecast finish {row.forecast_finish.isoformat()}." if row.forecast_finish else ".")
            else:
                text += " No work day recorded yet."
            if row.delay_days > 0:
                text += f" {row.delay_days} days late."
            if row.late_critical:
                text += " Late critical-path activity: its delay moves the project finish."
            text += f" Remaining (estimated from the actual %): {days_left} of {activity.duration_days} work days"
            text += f", amount {_amount(amount_left)} of {_amount(activity.amount)}." if amount_left is not None and activity.amount is not None else "."
        else:
            text += f"planned {_percent(row.planned_percent)}; no actual progress yet (no approved logbook line)."
        records.append(
            _record(
                project, ACTIVITY_PROGRESS, row.code, text, source_id=f"{project.id}:{row.code}", day=as_of, activity_code=row.code,
                as_of=as_of.isoformat(), description=row.description, behind=behind, late_critical=has_actual and row.late_critical,
                slippage=row.slippage if has_actual else None, sort=activity.sort_order,
            )
        )
    return records


def build_records(
    project: Project,
    activities: list[ProjectActivity],
    logbooks: Iterable[DailyLogbook],
    links: Iterable[LogbookLineLink],
    progress: ProjectProgress | None,
    *,
    verified_logbooks: int = 0,
    last_verified: date | None = None,
) -> list[ProjectRecord]:
    """Every record of the project. Logbooks that are not verified and links that are not to an
    activity give no record; links of logbooks that are not verified are skipped too."""
    verified = {logbook.id for logbook in logbooks if logbook.status == "verified"}
    records = [project_record(project, activities)]
    records += [activity_record(project, activity) for activity in activities]
    records += [record for logbook in logbooks if (record := logbook_record(project, logbook)) is not None]
    descriptions = {activity.code: activity.description for activity in activities}
    records += [
        record for link in links if link.logbook_id in verified and (record := line_match_record(project, link, descriptions)) is not None
    ]
    if progress is not None and activities:
        records += progress_records(project, progress, activities, verified_logbooks=verified_logbooks, last_verified=last_verified)
    return records
