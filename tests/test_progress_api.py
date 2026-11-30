"""The AI's matches of verified logbook lines to PERT-CPM activities, the site engineer's
approvals (work days: site records that earn no progress) and the progress endpoint, whose actual
comes only from the manager's SWA (added with conftest.add_swa).

Gemini is a fake (from test_daily_logbooks; model.matching answers the line matching). Accounts:
maria admin, ana manager, juan/rosa site engineers, pedro contractor, nobody pending. juan and
pedro are members of the project; rosa is not. The project starts 2026-01-05, so A1 (10 days) is
planned 01-05..01-14 and B2 (5 days) 01-15..01-19. The sample logbook has no heavy rain.
"""

import re
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from conftest import add_swa, audit_log
from sqlalchemy import select, update

from rag_backend.api import routes
from rag_backend.database.models import DailyLogbook, LogbookLineLink, LogbookLineLinkHistory
from rag_backend.services.logbook_extraction import LlmActivity
from rag_backend.services.logbook_matching import MATCHING_STOPPED, LlmLineMatch, LlmLineMatches

from test_daily_logbooks import confirmed, model, project_id, sample_answer, storage, t, upload, v  # noqa: F401
from test_daily_logbooks import url as logbook_url
from test_project_documents import upload_pert
from test_project_members import people  # noqa: F401
from schedule_files import save_schedule
from test_schedule_build import bar_chart_workbook

ACTIVITIES = [
    {"code": "A1", "description": "Excavation for footings", "duration_days": 10, "unit": "cu.m.", "quantity": 50},
    {"code": "B2", "description": "Pouring of footing concrete", "duration_days": 5, "predecessors": ["A1"]},
]
CIVIL = "Civil/ Structural Works"


async def save_activities(client, people, project, activities=ACTIVITIES):  # noqa: F811
    """ana (the manager) uploads the PERT-CPM file once, then imports its schedule (CSV)."""
    detail = await client.get(f"/api/v1/projects/{project}", headers=people["headers"]["ana"])
    if detail.json().get("pert_cpm") is None:
        uploaded = await upload_pert(client, people["headers"]["ana"], project)
        assert uploaded.status_code == 201, uploaded.text
    response = await save_schedule(client, people["headers"]["ana"], project, activities)
    assert response.status_code == 200, response.text


async def logbook_with_lines(client, people, project, model, log_date: str, lines: list, *, verify: bool = True) -> dict:  # noqa: F811
    """A logbook of that date whose activity lines are `lines` (texts of Civil/ Structural Works
    lines, or (category, text) pairs), verified by juan."""
    juan = people["headers"]["juan"]
    pairs = [line if isinstance(line, tuple) else (CIVIL, line) for line in lines]
    model.answer = sample_answer(date=v(log_date), activities=[LlmActivity(category=category, text=t(text)) for category, text in pairs])
    response = await upload(client, juan, project, log_date=log_date)
    assert response.status_code == 201, response.text
    logbook = response.json()
    if verify:
        verified = await client.post(logbook_url(project, logbook["id"], "verify"), headers=juan, json={"data": confirmed(logbook["data"])})
        assert verified.status_code == 200, verified.text
        logbook = verified.json()
    return logbook


def links_url(project: str, logbook: str, *parts: str) -> str:
    return "/".join([f"/api/v1/projects/{project}/logbooks/{logbook}/links", *parts])


def progress_url(project: str, as_of: str | None = None) -> str:
    return f"/api/v1/projects/{project}/progress" + (f"?as_of={as_of}" if as_of else "")


async def link(client, headers, project, logbook, index, **body):
    return await client.put(links_url(project, logbook), headers=headers, json={"category": CIVIL, "line_index": index, **body})


@pytest.fixture
async def setup(client, people, project_id, model):  # noqa: F811
    await save_activities(client, people, project_id)
    logbook = await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 excavation of footings", "Housekeeping"])
    return project_id, logbook["id"]


# --- AI matching and the site engineer's decisions ------------------------------------------------------


def proposals(*items: tuple) -> LlmLineMatches:
    """The fake matching answer: (line id, code, confidence[, hint])."""
    return LlmLineMatches(matches=[
        LlmLineMatch(line_id=item[0], activity_code=item[1], confidence=item[2], reason=f"{item[0]} reason.", status_hint=item[3] if len(item) > 3 else "")
        for item in items
    ])


async def test_verifying_matches_the_lines_and_the_site_engineer_approves(client, people, project_id, model, session_factory) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    juan = people["headers"]["juan"]
    model.matching.answer = proposals(("L1", "A1", 0.92), ("L2", "", 0.9))
    verified = await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 excavation of footings", "Housekeeping"])
    assert verified["line_matching"] == "started"  # matched in the background, after the response
    logbook = verified["id"]
    # One text-only call with the schedule and the verified lines.
    (messages,) = model.matching.calls
    assert "A1 | - | Excavation for footings" in messages[1].content and "L1 [Civil/ Structural Works] A1 excavation of footings" in messages[1].content
    async with session_factory() as session:
        before = (await session.execute(select(DailyLogbook))).scalar_one()
        before = (before.status, before.reviewed_data, before.extracted_data, before.updated_at)

    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert (listed["linkable"], listed["matched"], listed["match_threshold"]) == (True, True, 0.75)
    assert (listed["matching_status"], listed["matching_error"]) == ("done", None)
    assert [(line["line_index"], line["text"], line["link"]) for line in listed["lines"]] == [
        (0, "A1 excavation of footings", None), (1, "Housekeeping", None),  # proposals only: nothing counts yet
    ]
    first, second = (line["match"] for line in listed["lines"])
    assert (first["activity_code"], first["confidence"], first["category"], first["decision"], first["reason"]) == ("A1", 0.92, "proposed", "pending", "L1 reason.")
    assert (second["activity_code"], second["category"]) == (None, "unmatched")
    assert listed["activities"][0] == {
        "code": "A1", "description": "Excavation for footings", "work_group": None, "planned_start": "2026-01-05", "planned_finish": "2026-01-14",
        "unit": "cu.m.", "quantity": 50,  # the quantity done on a line is entered in this unit
    }
    assert (await client.get(progress_url(project_id, "2026-01-10"), headers=juan)).json()["actual_percent"] == 0

    approved = await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="A1")
    assert approved.status_code == 200, approved.text
    line = approved.json()["lines"][0]
    assert (line["link"]["activity_code"], line["link"]["completed"], line["link"]["entered_by"]) == ("A1", False, "juan")
    assert (line["match"]["decision"], line["match"]["decided_by"]) == ("approved", "juan")
    # A line the AI matched to no activity (housekeeping) is rejected: it is decided, no longer pending.
    other = await client.post(links_url(project_id, logbook).replace("/links", "/matches/reject"), headers=juan, json={"category": CIVIL, "line_index": 1})
    assert other.status_code == 200, other.text
    rejected_line = other.json()["lines"][1]
    assert (rejected_line["link"], rejected_line["match"]["activity_code"], rejected_line["match"]["decision"]) == (None, None, "rejected")
    # Matching again sends nothing: both lines are decided.
    assert (await client.post(links_url(project_id, logbook).replace("/links", "/matches"), headers=juan)).status_code == 200
    assert len(model.matching.calls) == 1

    # The approved line is a work day (a site record): no actual until the manager's SWA.
    before_swa = (await client.get(progress_url(project_id, "2026-01-10"), headers=juan)).json()
    assert (before_swa["actual_percent"], before_swa["swa"]) == (0, None)
    assert next(item for item in before_swa["activities"] if item["code"] == "A1")["work_days"] == 1
    await add_swa(session_factory, project_id, "2026-01-10", {"A1": 10.0}, 6.67, filename="SWA.xlsx")

    progress = (await client.get(progress_url(project_id, "2026-01-10"), headers=juan)).json()
    assert progress["available"] is True and progress["weighting"] == "duration"
    # A1 (weight 10/15): planned 60% (day 6 of 10); actual 10% on the SWA. B2 (5/15): not due.
    # The project's actual is the SWA's encoded total.
    assert progress["planned_percent"] == 40 and progress["actual_percent"] == 6.67
    assert progress["swa"] == {"as_of": "2026-01-10", "actual_percent": 6.67, "filename": "SWA.xlsx"}
    assert progress["slippage"] == -33.33 and progress["status"] == "critical"
    assert progress["thresholds"] == {"far_ahead": 15.0, "ahead": 5.0, "behind": -5.0, "critical": -15.0}
    assert progress["verified_logbooks"] == 1 and progress["last_verified_date"] == "2026-01-10"
    row = next(item for item in progress["activities"] if item["code"] == "A1")
    assert (row["actual_percent"], row["actual_start"], row["actual_finish"], row["weight_percent"]) == (10, "2026-01-10", None, 66.67)
    assert (row["work_days"], row["completed_on"]) == (1, None)
    assert row["is_critical"] is True and row["late_critical"] is True  # behind its planned 60%
    assert progress["curve"][0] == {"day": "2026-01-05", "planned": 6.67, "actual": 0, "logbook": False}
    assert next(p for p in progress["curve"] if p["day"] == "2026-01-10") == {"day": "2026-01-10", "planned": 40, "actual": 6.67, "logbook": True}
    assert next(p for p in progress["curve"] if p["day"] == "2026-01-09")["actual"] == 0  # 0 before the first SWA

    # The verified logbook itself is never changed.
    async with session_factory() as session:
        after = (await session.execute(select(DailyLogbook))).scalar_one()
    assert (after.status, after.reviewed_data, after.extracted_data, after.updated_at) == before


async def test_changing_rejecting_and_undoing_keep_the_history(client, people, project_id, model, session_factory) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    juan = people["headers"]["juan"]
    model.matching.answer = proposals(("L1", "B2", 0.6))  # below the threshold: needs review
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 digging"]))["id"]
    assert (await client.get(links_url(project_id, logbook), headers=juan)).json()["lines"][0]["match"]["category"] == "needs_review"

    changed = await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="A1")
    assert changed.json()["lines"][0]["match"]["decision"] == "changed"
    assert (await client.get(progress_url(project_id, "2026-01-10"), headers=juan)).json()["actual_percent"] == 0  # a site record

    # Undo: the link goes, the proposal waits for a decision again.
    link_id = changed.json()["lines"][0]["link"]["id"]
    undone = await client.delete(links_url(project_id, logbook, link_id), headers=juan)
    assert undone.status_code == 200
    assert (undone.json()["lines"][0]["link"], undone.json()["lines"][0]["match"]["decision"]) == (None, "pending")

    await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="B2")
    rejected = await client.post(links_url(project_id, logbook).replace("/links", "/matches/reject"), headers=juan, json={"category": CIVIL, "line_index": 0})
    assert rejected.status_code == 200, rejected.text
    line = rejected.json()["lines"][0]
    assert (line["link"], line["match"]["decision"], line["match"]["decided_by"]) == (None, "rejected", "juan")
    assert (await client.get(progress_url(project_id, "2026-01-10"), headers=juan)).json()["actual_percent"] == 0

    async with session_factory() as session:
        history = (await session.execute(select(LogbookLineLinkHistory).order_by(LogbookLineLinkHistory.changed_at))).scalars().all()
    assert [(row.action, row.changed_by) for row in history] == [("created", "juan"), ("removed", "juan"), ("created", "juan"), ("removed", "juan")]
    assert history[0].after["activity_code"] == "A1" and history[3].before["activity_code"] == "B2"
    missing = await client.post(links_url(project_id, logbook).replace("/links", "/matches/reject"), headers=juan, json={"category": CIVIL, "line_index": 7})
    assert missing.status_code == 404
    recorded = await audit_log(session_factory, "line_match_approved", "line_match_changed", "line_match_rejected")
    assert [(action, details["activity_code"] if "activity_code" in details else None, details["ai_activity_code"]) for action, _, _, details in recorded] == [
        ("line_match_changed", "A1", "B2"), ("line_match_approved", "B2", "B2"), ("line_match_rejected", None, "B2"),
    ]


async def test_an_approved_completion_is_recorded_but_only_the_swa_completes_the_activity(client, people, project_id, model) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    juan = people["headers"]["juan"]
    model.matching.answer = proposals(("L1", "A1", 0.9, "completed"), ("L2", "A1", 0.9, "completed"))
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 excavation completed", "A1 backfill"]))["id"]
    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert [(line["states_completion"], line["match"]["status_hint"]) for line in listed["lines"]] == [(True, "completed"), (False, None)]

    refused = await link(client, juan, project_id, logbook, 1, link_type="activity", activity_code="A1", completed=True)
    assert refused.status_code == 422 and "does not say that the activity was completed" in refused.json()["detail"]
    done = await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="A1", completed=True)
    assert done.status_code == 200 and done.json()["lines"][0]["link"]["completed"] is True

    row = next(item for item in (await client.get(progress_url(project_id, "2026-01-10"), headers=juan)).json()["activities"] if item["code"] == "A1")
    assert (row["actual_percent"], row["actual_finish"], row["completed_on"], row["work_days"]) == (0, None, None, 1)


async def test_a_matching_failure_never_blocks_verification_and_can_be_retried(client, people, project_id, model) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    juan = people["headers"]["juan"]
    model.matching.answer = RuntimeError("429 ResourceExhausted")
    verified = await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 digging", "B2 pouring"])
    assert (verified["status"], verified["line_matching"]) == ("verified", "started")
    logbook = verified["id"]
    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert listed["matched"] is False and all(line["match"] is None for line in listed["lines"])
    assert (listed["matching_status"], listed["matching_error"]) == ("failed", "Today's usage limit has been reached. Try again tomorrow.")

    # "Match again" answers at once (running); the result is read from .../links afterwards.
    matches_url = links_url(project_id, logbook).replace("/links", "/matches")
    unavailable = await client.post(matches_url, headers=juan)
    assert unavailable.status_code == 200 and unavailable.json()["matching_status"] == "running"
    assert (await client.get(links_url(project_id, logbook), headers=juan)).json()["matching_status"] == "failed"

    model.matching.answer = proposals(("L1", "A1", 0.9), ("L2", "B2", 0.8))
    again = await client.post(matches_url, headers=juan)
    assert again.status_code == 200 and (again.json()["matching_status"], again.json()["matching_error"]) == ("running", None)
    again = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert again["matched"] is True and again["matching_status"] == "done"
    assert [line["match"]["activity_code"] for line in again["lines"]] == ["A1", "B2"]

    # Matching again keeps the lines already decided on: they are not even sent.
    await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="A1")
    model.matching.answer = proposals(("L1", "", 0.9))
    assert (await client.post(matches_url, headers=juan)).status_code == 200
    assert "B2 pouring" in model.matching.calls[-1][1].content and "A1 digging" not in model.matching.calls[-1][1].content
    third = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert [(line["match"]["activity_code"], line["match"]["decision"]) for line in third["lines"]] == [("A1", "approved"), (None, "pending")]


async def test_verifying_starts_the_matching_in_the_background_once(client, people, project_id, model, session_factory, monkeypatch) -> None:  # noqa: F811
    """Verify answers before the matching runs; the run gets the session factory (its own
    session), a second start while it runs is refused, and a run cut off counts as failed."""
    started = []

    async def recorded(*args) -> None:  # stands in for the run: it never finishes by itself
        started.append(args)

    real_run = routes.run_line_matching
    monkeypatch.setattr(routes, "run_line_matching", recorded)
    await save_activities(client, people, project_id)
    juan = people["headers"]["juan"]
    model.matching.answer = proposals(("L1", "A1", 0.9))
    verified = await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 digging"])
    assert (verified["status"], verified["line_matching"]) == ("verified", "started")
    logbook = verified["id"]
    ((logbook_id, _, matcher, factory),) = started
    assert (str(logbook_id), factory, model.matching.calls) == (logbook, session_factory, [])  # not run in the request
    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert (listed["matching_status"], listed["matching_error"], listed["matched"]) == ("running", None, False)

    # "Match again" while it runs: answered at once, nothing new is started.
    matches_url = links_url(project_id, logbook).replace("/links", "/matches")
    again = await client.post(matches_url, headers=juan)
    assert again.status_code == 200 and again.json()["matching_status"] == "running" and len(started) == 1

    # No sign of life for 5 minutes (the backend restarted): failed, and it may start again.
    stale = datetime.now(timezone.utc) - timedelta(minutes=6)

    async def set_matching(**values) -> None:
        async with session_factory() as session:
            await session.execute(update(DailyLogbook).where(DailyLogbook.id == logbook_id).values(**values, updated_at=DailyLogbook.updated_at))
            await session.commit()

    async with session_factory() as session:
        before = (await session.get(DailyLogbook, uuid.UUID(logbook))).updated_at
    # Started long ago, but a batch finished just now: still running (a long logbook).
    await set_matching(matching_started_at=stale, matching_heartbeat_at=datetime.now(timezone.utc))
    assert (await client.get(links_url(project_id, logbook), headers=juan)).json()["matching_status"] == "running"
    assert (await client.post(matches_url, headers=juan)).json()["matching_status"] == "running" and len(started) == 1
    await set_matching(matching_heartbeat_at=stale)
    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert (listed["matching_status"], listed["matching_error"]) == ("failed", MATCHING_STOPPED)
    assert (await client.post(matches_url, headers=juan)).json()["matching_status"] == "running" and len(started) == 2

    # The cut-off run finishing late changes nothing; the new run records its result.
    await real_run(logbook_id, stale, matcher, session_factory)
    assert (await client.get(links_url(project_id, logbook), headers=juan)).json()["matching_status"] == "running"
    await real_run(*started[1])
    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert (listed["matching_status"], listed["matching_error"], listed["matched"]) == ("done", None, True)
    async with session_factory() as session:
        row = await session.get(DailyLogbook, uuid.UUID(logbook))
    assert row.matching_finished_at is not None and row.updated_at == before  # the logbook's values are untouched


async def test_a_failure_to_save_the_matches_is_recorded(client, people, project_id, model, monkeypatch) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    juan = people["headers"]["juan"]

    async def broken(*args, **kwargs) -> None:
        raise RuntimeError("database is locked")

    monkeypatch.setattr(routes.LogbookLineMatchRepository, "replace_pending", broken)
    model.matching.answer = proposals(("L1", "A1", 0.9))
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 digging"]))["id"]
    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert (listed["matching_status"], listed["matching_error"]) == ("failed", "The matches could not be saved. Try again.")


# The form prints 6 lines per category: 4 Architectural Works lines, then 6 Civil (the form's order).
TEN_LINES = [f"A1 excavation part {number}" for number in range(1, 11)]
TEN = [("Architectural Works", text) for text in TEN_LINES[:4]] + [(CIVIL, text) for text in TEN_LINES[4:]]
TOO_SLOW = "The service was too slow. Try again."


def answers_by_text(codes: dict):
    """A fake matching answer per call: each line of the call gets the code of its text; a call
    with a line mapped to an exception fails with it."""

    def answer(messages):
        lines = re.findall(r"^L(\d+) \[[^\]]*\] (.*)$", messages[1].content, re.MULTILINE)
        for _, text in lines:
            if isinstance(codes.get(text), Exception):
                return codes[text]
        return proposals(*((f"L{number}", codes.get(text, ""), 0.9) for number, text in lines))

    return answer


def lines_sent(messages) -> list[str]:
    return re.findall(r"^L\d+ \[[^\]]*\] (.*)$", messages[1].content, re.MULTILINE)


async def test_lines_are_matched_in_batches_of_four_each_saved_at_once(client, people, project_id, model, monkeypatch) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    juan = people["headers"]["juan"]
    events = []
    real_save = routes.LogbookLineMatchRepository.replace_pending

    async def recorded_save(self, logbook_id, lines, matches):
        events.append(("save", len(lines)))
        await real_save(self, logbook_id, lines, matches)

    def recorded_answer(messages):
        events.append(("call", len(lines_sent(messages))))
        return answers_by_text(dict.fromkeys(TEN_LINES, "A1"))(messages)

    monkeypatch.setattr(routes.LogbookLineMatchRepository, "replace_pending", recorded_save)
    model.matching.answer = recorded_answer
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", TEN))["id"]

    # Three calls (4, 4 and 2 lines), one after another, each batch saved before the next call.
    assert events == [("call", 4), ("save", 4), ("call", 4), ("save", 4), ("call", 2), ("save", 2)]
    assert [lines_sent(call) for call in model.matching.calls] == [TEN_LINES[0:4], TEN_LINES[4:8], TEN_LINES[8:10]]
    # Each call without thinking.
    assert model.matching.options == [{"generation_config": {"thinking_config": {"thinking_budget": 0}}}] * 3
    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert (listed["matching_status"], listed["matching_error"]) == ("done", None)
    assert [(line["match"]["activity_code"], line["match_failed"]) for line in listed["lines"]] == [("A1", False)] * 10


async def test_a_failed_batch_keeps_the_others_and_match_again_redoes_only_its_lines(client, people, project_id, model) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    juan = people["headers"]["juan"]
    codes = dict.fromkeys(TEN_LINES, "A1")
    codes[TEN_LINES[5]] = RuntimeError("DeadlineExceeded: 504 Deadline expired before operation could complete.")
    model.matching.answer = answers_by_text(codes)
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", TEN))["id"]
    assert len(model.matching.calls) == 3  # the batch after the failed one is still sent

    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert listed["matching_status"] == "failed"
    assert listed["matching_error"] == f"{TOO_SLOW} 4 of 10 lines could not be matched; Match again redoes only those."
    assert [line["match_failed"] for line in listed["lines"]] == [False] * 4 + [True] * 4 + [False] * 2
    assert [line["match"] is not None for line in listed["lines"]] == [True] * 4 + [False] * 4 + [True] * 2

    # Match again: only the 4 failed lines are sent (one call), the others keep their proposals.
    model.matching.answer = answers_by_text(dict.fromkeys(TEN_LINES, "B2"))
    assert (await client.post(links_url(project_id, logbook).replace("/links", "/matches"), headers=juan)).status_code == 200
    assert len(model.matching.calls) == 4 and lines_sent(model.matching.calls[-1]) == TEN_LINES[4:8]
    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert (listed["matching_status"], listed["matching_error"]) == ("done", None)
    assert [line["match"]["activity_code"] for line in listed["lines"]] == ["A1"] * 4 + ["B2"] * 4 + ["A1"] * 2
    assert not any(line["match_failed"] for line in listed["lines"])


async def test_after_the_daily_limit_the_remaining_batches_are_not_sent(client, people, project_id, model) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    juan = people["headers"]["juan"]
    model.matching.answer = RuntimeError("429 ResourceExhausted: You exceeded your current quota")
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", TEN))["id"]
    assert len(model.matching.calls) == 1
    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert (listed["matching_status"], listed["matching_error"]) == ("failed", "Today's usage limit has been reached. Try again tomorrow.")
    assert all(line["match_failed"] for line in listed["lines"])


async def test_a_logbook_without_activities_to_match_is_not_sent(client, people, project_id, model) -> None:  # noqa: F811
    verified = await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["A1 digging"])  # no PERT-CPM activities yet
    assert verified["line_matching"] == "not_needed" and model.matching.calls == []


async def test_verified_logbooks_never_matched_are_listed_until_matched_on_request(client, people, project_id, model) -> None:  # noqa: F811
    juan = people["headers"]["juan"]
    # Verified before the schedule existed (nothing to match to), and one without activity lines.
    first = await logbook_with_lines(client, people, project_id, model, "2026-01-07", ["A1 digging"])
    await logbook_with_lines(client, people, project_id, model, "2026-01-08", [])
    await save_activities(client, people, project_id)
    # Verified after: matched on verify. Another one whose matching failed.
    model.matching.answer = proposals(("L1", "A1", 0.9))
    await logbook_with_lines(client, people, project_id, model, "2026-01-09", ["A1 digging"])
    model.matching.answer = RuntimeError("429 ResourceExhausted")
    failed = await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["B2 pouring"])
    calls = len(model.matching.calls)

    listed = (await client.get(progress_url(project_id), headers=juan)).json()["unmatched_logbooks"]
    assert listed == [{"id": first["id"], "log_date": "2026-01-07"}, {"id": failed["id"], "log_date": "2026-01-10"}]
    assert len(model.matching.calls) == calls  # listing never runs the matching
    # The manager sees the list too; the contractor (no logbooks) does not.
    assert len((await client.get(progress_url(project_id), headers=people["headers"]["ana"])).json()["unmatched_logbooks"]) == 2
    assert (await client.get(progress_url(project_id), headers=people["headers"]["pedro"])).json()["unmatched_logbooks"] == []

    # "Match lines" on request removes a logbook from the list.
    model.matching.answer = proposals(("L1", "A1", 0.9))
    assert (await client.post(links_url(project_id, first["id"]).replace("/links", "/matches"), headers=juan)).status_code == 200
    listed = (await client.get(progress_url(project_id), headers=juan)).json()["unmatched_logbooks"]
    assert [item["log_date"] for item in listed] == ["2026-01-10"]


async def test_a_quantity_on_an_approved_line_is_kept_but_earns_no_progress(client, people, setup) -> None:  # noqa: F811
    """A quantity sent with an approval is stored as a site record; the actual comes only from the SWA."""
    project, logbook = setup
    juan = people["headers"]["juan"]
    saved = await link(client, juan, project, logbook, 0, link_type="activity", activity_code="A1", quantity=20)
    assert saved.status_code == 200, saved.text
    line = next(item for item in saved.json()["lines"] if item["line_index"] == 0)
    assert (line["link"]["quantity"], line["link"]["unit"]) == (20, "cu.m.")
    assert [(a["code"], a["unit"], a["quantity"]) for a in saved.json()["activities"]][0] == ("A1", "cu.m.", 50)
    row = next(item for item in (await client.get(progress_url(project, "2026-01-10"), headers=juan)).json()["activities"] if item["code"] == "A1")
    assert (row["actual_percent"], row["work_days"]) == (0, 1)  # a work day, no progress

    # An activity without a PERT-CPM quantity cannot take one.
    refused = await link(client, juan, project, logbook, 0, link_type="activity", activity_code="B2", quantity=3)
    assert refused.status_code == 422 and "has no quantity in the PERT-CPM" in refused.json()["detail"]
    assert (await link(client, juan, project, logbook, 0, link_type="activity", activity_code="A1", quantity=-1)).status_code == 422


async def test_lines_linked_before_with_a_quantity_are_work_days_only(client, people, setup, session_factory) -> None:  # noqa: F811
    """Links saved when the accomplishment was typed in keep their quantity as history; it is not used."""
    project, logbook = setup
    async with session_factory() as session:
        session.add(LogbookLineLink(
            project_id=uuid.UUID(project), logbook_id=uuid.UUID(logbook), category=CIVIL, line_index=0, line_text="A1 excavation of footings",
            link_type="activity", activity_code="A1", log_date=date(2026, 1, 10), quantity=50, unit="cu.m.", entered_by="juan", updated_by="juan",
        ))
        await session.commit()
    body = (await client.get(progress_url(project, "2026-01-10"), headers=people["headers"]["juan"])).json()
    row = next(item for item in body["activities"] if item["code"] == "A1")
    assert (row["actual_percent"], row["work_days"]) == (0, 1)


@pytest.mark.parametrize(
    ("body", "status", "message"),
    [
        ({"link_type": "activity", "activity_code": "Z9"}, 422, '"Z9" is not one of its codes'),
        ({"link_type": "activity"}, 422, "Choose the PERT-CPM activity of this line."),
        ({"link_type": "not_activity"}, 422, "Lines that are not PERT-CPM activities are rejected instead."),
        ({"link_type": "not_activity", "activity_code": "A1"}, 422, "Lines that are not PERT-CPM activities are rejected instead."),
        ({"link_type": "activity", "activity_code": "A1", "percent": 10}, 422, "Extra inputs are not permitted"),
        ({"link_type": "activity", "activity_code": "A1", "line_index": 7}, 404, "not on the verified logbook"),
        ({"link_type": "activity", "activity_code": "A1", "category": "Electrical Works"}, 404, "not on the verified logbook"),
    ],
    ids=["unknown-code", "no-code", "not-an-activity", "not-an-activity-with-code", "percent", "no-such-line", "other-category"],
)
async def test_links_are_checked(client, people, setup, body, status, message) -> None:  # noqa: F811
    project, logbook = setup
    response = await client.put(links_url(project, logbook), headers=people["headers"]["juan"], json={"category": CIVIL, "line_index": 0, **body})
    assert response.status_code == status, response.text
    assert message in str(response.json()["detail"])


async def test_not_an_activity_is_refused_and_nothing_is_saved(client, people, setup, session_factory) -> None:  # noqa: F811
    """New "not a PERT-CPM activity" decisions are refused: such lines are rejected instead."""
    project, logbook = setup
    juan = people["headers"]["juan"]
    refused = await link(client, juan, project, logbook, 1, link_type="not_activity")
    assert refused.status_code == 422
    assert refused.json()["detail"] == "Lines that are not PERT-CPM activities are rejected instead."
    async with session_factory() as session:
        assert (await session.execute(select(LogbookLineLink))).scalars().all() == []
    housekeeping = (await client.get(links_url(project, logbook), headers=juan)).json()["lines"][1]
    assert housekeeping["link"] is None and housekeeping["match"]["decision"] == "pending"


async def test_an_older_not_activity_link_still_loads(client, people, setup, session_factory) -> None:  # noqa: F811
    """Links saved as "not a PERT-CPM activity" before it was removed are kept and still read."""
    project, logbook = setup
    async with session_factory() as session:
        session.add(LogbookLineLink(
            project_id=uuid.UUID(project), logbook_id=uuid.UUID(logbook), category=CIVIL, line_index=1, line_text="Housekeeping",
            link_type="not_activity", activity_code=None, log_date=date(2026, 1, 10), entered_by="juan", updated_by="juan",
        ))
        await session.commit()
    juan = people["headers"]["juan"]
    listed = await client.get(links_url(project, logbook), headers=juan)
    assert listed.status_code == 200 and listed.json()["lines"][1]["link"]["link_type"] == "not_activity"
    assert (await client.get(progress_url(project, "2026-01-10"), headers=juan)).json()["actual_percent"] == 0  # never counted


async def test_a_lowercase_code_is_matched_to_the_activity(client, people, setup) -> None:  # noqa: F811
    project, logbook = setup
    response = await link(client, people["headers"]["juan"], project, logbook, 0, link_type="activity", activity_code=" a1 ")
    assert response.status_code == 200 and response.json()["lines"][0]["link"]["activity_code"] == "A1"


async def test_a_logbook_under_review_cannot_be_linked_or_matched(client, people, project_id, model) -> None:  # noqa: F811
    await save_activities(client, people, project_id)
    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-09", ["A1 digging"], verify=False))["id"]
    juan = people["headers"]["juan"]
    listed = (await client.get(links_url(project_id, logbook), headers=juan)).json()
    assert listed["linkable"] is False and listed["lines"] == []
    refused = await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="A1")
    assert refused.status_code == 409
    assert "Only verified logbooks can be linked" in refused.json()["detail"]
    assert (await client.post(links_url(project_id, logbook).replace("/links", "/matches"), headers=juan)).status_code == 409
    assert model.matching.calls == []


# --- Access -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("username", ["maria", "ana", "pedro"])
async def test_only_site_engineers_approve_match_and_reject(client, people, setup, username) -> None:  # noqa: F811
    project, logbook = setup
    headers = people["headers"][username]
    assert (await link(client, headers, project, logbook, 0, link_type="activity", activity_code="A1")).status_code == 403
    assert (await client.post(links_url(project, logbook).replace("/links", "/matches"), headers=headers)).status_code == 403
    rejected = await client.post(links_url(project, logbook).replace("/links", "/matches/reject"), headers=headers, json={"category": CIVIL, "line_index": 0})
    assert rejected.status_code == 403
    # Everyone who can open the project may view the progress; the links are part of the
    # logbooks, which contractors do not see.
    # The admin manages accounts only and sees no project data at all.
    links = await client.get(links_url(project, logbook), headers=headers)
    assert links.status_code == (200 if username == "ana" else 403)
    progress = await client.get(progress_url(project), headers=headers)
    assert progress.status_code == (403 if username == "maria" else 200)


async def test_non_members_get_the_same_404_as_other_project_routes(client, people, setup) -> None:  # noqa: F811
    project, logbook = setup
    rosa = people["headers"]["rosa"]  # a site engineer, but not a member
    assert (await link(client, rosa, project, logbook, 0, link_type="activity", activity_code="A1")).status_code == 404
    assert (await client.get(links_url(project, logbook), headers=rosa)).status_code == 404
    assert (await client.post(links_url(project, logbook).replace("/links", "/matches"), headers=rosa)).status_code == 404
    response = await client.get(progress_url(project), headers=rosa)
    assert response.status_code == 404 and response.json()["detail"] == "Project not found."
    assert (await client.get(progress_url(project), headers=people["headers"]["nobody"])).status_code == 403
    assert (await client.get(progress_url(project), headers={})).status_code == 401


# --- Progress endpoint ---------------------------------------------------------------------------------


async def test_progress_without_pert_cpm_activities_is_not_available(client, people, project_id) -> None:  # noqa: F811
    body = (await client.get(progress_url(project_id, "2026-02-01"), headers=people["headers"]["juan"])).json()
    assert body["available"] is False and body["activities"] == [] and body["status"] is None
    assert (await client.get(progress_url(project_id, "01/02/2026"), headers=people["headers"]["juan"])).status_code == 422


async def test_progress_for_a_code_removed_from_the_pert_cpm_is_kept_but_not_counted(client, people, setup) -> None:  # noqa: F811
    project, logbook = setup
    juan = people["headers"]["juan"]
    await link(client, juan, project, logbook, 0, link_type="activity", activity_code="B2")
    await save_activities(client, people, project, [ACTIVITIES[0]])  # the contractor drops B2: still allowed
    body = (await client.get(progress_url(project, "2026-01-10"), headers=juan)).json()
    assert body["orphaned"] == [{"code": "B2", "work_days": 1, "last_date": "2026-01-10"}]
    assert body["actual_percent"] == 0
    listed = (await client.get(links_url(project, logbook), headers=juan)).json()
    assert listed["lines"][0]["link"]["activity_missing"] is True


async def test_progress_follows_dates_imported_from_the_bar_chart(client, people, project_id, model) -> None:  # noqa: F811
    ana, juan = people["headers"]["ana"], people["headers"]["juan"]
    uploaded = await upload_pert(client, ana, project_id)
    assert uploaded.status_code == 201, uploaded.text
    # The PERT-CPM workbook with its bars in January to April 2026 (1.1 in January, 1.2 in January-February).
    content = bar_chart_workbook(periods=["January 2026", "February 2026", "March 2026", "April 2026"])
    preview = await client.post(f"/api/v1/projects/{project_id}/activities/import", headers=ana, files={"file": ("pert-cpm.xlsx", content)})
    assert preview.status_code == 200, preview.text
    saved = await client.put(
        f"/api/v1/projects/{project_id}/activities", headers=ana, data={"import_hash": preview.json()["import_hash"]}, files={"file": ("pert-cpm.xlsx", content)}
    )
    assert saved.status_code == 200 and saved.json()["source"] == "import_bars"

    logbook = (await logbook_with_lines(client, people, project_id, model, "2026-01-10", ["1.1 Mobilization of equipment"]))["id"]
    assert (await link(client, juan, project_id, logbook, 0, link_type="activity", activity_code="1.1")).status_code == 200
    body = (await client.get(progress_url(project_id, "2026-01-16"), headers=juan)).json()
    # Weighted by amount (total 1,000,800). On 01-16, 1.1 (bar 01-01..01-31) is planned 16/31 and 1.2
    # (bar 01-01..02-28) 16/59: (50,000 x 51.61% + 100,000 x 27.12%) / 1,000,800 = 5.29%.
    # Actual: no SWA yet, so 0 (the approved line is a work day only).
    assert (body["weighting"], body["planned_percent"], body["actual_percent"]) == ("amount", 5.29, 0)
    row = next(item for item in body["activities"] if item["code"] == "1.1")
    assert (row["planned_start"], row["planned_finish"], row["is_critical"]) == ("2026-01-01", "2026-01-31", False)
    assert body["status"] is not None  # the status (and its contractor notice) works on imported dates
