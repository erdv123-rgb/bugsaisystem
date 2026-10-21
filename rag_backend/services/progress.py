"""Actual progress of a project: verified Daily Logbook accomplishment vs. the PERT-CPM plan.

Pure calculations (no database), like pert_cpm.py. The inputs are the contractor's saved
PERT-CPM activities and the accomplishment the site engineer recorded on the activity lines of
VERIFIED logbooks. Everything is computed here, on the backend; the frontend only shows it.

Definitions (the same as the official forms where they exist):
- Day convention: an activity of D days runs on planned_start .. planned_finish inclusive
  (pert_cpm.planned_dates), and progress is counted at the END of each day.
- Planned % of an activity on day d: 0 before planned_start, 100 from planned_finish on,
  otherwise (d - planned_start + 1) / (planned_finish - planned_start + 1) x 100: linear over the
  stored planned dates (for a CPM schedule they span exactly D days; dates from the PERT-CPM
  file's Start/Finish columns or bar chart may differ). A milestone (D = 0) is 0 before its date
  and 100 from it.
- Actual % of an activity on day d: the sum of its recorded accomplishment up to d. A quantity
  counts as quantity / activity quantity x 100 (SWA: quantity done / item quantity); otherwise
  the percent entered. Never above 100: a new value that would pass 100 is refused
  (check_new_entry); a total above 100 caused by a later change of the activity's quantity is
  shown as 100 with a warning.
- Weight (SWA "Wt.%"): amount / total amount when every activity that is NOT a milestone has
  an amount above 0; otherwise duration / total duration. Milestones (0 days) weigh 0 either
  way: they carry no work, and any amount on them is left out of the total.
- Project planned % and actual % = sum of weight x activity %.
- Slippage = actual % - planned % (negative = behind), as in src/lib/forms/monthly.ts.
  Status: far ahead >= +15, ahead >= +5, behind <= -5, critical <= -15, otherwise on track.
  The project's contractors are notified when the status CHANGES to far ahead, ahead, behind
  or critical (routes.py, after links or the PERT-CPM change).
- Delay days: actual finish (or, when not finished, a forecast finish) - planned_finish, never
  below 0. Forecast: from the current rate (actual % / days from actual start to the last
  progress date); an activity not started after its planned start is assumed to start today.
- Late critical activity: on the critical path and delayed (delay days > 0), or with an
  activity slippage of SLIPPAGE_BEHIND or worse; one only slightly behind is not flagged.
"""

import math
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

# Rounding of the reported percentages (the totals are summed before rounding).
PERCENT_DIGITS = 2
_EPSILON = 1e-9


class ProgressError(ValueError):
    """A recorded accomplishment that cannot be accepted (for example above 100%)."""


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
class ProgressEntry:
    """One day's accomplishment on one activity (from one linked logbook line)."""

    activity_code: str
    log_date: date
    quantity: float | None = None
    percent: float | None = None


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
    over_recorded: bool  # recorded total above 100% (after a change of the activity's quantity)
    unusable_entries: int  # quantities recorded while the activity has no quantity any more


@dataclass(frozen=True)
class CurvePoint:
    day: date
    planned: float
    actual: float | None  # None after the last day with verified data


@dataclass(frozen=True)
class OrphanedProgress:
    """Progress recorded for a code that is no longer in the PERT-CPM (kept, not counted)."""

    code: str
    entries: int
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
    entries_counted: int = 0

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


def uses_quantity(activity: PlannedActivity) -> bool:
    """Accomplishment is entered as a quantity when the activity has a quantity above 0."""
    return activity.quantity is not None and activity.quantity > 0


def entry_percent(activity: PlannedActivity, entry: ProgressEntry) -> float | None:
    """The entry as a percent of the activity; None when it cannot be converted."""
    if entry.quantity is not None:
        return entry.quantity / activity.quantity * 100 if uses_quantity(activity) else None
    return entry.percent if entry.percent is not None else None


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


def recorded_percent(activity: PlannedActivity, entries: list[ProgressEntry], *, through: date | None = None) -> float:
    """The uncapped total recorded for the activity (up to `through` when given)."""
    total = 0.0
    for entry in entries:
        if through is not None and entry.log_date > through:
            continue
        share = entry_percent(activity, entry)
        if share is not None:
            total += share
    return total


def check_new_entry(activity: PlannedActivity, others: list[ProgressEntry], *, quantity: float | None, percent: float | None) -> None:
    """Refuse an accomplishment that does not fit the activity or would take it above 100%.

    `others` are the activity's other entries (without the one being corrected).
    """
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
        raise ProgressError(
            f"Activity {activity.code} would reach {_round(already + share):g}%. At most {_round(left):g}% can still be recorded."
        )


def activity_progress(activity: PlannedActivity, entries: list[ProgressEntry], weight: float, as_of: date) -> ActivityProgress:
    counted = sorted((entry for entry in entries if entry.log_date <= as_of), key=lambda entry: entry.log_date)
    unusable = sum(1 for entry in counted if entry_percent(activity, entry) is None)
    running = 0.0
    actual_start = actual_finish = last_date = None
    for entry in counted:
        share = entry_percent(activity, entry)
        if share is None:
            continue
        running += share
        if share > 0:
            last_date = entry.log_date
            if actual_start is None:
                actual_start = entry.log_date
        if actual_finish is None and running >= 100 - _EPSILON:
            actual_finish = entry.log_date
    actual = min(running, 100.0)
    planned = planned_percent(activity, as_of)

    forecast = None
    if actual_finish is None:
        if actual_start is not None and last_date is not None and actual > 0:
            rate = actual / ((last_date - actual_start).days + 1)  # percent per day so far
            forecast = max(last_date + timedelta(days=math.ceil((100 - actual) / rate - _EPSILON)), as_of)
        elif as_of > activity.planned_start:
            # Not started after its planned start: assumed to start today.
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
        over_recorded=running > 100 + _EPSILON,
        unusable_entries=unusable,
    )


def _curve(
    activities: list[PlannedActivity], by_code: dict[str, list[ProgressEntry]], weight: dict[str, float], as_of: date, actual_through: date | None
) -> list[CurvePoint]:
    first = min(activity.planned_start for activity in activities)
    last = max(max(activity.planned_finish for activity in activities), as_of)
    # Running totals per activity, so each day's actual % adds that day's entries.
    running = {activity.code: 0.0 for activity in activities}
    entries_by_day: dict[date, list[tuple[PlannedActivity, ProgressEntry]]] = {}
    for activity in activities:
        for entry in by_code.get(activity.code, []):
            entries_by_day.setdefault(entry.log_date, []).append((activity, entry))
    # Entries before the schedule's first day still count from that day on.
    for day_entries in [entries for day, entries in entries_by_day.items() if day < first]:
        for activity, entry in day_entries:
            share = entry_percent(activity, entry)
            if share is not None:
                running[activity.code] += share

    points: list[CurvePoint] = []
    day = first
    while day <= last:
        for activity, entry in entries_by_day.get(day, []):
            share = entry_percent(activity, entry)
            if share is not None:
                running[activity.code] += share
        planned = sum(weight[a.code] * planned_percent(a, day) for a in activities)
        actual = None
        if actual_through is not None and day <= actual_through:
            actual = _round(sum(weight[code] * min(total, 100.0) for code, total in running.items()))
        points.append(CurvePoint(day, _round(planned), actual))
        day += timedelta(days=1)
    return points


def project_progress(
    activities: list[PlannedActivity], entries: list[ProgressEntry], as_of: date, *, actual_through: date | None = None
) -> ProjectProgress | None:
    """The project's progress as of a date, or None without PERT-CPM activities.

    actual_through: the last day the actual curve is drawn to (the latest verified logbook,
    never after as_of); without it the curve has no actual line.
    """
    if not activities:
        return None
    weight, method = weights(activities)
    codes = {activity.code for activity in activities}
    by_code: dict[str, list[ProgressEntry]] = {}
    orphaned: dict[str, list[ProgressEntry]] = {}
    for entry in entries:
        (by_code if entry.activity_code in codes else orphaned).setdefault(entry.activity_code, []).append(entry)

    rows = [activity_progress(activity, by_code.get(activity.code, []), weight[activity.code], as_of) for activity in activities]
    planned = sum(weight[a.code] * planned_percent(a, as_of) for a in activities)
    actual = sum(weight[a.code] * min(recorded_percent(a, by_code.get(a.code, []), through=as_of), 100.0) for a in activities)
    through = min(actual_through, as_of) if actual_through is not None else None
    slippage = actual - planned
    return ProjectProgress(
        as_of=as_of,
        weighting=method,
        planned_percent=_round(planned),
        actual_percent=_round(actual),
        slippage=_round(slippage),
        status=status_for(_round(slippage)),
        activities=rows,
        curve=_curve(activities, by_code, weight, as_of, through),
        orphaned=[
            OrphanedProgress(code, len(items), max(item.log_date for item in items)) for code, items in sorted(orphaned.items())
        ],
        entries_counted=sum(len(items) for items in by_code.values()),
    )
