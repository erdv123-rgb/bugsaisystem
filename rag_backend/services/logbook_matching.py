"""Matching the activity lines of a VERIFIED Daily Logbook to the project's PERT-CPM activities.

Gemini (one forced schema call, like logbook_extraction.py) receives the logbook's verified
activity lines and the baseline activities (code, work group, description) as text, and answers
for each line: the activity code or none, a confidence from 0 to 1, a one-sentence reason, and a
status hint (started / ongoing / completed) only when the line's text says so. To keep each
call small and fast, the lines are sent in batches of BATCH_SIZE (one call each, without
thinking and without retries), each line with a shortlist of its most likely activities
(shortlist(): shared words), and only the activities of those shortlists are listed.

The answer is only a proposal and is never trusted as is: validate_matches() keeps only the
schedule's own codes, one answer per line, confidences from 0 to 1 and hints whose word is in
the line's text; a line without a usable answer stays unmatched. Nothing counts toward progress
until the site engineer approves the match (services/progress.py counts approved matches only).

match_category() is the one place where the confidence is compared with MATCH_THRESHOLD.
"""

import asyncio
import logging
import math
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field, ValidationError

from rag_backend.services.llm_service import SchemaAnswerError, call_with_fallbacks
from rag_backend.services.logbook_extraction import clean_text, load_glossary
from rag_backend.services.roles import LINE_MATCH_HINTS

logger = logging.getLogger(__name__)

# At or above: proposed as the line's match; below: "needs review". The confidence is the model's
# self-rated confidence, not a measured accuracy.
MATCH_THRESHOLD = 0.75
PROPOSED = "proposed"
NEEDS_REVIEW = "needs_review"
UNMATCHED = "unmatched"

MAX_REASON = 300

# Each line is sent with this many likely activities (all of them when the schedule is smaller).
SHORTLIST_SIZE = 10
# At most this many lines per Gemini call; the batches run one after another.
BATCH_SIZE = 4
# We wait this long for one call. Google's deadline for the request is a little shorter, so the
# call (in its thread, which cannot be cancelled) really ends before we give up on it.
MATCHING_TIMEOUT_SECONDS = 120.0
REQUEST_DEADLINE_SECONDS = MATCHING_TIMEOUT_SECONDS - 5.0
# The matching runs in the background; one with no finished batch for this long was cut off (for
# example the backend restarted) and counts as failed, so it can be started again.
MATCHING_STALE_AFTER = timedelta(minutes=5)
MATCHING_STOPPED = "The matching stopped before it finished (the server may have restarted). Try again."

# Why a matching failed (logged in full) and what the site engineer reads (matching_error).
QUOTA, TIMEOUT, INVALID, UNAVAILABLE = "quota", "timeout", "invalid", "unavailable"
FAILURE_MESSAGES = {
    QUOTA: "Today's usage limit has been reached. Try again tomorrow.",
    TIMEOUT: "The service was too slow. Try again.",
    INVALID: "The service gave an answer that could not be read. Try again.",
    UNAVAILABLE: "The matching service is unavailable right now. Try again later, or choose each line's activity yourself.",
}
_QUOTA_WORDS = re.compile(r"\b429\b|resource.?exhausted|quota|rate.?limit", re.IGNORECASE)
# Gemini's own deadline (504 DeadlineExceeded) is shown like our timeout.
_DEADLINE_WORDS = re.compile(r"\b504\b|deadline.?exceeded|deadline expired", re.IGNORECASE)

# A status hint is kept only when the line's own text says so (one of these words is in it).
_HINT_WORDS = {
    "completed": re.compile(r"\b(complet\w*|finish\w*|done|accomplished|turn\s?-?over)\b", re.IGNORECASE),
    "started": re.compile(r"\b(start\w*|commenc\w*|began|begin\w*|mobiliz\w*)\b", re.IGNORECASE),
    "ongoing": re.compile(r"\b(on-?going|continu\w*|cont'?d|in progress)\b", re.IGNORECASE),
}


class LlmLineMatch(BaseModel):
    line_id: str = Field(description="The line's id exactly as given, for example 'L3'.")
    activity_code: str = Field(default="", description="The code of the ONE listed activity this line is work on; empty when none fits.")
    confidence: float = Field(description="0 to 1: how sure you are that the line is work on that activity.")
    reason: str = Field(description="One sentence: which words of the line match the activity (or why none fits).")
    status_hint: str = Field(
        default="",
        description="Only when the line's text says it: 'started', 'ongoing' or 'completed'. Empty otherwise.",
    )


class LlmLineMatches(BaseModel):
    matches: list[LlmLineMatch] = Field(default_factory=list, description="One answer per line, in the order given.")


@dataclass(frozen=True)
class LogbookLineInput:
    category: str
    line_index: int
    text: str


@dataclass(frozen=True)
class ActivityInput:
    code: str
    description: str
    work_group: str | None = None


@dataclass(frozen=True)
class LineMatch:
    category: str
    line_index: int
    text: str
    activity_code: str | None
    confidence: float
    reason: str
    status_hint: str | None

    @property
    def match_category(self) -> str:
        return match_category(self.activity_code, self.confidence)


def states_hint(hint: str, text: str) -> bool:
    """The line's own text says it ("completed" needs a word such as completed, finished, done)."""
    words = _HINT_WORDS.get(hint)
    return words is not None and words.search(text) is not None


def match_category(activity_code: str | None, confidence: float) -> str:
    """"proposed" (confident enough to pre-select), "needs_review" or "unmatched" (no activity)."""
    if not activity_code:
        return UNMATCHED
    return PROPOSED if confidence >= MATCH_THRESHOLD else NEEDS_REVIEW


def failure_kind(error: BaseException) -> str:
    """quota (429, resource exhausted), timeout (ours, or Gemini's 504 deadline), invalid (not the
    schema) or unavailable."""
    if isinstance(error, (TimeoutError, asyncio.TimeoutError)):
        return TIMEOUT
    text = f"{type(error).__name__} {error}"
    if _QUOTA_WORDS.search(text):
        return QUOTA
    if _DEADLINE_WORDS.search(text):
        return TIMEOUT
    if isinstance(error, (ValidationError, SchemaAnswerError)) or "OutputParser" in type(error).__name__:
        return INVALID
    return UNAVAILABLE


class LogbookMatchingUnavailableError(RuntimeError):
    """The model could not be reached or returned an unusable answer. str() is the technical
    reason (logged); message is the plain-language one shown to the site engineer."""

    def __init__(self, detail: str, kind: str = UNAVAILABLE) -> None:
        super().__init__(detail)
        self.kind = kind

    @property
    def message(self) -> str:
        return FAILURE_MESSAGES[self.kind]


def matching_is_stale(last_seen: datetime | None, now: datetime) -> bool:
    """A matching whose last sign of life (its start or last finished batch) is this old is no
    longer running (SQLite returns naive UTC times)."""
    if last_seen is None:
        return True
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    return now - last_seen >= MATCHING_STALE_AFTER


def batches(lines: list["LogbookLineInput"], size: int = BATCH_SIZE) -> list[list["LogbookLineInput"]]:
    """The lines in order, at most `size` per Gemini call."""
    return [lines[start:start + size] for start in range(0, len(lines), size)]


_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = {"of", "the", "and", "for", "to", "in", "on", "at", "with", "an", "by", "from", "per", "work", "works"}


def _words(text: str) -> set[str]:
    """The text's words, compared by their first 5 letters ("pouring" and "pour", "excavation"
    and "excavate" share a word)."""
    return {word[:5] for word in _WORD.findall(text.lower()) if len(word) > 1 and word not in _STOPWORDS}


def _names_code(text: str, code: str) -> bool:
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(code)}(?![A-Za-z0-9])", text, re.IGNORECASE) is not None


def shortlist(text: str, activities: list[ActivityInput], limit: int = SHORTLIST_SIZE) -> list[ActivityInput]:
    """The `limit` activities most likely meant by the line, most likely first: the most words
    shared with the activity's description and work group, and the line naming its code. Ties
    keep the schedule's order."""
    words = _words(text)

    def score(activity: ActivityInput) -> int:
        shared = len(words & _words(f"{activity.description} {activity.work_group or ''}"))
        return shared + (10 if _names_code(text, activity.code) else 0)

    return sorted(activities, key=score, reverse=True)[:limit]


def _bullets(values) -> str:
    return "\n".join(f"- {value}" for value in values)


def build_system_prompt(glossary: list[tuple[str, str]]) -> str:
    terms = _bullets(f"{term}: {meaning}" for term, meaning in glossary) if glossary else "(no glossary available)"
    return (
        "You match the handwritten activity lines of ONE verified Daily Construction Logbook to the activities of the "
        "project's PERT-CPM schedule. For each line, choose at most ONE activity from the list given, by its code, "
        "when the line describes work on that activity. Each line is followed by the codes of its most likely "
        "activities (found by shared words): prefer one of those, but any listed activity may be chosen when it fits "
        "better. Use only the listed codes; never invent, change or combine "
        "codes. When no listed activity clearly fits (for example housekeeping, safety meetings, deliveries or work "
        "not in the schedule), leave activity_code empty.\n"
        "confidence (0 to 1): high only when the line clearly names the activity (its code, or the same work in its "
        "description, allowing for abbreviations and spelling); lower when several activities could fit or the line "
        "is vague. reason: one sentence naming the words of the line that match the activity, or why none fits.\n"
        "status_hint: only when the line's own words say so: 'completed' (e.g. completed, finished, done), "
        "'started' (e.g. started, commenced) or 'ongoing' (e.g. ongoing, continuation). Otherwise leave it empty; "
        "never infer a status from dates, quantities or the schedule.\n"
        "Answer every line once, with its line_id exactly as given.\n\n"
        "Construction abbreviations used on these sites (term: meaning):\n"
        f"{terms}"
    )


SYSTEM_PROMPT = build_system_prompt(load_glossary())


def build_request(lines: list[LogbookLineInput], activities: list[ActivityInput]) -> str:
    """Only the activities shortlisted for some line are listed (once each, in schedule order);
    each line names the codes of its own shortlist."""
    shortlists = [shortlist(line.text, activities) for line in lines]
    listed = {activity.code for items in shortlists for activity in items}
    schedule = "\n".join(
        f"{activity.code} | {activity.work_group or '-'} | {activity.description}" for activity in activities if activity.code in listed
    )
    written = "\n".join(
        f"L{index} [{line.category}] {line.text}\n  likely activities: {', '.join(activity.code for activity in items)}"
        for index, (line, items) in enumerate(zip(lines, shortlists), start=1)
    )
    return (
        f"PERT-CPM activities (code | work group | description):\n{schedule}\n\n"
        f"Logbook activity lines (each with the codes of its likely activities):\n{written}"
    )


def _confidence(value: object) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(number) or math.isinf(number):
        return 0.0
    return round(min(max(number, 0.0), 1.0), 3)


def validate_matches(
    answer: LlmLineMatches, lines: list[LogbookLineInput], activities: list[ActivityInput]
) -> tuple[list[LineMatch], list[str]]:
    """One LineMatch per line (in the lines' order), and a note for every answer dropped or changed."""
    codes = {activity.code: activity.code for activity in activities}
    folded = {activity.code.strip().lower(): activity.code for activity in activities}
    by_id = {f"L{index}": line for index, line in enumerate(lines, start=1)}
    answered: dict[str, LineMatch] = {}
    notes: list[str] = []
    for item in answer.matches:
        line_id = clean_text(item.line_id, 20).upper()
        line = by_id.get(line_id)
        if line is None:
            notes.append(f"An answer for '{line_id}', which is not one of the lines, was dropped.")
            continue
        if line_id in answered:
            notes.append(f"{line_id} was answered more than once; the first answer is kept.")
            continue
        written = clean_text(item.activity_code, 40)
        code = codes.get(written) or folded.get(written.lower()) if written else None
        confidence = _confidence(item.confidence)
        reason = clean_text(item.reason, MAX_REASON) or "No reason given."
        if written and code is None:
            notes.append(f'{line_id}: "{written}" is not a code of this schedule; the line is left unmatched.')
            reason = f'The model proposed "{written}", which is not an activity code of this schedule.'[:MAX_REASON]
            confidence = 0.0
        hint = clean_text(item.status_hint, 20).lower() or None
        if hint is not None and (code is None or hint not in LINE_MATCH_HINTS or not states_hint(hint, line.text)):
            if code is not None:
                notes.append(f"{line_id}: the status hint '{hint}' is not stated in the line; dropped.")
            hint = None
        answered[line_id] = LineMatch(line.category, line.line_index, line.text, code, confidence, reason, hint)

    matches = []
    for line_id, line in by_id.items():
        if line_id not in answered:
            notes.append(f"{line_id}: the model gave no answer; the line is left unmatched.")
        matches.append(answered.get(line_id) or LineMatch(line.category, line.line_index, line.text, None, 0.0, "The model gave no answer for this line.", None))
    return matches, notes


class LogbookLineMatcher:
    """Matches activity lines of a verified logbook to the PERT-CPM with Gemini: one structured
    output call per match() (one batch of lines; the caller splits them with batches()), whose
    schema is the one function the model must call (llm_service.call_with_schema). In
    production the model is single_attempt_chat_model() (no retries); thinking_budget is sent
    for this call only (None: the model's default)."""

    def __init__(
        self, llm, *, model_name: str, timeout_seconds: float = MATCHING_TIMEOUT_SECONDS, thinking_budget: int | None = 0,
        fallbacks: list[tuple[str, object]] | None = None,
    ) -> None:
        self.llm = llm
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds
        self.thinking_budget = thinking_budget
        # (model name, client) pairs tried one after another when a model is busy, out of quota or slow.
        self.fallbacks = list(fallbacks or [])

    async def match(
        self, lines: list[LogbookLineInput], activities: list[ActivityInput], *, label: str = ""
    ) -> tuple[list[LineMatch], list[str]]:
        if not lines or not activities:
            return [LineMatch(line.category, line.line_index, line.text, None, 0.0, "There is no PERT-CPM activity to match.", None) for line in lines], []
        messages = [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=build_request(lines, activities))]
        options = {} if self.thinking_budget is None else {"generation_config": {"thinking_config": {"thinking_budget": self.thinking_budget}}}
        prompt_size = sum(len(message.content) for message in messages)
        started = time.monotonic()
        try:
            answer, _model = await call_with_fallbacks(
                [(self.model_name, self.llm), *self.fallbacks], LlmLineMatches, messages, options=options,
                timeout_seconds=self.timeout_seconds, label=f"line matching {label}".rstrip(),
                switch=lambda error: failure_kind(error) in (QUOTA, TIMEOUT, UNAVAILABLE),
            )
        except Exception as error:  # network, quota, timeout or an answer that is not the schema
            detail = f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
            kind = failure_kind(error)
            logger.info(
                "Gemini line matching %s: %d lines, prompt %d characters, %.1f s, failed (%s)",
                label, len(lines), prompt_size, time.monotonic() - started, kind,
            )
            raise LogbookMatchingUnavailableError(detail, kind) from error
        logger.info(
            "Gemini line matching %s: %d lines, prompt %d characters, %.1f s, answered",
            label, len(lines), prompt_size, time.monotonic() - started,
        )
        return validate_matches(answer, lines, activities)
