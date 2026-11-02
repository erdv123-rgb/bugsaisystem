import asyncio
import logging

from google.api_core.exceptions import GoogleAPIError
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.output_parsers.openai_tools import PydanticToolsParser
from langchain_core.utils.function_calling import convert_to_openai_tool
from langchain_google_genai import ChatGoogleGenerativeAI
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
    """A Gemini chat model whose calls are never retried (used by the logbook line matching only)."""
    llm = ChatGoogleGenerativeAI(model=model, google_api_key=api_key, temperature=0.1, max_retries=0, timeout=timeout_seconds)
    llm.client = _SingleAttemptClient(llm.client, timeout_seconds)
    return llm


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
