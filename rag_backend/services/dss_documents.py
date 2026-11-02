"""DSS documents (Stage 4): the Daily Memo (nine types) and the Catch-up Plan Memorandum.

A document is generated only when a manager asks for it, in the background (routes.py), in
four steps that every kind follows (Stage 5 adds its alerts as more kinds):

1. Facts. For the Daily Site Report, the Site Instruction Memo and the Catch-up Plan: the
   project's records from the Stage 3 retriever (for_daily_memorandum or for_catch_up_plan),
   numbered (L logbook, M approved line match, A activity, S similar past work), plus the
   progress COMPUTED here with the Stage 2 progress code (P): as of the memo date for a Daily
   Memo, as of today for a Catch-up Plan. The retrieved progress records are left out, since
   they are always as of today and could disagree with the computed ones. The other Daily Memo
   types read the verified logbook of the date directly (services/daily_memos.py). Every number
   the backend works out (totals, remaining days and amount, days to the planned finish,
   required and current rates) is computed here, never by the AI.
2. One structured-output call (DssWriter). The AI only writes the one section it is asked for
   (the memo's instructions, remarks or details, or the catch-up measures for the most urgent
   activities) and the limitations, and must cite the facts each item relies on.
3. The check, which runs silently. An item that cites no fact or an unknown one, or uses a
   number that is not in the facts it cites (small whole numbers 0-10 aside), fails the WHOLE
   letter: nothing is shown but "The letter could not be created. Try again.", and the reason is
   logged.
4. The text, a formal business letter: the letterhead, date, inside address (the contractor's
   full name only), subject and salutation (letter_header), the body, then the complimentary
   close and the office's signature block (letter_closing; the sender is the office, never the
   manager). The body (an opening paragraph, then the sections as paragraphs, tables kept as
   tables) is written here from the facts; the AI's items are placed in their sections with
   their fact IDs. That cited text is kept for audit only (with the facts); the body the
   manager previews, edits and sends is the same text without them (without_citations), so no
   fact ID is ever shown.
"""

import asyncio
import logging
import re
import textwrap
import time
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta

from langchain_core.documents import Document
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.output_parsers.openai_tools import PydanticToolsParser
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel, Field

from rag_backend.services.logbook_matching import INVALID, QUOTA, TIMEOUT, UNAVAILABLE, failure_kind
from rag_backend.services.progress import STATUS_PHRASES, ActivityProgress, ProjectProgress, actual_percent_on, status_for
from rag_backend.services.project_records import (
    ACTIVITY,
    ACTIVITY_PROGRESS,
    LINE_MATCH,
    LOGBOOK,
    PROJECT,
    PROJECT_PROGRESS,
    is_behind,
    remaining,
)
from rag_backend.services.project_retriever import MEMORANDUM_DAYS_AHEAD, SIMILAR
from rag_backend.services.roles import (
    CATCH_UP_PLAN,
    DAILY_MEMORANDUM,
    EQUIPMENT_REPORT,
    INCIDENT_MEMO,
    MANPOWER_REPORT,
    MATERIALS_MEMO,
    QUALITY_MEMO,
    SAFETY_MEMO,
    SITE_INSTRUCTION,
    SITE_REPORT,
    WEATHER_REPORT,
)

logger = logging.getLogger(__name__)

# We wait this long for the one call; Google's deadline for the request is a little shorter.
GENERATION_TIMEOUT_SECONDS = 120.0
REQUEST_DEADLINE_SECONDS = GENERATION_TIMEOUT_SECONDS - 5.0
# A generation with no result after this long was cut off (for example the backend restarted).
GENERATION_STALE_AFTER = timedelta(minutes=5)
MAX_RECOMMENDATIONS = 6
MAX_LIMITATIONS = 6
# The AI writes one short catch-up measure for each of this many of the most urgent behind
# activities, in an answer of at most CATCH_UP_MAX_OUTPUT_TOKENS; the table lists all of them.
MAX_MEASURE_ACTIVITIES = 5
CATCH_UP_MAX_OUTPUT_TOKENS = 1024
MAX_MEASURE_WORDS = 30
MAX_CATCH_UP_LIMITATIONS = 2
# Small whole numbers ("the next 2 days", "both") may appear without being in a fact.
_FREE_NUMBERS = frozenset(range(0, 11))
_NUMBER = re.compile(r"\d+(?:\.\d+)?")

TITLES = {DAILY_MEMORANDUM: "Daily Memo", CATCH_UP_PLAN: "Catch-up Plan Memorandum"}
MEMO_TITLES = {
    SITE_REPORT: "Daily Site Report / Daily Accomplishment Report",
    MANPOWER_REPORT: "Daily Manpower Report",
    EQUIPMENT_REPORT: "Daily Equipment Report",
    MATERIALS_MEMO: "Daily Materials Report / Delivery Memo",
    SAFETY_MEMO: "Daily Safety Report / Toolbox Meeting Memo",
    WEATHER_REPORT: "Daily Weather Report",
    SITE_INSTRUCTION: "Site Instruction Memo",
    QUALITY_MEMO: "Daily Quality / Inspection Memo",
    INCIDENT_MEMO: "Incident / Non-Conformance Memo",
}
GENERATION_STOPPED = "The generation stopped before it finished (the server may have restarted). Try again."
# The check runs silently: an invented number (or an answer that cannot be read) only shows this;
# the reason is logged.
CHECK_FAILED = "The letter could not be created. Try again."
FAILURE_MESSAGES = {
    QUOTA: "Gemini daily limit reached, try again tomorrow.",
    TIMEOUT: "The AI service was too slow. Try again.",
    INVALID: CHECK_FAILED,
    UNAVAILABLE: "The AI service is unavailable right now. Try again later.",
}
NO_WORK_APPROVED = "No logbook line was approved as PERT-CPM work for this date."

_RULES = (
    "Use ONLY the numbered facts provided. Do not use general knowledge to add facts. Never invent activities, "
    "progress, percentages, quantities, costs, dates, deadlines, manpower, crews, equipment or weather values. "
    "Every item must list in 'basis' the IDs of the facts it relies on (for example P0, M2). Copy every number exactly "
    "as it appears in the cited facts. This is decision support for the project manager: use wording such as 'consider' "
    "or 'review'; never say that work is stopped, cancelled or rescheduled, and never present a forecast as certain. "
    "If something useful would need data that is not in the facts, do not guess: add a short sentence to 'limitations' "
    "instead (without numbers)."
)
# What the AI writes in each Daily Memo type: the section's heading and the task. The other
# sections are written by the backend from the facts.
_MEMO_TASKS = {
    SITE_REPORT: (
        "Instructions and recommendations",
        "The work accomplished, the progress and the late or critical activities are already written from the facts. "
        "Write the instructions and recommendations to the contractor.",
    ),
    SITE_INSTRUCTION: (
        "Site instructions",
        "The progress, the late or critical activities and the activities planned for the next days are already written "
        "from the facts. Write the site instructions the contractor should follow or consider for the coming days.",
    ),
    MANPOWER_REPORT: (
        "Remarks",
        "The table of the manpower recorded that day is already written from the facts. Write short remarks on it (for "
        "example trades with few or no workers), without judging anyone's productivity.",
    ),
    EQUIPMENT_REPORT: (
        "Remarks",
        "The table of the equipment recorded that day is already written from the facts. Write short remarks on it, "
        "especially idle or broken-down equipment, and what the contractor could consider.",
    ),
    WEATHER_REPORT: (
        "Remarks",
        "The weather recorded on the logbook's weather clock (and the forecast, when given) is already written from the "
        "facts. Write short remarks on how this weather may affect the site work and what the contractor could consider.",
    ),
    SAFETY_MEMO: (
        "Safety instructions",
        "The concerns recorded in the logbook and the manager's notes are already listed. Write the safety instructions "
        "and toolbox-meeting points for the contractor.",
    ),
    INCIDENT_MEMO: (
        "Required actions",
        "The incident or non-conformance (the logbook's concerns and the manager's notes) is already listed. Write the "
        "actions the contractor should take or consider, such as reporting, correcting and preventing a repeat.",
    ),
    MATERIALS_MEMO: (
        "Details",
        "Write the memo's content ONLY from the manager's notes (fact N1): the materials delivered, needed or to be "
        "checked, and what the contractor should do. Do not add any material, quantity, supplier or date that is not in "
        "the notes.",
    ),
    QUALITY_MEMO: (
        "Details",
        "Write the memo's content ONLY from the manager's notes (fact N1): the quality or inspection findings and what "
        "the contractor should correct or prepare. Do not add any finding, test, value or date that is not in the notes.",
    ),
}


def memo_heading(memo_type: str) -> str:
    return _MEMO_TASKS[memo_type][0]


def memo_system_prompt(memo_type: str) -> str:
    heading, task = _MEMO_TASKS[memo_type]
    return (
        f"You write the '{heading}' section of a construction project's {MEMO_TITLES[memo_type]} from the project manager "
        f"to the contractor. {task} {_RULES} Give at most {MAX_RECOMMENDATIONS} items, most important first, each one or "
        "two sentences."
    )
CATCH_UP_SYSTEM_PROMPT = (
    "You write the proposed catch-up measures of a construction project's Catch-up Plan Memorandum from the project "
    "manager to the contractor, one item per listed target activity, in the order given. Each item is ONE short "
    f"sentence of at most {MAX_MEASURE_WORDS} words: one measure the contractor could consider, such as adding a crew, "
    "working longer hours, or resequencing work, without giving any crew size, hours or date that is not in the facts. "
    f"{_RULES} Each item cites at least that activity's computed fact (C...). Give at most {MAX_CATCH_UP_LIMITATIONS} "
    "limitations, each one short sentence, or none."
)


class CitedText(BaseModel):
    text: str = Field(description="One or two sentences grounded in the cited facts.")
    basis: list[str] = Field(description="IDs of the facts this item relies on, e.g. ['P0', 'M2'].")


class LlmDailyMemorandum(BaseModel):
    """The AI's part of every Daily Memo type (its one section, and the limitations)."""

    recommendations: list[CitedText] = Field(default_factory=list, description="The items of the section you are asked to write.")
    limitations: list[str] = Field(default_factory=list, description="What could not be considered because data is missing.")


class LlmCatchUpMeasure(BaseModel):
    activity_code: str = Field(description="The target activity's code exactly as listed.")
    measures: str = Field(description=f"One short sentence (at most {MAX_MEASURE_WORDS} words): one catch-up measure the contractor could consider.")
    basis: list[str] = Field(description="IDs of the facts this item relies on, including the activity's C fact.")


class LlmCatchUpPlan(BaseModel):
    measures: list[LlmCatchUpMeasure] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list, description="What could not be considered because data is missing.")


class DssGenerationError(RuntimeError):
    """The document could not be generated. str() is the technical reason (logged); message is
    the plain-language one shown to the manager."""

    def __init__(self, detail: str, message: str) -> None:
        super().__init__(detail)
        self.message = message


class NothingToGenerateError(ValueError):
    """The project has no data for this document (shown as is, with 422)."""


@dataclass(frozen=True)
class Fact:
    id: str
    text: str
    source: str  # the record type, or "computed"
    retrieval: str  # "required", "similar" or "computed"
    record_id: str | None = None  # the Stage 3 record (Qdrant point) it came from
    date: str | None = None
    activity_code: str | None = None


@dataclass
class Generated:
    """The result: the facts, the structured content, and the editable body (without header)."""

    facts: list[Fact]
    content: dict
    body: str


@dataclass(frozen=True)
class CatchUpRow:
    """One behind (or late critical-path) activity's computed catch-up values, as of a date."""

    fact_id: str
    code: str
    description: str
    planned_percent: float
    actual_percent: float
    slippage: float
    status: str
    late_critical: bool
    duration_days: int
    days_left: int  # work days, estimated from the unrounded actual %
    amount: float | None
    amount_left: float | None
    planned_finish: date
    calendar_days_to_finish: int  # negative: the planned finish has passed
    required_rate: float | None  # percentage points per calendar day to finish on time
    current_rate: float | None  # percentage points per day since the actual start
    forecast_finish: date | None
    actual_start: date | None


# --- Formatting -------------------------------------------------------------------------------------


def _percent(value: float) -> str:
    return f"{value:g}%"


def _amount(value: float) -> str:
    return f"{value:,.2f}"


def _rate(value: float) -> str:
    return f"{round(value, 2):g}"


def long_date(day: date) -> str:
    return f"{day.day} {day.strftime('%B')} {day.year}"


def _cite(ids) -> str:
    ids = [i for i in ids if i]
    return f" [{', '.join(ids)}]" if ids else ""


def _wrap(text: str, indent: str, width: int = 96) -> str:
    """Plain-text wrapping that keeps the first line's marker and its leading spaces (the body is
    sent as a letter); the next lines start with indent."""
    lead = text[: len(text) - len(text.lstrip(" "))]
    words, lines, line = text.split(), [], ""
    for word in words:
        if line and len(line) + 1 + len(word) > width - len(indent):
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        lines.append(line)
    return lead + ("\n" + indent).join(lines)


LETTERHEAD = ("Republic of the Philippines", "Caraga State University", "Engineering and Construction Office", "Ampayon, Butuan City 8600")
LETTERHEAD_WIDTH = 72
NO_RECIPIENT = "(choose a contractor before sending)"
_NAME_SUFFIXES = frozenset({"jr", "jr.", "sr", "sr.", "ii", "iii", "iv"})
# Words that belong to the surname ("Dela Cruz", "de los Santos", "Del Carmen").
_SURNAME_PARTICLES = frozenset({"de", "del", "dela", "delos", "la", "las", "los", "san", "sta.", "santa", "santo", "da", "di", "du", "van", "von"})


def last_name(full_name: str | None) -> str | None:
    words = (full_name or "").replace(",", " ").split()
    while len(words) > 1 and words[-1].lower() in _NAME_SUFFIXES:
        words.pop()
    if not words:
        return None
    surname = [words.pop()]
    while len(words) > 1 and words[-1].lower() in _SURNAME_PARTICLES:
        surname.insert(0, words.pop())
    return " ".join(surname)


def salutation(full_name: str | None) -> str:
    surname = last_name(full_name)
    return f"Dear Mr./Ms. {surname}:" if surname else "Dear Sir/Madam:"


def letter_header(*, project_name: str, project_code: str, recipient_name: str | None, has_recipient: bool, issued: date, subject: str) -> str:
    """The letter's head, down to the salutation (the recipient may change until it is sent).
    The contractor is named by their full name only, never by username or e-mail."""
    letterhead = "\n".join(line.center(LETTERHEAD_WIDTH).rstrip() for line in LETTERHEAD)
    address = [recipient_name] if recipient_name else [] if has_recipient else [NO_RECIPIENT]
    address += ["Contractor", project_name, f"Project code: {project_code}"]
    return "\n\n".join([letterhead, long_date(issued), "\n".join(address), f"Subject: {subject}", salutation(recipient_name)])


def letter_closing(*, office_name: str, official_email: str) -> str:
    """The complimentary close and the signature block: the office (ECO_OFFICE_NAME,
    ECO_OFFICIAL_EMAIL), not the manager who sent it."""
    return "Respectfully yours,\n\n\n" + "\n".join(line for line in (office_name.strip(), official_email.strip()) if line)


def letter_text(header: str, body: str, closing: str) -> str:
    return f"{header}\n\n{body}\n\n{closing}"


def subject_for(kind: str, *, memo_date: date | None, as_of: date, memo_type: str | None = None) -> str:
    """The type and the logbook date ("Daily Manpower Report for 31 March 2026"); the Catch-up
    Plan's date is the one its progress is computed as of."""
    if kind == DAILY_MEMORANDUM and memo_date is not None:
        return f"{MEMO_TITLES.get(memo_type or SITE_REPORT)} for {long_date(memo_date)}"
    return f"Catch-up Plan Memorandum as of {long_date(as_of)}"


def letter_body(opening: str, sections: list[tuple[str, str]]) -> str:
    """The letter's body: the opening paragraph, then each section as a paragraph under its
    heading ("Heading:"; its lists and tables keep their layout)."""
    return "\n\n".join([_wrap(opening, "")] + [f"{title}:\n{textwrap.dedent(text)}" for title, text in sections])


def opening(memo_type: str, day: date, source: str = "the verified Daily Logbook of that date") -> str:
    """A Daily Memo's opening paragraph."""
    return f"Please find below the {MEMO_TITLES[memo_type]} for {long_date(day)}, prepared from {source}."


def ai_items(items: list[dict]) -> str:
    lines = [f"   {number}. {_wrap(item['text'] + _cite(item['basis']), '      ')}" for number, item in enumerate(items, start=1)]
    return "\n".join(lines) if lines else "   None."


def notes_section(limitations: list[str]) -> list[tuple[str, str]]:
    """A last "Notes" section, only when something could not be considered."""
    return [("Notes", "\n".join(f"   - {_wrap(text, '     ')}" for text in limitations))] if limitations else []


# --- Facts ------------------------------------------------------------------------------------------

_PREFIX = {LOGBOOK: "L", LINE_MATCH: "M", ACTIVITY: "A", PROJECT: "J"}
# Always as of today (refreshed daily): the documents use the progress computed here instead.
_PROGRESS_RECORDS = (PROJECT_PROGRESS, ACTIVITY_PROGRESS)


def record_facts(documents: list[Document]) -> list[Fact]:
    """The retrieved records as numbered facts (without the progress records)."""
    counters: dict[str, int] = {}
    facts: list[Fact] = []
    for document in documents:
        record_type = document.metadata.get("record_type") or "?"
        if record_type in _PROGRESS_RECORDS:
            continue
        similar = document.metadata.get("retrieval") == SIMILAR
        prefix = "S" if similar else _PREFIX.get(record_type, "X")
        counters[prefix] = counters.get(prefix, 0) + 1
        facts.append(
            Fact(
                id=f"{prefix}{counters[prefix]}", text=document.page_content, source=record_type,
                retrieval="similar" if similar else "required", record_id=document.metadata.get("point_id"),
                date=document.metadata.get("date"), activity_code=document.metadata.get("activity_code"),
            )
        )
    return facts


def _phrase(slippage: float) -> str:
    return STATUS_PHRASES[status_for(slippage)]


def project_progress_fact(progress: ProjectProgress, project_code: str, fact_id: str = "P0") -> Fact:
    if progress.work_days_counted:
        text = (
            f"As of {progress.as_of.isoformat()}, project {project_code}: planned {_percent(progress.planned_percent)}, actual "
            f"{_percent(progress.actual_percent)}, slippage {progress.slippage:g} percentage points ({STATUS_PHRASES[progress.status]}); "
            f"{progress.work_days_counted} work days counted up to this date."
        )
    else:
        text = (
            f"As of {progress.as_of.isoformat()}, project {project_code}: planned {_percent(progress.planned_percent)}. No logbook line "
            "had been approved as PERT-CPM work up to this date, so there is no actual progress yet."
        )
    return Fact(fact_id, text, "computed", "computed", date=progress.as_of.isoformat())


def activity_progress_fact(row: ActivityProgress, as_of: date, fact_id: str) -> Fact:
    text = (
        f"As of {as_of.isoformat()}, activity {row.code} ({row.description})" + (" on the critical path" if row.is_critical else "")
        + f": planned {_percent(row.planned_percent)}, actual {_percent(row.actual_percent)}, slippage {row.slippage:g} percentage "
        f"points ({_phrase(row.slippage)}); {len(row.work_days)} work days counted."
    )
    if row.delay_days > 0:
        text += f" {row.delay_days} days late."
    if row.late_critical:
        text += " Late critical-path activity."
    return Fact(fact_id, text, "computed", "computed", date=as_of.isoformat(), activity_code=row.code)


def urgency(rows: list[ActivityProgress]) -> list[ActivityProgress]:
    """Late critical-path activities first, then the largest slippage (the retriever's order)."""
    return sorted(rows, key=lambda row: (not row.late_critical, row.slippage, row.code))


def behind_rows(progress: ProjectProgress | None) -> list[ActivityProgress]:
    if progress is None or not progress.work_days_counted:
        return []
    return urgency([row for row in progress.activities if is_behind(row)])


def catch_up_row(row: ActivityProgress, duration_days: int, amount: float | None, as_of: date, fact_id: str) -> CatchUpRow:
    """Every number of the catch-up plan, computed from the progress row (never by the AI)."""
    exact = actual_percent_on(row.work_days, as_of)  # unrounded (row.actual_percent has 2 decimals)
    days_left, amount_left = remaining(duration_days, amount, exact)
    to_finish = (row.planned_finish - as_of).days
    required = (100.0 - exact) / to_finish if to_finish > 0 and exact < 100 else None
    current = None
    if row.actual_start is not None and row.last_progress_date is not None and exact > 0:
        current = exact / ((row.last_progress_date - row.actual_start).days + 1)
    return CatchUpRow(
        fact_id=fact_id, code=row.code, description=row.description, planned_percent=row.planned_percent,
        actual_percent=row.actual_percent, slippage=row.slippage, status=status_for(row.slippage), late_critical=row.late_critical,
        duration_days=duration_days, days_left=days_left, amount=amount, amount_left=amount_left, planned_finish=row.planned_finish,
        calendar_days_to_finish=to_finish, required_rate=round(required, 2) if required is not None else None,
        current_rate=round(current, 2) if current is not None else None, forecast_finish=row.forecast_finish, actual_start=row.actual_start,
    )


def catch_up_fact(item: CatchUpRow, as_of: date) -> Fact:
    text = (
        f"As of {as_of.isoformat()}, activity {item.code} ({item.description})" + (" (late critical-path activity)" if item.late_critical else "")
        + f": planned {_percent(item.planned_percent)}, actual {_percent(item.actual_percent)}, slippage {item.slippage:g} percentage points "
        f"({STATUS_PHRASES[item.status]}). Remaining (estimated from the actual %): {item.days_left} of {item.duration_days} work days"
    )
    text += f", amount {_amount(item.amount_left)} of {_amount(item.amount)}." if item.amount is not None and item.amount_left is not None else "."
    text += " " + target_sentence(item)
    return Fact(item.fact_id, text, "computed", "computed", date=as_of.isoformat(), activity_code=item.code)


def target_sentence(item: CatchUpRow) -> str:
    """The target recovery of one activity, from its computed values."""
    finish = item.planned_finish.isoformat()
    started = item.current_rate is not None and item.actual_start is not None
    rate = f"{_rate(item.current_rate)} percentage points per day since {item.actual_start.isoformat()}" if started else ""
    if item.calendar_days_to_finish > 0 and item.required_rate is not None:
        return (
            f"Planned finish {finish}, {item.calendar_days_to_finish} calendar days away: finishing on time needs "
            f"{_rate(item.required_rate)} percentage points per calendar day"
            + (f" (current rate {rate})." if started else "; no work has been recorded on it yet.")
        )
    passed = -item.calendar_days_to_finish
    text = f"Planned finish {finish} " + ("is today" if passed == 0 else f"passed {passed} calendar days ago") + ", so it can no longer finish on time"
    if started and item.forecast_finish is not None:
        return text + f"; at the current rate of {rate} it would finish on {item.forecast_finish.isoformat()}."
    return text + "; no work has been recorded on it yet."


# --- The check --------------------------------------------------------------------------------------


def _numbers(text: str) -> set[float]:
    return {float(match) for match in _NUMBER.findall(text)}


def check_text(text: str, basis: list[str], facts: dict[str, Fact]) -> str | None:
    """Why the item cannot be traced to the facts it cites, or None when it can."""
    cited = [fact_id.strip() for fact_id in basis if fact_id.strip()]
    if not text.strip():
        return "is empty"
    if not cited:
        return "cites no facts"
    unknown = sorted(set(cited) - set(facts))
    if unknown:
        return f"cites unknown facts {', '.join(unknown)}"
    allowed = _numbers(" ".join(facts[fact_id].text for fact_id in cited))
    for number in _numbers(text):
        if number not in allowed and not (number.is_integer() and int(number) in _FREE_NUMBERS):
            return f"uses the value {number:g}, which is not in the cited facts"
    return None


def check_limitation(text: str) -> str | None:
    """A limitation cites no fact, so it may not carry values (small whole numbers aside)."""
    for number in _numbers(text):
        if not (number.is_integer() and int(number) in _FREE_NUMBERS):
            return f"uses the value {number:g}, but a limitation cites no facts"
    return None


def _basis(items: list[str]) -> list[str]:
    return sorted({item.strip() for item in items if item.strip()}, key=lambda i: (i[:1], int(i[1:]) if i[1:].isdigit() else 0, i))


# --- The AI call ------------------------------------------------------------------------------------


REPLY_PREVIEW_CHARACTERS = 300


def _reply_text(reply) -> str:
    content = getattr(reply, "content", "")
    if isinstance(content, str):
        return content
    return "".join(part if isinstance(part, str) else str(part.get("text", "")) for part in content or [] if isinstance(part, (str, dict)))


class DssWriter:
    """One structured-output call per document (no hidden retries: the model is the project's
    single-attempt client in production). thinking_budget is sent for this call only (None: the
    model's default), as for the logbook matching.

    The answer schema is bound as the one function the model MUST call (tool_choice = its name).
    langchain-google-genai 2.1.2's with_structured_output forces it only for model names with
    "gemini-1.5" or "gemini-2", so a gemini-3.x model could answer in plain text and nothing could
    be read. When no answer in the schema comes back, the reply is logged (finish reason, tool
    calls, length and its first 300 characters)."""

    def __init__(
        self, llm, *, model_name: str, timeout_seconds: float = GENERATION_TIMEOUT_SECONDS, thinking_budget: int | None = None
    ) -> None:
        self.llm = llm
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds
        self.thinking_budget = thinking_budget

    async def write(
        self, schema: type[BaseModel], system_prompt: str, prompt: str, *, label: str, max_output_tokens: int | None = None
    ) -> BaseModel:
        """max_output_tokens caps the answer (an answer cut off at the cap cannot be read and fails
        the letter)."""
        messages = [SystemMessage(content=system_prompt), HumanMessage(content=prompt)]
        config: dict = {} if self.thinking_budget is None else {"thinking_config": {"thinking_budget": self.thinking_budget}}
        if max_output_tokens is not None:
            config["max_output_tokens"] = max_output_tokens
        options = {"generation_config": config} if config else {}
        tool_name = convert_to_openai_tool(schema)["function"]["name"]
        started = time.monotonic()
        reply = None
        try:
            bound = self.llm.bind_tools([schema], tool_choice=tool_name)
            reply = await asyncio.wait_for(asyncio.to_thread(bound.invoke, messages, **options), self.timeout_seconds)
            answer = PydanticToolsParser(tools=[schema], first_tool_only=True).invoke(reply)
            if isinstance(answer, dict):
                answer = schema.model_validate(answer)
            if not isinstance(answer, schema):
                raise ValueError(f"OutputParser: the model returned {type(answer).__name__}, not {schema.__name__}")
        except Exception as error:
            kind = INVALID if isinstance(error, ValueError) and "OutputParser" in str(error) else failure_kind(error)
            # WARNING, so the size and time are in the Docker log (no INFO logging is configured).
            logger.warning("Gemini %s: prompt %d characters, %.1f s, failed (%s)", label, len(prompt), time.monotonic() - started, kind)
            if reply is not None:  # an answer came back, but not in the schema
                text = _reply_text(reply)
                logger.warning(
                    "Gemini %s: no answer in the schema %s: finish reason %s, %d tool calls, reply %d characters: %r",
                    label, tool_name, (getattr(reply, "response_metadata", None) or {}).get("finish_reason"),
                    len(getattr(reply, "tool_calls", None) or []), len(text), text[:REPLY_PREVIEW_CHARACTERS],
                )
            raise DssGenerationError(f"{type(error).__name__}: {error}", FAILURE_MESSAGES[kind]) from error
        logger.warning("Gemini %s: prompt %d characters, %.1f s", label, len(prompt), time.monotonic() - started)
        return answer


def facts_prompt(facts: list[Fact], missing: list[str]) -> str:
    lines = ["Project facts (the only permitted source):"]
    lines += [f"[{fact.id}] {fact.text}" for fact in facts]
    lines.append("")
    lines.append("Data that is NOT available (do not assume anything about it):")
    lines += [f"- {item}" for item in missing] or ["- none"]
    return "\n".join(lines)


def checked_limitations(fixed: list[str], from_ai: list[str], issues: list[str]) -> list[str]:
    kept = list(fixed)
    for text in (item.strip() for item in from_ai[:MAX_LIMITATIONS]):
        if not text:
            continue
        problem = check_limitation(text)
        if problem:
            issues.append(f"limitation '{text[:80]}' {problem}")
        elif text not in kept:
            kept.append(text)
    return kept


# --- Daily Memorandum -------------------------------------------------------------------------------

_LINE = re.compile(r'\(verified Daily Logbook, (?P<category>.+?)\), the line "(?P<line>.*)" was approved as work on activity (?P<code>\S+) \((?P<description>.*)\) by ')


@dataclass
class DailyInput:
    project_code: str
    memo_date: date
    documents: list[Document]  # for_daily_memorandum(project, memo_date)
    progress: ProjectProgress | None  # computed as of memo_date


def daily_facts(data: DailyInput) -> tuple[list[Fact], list[ActivityProgress]]:
    """The memo's facts: that day's records, the next days' activities and similar past work
    from the retriever, and the progress as of the memo date (P). Returns the facts and the
    activities behind or late as of that date (urgent first)."""
    facts = record_facts(data.documents)
    progress = data.progress
    if progress is None:
        return facts, []
    computed = [project_progress_fact(progress, data.project_code)]
    worked = {fact.activity_code for fact in facts if fact.source == LINE_MATCH and fact.date == data.memo_date.isoformat()}
    behind = behind_rows(progress)
    shown = [row for row in progress.activities if row.code in worked] + [row for row in behind if row.code not in worked]
    computed += [activity_progress_fact(row, data.memo_date, f"P{number}") for number, row in enumerate(shown, start=1)]
    return computed + facts, behind


def daily_missing(facts: list[Fact], progress: ProjectProgress | None) -> list[str]:
    missing = []
    logbook = next((fact for fact in facts if fact.source == LOGBOOK), None)
    if logbook is not None and "Weather: not recorded" in logbook.text:
        missing.append("No weather was recorded on this date's logbook.")
    if logbook is not None and "Manpower: none recorded" in logbook.text:
        missing.append("No manpower was recorded on this date's logbook.")
    if logbook is not None and "Equipment: none recorded" in logbook.text:
        missing.append("No equipment was recorded on this date's logbook.")
    if progress is None:
        missing.append("The PERT-CPM schedule has not been imported, so there is no progress.")
    if not _has_predecessors(facts):
        missing.append("The PERT-CPM has no predecessors, so the effect on the project finish (critical path) is not known.")
    missing.append("No contract amount is stored for the project; amounts are the PERT-CPM's planned amounts.")
    return missing


def _has_predecessors(facts: list[Fact]) -> bool:
    return any(fact.source == ACTIVITY and "Predecessors: none." not in fact.text for fact in facts)


def checked_items(answer: LlmDailyMemorandum, by_id: dict[str, Fact], issues: list[str]) -> list[dict]:
    """The AI's items with their citations; each one that fails the check adds an issue."""
    items = []
    for item in answer.recommendations[:MAX_RECOMMENDATIONS]:
        problem = check_text(item.text, item.basis, by_id)
        if problem:
            issues.append(f"item '{item.text.strip()[:80]}' {problem}")
        items.append({"text": item.text.strip(), "basis": _basis(item.basis)})
    return items


async def generate_daily(writer: DssWriter, data: DailyInput, *, label: str, memo_type: str = SITE_REPORT) -> Generated:
    """The Daily Site Report or the Site Instruction Memo (the progress-based types)."""
    facts, behind = daily_facts(data)
    by_id = {fact.id: fact for fact in facts}
    missing = daily_missing(facts, data.progress)
    prompt = facts_prompt(facts, missing) + (
        f"\n\nWrite the '{memo_heading(memo_type)}' section of the {MEMO_TITLES[memo_type]} for {data.memo_date.isoformat()}, citing fact IDs."
    )
    answer = await writer.write(LlmDailyMemorandum, memo_system_prompt(memo_type), prompt, label=label)
    issues: list[str] = []
    items = checked_items(answer, by_id, issues)
    limitations = checked_limitations([], answer.limitations, issues)
    if issues:
        raise DssGenerationError("; ".join(issues), CHECK_FAILED)
    content = {
        "memo_type": memo_type,
        "memo_date": data.memo_date.isoformat(),
        "as_of": data.memo_date.isoformat(),
        "recommendations": items,
        "limitations": limitations,
        "missing": missing,
        "behind": [row.code for row in behind],
    }
    return Generated(facts, content, render_daily(data, facts, behind, items, limitations, memo_type))


def _work_section(facts: list[Fact], day: date) -> tuple[str, str]:
    work = [fact for fact in facts if fact.source == LINE_MATCH and fact.retrieval == "required" and fact.date == day.isoformat()]
    by_category: dict[str, list[str]] = {}
    for fact in work:
        match = _LINE.search(fact.text)
        category = match.group("category") if match else ""
        text = f'"{match.group("line")}" - activity {match.group("code")} ({match.group("description")})' if match else fact.text
        by_category.setdefault(category, []).append(f"   - {_wrap(text + _cite([fact.id]), '     ')}")
    lines = []
    for category in sorted(by_category):
        lines += ([f"   {category}:"] if category else []) + by_category[category]
    return f"Work accomplished on {long_date(day)}", "\n".join(lines) if lines else f"   {NO_WORK_APPROVED}"


def _status_section(facts: list[Fact], progress: ProjectProgress | None, day: date) -> tuple[str, str]:
    if progress is None or not any(fact.id == "P0" for fact in facts):
        status = "   No progress can be computed: the PERT-CPM schedule has not been imported."
    elif progress.work_days_counted:
        status = _wrap(
            f"   Planned {_percent(progress.planned_percent)}, actual {_percent(progress.actual_percent)}, slippage {progress.slippage:g} "
            f"percentage points ({STATUS_PHRASES[progress.status]}); {progress.work_days_counted} work days counted up to this date.{_cite(['P0'])}",
            "   ",
        )
    else:
        status = _wrap(f"   Planned {_percent(progress.planned_percent)}; no actual progress is recorded up to this date.{_cite(['P0'])}", "   ")
    return f"Progress status as of {long_date(day)}", status


def _late_section(facts: list[Fact], progress: ProjectProgress | None, behind: list[ActivityProgress], day: date) -> tuple[str, str]:
    fact_of = {fact.activity_code: fact.id for fact in facts if fact.id.startswith("P") and fact.activity_code}
    if progress is None or not progress.work_days_counted:
        late = ["   No actual progress is recorded up to this date, so no activity is marked late or behind."]
    elif not behind:
        late = ["   None as of this date."]
    else:
        late = [
            f"   - {_wrap(f'{row.code} {row.description}: planned {_percent(row.planned_percent)}, actual {_percent(row.actual_percent)}, slippage {row.slippage:g}' + (f'; {row.delay_days} days late' if row.delay_days > 0 else '') + ('; late critical-path activity' if row.late_critical else '') + _cite([fact_of.get(row.code, '')]), '     ')}"
            for row in behind
        ]
    return f"Late or critical activities (as of {long_date(day)})", "\n".join(late)


def _upcoming_section(facts: list[Fact], day: date) -> tuple[str, str]:
    first, last = day + timedelta(days=1), day + timedelta(days=MEMORANDUM_DAYS_AHEAD)
    rows = []
    for fact in (fact for fact in facts if fact.source == ACTIVITY and fact.retrieval == "required"):
        planned = re.search(r"Planned (\S+) to (\S+?),", fact.text)
        description = re.match(r"Activity \S+?(?: \([^)]*\))?: (.*?)\. Planned", fact.text)
        name = description.group(1) if description else ""
        span = f"planned {planned.group(1)} to {planned.group(2)}" if planned else ""
        rows.append(f"   - {_wrap(f'{fact.activity_code} {name}: {span}{_cite([fact.id])}', '     ')}")
    title = f"Activities planned for the next {MEMORANDUM_DAYS_AHEAD} days ({long_date(first)} to {long_date(last)})"
    return title, "\n".join(rows) if rows else "   No activity is planned in these days."


def render_daily(
    data: DailyInput, facts: list[Fact], behind: list[ActivityProgress], items: list[dict], limitations: list[str],
    memo_type: str = SITE_REPORT,
) -> str:
    """The Daily Site Report (work, progress, late activities, instructions) or the Site Instruction
    Memo (progress, late activities, the next days' activities, instructions)."""
    day, progress = data.memo_date, data.progress
    if memo_type == SITE_INSTRUCTION:
        sections = [_status_section(facts, progress, day), _late_section(facts, progress, behind, day), _upcoming_section(facts, day)]
    else:
        sections = [_work_section(facts, day), _status_section(facts, progress, day), _late_section(facts, progress, behind, day)]
    return letter_body(opening(memo_type, day), sections + [(memo_heading(memo_type), ai_items(items))] + notes_section(limitations))


# --- Catch-up Plan Memorandum -----------------------------------------------------------------------


@dataclass
class CatchUpInput:
    project_code: str
    as_of: date
    documents: list[Document]  # for_catch_up_plan(project)
    progress: ProjectProgress | None  # computed as of as_of (today)
    durations: dict[str, int] = field(default_factory=dict)  # activity code -> No. of Days
    amounts: dict[str, float | None] = field(default_factory=dict)


def catch_up_facts(data: CatchUpInput) -> tuple[list[Fact], list[CatchUpRow]]:
    """The plan's facts: the project's progress (P0) and each behind activity's computed values
    (C, urgent first, for the table), then the retrieved records about the target activities
    only (target_documents)."""
    if data.progress is None:
        raise NothingToGenerateError("The PERT-CPM schedule has not been imported, so there is no progress to catch up on.")
    behind = behind_rows(data.progress)
    if not behind:
        raise NothingToGenerateError("No activity is behind schedule, so no Catch-up Plan is needed.")
    rows = [
        catch_up_row(row, data.durations.get(row.code, 0), data.amounts.get(row.code), data.as_of, f"C{number}")
        for number, row in enumerate(behind, start=1)
    ]
    computed = [project_progress_fact(data.progress, data.project_code)] + [catch_up_fact(row, data.as_of) for row in rows]
    targets = {row.code for row in rows[:MAX_MEASURE_ACTIVITIES]}
    return computed + record_facts(target_documents(data.documents, targets)), rows


def target_documents(documents: list[Document], codes: set[str]) -> list[Document]:
    """The records about the target activities (their activity record, recent work, successors
    and similar work) and the records about no activity (the project). The other behind
    activities are only in the code-written table, so their records are not sent to the AI."""
    def about_targets(document: Document) -> bool:
        metadata = document.metadata
        if metadata.get("successor_of"):
            return bool(set(metadata["successor_of"]) & codes)
        code = metadata.get("for_activity") or metadata.get("activity_code")
        return code is None or code in codes

    return [document for document in documents if about_targets(document)]


def prompt_facts(facts: list[Fact], targets: list[CatchUpRow]) -> list[Fact]:
    """The facts sent to the AI: every fact but the computed values of the non-target activities."""
    sent = {row.fact_id for row in targets}
    return [fact for fact in facts if not fact.id.startswith("C") or fact.id in sent]


def catch_up_missing(facts: list[Fact]) -> list[str]:
    missing = []
    if not _has_predecessors(facts):
        missing.append("The PERT-CPM has no predecessors, so the effect of each delay on the project finish (critical path) is not known.")
    missing.append("No crew sizes, working hours or equipment plans are stored, so the measures do not say how many or how long.")
    missing.append("No contract amount is stored for the project; amounts are the PERT-CPM's planned amounts.")
    return missing


async def generate_catch_up(writer: DssWriter, data: CatchUpInput, *, label: str) -> Generated:
    facts, rows = catch_up_facts(data)
    targets = rows[:MAX_MEASURE_ACTIVITIES]
    sent = prompt_facts(facts, targets)  # the facts the AI may cite; all of them are kept for audit
    by_id = {fact.id: fact for fact in sent}
    missing = catch_up_missing(facts)
    prompt = facts_prompt(sent, missing) + "\n\nTarget activities (write one item for each, in this order):\n" + "\n".join(
        f"- {row.code} ({row.description}), computed fact {row.fact_id}" for row in targets
    )
    answer = await writer.write(LlmCatchUpPlan, CATCH_UP_SYSTEM_PROMPT, prompt, label=label, max_output_tokens=CATCH_UP_MAX_OUTPUT_TOKENS)
    issues: list[str] = []
    measures: dict[str, dict] = {}
    target_codes = {row.code: row for row in targets}
    for item in answer.measures:
        code = item.activity_code.strip()
        if code not in target_codes:
            issues.append(f"measure for '{code[:30]}' is not for a target activity")
            continue
        problem = check_text(item.measures, item.basis, by_id)
        if problem is None and target_codes[code].fact_id not in {b.strip() for b in item.basis}:
            problem = f"does not cite {target_codes[code].fact_id}"
        if problem:
            issues.append(f"measure for {code} {problem}")
        measures.setdefault(code, {"activity_code": code, "text": item.measures.strip(), "basis": _basis(item.basis)})
    limitations = checked_limitations(missing, answer.limitations[:MAX_CATCH_UP_LIMITATIONS], issues)
    if issues:
        raise DssGenerationError("; ".join(issues), CHECK_FAILED)
    content = {
        "as_of": data.as_of.isoformat(),
        "rows": [_row_json(row) for row in rows],
        "targets": [row.code for row in targets],
        "measures": [measures[row.code] for row in targets if row.code in measures],
        "limitations": limitations,
    }
    return Generated(facts, content, render_catch_up(data, rows, targets, measures, limitations))


def _row_json(row: CatchUpRow) -> dict:
    values = asdict(row)
    for key in ("planned_finish", "forecast_finish", "actual_start"):
        values[key] = values[key].isoformat() if values[key] else None
    return values


def render_catch_up(data: CatchUpInput, rows: list[CatchUpRow], targets: list[CatchUpRow], measures: dict[str, dict], limitations: list[str]) -> str:
    progress = data.progress
    assert progress is not None  # checked in catch_up_facts
    status = _wrap(
        f"   Planned {_percent(progress.planned_percent)}, actual {_percent(progress.actual_percent)}, slippage {progress.slippage:g} "
        f"percentage points ({STATUS_PHRASES[progress.status]}). {len(rows)} activities are behind schedule or late on the critical "
        f"path.{_cite(['P0'])}",
        "   ",
    )
    sections = [(f"Current status as of {long_date(data.as_of)}", status)]

    head = ("Code", "Activity", "Planned", "Actual", "Slippage", "Days left", "Amount left", "To finish", "Needed/day", "Fact")
    table = [head] + [
        (
            row.code, row.description[:28], _percent(row.planned_percent), _percent(row.actual_percent), f"{row.slippage:g}",
            f"{row.days_left} of {row.duration_days}", _amount(row.amount_left) if row.amount_left is not None else "-",
            f"{row.calendar_days_to_finish} d" if row.calendar_days_to_finish >= 0 else f"passed {-row.calendar_days_to_finish} d",
            _rate(row.required_rate) if row.required_rate is not None else "-", f"[{row.fact_id}]",
        )
        for row in rows
    ]
    widths = [max(len(str(line[column])) for line in table) for column in range(len(head))]
    text_table = "\n".join("   " + "  ".join(str(value).ljust(widths[column]) for column, value in enumerate(line)).rstrip() for line in table)
    legend = _wrap(
        "   The values below are computed by the system. Days left are work days estimated from the actual %; 'To finish' is "
        "calendar days to the planned finish; 'Needed/day' is percentage points per calendar day to finish on time.",
        "   ",
    )
    sections.append(("Behind activities", f"{legend}\n\n{text_table}"))

    items = []
    for number, row in enumerate(targets, start=1):
        measure = measures.get(row.code)
        text = measure["text"] + _cite(measure["basis"]) if measure else "No measure was proposed."
        items.append(f"   {number}. {_wrap(f'{row.code} {row.description}: {text}', '      ')}")
    rest = len(rows) - len(targets)
    if rest > 0:
        items.append(_wrap(f"   The other {rest} behind activities are in the table above; measures are proposed for the {len(targets)} most urgent.", "   "))
    sections.append(("Proposed catch-up measures (to consider)", "\n".join(items)))

    sections.append(
        ("Target recovery", "\n".join(f"   - {_wrap(f'{row.code}: {target_sentence(row)}{_cite([row.fact_id])}', '     ')}" for row in targets))
    )
    sections.append(("Limitations", "\n".join(f"   - {_wrap(text, '     ')}" for text in limitations)))
    first = (
        f"Please find below the Catch-up Plan for the activities of project {data.project_code} that are behind schedule or late on "
        f"the critical path as of {long_date(data.as_of)}. The figures are computed by the system from the PERT-CPM schedule and the "
        "approved logbook work; the measures are proposed for your consideration."
    )
    return letter_body(first, sections)


def fact_json(fact: Fact) -> dict:
    return asdict(fact)


# [M3] or [P0, M3]; a long citation may be wrapped onto the next line after a comma.
_CITATION = re.compile(r"\[([A-Z]\d+(?:,\s+[A-Z]\d+)*)\]")
# A citation with the spaces before it (and the line break, when the wrapping put it on its own line).
_SPACED_CITATION = re.compile(r"[ \t]*(?:\n[ \t]*)?" + _CITATION.pattern)
# The last column of the catch-up table holds the fact IDs; the letter has no such column.
_FACT_COLUMN = re.compile(r"^([ \t]*Code[ \t]{2,}Activity\b.*?)[ \t]{2,}Fact[ \t]*$", re.MULTILINE)


def cited_ids(text: str) -> set[str]:
    """The fact IDs cited in a document's text ([M3] or [P0, M3]), also after the manager's edits."""
    return {fact_id for group in _CITATION.findall(text) for fact_id in re.split(r",\s+", group)}


def without_citations(text: str) -> str:
    """The letter text (what the manager previews and the contractor receives): the memorandum
    without its fact IDs and the table's Fact column. The cited text is kept only for audit
    (dss_documents.cited_body)."""
    text = _FACT_COLUMN.sub(r"\1", _SPACED_CITATION.sub("", text))
    return "\n".join(line.rstrip() for line in text.split("\n"))
