"""Matching verified logbook lines to PERT-CPM activities (services/logbook_matching.py). Gemini
is a fake: these tests check what is sent, and that its answer is only kept as far as it fits the
schedule and the lines."""

import pytest

from rag_backend.services.logbook_matching import (
    MATCH_THRESHOLD,
    NEEDS_REVIEW,
    PROPOSED,
    UNMATCHED,
    ActivityInput,
    LlmLineMatch,
    LlmLineMatches,
    LogbookLineInput,
    LogbookLineMatcher,
    LogbookMatchingUnavailableError,
    match_category,
)

from test_daily_logbooks import FakeModel

CIVIL = "Civil/ Structural Works"
ACTIVITIES = [
    ActivityInput("803", "Structure Excavation", "PART II. CIVIL"),
    ActivityInput("900(1)d", "Structural Concrete, Class A, 28 days", "PART II. CIVIL"),
    ActivityInput("1027", "Cement Plaster Finish", None),
]
LINES = [
    LogbookLineInput(CIVIL, 0, "Excavation for footing F1-F4"),
    LogbookLineInput(CIVIL, 1, "Concrete pouring at column C2"),
    LogbookLineInput(CIVIL, 2, "Housekeeping"),
    LogbookLineInput("Architectural Works", 0, "Plastering of 2nd flr walls completed"),
]


def answer(*items: LlmLineMatch) -> LlmLineMatches:
    return LlmLineMatches(matches=list(items))


def m(line_id: str, code: str = "", confidence: float = 0.9, reason: str = "Same work.", hint: str = "") -> LlmLineMatch:
    return LlmLineMatch(line_id=line_id, activity_code=code, confidence=confidence, reason=reason, status_hint=hint)


async def run(model_answer, lines=LINES, activities=ACTIVITIES):
    fake = FakeModel(model_answer)
    matches, notes = await LogbookLineMatcher(fake, model_name="fake-gemini").match(lines, activities)
    return fake, matches, notes


def test_the_threshold_is_075_and_decides_proposed_or_needs_review() -> None:
    assert MATCH_THRESHOLD == 0.75
    assert match_category("803", 0.75) == PROPOSED
    assert match_category("803", 0.749) == NEEDS_REVIEW
    assert match_category(None, 0.99) == UNMATCHED
    assert match_category("", 0.99) == UNMATCHED


async def test_confident_low_confidence_no_match_and_a_completion_hint() -> None:
    fake, matches, notes = await run(answer(
        m("L1", "803", 0.92, "'Excavation for footing' is structure excavation."),
        m("L2", "900(1)d", 0.6, "Concrete pouring, but the class is not written."),
        m("L3", "", 0.95, "Housekeeping is not a PERT-CPM activity."),
        m("L4", "1027", 0.88, "Plastering is cement plaster finish.", "completed"),
    ))
    assert notes == []
    assert [(x.category, x.line_index, x.activity_code, x.confidence, x.status_hint, x.match_category) for x in matches] == [
        (CIVIL, 0, "803", 0.92, None, PROPOSED),
        (CIVIL, 1, "900(1)d", 0.6, None, NEEDS_REVIEW),
        (CIVIL, 2, None, 0.95, None, UNMATCHED),
        ("Architectural Works", 0, "1027", 0.88, "completed", PROPOSED),
    ]
    assert matches[0].reason == "'Excavation for footing' is structure excavation."

    # One text-only call: the schedule and the lines, nothing else.
    (messages,) = fake.calls
    assert fake.schemas == [LlmLineMatches]
    system, request = messages[0].content, messages[1].content
    assert "Use only the listed codes; never invent" in system and "never infer a status" in system
    assert "RSB: Reinforcing Steel Bar" in system  # the construction glossary
    assert "900(1)d | PART II. CIVIL | Structural Concrete, Class A, 28 days" in request
    assert "1027 | - | Cement Plaster Finish" in request
    assert "L4 [Architectural Works] Plastering of 2nd flr walls completed" in request


async def test_codes_not_in_the_schedule_are_never_kept() -> None:
    _, matches, notes = await run(answer(m("L1", "804", 0.99), m("L2", " 900(1)D ", 0.8), m("L3"), m("L4")))
    assert (matches[0].activity_code, matches[0].confidence, matches[0].match_category) == (None, 0.0, UNMATCHED)
    assert matches[0].reason == 'The model proposed "804", which is not an activity code of this schedule.'
    assert matches[1].activity_code == "900(1)d"  # the same code with other spacing or case
    assert notes == ['L1: "804" is not a code of this schedule; the line is left unmatched.']


async def test_a_status_hint_is_kept_only_when_the_line_says_it() -> None:
    _, matches, notes = await run(answer(
        m("L1", "803", 0.9, hint="completed"),  # "Excavation for footing F1-F4" does not say so
        m("L2", "900(1)d", 0.9, hint="finished"),  # not one of the hints
        m("L3", "", 0.9, hint="completed"),  # no activity: no hint
        m("L4", "1027", 0.9, hint="Completed"),
    ))
    assert [x.status_hint for x in matches] == [None, None, None, "completed"]
    assert notes == [
        "L1: the status hint 'completed' is not stated in the line; dropped.",
        "L2: the status hint 'finished' is not stated in the line; dropped.",
    ]


async def test_missing_extra_and_repeated_answers() -> None:
    _, matches, notes = await run(answer(m("L1", "803", 1.7), m("l1", "1027"), m("L9", "803"), m("L2", "900(1)d", float("nan"), "")))
    assert [(x.activity_code, x.confidence) for x in matches] == [("803", 1.0), ("900(1)d", 0.0), (None, 0.0), (None, 0.0)]
    assert matches[1].reason == "No reason given."
    assert matches[2].reason == "The model gave no answer for this line."
    assert notes == [
        "L1 was answered more than once; the first answer is kept.",
        "An answer for 'L9', which is not one of the lines, was dropped.",
        "L3: the model gave no answer; the line is left unmatched.",
        "L4: the model gave no answer; the line is left unmatched.",
    ]


async def test_nothing_is_sent_without_lines_or_activities() -> None:
    fake, matches, _ = await run(answer(), activities=[])
    assert fake.calls == []
    assert {x.match_category for x in matches} == {UNMATCHED} and len(matches) == 4
    fake, matches, _ = await run(answer(), lines=[])
    assert fake.calls == [] and matches == []


@pytest.mark.parametrize("failure", [RuntimeError("429 ResourceExhausted"), "not the schema"])
async def test_a_model_failure_is_reported_as_unavailable(failure) -> None:
    with pytest.raises(LogbookMatchingUnavailableError):
        await run(failure)
