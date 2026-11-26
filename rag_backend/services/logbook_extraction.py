"""Daily Construction Logbook Sheet (SD-ECO-ECO-008, Rev. 00): scanned sheet -> the form's fields.

Gemini reads the scan itself (an image as it is, a PDF as a PDF) in one call whose answer
schema is forced (llm_service.call_with_schema) and places the handwritten values into the official fields only, the weather clock
included. Reading the image keeps what a text transcription loses: the coloured clock, the
✓/x/N/A equipment marks, the ticked gender column and the row a number is written on. The
model's answer is never trusted as is: validate_extraction() keeps only the form's own roles,
equipment, categories, hour slots and statuses, keeps every value exactly as read, and lowers
the confidence (or drops the value, with a note) when a value fails a check. Nothing is
guessed: a field that was not read stays empty.

Free-text values (activity lines, concerns and the "Others" names) may also carry a suggestion:
the same text with the spelling corrected and construction abbreviations written out, using
resources/construction_glossary.csv. The value as read is never replaced by it; the site
engineer accepts or edits each suggestion on the review page.

The field lists below must match src/lib/forms/definitions.ts (checked by a test), and the
result has the LogbookData shape of src/lib/forms/form-data.ts so the official form view
(LogbookDocument) can show it.
"""

import asyncio
import base64
import csv
import logging
import math
import re
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from google.api_core.exceptions import DeadlineExceeded, ResourceExhausted
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from rag_backend.services.llm_service import GeminiCallError, call_with_schema, is_overloaded, rest_call_with_schema

logger = logging.getLogger(__name__)

# --- The official form (same order as the printed sheet) -------------------------------------

WEATHER_CONDITIONS: tuple[str, ...] = ("fair", "cloudy", "rainy_shower", "heavy_rain")
WEATHER_LEGENDS = {"fair": "Fair", "cloudy": "Cloudy", "rainy_shower": "Rainy Shower", "heavy_rain": "Heavy Rain"}
# The legend colours of the printed form (the clock is coloured with these).
WEATHER_COLOURS = {"fair": "yellow", "cloudy": "green", "rainy_shower": "blue", "heavy_rain": "red"}
# "am-7" is 7:00-8:00 A.M. (outer circle), "pm-0" is 12:00-1:00 P.M. (inner circle).
WEATHER_SLOTS: tuple[str, ...] = tuple(f"{period}-{hour}" for period in ("am", "pm") for hour in range(12))

MANPOWER_ROLES: tuple[str, ...] = (
    "Project Manager", "Project Engineer", "Materials Engineer", "Project Inspector", "Survey Engineer",
    "Architect", "Civil Engineer", "Electrical Engineer", "Electronics Engineer", "Mechanical Engineer",
    "Master Plumber",
    "Foreman", "Driver", "Heavy Equipment Operator", "Laborer", "Mechanic", "Auto Electrician",
    "Laboratory Technician", "Carpenter", "Mason",
)
EQUIPMENT_TYPES: tuple[str, ...] = (
    "Bulldozer", "Backhoe", "Backhoe with Breaker", "Payloader", "Dump Truck", "Water Truck", "Concrete Paver",
    "Vibratory Roller", "Batching Plant, Concrete/ Asphalt", "Concrete Vibrator", "Screeder", "One Bagger Mixer",
    "Plate Compactor", "Welding Machine",
    "Asphalt Paver", "Asphalt Distributor", "Air Compressor", "Tandem Roller", "Pneumatic Roller",
    "Electric Generator", "Concrete Cutter", "Crawler Crane", "Submersible Pump", "Material Testing Equipment",
)
# Legend: ✓ Operational, (blank) Idle, x Breakdown, N/A Not Applicable.
EQUIPMENT_STATUSES: tuple[str, ...] = ("operational", "idle", "breakdown", "not_applicable")
# Construction Activities blocks and the number of lines printed in each.
ACTIVITY_CATEGORIES: dict[str, int] = {
    "Architectural Works": 6, "Civil/ Structural Works": 6,
    "Electrical Works": 6, "Electronic Works": 6,
    "Plumbing/ Sanitary Works": 6, "Mechanical Works": 6,
    "Accessibility Features": 5, "Interior Design Works": 5,
}
VISITOR_GENDERS: tuple[str, ...] = ("Male", "Female", "Non-Binary", "Prefer not to say")
CONCERN_LABELS: tuple[str, ...] = ("Issues/ Risk:", "Personnel/ Equipment Constraints:", "Mitigation/ Contingency:", "Comments:")

# Printed rows available on the sheet.
MAX_MANPOWER_OTHERS = 2  # "Others (Specify):" and the blank row below it
MAX_EQUIPMENT_OTHERS = 4  # "Others (Specify):" and the three blank rows below it
MAX_VISITORS = 15

# Same as REVIEW_THRESHOLD in src/lib/forms/extracted.ts: below it a value must be reviewed.
# The confidences it is compared with are the model's self-rated confidence, NOT a measured
# accuracy. The real accuracy is measured separately, by comparing the extracted values with
# the values the site engineer verified against the scan.
REVIEW_THRESHOLD = 0.8
# Confidence given to a value that failed a check (kept as read, but must be reviewed).
FLAGGED_CONFIDENCE = 0.3
MAX_TEXT = 500
MAX_LONG_TEXT = 2000
MAX_COUNT = 9999

# --- The model's answer (LangChain structured output) -------------------------------------------


class LlmValue(BaseModel):
    value: str = Field(description="The handwritten text exactly as written; empty when blank or unreadable.")
    # The model's self-rated confidence, not a measured accuracy (see REVIEW_THRESHOLD).
    confidence: float = Field(description="0 to 1: how sure you are that this value was read correctly.")


class LlmText(LlmValue):
    """A free-text value, which may also carry a suggested correction (never replacing the value)."""

    suggestion: str = Field(
        default="",
        description="Only when the written text has a spelling mistake or a construction abbreviation: the same text "
        "corrected and written out. Empty when nothing needs correcting, the text is unreadable or the meaning is unsure.",
    )


class LlmWeatherSlot(BaseModel):
    slot: str = Field(description="Hour slot: 'am-0'..'am-11' (outer circle) or 'pm-0'..'pm-11' (inner circle); 'am-7' is 7:00-8:00 A.M., 'pm-0' is 12:00-1:00 P.M.")
    condition: str = Field(description="One of: fair, cloudy, rainy_shower, heavy_rain.")
    confidence: float


class LlmManpower(BaseModel):
    role: str = Field(description="An official manpower row name, exactly as printed on the form.")
    count: LlmValue


class LlmManpowerOther(BaseModel):
    name: LlmText = Field(description="The role written under 'Others (Specify)'.")
    count: LlmValue


class LlmEquipment(BaseModel):
    equipment: str = Field(description="An official equipment row name, exactly as printed on the form.")
    status: LlmValue = Field(description="operational (✓), idle (status box left blank), breakdown (x) or not_applicable (N/A).")
    units: LlmValue


class LlmEquipmentOther(BaseModel):
    name: LlmText = Field(description="The equipment written under 'Others (Specify)'.")
    status: LlmValue
    units: LlmValue


class LlmActivity(BaseModel):
    category: str = Field(description="An official Construction Activities block name, exactly as printed.")
    text: LlmText = Field(description="One handwritten line of that block.")


class LlmVisitor(BaseModel):
    name: LlmValue
    position: LlmValue
    company: LlmValue
    gender: LlmValue = Field(description="Male, Female, Non-Binary or Prefer not to say (the ticked column), or empty.")


class LlmConcern(BaseModel):
    label: str = Field(description="One of the four Project Concerns labels, exactly as printed.")
    text: LlmText


class LlmLogbook(BaseModel):
    cl_no: LlmValue | None = None
    date: LlmValue | None = None
    # False unless the model says it saw the clock: an unseen clock is flagged for review.
    clock_found: bool = Field(default=False, description="True only if the weather clock (top right of page 1) is visible on the scan.")
    weather: list[LlmWeatherSlot] = Field(default_factory=list, description="Only the clock's hour segments that are coloured in.")
    manpower: list[LlmManpower] = Field(default_factory=list)
    manpower_others: list[LlmManpowerOther] = Field(default_factory=list)
    equipment: list[LlmEquipment] = Field(default_factory=list)
    equipment_others: list[LlmEquipmentOther] = Field(default_factory=list)
    activities: list[LlmActivity] = Field(default_factory=list)
    visitors: list[LlmVisitor] = Field(default_factory=list)
    concerns: list[LlmConcern] = Field(default_factory=list)


# --- Construction glossary (for suggestions only) ----------------------------------------------

GLOSSARY_PATH = Path(__file__).resolve().parents[1] / "resources" / "construction_glossary.csv"


def load_glossary(path: Path = GLOSSARY_PATH) -> list[tuple[str, str]]:
    """(term, meaning) pairs. Without the file there is no glossary and suggestions rely on the model alone."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        logger.warning("Construction glossary not loaded (%s); suggestions use no glossary.", error)
        return []
    lines = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    entries = []
    for row in csv.reader(lines):
        if len(row) != 2 or [cell.strip().lower() for cell in row] == ["term", "meaning"]:
            continue
        term, meaning = row[0].strip(), row[1].strip()
        if term and meaning:
            entries.append((term, meaning))
    return entries


# --- The model's instructions ----------------------------------------------------------------------


def _bullets(values) -> str:
    return "\n".join(f"- {value}" for value in values)


# What the model is given when it reads OCR text instead of the image (services/logbook_ocr.py).
OCR_SOURCE_INTRO = (
    "You are given the OCR text (Markdown, tables included) of ONE scanned, handwritten Daily Construction Logbook "
    "Sheet (form SD-ECO-ECO-008, Rev. 00), read by an OCR engine, and place what was written into the form's "
    "fields. The OCR text is your only source; it may contain misread characters, and printed form text is mixed "
    "with the handwriting. "
)
OCR_WEATHER_RULE = (
    "- weather: the weather clock is coloured in by hand, and OCR text cannot show colours. Always set clock_found "
    "to false and give no weather segments; the site engineer fills in the weather on review.\n"
)


def build_system_prompt(glossary: list[tuple[str, str]], *, source: str = "scan") -> str:
    """The reading instructions. source "scan": the model sees the image (Gemini); "ocr": it is
    given the OCR text of the scan (the weather clock's colours cannot be read from text)."""
    terms = _bullets(f"{term}: {meaning}" for term, meaning in glossary) if glossary else "(no glossary available)"
    intro = OCR_SOURCE_INTRO if source == "ocr" else (
        "You read ONE scanned, handwritten Daily Construction Logbook Sheet (form SD-ECO-ECO-008, Rev. 00) and "
        "place what was written into the form's fields. "
    )
    weather = OCR_WEATHER_RULE if source == "ocr" else (
        "- weather: the weather clock at the top right of page 1, a clock face numbered 1 to 12 with a small centre "
        "circle and two rings. The OUTER ring is A.M. and the INNER ring (between the centre circle and the middle "
        "circle) is P.M.; the centre circle is not a segment. The segment from hour h to hour h+1 is slot 'am-h' "
        "(outer ring) or 'pm-h' (inner ring); from 12 to 1 is 'am-0' or 'pm-0', from 11 to 12 is 'am-11' or 'pm-11'. "
        "Report only segments someone coloured or shaded in, with the condition of the colour: yellow = fair, "
        "green = cloudy, blue = rainy_shower, red = heavy_rain. Leave out every uncoloured segment; do not use the "
        "printed legend colour boxes or the A.M./P.M. table. Set clock_found to true when the clock is visible; "
        "when it is not, set clock_found to false and give no segments.\n"
    )
    return (
        intro
        + "You never invent, infer, correct, complete or normalize "
        "the value of a field. Copy every handwritten value exactly as written (spelling, numbers, abbreviations). "
        "Printed form labels, legends, headings and instructions are NOT values. If a field is blank, unreadable or "
        "not on the scan, leave it out (or give an empty value with a low confidence). Never fill a field from "
        "another field, from the project, from general knowledge or from what is typical on a construction site.\n"
        "Give each value a confidence from 0 to 1: high only when the handwriting clearly shows that value in that "
        "field; low when the handwriting, the table row or column, or the mark is uncertain.\n\n"
        "Fields:\n"
        "- cl_no: the number written after 'CL No:'. date: the handwritten date after 'Date:'.\n"
        + weather
        + "- manpower: the number written in the 'No.' column of an official row. Official rows:\n"
        f"{_bullets(MANPOWER_ROLES)}\n"
        "- manpower_others: roles written under 'Others (Specify):' with their number. When only a number is "
        "written there, give the number with an empty name; never guess or suggest a role that is not written.\n"
        "- equipment: official rows that have a status mark or a number of units. Status: operational (✓), "
        "breakdown (x), not_applicable (N/A), idle (status box blank but units written). Official rows:\n"
        f"{_bullets(EQUIPMENT_TYPES)}\n"
        "- equipment_others: equipment written under 'Others (Specify):' with status and units. When no name is "
        "written, leave the name empty; never guess or suggest one.\n"
        "- activities: each handwritten line of the Construction Activities blocks, one item per line, with its block:\n"
        f"{_bullets(ACTIVITY_CATEGORIES)}\n"
        "- visitors: each filled row of Visitors On-Site (name, position/designation, company, ticked gender "
        f"column: {', '.join(VISITOR_GENDERS)}). Never fill in a signature.\n"
        f"- concerns: the text written beside each Project Concerns label: {', '.join(CONCERN_LABELS)}\n\n"
        "Suggestions (only for the activities text, the concerns text and the names under 'Others (Specify)'): when "
        "the written text has a spelling mistake or a construction abbreviation, put the corrected text, with the "
        "abbreviations written out, in suggestion. The value always stays exactly as written. Keep the writer's "
        "letter case (text written in capitals stays in capitals), punctuation, '&', singular or plural and word "
        "order, and never suggest a change of only these or a rewording of correct text (for example 'Roughing Ins' "
        "stays as written). Keep the meaning; "
        "never change numbers, measurements, codes or names. Leave suggestion empty when nothing needs correcting, "
        "when the text is unreadable, or when you are not sure what was meant. Construction abbreviations used on "
        "these sites (term: meaning):\n"
        f"{terms}"
    )


SYSTEM_PROMPT = build_system_prompt(load_glossary())


class LogbookExtractionUnavailableError(RuntimeError):
    """The model could not be reached or returned an unusable answer."""


class LogbookReaderBusyError(LogbookExtractionUnavailableError):
    """Every reading model was busy (Google's 503 or 429), did not answer in time or failed, or
    there was no time left to try the next one."""


# --- Reading the scan (Gemini, one structured output call) ----------------------------------------

SCAN_MEDIA_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "pdf": "application/pdf"}
# Gemini's limit for inline file data is about 20 MB per request.
MAX_SCAN_BYTES = 18 * 1024 * 1024
SCAN_INSTRUCTION = "The scanned Daily Construction Logbook Sheet (the only source):"
WEATHER_UNREAD_LABEL = "Weather (the clock could not be read automatically)"


# The whole reading (the model, then the fallback models one after another) stays within the 5
# minutes the Next.js server waits for the upload: the model gets READING_TIMEOUT_SECONDS, each
# fallback up to FALLBACK_TIMEOUT_SECONDS of what is left of READING_BUDGET_SECONDS, and the next
# model is tried only with at least MIN_FALLBACK_SECONDS left. A busy (503/429) answer comes back in
# about a second, so several busy models cost almost nothing.
READING_TIMEOUT_SECONDS = 90.0
FALLBACK_TIMEOUT_SECONDS = 90.0
READING_BUDGET_SECONDS = 280.0
MIN_FALLBACK_SECONDS = 20.0
# A model that was busy, slow or failing is tried last for this long, so the next uploads start
# with a model that answered (it is tried first again afterwards, or as soon as it answers).
BUSY_COOLDOWN_SECONDS = 300.0


def _busy(error: BaseException) -> bool:
    """Google says the model cannot take the request now: 503 overloaded or 429 rate limit / quota."""
    if is_overloaded(error):
        return True
    inner = error.error if isinstance(error, GeminiCallError) else error
    return isinstance(inner, ResourceExhausted)


def _timed_out(error: BaseException) -> bool:
    """No answer in time: our own limit, or Google's 504 DeadlineExceeded (the request's deadline)."""
    if isinstance(error, (TimeoutError, asyncio.TimeoutError)):
        return True
    return isinstance(error, GeminiCallError) and isinstance(error.error, DeadlineExceeded)


class GeminiRestFallback:
    """A second Gemini model that reads the scan when the first is overloaded (Google's 503) or did
    not answer in time. It is
    called through the REST API (llm_service.rest_call_with_schema) so its thinking level can be
    set; the request is otherwise the same: system prompt, scan, LlmLogbook as the forced function."""

    def __init__(
        self, api_key: str, *, model: str, thinking_level: str | None = "low",
        timeout_seconds: float = FALLBACK_TIMEOUT_SECONDS, transport=None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.thinking_level = thinking_level
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    async def read(self, content: bytes, mime_type: str, *, timeout_seconds: float) -> LlmLogbook:
        parts = [{"text": SCAN_INSTRUCTION}, {"inlineData": {"mimeType": mime_type, "data": base64.b64encode(content).decode("ascii")}}]
        return await rest_call_with_schema(
            api_key=self.api_key, model=self.model, schema=LlmLogbook, system=SYSTEM_PROMPT, parts=parts,
            thinking_level=self.thinking_level, timeout_seconds=timeout_seconds, label="logbook reading (fallback)",
            transport=self.transport,
        )


class LogbookReader:
    """Reads the scanned sheet into the form's fields with Gemini: one call whose schema
    (LlmLogbook) is the one function the model must call (llm_service.call_with_schema). In
    production the model is single_attempt_chat_model() (no hidden retries).

    When a model is busy (Google's 503 or 429) or does not answer in time, the next model reads the
    scan instead: the fallbacks (LOGBOOK_FALLBACK_MODEL, a comma-separated list) one after another,
    each tried once, while time is left. A model that failed is tried last for BUSY_COOLDOWN_SECONDS,
    so the next uploads start with one that answered. When every model failed the reading ends with
    LogbookReaderBusyError ("Gemini is busy"). Any other error of the main model (unreachable, an
    answer that is not the schema) ends at once with LogbookExtractionUnavailableError, and so does
    a timeout when there is no fallback."""

    def __init__(self, llm, *, model_name: str, timeout_seconds: float = READING_TIMEOUT_SECONDS, fallback=None, fallbacks=None) -> None:
        self.llm = llm
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds
        self.fallbacks = list(fallbacks) if fallbacks is not None else ([] if fallback is None else [fallback])
        self._resting_until: dict[str, float] = {}  # model name -> time.monotonic() it is tried first again

    async def read(self, content: bytes, extension: str) -> LlmLogbook:
        answer, _ = await self.read_with_model(content, extension)
        return answer

    def _order(self) -> list:
        """The main model (None) and the fallbacks in the configured order, resting models last."""
        now = time.monotonic()
        candidates = [None, *self.fallbacks]
        resting = lambda item: self._resting_until.get(self.model_name if item is None else item.model, 0.0) > now  # noqa: E731
        return [item for item in candidates if not resting(item)] + [item for item in candidates if resting(item)]

    def _time_for_retry(self, started: float) -> bool:
        """Enough of the budget left for a second full try of the main model and then one fallback."""
        remaining = READING_BUDGET_SECONDS - (time.monotonic() - started)
        return remaining >= self.timeout_seconds + MIN_FALLBACK_SECONDS

    async def read_with_model(self, content: bytes, extension: str) -> tuple[LlmLogbook, str]:
        """The answer and the name of the model that read it (stored with the logbook)."""
        mime_type = SCAN_MEDIA_TYPES.get(extension.lower())
        if mime_type is None:
            raise LogbookExtractionUnavailableError(f"Unsupported scan type .{extension}.")
        if len(content) > MAX_SCAN_BYTES:
            raise LogbookExtractionUnavailableError("The scan is too large to send to the model.")
        # Images are sent as they are; a PDF as a PDF, which Gemini reads natively.
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=[{"type": "text", "text": SCAN_INSTRUCTION}, {"type": "media", "mime_type": mime_type, "data": content}]),
        ]
        started = time.monotonic()
        failures: list[str] = []
        last_error: BaseException | None = None
        queue = self._order()
        main_retried = False
        while queue:
            item = queue.pop(0)
            name = self.model_name if item is None else item.model
            remaining = READING_BUDGET_SECONDS - (time.monotonic() - started)
            if failures and remaining < MIN_FALLBACK_SECONDS:
                failures.append(f"no time left for {name}")
                break
            if failures:
                logger.warning("Logbook reading: %s; trying %s", failures[-1], name)
            try:
                if item is None:
                    answer = await call_with_schema(
                        self.llm, LlmLogbook, messages, options={}, timeout_seconds=min(self.timeout_seconds, remaining), label="logbook reading"
                    )
                else:
                    answer = await item.read(content, mime_type, timeout_seconds=min(item.timeout_seconds, remaining))
            except Exception as error:  # network, quota, overload, timeout or an answer that is not the schema
                last_error = error
                if item is None:
                    busy, timed_out = _busy(error), _timed_out(error)
                    if not busy and not (timed_out and self.fallbacks):
                        raise LogbookExtractionUnavailableError(str(error) or type(error).__name__) from error
                    reason = "is busy (503/429)" if busy else f"did not answer within {min(self.timeout_seconds, remaining):.0f} s"
                    # A slow main model often answers on a second try, and it reads the weather clock
                    # better than the fallbacks: one more try before them, while time is left for both.
                    if timed_out and not busy and not main_retried and self._time_for_retry(started):
                        main_retried = True
                        failures.append(f"{name} {reason}")
                        queue.insert(0, None)
                        continue
                else:
                    reason = f"failed: {error or type(error).__name__}"
                failures.append(f"{name} {reason}")
                self._resting_until[name] = time.monotonic() + BUSY_COOLDOWN_SECONDS
                continue
            self._resting_until.pop(name, None)
            if failures:
                logger.warning("Logbook reading: read by %s after: %s", name, "; ".join(failures))
            return answer, name
        if not self.fallbacks:
            failures.append("no fallback model")
        raise LogbookReaderBusyError("; ".join(failures)) from last_error


# --- Checking the answer -------------------------------------------------------------------------

_SPACES = re.compile(r"\s+")
_WHOLE_NUMBER = re.compile(r"^\d{1,4}$")
_SLOT = re.compile(r"^(am|pm)-(\d{1,2})$")
_DATE_FORMATS = (
    "%Y-%m-%d", "%B %d, %Y", "%B %d %Y", "%b %d, %Y", "%b %d %Y", "%b. %d, %Y", "%d %B %Y",
    "%m/%d/%Y", "%m-%d-%Y", "%m/%d/%y", "%m-%d-%y",
)


def _key(text: str) -> str:
    """Lenient match key for printed labels: case, spaces and punctuation are ignored."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


_ROLE_KEYS = {_key(role): role for role in MANPOWER_ROLES}
_EQUIPMENT_KEYS = {_key(name): name for name in EQUIPMENT_TYPES}
_CATEGORY_KEYS = {_key(name): name for name in ACTIVITY_CATEGORIES}
_CONCERN_KEYS = {_key(label): label for label in CONCERN_LABELS}
_GENDER_KEYS = {_key(gender): gender for gender in VISITOR_GENDERS}
_CONDITION_KEYS = {
    **{_key(key): key for key in WEATHER_CONDITIONS},
    **{_key(legend): key for key, legend in WEATHER_LEGENDS.items()},
    **{colour: key for key, colour in WEATHER_COLOURS.items()},
}
_STATUS_KEYS = {
    **{_key(status): status for status in EQUIPMENT_STATUSES},
    "na": "not_applicable", "notapplicable": "not_applicable", "✓": "operational", "check": "operational",
    "x": "breakdown", "blank": "idle",
}


def clean_text(value: Any, limit: int = MAX_TEXT) -> str:
    """Whitespace collapsed, nothing else changed (spelling and numbers stay as read)."""
    return _SPACES.sub(" ", str(value or "")).strip()[:limit]


def clean_confidence(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(number) or math.isinf(number):
        return 0.0
    return round(min(max(number, 0.0), 1.0), 3)


def _value(item: LlmValue | None, limit: int = MAX_TEXT) -> dict:
    if item is None:
        return {"value": "", "confidence": 0.0}
    return {"value": clean_text(item.value, limit), "confidence": clean_confidence(item.confidence)}


_PUNCTUATION = re.compile(r"[^\w\s]")


def _wording(text: str) -> list[str]:
    """The written words only: no letter case, spacing or punctuation, "&" read as "and", and a
    plural "s" left off ("Tie - works", "tie works" and "Tie work" are the same wording)."""
    words = _PUNCTUATION.sub(" ", text.casefold().replace("&", " and ")).split()
    return [word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word for word in words]


def same_but_case(first: str, second: str) -> bool:
    """The same wording (_wording): a suggestion that only changes letter case, spacing,
    punctuation, "&"/"and" or singular/plural is no correction."""
    return _wording(first) == _wording(second)


_LETTER = re.compile(r"[^\W\d_]")


def has_letters(text: str) -> bool:
    """Some written word: a value of only numbers or marks cannot be misspelt."""
    return _LETTER.search(text) is not None


def _with_suggestion(field: dict, suggestion: Any, limit: int) -> dict:
    """The field with a suggestion, kept only when the value has words in it and the suggestion
    changes a word (a misspelling or an abbreviation written out). "TILE WORKS" -> "Tile Works",
    "tie - works" -> "Tie works", "wire & wiring" -> "wire and wiring" and "Scaffoldings" ->
    "Scaffolding" are no corrections, and "12" has nothing to correct."""
    suggested = clean_text(suggestion, limit)
    if has_letters(field["value"]) and suggested and not same_but_case(suggested, field["value"]):
        return {**field, "suggestion": suggested}
    return {"value": field["value"], "confidence": field["confidence"]}


def _text(item: LlmText | None, limit: int = MAX_TEXT) -> dict:
    """A free-text value as read, with the model's suggested correction (if any) beside it."""
    field = _value(item, limit)
    return _with_suggestion(field, item.suggestion if item is not None else "", limit)


def _other_name(item: LlmText | None) -> dict:
    """A role or equipment name under 'Others (Specify)'. A "name" of only numbers is the number
    column read as the name: no name was written, so it is left empty (and flagged) with no suggestion."""
    name = _text(item, 100)
    return name if has_letters(name["value"]) else {"value": "", "confidence": 0.0}


def _flag(field: dict, cap: float = FLAGGED_CONFIDENCE) -> dict:
    return {**field, "confidence": min(field["confidence"], cap)}


def parse_written_date(text: str) -> date | None:
    cleaned = clean_text(text).replace(",", ", ").replace("  ", " ").replace(" ,", ",")
    for candidate in {cleaned, clean_text(text)}:
        for pattern in _DATE_FORMATS:
            try:
                return datetime.strptime(candidate, pattern).date()
            except ValueError:
                continue
    return None


def _count(field: dict, where: str, issues: list[str]) -> dict:
    """A count or number of units: a whole number, kept as read. Anything else is flagged."""
    if field["value"] and not (_WHOLE_NUMBER.fullmatch(field["value"]) and int(field["value"]) <= MAX_COUNT):
        issues.append(f"{where}: '{field['value']}' is not a whole number; flagged for review.")
        return _flag(field)
    return field


def _status(item: LlmValue, where: str, issues: list[str]) -> dict:
    field = _value(item, 40)
    if not field["value"]:
        return {"value": "idle", "confidence": field["confidence"]}  # a blank status box means idle
    status = _STATUS_KEYS.get(_key(field["value"])) or _STATUS_KEYS.get(field["value"].strip().lower())
    if status is None:
        issues.append(f"{where}: status '{field['value']}' is not on the legend; left blank for review.")
        return {"value": "idle", "confidence": 0.0}
    return {"value": status, "confidence": field["confidence"]}


def empty_logbook_data() -> dict:
    """A logbook with nothing read (the LogbookData shape)."""
    return {
        "clNo": {"value": "", "confidence": 0.0},
        "date": {"value": "", "confidence": 0.0},
        "weather": {},
        "weatherConfidence": {},
        "manpower": {},
        "manpowerOthers": [],
        "equipment": {},
        "equipmentOthers": [],
        "activities": {},
        "visitors": [],
        "concerns": {},
    }


def validate_extraction(answer: LlmLogbook, *, log_date: date) -> tuple[dict, list[str]]:
    """The model's answer as LogbookData, plus a note for every value dropped or flagged.

    When the model did not see the weather clock, the weather is left empty and marked
    "weatherUnread", which the site engineer must clear before verifying.
    """
    data = empty_logbook_data()
    issues: list[str] = []
    weather = answer.weather
    if not answer.clock_found:
        data["weatherUnread"] = True
        issues.append("Weather: the clock was not found on the scan; left empty for review.")
        weather = []

    data["clNo"] = _value(answer.cl_no, 50)
    written = _value(answer.date, 100)
    if written["value"]:
        parsed = parse_written_date(written["value"])
        if parsed is None:
            issues.append(f"Date: '{written['value']}' could not be read as a date; flagged for review.")
            written = _flag(written)
        elif parsed != log_date:
            issues.append(
                f"Date: the date read from the scan ({parsed.isoformat()}) differs from the log date entered "
                f"({log_date.isoformat()}); flagged for review."
            )
            written = _flag(written)
    data["date"] = written

    for item in weather:
        slot = clean_text(item.slot, 10).lower()
        match = _SLOT.fullmatch(slot)
        condition = _CONDITION_KEYS.get(_key(item.condition))
        if match is None or int(match.group(2)) > 11:
            issues.append(f"Weather: '{slot}' is not an hour slot of the weather clock; dropped.")
            continue
        slot = f"{match.group(1)}-{int(match.group(2))}"
        if condition is None:
            issues.append(f"Weather {slot}: '{clean_text(item.condition, 40)}' is not a legend condition; dropped.")
            continue
        confidence = clean_confidence(item.confidence)
        if slot in data["weather"]:
            if data["weather"][slot] != condition:
                issues.append(f"Weather {slot}: read as two different conditions; flagged for review.")
                data["weatherConfidence"][slot] = min(data["weatherConfidence"][slot], FLAGGED_CONFIDENCE)
            continue
        data["weather"][slot] = condition
        data["weatherConfidence"][slot] = confidence

    for item in answer.manpower:
        role = _ROLE_KEYS.get(_key(item.role))
        count = _value(item.count, 20)
        if role is None:
            issues.append(f"Manpower: '{clean_text(item.role, 80)}' is not an official manpower row; dropped.")
            continue
        if not count["value"]:
            continue
        if role in data["manpower"]:
            issues.append(f"Manpower {role}: read more than once; the first value is kept and flagged for review.")
            data["manpower"][role] = _flag(data["manpower"][role])
            continue
        data["manpower"][role] = _count(count, f"Manpower {role}", issues)

    for item in answer.manpower_others:
        name, count = _other_name(item.name), _value(item.count, 20)
        if not name["value"] and not count["value"]:
            continue
        if len(data["manpowerOthers"]) >= MAX_MANPOWER_OTHERS:
            issues.append(f"Manpower others: the form has {MAX_MANPOWER_OTHERS} rows; '{name['value']}' dropped.")
            continue
        if not name["value"]:
            issues.append("Manpower others: a number was read without a role; flagged for review.")
            name = {"value": "", "confidence": 0.0}
        data["manpowerOthers"].append({"name": name, "count": _count(count, f"Manpower others ({name['value'] or 'no role'})", issues)})

    for item in answer.equipment:
        name = _EQUIPMENT_KEYS.get(_key(item.equipment))
        if name is None:
            issues.append(f"Equipment: '{clean_text(item.equipment, 80)}' is not an official equipment row; dropped.")
            continue
        units = _value(item.units, 20)
        if not units["value"] and not clean_text(item.status.value):
            continue  # an empty printed row
        if name in data["equipment"]:
            issues.append(f"Equipment {name}: read more than once; the first value is kept and flagged for review.")
            row = data["equipment"][name]
            data["equipment"][name] = {"status": _flag(row["status"]), "units": _flag(row["units"])}
            continue
        data["equipment"][name] = {
            "status": _status(item.status, f"Equipment {name}", issues),
            "units": _count(units, f"Equipment {name} (units)", issues),
        }

    for item in answer.equipment_others:
        name, units = _other_name(item.name), _value(item.units, 20)
        if not name["value"] and not units["value"] and not clean_text(item.status.value):
            continue
        if len(data["equipmentOthers"]) >= MAX_EQUIPMENT_OTHERS:
            issues.append(f"Equipment others: the form has {MAX_EQUIPMENT_OTHERS} rows; '{name['value']}' dropped.")
            continue
        label = f"Equipment others ({name['value'] or 'no name'})"
        if not name["value"]:
            issues.append("Equipment others: a status or number was read without the equipment name; flagged for review.")
            name = {"value": "", "confidence": 0.0}
        data["equipmentOthers"].append(
            {"name": name, "status": _status(item.status, label, issues), "units": _count(units, f"{label} (units)", issues)}
        )

    for item in answer.activities:
        category = _CATEGORY_KEYS.get(_key(item.category))
        line = _text(item.text)
        if category is None:
            issues.append(f"Activities: '{clean_text(item.category, 80)}' is not a Construction Activities block; '{line['value']}' dropped.")
            continue
        if not line["value"]:
            continue
        lines = data["activities"].setdefault(category, [])
        if len(lines) >= ACTIVITY_CATEGORIES[category]:
            issues.append(f"{category}: the form has {ACTIVITY_CATEGORIES[category]} lines; '{line['value']}' dropped.")
            continue
        lines.append(line)

    for item in answer.visitors:
        visitor = {field: _value(getattr(item, field), 150) for field in ("name", "position", "company")}
        gender = _value(item.gender, 40)
        if gender["value"]:
            known = _GENDER_KEYS.get(_key(gender["value"]))
            if known is None:
                issues.append(f"Visitor {visitor['name']['value'] or '(no name)'}: gender '{gender['value']}' is not a form column; left blank for review.")
                gender = {"value": "", "confidence": 0.0}
            else:
                gender = {"value": known, "confidence": gender["confidence"]}
        visitor["gender"] = gender
        if not any(field["value"] for field in visitor.values()):
            continue
        if len(data["visitors"]) >= MAX_VISITORS:
            issues.append(f"Visitors: the form has {MAX_VISITORS} rows; '{visitor['name']['value']}' dropped.")
            continue
        data["visitors"].append(visitor)

    for item in answer.concerns:
        label = _CONCERN_KEYS.get(_key(item.label))
        text = _text(item.text, MAX_LONG_TEXT)
        if label is None:
            issues.append(f"Project concerns: '{clean_text(item.label, 80)}' is not a form label; dropped.")
            continue
        if not text["value"]:
            continue
        if label in data["concerns"]:
            first = data["concerns"][label]
            joined = {"value": f"{first['value']} {text['value']}"[:MAX_LONG_TEXT], "confidence": first["confidence"]}
            if "suggestion" in first or "suggestion" in text:
                suggested = f"{first.get('suggestion', first['value'])} {text.get('suggestion', text['value'])}"
                joined = _with_suggestion(joined, suggested, MAX_LONG_TEXT)
            data["concerns"][label] = _flag(joined)
            issues.append(f"Project concerns {label}: read in several parts; joined and flagged for review.")
            continue
        data["concerns"][label] = text

    return data, issues


# --- Values typed by the site engineer (review) ----------------------------------------------------


class LogbookDataError(ValueError):
    """Reviewed data that does not fit the official form."""


def _typed_value(raw: Any, where: str, limit: int = MAX_TEXT, *, suggestion: bool = False) -> dict:
    """suggestion: True for the free-text fields, which may keep a not yet accepted suggestion."""
    allowed = {"value", "confidence", "suggestion"} if suggestion else {"value", "confidence"}
    if not isinstance(raw, dict) or set(raw) - allowed:
        raise LogbookDataError(f"{where}: expected a value and a confidence.")
    value = raw.get("value", "")
    if not isinstance(value, str):
        raise LogbookDataError(f"{where}: the value must be text.")
    if len(value.strip()) > limit:
        raise LogbookDataError(f"{where}: the value is too long ({limit} characters at most).")
    confidence = raw.get("confidence", 0)
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        raise LogbookDataError(f"{where}: the confidence must be a number from 0 to 1.")
    field = {"value": clean_text(value, limit), "confidence": round(float(confidence), 3)}
    suggested = raw.get("suggestion", "")
    if not isinstance(suggested, str) or len(suggested.strip()) > limit:
        raise LogbookDataError(f"{where}: the suggestion must be text of at most {limit} characters.")
    return _with_suggestion(field, suggested, limit)


def _typed_count(raw: Any, where: str) -> dict:
    field = _typed_value(raw, where, 20)
    if field["value"] and not (_WHOLE_NUMBER.fullmatch(field["value"]) and int(field["value"]) <= MAX_COUNT):
        raise LogbookDataError(f"{where}: enter a whole number (0 to {MAX_COUNT}) or leave it empty.")
    return field


def _typed_status(raw: Any, where: str) -> dict:
    field = _typed_value(raw, where, 40)
    if field["value"] not in EQUIPMENT_STATUSES:
        raise LogbookDataError(f"{where}: choose operational, idle, breakdown or not applicable.")
    return field


def _mapping(raw: Any, where: str) -> dict:
    if not isinstance(raw, dict):
        raise LogbookDataError(f"{where}: expected a list of fields.")
    return raw


def _sequence(raw: Any, where: str, limit: int) -> list:
    if not isinstance(raw, list):
        raise LogbookDataError(f"{where}: expected a list.")
    if len(raw) > limit:
        raise LogbookDataError(f"{where}: the form has {limit} rows at most.")
    return raw


def validate_reviewed_data(raw: Any, *, log_date: date) -> dict:
    """Strict check of the values the site engineer saved: only the form's own fields are accepted."""
    body = _mapping(raw, "Logbook")
    allowed = set(empty_logbook_data()) | {"weatherUnread"}
    unknown = sorted(set(body) - allowed)
    if unknown:
        raise LogbookDataError(f"Unknown logbook fields: {', '.join(unknown)}.")
    data = empty_logbook_data()
    data["clNo"] = _typed_value(body.get("clNo", {"value": "", "confidence": 0}), "CL No.", 50)
    data["date"] = _typed_value(body.get("date", {"value": "", "confidence": 0}), "Date", 100)
    if data["date"]["value"] and data["date"]["confidence"] >= REVIEW_THRESHOLD:
        parsed = parse_written_date(data["date"]["value"])
        if parsed is not None and parsed != log_date:
            raise LogbookDataError(
                f"Date: {data['date']['value']} is not the log date of this logbook ({log_date.isoformat()})."
            )

    unread = body.get("weatherUnread", False)
    if not isinstance(unread, bool):
        raise LogbookDataError("Weather: weatherUnread must be true or false.")
    if unread:
        data["weatherUnread"] = True
    weather = _mapping(body.get("weather", {}), "Weather")
    confidences = _mapping(body.get("weatherConfidence", {}), "Weather confidence")
    for slot, condition in weather.items():
        if slot not in WEATHER_SLOTS:
            raise LogbookDataError(f"Weather: '{slot}' is not an hour slot of the weather clock.")
        if condition not in WEATHER_CONDITIONS:
            raise LogbookDataError(f"Weather {slot}: choose fair, cloudy, rainy shower or heavy rain.")
        data["weather"][slot] = condition
        data["weatherConfidence"][slot] = _typed_value({"value": "", "confidence": confidences.get(slot, 1)}, f"Weather {slot}")["confidence"]

    for role, count in _mapping(body.get("manpower", {}), "Manpower").items():
        if role not in MANPOWER_ROLES:
            raise LogbookDataError(f"Manpower: '{role}' is not an official manpower row.")
        field = _typed_count(count, f"Manpower {role}")
        if field["value"]:
            data["manpower"][role] = field
    for index, row in enumerate(_sequence(body.get("manpowerOthers", []), "Manpower others", MAX_MANPOWER_OTHERS), start=1):
        row = _mapping(row, f"Manpower others row {index}")
        name = _typed_value(row.get("name"), f"Manpower others row {index} (role)", 100, suggestion=True)
        count = _typed_count(row.get("count"), f"Manpower others row {index} (number)")
        if name["value"] or count["value"]:
            data["manpowerOthers"].append({"name": name, "count": count})

    for name, row in _mapping(body.get("equipment", {}), "Equipment").items():
        if name not in EQUIPMENT_TYPES:
            raise LogbookDataError(f"Equipment: '{name}' is not an official equipment row.")
        row = _mapping(row, f"Equipment {name}")
        data["equipment"][name] = {
            "status": _typed_status(row.get("status"), f"Equipment {name} (status)"),
            "units": _typed_count(row.get("units"), f"Equipment {name} (units)"),
        }
    for index, row in enumerate(_sequence(body.get("equipmentOthers", []), "Equipment others", MAX_EQUIPMENT_OTHERS), start=1):
        row = _mapping(row, f"Equipment others row {index}")
        item = {
            "name": _typed_value(row.get("name"), f"Equipment others row {index} (name)", 100, suggestion=True),
            "status": _typed_status(row.get("status"), f"Equipment others row {index} (status)"),
            "units": _typed_count(row.get("units"), f"Equipment others row {index} (units)"),
        }
        if item["name"]["value"] or item["units"]["value"]:
            data["equipmentOthers"].append(item)

    for category, lines in _mapping(body.get("activities", {}), "Activities").items():
        if category not in ACTIVITY_CATEGORIES:
            raise LogbookDataError(f"Activities: '{category}' is not a Construction Activities block.")
        kept = [
            field
            for index, line in enumerate(_sequence(lines, category, ACTIVITY_CATEGORIES[category]), start=1)
            if (field := _typed_value(line, f"{category}, line {index}", suggestion=True))["value"]
        ]
        if kept:
            data["activities"][category] = kept

    for index, row in enumerate(_sequence(body.get("visitors", []), "Visitors", MAX_VISITORS), start=1):
        row = _mapping(row, f"Visitor {index}")
        visitor = {field: _typed_value(row.get(field), f"Visitor {index} ({field})", 150) for field in ("name", "position", "company")}
        gender = _typed_value(row.get("gender"), f"Visitor {index} (gender)", 40)
        if gender["value"] and gender["value"] not in VISITOR_GENDERS:
            raise LogbookDataError(f"Visitor {index}: choose a gender column of the form or leave it empty.")
        visitor["gender"] = gender
        if any(field["value"] for field in visitor.values()):
            data["visitors"].append(visitor)

    for label, text in _mapping(body.get("concerns", {}), "Project concerns").items():
        if label not in CONCERN_LABELS:
            raise LogbookDataError(f"Project concerns: '{label}' is not a form label.")
        field = _typed_value(text, label.rstrip(":"), MAX_LONG_TEXT, suggestion=True)
        if field["value"]:
            data["concerns"][label] = field
    return data


def without_suggestions(data: Any) -> Any:
    """The data with every suggestion removed: verified values are only what the site engineer kept.
    (The suggestions stay in the extracted data, so accepted and rejected ones can be counted.)"""
    if isinstance(data, dict):
        return {key: without_suggestions(value) for key, value in data.items() if key != "suggestion"}
    if isinstance(data, list):
        return [without_suggestions(item) for item in data]
    return data


def values_needing_review(data: dict) -> list[str]:
    """Labels of the values still below REVIEW_THRESHOLD (they block verification)."""
    pending: list[str] = []

    def check(label: str, field: dict | None) -> None:
        if field is not None and field.get("confidence", 0) < REVIEW_THRESHOLD:
            pending.append(label)

    check("CL No.", data.get("clNo"))
    check("Date", data.get("date"))
    if data.get("weatherUnread"):
        pending.append(WEATHER_UNREAD_LABEL)
    for slot, confidence in data.get("weatherConfidence", {}).items():
        if slot in data.get("weather", {}) and confidence < REVIEW_THRESHOLD:
            pending.append(f"Weather {slot}")
    for role, field in data.get("manpower", {}).items():
        check(f"Manpower {role}", field)
    for index, row in enumerate(data.get("manpowerOthers", []), start=1):
        check(f"Manpower others row {index} (role)", row["name"])
        check(f"Manpower others row {index} (number)", row["count"])
    for name, row in data.get("equipment", {}).items():
        check(f"Equipment {name} (status)", row["status"])
        check(f"Equipment {name} (units)", row["units"])
    for index, row in enumerate(data.get("equipmentOthers", []), start=1):
        for field in ("name", "status", "units"):
            check(f"Equipment others row {index} ({field})", row[field])
    for category, lines in data.get("activities", {}).items():
        for index, line in enumerate(lines, start=1):
            check(f"{category}, line {index}", line)
    for index, visitor in enumerate(data.get("visitors", []), start=1):
        for field in ("name", "position", "company", "gender"):
            if visitor[field]["value"] or field == "name":
                check(f"Visitor {index} ({field})", visitor[field])
    for label, field in data.get("concerns", {}).items():
        check(label.rstrip(":"), field)
    return pending
