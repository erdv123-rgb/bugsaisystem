"""The manager's edits of a saved PERT-CPM schedule (Schedule setup, managers only).

The manager edits the activity list in the system (item no., work group, description, unit,
quantity, unit cost, amount, No. of Days, predecessors, work setting and, when the dates do not
come from CPM, the planned start and finish), adds or removes rows, and saves the whole list. The
planned dates are rebuilt here the same way as on import:

- A schedule whose dates come from dependencies (source 'import_cpm' or 'manual'): CPM again from
  the edited No. of Days and predecessors, from the project start date (pert_cpm.compute_cpm);
  float and the critical path follow.
- A schedule whose dates come from the file's Start/Finish columns or its bar chart: the edited
  planned start and finish are kept as typed (finish on or after start); float is not available.
  A bar chart's split bar is kept only while the activity's dates are unchanged.

Amount: when left empty, quantity x unit cost. The source is kept, so the rest of the system
(planned %, the SWA, the reports) reads the edited schedule exactly like an imported one.
"""

from dataclasses import dataclass
from datetime import date

from rag_backend.services.pert_cpm import ScheduleError, ScheduleInput, compute_cpm, planned_dates
from rag_backend.services.roles import CPM_ACTIVITY_SOURCES

NO_ACTIVITIES = "The schedule needs at least one activity."
NO_SCHEDULE_YET = "Import the schedule from the PERT-CPM file first; then it can be edited here."


class ScheduleEditError(ValueError):
    """The edited schedule cannot be saved (the message says what to fix)."""


@dataclass(frozen=True)
class EditedActivity:
    code: str
    item_no: str | None
    work_group: str | None
    description: str
    unit: str | None
    quantity: float | None
    unit_cost: float | None
    amount: float | None
    duration_days: int
    predecessors: tuple[str, ...]
    work_setting: str | None
    planned_start: date | None
    planned_finish: date | None


@dataclass(frozen=True)
class RebuiltActivity:
    code: str
    item_no: str | None
    work_group: str | None
    description: str
    unit: str | None
    quantity: float | None
    unit_cost: float | None
    amount: float | None
    duration_days: int
    predecessors: list[str]
    work_setting: str | None
    planned_start: date
    planned_finish: date
    total_float: int | None
    is_critical: bool
    bar_segments: list | None


def _clean(text: str | None) -> str | None:
    value = " ".join((text or "").split())
    return value or None


def rebuild(
    edited: list[EditedActivity], source: str, project_start: date, previous: dict[str, tuple[date, date, list | None]],
) -> list[RebuiltActivity]:
    """The edited activities with their planned dates rebuilt (see the module docstring).
    previous: each saved activity's (planned start, planned finish, bar segments) by code."""
    if not edited:
        raise ScheduleEditError(NO_ACTIVITIES)
    codes = [activity.code.strip() for activity in edited]
    for index, (code, activity) in enumerate(zip(codes, edited), start=1):
        if not code:
            raise ScheduleEditError(f"Row {index} needs a code.")
        if not (activity.description or "").strip():
            raise ScheduleEditError(f"Activity {code} needs a description.")
        if activity.duration_days < 0:
            raise ScheduleEditError(f"Activity {code} needs No. of Days of 0 or more.")
        if any(value is not None and value < 0 for value in (activity.quantity, activity.unit_cost, activity.amount)):
            raise ScheduleEditError(f"Quantity, unit cost and amount of activity {code} must be 0 or more.")
    duplicates = sorted({code for code in codes if codes.count(code) > 1})
    if duplicates:
        raise ScheduleEditError(f"Each activity needs its own code: {', '.join(duplicates)} is used more than once.")

    predecessors = [tuple(dict.fromkeys(p.strip() for p in activity.predecessors if p.strip())) for activity in edited]
    use_cpm = source in CPM_ACTIVITY_SOURCES
    timings = None
    if use_cpm:
        try:
            result = compute_cpm([ScheduleInput(code, a.duration_days, links) for code, a, links in zip(codes, edited, predecessors)])
        except ScheduleError as error:
            raise ScheduleEditError(str(error)) from None
        timings = result.timings
    else:
        known = set(codes)
        for code, links in zip(codes, predecessors):
            unknown = [link for link in links if link not in known or link == code]
            if unknown:
                raise ScheduleEditError(f'Activity {code} depends on an unknown activity "{unknown[0]}".')

    rebuilt: list[RebuiltActivity] = []
    for code, activity, links in zip(codes, edited, predecessors):
        if timings is not None:
            start, finish = planned_dates(project_start, timings[code])
            total_float, critical = timings[code].total_float, timings[code].critical
        else:
            if activity.planned_start is None or activity.planned_finish is None:
                raise ScheduleEditError(f"Activity {code} needs a planned start and finish.")
            if activity.planned_finish < activity.planned_start:
                raise ScheduleEditError(f"The planned finish of activity {code} is before its start.")
            start, finish = activity.planned_start, activity.planned_finish
            total_float, critical = None, False
        amount = activity.amount
        if amount is None and activity.quantity is not None and activity.unit_cost is not None:
            amount = round(activity.quantity * activity.unit_cost, 2)
        before = previous.get(code)
        segments = before[2] if before and (before[0], before[1]) == (start, finish) else None
        rebuilt.append(
            RebuiltActivity(
                code=code, item_no=_clean(activity.item_no), work_group=_clean(activity.work_group),
                description=" ".join(activity.description.split()), unit=_clean(activity.unit), quantity=activity.quantity,
                unit_cost=activity.unit_cost, amount=amount, duration_days=activity.duration_days, predecessors=list(links),
                work_setting=activity.work_setting, planned_start=start, planned_finish=finish, total_float=total_float,
                is_critical=critical, bar_segments=segments,
            )
        )
    return rebuilt
