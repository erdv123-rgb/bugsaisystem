"""Daily Logbook reading with OCR + LLM (services/logbook_ocr.py): DeepSeek-OCR first, Mistral OCR as
the fallback, then the LLM on Groq forced to the form's schema. No real service is called: every
HTTP request goes to an httpx.MockTransport."""

import json

import httpx
import pytest

from rag_backend.config.settings import get_settings
from rag_backend.services import logbook_ocr
from rag_backend.services.logbook_extraction import SYSTEM_PROMPT, LlmLogbook, LogbookExtractionUnavailableError
from rag_backend.services.logbook_ocr import (
    OCR_SYSTEM_PROMPT,
    DeepSeekOcrClient,
    GeminiOcrClient,
    GroqLogbookStructurer,
    MistralOcrClient,
    OcrLogbookReader,
    OcrUnavailableError,
    build_ocr_logbook_reader,
)
from test_daily_logbooks import PDF, PNG, sample_answer


REAL_ASYNC_CLIENT = httpx.AsyncClient


def route(monkeypatch, handler):
    """Every httpx.AsyncClient made by logbook_ocr sends its requests to handler (may be called again
    in the same test to change the handler)."""
    monkeypatch.setattr(
        logbook_ocr.httpx, "AsyncClient", lambda **kwargs: REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler), **kwargs)
    )


def groq_reply(answer: LlmLogbook) -> dict:
    arguments = json.dumps(answer.model_dump(mode="json"))
    return {"choices": [{"message": {"tool_calls": [{"type": "function", "function": {"name": "LlmLogbook", "arguments": arguments}}]}}]}


class FakeEngine:
    def __init__(self, name: str, text: str | None = None, error: str | None = None) -> None:
        self.name, self.text, self.error, self.calls = name, text, error, 0

    async def read(self, content: bytes, extension: str) -> str:
        self.calls += 1
        if self.error:
            raise OcrUnavailableError(self.error)
        return self.text


class FakeStructurer:
    model = "openai/gpt-oss-120b"

    def __init__(self) -> None:
        self.texts: list[str] = []

    async def structure(self, ocr_text: str) -> LlmLogbook:
        self.texts.append(ocr_text)
        return sample_answer()


async def test_deepseek_text_is_used_and_mistral_is_not_called():
    deepseek, mistral, structurer = FakeEngine("DeepSeek-OCR", "CL No: 0045"), FakeEngine("Mistral OCR", "other"), FakeStructurer()
    answer = await OcrLogbookReader([deepseek, mistral], structurer).read(PNG, "PNG")
    assert structurer.texts == ["CL No: 0045"]
    assert mistral.calls == 0
    # OCR text has no colours: the weather clock is always left to the reviewer.
    assert answer.clock_found is False and answer.weather == []
    assert answer.cl_no == sample_answer().cl_no


async def test_mistral_reads_the_scan_when_deepseek_is_unavailable():
    deepseek, mistral, structurer = FakeEngine("DeepSeek-OCR", error="no answer within 150 s"), FakeEngine("Mistral OCR", "from mistral"), FakeStructurer()
    await OcrLogbookReader([deepseek, mistral], structurer).read(PDF, "pdf")
    assert structurer.texts == ["from mistral"]


async def test_no_engine_reads_the_scan():
    reader = OcrLogbookReader([FakeEngine("DeepSeek-OCR", error="down"), FakeEngine("Mistral OCR", error="HTTP 401")], FakeStructurer())
    with pytest.raises(LogbookExtractionUnavailableError, match="DeepSeek-OCR: down; Mistral OCR: HTTP 401"):
        await reader.read(PNG, "png")


async def test_unsupported_type_and_model_name():
    reader = OcrLogbookReader([FakeEngine("DeepSeek-OCR", "x"), FakeEngine("Mistral OCR", "y")], FakeStructurer())
    assert reader.model_name == "DeepSeek-OCR / Mistral OCR + openai/gpt-oss-120b"
    assert len(reader.model_name) <= 100  # daily_logbooks.extraction_model
    with pytest.raises(LogbookExtractionUnavailableError, match="Unsupported"):
        await reader.read(b"GIF89a", "gif")


async def test_deepseek_client_sends_the_scan_and_token(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(url=str(request.url), token=request.headers.get("X-OCR-Token"), body=request.content)
        return httpx.Response(200, json={"text": "  read text  ", "pages": 1})

    route(monkeypatch, handler)
    text = await DeepSeekOcrClient("http://ocr:8765/", timeout_seconds=5, token="secret").read(PNG, "png")
    assert text == "read text"
    assert seen == {"url": "http://ocr:8765/ocr?ext=png", "token": "secret", "body": PNG}


@pytest.mark.parametrize(
    "response, message",
    [
        (httpx.Response(500, text="boom"), "HTTP 500"),
        (httpx.Response(200, json={"text": "  "}), "no text"),
    ],
)
async def test_deepseek_client_failures(monkeypatch, response, message):
    route(monkeypatch, lambda request: response)
    with pytest.raises(OcrUnavailableError, match=message):
        await DeepSeekOcrClient("http://ocr:8765", timeout_seconds=5).read(PNG, "png")


async def test_deepseek_client_not_running(monkeypatch):
    def handler(request):
        raise httpx.ConnectError("refused")

    route(monkeypatch, handler)
    with pytest.raises(OcrUnavailableError, match="not reachable"):
        await DeepSeekOcrClient("http://ocr:8765", timeout_seconds=5).read(PNG, "png")


async def test_mistral_client_sends_a_data_url_and_joins_the_pages(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(url=str(request.url), auth=request.headers["Authorization"], body=json.loads(request.content))
        return httpx.Response(200, json={"pages": [{"index": 0, "markdown": "page one"}, {"index": 1, "markdown": "page two"}]})

    route(monkeypatch, handler)
    text = await MistralOcrClient("mkey", model="mistral-ocr-latest").read(PDF, "pdf")
    assert text == "--- Page 1 ---\npage one\n\n--- Page 2 ---\npage two"
    assert seen["url"] == "https://api.mistral.ai/v1/ocr" and seen["auth"] == "Bearer mkey"
    assert seen["body"]["model"] == "mistral-ocr-latest"
    assert seen["body"]["document"]["type"] == "document_url"
    assert seen["body"]["document"]["document_url"].startswith("data:application/pdf;base64,")


async def test_mistral_client_image_and_missing_key(monkeypatch):
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"pages": [{"markdown": "text"}]})

    route(monkeypatch, handler)
    await MistralOcrClient("k", model="m").read(PNG, "png")
    assert bodies[0]["document"]["type"] == "image_url"
    assert bodies[0]["document"]["image_url"].startswith("data:image/png;base64,")
    with pytest.raises(OcrUnavailableError, match="MISTRAL_API_KEY"):
        await MistralOcrClient(None, model="m").read(PNG, "png")


async def test_groq_structurer_forces_the_schema(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(url=str(request.url), auth=request.headers["Authorization"], body=json.loads(request.content))
        return httpx.Response(200, json=groq_reply(sample_answer()))

    route(monkeypatch, handler)
    answer = await GroqLogbookStructurer("gkey", model="openai/gpt-oss-120b").structure("CL No: 0045")
    assert answer == sample_answer()
    body = seen["body"]
    assert seen["url"] == "https://api.groq.com/openai/v1/chat/completions" and seen["auth"] == "Bearer gkey"
    assert body["model"] == "openai/gpt-oss-120b"
    assert body["tool_choice"] == {"type": "function", "function": {"name": "LlmLogbook"}}
    assert body["messages"][0]["content"] == OCR_SYSTEM_PROMPT
    assert body["messages"][1]["content"].endswith("CL No: 0045")


async def test_groq_structurer_failures(monkeypatch):
    with pytest.raises(LogbookExtractionUnavailableError, match="GROQ_API_KEY"):
        await GroqLogbookStructurer(None, model="m").structure("x")
    route(monkeypatch, lambda request: httpx.Response(429, text="rate limited"))
    with pytest.raises(LogbookExtractionUnavailableError, match="HTTP 429"):
        await GroqLogbookStructurer("k", model="m").structure("x")
    route(monkeypatch, lambda request: httpx.Response(200, json={"choices": [{"message": {"content": "plain text"}}]}))
    with pytest.raises(LogbookExtractionUnavailableError, match="schema"):
        await GroqLogbookStructurer("k", model="m").structure("x")


async def test_gemini_ocr_client_transcribes_and_skips_thoughts(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(url=str(request.url), key=request.headers["x-goog-api-key"], body=json.loads(request.content))
        parts = [{"text": "thinking...", "thought": True}, {"text": "--- Page 1 ---\nCL No: 0045"}]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})

    route(monkeypatch, handler)
    client = GeminiOcrClient("gkey", model="gemini-3.8-flash")
    assert client.name == "gemini-3.8-flash"
    assert await client.read(PNG, "png") == "--- Page 1 ---\nCL No: 0045"
    assert seen["url"] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
    assert seen["key"] == "gkey"
    inline = seen["body"]["contents"][0]["parts"][1]["inline_data"]
    assert inline["mime_type"] == "image/png" and inline["data"]


async def test_gemini_ocr_client_failures(monkeypatch):
    route(monkeypatch, lambda request: httpx.Response(429, text="quota"))
    with pytest.raises(OcrUnavailableError, match="HTTP 429"):
        await GeminiOcrClient("k", model="m").read(PDF, "pdf")
    route(monkeypatch, lambda request: httpx.Response(200, json={"candidates": []}))
    with pytest.raises(OcrUnavailableError, match="no text"):
        await GeminiOcrClient("k", model="m").read(PDF, "pdf")


def test_engines_follow_the_configured_order():
    settings = get_settings().model_copy(update={"logbook_ocr_engines": "gemini, mistral, gemini, unknown", "gemini_ocr_model": "gemini-3.5-flash"})
    reader = build_ocr_logbook_reader(settings)
    assert [type(engine).__name__ for engine in reader.engines] == ["GeminiOcrClient", "MistralOcrClient"]
    default = build_ocr_logbook_reader(get_settings().model_copy(update={
        "logbook_ocr_engines": "deepseek,gemini", "gemini_ocr_model": "gemini-3.8-flash, gemini-3.5-flash",
        "logbook_llm_provider": "openai", "openai_model": "gpt-5.4-mini",
    }))
    # One Gemini engine per model: the next model reads the scan when one is overloaded.
    assert [engine.name for engine in default.engines] == ["DeepSeek-OCR", "gemini-3.8-flash", "gemini-3.5-flash"]
    assert default.model_name == "DeepSeek-OCR / gemini-3.8-flash / gemini-3.5-flash + gpt-5.4-mini"


async def test_openai_provider_request(monkeypatch):
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append((str(request.url), request.headers["Authorization"], json.loads(request.content)))
        return httpx.Response(200, json=groq_reply(sample_answer()))

    route(monkeypatch, handler)
    settings = get_settings().model_copy(update={
        "logbook_llm_provider": "openai", "openai_api_key": "okey", "openai_model": "gpt-5.4-mini", "openai_reasoning_effort": "low",
    })
    assert await build_ocr_logbook_reader(settings).structurer.structure("text") == sample_answer()
    url, auth, body = bodies[0]
    assert url == "https://api.openai.com/v1/chat/completions" and auth == "Bearer okey"
    assert body["model"] == "gpt-5.4-mini" and body["reasoning_effort"] == "low"
    assert "temperature" not in body  # OpenAI reasoning models accept only the default
    with pytest.raises(LogbookExtractionUnavailableError, match="OPENAI_API_KEY is not set"):
        await build_ocr_logbook_reader(settings.model_copy(update={"openai_api_key": None})).structurer.structure("text")


def test_ocr_prompt_reads_text_and_leaves_the_weather_to_the_reviewer():
    assert OCR_SYSTEM_PROMPT.startswith("You are given the OCR text")
    assert "Always set clock_found to false" in OCR_SYSTEM_PROMPT
    assert "The value always stays exactly as written" in OCR_SYSTEM_PROMPT  # the same suggestion rules
    assert "OUTER ring is A.M." not in OCR_SYSTEM_PROMPT
    assert "OUTER ring is A.M." in SYSTEM_PROMPT  # the Gemini (image) prompt is unchanged
