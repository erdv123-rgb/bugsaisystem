"""The project data a construction recommendation may use, as numbered facts.

Every fact has an ID (P1, S1, B1, A0.., G0.., W0..W7) that a recommendation must cite, so each
recommendation can be traced to real data. Only data that actually exists is included.
Data the thesis design calls for but that the system does not store yet is listed in
MISSING_DATA with the integration it needs, so it is reported instead of being guessed.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from rag_backend.database.models import DocumentMetadata, Project, ProjectActivity
from rag_backend.services.pert_cpm import summarize
from rag_backend.services.progress import SLIPPAGE_BEHIND, STATUS_PHRASES, ActivityProgress, ProjectProgress
from rag_backend.services.weather_service import Forecast

WMO_DESCRIPTIONS: dict[int, str] = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Depositing rime fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Dense drizzle", 56: "Light freezing drizzle", 57: "Freezing drizzle",
    61: "Slight rain", 63: "Rain", 65: "Heavy rain", 66: "Light freezing rain", 67: "Freezing rain",
    71: "Slight snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Slight rain showers", 81: "Rain showers", 82: "Violent rain showers",
    85: "Slight snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with slight hail", 99: "Thunderstorm with heavy hail",
}


@dataclass(frozen=True)
class Fact:
    id: str
    source: str  # "project" | "schedule" | "pert_cpm" | "weather"
    label: str
    text: str


@dataclass(frozen=True)
class MissingData:
    key: str
    label: str
    reason: str
    integration_needed: str


# Construction data the recommendations are designed to use but that is not stored as
# structured data yet. When one of these becomes available, add it as facts here and
# remove it from this list.
MISSING_DATA: tuple[MissingData, ...] = (
    MissingData(
        "pert_cpm_activities",
        "PERT-CPM activities, durations, dependencies and deadlines",
        "The PERT-CPM is stored as the original file only; its activities are not available as data.",
        "Structured activity records for each project, imported by a manager from the item table of the "
        "PERT-CPM Excel/CSV file on Schedule setup.",
    ),
    MissingData(
        "daily_logbook",
        "Daily Log Book entries (manpower, equipment, activities, weather, concerns)",
        "Daily Log Book scans are uploaded, read with OCR, reviewed by the Site Engineer and stored per project "
        "and date, but logbook entries are not used by the recommendations yet.",
        "Adding the project's verified Daily Log Book entries to the recommendation facts.",
    ),
    MissingData(
        "accomplishment",
        "Actual accomplishment and progress percentages",
        "Weekly and monthly accomplishment reports are blank forms only; no progress records are stored.",
        "Stored accomplishment records (weekly/monthly reports or Daily Log Book progress) linked to PERT-CPM activities.",
    ),
    MissingData(
        "costs",
        "Project costs and contract amount",
        "The project record has no cost fields, and PERT-CPM costing is in the file only.",
        "Cost fields on the project or structured PERT-CPM cost data.",
    ),
)

# Replaces "costs" once planned activity costs have been entered.
ACTUAL_COSTS_MISSING = MissingData(
    "actual_costs",
    "Actual costs and the contract amount",
    "Only the planned activity costs from the PERT-CPM are available; no actual costs are recorded.",
    "Stored actual cost records, or the contract amount on the project.",
)

# Replaces "daily_logbook" once verified logbook lines have been linked to PERT-CPM activities.
LOGBOOK_PARTLY_USED = MissingData(
    "daily_logbook",
    "Daily Log Book entries (manpower, equipment, concerns)",
    "Only the work days of verified Daily Log Book activity lines approved as PERT-CPM activities (with heavy rain "
    "in working hours) are used; the logbooks' manpower, equipment and concerns are not used by the recommendations yet.",
    "Adding the rest of the project's verified Daily Log Book entries to the recommendation facts.",
)

# Activities are listed one by one when they are planned within this many days from today.
ACTIVITY_WINDOW_DAYS = 14
MAX_ACTIVITY_FACTS = 40
# Activities behind schedule listed as separate progress facts (late critical ones first).
MAX_PROGRESS_FACTS = 20


@dataclass
class ProjectContext:
    project_id: str
    facts: list[Fact] = field(default_factory=list)
    missing: list[MissingData] = field(default_factory=lambda: list(MISSING_DATA))
    weather_status: str = "not-loaded"  # "ok" | "no-coordinates" | "unavailable"

    @property
    def fact_ids(self) -> set[str]:
        return {fact.id for fact in self.facts}

    def has_actionable_data(self) -> bool:
        """Weather or construction data beyond the bare project record and dates."""
        return any(fact.source not in ("project", "schedule", "pert_cpm") for fact in self.facts)


def _number(value: float) -> str:
    return f"{value:g}"


def _describe(code: int | None) -> str:
    return WMO_DESCRIPTIONS.get(code, "unknown conditions") if code is not None else "unknown conditions"


def _project_fact(project: Project) -> Fact:
    if project.latitude is not None and project.longitude is not None:
        where = f"site coordinates {project.latitude:g}, {project.longitude:g}"
    else:
        where = "no site coordinates set"
    return Fact(
        "P1", "project", "Project record",
        f"Project {project.name} ({project.project_code}) at {project.location} ({where}); "
        f"status: {project.status.replace('_', ' ')}.",
    )


def _schedule_fact(project: Project, today: date) -> Fact:
    start, end = project.start_date, project.end_date
    total = (end - start).days
    text = f"Planned schedule from {start.isoformat()} to {end.isoformat()} ({total} calendar days). Today is {today.isoformat()}. "
    if today < start:
        text += f"The planned start is in {(start - today).days} days."
    elif today > end:
        text += f"The planned end date passed {(today - end).days} days ago (project status: {project.status.replace('_', ' ')})."
    else:
        elapsed = (today - start).days
        share = round(100 * elapsed / total) if total > 0 else 100
        text += f"{elapsed} days have passed and {(end - today).days} days remain ({share}% of the planned duration)."
    text += " This is calendar time only, not actual progress."
    return Fact("S1", "schedule", "Planned schedule (project dates)", text)


# How each kind of saved schedule got its planned dates (ProjectActivity.source).
_DATES_FROM = {
    "import_cpm": "planned dates computed with CPM from its predecessors and durations",
    "import_dates": "planned dates from its Start and Finish columns",
    "import_bars": "planned dates read from its bar chart",
}


def _baseline_fact(baseline: DocumentMetadata | None, source: str | None = None) -> Fact:
    """source: how the saved activities were entered (ProjectActivity.source), None without any."""
    if baseline is None:
        return Fact("B1", "pert_cpm", "PERT-CPM baseline", "No PERT-CPM baseline has been uploaded for this project.")
    if source is None:
        about = "Its activities, durations, dependencies and costs are not available as data."
    elif source == "manual":
        about = "The file itself is not read; the activity data comes only from the entries typed in from it."
    else:
        about = "The activity data was imported from the item table of the PERT-CPM Excel/CSV file; the stored file is unchanged."
    return Fact(
        "B1", "pert_cpm", "PERT-CPM baseline",
        f"A PERT-CPM baseline file ({baseline.filename}) was uploaded on {baseline.upload_date.date().isoformat()}. {about}",
    )


def _weather_facts(forecast: Forecast) -> list[Fact]:
    units = forecast.units
    facts: list[Fact] = []
    if forecast.current is not None:
        now = forecast.current
        parts = [f"{_number(now.temperature)} {units['temperature']}", _describe(now.weather_code)]
        if now.precipitation is not None:
            parts.append(f"precipitation {_number(now.precipitation)} {units['precipitation']}")
        if now.wind_speed is not None:
            parts.append(f"wind {_number(now.wind_speed)} {units['wind_speed']}")
        facts.append(Fact("W0", "weather", f"Current weather ({now.time})", f"Current weather at the project site ({now.time}): " + ", ".join(parts) + "."))
    for index, day in enumerate(forecast.daily, start=1):
        parts = [
            _describe(day.weather_code),
            f"high {_number(day.temperature_max)} {units['temperature']}, low {_number(day.temperature_min)} {units['temperature']}",
        ]
        if day.precipitation_sum is not None:
            parts.append(f"rain {_number(day.precipitation_sum)} {units['precipitation']}")
        if day.precipitation_probability_max is not None:
            parts.append(f"chance of rain {_number(day.precipitation_probability_max)}{units['precipitation_probability']}")
        if day.wind_speed_max is not None:
            parts.append(f"max wind {_number(day.wind_speed_max)} {units['wind_speed']}")
        facts.append(Fact(f"W{index}", "weather", f"Forecast {day.date}", f"Forecast for {day.date}: " + ", ".join(parts) + "."))
    return facts


def _amount(value: float) -> str:
    return f"{value:,.2f}"


def _activity_fact(index: int, activity: ProjectActivity) -> Fact:
    where = f" (item {activity.item_no})" if activity.item_no else ""
    group = f" in {activity.work_group}" if activity.work_group else ""
    predecessors = ", ".join(activity.predecessors) if activity.predecessors else "none"
    if activity.total_float is None:
        timing = "float not available (the schedule has no dependencies)"
    else:
        timing = "on the critical path (no float)" if activity.is_critical else f"float {activity.total_float} days"
    typed = activity.source == "manual"
    text = (
        f"Activity {activity.code}{where}{group}: {activity.description}; duration {activity.duration_days} days; "
        f"planned {activity.planned_start.isoformat()} to {activity.planned_finish.isoformat()}; "
        f"predecessors: {predecessors}; {timing}; work setting: {activity.work_setting or 'not specified'}"
    )
    if activity.amount is not None:
        text += f"; planned cost {_amount(activity.amount)}"
        if activity.quantity is not None and activity.unit_cost is not None:
            text += f" ({activity.quantity:g} {activity.unit or 'units'} at {_amount(activity.unit_cost)} each)"
    text += f". Planned schedule {'typed in' if typed else 'imported'} from the PERT-CPM, not a record of actual progress."
    return Fact(f"A{index}", "activities", f"Activity {activity.code} ({'typed in' if typed else 'imported'})", text)


def _activity_facts(project: Project, activities: list[ProjectActivity], today: date, *, has_progress: bool = False) -> list[Fact]:
    summary = summarize(project.start_date, project.end_date, activities)
    window_end = today + timedelta(days=ACTIVITY_WINDOW_DAYS - 1)
    upcoming = [a for a in activities if a.planned_start <= window_end and a.planned_finish >= today]
    upcoming.sort(key=lambda a: (a.planned_start, a.sort_order))
    listed = upcoming[:MAX_ACTIVITY_FACTS]
    past = [a for a in activities if a.planned_finish < today]
    saved = max(a.created_at for a in activities).date().isoformat()
    path = summary.critical_path
    if path is None:
        path_text = "not available (the schedule has no dependencies)"
    else:
        path_text = " → ".join(path[:30]) + (" → …" if len(path) > 30 else "") if path else "none"
    source = activities[0].source
    cpm = source in ("manual", "import_cpm")

    if source == "manual":
        text = (
            f"{summary.activity_count} PERT-CPM activities were typed in from the contractor's PERT-CPM (by "
            f"{activities[0].entered_by}, saved {saved}); they were not extracted from the uploaded file. "
        )
    else:
        text = (
            f"{summary.activity_count} PERT-CPM activities were imported from the item table of the contractor's "
            f"PERT-CPM file (by {activities[0].entered_by}, saved {saved}), with {_DATES_FROM[source]}. "
        )
    text += (
        f"{'CPM schedule' if cpm else 'Schedule'} from {summary.planned_start.isoformat()} to "
        f"{summary.planned_finish.isoformat()} ({summary.project_duration_days} calendar days); critical path: {path_text}. "
    )
    if summary.exceeds_end_date:
        text += (
            f"The {'CPM ' if cpm else ''}schedule finishes {summary.days_beyond_end} days after the project end date "
            f"{project.end_date.isoformat()}. "
        )
    text += f"{len(upcoming)} activities are planned within the {ACTIVITY_WINDOW_DAYS} days from {today.isoformat()}"
    text += f" ({len(listed)} listed as separate facts). " if upcoming else ". "
    if past:
        codes = ", ".join(a.code for a in past[:20]) + (", …" if len(past) > 20 else "")
        text += f"{len(past)} activities were planned to finish before {today.isoformat()} ({codes}); "
        text += (
            "their actual progress is in the progress facts (G). "
            if has_progress
            else "their actual status is unknown because no progress records exist. "
        )
    if summary.total_amount is not None:
        text += (
            f"Planned cost entered for {summary.activities_with_cost} of {summary.activity_count} activities, "
            f"total {_amount(summary.total_amount)}."
        )
    else:
        text += "No planned costs were entered."
    facts = [Fact("A0", "activities", f"PERT-CPM activities summary ({'typed in' if source == 'manual' else 'imported'})", text.strip())]
    facts += [_activity_fact(index, activity) for index, activity in enumerate(listed, start=1)]
    return facts


def _percent(value: float) -> str:
    return f"{value:g}%"


def _progress_activity_fact(index: int, row: ActivityProgress) -> Fact:
    text = (
        f"Activity {row.code} ({row.description}){' on the critical path' if row.is_critical else ''}: "
        f"planned {_percent(row.planned_percent)}, actual {_percent(row.actual_percent)} "
        f"(slippage {row.slippage:g} percentage points); planned finish {row.planned_finish.isoformat()}"
    )
    if row.actual_finish is not None:
        text += f"; finished {row.actual_finish.isoformat()}"
    elif row.forecast_finish is not None:
        text += f"; forecast finish {row.forecast_finish.isoformat()}"
    if row.delay_days > 0:
        text += f"; {row.delay_days} days late"
    if row.actual_start is None:
        text += "; no work day recorded yet"
    text += "."
    if row.late_critical:
        text += " Late critical-path activity: its delay moves the project finish."
    return Fact(f"G{index}", "progress", f"Progress of activity {row.code}", text)


def _progress_facts(progress: ProjectProgress, verified_logbooks: int, last_verified: date | None) -> list[Fact]:
    """G0: the project's planned vs. actual progress; G1..: the activities behind schedule."""
    through = f"the latest verified logbook is of {last_verified.isoformat()}" if last_verified else "no logbook is verified yet"
    text = (
        f"As of {progress.as_of.isoformat()}: planned accomplishment {_percent(progress.planned_percent)}, actual "
        f"{_percent(progress.actual_percent)}, slippage {progress.slippage:g} percentage points "
        f"({STATUS_PHRASES[progress.status]}). Activities are weighted by "
        f"{'planned amount' if progress.weighting == 'amount' else 'duration'}. Actual progress is estimated from "
        f"{progress.work_days_counted} work days (verified logbook dates with an approved activity line, reduced for "
        f"heavy rain in working hours) on {verified_logbooks} verified Daily Log Books; {through}."
    )
    late = progress.late_critical
    if late:
        text += f" Late critical-path activities: {', '.join(row.code for row in late[:20])}."
    if progress.orphaned:
        text += f" Progress for {len(progress.orphaned)} codes no longer in the PERT-CPM is not counted."
    facts = [Fact("G0", "progress", "Actual progress vs. plan (verified Daily Log Books)", text)]
    behind = [row for row in progress.activities if row.late_critical or row.delay_days > 0 or row.slippage <= SLIPPAGE_BEHIND]
    behind.sort(key=lambda row: (not row.late_critical, row.slippage))
    facts += [_progress_activity_fact(index, row) for index, row in enumerate(behind[:MAX_PROGRESS_FACTS], start=1)]
    return facts


def build_project_context(
    project: Project,
    baseline: DocumentMetadata | None,
    forecast: Forecast | None,
    *,
    weather_status: str,
    today: date,
    activities: list[ProjectActivity] | None = None,
    progress: ProjectProgress | None = None,
    verified_logbooks: int = 0,
    last_verified: date | None = None,
) -> ProjectContext:
    """The facts for one project. `today` is the project's local date (the forecast's first day when known).

    Activities are only those already saved (and validated) by the backend. `progress` is the
    project's actual progress as of `today` (services/progress.py); its facts are added once at
    least one accomplishment has been recorded on a verified Daily Log Book.
    """
    context = ProjectContext(project_id=str(project.id), weather_status=weather_status)
    has_progress = progress is not None and progress.work_days_counted > 0
    context.facts.append(_project_fact(project))
    context.facts.append(_schedule_fact(project, today))
    context.facts.append(_baseline_fact(baseline, activities[0].source if activities else None))
    if activities:
        context.facts.extend(_activity_facts(project, activities, today, has_progress=has_progress))
        has_costs = any(activity.amount is not None for activity in activities)
        context.missing = [
            (ACTUAL_COSTS_MISSING if has_costs else item) if item.key == "costs" else item
            for item in MISSING_DATA
            if item.key != "pert_cpm_activities"
        ]
    if has_progress:
        context.facts.extend(_progress_facts(progress, verified_logbooks, last_verified))  # type: ignore[arg-type]
        context.missing = [
            LOGBOOK_PARTLY_USED if item.key == "daily_logbook" else item for item in context.missing if item.key != "accomplishment"
        ]
    if forecast is not None:
        context.facts.extend(_weather_facts(forecast))
    return context
