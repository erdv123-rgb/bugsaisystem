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
                "You are a precise document-question answering assistant. "
                "Answer only using the supplied context. If information is missing, "
                "state that clearly. Keep responses concise and factual."
            )

            user_prompt = (
                f"User question:\n{query}\n\n"
                f"Retrieved context:\n{context_block}\n\n"
                "Provide the best possible answer grounded in the context above."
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
