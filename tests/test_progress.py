"""Actual progress calculations (rag_backend/services/progress.py): no database, no API.

Actual progress comes from work days: verified logbook dates with an approved match, each
earning weather factor / No. of Days of the activity.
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
    activity_progress,
    actual_percent_on,
    planned_percent,
    project_progress,
    status_for,
    status_message,
    weather_factor,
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


def match(code: str, n: int, text: str = "", *, completed: bool = False) -> ApprovedMatch:
    return ApprovedMatch(code, day(n), text or f"work on {code}", completed)


def rain(hours: int) -> dict[str, str]:
    """A weather clock with heavy rain in the first `hours` working hours, fair otherwise."""
    return {slot: ("heavy_rain" if index < hours else "fair") for index, slot in enumerate(WORK_HOUR_SLOTS)}


def progress_of(activity: PlannedActivity, matches: list[ApprovedMatch], as_of: date, logbooks=None):
    return activity_progress(activity, work_days(activity, matches, logbooks or {}), 1.0, as_of)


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


# --- Work days and the weather factor ------------------------------------------------------------------


def test_the_working_hours_are_7_to_17_on_the_weather_clock() -> None:
    assert WORK_HOUR_SLOTS == ("am-7", "am-8", "am-9", "am-10", "am-11", "pm-0", "pm-1", "pm-2", "pm-3", "pm-4")


def test_only_heavy_rain_in_working_hours_reduces_the_day() -> None:
    assert weather_factor(None) == 1.0  # no weather data
    assert weather_factor({}) == 1.0  # a clock with nothing coloured
    clock = {
        "am-7": "heavy_rain", "am-8": "heavy_rain", "pm-2": "heavy_rain",  # 3 working hours lost
        "am-6": "heavy_rain", "pm-5": "heavy_rain",  # before 7:00 and after 17:00: not working hours
        "pm-0": "rainy_shower", "pm-1": "cloudy",  # only heavy rain counts
    }
    assert weather_factor(clock) == 0.7
    assert weather_factor(rain(10)) == 0.0


def test_each_date_with_an_approved_match_is_one_work_day() -> None:
    a = act("A", 0, 10)
    logbooks = {day(0): None, day(1): rain(3)}
    days = work_days(a, [match("A", 0, "A excavation"), match("A", 0, "A backfill"), match("A", 1), match("B", 1)], logbooks)
    # Two lines of day 0 count once; B's line belongs to B.
    assert [(d.log_date, d.weather_factor, d.heavy_rain_hours, d.lines) for d in days] == [
        (day(0), 1.0, 0, ("A excavation", "A backfill")),
        (day(1), 0.7, 3, ("work on A",)),
    ]
    assert [round(d.credit, 6) for d in days] == [10, 7]  # weather factor / 10 days x 100
    assert actual_percent_on(days, day(0)) == 10
    assert round(actual_percent_on(days, day(5)), 6) == 17


def test_actual_percent_is_capped_at_100_and_finishes_the_day_it_reaches_100() -> None:
    row = progress_of(act("A", 0, 2), [match("A", 0), match("A", 1), match("A", 2)], day(5))
    assert row.actual_percent == 100  # 3 work days of a 2-day activity: never above 100
    assert (row.actual_start, row.actual_finish, row.last_progress_date) == (day(0), day(1), day(2))
    assert row.forecast_finish is None and row.completed_on is None


def test_an_approved_completion_makes_the_activity_100_from_that_date() -> None:
    a = act("A", 0, 10)
    matches = [match("A", 0), match("A", 1), match("A", 2, "A completed", completed=True)]
    days = work_days(a, matches, {})
    assert actual_percent_on(days, day(1)) == 20
    assert actual_percent_on(days, day(2)) == 100
    row = activity_progress(a, days, 1.0, day(4))
    assert (row.actual_percent, row.actual_finish, row.completed_on) == (100, day(2), day(2))
    assert row.work_days[-1].completed is True and row.work_days[-1].lines == ("A completed",)


def test_a_milestone_reaches_100_only_with_an_approved_completion() -> None:
    milestone = act("M", 5, 0)
    worked = progress_of(milestone, [match("M", 5)], day(6))
    assert worked.actual_percent == 0 and worked.actual_finish is None  # no credit for a 0-day activity
    done = progress_of(milestone, [match("M", 5), match("M", 6, "Turnover done", completed=True)], day(6))
    assert (done.actual_percent, done.actual_finish, done.delay_days) == (100, day(6), 1)


def test_work_days_after_the_as_of_date_are_not_counted() -> None:
    row = progress_of(act("A", 0, 5), [match("A", 1), match("A", 6)], day(3))
    assert row.actual_percent == 20 and row.actual_finish is None
    assert [d.log_date for d in row.work_days] == [day(1)]


# --- Slippage, delay, late critical -------------------------------------------------------------------


def test_slippage_is_actual_minus_planned_and_negative_means_behind() -> None:
    assert status_for(0) == "on_track"
    assert status_for(-40) == "critical"
    assert status_for(40) == "far_ahead"
    # The values confirmed by the user.
    assert (SLIPPAGE_FAR_AHEAD, SLIPPAGE_AHEAD, SLIPPAGE_BEHIND, SLIPPAGE_CRITICAL) == (15.0, 5.0, -5.0, -15.0)

    row = progress_of(act("A", 0, 10), [match("A", 0), match("A", 1)], day(4))
    assert row.planned_percent == 50 and row.actual_percent == 20
    assert row.slippage == -30


@pytest.mark.parametrize(
    ("slippage", "status"),
    [(-15, "critical"), (-14.9, "behind"), (-5, "behind"), (-4.9, "on_track"), (4.9, "on_track"), (5, "ahead"), (14.9, "ahead"), (15, "far_ahead")],
)
def test_status_boundaries(slippage, status) -> None:
    assert status_for(slippage) == status


def test_the_contractor_notice_states_date_percentages_slippage_and_status() -> None:
    # 3 full days and one with 7 hours of heavy rain: 10 + 10 + 10 + 3 = 33% of a 10-day activity.
    behind = project_progress([act("A", 0, 10)], [match("A", n) for n in range(4)], day(4), logbooks={day(3): rain(7)})
    assert behind is not None and behind.status == "critical"
    assert status_message(behind) == "As of 2026-03-05 the project is critically behind schedule: planned 50%, actual 33%, slippage -17%."
    # Started a day before its planned start (day 2): 30% done on day 3, 20% planned.
    ahead = project_progress([act("A", 2, 10)], [match("A", n) for n in (1, 2, 3)], day(3))
    assert ahead is not None and ahead.status == "ahead"
    assert status_message(ahead) == "As of 2026-03-04 the project is ahead of schedule: planned 20%, actual 30%, slippage +10%."
    third = project_progress([act("A", 0, 3)], [match("A", 0)], day(0), logbooks={day(0): rain(7)})  # 0.3 / 3 days = 10%
    assert third is not None
    assert status_message(third) == "As of 2026-03-01 the project is critically behind schedule: planned 33.33%, actual 10%, slippage -23.33%."


def test_delay_days_use_the_actual_finish_when_finished() -> None:
    a = act("A", 0, 2)  # planned finish day 1
    on_time = progress_of(a, [match("A", 0), match("A", 1)], day(10))
    late = progress_of(a, [match("A", 0), match("A", 4)], day(10))
    assert on_time.delay_days == 0
    assert late.actual_finish == day(4) and late.delay_days == 3


def test_delay_days_use_a_forecast_from_the_current_rate_when_not_finished() -> None:
    a = act("A", 0, 10)  # planned finish day 9
    # 30% over days 0..2 (3 days) = 10% a day; 70% left = 7 more days after day 2 -> day 9: on time.
    on_rate = progress_of(a, [match("A", n) for n in (0, 1, 2)], day(2))
    assert on_rate.forecast_finish == day(9) and on_rate.delay_days == 0
    # 20% over days 0..2 (no work on day 1) = 6.67% a day; 80% left = 12 days after day 2 -> day 14.
    slow = progress_of(a, [match("A", 0), match("A", 2)], day(2))
    assert slow.forecast_finish == day(14) and slow.delay_days == 5
    # A forecast never falls before the as-of date (work stopped after day 1, now day 25).
    stalled = progress_of(a, [match("A", 0), match("A", 1)], day(25))
    assert stalled.forecast_finish == day(25) and stalled.delay_days == 16


def test_an_activity_not_started_after_its_planned_start_is_assumed_to_start_today() -> None:
    not_due = progress_of(act("B", 5, 3), [], day(5))
    assert not_due.forecast_finish is None and not_due.delay_days == 0  # starts today as planned
    late = progress_of(act("A", 0, 10), [], day(4))
    assert late.forecast_finish == day(13) and late.delay_days == 4
    milestone = progress_of(act("M", 3, 0), [], day(6))
    assert milestone.forecast_finish == day(6) and milestone.delay_days == 3


def test_a_late_critical_activity_is_flagged() -> None:
    critical = act("A", 0, 10, critical=True)
    assert progress_of(critical, [match("A", 0)], day(4)).late_critical is True  # 10% done, 50% planned
    assert progress_of(critical, [match("A", n) for n in range(5)], day(4)).late_critical is False  # 50% done, 50% planned
    assert progress_of(act("B", 0, 10), [match("B", 0)], day(4)).late_critical is False  # not critical

    # Started early (planned days 2..11): 26% done by day 2 at 8.67% a day finishes on day 11, as
    # planned. Only 4 points behind the 30% planned on day 4: not flagged.
    early = act("E", 2, 10, critical=True)
    slightly_behind = progress_of(early, [match("E", 0), match("E", 1), match("E", 2)], day(4), {day(2): rain(4)})
    assert (slightly_behind.slippage, slightly_behind.delay_days, slightly_behind.late_critical) == (-4, 0, False)
    # Delayed (forecast after the planned finish) is flagged whatever the slippage: 18% over two
    # days with an hour of heavy rain each = 9% a day, 82% left needs 10 more days -> day 11.
    delayed = progress_of(critical, [match("A", 0), match("A", 1)], day(1), {day(0): rain(1), day(1): rain(1)})
    assert (delayed.slippage, delayed.delay_days, delayed.late_critical) == (-2, 2, True)


# --- Project totals and the S-curve ----------------------------------------------------------------------


def test_project_percentages_are_weighted_sums_of_work_day_progress() -> None:
    activities = [act("A", 0, 10, amount=300_000, critical=True), act("B", 10, 10, amount=100_000)]
    matches = [*(match("A", n) for n in range(6)), match("A", 0, "A second line"), match("B", 10), match("GONE", 2), match("GONE", 3)]
    result = project_progress(activities, matches, day(11), logbooks={day(10): rain(5)}, actual_through=day(10))
    assert result is not None
    assert result.weighting == WEIGHT_BY_AMOUNT
    # Planned: A 100% x 0.75 + B 20% x 0.25 = 80. Actual: A 60% (6 days) x 0.75 + B 5% (half a day) x 0.25 = 46.25.
    assert (result.planned_percent, result.actual_percent, result.slippage, result.status) == (80, 46.25, -33.75, "critical")
    assert [row.code for row in result.late_critical] == ["A"]
    # Work days on a code no longer in the PERT-CPM are kept aside, not counted.
    assert [(item.code, item.work_days, item.last_date) for item in result.orphaned] == [("GONE", 2, day(3))]
    assert result.work_days_counted == 7  # A's two lines of day 0 count once


def test_the_project_percent_is_known_for_every_day_from_the_start_to_the_last_verified_logbook() -> None:
    activities = [act("A", 0, 2), act("B", 2, 2)]  # by duration: 0.5 each, days 0..3
    matches = [match("A", 0), match("A", 1), match("B", 3)]
    logbooks = {day(0): None, day(1): None, day(3): None}
    result = project_progress(activities, matches, day(5), logbooks=logbooks, actual_through=day(3), project_start=day(-1))
    assert result is not None
    curve = [(point.day, point.planned, point.actual, point.logbook) for point in result.curve]
    assert curve == [
        (day(-1), 0, 0, False),  # the project starts a day before the first activity
        (day(0), 25, 25, True),
        (day(1), 50, 50, True),
        (day(2), 75, 50, False),  # no logbook that day: the progress so far is kept
        (day(3), 100, 75, True),
        (day(4), 100, None, False),  # no verified logbook after day 3: no actual value
        (day(5), 100, None, False),  # the planned line runs to the as-of date
    ]
    planned = [point.planned for point in result.curve]
    assert planned == sorted(planned)  # never goes down


def test_no_activities_means_no_progress_and_no_work_days_means_zero_actual() -> None:
    assert project_progress([], [match("A", 0)], day(0)) is None
    result = project_progress([act("A", 0, 4)], [], day(1))
    assert result is not None
    assert result.actual_percent == 0 and result.planned_percent == 50 and result.work_days_counted == 0
    assert all(point.actual is None for point in result.curve)


# --- Measured progress: the quantity done entered on the approved lines ------------------------------------


def test_a_quantity_done_entered_on_the_lines_is_measured_progress() -> None:
    excavation = PlannedActivity("A", "Excavation", 10, day(0), day(9), False, quantity=50, unit="cu.m.")
    matches = [
        ApprovedMatch("A", day(0), "A excavation, east", quantity=20),
        ApprovedMatch("A", day(0), "A excavation, west", quantity=5),  # two lines of one day add up
        ApprovedMatch("A", day(1), "A excavation"),  # no quantity entered: the work-day estimate
    ]
    measured, estimated = work_days(excavation, matches, {})
    assert (measured.measured, measured.quantity, measured.credit) == (True, 25, 50)  # 25 of 50 cu.m.
    assert (estimated.measured, estimated.quantity, estimated.credit) == (False, None, 10)  # 1 of 10 days
    assert actual_percent_on([measured, estimated], day(1)) == 60
    # A typed percent (links saved before quantities) counts as that percent.
    [day_with_percent] = work_days(excavation, [ApprovedMatch("A", day(0), "A excavation", percent=30)], {})
    assert (day_with_percent.measured, day_with_percent.credit) == (True, 30)
    # Without a PERT-CPM quantity, a quantity cannot be measured: the day is an estimate.
    [lump_sum] = work_days(act("A", 0, 10), [ApprovedMatch("A", day(0), "A", quantity=3)], {})
    assert (lump_sum.measured, lump_sum.credit) == (False, 10)


# --- The uploaded SWA as the official actual -------------------------------------------------------------


def test_progress_starts_from_the_uploaded_swa_and_adds_the_site_log_work_after_it() -> None:
    from rag_backend.services.progress import SwaAnchor

    a, b = act("A", 0, 10), act("B", 0, 10)  # equal weights (by duration)
    matches = [match("A", 0), match("A", 1), match("A", 7)]  # 10% each (estimated)
    swa = SwaAnchor(as_of=day(5), total=47.0, shares={"A": 60.0, "B": 30.0}, filename="swa.xlsx")
    on_swa_date = project_progress([a, b], matches, day(5), actual_through=day(8), swa=swa)
    assert on_swa_date.actual_percent == 47.0  # the SWA's total on its date
    assert {row.code: row.actual_percent for row in on_swa_date.activities} == {"A": 60, "B": 30}
    later = project_progress([a, b], matches, day(8), actual_through=day(8), swa=swa)
    assert later.actual_percent == 52.0  # 47 + 0.5 x 10 (A's site-log day after the SWA)
    assert later.work_days_counted == 3 and later.swa == swa  # the SWA's correction is not a work day
    curve = {point.day: point.actual for point in later.curve}
    assert (curve[day(1)], curve[day(5)], curve[day(8)]) == (10.0, 47.0, 52.0)  # the site logs before it
    before = project_progress([a, b], matches, day(3), actual_through=day(8), swa=swa)
    assert (before.actual_percent, before.swa) == (10.0, None)  # an SWA after the date is not used
