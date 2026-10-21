"""Critical path method (CPM) for a project's PERT-CPM activities.

The same forward and backward pass as the official PERT-CPM form's computeCpm
(src/lib/forms/schedule.ts): finish-to-start dependencies, no lags, durations in calendar
days counted from the project start date. The backend runs it when a schedule with
dependencies is imported, so the planned dates it stores never depend on the browser.

Dates: an activity with early start ES and duration D occupies days ES .. ES+D-1 after the
project start, so it starts on start_date + ES and finishes on start_date + ES + D - 1.
A zero-day activity (a milestone) falls on the day its predecessors finish.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from rag_backend.services.roles import CPM_ACTIVITY_SOURCES


class ScheduleError(ValueError):
    """The activities cannot be scheduled (duplicate codes, unknown or circular dependencies)."""


@dataclass(frozen=True)
class ScheduleInput:
    code: str
    duration: int
    predecessors: tuple[str, ...]


@dataclass(frozen=True)
class ActivityTiming:
    es: int
    ef: int
    ls: int
    lf: int
    total_float: int
    critical: bool


@dataclass(frozen=True)
class CpmResult:
    project_duration: int
    order: list[str]
    timings: dict[str, ActivityTiming]


def compute_cpm(activities: list[ScheduleInput]) -> CpmResult:
    by_code: dict[str, ScheduleInput] = {}
    for activity in activities:
        if activity.code in by_code:
            raise ScheduleError(f"Activity code {activity.code} is used more than once. Each activity needs a unique code.")
        by_code[activity.code] = activity
    for activity in activities:
        if activity.duration < 0:
            raise ScheduleError(f"Activity {activity.code} needs a duration of 0 or more days.")
        for predecessor in activity.predecessors:
            if predecessor == activity.code:
                raise ScheduleError(f"Activity {activity.code} cannot depend on itself.")
            if predecessor not in by_code:
                raise ScheduleError(f'Activity {activity.code} depends on an unknown activity "{predecessor}".')

    successors: dict[str, list[str]] = {activity.code: [] for activity in activities}
    remaining: dict[str, int] = {}
    for activity in activities:
        unique = set(activity.predecessors)
        remaining[activity.code] = len(unique)
        for predecessor in unique:
            successors[predecessor].append(activity.code)

    # Topological order (Kahn's algorithm); anything left over is part of a loop.
    queue = [activity.code for activity in activities if remaining[activity.code] == 0]
    order: list[str] = []
    while queue:
        code = queue.pop(0)
        order.append(code)
        for successor in successors[code]:
            remaining[successor] -= 1
            if remaining[successor] == 0:
                queue.append(successor)
    if len(order) != len(activities):
        looped = sorted(code for code, left in remaining.items() if left > 0)
        raise ScheduleError(f"The dependencies form a loop ({', '.join(looped)}). Remove the circular dependency.")

    es: dict[str, int] = {}
    ef: dict[str, int] = {}
    for code in order:
        activity = by_code[code]
        es[code] = max([0, *(ef[predecessor] for predecessor in activity.predecessors)])
        ef[code] = es[code] + activity.duration
    project_duration = max([0, *ef.values()])

    ls: dict[str, int] = {}
    lf: dict[str, int] = {}
    for code in reversed(order):
        following = successors[code]
        lf[code] = min(ls[successor] for successor in following) if following else project_duration
        ls[code] = lf[code] - by_code[code].duration

    timings = {
        code: ActivityTiming(es[code], ef[code], ls[code], lf[code], ls[code] - es[code], ls[code] == es[code])
        for code in order
    }
    return CpmResult(project_duration, order, timings)


def planned_dates(project_start: date, timing: ActivityTiming) -> tuple[date, date]:
    if timing.ef == timing.es:
        # A milestone is reached at the end of the day its predecessors finish (the start date
        # for a milestone at day 0), so it never falls after the schedule's last day.
        day = project_start + timedelta(days=max(timing.es - 1, 0))
        return day, day
    return project_start + timedelta(days=timing.es), project_start + timedelta(days=timing.ef - 1)


def schedule_finish(project_start: date, project_duration: int) -> date:
    """The last day of the CPM schedule (the start date itself for an all-milestone schedule)."""
    return project_start + timedelta(days=max(project_duration - 1, 0))


@dataclass(frozen=True)
class ScheduleSummary:
    activity_count: int
    project_duration_days: int
    planned_start: date | None
    planned_finish: date | None
    project_end_date: date
    exceeds_end_date: bool
    days_beyond_end: int
    # None when the schedule has no dependencies (dates from columns or a bar chart): not available.
    critical_path: list[str] | None
    total_amount: float | None
    activities_with_cost: int


def summarize(project_start: date, project_end: date, activities: list) -> ScheduleSummary:
    """Summary of saved activities (objects with code, duration_days, predecessors, amount,
    planned_start, planned_finish and source). A CPM schedule is recomputed from its network;
    one with dates from the file's columns or bar chart uses its stored dates."""
    costs = [a.amount for a in activities if a.amount is not None]
    if activities and any(a.source not in CPM_ACTIVITY_SOURCES for a in activities):
        start = min(a.planned_start for a in activities)
        finish = max(a.planned_finish for a in activities)
        duration = (finish - start).days + 1
        path = None
    else:
        result = compute_cpm([ScheduleInput(a.code, a.duration_days, tuple(a.predecessors)) for a in activities])
        start = project_start if activities else None
        finish = schedule_finish(project_start, result.project_duration) if activities else None
        duration = result.project_duration
        path = critical_path(result)
    beyond = (finish - project_end).days if finish and finish > project_end else 0
    return ScheduleSummary(
        activity_count=len(activities),
        project_duration_days=duration,
        planned_start=start,
        planned_finish=finish,
        project_end_date=project_end,
        exceeds_end_date=beyond > 0,
        days_beyond_end=beyond,
        critical_path=path,
        total_amount=round(sum(costs), 2) if costs else None,
        activities_with_cost=len(costs),
    )


def critical_path(result: CpmResult) -> list[str]:
    """Critical activities in schedule order (by early start, then as entered)."""
    critical = [code for code in result.order if result.timings[code].critical]
    return sorted(critical, key=lambda code: (result.timings[code].es, result.order.index(code)))
