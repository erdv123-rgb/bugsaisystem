"""Actual progress calculations (rag_backend/services/progress.py): no database, no API."""

from datetime import date, timedelta

import pytest

from rag_backend.services.progress import (
    SLIPPAGE_AHEAD,
    SLIPPAGE_BEHIND,
    SLIPPAGE_CRITICAL,
    SLIPPAGE_FAR_AHEAD,
    WEIGHT_BY_AMOUNT,
    WEIGHT_BY_DURATION,
    PlannedActivity,
    ProgressEntry,
    ProgressError,
    activity_progress,
    check_new_entry,
    planned_percent,
    project_progress,
    status_for,
    status_message,
    weights,
)

D = date(2026, 3, 1)


def day(n: int) -> date:
    """Day n of the schedule (day 0 = 2026-03-01)."""
    return D + timedelta(days=n)


def act(code: str, start: int, duration: int, *, critical: bool = False, quantity: float | None = None, unit: str | None = None,
        amount: float | None = None) -> PlannedActivity:
    finish = day(start + duration - 1) if duration > 0 else day(start)
    return PlannedActivity(code, f"Activity {code}", duration, day(start), finish, critical, quantity, unit, amount)


def pct(code: str, n: int, percent: float) -> ProgressEntry:
    return ProgressEntry(code, day(n), percent=percent)


def qty(code: str, n: int, quantity: float) -> ProgressEntry:
    return ProgressEntry(code, day(n), quantity=quantity)


# --- Planned % -----------------------------------------------------------------------------------


def test_planned_percent_is_linear_counted_at_the_end_of_each_day() -> None:
    four = act("A", 2, 4)  # days 2..5
    assert planned_percent(four, day(1)) == 0
    assert planned_percent(four, day(2)) == 25  # end of the first day
    assert planned_percent(four, day(3)) == 50
    assert planned_percent(four, day(5)) == 100
    assert planned_percent(four, day(30)) == 100


def test_a_milestone_is_0_before_its_date_and_100_from_it() -> None:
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


def test_a_milestone_without_an_amount_does_not_block_amount_weighting() -> None:
    activities = [
        act("A", 0, 10, amount=400_000), act("B", 10, 10, amount=300_000), act("C", 20, 5, amount=200_000),
        act("D", 25, 5, amount=100_000), act("M", 30, 0),  # milestone: no amount
    ]
    result, method = weights(activities)
    assert method == WEIGHT_BY_AMOUNT
    assert result == {"A": 0.4, "B": 0.3, "C": 0.2, "D": 0.1, "M": 0.0}
    progress = project_progress(activities, [pct("A", 0, 50)], day(0))
    assert progress is not None and progress.weighting == WEIGHT_BY_AMOUNT
    assert progress.actual_percent == 20  # A: 50% x 0.4


# --- Actual %, start, finish, cap ------------------------------------------------------------------


def test_quantities_count_as_a_share_of_the_activity_quantity() -> None:
    footing = act("A", 0, 10, quantity=50, unit="cu.m.")
    row = activity_progress(footing, [qty("A", 1, 10), qty("A", 3, 15)], 1.0, day(5))
    assert row.actual_percent == 50  # 25 of 50 cu.m.
    assert row.actual_start == day(1)
    assert row.actual_finish is None
    assert row.last_progress_date == day(3)


def test_actual_start_ignores_zero_entries_and_finish_is_the_day_it_reaches_100() -> None:
    a = act("A", 0, 5)
    row = activity_progress(a, [pct("A", 0, 0), pct("A", 2, 60), pct("A", 4, 40)], 1.0, day(10))
    assert row.actual_start == day(2)
    assert row.actual_finish == day(4)
    assert row.actual_percent == 100
    assert row.forecast_finish is None


def test_entries_after_the_as_of_date_are_not_counted() -> None:
    row = activity_progress(act("A", 0, 5), [pct("A", 1, 30), pct("A", 6, 70)], 1.0, day(3))
    assert row.actual_percent == 30 and row.actual_finish is None


def test_a_new_value_above_100_percent_is_refused_with_what_is_left() -> None:
    footing = act("A", 0, 10, quantity=50, unit="cu.m.")
    others = [qty("A", 1, 30), qty("A", 2, 14)]
    check_new_entry(footing, others, quantity=6, percent=None)  # exactly 100% is allowed
    with pytest.raises(ProgressError, match=r"would reach 112%.*56 of 50 cu\.m\..*At most 6 cu\.m\. can still be recorded"):
        check_new_entry(footing, others, quantity=12, percent=None)

    plain = act("B", 0, 4)
    with pytest.raises(ProgressError, match=r"would reach 110%\. At most 30% can still be recorded"):
        check_new_entry(plain, [pct("B", 1, 70)], quantity=None, percent=40)


@pytest.mark.parametrize(
    ("activity", "quantity", "percent", "message"),
    [
        (act("A", 0, 10, quantity=50, unit="m"), None, 20, "measured in m: enter the quantity"),
        (act("B", 0, 10), 5, None, "has no quantity: enter the percent"),
        (act("B", 0, 10), None, 120, "percent from 0 to 100"),
        (act("B", 0, 10), None, -1, "percent from 0 to 100"),
        (act("A", 0, 10, quantity=50, unit="m"), -2, None, "quantity of 0 or more"),
    ],
    ids=["percent-for-a-quantity-activity", "quantity-for-a-percent-activity", "above-100", "negative-percent", "negative-quantity"],
)
def test_the_input_must_fit_the_activity(activity, quantity, percent, message) -> None:
    with pytest.raises(ProgressError, match=message):
        check_new_entry(activity, [], quantity=quantity, percent=percent)


def test_a_total_above_100_after_a_quantity_change_is_shown_capped_with_a_warning() -> None:
    reduced = act("A", 0, 10, quantity=40, unit="cu.m.")  # 50 when the 48 cu.m. were recorded
    row = activity_progress(reduced, [qty("A", 1, 48)], 1.0, day(3))
    assert row.actual_percent == 100
    assert row.over_recorded is True
    assert row.actual_finish == day(1)


def test_quantities_recorded_for_an_activity_without_a_quantity_any_more_are_not_counted() -> None:
    row = activity_progress(act("A", 0, 10), [qty("A", 1, 5), pct("A", 2, 10)], 1.0, day(3))
    assert row.actual_percent == 10
    assert row.unusable_entries == 1


# --- Slippage, delay, late critical -------------------------------------------------------------------


def test_slippage_is_actual_minus_planned_and_negative_means_behind() -> None:
    assert status_for(0) == "on_track"
    assert status_for(-40) == "critical"
    assert status_for(40) == "far_ahead"
    # The values confirmed by the user.
    assert (SLIPPAGE_FAR_AHEAD, SLIPPAGE_AHEAD, SLIPPAGE_BEHIND, SLIPPAGE_CRITICAL) == (15.0, 5.0, -5.0, -15.0)

    row = activity_progress(act("A", 0, 10), [pct("A", 0, 10), pct("A", 1, 10)], 1.0, day(4))
    assert row.planned_percent == 50 and row.actual_percent == 20
    assert row.slippage == -30


@pytest.mark.parametrize(
    ("slippage", "status"),
    [(-15, "critical"), (-14.9, "behind"), (-5, "behind"), (-4.9, "on_track"), (4.9, "on_track"), (5, "ahead"), (14.9, "ahead"), (15, "far_ahead")],
)
def test_status_boundaries(slippage, status) -> None:
    assert status_for(slippage) == status


def test_the_contractor_notice_states_date_percentages_slippage_and_status() -> None:
    behind = project_progress([act("A", 0, 10)], [pct("A", 0, 33)], day(4))  # planned 50%
    assert behind is not None and behind.status == "critical"
    assert status_message(behind) == "As of 2026-03-05 the project is critically behind schedule: planned 50%, actual 33%, slippage -17%."
    ahead = project_progress([act("A", 0, 10)], [pct("A", 0, 46)], day(3))  # planned 40%
    assert ahead is not None and ahead.status == "ahead"
    assert status_message(ahead) == "As of 2026-03-04 the project is ahead of schedule: planned 40%, actual 46%, slippage +6%."
    third = project_progress([act("A", 0, 3)], [pct("A", 0, 10)], day(0))  # planned 33.33%
    assert third is not None
    assert status_message(third) == "As of 2026-03-01 the project is critically behind schedule: planned 33.33%, actual 10%, slippage -23.33%."


def test_delay_days_use_the_actual_finish_when_finished() -> None:
    a = act("A", 0, 4)  # planned finish day 3
    on_time = activity_progress(a, [pct("A", 3, 100)], 1.0, day(10))
    late = activity_progress(a, [pct("A", 2, 50), pct("A", 6, 50)], 1.0, day(10))
    assert on_time.delay_days == 0
    assert late.actual_finish == day(6) and late.delay_days == 3


def test_delay_days_use_a_forecast_from_the_current_rate_when_not_finished() -> None:
    a = act("A", 0, 10)  # planned finish day 9
    # 30% over days 0..2 (3 days) = 10% a day; 70% left = 7 more days after day 2 -> day 9: on time.
    on_rate = activity_progress(a, [pct("A", 0, 10), pct("A", 2, 20)], 1.0, day(2))
    assert on_rate.forecast_finish == day(9) and on_rate.delay_days == 0
    # 20% over days 0..3 (4 days) = 5% a day; 80% left = 16 days after day 3 -> day 19: 10 days late.
    slow = activity_progress(a, [pct("A", 0, 10), pct("A", 3, 10)], 1.0, day(3))
    assert slow.forecast_finish == day(19) and slow.delay_days == 10
    # A forecast never falls before the as-of date (work stopped after day 3, now day 25).
    stalled = activity_progress(a, [pct("A", 0, 10), pct("A", 3, 10)], 1.0, day(25))
    assert stalled.forecast_finish == day(25) and stalled.delay_days == 16


def test_an_activity_not_started_after_its_planned_start_is_assumed_to_start_today() -> None:
    a = act("A", 0, 10)  # planned day 0..9
    not_due = activity_progress(act("B", 5, 3), [], 1.0, day(5))
    assert not_due.forecast_finish is None and not_due.delay_days == 0  # starts today as planned
    late = activity_progress(a, [], 1.0, day(4))
    assert late.forecast_finish == day(13) and late.delay_days == 4
    milestone = activity_progress(act("M", 3, 0), [], 1.0, day(6))
    assert milestone.forecast_finish == day(6) and milestone.delay_days == 3


def test_a_late_critical_activity_is_flagged() -> None:
    critical = act("A", 0, 10, critical=True)
    behind = activity_progress(critical, [pct("A", 0, 10)], 1.0, day(4))  # 10% done, 50% planned
    assert behind.late_critical is True
    on_plan = activity_progress(critical, [pct("A", 0, 30), pct("A", 2, 20)], 1.0, day(4))  # 50% done, 50% planned
    assert on_plan.late_critical is False
    not_critical = activity_progress(act("B", 0, 10), [pct("B", 0, 10)], 1.0, day(4))
    assert not_critical.late_critical is False

    # Planned 50% on day 4. Done on day 0, so the forecast is on time (delay 0): only the slippage counts.
    slightly_behind = activity_progress(critical, [pct("A", 0, 45.1)], 1.0, day(4))
    assert (slightly_behind.slippage, slightly_behind.delay_days, slightly_behind.late_critical) == (-4.9, 0, False)
    behind_at_threshold = activity_progress(critical, [pct("A", 0, 45)], 1.0, day(4))
    assert (behind_at_threshold.slippage, behind_at_threshold.delay_days, behind_at_threshold.late_critical) == (-5, 0, True)
    # Delayed (forecast after the planned finish) is flagged whatever the slippage.
    # 18% over days 0..1 = 9% a day: 82% left needs 10 more days -> day 11, 2 days after day 9.
    delayed = activity_progress(critical, [pct("A", 0, 9), pct("A", 1, 9)], 1.0, day(1))
    assert (delayed.slippage, delayed.delay_days, delayed.late_critical) == (-2, 2, True)


# --- Project totals and the S-curve ----------------------------------------------------------------------


def test_project_percentages_are_weighted_sums() -> None:
    activities = [act("A", 0, 10, amount=300_000, critical=True), act("B", 10, 10, amount=100_000, quantity=200, unit="sq.m.")]
    entries = [pct("A", 0, 40), pct("A", 4, 20), qty("B", 10, 50), pct("GONE", 2, 30)]
    result = project_progress(activities, entries, day(11), actual_through=day(10))
    assert result is not None
    assert result.weighting == WEIGHT_BY_AMOUNT
    # Planned: A 100% x 0.75 + B 20% x 0.25 = 80. Actual: A 60% x 0.75 + B 25% x 0.25 = 51.25.
    assert result.planned_percent == 80
    assert result.actual_percent == 51.25
    assert result.slippage == -28.75
    assert result.status == "critical"
    assert [row.code for row in result.late_critical] == ["A"]
    # Progress for a code no longer in the PERT-CPM is kept aside, not counted.
    assert [(item.code, item.entries, item.last_date) for item in result.orphaned] == [("GONE", 1, day(2))]
    assert result.entries_counted == 3


def test_the_s_curve_is_cumulative_and_stops_the_actual_line_at_the_last_verified_day() -> None:
    activities = [act("A", 0, 2), act("B", 2, 2)]  # by duration: 0.5 each, days 0..3
    entries = [pct("A", 0, 50), pct("A", 1, 50), pct("B", 3, 50)]
    result = project_progress(activities, entries, day(5), actual_through=day(3))
    assert result is not None
    curve = [(point.day, point.planned, point.actual) for point in result.curve]
    assert curve == [
        (day(0), 25, 25),
        (day(1), 50, 50),
        (day(2), 75, 50),
        (day(3), 100, 75),
        (day(4), 100, None),  # no verified logbook after day 3
        (day(5), 100, None),  # the curve runs to the as-of date
    ]
    planned = [point.planned for point in result.curve]
    assert planned == sorted(planned)  # never goes down


def test_no_activities_means_no_progress_and_no_entries_means_zero_actual() -> None:
    assert project_progress([], [pct("A", 0, 10)], day(0)) is None
    result = project_progress([act("A", 0, 4)], [], day(1))
    assert result is not None
    assert result.actual_percent == 0 and result.planned_percent == 50
    assert all(point.actual is None for point in result.curve)
