"""Actual progress of a project: work days from verified Daily Logbooks vs. the PERT-CPM plan.

Pure calculations (no database), like pert_cpm.py. The inputs are the project's saved PERT-CPM
activities (the baseline: PLANNED), the activity lines of VERIFIED logbooks that the site
engineer approved as matches of an activity (ACTUAL), and each verified logbook's weather
clock. The official logbook has no quantity or percent field, so actual progress is estimated
from the work days; nothing is typed in. Everything is computed here, on the backend; the
frontend only shows it.

Definitions:
- Day convention: an activity of D days runs on planned_start .. planned_finish inclusive
  (pert_cpm.planned_dates), and progress is counted at the END of each day.
- Planned % of an activity on day d: 0 before planned_start, 100 from planned_finish on,
  otherwise (d - planned_start + 1) / (planned_finish - planned_start + 1) x 100: linear over the
  stored planned dates (for a CPM schedule they span exactly D days; dates from the PERT-CPM
  file's Start/Finish columns or bar chart may differ). A milestone (D = 0) is 0 before its date
  and 100 from it.
- Work day: a verified logbook date on which the activity has an approved match. Several lines
  for the same activity on the same date count once.
- Weather factor of a work day: the share of the working hours 7:00-17:00 on that logbook's
  weather clock NOT marked heavy rain (10 hour slots). No weather data counts as 1.0.
- Day credit: weather factor / D (No. of Days) x 100 percentage points of the activity.
- Actual % of an activity on day d: the sum of its day credits up to d, never above 100. An
  approved "completed" hint makes it 100 from that date. A milestone (D = 0) earns no credit:
  it reaches 100 only with an approved completion.
- Weight (SWA "Wt.%"): amount / total amount when every activity that is NOT a milestone has
  an amount above 0; otherwise duration / total duration. Milestones (0 days) weigh 0 either
  way: they carry no work, and any amount on them is left out of the total.
- Project planned % and actual % = sum of weight x activity %, for every day from the project
  start; the actual line stops at the latest verified logbook.
- Slippage = actual % - planned % (negative = behind), as in src/lib/forms/monthly.ts.
  Status: far ahead >= +15, ahead >= +5, behind <= -5, critical <= -15, otherwise on track.
  The project's contractors are notified when the status CHANGES to far ahead, ahead, behind
  or critical (routes.py, after links or the PERT-CPM change).
- Delay days: actual finish (or, when not finished, a forecast finish) - planned_finish, never
  below 0. Forecast: from the current rate (actual % / days from actual start to the last
  work day); an activity not started after its planned start is assumed to start today.
- Late critical activity: on the critical path and delayed (delay days > 0), or with an
  activity slippage of SLIPPAGE_BEHIND or worse; one only slightly behind is not flagged.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta

# Thresholds (slippage in percentage points, project or activity), confirmed with the user.
# Checked from the extremes inwards; anything between -5 and +5 (exclusive) is on track.
SLIPPAGE_FAR_AHEAD = 15.0  # far ahead of schedule: >= +15
SLIPPAGE_AHEAD = 5.0  # ahead of schedule: >= +5
SLIPPAGE_BEHIND = -5.0  # behind schedule: <= -5, needs attention
SLIPPAGE_CRITICAL = -15.0  # critically behind: <= -15, a catch-up plan is needed
STATUSES: tuple[str, ...] = ("far_ahead", "ahead", "on_track", "behind", "critical")
# Status changes the project's contractors are notified about (returning to on track is not).
NOTIFIED_STATUSES: tuple[str, ...] = ("far_ahead", "ahead", "behind", "critical")
STATUS_PHRASES: dict[str, str] = {
    "far_ahead": "far ahead of schedule",
    "ahead": "ahead of schedule",
    "on_track": "on track",
    "behind": "behind schedule",
    "critical": "critically behind schedule",
}

WEIGHT_BY_AMOUNT = "amount"
WEIGHT_BY_DURATION = "duration"

# The working hours on the logbook's weather clock, 7:00 A.M. to 5:00 P.M.: "am-7" is 7:00-8:00
# A.M. and "pm-4" is 4:00-5:00 P.M. (logbook_extraction.WEATHER_SLOTS).
WORK_HOUR_SLOTS: tuple[str, ...] = (*(f"am-{hour}" for hour in range(7, 12)), *(f"pm-{hour}" for hour in range(5)))
HEAVY_RAIN = "heavy_rain"

# Rounding of the reported percentages (the totals are summed before rounding).
PERCENT_DIGITS = 2
_EPSILON = 1e-9


@dataclass(frozen=True)
class PlannedActivity:
    code: str
    description: str
    duration_days: int
    planned_start: date
    planned_finish: date
    is_critical: bool
    quantity: float | None = None
    unit: str | None = None
    amount: float | None = None


@dataclass(frozen=True)
class ApprovedMatch:
    """A verified logbook line the site engineer approved as work on an activity."""

    activity_code: str
    log_date: date
    line_text: str = ""
    completed: bool = False  # the line says the activity was completed, and that was approved


@dataclass(frozen=True)
class WorkDay:
    """One verified logbook date on which an activity was worked on (estimated progress)."""

    log_date: date
    weather_factor: float  # 0..1
    heavy_rain_hours: int  # of the working hours 7:00-17:00
    credit: float  # percentage points of the activity earned that day (0 for a milestone)
    lines: tuple[str, ...]  # the approved logbook lines of that date
    completed: bool  # an approved completion: the activity is 100% from this date


@dataclass(frozen=True)
class ActivityProgress:
    code: str
    description: str
    weight: float  # 0..1
    is_critical: bool
    planned_start: date
    planned_finish: date
    planned_percent: float
    actual_percent: float  # capped at 100
    slippage: float
    actual_start: date | None
    actual_finish: date | None
    last_progress_date: date | None
    forecast_finish: date | None
    delay_days: int
    late_critical: bool
    completed_on: date | None  # the date of an approved completion (100% from then on)
    work_days: list[WorkDay] = field(default_factory=list)  # counted, up to the as-of date


@dataclass(frozen=True)
class CurvePoint:
    day: date
    planned: float
    actual: float | None  # None after the last day with verified data
    logbook: bool = False  # a verified logbook of this date exists


@dataclass(frozen=True)
class OrphanedProgress:
    """Work days on a code that is no longer in the PERT-CPM (kept, not counted)."""

    code: str
    work_days: int
    last_date: date


@dataclass
class ProjectProgress:
    as_of: date
    weighting: str
    planned_percent: float
    actual_percent: float
    slippage: float
    status: str
    activities: list[ActivityProgress] = field(default_factory=list)
    curve: list[CurvePoint] = field(default_factory=list)
    orphaned: list[OrphanedProgress] = field(default_factory=list)
    work_days_counted: int = 0

    @property
    def late_critical(self) -> list[ActivityProgress]:
        return [activity for activity in self.activities if activity.late_critical]


def _round(value: float) -> float:
    return round(value + 0.0, PERCENT_DIGITS)


def status_for(slippage: float) -> str:
    if slippage <= SLIPPAGE_CRITICAL:
        return "critical"
    if slippage <= SLIPPAGE_BEHIND:
        return "behind"
    if slippage >= SLIPPAGE_FAR_AHEAD:
        return "far_ahead"
    if slippage >= SLIPPAGE_AHEAD:
        return "ahead"
    return "on_track"


def _plain(value: float) -> str:
    return f"{_round(value):g}"


def status_message(progress: "ProjectProgress") -> str:
    """The contractor's notice, e.g. "As of 2026-10-20 the project is ahead of schedule: planned 40%,
    actual 46%, slippage +6%." """
    sign = "+" if progress.slippage > 0 else ""
    return (
        f"As of {progress.as_of.isoformat()} the project is {STATUS_PHRASES[progress.status]}: planned "
        f"{_plain(progress.planned_percent)}%, actual {_plain(progress.actual_percent)}%, slippage {sign}{_plain(progress.slippage)}%."
    )


def planned_percent(activity: PlannedActivity, day: date) -> float:
    """Linear over the stored planned dates (for a CPM schedule they span exactly the duration;
    dates from the file's Start/Finish columns or bar chart may span more or fewer days)."""
    if activity.duration_days <= 0:
        return 100.0 if day >= activity.planned_finish else 0.0
    if day < activity.planned_start:
        return 0.0
    if day >= activity.planned_finish:
        return 100.0
    span = (activity.planned_finish - activity.planned_start).days + 1
    return ((day - activity.planned_start).days + 1) / span * 100


def weights(activities: list[PlannedActivity]) -> tuple[dict[str, float], str]:
    """Each activity's weight (summing to 1) and the method used. Milestones weigh 0."""
    if not activities:
        return {}, WEIGHT_BY_DURATION
    work = [activity for activity in activities if activity.duration_days > 0]
    if not work:  # only milestones: each counts the same
        return {activity.code: 1 / len(activities) for activity in activities}, WEIGHT_BY_DURATION
    if all(activity.amount is not None and activity.amount > 0 for activity in work):
        total = sum(activity.amount for activity in work)  # type: ignore[misc]
        return {a.code: (a.amount / total if a.duration_days > 0 else 0.0) for a in activities}, WEIGHT_BY_AMOUNT  # type: ignore[operator]
    total_days = sum(activity.duration_days for activity in work)
    return {a.code: (a.duration_days / total_days if a.duration_days > 0 else 0.0) for a in activities}, WEIGHT_BY_DURATION


# --- Work days ---------------------------------------------------------------------------------------


def heavy_rain_hours(weather: Mapping[str, str] | None) -> int:
    """Working hours (7:00-17:00) marked heavy rain on the weather clock."""
    return sum(1 for slot in WORK_HOUR_SLOTS if (weather or {}).get(slot) == HEAVY_RAIN)


def weather_factor(weather: Mapping[str, str] | None) -> float:
    """Share of the working hours NOT marked heavy rain; 1.0 without weather data."""
    return (len(WORK_HOUR_SLOTS) - heavy_rain_hours(weather)) / len(WORK_HOUR_SLOTS)


def work_days(
    activity: PlannedActivity, matches: list[ApprovedMatch], logbooks: Mapping[date, Mapping[str, str] | None]
) -> list[WorkDay]:
    """The activity's work days, oldest first: one per date with an approved match (several lines
    of one date count once). `logbooks` maps each verified logbook date to its weather clock."""
    by_date: dict[date, list[ApprovedMatch]] = {}
    for match in matches:
        if match.activity_code == activity.code:
            by_date.setdefault(match.log_date, []).append(match)
    days = []
    for log_date in sorted(by_date):
        weather = logbooks.get(log_date)
        factor = weather_factor(weather)
        lines = tuple(dict.fromkeys(match.line_text for match in by_date[log_date] if match.line_text))
        days.append(
            WorkDay(
                log_date=log_date,
                weather_factor=factor,
                heavy_rain_hours=heavy_rain_hours(weather),
                credit=factor / activity.duration_days * 100 if activity.duration_days > 0 else 0.0,
                lines=lines,
                completed=any(match.completed for match in by_date[log_date]),
            )
        )
    return days


def actual_percent_on(days: list[WorkDay], day: date) -> float:
    """The activity's actual % at the end of `day`: its day credits so far, capped at 100, or 100
    from an approved completion on."""
    total = 0.0
    for work_day in days:
        if work_day.log_date > day:
            break
        if work_day.completed:
            return 100.0
        total += work_day.credit
    return min(total, 100.0)


def activity_progress(activity: PlannedActivity, days: list[WorkDay], weight: float, as_of: date) -> ActivityProgress:
    counted = [work_day for work_day in days if work_day.log_date <= as_of]
    running = 0.0
    actual_finish = completed_on = None
    for work_day in counted:
        running += work_day.credit
        if work_day.completed and completed_on is None:
            completed_on = work_day.log_date
        if actual_finish is None and (work_day.completed or running >= 100 - _EPSILON):
            actual_finish = work_day.log_date
    actual = actual_percent_on(counted, as_of)
    planned = planned_percent(activity, as_of)
    actual_start = counted[0].log_date if counted else None
    last_date = counted[-1].log_date if counted else None

    forecast = None
    if actual_finish is None:
        if actual_start is not None and last_date is not None and actual > 0:
            rate = actual / ((last_date - actual_start).days + 1)  # percent per day so far
            forecast = max(last_date + timedelta(days=math.ceil((100 - actual) / rate - _EPSILON)), as_of)
        elif as_of > activity.planned_start:
            # Not started (or, a milestone, not completed) after its planned start: assumed to start today.
            forecast = as_of + timedelta(days=max(activity.duration_days - 1, 0))
    finish = actual_finish or forecast
    delay = max((finish - activity.planned_finish).days, 0) if finish is not None else 0
    # Only a critical activity that is delayed, or at least "behind" (slippage <= -5), is flagged.
    late_critical = activity.is_critical and (delay > 0 or _round(actual - planned) <= SLIPPAGE_BEHIND)
    return ActivityProgress(
        code=activity.code,
        description=activity.description,
        weight=weight,
        is_critical=activity.is_critical,
        planned_start=activity.planned_start,
        planned_finish=activity.planned_finish,
        planned_percent=_round(planned),
        actual_percent=_round(actual),
        slippage=_round(actual - planned),
        actual_start=actual_start,
        actual_finish=actual_finish,
        last_progress_date=last_date,
        forecast_finish=forecast,
        delay_days=delay,
        late_critical=late_critical,
        completed_on=completed_on,
        work_days=counted,
    )


def _curve(
    activities: list[PlannedActivity], days_by_code: dict[str, list[WorkDay]], weight: dict[str, float], first: date, last: date,
    actual_through: date | None, logbook_dates: set[date],
) -> list[CurvePoint]:
    """The project's planned and actual % for every day from `first` to `last`; the actual line
    stops at `actual_through` (the latest verified logbook)."""
    points: list[CurvePoint] = []
    day = first
    while day <= last:
        planned = sum(weight[a.code] * planned_percent(a, day) for a in activities)
        actual = None
        if actual_through is not None and day <= actual_through:
            actual = _round(sum(weight[a.code] * actual_percent_on(days_by_code[a.code], day) for a in activities))
        points.append(CurvePoint(day, _round(planned), actual, day in logbook_dates))
        day += timedelta(days=1)
    return points


def project_progress(
    activities: list[PlannedActivity],
    matches: list[ApprovedMatch],
    as_of: date,
    *,
    logbooks: Mapping[date, Mapping[str, str] | None] | None = None,
    actual_through: date | None = None,
    project_start: date | None = None,
) -> ProjectProgress | None:
    """The project's progress as of a date, or None without PERT-CPM activities.

    logbooks: every verified logbook date with its weather clock (None: no weather data).
    actual_through: the last day the actual curve is drawn to (the latest verified logbook,
    never after as_of); without it the curve has no actual line.
    project_start: the first day of the curve (default: the earliest planned start).
    """
    if not activities:
        return None
    logbooks = logbooks or {}
    weight, method = weights(activities)
    codes = {activity.code for activity in activities}
    days_by_code = {activity.code: work_days(activity, matches, logbooks) for activity in activities}
    orphaned: dict[str, set[date]] = {}
    for match in matches:
        if match.activity_code not in codes:
            orphaned.setdefault(match.activity_code, set()).add(match.log_date)

    rows = [activity_progress(activity, days_by_code[activity.code], weight[activity.code], as_of) for activity in activities]
    planned = sum(weight[a.code] * planned_percent(a, as_of) for a in activities)
    actual = sum(weight[a.code] * actual_percent_on(days_by_code[a.code], as_of) for a in activities)
    through = min(actual_through, as_of) if actual_through is not None else None
    first = min(activity.planned_start for activity in activities)
    if project_start is not None:
        first = min(first, project_start)
    last = max(max(activity.planned_finish for activity in activities), as_of)
    slippage = actual - planned
    return ProjectProgress(
        as_of=as_of,
        weighting=method,
        planned_percent=_round(planned),
        actual_percent=_round(actual),
        slippage=_round(slippage),
        status=status_for(_round(slippage)),
        activities=rows,
        curve=_curve(activities, days_by_code, weight, first, last, through, set(logbooks)),
        orphaned=[OrphanedProgress(code, len(dates), max(dates)) for code, dates in sorted(orphaned.items())],
        work_days_counted=sum(len(row.work_days) for row in rows),
    )


# --- Typed accomplishment (until the link API stops accepting it) ---------------------------------------
# The link API still checks a typed quantity or percent; it no longer counts toward progress.


class ProgressError(ValueError):
    """A typed accomplishment that cannot be accepted (for example above 100%)."""


@dataclass(frozen=True)
class ProgressEntry:
    """One day's typed accomplishment on one activity (from one linked logbook line)."""

    activity_code: str
    log_date: date
    quantity: float | None = None
    percent: float | None = None


def uses_quantity(activity: PlannedActivity) -> bool:
    return activity.quantity is not None and activity.quantity > 0


def entry_percent(activity: PlannedActivity, entry: ProgressEntry) -> float | None:
    if entry.quantity is not None:
        return entry.quantity / activity.quantity * 100 if uses_quantity(activity) else None  # type: ignore[operator]
    return entry.percent


def recorded_percent(activity: PlannedActivity, entries: list[ProgressEntry]) -> float:
    return sum(share for entry in entries if (share := entry_percent(activity, entry)) is not None)


def check_new_entry(activity: PlannedActivity, others: list[ProgressEntry], *, quantity: float | None, percent: float | None) -> None:
    if uses_quantity(activity):
        if quantity is None or percent is not None:
            raise ProgressError(f"Activity {activity.code} is measured in {activity.unit or 'units'}: enter the quantity done that day.")
        if quantity < 0 or not math.isfinite(quantity):
            raise ProgressError("Enter a quantity of 0 or more.")
        share = quantity / activity.quantity * 100  # type: ignore[operator]
    else:
        if percent is None or quantity is not None:
            raise ProgressError(f"Activity {activity.code} has no quantity: enter the percent of the activity done that day.")
        if not math.isfinite(percent) or not 0 <= percent <= 100:
            raise ProgressError("Enter a percent from 0 to 100.")
        share = percent
    already = recorded_percent(activity, others)
    if already + share > 100 + _EPSILON:
        left = max(100 - already, 0.0)
        if uses_quantity(activity):
            left_quantity = left / 100 * activity.quantity  # type: ignore[operator]
            raise ProgressError(
                f"Activity {activity.code} would reach {_round(already + share):g}% "
                f"({_round(already / 100 * activity.quantity + quantity):g} of {activity.quantity:g} {activity.unit or 'units'}). "  # type: ignore[operator]
                f"At most {_round(left_quantity):g} {activity.unit or 'units'} can still be recorded."
            )
        raise ProgressError(f"Activity {activity.code} would reach {_round(already + share):g}%. At most {_round(left):g}% can still be recorded.")
