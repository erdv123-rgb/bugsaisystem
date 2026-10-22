"""Matching the activity lines of a VERIFIED Daily Logbook to the project's PERT-CPM activities.

Gemini (LangChain structured output, like logbook_extraction.py) receives the logbook's verified
activity lines and the baseline activities (code, work group, description) as text, and answers
for each line: the activity code or none, a confidence from 0 to 1, a one-sentence reason, and a
status hint (started / ongoing / completed) only when the line's text says so.

The answer is only a proposal and is never trusted as is: validate_matches() keeps only the
schedule's own codes, one answer per line, confidences from 0 to 1 and hints whose word is in
the line's text; a line without a usable answer stays unmatched. Nothing counts toward progress
until the site engineer approves the match (services/progress.py counts approved matches only).

match_category() is the one place where the confidence is compared with MATCH_THRESHOLD.
"""

import asyncio
import math
import re
from dataclasses import dataclass

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from rag_backend.services.logbook_extraction import clean_text, load_glossary
from rag_backend.services.roles import LINE_MATCH_HINTS

# At or above: proposed as the line's match; below: "needs review". The confidence is the model's
# self-rated confidence, not a measured accuracy.
MATCH_THRESHOLD = 0.75
PROPOSED = "proposed"
NEEDS_REVIEW = "needs_review"
UNMATCHED = "unmatched"

MAX_REASON = 300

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


class LogbookMatchingUnavailableError(RuntimeError):
    """The model could not be reached or returned an unusable answer."""


def _bullets(values) -> str:
    return "\n".join(f"- {value}" for value in values)


def build_system_prompt(glossary: list[tuple[str, str]]) -> str:
    terms = _bullets(f"{term}: {meaning}" for term, meaning in glossary) if glossary else "(no glossary available)"
    return (
        "You match the handwritten activity lines of ONE verified Daily Construction Logbook to the activities of the "
        "project's PERT-CPM schedule. For each line, choose at most ONE activity from the list given, by its code, "
        "when the line describes work on that activity. Use only the listed codes; never invent, change or combine "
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
    schedule = "\n".join(
        f"{activity.code} | {activity.work_group or '-'} | {activity.description}" for activity in activities
    )
    written = "\n".join(f"L{index} [{line.category}] {line.text}" for index, line in enumerate(lines, start=1))
    return f"PERT-CPM activities (code | work group | description):\n{schedule}\n\nLogbook activity lines:\n{written}"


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
    """Matches a verified logbook's activity lines to the PERT-CPM with Gemini (one structured output call)."""

    def __init__(self, llm, *, model_name: str, timeout_seconds: float = 90.0) -> None:
        self.llm = llm
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds

    async def match(self, lines: list[LogbookLineInput], activities: list[ActivityInput]) -> tuple[list[LineMatch], list[str]]:
        if not lines or not activities:
            return [LineMatch(line.category, line.line_index, line.text, None, 0.0, "There is no PERT-CPM activity to match.", None) for line in lines], []
        messages = [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=build_request(lines, activities))]
        try:
            structured = self.llm.with_structured_output(LlmLineMatches)
            answer = await asyncio.wait_for(asyncio.to_thread(structured.invoke, messages), self.timeout_seconds)
            if isinstance(answer, dict):
                answer = LlmLineMatches.model_validate(answer)
        except Exception as error:  # network, quota, timeout or an answer that is not the schema
            raise LogbookMatchingUnavailableError(str(error) or type(error).__name__) from error
        if not isinstance(answer, LlmLineMatches):
            raise LogbookMatchingUnavailableError("The model returned an unexpected answer.")
        return validate_matches(answer, lines, activities)
