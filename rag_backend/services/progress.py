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
  otherwise the planned days up to d / planned_divisor x 100 (planned_percent). Imported from the
  bar chart, only the days inside the bar's parts count (a split bar is flat between its parts,
  as the PERT-CPM Excel counts each period's bar days / No. of Days); otherwise the days from
  planned_start. The divisor is No. of Days when it is within one day of those planned days, else
  the planned days. A milestone (D = 0) is 0 before its date and 100 from it.
- Work day: a verified logbook date on which the activity has an approved match. Several lines
  for the same activity on the same date count once.
- Weather factor of a work day: the share of the working hours 7:00-17:00 on that logbook's
  weather clock NOT marked heavy rain (10 hour slots). No weather data counts as 1.0.
- Day credit: MEASURED when the site engineer entered the quantity done on the approved lines of
  that date: the quantities (in the activity's unit) / the activity's PERT-CPM quantity x 100
  percentage points (a percent typed on older links counts as that percent). Otherwise ESTIMATED:
  weather factor / D (No. of Days) x 100 percentage points of the activity.
- Actual % of an activity on day d: the sum of its day credits up to d, never above 100. An
  approved "completed" hint makes it 100 from that date. A milestone (D = 0) earns no credit:
  it reaches 100 only with an approved completion.
- Weight (SWA "Wt.%"): amount / total amount when every activity that is NOT a milestone has
  an amount above 0; otherwise duration / total duration. Milestones (0 days) weigh 0 either
  way: they carry no work, and any amount on them is left out of the total.
- Project planned % and actual % = sum of weight x activity %, for every day from the project
  start; the actual line stops at the latest verified logbook.
- The SWA the manager uploaded (services/swa_excel.py) is the official actual on its date: each
  activity's % done on the SWA replaces what the site logs gave up to that date (a correction day
  on the SWA's date, from_swa), and the project's actual on that date is the SWA's total; the
  approved site-log work after it is added (the same day credits, weighted as above).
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
    # The parts of the activity's bar in the PERT-CPM bar chart (first and last day of each), when
    # the schedule was imported from the bars; None otherwise (planned_start..planned_finish).
    segments: tuple[tuple[date, date], ...] | None = None


@dataclass(frozen=True)
class ApprovedMatch:
    """A verified logbook line the site engineer approved as work on an activity."""

    activity_code: str
    log_date: date
    line_text: str = ""
    completed: bool = False  # the line says the activity was completed, and that was approved
    quantity: float | None = None  # the quantity done that day, in the activity's unit (measured)
    percent: float | None = None  # a percent typed on links saved before quantities (measured)


@dataclass(frozen=True)
class WorkDay:
    """One verified logbook date on which an activity was worked on (estimated progress)."""

    log_date: date
    weather_factor: float  # 0..1
    heavy_rain_hours: int  # of the working hours 7:00-17:00
    credit: float  # percentage points of the activity earned that day (0 for a milestone)
    lines: tuple[str, ...]  # the approved logbook lines of that date
    completed: bool  # an approved completion: the activity is 100% from this date
    measured: bool = False  # the credit comes from the quantity entered (not the work-day estimate)
    quantity: float | None = None  # the quantity done that day (measured days)
    from_swa: bool = False  # not a logbook day: the correction to the uploaded SWA's % on its date


@dataclass(frozen=True)
class SwaAnchor:
    """The latest uploaded SWA on or before the as-of date: its date, its total accomplishment to
    date and each activity's % done on it (by code)."""

    as_of: date
    total: float
    shares: Mapping[str, float]
    filename: str = ""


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
    swa: SwaAnchor | None = None  # the uploaded SWA the actual starts from, if any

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


def planned_divisor(planned_days: int, duration_days: int) -> int:
    """The days an activity's planned % is spread over: its No. of Days when that is within one
    day of the days it is drawn or dated on (a bar or Start-Finish span one day longer or shorter
    than No. of Days, as the PERT-CPM Excel counts it), otherwise those days."""
    return duration_days if abs(planned_days - duration_days) <= 1 else planned_days


def planned_percent(activity: PlannedActivity, day: date) -> float:
    """The days planned up to the end of `day` / planned_divisor x 100, capped at 100 and 100 from
    planned_finish on. With bar segments only the days that have a bar count (a bar split into
    4 + 4 days of 8 is 50% after its first part, then flat until its second part), as the PERT-CPM
    Excel counts each period's bar days / No. of Days; without them the days from planned_start."""
    if activity.duration_days <= 0:
        return 100.0 if day >= activity.planned_finish else 0.0
    if day < activity.planned_start:
        return 0.0
    if day >= activity.planned_finish:
        return 100.0
    if activity.segments:
        done = sum((min(end, day) - start).days + 1 for start, end in activity.segments if start <= day)
        planned_days = sum((end - start).days + 1 for start, end in activity.segments)
    else:
        done = (day - activity.planned_start).days + 1
        planned_days = (activity.planned_finish - activity.planned_start).days + 1
    return min(100.0, done / planned_divisor(planned_days, activity.duration_days) * 100)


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
        quantities = [match.quantity for match in by_date[log_date] if match.quantity is not None]
        percents = [match.percent for match in by_date[log_date] if match.percent is not None]
        quantity = sum(quantities) if quantities else None
        if quantity is not None and activity.quantity:
            credit, measured = quantity / activity.quantity * 100, True
        elif percents:
            credit, measured = sum(percents), True
        else:
            credit, measured = (factor / activity.duration_days * 100 if activity.duration_days > 0 else 0.0), False
        days.append(
            WorkDay(
                log_date=log_date,
                weather_factor=factor,
                heavy_rain_hours=heavy_rain_hours(weather),
                credit=credit,
                lines=lines,
                completed=any(match.completed for match in by_date[log_date]),
                measured=measured,
                quantity=quantity if measured and quantities else None,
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
    actual_through: date | None, logbook_dates: set[date], swa_offset: tuple[date, float] | None = None,
) -> list[CurvePoint]:
    """The project's planned and actual % for every day from `first` to `last`; the actual line
    stops at `actual_through` (the latest verified logbook)."""
    points: list[CurvePoint] = []
    day = first
    while day <= last:
        planned = sum(weight[a.code] * planned_percent(a, day) for a in activities)
        actual = None
        if actual_through is not None and day <= actual_through:
            value = sum(weight[a.code] * actual_percent_on(days_by_code[a.code], day) for a in activities)
            if swa_offset is not None and day >= swa_offset[0]:
                value = min(max(value + swa_offset[1], 0.0), 100.0)
            actual = _round(value)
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
    swa: SwaAnchor | None = None,
) -> ProjectProgress | None:
    """The project's progress as of a date, or None without PERT-CPM activities.

    logbooks: every verified logbook date with its weather clock (None: no weather data).
    actual_through: the last day the actual curve is drawn to (the latest verified logbook,
    never after as_of); without it the curve has no actual line.
    project_start: the first day of the curve (default: the earliest planned start).
    swa: the latest uploaded SWA on or before as_of: the official actual on its date.
    """
    if not activities:
        return None
    logbooks = logbooks or {}
    weight, method = weights(activities)
    codes = {activity.code for activity in activities}
    days_by_code = {activity.code: work_days(activity, matches, logbooks) for activity in activities}
    offset: tuple[date, float] | None = None
    if swa is not None and swa.as_of <= as_of:
        for code, share in swa.shares.items():
            if code in days_by_code:
                days_by_code[code] = _with_swa(days_by_code[code], swa, share)
        on_swa_date = sum(weight[a.code] * actual_percent_on(days_by_code[a.code], swa.as_of) for a in activities)
        offset = (swa.as_of, swa.total - on_swa_date)  # the project's actual on the SWA's date is the SWA's total
    else:
        swa = None
    orphaned: dict[str, set[date]] = {}
    for match in matches:
        if match.activity_code not in codes:
            orphaned.setdefault(match.activity_code, set()).add(match.log_date)

    rows = [activity_progress(activity, days_by_code[activity.code], weight[activity.code], as_of) for activity in activities]
    planned = sum(weight[a.code] * planned_percent(a, as_of) for a in activities)
    actual = sum(weight[a.code] * actual_percent_on(days_by_code[a.code], as_of) for a in activities)
    if offset is not None:
        actual = min(max(actual + offset[1], 0.0), 100.0)
    through = min(actual_through, as_of) if actual_through is not None else None
    if swa is not None:
        through = max(through or swa.as_of, swa.as_of)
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
        curve=_curve(activities, days_by_code, weight, first, last, through, set(logbooks), offset),
        orphaned=[OrphanedProgress(code, len(dates), max(dates)) for code, dates in sorted(orphaned.items())],
        work_days_counted=sum(1 for row in rows for work_day in row.work_days if not work_day.from_swa),
        swa=swa,
    )


def _with_swa(days: list[WorkDay], swa: SwaAnchor, share: float) -> list[WorkDay]:
    """The activity's days with the SWA's % done on its date: a correction day after the logbook
    days up to that date, so the activity is at the SWA's % there; later days add to it."""
    before = [day for day in days if day.log_date <= swa.as_of]
    after = [day for day in days if day.log_date > swa.as_of]
    correction = WorkDay(
        log_date=swa.as_of, weather_factor=1.0, heavy_rain_hours=0, credit=share - sum(day.credit for day in before),
        lines=(f"SWA as of {swa.as_of.isoformat()}" + (f" ({swa.filename})" if swa.filename else ""),),
        completed=False, measured=True, from_swa=True,
    )
    return [*before, correction, *after]
