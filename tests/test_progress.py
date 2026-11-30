"""Progress calculations (rag_backend/services/progress.py): no database, no API.

Planned comes from the PERT-CPM; the actual comes ONLY from the SWAs the Manager uploaded, as
encoded (the project's total accomplishment to date and each item's %), held until the next SWA.
Approved logbook lines are site records: work days that earn no progress.
"""

from dataclasses import replace
from datetime import date, timedelta

import pytest

from rag_backend.services.progress import (
    SLIPPAGE_AHEAD,
    SLIPPAGE_BEHIND,
    SLIPPAGE_CRITICAL,
    SLIPPAGE_FAR_AHEAD,
    WEIGHT_BY_AMOUNT,
    WEIGHT_BY_DURATION,
    WORK_HOUR_SLOTS,
    ApprovedMatch,
    PlannedActivity,
    SwaAnchor,
    activity_progress,
    actual_percent_on,
    heavy_rain_hours,
    planned_percent,
    project_progress,
    status_for,
    status_message,
    swa_steps,
    weights,
    work_days,
)

D = date(2026, 3, 1)


def day(n: int) -> date:
    """Day n of the schedule (day 0 = 2026-03-01)."""
    return D + timedelta(days=n)


def act(code: str, start: int, duration: int, *, critical: bool = False, amount: float | None = None) -> PlannedActivity:
    finish = day(start + duration - 1) if duration > 0 else day(start)
    return PlannedActivity(code, f"Activity {code}", duration, day(start), finish, critical, amount=amount)


def match(code: str, n: int, text: str = "") -> ApprovedMatch:
    return ApprovedMatch(code, day(n), text or f"work on {code}")


def swa(n: int, total: float, **shares: float) -> SwaAnchor:
    """An uploaded SWA dated day n: its encoded total and each activity's encoded %."""
    return SwaAnchor(day(n), total, shares, f"swa-{n}.xlsx")


def rain(hours: int) -> dict[str, str]:
    """A weather clock with heavy rain in the first `hours` working hours, fair otherwise."""
    return {slot: ("heavy_rain" if index < hours else "fair") for index, slot in enumerate(WORK_HOUR_SLOTS)}


def progress_of(activity: PlannedActivity, swas: list[SwaAnchor], as_of: date):
    return activity_progress(activity, swa_steps(activity.code, swas), 1.0, as_of)


# --- Planned % -----------------------------------------------------------------------------------


def test_planned_percent_is_linear_counted_at_the_end_of_each_day() -> None:
    four = act("A", 2, 4)  # days 2..5
    assert planned_percent(four, day(1)) == 0
    assert planned_percent(four, day(2)) == 25  # end of the first day
    assert planned_percent(four, day(3)) == 50
    assert planned_percent(four, day(5)) == 100
    assert planned_percent(four, day(30)) == 100


def test_a_split_bar_counts_only_the_days_of_its_parts() -> None:
    # 8 days drawn as 4 + 4 (Mobilization/ Demobilization): half after the first part, flat
    # between the parts, then the second half (as the PERT-CPM Excel counts bar days / No. of Days).
    split = replace(act("B.9", 1, 8), planned_finish=day(30), segments=((day(1), day(4)), (day(27), day(30))))
    assert [planned_percent(split, day(d)) for d in (1, 2, 4, 5, 26, 27, 29, 30, 31)] == [12.5, 25, 50, 50, 50, 62.5, 87.5, 100, 100]
    # Without the parts (an import made before NEW-16) it is linear over the 30-day span.
    assert planned_percent(replace(split, segments=None), day(4)) == pytest.approx(4 / 30 * 100)


def test_no_of_days_is_used_when_the_drawn_days_differ_by_one() -> None:
    seventy = replace(act("8042-B", 1, 70), planned_finish=day(71))  # drawn on 71 days, No. of Days 70
    assert planned_percent(seventy, day(10)) == pytest.approx(10 / 70 * 100)
    assert planned_percent(seventy, day(70)) == 100 and planned_percent(seventy, day(71)) == 100  # capped, 100 at the finish
    sixty_nine = replace(act("A", 1, 70), planned_finish=day(69))  # one day shorter: still No. of Days
    assert planned_percent(sixty_nine, day(7)) == pytest.approx(10)
    # More than one day apart: spread over the drawn days (the import warns about it).
    painting = replace(act("1032-c", 1, 30), planned_finish=day(40), segments=((day(1), day(2)), (day(11), day(40))))
    assert planned_percent(painting, day(2)) == pytest.approx(2 / 32 * 100)


def test_a_milestone_is_planned_0_before_its_date_and_100_from_it() -> None:
    milestone = act("M", 10, 0)
    assert planned_percent(milestone, day(9)) == 0
    assert planned_percent(milestone, day(10)) == 100
    assert planned_percent(milestone, day(11)) == 100


# --- Weights -------------------------------------------------------------------------------------


def test_weights_use_amounts_only_when_every_non_milestone_activity_has_one() -> None:
    by_amount, method = weights([act("A", 0, 10, amount=300_000), act("B", 0, 30, amount=100_000)])
    assert method == WEIGHT_BY_AMOUNT
    assert by_amount == {"A": 0.75, "B": 0.25}

    by_duration, method = weights([act("A", 0, 10, amount=300_000), act("B", 0, 30), act("M", 30, 0)])
    assert method == WEIGHT_BY_DURATION
    assert by_duration == {"A": 0.25, "B": 0.75, "M": 0.0}  # a milestone weighs nothing by duration

    # A milestone with an amount still weighs 0, and its amount is left out of the total.
    paid_milestone, method = weights([act("A", 0, 10, amount=300_000), act("B", 0, 30, amount=100_000), act("M", 30, 0, amount=50_000)])
    assert method == WEIGHT_BY_AMOUNT
    assert paid_milestone == {"A": 0.75, "B": 0.25, "M": 0.0}

    zero_amount, method = weights([act("A", 0, 10, amount=0), act("B", 0, 10, amount=5)])
    assert method == WEIGHT_BY_DURATION and zero_amount == {"A": 0.5, "B": 0.5}

    only_milestones, method = weights([act("M1", 0, 0), act("M2", 5, 0)])
    assert only_milestones == {"M1": 0.5, "M2": 0.5}


# --- Site records: logbook work days (no progress) -----------------------------------------------------


def test_the_working_hours_are_7_to_17_on_the_weather_clock() -> None:
    assert WORK_HOUR_SLOTS == ("am-7", "am-8", "am-9", "am-10", "am-11", "pm-0", "pm-1", "pm-2", "pm-3", "pm-4")
    clock = {"am-7": "heavy_rain", "pm-2": "heavy_rain", "am-6": "heavy_rain", "pm-5": "heavy_rain", "pm-0": "rainy_shower"}
    assert (heavy_rain_hours(None), heavy_rain_hours(clock), heavy_rain_hours(rain(10))) == (0, 2, 10)


def test_each_date_with_an_approved_match_is_one_work_day_recorded() -> None:
    logbooks = {day(0): None, day(1): rain(3)}
    days = work_days("A", [match("A", 0, "A excavation"), match("A", 0, "A backfill"), match("A", 1), match("B", 1)], logbooks)
    # Two lines of day 0 count once; B's line belongs to B.
    assert [(d.log_date, d.heavy_rain_hours, d.lines) for d in days] == [
        (day(0), 0, ("A excavation", "A backfill")),
        (day(1), 3, ("work on A",)),
    ]


def test_approved_logbook_lines_earn_no_progress() -> None:
    a = act("A", 0, 10)
    matches = [match("A", n) for n in range(4)]
    without_swa = project_progress([a], matches, day(3), logbooks={day(3): rain(7)})
    assert without_swa is not None and without_swa.has_actual is False and without_swa.swa is None
    assert (without_swa.actual_percent, without_swa.work_days_counted) == (0, 4)  # 4 work days recorded, 0% earned
    assert all(point.actual is None for point in without_swa.curve)  # no actual line before an SWA
    assert without_swa.activities[0].work_days[-1].heavy_rain_hours == 7
    # With an SWA the actual is the SWA's, whatever the logbooks say.
    with_swa = project_progress([a], matches, day(3), swas=[swa(2, 12.5, A=12.5)])
    assert with_swa is not None and (with_swa.actual_percent, with_swa.activities[0].actual_percent) == (12.5, 12.5)
    assert project_progress([a], [], day(3), swas=[swa(2, 12.5, A=12.5)]).actual_percent == 12.5  # type: ignore[union-attr]


# --- The actual: the uploaded SWAs, as encoded ----------------------------------------------------------


def test_an_activity_holds_its_swa_percent_until_the_next_swa() -> None:
    steps = swa_steps("A", [swa(3, 10, A=20), swa(10, 30, B=50), swa(20, 60, A=120)])
    assert [(step.as_of, step.percent) for step in steps] == [(day(3), 20), (day(10), 20), (day(20), 100)]  # missing: kept; capped
    assert [actual_percent_on(steps, day(n)) for n in (2, 3, 9, 10, 19, 20, 40)] == [0, 20, 20, 20, 20, 100, 100]


def test_start_finish_and_last_progress_come_from_the_swas() -> None:
    row = progress_of(act("A", 0, 10), [swa(2, 5, A=0), swa(4, 10, A=40), swa(8, 20, A=40), swa(12, 30, A=100)], day(15))
    assert (row.actual_percent, row.actual_start, row.actual_finish, row.completed_on, row.last_progress_date) == (100, day(4), day(12), day(12), day(12))
    assert row.forecast_finish is None and row.delay_days == 3  # finished on day 12, planned day 9
    later_swa_only = progress_of(act("A", 0, 10), [swa(4, 10, A=40), swa(20, 50, A=90)], day(10))
    assert later_swa_only.actual_percent == 40 and [step.as_of for step in later_swa_only.swa_steps] == [day(4)]  # after the date: not used


def test_a_milestone_is_100_only_when_an_swa_says_so() -> None:
    milestone = act("M", 5, 0)
    assert progress_of(milestone, [], day(6)).actual_percent == 0
    done = progress_of(milestone, [swa(6, 50, M=100)], day(6))
    assert (done.actual_percent, done.actual_finish, done.delay_days) == (100, day(6), 1)


# --- Slippage, delay, late critical -------------------------------------------------------------------


def test_slippage_is_actual_minus_planned_and_negative_means_behind() -> None:
    assert status_for(0) == "on_track"
    assert status_for(-40) == "critical"
    assert status_for(40) == "far_ahead"
    # The values confirmed by the user.
    assert (SLIPPAGE_FAR_AHEAD, SLIPPAGE_AHEAD, SLIPPAGE_BEHIND, SLIPPAGE_CRITICAL) == (15.0, 5.0, -5.0, -15.0)

    row = progress_of(act("A", 0, 10), [swa(1, 20, A=20)], day(4))
    assert row.planned_percent == 50 and row.actual_percent == 20
    assert row.slippage == -30


@pytest.mark.parametrize(
    ("slippage", "status"),
    [(-15, "critical"), (-14.9, "behind"), (-5, "behind"), (-4.9, "on_track"), (4.9, "on_track"), (5, "ahead"), (14.9, "ahead"), (15, "far_ahead")],
)
def test_status_boundaries(slippage, status) -> None:
    assert status_for(slippage) == status


def test_the_contractor_notice_states_date_percentages_slippage_status_and_the_swa() -> None:
    behind = project_progress([act("A", 0, 10)], [], day(4), swas=[swa(3, 33, A=33)])
    assert behind is not None and behind.status == "critical"
    assert status_message(behind) == (
        "As of 2026-03-05 the project is critically behind schedule: planned 50%, actual 33% (SWA as of 2026-03-04), slippage -17%."
    )
    ahead = project_progress([act("A", 2, 10)], [], day(3), swas=[swa(3, 30, A=30)])
    assert ahead is not None and ahead.status == "ahead"
    assert status_message(ahead) == "As of 2026-03-04 the project is ahead of schedule: planned 20%, actual 30% (SWA as of 2026-03-04), slippage +10%."


def test_delay_days_use_a_forecast_from_the_swa_rate_when_not_finished() -> None:
    a = act("A", 0, 10)  # planned finish day 9
    # 50% on the SWA of day 4, over days 0..4 = 10% a day; 50% left = 5 more days -> day 9: on time.
    on_rate = progress_of(a, [swa(4, 50, A=50)], day(4))
    assert on_rate.forecast_finish == day(9) and on_rate.delay_days == 0
    # 30% over 5 days = 6% a day; 70% left = 12 days after day 4 -> day 16.
    slow = progress_of(a, [swa(4, 30, A=30)], day(4))
    assert slow.forecast_finish == day(16) and slow.delay_days == 7
    # A forecast never falls before the as-of date (no newer SWA, now day 25).
    stalled = progress_of(a, [swa(1, 20, A=20)], day(25))
    assert stalled.forecast_finish == day(25) and stalled.delay_days == 16


def test_an_activity_not_started_after_its_planned_start_is_assumed_to_start_today() -> None:
    not_due = progress_of(act("B", 5, 3), [], day(5))
    assert not_due.forecast_finish is None and not_due.delay_days == 0  # starts today as planned
    late = progress_of(act("A", 0, 10), [swa(2, 0, A=0)], day(4))
    assert late.forecast_finish == day(13) and late.delay_days == 4
    milestone = progress_of(act("M", 3, 0), [], day(6))
    assert milestone.forecast_finish == day(6) and milestone.delay_days == 3


def test_a_late_critical_activity_is_flagged() -> None:
    critical = act("A", 0, 10, critical=True)
    assert progress_of(critical, [swa(4, 10, A=10)], day(4)).late_critical is True  # 10% done, 50% planned
    assert progress_of(critical, [swa(4, 50, A=50)], day(4)).late_critical is False  # 50% done, 50% planned, on time
    assert progress_of(act("B", 0, 10), [swa(4, 10, B=10)], day(4)).late_critical is False  # not critical
    # Delayed (forecast after the planned finish) is flagged whatever the slippage: 18% over two
    # days = 9% a day, 82% left needs 10 more days -> day 11.
    delayed = progress_of(critical, [swa(1, 18, A=18)], day(1))
    assert (delayed.slippage, delayed.delay_days, delayed.late_critical) == (-2, 2, True)


# --- Project totals and the S-curve ----------------------------------------------------------------------


def test_the_project_actual_is_the_swa_total_as_encoded() -> None:
    activities = [act("A", 0, 10, amount=300_000, critical=True), act("B", 10, 10, amount=100_000)]
    matches = [*(match("A", n) for n in range(6)), match("A", 0, "A second line"), match("B", 10), match("GONE", 2), match("GONE", 3)]
    # The SWA's printed total is used as encoded (not the weighted items: 0.75 x 60 + 0.25 x 5 = 46.25).
    result = project_progress(activities, matches, day(11), logbooks={day(10): rain(5)}, swas=[swa(11, 46.0, A=60, B=5)])
    assert result is not None
    assert result.weighting == WEIGHT_BY_AMOUNT
    # Planned: A 100% x 0.75 + B 20% x 0.25 = 80.
    assert (result.planned_percent, result.actual_percent, result.slippage, result.status) == (80, 46, -34, "critical")
    assert [row.code for row in result.late_critical] == ["A"]
    # Work days on a code no longer in the PERT-CPM are kept aside.
    assert [(item.code, item.work_days, item.last_date) for item in result.orphaned] == [("GONE", 2, day(3))]
    assert result.work_days_counted == 7  # site records: A's two lines of day 0 count once


def test_the_actual_curve_is_a_step_line_of_the_swa_totals() -> None:
    activities = [act("A", 0, 2), act("B", 2, 2)]  # by duration: 0.5 each, days 0..3
    swas = [swa(1, 40, A=80), swa(3, 90, A=100, B=80), swa(9, 99, A=100, B=100)]  # the last is after the as-of date
    result = project_progress(activities, [match("A", 0)], day(5), logbooks={day(0): None, day(3): None}, swas=swas, project_start=day(-1))
    assert result is not None and result.swa == swas[1]
    curve = [(point.day, point.planned, point.actual, point.logbook) for point in result.curve]
    assert curve == [
        (day(-1), 0, 0, False),  # 0 before the first SWA
        (day(0), 25, 0, True),
        (day(1), 50, 40, False),  # the first SWA's total
        (day(2), 75, 40, False),  # held until the next SWA
        (day(3), 100, 90, True),
        (day(4), 100, 90, False),
        (day(5), 100, 90, False),  # held up to the as-of date
    ]
    assert (result.actual_percent, result.slippage, result.status) == (90, -10, "behind")
    b = next(row for row in result.activities if row.code == "B")
    assert (b.actual_percent, b.actual_start, b.last_progress_date) == (80, day(3), day(3))  # missing from the first SWA: 0


def test_one_swa_per_date_the_last_given_wins_and_no_activities_means_no_progress() -> None:
    assert project_progress([], [match("A", 0)], day(0)) is None
    result = project_progress([act("A", 0, 4)], [], day(1), swas=[swa(1, 10, A=10), swa(1, 20, A=20)])
    assert result is not None and (result.actual_percent, result.planned_percent) == (20, 50)
