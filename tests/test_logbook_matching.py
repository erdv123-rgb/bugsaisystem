"""Matching verified logbook lines to PERT-CPM activities (services/logbook_matching.py). Gemini
is a fake: these tests check what is sent, and that its answer is only kept as far as it fits the
schedule and the lines."""

import logging
from datetime import datetime, timedelta, timezone

import pytest
from google.api_core.exceptions import DeadlineExceeded
from langchain_google_genai import ChatGoogleGenerativeAI

from conftest import gemini_reply, real_model_replying
from rag_backend.services.llm_service import GeminiCallError, single_attempt_chat_model
from rag_backend.services.logbook_matching import (
    BATCH_SIZE,
    FAILURE_MESSAGES,
    MATCH_THRESHOLD,
    NEEDS_REVIEW,
    PROPOSED,
    SHORTLIST_SIZE,
    UNMATCHED,
    ActivityInput,
    LlmLineMatch,
    LlmLineMatches,
    LogbookLineInput,
    LogbookLineMatcher,
    LogbookMatchingUnavailableError,
    batches,
    build_request,
    failure_kind,
    match_category,
    matching_is_stale,
    shortlist,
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


@pytest.mark.parametrize(
    ("failure", "kind"),
    [
        (RuntimeError("429 ResourceExhausted"), "quota"),
        (RuntimeError("You exceeded your current quota, please check your plan"), "quota"),
        (GeminiCallError(DeadlineExceeded("Deadline expired before operation could complete.")), "timeout"),
        (RuntimeError("504 Deadline expired before operation could complete."), "timeout"),
        (ConnectionError("connection reset"), "unavailable"),
        ("not the schema", "invalid"),
    ],
)
async def test_a_failure_keeps_its_reason_and_a_plain_language_message(failure, kind) -> None:
    with pytest.raises(LogbookMatchingUnavailableError) as raised:
        await run(failure)
    assert raised.value.kind == kind and raised.value.message == FAILURE_MESSAGES[kind]
    assert FAILURE_MESSAGES["quota"] == "Today's usage limit has been reached. Try again tomorrow."
    assert FAILURE_MESSAGES["timeout"] == "The service was too slow. Try again."  # Gemini's 504 and our own timeout
    if isinstance(failure, Exception):
        assert str(failure) in str(raised.value)  # the technical reason, for the log


async def test_a_model_too_slow_is_a_timeout_and_the_default_limit_is_120_seconds() -> None:
    assert LogbookLineMatcher(FakeModel(answer()), model_name="fake-gemini").timeout_seconds == 120
    slow = LogbookLineMatcher(FakeModel(answer(), delay=0.5), model_name="fake-gemini", timeout_seconds=0.05)
    with pytest.raises(LogbookMatchingUnavailableError) as raised:
        await slow.match(LINES, ACTIVITIES)
    assert raised.value.kind == "timeout" and failure_kind(TimeoutError()) == "timeout"


def test_a_running_matching_is_stale_after_five_minutes() -> None:
    now = datetime(2026, 10, 26, 8, 0, tzinfo=timezone.utc)
    assert not matching_is_stale(now - timedelta(minutes=4, seconds=59), now)
    assert matching_is_stale(now - timedelta(minutes=5), now)
    assert matching_is_stale((now - timedelta(minutes=6)).replace(tzinfo=None), now)  # SQLite: naive UTC
    assert matching_is_stale(None, now)


# 85 activities like the real project's: the right one is deep in the list among similar words.
DECOYS = [
    ActivityInput(f"D{index}", description, group)
    for index, (description, group) in enumerate(
        [(f"{work} {place}", group) for work, group in [
            ("Excavation for", "EARTHWORKS"), ("Formworks of", "CONCRETE"), ("Rebar works of", "CONCRETE"),
            ("Masonry of", "MASONRY"), ("Plastering of", "FINISHES"), ("Painting of", "FINISHES"), ("Waterproofing of", "FINISHES"),
        ] for place in ["wall footing", "column C1", "beam B2", "slab S1", "stairs", "roof deck", "septic tank", "parapet",
                        "ramp", "canopy", "gutter", "lintel"]][:84]
    )
]
RIGHT = ActivityInput("900(1)d", "Pouring of footing concrete", "CONCRETE")
SCHEDULE = DECOYS[:70] + [RIGHT] + DECOYS[70:]


def test_the_shortlist_keeps_the_right_activity_among_85() -> None:
    assert len(SCHEDULE) == 85
    for text in ["Pouring of footing F-1 to F-4", "Concrete pouring at footings", "900(1)d footing"]:
        items = shortlist(text, SCHEDULE)
        assert len(items) == SHORTLIST_SIZE == 10 and items[0] == RIGHT, text
    # A smaller schedule is sent whole, in its own order when nothing is shared.
    assert shortlist("Housekeeping", ACTIVITIES) == ACTIVITIES


def test_the_request_lists_only_the_shortlisted_activities() -> None:
    lines = [LogbookLineInput(CIVIL, 0, "Pouring of footing F-1 to F-4"), LogbookLineInput(CIVIL, 1, "Housekeeping")]
    request = build_request(lines, SCHEDULE)
    listed = [row for row in request.split("\n\n")[0].splitlines()[1:]]
    assert "900(1)d | CONCRETE | Pouring of footing concrete" in listed
    assert len(listed) < len(SCHEDULE) and len(listed) <= 2 * SHORTLIST_SIZE
    assert "L1 [Civil/ Structural Works] Pouring of footing F-1 to F-4\n  likely activities: 900(1)d, " in request
    assert request.count("likely activities:") == 2


async def test_a_code_outside_the_lines_shortlist_is_still_a_proposal() -> None:
    """Any code of the schedule is kept as a proposal (the site engineer approves it)."""
    lines = [LogbookLineInput(CIVIL, 0, "Pouring of footing F-1 to F-4")]
    far = SCHEDULE[-1]
    assert far not in shortlist(lines[0].text, SCHEDULE)
    _, matches, notes = await run(answer(m("L1", far.code, 0.8)), lines=lines, activities=SCHEDULE)
    assert (matches[0].activity_code, matches[0].match_category, notes) == (far.code, PROPOSED, [])


def test_lines_are_split_into_batches_of_at_most_four() -> None:
    lines = [LogbookLineInput(CIVIL, index, f"line {index}") for index in range(10)]
    assert BATCH_SIZE == 4
    assert [[line.line_index for line in batch] for batch in batches(lines)] == [[0, 1, 2, 3], [4, 5, 6, 7], [8, 9]]
    assert batches([]) == []


async def test_the_call_is_sent_without_thinking_and_logs_its_size_and_duration(caplog) -> None:
    caplog.set_level(logging.INFO, logger="rag_backend.services.logbook_matching")
    fake = FakeModel(answer(m("L1", "803"), m("L2"), m("L3"), m("L4")))
    await LogbookLineMatcher(fake, model_name="fake-gemini").match(LINES, ACTIVITIES, label="of logbook X, batch 1/1")
    assert fake.options == [{"generation_config": {"thinking_config": {"thinking_budget": 0}}}]
    size = sum(len(message.content) for message in fake.calls[0])
    (record,) = [r for r in caplog.records if "Gemini line matching" in r.getMessage()]
    assert record.getMessage().startswith(f"Gemini line matching of logbook X, batch 1/1: 4 lines, prompt {size} characters, ")
    assert record.getMessage().endswith(" s, answered")
    # The model's default when no budget is configured.
    fake = FakeModel(answer())
    await LogbookLineMatcher(fake, model_name="fake-gemini", thinking_budget=None).match(LINES[:1], ACTIVITIES)
    assert fake.options == [{}]


async def test_the_matching_forces_the_schema_call_and_a_text_reply_is_invalid(caplog) -> None:
    """The real request (no network) for a gemini-3.x name: LlmLineMatches is the one function the
    model must call; a plain-text reply is logged and fails the batch as invalid, without a re-ask."""
    fake = FakeModel(answer(m("L1", "803")))
    await LogbookLineMatcher(fake, model_name="fake-gemini").match(LINES[:1], ACTIVITIES)
    assert fake.tool_choices == ["LlmLineMatches"]

    args = answer(m("L1", "803")).model_dump()
    llm, client = real_model_replying(gemini_reply(call={"name": "LlmLineMatches", "args": args}))
    matches, _ = await LogbookLineMatcher(llm, model_name="gemini-3.5-flash").match(LINES[:1], ACTIVITIES, label="of logbook X")
    assert matches[0].activity_code == "803"
    (request,) = client.requests
    config = request.tool_config.function_calling_config
    assert (config.mode.name, list(config.allowed_function_names)) == ("ANY", ["LlmLineMatches"])
    assert request.generation_config.thinking_config.thinking_budget == 0

    llm, client = real_model_replying(gemini_reply(text="Line L1 is excavation.", finish="STOP"))
    with pytest.raises(LogbookMatchingUnavailableError) as raised:
        await LogbookLineMatcher(llm, model_name="gemini-3.5-flash").match(LINES[:1], ACTIVITIES, label="of logbook X")
    assert raised.value.kind == "invalid" and len(client.requests) == 1
    assert any("Gemini line matching of logbook X: no answer in the schema LlmLineMatches" in r.getMessage() for r in caplog.records)


class FakeGeminiClient:
    """Stands in for Google's generative service client: records each request, then fails."""

    def __init__(self, error: Exception) -> None:
        self.error, self.requests, self.options = error, [], []

    def generate_content(self, request=None, **options):
        self.requests.append(request)
        self.options.append(options)
        raise self.error


async def test_the_matching_model_makes_one_attempt_without_thinking_and_a_504_reads_too_slow() -> None:
    """The real LangChain model (no network): its built-in retry would call twice on a 504."""
    llm = single_attempt_chat_model(model="gemini-test", api_key="fake-key", timeout_seconds=115)
    fake = FakeGeminiClient(DeadlineExceeded("Deadline expired before operation could complete."))
    llm.client._client = fake
    with pytest.raises(LogbookMatchingUnavailableError) as raised:
        await LogbookLineMatcher(llm, model_name="gemini-test").match(LINES[:2], ACTIVITIES)
    assert len(fake.requests) == 1
    assert (fake.options[0]["retry"], fake.options[0]["timeout"]) == (None, 115)  # Google's retry off, its deadline 115 s
    thinking = fake.requests[0].generation_config.thinking_config
    assert "thinking_budget" in thinking and thinking.thinking_budget == 0
    assert (raised.value.kind, raised.value.message) == ("timeout", "The service was too slow. Try again.")
    assert "DeadlineExceeded" in str(raised.value)  # the technical reason, for the log


def test_without_the_single_attempt_client_langchain_retries_a_504() -> None:
    """Why the matching has its own client: langchain-google-genai 2.1.2 ignores max_retries."""
    llm = ChatGoogleGenerativeAI(model="gemini-test", google_api_key="fake-key", max_retries=0)
    fake = FakeGeminiClient(DeadlineExceeded("Deadline expired before operation could complete."))
    llm.client = fake
    with pytest.raises(DeadlineExceeded):
        llm.invoke("hello")
    assert len(fake.requests) == 2
