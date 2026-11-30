"""Progress of a project: the PERT-CPM plan (PLANNED) vs. the SWA the Manager encodes (ACTUAL).

Pure calculations (no database), like pert_cpm.py. The inputs are the project's saved PERT-CPM
activities (the baseline: PLANNED), the SWAs the Manager uploaded (the ONLY source of the ACTUAL,
as encoded on them; services/swa_excel.py) and, as site records only, the activity lines of
VERIFIED logbooks that the site engineer approved as matches of an activity. The system does not
compute the actual: a logbook line earns no progress, and there is no work-day estimate, no
weather factor and no quantity credit. Everything is worked out here, on the backend; the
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
- Weight (for the PLANNED %): amount / total amount when every activity that is NOT a milestone
  has an amount above 0; otherwise duration / total duration. Milestones (0 days) weigh 0 either
  way. Project planned % = sum of weight x activity planned %.
- ACTUAL % of the project on day d: the encoded total accomplishment to date of the latest SWA
  dated on or before d (a step line on the S-curve: 0 before the first SWA, then that SWA's total
  until the next one). Without any SWA there is no actual line (has_actual is False; the actual
  figure is 0).
- ACTUAL % of an activity on day d: its SWA item's encoded % (matched to the activity by the
  item's code; swa_excel.activity_shares) on the latest SWA on or before d, held until the next
  SWA; 0 before the first SWA. An activity missing from an SWA keeps its % of the previous SWA.
  Actual start: the first SWA date on which it is above 0; actual finish (completed_on): the first
  SWA date on which it reaches 100; last progress: the latest SWA date on which it went up.
- Work day (site record only): a verified logbook date on which the activity has an approved
  match, with that logbook's heavy-rain working hours; several lines of one date count once. It
  is shown (PERT-CPM sheet, weekly report) and earns nothing.
- Slippage = actual % - planned % (negative = behind), as in src/lib/forms/monthly.ts.
  Status: far ahead >= +15, ahead >= +5, behind <= -5, critical <= -15, otherwise on track.
  The project's contractors are notified when the status CHANGES to far ahead, ahead, behind
  or critical (routes.py, after an SWA is saved or deleted, or the PERT-CPM changes); nothing is
  evaluated before the first SWA.
- Delay days: actual finish (or, when not finished, a forecast finish) - planned_finish, never
  below 0. Forecast: from the SWA rate (the activity's SWA % / the days from its start, the
  earlier of planned start and actual start, to the latest SWA's date); an activity not started
  after its planned start is assumed to start today.
- Late critical activity: on the critical path and delayed (delay days > 0), or with an
  activity slippage of SLIPPAGE_BEHIND or worse; one only slightly behind is not flagged.
"""

import math
from collections.abc import Mapping, Sequence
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
# A.M. and "pm-4" is 4:00-5:00 P.M. (logbook_extraction.WEATHER_SLOTS). Shown with a work day as
# a site record; it does not change any percentage.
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
    """A verified logbook line the site engineer approved as work on an activity (a site record)."""

    activity_code: str
    log_date: date
    line_text: str = ""


@dataclass(frozen=True)
class WorkDay:
    """One verified logbook date on which an activity was worked on (a site record: no progress)."""

    log_date: date
    heavy_rain_hours: int  # of the working hours 7:00-17:00 on that logbook's weather clock
    lines: tuple[str, ...]  # the approved logbook lines of that date


@dataclass(frozen=True)
class SwaAnchor:
    """One uploaded SWA: its date, its encoded total accomplishment to date and each activity's
    encoded % on it (by code)."""

    as_of: date
    total: float
    shares: Mapping[str, float]
    filename: str = ""


@dataclass(frozen=True)
class SwaStep:
    """An activity's % on one SWA (held until the next SWA)."""

    as_of: date
    percent: float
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
    actual_percent: float  # the latest SWA's, capped at 100
    slippage: float
    actual_start: date | None
    actual_finish: date | None
    last_progress_date: date | None
    forecast_finish: date | None
    delay_days: int
    late_critical: bool
    completed_on: date | None  # the SWA date on which it reached 100% (= actual_finish)
    work_days: list[WorkDay] = field(default_factory=list)  # site records, up to the as-of date
    swa_steps: list[SwaStep] = field(default_factory=list)  # its % on each SWA up to the as-of date


@dataclass(frozen=True)
class CurvePoint:
    day: date
    planned: float
    actual: float | None  # None without any SWA, and after the as-of date
    logbook: bool = False  # a verified logbook of this date exists


@dataclass(frozen=True)
class OrphanedProgress:
    """Work days on a code that is no longer in the PERT-CPM (kept, not shown on an activity)."""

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
    work_days_counted: int = 0  # approved logbook work days (site records; they earn no progress)
    swa: SwaAnchor | None = None  # the latest uploaded SWA on or before as_of: the actual, if any

    @property
    def has_actual(self) -> bool:
        """There is an actual progress only once an SWA was uploaded (on or before as_of)."""
        return self.swa is not None

    @property
    def late_critical(self) -> list[ActivityProgress]:
        return [activity for activity in self.activities if activity.late_critical]


def _round(value: float) -> float:
    return round(value + 0.0, PERCENT_DIGITS)


def _clamp(value: float) -> float:
    return min(max(value, 0.0), 100.0)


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
    actual 46% (SWA as of 2026-09-30), slippage +6%." """
    sign = "+" if progress.slippage > 0 else ""
    source = f" (SWA as of {progress.swa.as_of.isoformat()})" if progress.swa is not None else ""
    return (
        f"As of {progress.as_of.isoformat()} the project is {STATUS_PHRASES[progress.status]}: planned "
        f"{_plain(progress.planned_percent)}%, actual {_plain(progress.actual_percent)}%{source}, slippage {sign}{_plain(progress.slippage)}%."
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


# --- Site records: logbook work days ------------------------------------------------------------------


def heavy_rain_hours(weather: Mapping[str, str] | None) -> int:
    """Working hours (7:00-17:00) marked heavy rain on the weather clock."""
    return sum(1 for slot in WORK_HOUR_SLOTS if (weather or {}).get(slot) == HEAVY_RAIN)


def work_days(code: str, matches: list[ApprovedMatch], logbooks: Mapping[date, Mapping[str, str] | None]) -> list[WorkDay]:
    """The activity's work days, oldest first: one per date with an approved match (several lines
    of one date count once). `logbooks` maps each verified logbook date to its weather clock."""
    by_date: dict[date, list[ApprovedMatch]] = {}
    for match in matches:
        if match.activity_code == code:
            by_date.setdefault(match.log_date, []).append(match)
    return [
        WorkDay(
            log_date=log_date,
            heavy_rain_hours=heavy_rain_hours(logbooks.get(log_date)),
            lines=tuple(dict.fromkeys(match.line_text for match in by_date[log_date] if match.line_text)),
        )
        for log_date in sorted(by_date)
    ]


# --- The actual: the uploaded SWAs ---------------------------------------------------------------------


def swa_steps(code: str, anchors: Sequence[SwaAnchor]) -> list[SwaStep]:
    """The activity's % on each SWA (oldest first); missing from an SWA, it keeps the previous one's."""
    steps: list[SwaStep] = []
    previous = 0.0
    for anchor in anchors:
        previous = _clamp(anchor.shares.get(code, previous))
        steps.append(SwaStep(anchor.as_of, previous, anchor.filename))
    return steps


def actual_percent_on(steps: Sequence[SwaStep], day: date) -> float:
    """The activity's actual % at the end of `day`: its % on the latest SWA on or before that day,
    0 before the first SWA."""
    percent = 0.0
    for step in steps:
        if step.as_of > day:
            break
        percent = step.percent
    return percent


def activity_progress(
    activity: PlannedActivity, steps: list[SwaStep], weight: float, as_of: date, days: list[WorkDay] | None = None,
) -> ActivityProgress:
    """One activity as of a date: planned from the PERT-CPM, actual from its SWA steps."""
    counted = [step for step in steps if step.as_of <= as_of]
    actual = actual_percent_on(counted, as_of)
    planned = planned_percent(activity, as_of)
    actual_start = next((step.as_of for step in counted if step.percent > _EPSILON), None)
    actual_finish = next((step.as_of for step in counted if step.percent >= 100 - _EPSILON), None)
    last_date, previous = None, 0.0
    for step in counted:
        if step.percent > previous + _EPSILON:
            last_date = step.as_of
        previous = step.percent

    forecast = None
    if actual_finish is None:
        if actual_start is not None and actual > 0:
            on = counted[-1].as_of  # the latest SWA's date
            started = min(activity.planned_start, actual_start)
            rate = actual / ((on - started).days + 1)  # percent per day so far, on the SWAs
            forecast = max(on + timedelta(days=math.ceil((100 - actual) / rate - _EPSILON)), as_of)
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
        completed_on=actual_finish,
        work_days=[day for day in (days or []) if day.log_date <= as_of],
        swa_steps=counted,
    )


def project_actual_on(anchors: Sequence[SwaAnchor], day: date) -> float:
    """The project's actual % at the end of `day`: the latest SWA's encoded total, 0 before the first."""
    total = 0.0
    for anchor in anchors:
        if anchor.as_of > day:
            break
        total = anchor.total
    return _clamp(total)


def _curve(
    activities: list[PlannedActivity], weight: dict[str, float], first: date, last: date, as_of: date,
    anchors: list[SwaAnchor], logbook_dates: set[date],
) -> list[CurvePoint]:
    """The project's planned % for every day from `first` to `last`, and, once there is an SWA, its
    actual % up to as_of: a step line (0 before the first SWA, then each SWA's total until the next)."""
    points: list[CurvePoint] = []
    day = first
    while day <= last:
        planned = sum(weight[a.code] * planned_percent(a, day) for a in activities)
        actual = _round(project_actual_on(anchors, day)) if anchors and day <= as_of else None
        points.append(CurvePoint(day, _round(planned), actual, day in logbook_dates))
        day += timedelta(days=1)
    return points


def project_progress(
    activities: list[PlannedActivity],
    matches: list[ApprovedMatch],
    as_of: date,
    *,
    logbooks: Mapping[date, Mapping[str, str] | None] | None = None,
    project_start: date | None = None,
    swas: Sequence[SwaAnchor] = (),
) -> ProjectProgress | None:
    """The project's progress as of a date, or None without PERT-CPM activities.

    matches / logbooks: the approved logbook lines and each verified logbook date with its weather
    clock (site records: work days shown, no progress).
    project_start: the first day of the curve (default: the earliest planned start).
    swas: the uploaded SWAs; only those on or before as_of count. They are the only source of the
    actual progress (one per date: the last given wins).
    """
    if not activities:
        return None
    logbooks = logbooks or {}
    weight, method = weights(activities)
    codes = {activity.code for activity in activities}
    by_date = {anchor.as_of: anchor for anchor in swas if anchor.as_of <= as_of}
    anchors = [by_date[day] for day in sorted(by_date)]
    latest = anchors[-1] if anchors else None
    orphaned: dict[str, set[date]] = {}
    for match in matches:
        if match.activity_code not in codes:
            orphaned.setdefault(match.activity_code, set()).add(match.log_date)

    rows = [
        activity_progress(activity, swa_steps(activity.code, anchors), weight[activity.code], as_of, work_days(activity.code, matches, logbooks))
        for activity in activities
    ]
    planned = sum(weight[a.code] * planned_percent(a, as_of) for a in activities)
    actual = project_actual_on(anchors, as_of)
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
        curve=_curve(activities, weight, first, last, as_of, anchors, set(logbooks)),
        orphaned=[OrphanedProgress(code, len(dates), max(dates)) for code, dates in sorted(orphaned.items())],
        work_days_counted=sum(len(row.work_days) for row in rows),
        swa=latest,
    )
