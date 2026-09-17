import logging
import cohere

from rag_backend.config.settings import get_settings

logger = logging.getLogger(__name__)


class CohereRerankService:
    def __init__(self) -> None:
        settings = get_settings()
        self.client = cohere.ClientV2(api_key=settings.cohere_api_key)

    def rerank(
        self,
        query: str,
        documents: list[str],
        top_n: int = 5,
    ) -> list[dict]:
        """Rerank documents based on relevance to the query."""
        if not documents:
            return []

        try:
            response = self.client.rerank(
                model="rerank-v3.5",
                query=query,
                documents=documents,
                top_n=top_n,
            )

            results: list[dict] = []
            for r in response.results:
                results.append(
                    {
                        "index": r.index,
                        "score": r.relevance_score,
                    }
                )

            return results
        except Exception as e:
            logger.error(f"Error reranking documents: {e}")
            raise
