"""Daily Construction Logbook Sheet: OCR first, then the LLM places the text into the form's fields.

1. DeepSeek-OCR reads the scan. It runs on this computer as its own small service
   (ocr_service/deepseek_ocr_server.py, started outside Docker with the Python environment that has
   PyTorch and the downloaded model), reached at DEEPSEEK_OCR_URL.
2. When DeepSeek-OCR is not running, fails, returns no text or takes longer than
   DEEPSEEK_OCR_TIMEOUT_SECONDS, the next engine of LOGBOOK_OCR_ENGINES reads the scan instead:
   Gemini (GEMINI_OCR_MODEL, transcription only) by default, or Mistral OCR (MISTRAL_API_KEY).
3. The OCR text goes to the LLM on Groq (GROQ_MODEL, openai/gpt-oss-120b), whose answer is forced to
   the form's schema (LlmLogbook, the same as the Gemini reader): the values as read, a confidence
   for each, and a suggested correction for the free-text values (spelling, construction
   abbreviations written out, from resources/construction_glossary.csv).

The answer then goes through the same checks as before (logbook_extraction.validate_extraction).
OCR text has no colours, so the weather clock is never filled in automatically: the site engineer
fills in the weather on review (the logbook cannot be verified before that).
"""

import base64
import json
import logging
import time

import httpx
from langchain_core.utils.function_calling import convert_to_openai_tool

from rag_backend.services.logbook_extraction import (
    MAX_SCAN_BYTES,
    SCAN_MEDIA_TYPES,
    LlmLogbook,
    LogbookExtractionUnavailableError,
    build_system_prompt,
    load_glossary,
)

logger = logging.getLogger(__name__)

OCR_SYSTEM_PROMPT = build_system_prompt(load_glossary(), source="ocr")
OCR_TEXT_INSTRUCTION = "The OCR text of the scanned Daily Construction Logbook Sheet (the only source):"

MISTRAL_OCR_URL = "https://api.mistral.ai/v1/ocr"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"
# Gemini's OpenAI-compatible chat API (same request and answer shape; GOOGLE_API_KEY as the Bearer key).
GEMINI_OPENAI_CHAT_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
# Each cloud OCR call and the Groq call get this long; with DeepSeek's limit the whole reading stays
# within the 5 minutes the Next.js server waits for the upload.
MISTRAL_TIMEOUT_SECONDS = 60.0
GEMINI_OCR_TIMEOUT_SECONDS = 80.0
GROQ_TIMEOUT_SECONDS = 70.0
# Gemini as a plain OCR engine: copy the text, nothing else (the LLM on Groq fills in the form).
GEMINI_OCR_PROMPT = (
    "Transcribe this scanned, handwritten Daily Construction Logbook Sheet into Markdown text. Copy every printed "
    "label and every handwritten entry exactly as written, keeping the spelling, numbers and abbreviations; do not "
    "correct, complete or interpret anything. Keep each table as a Markdown table with its rows and columns, "
    "including tick marks (✓), crosses (x) and N/A in the cell where they are. Write [illegible] for writing you "
    "cannot read. Start each page with '--- Page n ---'. Return only the transcription."
)
# OCR text longer than this is cut (a logbook is two pages; far more means the OCR went wrong).
MAX_OCR_CHARACTERS = 40_000


class OcrUnavailableError(RuntimeError):
    """One OCR engine could not read the scan (not running, refused, too slow or no text)."""


def _error_text(response: httpx.Response) -> str:
    return f"HTTP {response.status_code}: {response.text[:300]}"


class DeepSeekOcrClient:
    """The local DeepSeek-OCR service (ocr_service/deepseek_ocr_server.py)."""

    name = "DeepSeek-OCR"

    def __init__(self, base_url: str, *, timeout_seconds: float, token: str | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.token = token

    async def read(self, content: bytes, extension: str) -> str:
        headers = {"Content-Type": "application/octet-stream"}
        if self.token:
            headers["X-OCR-Token"] = self.token
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(f"{self.base_url}/ocr", params={"ext": extension}, content=content, headers=headers)
        except httpx.TimeoutException as error:
            raise OcrUnavailableError(f"no answer within {self.timeout_seconds:.0f} s") from error
        except httpx.HTTPError as error:
            raise OcrUnavailableError(f"not reachable at {self.base_url} ({type(error).__name__})") from error
        if response.status_code != 200:
            raise OcrUnavailableError(_error_text(response))
        text = str(response.json().get("text") or "").strip()
        if not text:
            raise OcrUnavailableError("no text read")
        return text


class MistralOcrClient:
    """Mistral OCR (POST /v1/ocr): an image or a PDF as a data URL, Markdown text per page."""

    name = "Mistral OCR"

    def __init__(self, api_key: str | None, *, model: str, timeout_seconds: float = MISTRAL_TIMEOUT_SECONDS) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds

    async def read(self, content: bytes, extension: str) -> str:
        if not self.api_key:
            raise OcrUnavailableError("MISTRAL_API_KEY is not set")
        mime_type = SCAN_MEDIA_TYPES[extension]
        data_url = f"data:{mime_type};base64,{base64.b64encode(content).decode('ascii')}"
        document = (
            {"type": "document_url", "document_url": data_url}
            if extension == "pdf"
            else {"type": "image_url", "image_url": data_url}
        )
        body = {"model": self.model, "document": document, "include_image_base64": False}
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(MISTRAL_OCR_URL, json=body, headers={"Authorization": f"Bearer {self.api_key}"})
        except httpx.TimeoutException as error:
            raise OcrUnavailableError(f"no answer within {self.timeout_seconds:.0f} s") from error
        except httpx.HTTPError as error:
            raise OcrUnavailableError(f"not reachable ({type(error).__name__})") from error
        if response.status_code != 200:
            raise OcrUnavailableError(_error_text(response))
        pages = response.json().get("pages") or []
        text = "\n\n".join(
            f"--- Page {index} ---\n{str(page.get('markdown') or '').strip()}" for index, page in enumerate(pages, start=1)
        ).strip()
        if not any(str(page.get("markdown") or "").strip() for page in pages):
            raise OcrUnavailableError("no text read")
        return text


class GeminiOcrClient:
    """Gemini used as an OCR engine only (generateContent with the scan inline): it transcribes the
    scan to Markdown text, which the LLM on Groq then places into the form's fields."""

    def __init__(self, api_key: str | None, *, model: str, timeout_seconds: float = GEMINI_OCR_TIMEOUT_SECONDS) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.name = model  # e.g. "gemini-3.8-flash" (one engine per configured model)

    async def read(self, content: bytes, extension: str) -> str:
        if not self.api_key:
            raise OcrUnavailableError("GOOGLE_API_KEY is not set")
        body = {
            "contents": [{
                "role": "user",
                "parts": [
                    {"text": GEMINI_OCR_PROMPT},
                    {"inline_data": {"mime_type": SCAN_MEDIA_TYPES[extension], "data": base64.b64encode(content).decode("ascii")}},
                ],
            }],
            "generationConfig": {"temperature": 0},
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(GEMINI_URL.format(model=self.model), json=body, headers={"x-goog-api-key": self.api_key})
        except httpx.TimeoutException as error:
            raise OcrUnavailableError(f"no answer within {self.timeout_seconds:.0f} s") from error
        except httpx.HTTPError as error:
            raise OcrUnavailableError(f"not reachable ({type(error).__name__})") from error
        if response.status_code != 200:
            raise OcrUnavailableError(_error_text(response))
        try:
            parts = response.json()["candidates"][0]["content"]["parts"]
        except (KeyError, IndexError, TypeError, ValueError):
            raise OcrUnavailableError(f"no text read: {response.text[:200]}") from None
        # Thinking models may add "thought" parts: only the answer's text is the transcription.
        text = "".join(str(part.get("text") or "") for part in parts if isinstance(part, dict) and not part.get("thought")).strip()
        if not text:
            raise OcrUnavailableError("no text read")
        return text


class LlmLogbookStructurer:
    """The LLM that places the OCR text into the form, through an OpenAI-compatible chat API (Groq or
    OpenAI): one call whose answer must be a call of the LlmLogbook function (tool_choice forces
    it), so the answer is always the form's schema."""

    def __init__(self, api_key: str | None, *, model: str, url: str = GROQ_CHAT_URL, provider: str = "Groq",
                 key_name: str = "GROQ_API_KEY", reasoning_effort: str | None = "medium",
                 temperature: float | None = 0.1, timeout_seconds: float = GROQ_TIMEOUT_SECONDS) -> None:
        self.api_key = api_key
        self.model = model
        self.url = url
        self.provider = provider
        self.key_name = key_name
        self.reasoning_effort = reasoning_effort
        self.temperature = temperature  # None: not sent (OpenAI reasoning models accept only the default)
        self.timeout_seconds = timeout_seconds
        self.tool = convert_to_openai_tool(LlmLogbook)

    async def structure(self, ocr_text: str) -> LlmLogbook:
        label = f"{self.provider} {self.model}"
        if not self.api_key:
            raise LogbookExtractionUnavailableError(f"{self.key_name} is not set")
        name = self.tool["function"]["name"]
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": OCR_SYSTEM_PROMPT},
                {"role": "user", "content": f"{OCR_TEXT_INSTRUCTION}\n\n{ocr_text[:MAX_OCR_CHARACTERS]}"},
            ],
            "tools": [self.tool],
            "tool_choice": {"type": "function", "function": {"name": name}},
        }
        if self.temperature is not None:
            body["temperature"] = self.temperature
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(self.url, json=body, headers={"Authorization": f"Bearer {self.api_key}"})
        except httpx.HTTPError as error:
            raise LogbookExtractionUnavailableError(f"{label}: {type(error).__name__}") from error
        if response.status_code != 200:
            raise LogbookExtractionUnavailableError(f"{label}: {_error_text(response)}")
        try:
            message = response.json()["choices"][0]["message"]
            call = next(call for call in message.get("tool_calls") or [] if call["function"]["name"] == name)
            return LlmLogbook.model_validate(json.loads(call["function"]["arguments"]))
        except (KeyError, IndexError, StopIteration, ValueError, TypeError) as error:
            logger.warning("%s: no answer in the schema %s: %r", label, name, response.text[:300])
            raise LogbookExtractionUnavailableError(f"{label}: the answer was not the form's schema") from error


GroqLogbookStructurer = LlmLogbookStructurer  # the defaults are Groq's


class OcrLogbookReader:
    """Same interface as logbook_extraction.LogbookReader (read() and model_name), so the upload
    route works with either. The OCR engines are tried in order; the first text read is used."""

    def __init__(self, engines: list, structurer: LlmLogbookStructurer) -> None:
        self.engines = engines
        self.structurer = structurer
        # Stored with each logbook (daily_logbooks.extraction_model, at most 100 characters).
        self.model_name = f"{' / '.join(engine.name for engine in engines)} + {structurer.model}"[:100]

    async def read_text(self, content: bytes, extension: str) -> tuple[str, str]:
        """(OCR text, engine name) from the first engine that reads the scan."""
        failures = []
        for engine in self.engines:
            started = time.monotonic()
            try:
                text = await engine.read(content, extension)
            except OcrUnavailableError as error:
                logger.warning("Logbook OCR: %s unavailable (%s); trying the next engine.", engine.name, error)
                failures.append(f"{engine.name}: {error}")
                continue
            logger.info("Logbook OCR: read by %s in %.1f s (%d characters).", engine.name, time.monotonic() - started, len(text))
            return text, engine.name
        raise LogbookExtractionUnavailableError("No OCR engine could read the scan. " + "; ".join(failures))

    async def read(self, content: bytes, extension: str) -> LlmLogbook:
        extension = extension.lower()
        if extension not in SCAN_MEDIA_TYPES:
            raise LogbookExtractionUnavailableError(f"Unsupported scan type .{extension}.")
        if len(content) > MAX_SCAN_BYTES:
            raise LogbookExtractionUnavailableError("The scan is too large to read.")
        text, _engine = await self.read_text(content, extension)
        answer = await self.structurer.structure(text)
        # OCR text has no colours: the weather is never taken from it (the reviewer fills it in).
        return answer.model_copy(update={"clock_found": False, "weather": []})


def build_ocr_logbook_reader(settings) -> OcrLogbookReader:
    """The engines of LOGBOOK_OCR_ENGINES in order (default: deepseek, then gemini: one engine per
    GEMINI_OCR_MODEL model), and the LLM of LOGBOOK_LLM_PROVIDER."""
    factories = {
        "deepseek": lambda: [DeepSeekOcrClient(settings.deepseek_ocr_url, timeout_seconds=settings.deepseek_ocr_timeout_seconds, token=settings.api_key)],
        "gemini": lambda: [GeminiOcrClient(settings.google_api_key, model=model) for model in settings.gemini_ocr_model_list],
        "mistral": lambda: [MistralOcrClient(settings.mistral_api_key, model=settings.mistral_ocr_model)],
    }
    engines = [engine for name in settings.logbook_ocr_engine_list for engine in factories[name]()]
    if settings.logbook_llm_provider == "openai":
        structurer = LlmLogbookStructurer(
            settings.openai_api_key, model=settings.openai_model, url=OPENAI_CHAT_URL, provider="OpenAI",
            key_name="OPENAI_API_KEY", reasoning_effort=settings.openai_reasoning_effort, temperature=None,
        )
    elif settings.logbook_llm_provider == "gemini":
        structurer = LlmLogbookStructurer(
            settings.google_api_key, model=settings.logbook_gemini_llm_model, url=GEMINI_OPENAI_CHAT_URL, provider="Gemini",
            key_name="GOOGLE_API_KEY", reasoning_effort="low", temperature=0.1,
        )
    else:
        structurer = LlmLogbookStructurer(settings.groq_api_key, model=settings.groq_model, reasoning_effort=settings.groq_reasoning_effort)
    return OcrLogbookReader(engines, structurer)
