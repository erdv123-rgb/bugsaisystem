"""The project's progress in the layout of the official PERT-CPM sheet (pure, no database).

PLANNED comes from the baseline (the imported PERT-CPM schedule and its period headers); ACTUAL
comes only from the SWAs the Manager uploaded, as encoded (services/progress.py: each activity's
% on the latest SWA). The verified Daily Logbooks are site records: their approved work days are
drawn over the bars and their manpower and equipment are listed, but they earn no progress.
Every number of the sheet is worked out here; the page only draws it.

- Periods: the bar chart's period headers saved with the schedule; without them, calendar
  months from the project start (a first month shorter than 15 days is joined to the next one,
  as on the official sample: "March 28 - April 30, 2025"). Before a schedule exists, the blank
  sheet has the calendar months of the project's duration (blank_periods).
- Item rows: the baseline's columns, the planned bar (day offsets from the sheet's first day)
  and the logbook work days drawn over it (site records).
- Per period, the share of the PROJECT (percentage points, weighted as in progress.py) planned
  and achieved in that period: an activity's % at the end of the period minus its % at the end
  of the period before (the achieved % is its SWA %). Actual values stop at the latest SWA: a
  period that starts after it has no actual value (blank, not 0); without an SWA every actual
  value is blank.
- PLANNED / ACTUAL blocks: % per period, cumulative %, and the same as amounts of the total cost
  (only when the activities are weighted by amount).
- Manpower and equipment: per period, the average count per verified logbook day in the period
  (a role or item missing on a logbook counts 0 that day), rounded to a whole number; blank
  without a verified logbook in the period. Equipment marked not applicable is not counted.
"""

import calendar
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta

from rag_backend.services.progress import PlannedActivity, ProjectProgress, actual_percent_on, planned_percent

MERGE_STUB_DAYS = 15
_DIGITS = 2


@dataclass(frozen=True)
class SheetActivity:
    code: str
    item_no: str | None
    work_group: str | None
    description: str
    unit: str | None
    quantity: float | None
    unit_cost: float | None
    amount: float | None
    duration_days: int
    planned_start: date
    planned_finish: date
    is_critical: bool
    segments: tuple[tuple[date, date], ...] | None = None  # the bar's parts (progress.PlannedActivity)

    def planned(self) -> PlannedActivity:
        return PlannedActivity(
            self.code, self.description, self.duration_days, self.planned_start, self.planned_finish, self.is_critical,
            self.quantity, self.unit, self.amount, self.segments,
        )


@dataclass(frozen=True)
class PeriodInput:
    label: str
    start: date
    end: date


@dataclass(frozen=True)
class LogbookCounts:
    """One verified logbook's manpower (role -> persons) and equipment (name -> units)."""

    log_date: date
    manpower: Mapping[str, int]
    equipment: Mapping[str, int]


@dataclass(frozen=True)
class SheetPeriod:
    label: str
    start: date
    end: date
    start_day: int  # offset from the sheet's first day
    end_day: int  # first day after the period (exclusive)
    has_actual: bool  # the period starts on or before the latest SWA


@dataclass(frozen=True)
class SheetWorkDay:
    log_date: date
    day: int  # offset from the sheet's first day
    heavy_rain_hours: int  # a site record: no effect on the progress
    lines: list[str]  # the approved logbook lines (empty for those who may not see logbooks)


@dataclass(frozen=True)
class SheetRow:
    code: str
    item_no: str | None
    work_group: str | None
    description: str
    unit: str | None
    quantity: float | None
    unit_cost: float | None
    amount: float | None
    weight_percent: float
    duration_days: int
    planned_start: date
    planned_finish: date
    start_day: int
    end_day: int  # exclusive
    is_critical: bool
    late_critical: bool
    actual_percent: float
    completed_on: date | None
    planned_periods: list[float]  # percentage points of the project per period
    actual_periods: list[float | None]  # None: after the latest SWA (or no SWA)
    work_days: list[SheetWorkDay]


@dataclass(frozen=True)
class ResourceRow:
    name: str
    periods: list[int | None]  # average per verified logbook day; None: no logbook in the period


@dataclass
class ProgressSheet:
    project_name: str
    location: str
    duration_days: int
    project_start: date
    project_end: date
    first_day: date
    total_days: int
    weighting: str
    latest_verified_date: date | None
    verified_logbooks: int
    latest_swa_date: date | None
    total_cost: float | None
    periods: list[SheetPeriod]
    rows: list[SheetRow]
    planned_percent: list[float]
    planned_cumulative: list[float]
    planned_amount: list[float] | None
    planned_amount_cumulative: list[float] | None
    actual_percent: list[float | None]
    actual_cumulative: list[float | None]
    actual_amount: list[float | None] | None
    actual_amount_cumulative: list[float | None] | None
    manpower: list[ResourceRow] = field(default_factory=list)
    equipment: list[ResourceRow] = field(default_factory=list)
    logbook_days: list[int] = field(default_factory=list)  # verified logbooks per period


def _round(value: float) -> float:
    return round(value + 0.0, _DIGITS)


def period_label(start: date, end: date) -> str:
    """"May 1 - 31, 2025", "March 28 - April 30, 2025", "December 15, 2025 - January 14, 2026"."""
    if (start.year, start.month) == (end.year, end.month):
        return f"{start:%B} {start.day} - {end.day}, {start.year}"
    if start.year == end.year:
        return f"{start:%B} {start.day} - {end:%B} {end.day}, {start.year}"
    return f"{start:%B} {start.day}, {start.year} - {end:%B} {end.day}, {end.year}"


def _month_end(day: date) -> date:
    return date(day.year, day.month, calendar.monthrange(day.year, day.month)[1])


def calendar_periods(start: date, last: date) -> list[PeriodInput]:
    """Calendar months from `start` to `last` (inclusive); a first month shorter than
    MERGE_STUB_DAYS is joined to the next one."""
    periods: list[PeriodInput] = []
    cursor = start
    while cursor <= last:
        end = _month_end(cursor)
        if not periods and (end - cursor).days + 1 < MERGE_STUB_DAYS and end < last:
            end = _month_end(end + timedelta(days=1))
        end = min(end, last)
        periods.append(PeriodInput(period_label(cursor, end), cursor, end))
        cursor = end + timedelta(days=1)
    return periods


def blank_periods(project_start: date, project_end: date) -> list[SheetPeriod]:
    """The blank sheet's periods before a schedule exists: calendar months of the project's
    duration (day offsets from the project start), none with actual values."""
    return [
        SheetPeriod(period.label, period.start, period.end, (period.start - project_start).days, (period.end - project_start).days + 1, False)
        for period in calendar_periods(project_start, project_end)
    ]


def _average(values: list[int]) -> int:
    """Rounded half up to a whole number."""
    return int(sum(values) / len(values) + 0.5)


def _resources(counts: list[LogbookCounts], periods: list[PeriodInput], kind: str, order: tuple[str, ...]) -> list[ResourceRow]:
    names = {name for logbook in counts for name, value in getattr(logbook, kind).items() if value > 0}
    ordered = [name for name in order if name in names] + sorted(names - set(order))
    rows = []
    for name in ordered:
        cells: list[int | None] = []
        for period in periods:
            days = [logbook for logbook in counts if period.start <= logbook.log_date <= period.end]
            cells.append(_average([getattr(logbook, kind).get(name, 0) for logbook in days]) if days else None)
        rows.append(ResourceRow(name, cells))
    return rows


def _running(values: list[float | None]) -> list[float | None]:
    total, result = 0.0, []
    for value in values:
        if value is None:
            result.append(None)
            continue
        total += value
        result.append(_round(total))
    return result


def build_sheet(
    *,
    project_name: str,
    location: str,
    project_start: date,
    project_end: date,
    activities: list[SheetActivity],
    saved_periods: list[PeriodInput],
    progress: ProjectProgress,
    counts: list[LogbookCounts],
    latest: date | None,
    show_lines: bool,
    manpower_order: tuple[str, ...] = (),
    equipment_order: tuple[str, ...] = (),
) -> ProgressSheet:
    """The sheet for the activities (non-empty) and their progress (project_progress of the same activities)."""
    first_day = min([project_start, *(a.planned_start for a in activities), *(p.start for p in saved_periods)])
    last_day = max([project_end, *(a.planned_finish for a in activities), *(p.end for p in saved_periods)])
    periods = saved_periods or calendar_periods(first_day, last_day)
    offset = lambda day: (day - first_day).days  # noqa: E731

    swa_date = progress.swa.as_of if progress.swa is not None else None

    def actual_cutoff(period: PeriodInput) -> date | None:
        """The date up to which a period's actual progress counts, or None (after the latest SWA)."""
        if swa_date is None or period.start > swa_date:
            return None
        return min(period.end, swa_date)

    by_code = {row.code: row for row in progress.activities}
    rows: list[SheetRow] = []
    planned_sums = [0.0] * len(periods)  # unrounded, for the PLANNED and ACTUAL blocks
    actual_sums = [0.0] * len(periods)
    for activity in activities:
        result = by_code[activity.code]
        planned = activity.planned()
        weight = result.weight
        steps = result.swa_steps
        planned_periods: list[float] = []
        actual_periods: list[float | None] = []
        for index, period in enumerate(periods):
            before = period.start - timedelta(days=1)
            share = weight * (planned_percent(planned, period.end) - planned_percent(planned, before))
            planned_sums[index] += share
            planned_periods.append(_round(share))
            cutoff = actual_cutoff(period)
            if cutoff is None:
                actual_periods.append(None)
                continue
            done = weight * (actual_percent_on(steps, cutoff) - actual_percent_on(steps, before))
            actual_sums[index] += done
            actual_periods.append(_round(done))
        rows.append(
            SheetRow(
                code=activity.code, item_no=activity.item_no, work_group=activity.work_group, description=activity.description,
                unit=activity.unit, quantity=activity.quantity, unit_cost=activity.unit_cost, amount=activity.amount,
                weight_percent=_round(weight * 100), duration_days=activity.duration_days,
                planned_start=activity.planned_start, planned_finish=activity.planned_finish,
                start_day=offset(activity.planned_start), end_day=offset(activity.planned_finish) + 1,
                is_critical=activity.is_critical, late_critical=result.late_critical, actual_percent=result.actual_percent,
                completed_on=result.completed_on, planned_periods=planned_periods, actual_periods=actual_periods,
                work_days=[
                    SheetWorkDay(
                        log_date=day.log_date, day=offset(day.log_date), heavy_rain_hours=day.heavy_rain_hours,
                        lines=list(day.lines) if show_lines else [],
                    )
                    for day in result.work_days
                ],
            )
        )

    planned_totals = [_round(value) for value in planned_sums]
    actual_totals: list[float | None] = [
        None if actual_cutoff(period) is None else _round(actual_sums[index]) for index, period in enumerate(periods)
    ]
    by_amount = progress.weighting == "amount"
    total_cost = _round(sum(a.amount for a in activities if a.amount is not None and a.duration_days > 0)) if by_amount else None

    def amounts(percents: list[float | None]) -> list[float | None]:
        return [None if value is None else _round(value / 100 * total_cost) for value in percents]  # type: ignore[operator]

    planned_cumulative = _running(planned_totals)
    actual_cumulative = _running(actual_totals)
    return ProgressSheet(
        project_name=project_name,
        location=location,
        duration_days=(project_end - project_start).days + 1,
        project_start=project_start,
        project_end=project_end,
        first_day=first_day,
        total_days=offset(last_day) + 1,
        weighting=progress.weighting,
        latest_verified_date=latest,
        verified_logbooks=len(counts),
        latest_swa_date=swa_date,
        total_cost=total_cost,
        periods=[
            SheetPeriod(period.label, period.start, period.end, offset(period.start), offset(period.end) + 1, actual_cutoff(period) is not None)
            for period in periods
        ],
        rows=rows,
        planned_percent=planned_totals,
        planned_cumulative=planned_cumulative,  # type: ignore[arg-type]
        planned_amount=amounts(planned_totals) if by_amount else None,  # type: ignore[arg-type]
        planned_amount_cumulative=amounts(planned_cumulative) if by_amount else None,  # type: ignore[arg-type]
        actual_percent=actual_totals,
        actual_cumulative=actual_cumulative,
        actual_amount=amounts(actual_totals) if by_amount else None,
        actual_amount_cumulative=amounts(actual_cumulative) if by_amount else None,
        manpower=_resources(counts, periods, "manpower", manpower_order),
        equipment=_resources(counts, periods, "equipment", equipment_order),
        logbook_days=[sum(1 for logbook in counts if period.start <= logbook.log_date <= period.end) for period in periods],
    )


def _count(field_value: object) -> int:
    """A verified count ({"value": "18", ...}) as a number; 0 when blank or not a whole number."""
    value = field_value.get("value", "") if isinstance(field_value, dict) else ""
    return int(value) if isinstance(value, str) and value.strip().isdigit() else 0


def logbook_counts(log_date: date, data: Mapping | None) -> LogbookCounts:
    """The manpower and equipment of a verified logbook's values (LogbookData shape)."""
    data = data or {}
    manpower: dict[str, int] = {}
    for role, value in (data.get("manpower") or {}).items():
        manpower[role] = manpower.get(role, 0) + _count(value)
    for row in data.get("manpowerOthers") or []:
        name = ((row.get("name") or {}).get("value") or "").strip() if isinstance(row, dict) else ""
        if name:
            manpower[name] = manpower.get(name, 0) + _count(row.get("count"))
    equipment: dict[str, int] = {}
    rows = [(name, row) for name, row in (data.get("equipment") or {}).items()]
    rows += [(((row.get("name") or {}).get("value") or "").strip(), row) for row in data.get("equipmentOthers") or [] if isinstance(row, dict)]
    for name, row in rows:
        if not name or not isinstance(row, dict) or (row.get("status") or {}).get("value") == "not_applicable":
            continue
        equipment[name] = equipment.get(name, 0) + _count(row.get("units"))
    return LogbookCounts(log_date, manpower, equipment)
