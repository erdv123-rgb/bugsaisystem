import logging
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from rag_backend.config.settings import get_settings

logger = logging.getLogger(__name__)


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
