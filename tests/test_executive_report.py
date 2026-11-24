"""The Executive Report (Memoranda): the actual % is the SWA's total "% To Date" (BOQ amounts as
the weights), not the progress code's own actual; the slippage and status follow from it; the
cost, work groups and activities needing attention. Same project and activities as
test_monthly_reports (A1 10 days, critical; B2 4 days, completed on 2026-04-01)."""

from datetime import date

import pytest

from rag_backend.services.boq import BoqItem
from rag_backend.services.executive_report import NO_ACTUAL_RECOMMENDATIONS, RECOMMENDATIONS, build_executive_report
from rag_backend.services.monthly_reports import NO_ACTUAL, ContractValues
from rag_backend.services.progress import ApprovedMatch

from test_monthly_reports import PROJECT, progress_on

MATCHES = [
    ApprovedMatch("A1", date(2026, 3, 30)), ApprovedMatch("A1", date(2026, 4, 1)), ApprovedMatch("A1", date(2026, 4, 2)),
    ApprovedMatch("B2", date(2026, 4, 1), completed=True),
]
# The BOQ weighs the two items equally (50/50), unlike the activities (75/25): the report must use the SWA's.
ITEMS = [
    BoqItem("801", "Excavation", "cu.m.", 50, 100, 5000, "A1", "PART II. CIVIL"),
    BoqItem("1027", "Plastering", "l.s.", 1, 5000, 5000, "B2", "PART II. CIVIL"),
]


def test_the_actual_comes_from_the_swa() -> None:
    progress = progress_on(date(2026, 4, 30), MATCHES)
    report = build_executive_report(PROJECT, date(2026, 4, 30), ITEMS, progress, ContractValues())
    assert progress.actual_percent == pytest.approx(47.5)  # the progress code's weighting (75/25)
    assert report["progress"]["actual_percent"] == pytest.approx(65)  # SWA: 30% x 50 + 100% x 50
    assert report["progress"]["actual_source"] == "swa"
    assert report["progress"]["planned_percent"] == pytest.approx(100)
    assert report["progress"]["slippage"] == pytest.approx(-35)
    assert report["progress"]["status"] == "critical"
    assert report["recommendations"] == RECOMMENDATIONS["critical"]
    assert report["period_start"] == "2026-04-01"
    assert report["progress"]["previous_percent"] == pytest.approx(5)  # A1 10% x 50 by March 31
    assert report["progress"]["this_period_percent"] == pytest.approx(60)

    financial = report["financial"]
    assert (financial["total_contract_cost"], financial["cost_to_date"], financial["cost_balance"]) == pytest.approx((10000, 6500, 3500))
    assert financial["cost_percent"] == pytest.approx(65)

    [group] = report["work_groups"]
    assert group["label"] == "PART II. CIVIL"
    assert (group["weight"], group["percent_to_date"], group["accomplished"]) == pytest.approx((100, 65, 65))

    assert report["attention"][0]["code"] == "A1"  # late on the critical path, the worst first
    assert report["contract"]["calendar_days_elapsed"] == 34


def test_no_actual_progress_yet() -> None:
    progress = progress_on(date(2026, 4, 30), [])
    report = build_executive_report(PROJECT, date(2026, 4, 30), ITEMS, progress, ContractValues())
    assert report["progress"]["actual_percent"] == 0
    assert report["progress"]["status"] is None
    assert report["progress"]["remarks"] == NO_ACTUAL
    assert report["recommendations"] == NO_ACTUAL_RECOMMENDATIONS
