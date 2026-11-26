import asyncio
import logging
import time
from collections.abc import Callable

import httpx
from google.api_core.exceptions import GoogleAPIError, ServiceUnavailable
from google.protobuf.json_format import MessageToDict
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.output_parsers.openai_tools import PydanticToolsParser
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai._function_utils import convert_to_genai_function_declarations
from pydantic import BaseModel

from rag_backend.config.settings import get_settings

logger = logging.getLogger(__name__)

REPLY_PREVIEW_CHARACTERS = 300


class SchemaAnswerError(ValueError):
    """The model answered, but not with a call of the forced schema function."""


def _reply_text(reply) -> str:
    content = getattr(reply, "content", "")
    if isinstance(content, str):
        return content
    return "".join(part if isinstance(part, str) else str(part.get("text", "")) for part in content or [] if isinstance(part, (str, dict)))


async def call_with_schema(llm, schema: type[BaseModel], messages: list, *, options: dict, timeout_seconds: float, label: str) -> BaseModel:
    """One structured-output call whose answer schema is the one function the model MUST call
    (tool_choice = its name). langchain-google-genai 2.1.2's with_structured_output forces it
    only for model names with "gemini-1.5" or "gemini-2", so a gemini-3.x model could answer in
    plain text and nothing could be read. One attempt, no re-ask: an answer that is not the
    schema raises (SchemaAnswerError, or the parser's OutputParserException) and its reply is
    logged (finish reason, tool calls, length and its first 300 characters)."""
    tool_name = convert_to_openai_tool(schema)["function"]["name"]
    reply = None
    try:
        bound = llm.bind_tools([schema], tool_choice=tool_name)
        reply = await asyncio.wait_for(asyncio.to_thread(bound.invoke, messages, **options), timeout_seconds)
        answer = PydanticToolsParser(tools=[schema], first_tool_only=True).invoke(reply)
        if isinstance(answer, dict):
            answer = schema.model_validate(answer)
        if not isinstance(answer, schema):
            raise SchemaAnswerError(f"OutputParser: the model returned {type(answer).__name__}, not {schema.__name__}")
    except Exception:
        if reply is not None:  # an answer came back, but not in the schema
            text = _reply_text(reply)
            logger.warning(
                "Gemini %s: no answer in the schema %s: finish reason %s, %d tool calls, reply %d characters: %r",
                label, tool_name, (getattr(reply, "response_metadata", None) or {}).get("finish_reason"),
                len(getattr(reply, "tool_calls", None) or []), len(text), text[:REPLY_PREVIEW_CHARACTERS],
            )
        raise
    return answer


class GeminiCallError(RuntimeError):
    """A Google API error of a single-attempt call (for example 504 DeadlineExceeded). It is not a
    GoogleAPIError, so LangChain does not retry it; str() keeps the original type and message."""

    def __init__(self, error: GoogleAPIError) -> None:
        super().__init__(f"{type(error).__name__}: {error}")
        self.error = error


def _error_detail(error: GoogleAPIError) -> str:
    """What Google says beyond the generic message (field violations, the response body)."""
    parts = []
    for name in ("errors", "details"):
        value = getattr(error, name, None)
        if value:
            parts.append(f"{name}={value!r}")
    response = getattr(error, "response", None)
    text = getattr(response, "text", None)
    if text:
        parts.append(f"response={text[:2000]}")
    return "; ".join(parts) or "none"


def _option_names(kwargs: dict) -> str:
    """The request's settings (never its prompt): the model, the generation config (thinking), the
    tool config and the names of the tools."""
    request = kwargs.get("request")
    if request is None:
        return ", ".join(kwargs)
    tools = [declaration.name for tool in getattr(request, "tools", []) for declaration in getattr(tool, "function_declarations", [])]
    return (
        f"model={getattr(request, 'model', None)!r}, generation_config={str(getattr(request, 'generation_config', '')).strip()!r}, "
        f"tool_config={str(getattr(request, 'tool_config', '')).strip()!r}, tools={tools}"
    )


class _SingleAttemptClient:
    """Forwards to the Gemini client, but each call is made once: Google's own retry is off, the
    request's deadline is timeout_seconds (so the call really ends then), and a Google error leaves
    as GeminiCallError. langchain-google-genai 2.1.2 ignores max_retries and always retries a
    GoogleAPIError once (_chat_with_retry); this is the only way to switch that off."""

    def __init__(self, client, timeout_seconds: float) -> None:
        self._client = client
        self._timeout_seconds = timeout_seconds

    def generate_content(self, *args, **kwargs):
        kwargs.setdefault("retry", None)
        kwargs.setdefault("timeout", self._timeout_seconds)
        try:
            return self._client.generate_content(*args, **kwargs)
        except GoogleAPIError as error:
            logger.warning("Gemini call refused: %s; detail: %s; request options: %s", error, _error_detail(error), _option_names(kwargs))
            raise GeminiCallError(error) from error

    def __getattr__(self, name: str):
        return getattr(self._client, name)


def single_attempt_chat_model(*, model: str, api_key: str, timeout_seconds: float) -> ChatGoogleGenerativeAI:
    """A Gemini chat model whose calls are never retried (logbook reading, line matching, DSS)."""
    llm = ChatGoogleGenerativeAI(model=model, google_api_key=api_key, temperature=0.1, max_retries=0, timeout=timeout_seconds)
    llm.client = _SingleAttemptClient(llm.client, timeout_seconds)
    return llm


def is_overloaded(error: BaseException) -> bool:
    """Google's 503 UNAVAILABLE ("This model is currently experiencing high demand")."""
    if isinstance(error, GeminiCallError):
        return isinstance(error.error, ServiceUnavailable)
    return isinstance(error, ServiceUnavailable)


# --- The next model when one is busy (letters, line matching) ------------------------------------
# A model that was busy, slow or out of quota is tried last for MODEL_REST_SECONDS (shared by every
# caller in this process), so the next calls start with a model that answered.
MODEL_REST_SECONDS = 300.0
_resting_until: dict[str, float] = {}


def models_in_order(models: list[tuple[str, object]]) -> list[tuple[str, object]]:
    """(name, client) pairs in the configured order, the resting ones last."""
    now = time.monotonic()
    resting = lambda name: _resting_until.get(name, 0.0) > now  # noqa: E731
    return [item for item in models if not resting(item[0])] + [item for item in models if resting(item[0])]


async def call_with_fallbacks(
    models: list[tuple[str, object]], schema: type[BaseModel], messages: list, *, options: dict, timeout_seconds: float,
    label: str, switch: Callable[[BaseException], bool],
) -> tuple[BaseModel, str]:
    """call_with_schema with the first model; when switch(error) says it was busy (quota, overload,
    timeout), the next model is tried, each once. Returns the answer and the model that gave it;
    the last error is raised when no model answered (or at once when switch says no)."""
    ordered = models_in_order(models)
    for index, (name, llm) in enumerate(ordered):
        try:
            answer = await call_with_schema(llm, schema, messages, options=options, timeout_seconds=timeout_seconds, label=label)
        except Exception as error:
            if index == len(ordered) - 1 or not switch(error):
                raise
            _resting_until[name] = time.monotonic() + MODEL_REST_SECONDS
            logger.warning("Gemini %s: %s could not answer (%s); trying %s", label, name, type(error).__name__, ordered[index + 1][0])
            continue
        _resting_until.pop(name, None)
        return answer, name
    raise RuntimeError("no model configured")


# --- Gemini through its REST API (for settings this LangChain version cannot send) -------------------

GEMINI_REST_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class GeminiRestError(RuntimeError):
    """A REST call that got no usable HTTP answer (network, timeout or an HTTP error status)."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def gemini_tool(schema: type[BaseModel]) -> dict:
    """The schema as a Gemini tool in REST JSON, converted exactly as bind_tools converts it."""
    tool = convert_to_genai_function_declarations([schema])
    return MessageToDict(type(tool).pb(tool), preserving_proto_field_name=False)


async def rest_call_with_schema(
    *, api_key: str, model: str, schema: type[BaseModel], system: str, parts: list[dict], thinking_level: str | None,
    timeout_seconds: float, label: str, transport: httpx.AsyncBaseTransport | None = None,
) -> BaseModel:
    """call_with_schema() through Gemini's REST API: one attempt, the schema is the one function the
    model must call, and thinking_level (minimal, low, medium, high) is sent as thinkingConfig.
    langchain-google-genai 2.1.2 only knows thinking_budget, so it cannot send a thinking level."""
    tool_name = convert_to_openai_tool(schema)["function"]["name"]
    generation_config: dict = {"temperature": 0.1}
    if thinking_level:
        generation_config["thinkingConfig"] = {"thinkingLevel": thinking_level}
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": parts}],
        "tools": [gemini_tool(schema)],
        "toolConfig": {"functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": [tool_name]}},
        "generationConfig": generation_config,
    }

    async def post() -> httpx.Response:
        async with httpx.AsyncClient(timeout=timeout_seconds, transport=transport) as client:
            return await client.post(GEMINI_REST_URL.format(model=model), json=body, headers={"x-goog-api-key": api_key})

    try:
        response = await asyncio.wait_for(post(), timeout_seconds)
    except (TimeoutError, asyncio.TimeoutError, httpx.TimeoutException) as error:
        raise GeminiRestError(f"{model}: no answer within {timeout_seconds:.0f} s") from error
    except httpx.HTTPError as error:
        raise GeminiRestError(f"{model}: not reachable ({type(error).__name__})") from error
    if response.status_code != 200:
        raise GeminiRestError(f"{model}: HTTP {response.status_code}: {response.text[:300]}", response.status_code)

    candidate = (response.json().get("candidates") or [{}])[0]
    for part in (candidate.get("content") or {}).get("parts") or []:
        call = part.get("functionCall")
        if call and call.get("name") == tool_name:
            return schema.model_validate(call.get("args") or {})
    logger.warning("Gemini %s (%s): no answer in the schema %s: finish reason %s", label, model, tool_name, candidate.get("finishReason"))
    raise SchemaAnswerError(f"{model} did not call {tool_name}")


class GeminiChatService:
    def __init__(self) -> None:
        settings = get_settings()
        self.llm = ChatGoogleGenerativeAI(
            model=settings.gemini_chat_model,
            google_api_key=settings.google_api_key,
            temperature=0.1,
        )

    def answer_question(self, query: str, contexts: list[str]) -> str:
        """Generate an answer using the LLM based on provided contexts."""
        try:
            context_block = "\n\n---\n\n".join(contexts)

            system_prompt = (
                "You are a document-grounded recommendation generator, not a chatbot. "
                "Use only the supplied retrieved context as your source of truth. "
                "Do not use general knowledge, memory, assumptions, or information "
                "from outside the context. You may fix spelling and formatting in your "
                "own wording, but reproduce every number, quantity, unit, dimension, "
                "date, code, and identifier exactly as it appears in the source; never "
                "invent, round, convert, or correct factual values. If a value in the "
                "source looks wrong or unclear, quote it as-is and note that it may need "
                "verification. Generate recommendations only "
                "when they are supported by the retrieved context. If the context does "
                "not contain enough information, say that no grounded recommendation "
                "can be made. Keep the response concise, factual, and professional."
            )

            user_prompt = (
                f"Recommendation request:\n{query}\n\n"
                f"Retrieved source data (the only permitted source):\n"
                f"<source_data>\n{context_block}\n</source_data>\n\n"
                "Return a grounded recommendation based only on the source data. "
                "Do not mention or simulate a chat conversation."
            )

            response = self.llm.invoke(
                [
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=user_prompt),
                ]
            )
            return response.content if isinstance(response.content, str) else str(response.content)
        except Exception as e:
            logger.error(f"Error answering question: {e}")
            raise
