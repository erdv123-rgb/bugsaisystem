import logging

from langchain_google_genai import GoogleGenerativeAIEmbeddings

from rag_backend.config.settings import get_settings

logger = logging.getLogger(__name__)


class ChunkEmbeddingService:
    """Gemini embeddings of the project records (services/project_index.py) and of the
    retriever's queries (services/project_retriever.py)."""

    def __init__(self) -> None:
        settings = get_settings()
        self.embeddings = GoogleGenerativeAIEmbeddings(
            model=settings.gemini_embedding_model,
            google_api_key=settings.google_api_key,
        )

    def embed_texts(self, chunks: list[str]) -> list[list[float]]:
        """Embed multiple text chunks."""
        if not chunks:
            return []
        try:
            return self.embeddings.embed_documents(chunks)
        except Exception as e:
            logger.error(f"Error embedding texts: {e}")
            raise

    def embed_query(self, query: str) -> list[float]:
        """Embed a single query."""
        try:
            return self.embeddings.embed_query(query)
        except Exception as e:
            logger.error(f"Error embedding query: {e}")
            raise
